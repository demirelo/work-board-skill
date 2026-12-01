import hashlib
import base64
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
import uuid
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from workboard import (
    discovery,
    discussion,
    intake,
    launch,
    onboarding,
    pickup_hooks,
    session_lifecycle,
    session_links,
    steering,
    store,
    t3,
    t3_access,
)


class SessionActionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / ".t3"
        self.userdata = self.root / "userdata"
        self.userdata.mkdir(parents=True)
        (self.userdata / "environment-id").write_text("test-environment")
        (self.userdata / "server-runtime.json").write_text('{"port":12345}')
        self.board = self.home / "board.sqlite3"
        self.db = store.connect(self.board)
        self.addCleanup(self.db.close)
        store.initialize(self.db)
        self.owner = str(uuid.uuid4())
        self.folder = self.home / "Project One"
        self.folder.mkdir()
        env = patch.dict(
            os.environ,
            {
                "T3CODE_HOME": str(self.root),
                "CODEX_HOME": str(self.home / "codex"),
                "CLAUDE_CONFIG_DIR": str(self.home / "claude"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.now = store.now()
        self.access = Mock()

    def index(self, rows, legacy=False):
        file = self.userdata / ("state.sqlite" if legacy else "statev2.sqlite")
        table = "projection_threads" if legacy else t3.V2
        with closing(sqlite3.connect(file)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS projection_projects(project_id,title,workspace_root,archived_at,deleted_at)"
            )
            if not db.execute("SELECT * FROM projection_projects").fetchone():
                db.execute(
                    "INSERT INTO projection_projects VALUES('atlas','Project Atlas',?,NULL,NULL)",
                    (str(self.folder),),
                )
            if not legacy:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS "
                    + table
                    + "(thread_id,project_id,title,updated_at,archived_at,deleted_at,payload_json,default_provider)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS orchestration_v2_projection_subagents(child_thread_id)"
                )
                for owner, payload, stamp in rows:
                    db.execute(
                        "INSERT INTO " + table + " VALUES(?,'atlas',?,?,NULL,NULL,?,'codex')",
                        (owner, owner, store.timestamp(stamp), json.dumps(payload)),
                    )
            else:
                db.execute(
                    "CREATE TABLE "
                    + table
                    + "(thread_id,project_id,title,updated_at,settled_override,pinned_at,archived_at)"
                )
                db.executemany(
                    "INSERT INTO " + table + " VALUES(?,'atlas',?,?,?,NULL,NULL)",
                    [(k, k, store.timestamp(dt), state) for k, state, dt in rows],
                )
            db.commit()
        return file

    def test_current_sidebar_excludes_history_and_prioritizes_current_before_cap(self):
        owner = "v2:a%2Fb"
        old = self.now - timedelta(days=30)
        self.index([("v1-only", None, self.now)], legacy=True)
        old_rows = [
            (
                "imported:" + str(n),
                {"historyOrigin": "v1_import", "settledOverride": "settled"},
                self.now,
            )
            for n in range(185)
        ]
        self.index(
            [
                (owner, {}, old),
                ("pin", {"pinnedAt": store.timestamp(old)}, old),
                ("settled", {"settledOverride": "settled"}, self.now),
                ("migration-no-state", {"historyOrigin": "v1_import"}, self.now),
                (
                    "snoozed",
                    {"snoozedUntil": store.timestamp(self.now + timedelta(days=1))},
                    self.now,
                ),
                ("side", {"lineage": {"sideChat": True}}, self.now),
                ("step", {"lineage": {"workflowStep": True}}, self.now),
                ("child", {"lineage": {"relationshipToParent": "subagent"}}, self.now),
                *old_rows,
            ]
        )

        def scan(history=False):
            return [
                s
                for s in discovery.scan(self.home, self.now, include_t3_history=history)["sessions"]
                if s["harness"] == "t3"
            ]

        current = scan()
        self.assertEqual({s["id"] for s in current}, {owner, "pin"})
        self.assertTrue(all(not s["active"] for s in current))
        item = next(s for s in current if s["id"] == owner)
        self.assertEqual(
            (item["t3Section"], item["project"], item["folder"]),
            ("Active in T3 Code", "Project Atlas", str(self.folder)),
        )
        self.assertEqual(item["url"], "https://app.t3.codes/threads/test-environment/v2%3Aa%252Fb")
        self.assertEqual(session_links.destination("t3", owner, item["url"]), item["url"])
        with self.assertRaises(ValueError):
            session_links.destination("t3", "wrong", item["url"])
        all_rows = scan(True)
        self.assertEqual(len(all_rows), 160)
        self.assertTrue({owner, "pin"} <= {s["id"] for s in all_rows})
        self.assertFalse({"side", "step", "child", "v1-only"} & {s["id"] for s in all_rows})
        self.assertEqual(session_links.listed(self.db), [])

    def test_legacy_index_and_explicit_follow_skip_history_and_respect_restore(self):
        self.index(
            [("legacy-active", None, self.now), ("legacy-settled", "settled", self.now)],
            legacy=True,
        )
        self.assertEqual(
            [s["id"] for s in discovery.scan(self.home, self.now)["sessions"]], ["legacy-active"]
        )
        self.index([("selected", {}, self.now), ("skipped", {}, self.now)])
        index = onboarding.Previews(lambda: discovery.scan(self.home, self.now))
        initial = index.preview(self.db, self.board)
        index.apply(
            self.db,
            self.board,
            {"token": initial["token"], "keys": ["t3:selected"], "follow": True},
        )
        next_time = store.now() + timedelta(seconds=3)
        self.index(
            [("new", {}, next_time), ("recent-history", {"settledOverride": "settled"}, next_time)]
        )
        self.assertTrue(t3.sync_folders(self.db))
        self.assertFalse(t3.sync_folders(self.db))
        self.assertEqual({s["id"] for s in session_links.listed(self.db)}, {"selected", "new"})
        self.change("new", "archive", 0)
        self.assertFalse(t3.sync_folders(self.db))
        onboarding.unfollow(self.db, "t3", str(self.folder))
        self.index([("after-stop", {}, next_time + timedelta(seconds=1))])
        self.assertFalse(t3.sync_folders(self.db))

    def register(self, harness="t3", owner=None):
        owner = owner or self.owner
        discussion.register(
            self.db,
            owner,
            harness,
            "Test thread",
            "Atlas",
            t3.url("test-environment", owner) if harness == "t3" else None,
        )
        return owner

    def change(self, owner, action, version, native=False):
        return session_lifecycle.change(
            self.db,
            self.board,
            dict(id=owner, action=action, version=version, native=native),
            self.access,
        )

    def test_board_archive_retains_work_ownership_and_rejects_stale_change(self):
        owner = self.register()
        card, _ = intake.ingest(
            self.db,
            {"source": "QA", "eventId": "one", "title": "Deploy?", "kind": "decision"},
            "Atlas",
            owner,
        )
        q, _ = discussion.ask(self.db, card, uuid.uuid4().hex, "Which region?")
        msg = steering.send(
            self.db, dict(owner=owner, requestId=uuid.uuid4().hex, text="Wait for review")
        )
        with self.assertRaises(store.Conflict):
            self.change(owner, "archive", 0, True)
        self.assertFalse(self.access.organize.called)
        self.change(owner, "archive", 0)
        self.register()
        row = store.state(self.db)["sessions"][0]
        self.assertEqual(row["work"], dict(decisions=1, questions=1, queued=1))
        self.assertTrue(row["archivedAt"])
        self.assertEqual(q["id"], discussion.pending(self.db, owner)[0]["id"])
        self.assertEqual(msg["id"], steering.pending(self.db, owner)[0]["id"])
        with self.assertRaises(store.Conflict):
            steering.send(
                self.db, dict(owner=owner, requestId=uuid.uuid4().hex, text="new message")
            )
        with self.assertRaises(store.Conflict):
            self.change(owner, "restore", 0)
        self.change(owner, "restore", 1)
        self.assertEqual(store.state(self.db)["sessions"][0]["archiveVersion"], 2)

    def test_native_archive_failure_leaves_session_active_and_restore_uses_exact_link(self):
        owner = self.register()
        self.access.organize.side_effect = ValueError("Connect T3 Code")
        with self.assertRaisesRegex(ValueError, "Connect"):
            self.change(owner, "archive", 0, True)
        self.assertFalse(session_links.listed(self.db)[0]["archivedAt"])
        self.access.organize.side_effect = None
        self.change(owner, "archive", 0, True)
        self.assertTrue(session_links.listed(self.db)[0]["nativeArchived"])
        self.change(owner, "restore", 1, True)
        self.access.organize.assert_called_with(
            self.board, owner, t3.url("test-environment", owner), False
        )
        self.assertFalse(session_links.listed(self.db)[0]["nativeArchived"])
        self.assertEqual(
            session_lifecycle.native_kind(
                dict(harness="t3", id=owner, url=t3.url("elsewhere", owner))
            ),
            "",
        )

    def test_ready_to_archive_uses_finished_board_work(self):
        owner = self.register()
        msg = steering.send(
            self.db, dict(owner=owner, requestId=uuid.uuid4().hex, text="Start the review")
        )
        steering.acknowledge(self.db, msg["id"], owner)
        self.assertEqual(store.state(self.db)["sessions"][0]["work"], {})
        settled = {"sessionId": owner, "stage": "done"}
        self.assertEqual(session_lifecycle.work([], [settled], [])[owner], {"completed": 1})
        self.assertEqual(
            session_lifecycle.work([], [settled, {**settled, "stage": "working"}], [])[owner],
            {"completed": 1, "jobs": 1},
        )

    def test_restore_harness_after_restoring_board_only(self):
        owner = self.register()
        self.change(owner, "archive", 0, True)
        self.change(owner, "restore", 1)
        row = session_links.listed(self.db)[0]
        self.assertTrue(row["nativeArchived"])
        self.assertFalse(row["archivedAt"] or row["canSend"])
        self.change(owner, "restore", 2, True)
        self.assertFalse(session_links.listed(self.db)[0]["nativeArchived"])
        self.assertEqual(self.access.organize.call_count, 2)

    def test_codex_archive_uses_cli_and_never_targets_remote_or_alias(self):
        owner = self.register("codex")
        with (
            patch.object(session_lifecycle, "codex_archive_available", return_value=True),
            patch("shutil.which", return_value="/bin/codex"),
            patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            self.change(owner, "archive", 0, True)
            self.assertEqual(run.call_args.args[0], ["/bin/codex", "archive", owner])
            self.change(owner, "restore", 1, True)
            self.assertEqual(run.call_args.args[0], ["/bin/codex", "unarchive", owner])
            self.assertFalse(
                session_lifecycle.native_kind(
                    dict(id=owner, harness="codex", url=f"codex://threads/{owner}?hostId=remote")
                )
            )
            self.assertFalse(
                session_lifecycle.native_kind(dict(id="alias", harness="codex", url=""))
            )

    def request(self, harness="codex", **extra):
        return dict(
            requestId=uuid.uuid4().hex,
            folder=str(self.folder),
            prompt="Review this change",
            harness=harness,
            **extra,
        )

    def test_t3_session_launch_links_once_and_checks_receipt_and_settings(self):
        owner = "local:thread"
        self.index(
            [
                (
                    "example",
                    {"modelSelection": {"instanceId": "instance1", "model": "model-one"}},
                    self.now,
                )
            ]
        )
        request = self.request("t3", provider="instance1", model="model-one", effort="high")
        with (
            patch("shutil.which", return_value="/bin/t3"),
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess(
                    [], 0, stdout=json.dumps(dict(threadId=owner))
                ),
            ) as run,
        ):
            result = launch.create(self.db, self.board, request)
            self.assertEqual(result, launch.create(self.db, self.board, request))
            self.assertEqual(
                (result["owner"], result["url"]), (owner, t3.url("test-environment", owner))
            )
            self.assertEqual(run.call_count, 1)
            self.assertEqual(
                run.call_args.args[0],
                [
                    "/bin/t3",
                    "thread",
                    "start",
                    "--json",
                    "--base-dir",
                    str(self.root),
                    "--provider",
                    "instance1",
                    "--model",
                    "model-one",
                    "--option",
                    "reasoningEffort=high",
                    str(self.folder),
                    "-",
                ],
            )
            self.assertEqual(run.call_args.kwargs["input"], request["prompt"])
            with self.assertRaises(store.Conflict):
                launch.create(self.db, self.board, {**request, "prompt": "Different"})
            with self.assertRaises(ValueError):
                launch.create(self.db, self.board, self.request("t3", model="model-one"))

    def test_t3_project_defaults_and_first_use(self):
        self.index(
            [
                (
                    "migrated",
                    {
                        "historyOrigin": "v1_import",
                        "modelSelection": {"instanceId": "codex", "model": "old"},
                    },
                    self.now,
                )
            ]
        )
        request = self.request("t3")
        with (
            patch("shutil.which", return_value="/bin/t3"),
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, stdout='{"threadId":"fresh"}'),
            ) as run,
        ):
            with self.assertRaisesRegex(ValueError, "no default model"):
                launch.create(self.db, self.board, request)
            run.assert_not_called()
            self.index(
                [
                    (
                        "native",
                        {"modelSelection": {"instanceId": "codex", "model": "current"}},
                        self.now,
                    )
                ]
            )
            catalog = launch.catalog(self.db)
            self.assertEqual(
                catalog["t3Projects"][0]["lastUsed"], {"provider": "codex", "model": "current"}
            )
            self.assertEqual(launch.create(self.db, self.board, request)["owner"], "fresh")
            self.assertIn("current", run.call_args.args[0])
        with patch("shutil.which", return_value=None):
            self.assertEqual(launch.create(self.db, self.board, request)["owner"], "fresh")

    def test_uncertain_launch_and_direction_cannot_resend_by_retry(self):
        owner = self.register()
        request = self.request("t3")
        msg = steering.send(
            self.db, dict(owner=owner, requestId=uuid.uuid4().hex, text="Review again")
        )
        with (
            patch("shutil.which", return_value="/bin/t3"),
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("t3", 10)) as run,
        ):
            with self.assertRaises(ValueError):
                launch.create(self.db, self.board, request)
            with self.assertRaises(store.Conflict):
                launch.create(self.db, self.board, request)
            self.assertEqual(t3.deliver(self.db, self.board, msg, "direction"), "unconfirmed")
            self.assertEqual(t3.deliver(self.db, self.board, msg, "direction"), "unconfirmed")
            self.assertEqual(run.call_count, 2)
        self.assertIsNone(steering.pending(self.db, owner)[0]["receivedAt"])
        self.assertEqual(len(session_links.listed(self.db)), 1)

    def test_t3_direct_send_requires_a_matching_environment_and_native_receipt(self):
        owner = self.register()
        msg = steering.send(
            self.db, dict(owner=owner, requestId=uuid.uuid4().hex, text="Review draft")
        )
        with (
            patch("shutil.which", return_value="/bin/t3"),
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess(
                    [], 0, stdout=json.dumps(dict(threadId=owner, delivery="queued"))
                ),
            ) as run,
        ):
            self.assertEqual(t3.deliver(self.db, self.board, msg, "direction"), "sent")
            self.assertEqual(t3.deliver(self.db, self.board, msg, "direction"), "sent")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-2:], [owner, "-"])
            self.assertIn(msg["id"], run.call_args.kwargs["input"])
            self.assertIn(
                steering.posting_instructions(self.db, self.board, owner),
                run.call_args.kwargs["input"],
            )
            self.assertIn("--reply", run.call_args.kwargs["input"])
            self.assertIsNone(store.state(self.db)["directions"][0]["receivedAt"])
            self.assertEqual(store.state(self.db)["directions"][0]["nativeDelivery"], "sent")
            (self.userdata / "environment-id").write_text("remote")
            self.assertEqual(t3.deliver(self.db, self.board, msg, "direction"), "queued")

    def test_terminal_launch_binds_only_its_hook_and_flags(self):
        request = self.request(model="test-model", effort="high")
        request["prompt"] = "A message with '$ and spaces"
        with (
            patch("shutil.which", return_value="/bin/codex"),
            patch.object(launch, "open_terminal") as opened,
        ):
            self.assertEqual(launch.create(self.db, self.board, request)["state"], "opened")
            self.assertEqual(
                opened.call_args.args[:2],
                (
                    [
                        "/bin/codex",
                        "--model",
                        "test-model",
                        "-c",
                        'model_reasoning_effort="high"',
                        "--",
                        request["prompt"],
                    ],
                    str(self.folder),
                ),
            )
            with patch.dict(os.environ, opened.call_args.args[2]):
                event = dict(
                    session_id=self.owner, hook_event_name="UserPromptSubmit", cwd=str(self.home)
                )
                self.assertEqual(pickup_hooks.context(self.db, self.board, "codex", event), {})
                pickup_hooks.context(
                    self.db, self.board, "codex", {**event, "cwd": str(self.folder)}
                )
            self.assertEqual(launch.create(self.db, self.board, request)["owner"], self.owner)
            opened.assert_called_once()
            with self.assertRaises(ValueError):
                launch.create(self.db, self.board, self.request("gemini", effort="high"))
            c = launch.create(
                self.db, self.board, self.request("claude", model="sonnet", effort="medium")
            )
            self.assertIn(c["owner"], opened.call_args.args[0])
            self.assertIn("sonnet", opened.call_args.args[0])

    def test_demo_launch_uses_no_external_process_or_index(self):
        with (
            patch("subprocess.run", side_effect=AssertionError),
            patch.object(launch, "open_terminal", side_effect=AssertionError),
            patch.object(launch, "t3_models", side_effect=AssertionError),
        ):
            self.assertTrue(launch.catalog(self.db, True)["demo"])
            result = launch.create(self.db, self.board, self.request("t3"), True)
            self.assertEqual(t3.link_environment(result["url"], result["owner"]), "sample")

    def test_oauth_binds_state_environment_board_and_mcp_session(self):
        access = t3_access.Access(self.root)
        origin = "http://127.0.0.1:12345"
        local = "http://127.0.0.1:8765"
        calls = []

        def reply(url, data, headers=None, form=False):
            calls.append((url, data, dict(headers or {}), form))
            if url.endswith("register"):
                return {"client_id": "registered"}, {}
            if url.endswith("token"):
                return {
                    "access_token": "fixture",
                    "scope": "orchestration:operate",
                    "expires_in": 600,
                }, {}
            if data.get("method") == "initialize":
                return {"id": 1, "result": {"protocolVersion": "2025-11-25"}}, {
                    "Mcp-Session-Id": "test-session"
                }
            if data.get("method") == "notifications/initialized":
                return {}, {}
            return {"id": 2, "result": {"content": [{"type": "text", "text": "archived"}]}}, {}

        with patch.object(t3_access, "request", side_effect=reply):
            qs = parse_qs(urlsplit(access.begin(self.board, local)["url"]).query)
            with self.assertRaises(ValueError):
                access.finish(local, "wrong", "code")
            access.finish(local, qs["state"][0], "code")
            self.assertTrue(calls[-1][3])
            verifier = calls[-1][1]["code_verifier"]
            self.assertEqual(
                qs["code_challenge"][0],
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("="),
            )
            self.assertTrue(access.connected(self.board))
            self.assertFalse(access.connected(self.home / "another-board"))
            with self.assertRaises(ValueError):
                access.finish(local, qs["state"][0], "code")
            with self.assertRaises(ValueError):
                access.organize(self.board, self.owner, t3.url("wrong", self.owner), True)
            access.organize(self.board, self.owner, t3.url("test-environment", self.owner), True)
            self.assertEqual(calls[-1][0], origin + "/mcp")
            self.assertEqual(
                calls[-1][1]["params"],
                dict(
                    name="t3_thread_organize", arguments=dict(threadId=self.owner, action="archive")
                ),
            )
            self.assertEqual(calls[-1][2]["Mcp-Session-Id"], "test-session")
