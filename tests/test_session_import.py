import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from workboard import (
    discovery,
    discussion,
    intake,
    onboarding,
    pickup_hooks,
    session_links,
    steering,
    store,
)


def new_id():
    return str(uuid.uuid4())


class SessionImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "board with spaces.sqlite3"
        self.db = store.connect(self.path)
        self.addCleanup(self.db.close)
        store.initialize(self.db)
        self.now = store.now()
        sandbox = patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(self.home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            },
        )
        sandbox.start()
        self.addCleanup(sandbox.stop)

    def file(self, file, value):
        path = self.home / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def registry(self, relative, ddl, rows):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute(ddl)
            table = ddl.split()[2].split("(")[0]
            db.executemany(
                "INSERT INTO " + table + " VALUES(" + ",".join("?" for _ in rows[0]) + ")", rows
            )
            db.commit()

    def test_native_indexes_exclude_workers_old_sessions_and_contents(self):
        ids = [new_id() for _ in range(9)]
        now = int(self.now.timestamp())
        self.registry(
            ".codex/state_5.sqlite",
            "CREATE TABLE threads(id,cwd,name,updated_at,source,thread_source,archived)",
            [
                (ids[0], "/one/Atlas", "Checkout", now, "vscode", "user", 0),
                (ids[1], "/one/Atlas", "Worker", now, '{"subagent":1}', "subagent", 0),
                (ids[2], "/one/Atlas", "Archived", now, "cli", "user", 1),
                (ids[3], "/one/Atlas", "Old", now - 20 * 86400, "cli", "user", 0),
            ],
        )
        self.file(
            ".claude/projects/-two-Atlas/sessions-index.json",
            {
                "entries": [
                    {
                        "sessionId": ids[4],
                        "customTitle": "Review",
                        "projectPath": "/two/Atlas",
                        "modified": self.now.isoformat(),
                    },
                    {
                        "sessionId": ids[5],
                        "isSidechain": True,
                        "customTitle": "Ignore",
                        "modified": self.now.isoformat(),
                    },
                ]
            },
        )
        self.file(".claude/projects/-two-Atlas/" + ids[4] + ".jsonl", "PRIVATE TRANSCRIPT")
        self.file(".claude/projects/-two-Atlas/" + ids[5] + ".jsonl", "PRIVATE TRANSCRIPT")
        self.file(
            ".gemini/tmp/studio/chats/session-worker.jsonl",
            {"sessionId": new_id(), "kind": "subagent"},
        )
        self.registry(
            ".gemini/antigravity/conversation_summaries.db",
            "CREATE TABLE conversation_summaries(conversation_id,title,workspace_uris,last_modified_time,parent_conversation_id,summary)",
            [
                (
                    ids[6],
                    "Layout",
                    '["file:///one/Atlas"]',
                    self.now.isoformat(),
                    "",
                    "PRIVATE TRANSCRIPT",
                ),
                (ids[5], "Nested", "[]", self.now.isoformat(), ids[6], "PRIVATE TRANSCRIPT"),
            ],
        )
        self.file(".gemini/projects.json", {"projects": {"/other/Studio": "studio"}})
        self.file(
            ".gemini/tmp/studio/chats/session-old.json",
            {"sessionId": ids[7], "messages": [{"content": "PRIVATE TRANSCRIPT"}]},
        )
        self.file(
            ".gemini/tmp/studio/chats/session-new.jsonl",
            json.dumps({"sessionId": ids[8]})
            + "\n"
            + json.dumps({"content": "PRIVATE TRANSCRIPT"}),
        )
        result = discovery.scan(self.home, self.now)
        self.assertEqual(
            {s["harness"] for s in result["sources"] if s["status"] == "available"},
            {"codex", "claude", "gemini", "antigravity"},
        )
        by_id = {s["id"]: s for s in result["sessions"]}
        self.assertEqual(set(by_id), {ids[n] for n in (0, 4, 6, 7, 8)})
        self.assertEqual(by_id[ids[4]]["label"], "Review")
        self.assertEqual(by_id[ids[4]]["folder"], "/two/Atlas")
        self.assertEqual(by_id[ids[8]]["folder"], "/other/Studio")
        self.assertFalse(any(s["active"] for s in by_id.values()))
        self.assertNotIn("PRIVATE TRANSCRIPT", json.dumps(result))

    @unittest.skipUnless(os.name == "posix", "Unix socket liveness")
    def test_claude_open_needs_live_process_and_socket(self):
        ids = [new_id(), new_id(), new_id()]
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        addr = self.home / "live.sock"
        # Darwin has a short Unix socket path limit. Temporary directories vary by host.
        if len(os.fsencode(addr)) >= 102:
            self.skipTest("socket path too long")
        sock.bind(str(addr))
        for i, owner in enumerate(ids[:2]):
            self.file(
                f".claude/sessions/{i}.json",
                {
                    "pid": os.getpid(),
                    "cwd": "/work/Atlas",
                    "sessionId": owner,
                    "kind": "interactive",
                    "startedAt": int(self.now.timestamp() * 1000),
                    "messagingSocketPath": str(addr if i == 0 else self.home / "missing.sock"),
                },
            )
        self.file(".claude/projects/-undecodable/" + ids[2] + ".jsonl", "PRIVATE TRANSCRIPT")
        vals = {s["id"]: s for s in discovery.scan(self.home, self.now)["sessions"]}
        self.assertTrue(vals[ids[0]]["active"])
        self.assertFalse(vals[ids[1]]["active"])
        self.assertEqual(vals[ids[2]]["folder"], "")

    def test_missing_unreadable_and_legacy_indexes_are_independent(self):
        owner = new_id()
        self.file(
            ".codex/session_index.jsonl",
            json.dumps({"id": owner, "thread_name": "Legacy", "updated_at": self.now.isoformat()})
            + "\ninvalid json\n",
        )
        self.file(".gemini/antigravity/conversation_summaries.db", "incompatible database")
        found = discovery.scan(self.home, self.now)
        self.assertEqual([s["id"] for s in found["sessions"]], [owner])
        self.assertEqual(
            {s["harness"]: s["status"] for s in found["sources"]},
            {
                "codex": "available",
                "antigravity": "unavailable",
                "claude": "not_found",
                "gemini": "not_found",
                "t3": "not_found",
            },
        )
        self.assertEqual(discovery.observed("2026-11-30T08:44:20.123456987Z").microsecond, 123456)
        self.assertEqual(discovery.local_folder("file://remote.example/path"), "")

    def preview(self, extras=()):
        fixture = onboarding.sample_scan()
        fixture["sessions"].extend(extras)
        index = onboarding.Previews(lambda: fixture)
        scan = index.preview(self.db, self.path)
        return index, scan

    def test_preview_is_read_only_workspace_bound_and_expires(self):
        index, scan = self.preview()
        self.assertFalse(session_links.listed(self.db))
        selected = {"token": scan["token"], "keys": [scan["sessions"][0]["key"]]}
        with self.assertRaisesRegex(ValueError, "expired"):
            index.apply(self.db, self.home / "other", selected)
        with self.assertRaisesRegex(ValueError, "Choose sessions"):
            index.apply(self.db, self.path, {**selected, "keys": ["/untrusted/input"]})
        with self.assertRaisesRegex(ValueError, "Choose sessions"):
            index.apply(self.db, self.path, {**selected, "follow": "true"})
        with patch("workboard.onboarding.time.monotonic", return_value=float("inf")):
            with self.assertRaisesRegex(ValueError, "expired"):
                index.apply(self.db, self.path, selected)
        self.assertFalse(session_links.listed(self.db))

    def test_import_retry_preserves_manual_label_link_and_owner(self):
        source = onboarding.sample_scan()["sessions"][0]
        url = "codex://threads/" + source["id"] + "?hostId=laptop"
        discussion.register(self.db, source["id"], "codex", "My label", "My project", url)
        index, scan = self.preview()
        self.assertTrue(scan["sessions"][0]["linked"])
        payload = {
            "token": scan["token"],
            "keys": [x["key"] for x in scan["sessions"]],
            "follow": True,
        }
        self.assertEqual(index.apply(self.db, self.path, payload)["added"], 4)
        self.assertEqual(index.apply(self.db, self.path, payload)["existing"], 5)
        rows = {x["id"]: x for x in session_links.listed(self.db)}
        row = rows[source["id"]]
        self.assertEqual(
            (row["label"], row["project"], row["url"]), ("My label", "My project", url)
        )
        self.assertIsNone(row["pickupAt"])
        self.assertEqual(
            {r["project"] for r in onboarding.follow_folders(self.db)},
            {"Atlas", "Studio", "My project"},
        )
        self.assertFalse(self.db.execute("SELECT * FROM directions").fetchall())

    def test_conflicting_harness_rolls_back_entire_import(self):
        index, scan = self.preview()
        owner = scan["sessions"][-1]["id"]
        discussion.register(self.db, owner, "custom", "Existing", "Already here")
        with self.assertRaises(store.Conflict):
            index.apply(
                self.db,
                self.path,
                {
                    "token": scan["token"],
                    "keys": [s["key"] for s in scan["sessions"]],
                    "follow": True,
                },
            )
        self.assertEqual([s["id"] for s in session_links.listed(self.db)], [owner])
        self.assertFalse(onboarding.follow_folders(self.db))

    def test_hook_config_preserves_other_settings_and_hooks(self):
        for h, event in pickup_hooks.EVENTS.items():
            with self.subTest(h=h):
                path = pickup_hooks.config_path(h, self.home)
                other = {"type": "command", "command": "echo existing"}
                initial = (
                    {"my-hooks": {event: [other]}}
                    if h == "antigravity"
                    else {"theme": "neutral", "hooks": {event: [{"hooks": [other]}]}}
                )
                self.file(path, initial)
                os.chmod(path, 0o640)
                self.assertFalse(pickup_hooks.configure(self.path, h, home=self.home)["configured"])
                pickup_hooks.configure(self.path, h, True, self.home)
                saved = path.read_bytes()
                self.assertEqual(saved.count(b"session_pickup.py"), 2 if h == "claude" else 1)
                pickup_hooks.configure(self.path, h, True, self.home)
                self.assertEqual(saved, path.read_bytes())
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
                pickup_hooks.configure(self.path, h, False, self.home)
                self.assertEqual(json.loads(path.read_bytes()), initial)

    def test_config_preserves_custom_formats_and_disabled_settings(self):
        path = pickup_hooks.config_path("claude", self.home)
        for value in ("{ // custom }", json.dumps({"disableAllHooks": True, "theme": "dark"})):
            self.file(path, value)
            with self.assertRaises(ValueError):
                pickup_hooks.configure(self.path, "claude", True, self.home)
            self.assertEqual(path.read_text(), value)
        path.unlink()
        dest = self.file("shared-settings.json", {})
        path.symlink_to(dest)
        with self.assertRaises(ValueError):
            pickup_hooks.configure(self.path, "claude", True, self.home)
        self.assertEqual(dest.read_text(), "{}")

    def fire(self, h, id_, folder, **extra):
        event = (
            {
                "hookEventName": pickup_hooks.EVENTS[h],
                "conversationId": id_,
                "workspacePaths": [folder],
            }
            if h == "antigravity"
            else {"hook_event_name": pickup_hooks.EVENTS[h], "session_id": id_, "cwd": folder}
        )
        return pickup_hooks.run(self.path, h, io.BytesIO(json.dumps({**event, **extra}).encode()))

    def test_claude_hook_upgrade_and_partial_disable(self):
        path = pickup_hooks.config_path("claude", self.home)
        action = pickup_hooks.definition(self.path, "claude")
        previous = {"hooks": {"UserPromptSubmit": [{"hooks": [action]}]}}
        self.file(path, previous)
        self.assertFalse(pickup_hooks.configure(self.path, "claude", home=self.home)["configured"])
        pickup_hooks.configure(self.path, "claude", True, self.home)
        upgraded = json.loads(path.read_bytes())["hooks"]
        self.assertEqual(upgraded["UserPromptSubmit"], previous["hooks"]["UserPromptSubmit"])
        self.assertEqual(
            upgraded["PostToolUse"],
            [{"matcher": "^mcp__ccd_turn__wrap_up$", "hooks": [action]}],
        )
        self.file(path, previous)
        pickup_hooks.configure(self.path, "claude", False, self.home)
        self.assertEqual(json.loads(path.read_bytes()), {"hooks": {}})

    def test_native_next_step_creates_one_owned_decision_and_preserves_its_answer(self):
        owner = new_id()
        discussion.register(self.db, owner, "claude", "House review", "House")
        event = {
            "hook_event_name": "PostToolUse",
            "tool_name": "mcp__ccd_turn__wrap_up",
            "tool_use_id": "toolu_first",
            "tool_input": {
                "ask": "Publish the weekly update?",
                "recap": "The update covers this week.",
                "actions": [{"label": "Publish"}, {"label": "Chat is enough"}],
            },
        }

        def send(**changes):
            return self.fire("claude", owner, "/different/current/folder", **{**event, **changes})

        self.assertEqual(send(tool_input={"recap": "Status only"}), {})
        self.assertEqual(send(agent_id="worker"), {})
        self.assertEqual(send(transcript_path="/project/subagents/test.jsonl"), {})
        self.assertEqual(send(hook_event_name="PostToolUseFailure"), {})
        self.assertEqual(send(tool_response={"isError": True}), {})
        self.assertEqual(send(tool_name="unrelated"), {})
        self.assertEqual(self.fire("claude", new_id(), "/House", **event), {})
        self.assertFalse(store.records(self.db, "cards"))
        reply = send()
        (card,) = store.records(self.db, "cards")
        self.assertIn(card["id"], reply["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(
            (card["status"], card["project"], card["sessionId"], card["session"]),
            ("open", "House", owner, "House review"),
        )
        self.assertEqual([o["label"] for o in card["options"]], ["Publish", "Chat is enough"])
        store.update_card(self.db, card["id"], 1, "approve", {"answer": "Chat is enough"})
        self.assertEqual(reply, send())
        self.assertEqual(store.records(self.db, "cards")[0]["answer"], "Chat is enough")
        self.db.execute(
            "INSERT INTO session_lifecycle(owner,archivedAt,version,nativeArchived) VALUES(?,?,1,0)",
            (owner, store.timestamp()),
        )
        self.assertEqual(send(tool_use_id="toolu_archived"), {})
        self.assertEqual(len(store.records(self.db, "cards")), 1)

    def test_native_next_step_reuses_manual_card_and_distinguishes_a_new_question(self):
        owner = new_id()
        discussion.register(self.db, owner, "claude", "House review", "House")
        posted = {
            "eventId": "weekly",
            "source": "Session",
            "title": "Publish?",
            "body": "Weekly update",
            "options": ["Yes", "No"],
        }
        original, _ = intake.ingest(self.db, posted, "House", owner)

        def send(tool, recap, ask):
            return self.fire(
                "claude",
                owner,
                "/House",
                hook_event_name="PostToolUse",
                tool_name="mcp__ccd_turn__wrap_up",
                tool_use_id=tool,
                tool_input={
                    "ask": ask,
                    "recap": recap,
                    "actions": [{"label": "Yes"}, {"label": "No"}],
                },
            )

        self.assertIn(
            original,
            send("toolu_a", "Weekly update", "Publish?")["hookSpecificOutput"]["additionalContext"],
        )
        self.assertIn(
            original,
            send("toolu_b", "Work Board decision: " + original, "Make a page?")[
                "hookSpecificOutput"
            ]["additionalContext"],
        )
        store.update_card(self.db, original, 1, "approve", {"answer": "No"})
        self.assertIn(
            original,
            send("toolu_a", "Weekly update", "Publish?")["hookSpecificOutput"]["additionalContext"],
        )
        self.assertEqual(len(store.records(self.db, "cards")), 1)
        send("toolu_c", "Different update. Previous item " + original, "Publish?")
        self.assertEqual(len(store.records(self.db, "cards")), 2)

    def test_hook_bootstrap_and_new_work_reach_exact_owner(self):
        index, scan = self.preview()
        index.apply(
            self.db,
            self.path,
            {"token": scan["token"], "keys": [s["key"] for s in scan["sessions"]]},
        )
        for s in scan["sessions"]:
            h = s["harness"]
            if h not in pickup_hooks.EVENTS:
                continue
            owner = s["id"]
            folder = s["folder"]
            with self.subTest(h=h):
                self.assertEqual(self.fire(h, new_id(), folder), {})
                self.assertEqual(self.fire(h, owner, folder, agent_id="worker"), {})
                resp = self.fire(h, owner, folder)
                message = (
                    resp["injectSteps"][0]["systemMessage"]["systemMessage"]
                    if h == "antigravity"
                    else resp["hookSpecificOutput"]["additionalContext"]
                )
                self.assertIn(owner, message)
                self.assertIn(steering.posting_instructions(self.db, self.path, owner), message)
                quiet = self.fire(h, owner, folder)
                if h == "claude":
                    reminder = quiet["hookSpecificOutput"]["additionalContext"]
                    self.assertIn(steering.posting_command(self.db, self.path, owner), reminder)
                    self.assertIn("Verify the returned card ID", reminder)
                    self.assertNotIn("Pending for", reminder)
                else:
                    self.assertEqual(quiet, {})
                sent = steering.send(
                    self.db, {"owner": owner, "requestId": new_id(), "text": "PRIVATE DIRECTION"}
                )
                card, _ = intake.ingest(
                    self.db,
                    {"source": "QA", "title": "Decide", "eventId": owner},
                    s["project"],
                    owner,
                )
                discussion.ask(self.db, card, new_id(), "PRIVATE QUESTION")
                receipt = json.dumps(self.fire(h, owner, folder, prompt="PRIVATE PROMPT"))
                self.assertIn("1 questions, 1 directions", receipt)
                self.assertNotIn("PRIVATE", receipt)
                self.assertIsNone(steering.pending(self.db, owner)[0]["receivedAt"])
                self.assertEqual(steering.pending(self.db, owner)[0]["id"], sent["id"])
                self.assertEqual(store.read(self.db, "cards", card)["status"], "open")
                self.assertEqual(self.fire(h, owner, folder), quiet)

    def test_existing_link_gets_local_posting_command_once_and_posts_owned_card(self):
        owner = new_id()
        project = "-Sam's project"
        discussion.register(self.db, owner, "codex", "Review", project)
        self.db.execute(
            "INSERT INTO session_imports(owner,folder,observedAt,pickupAt,signature) VALUES(?,?,?,?,?)",
            (owner, str(self.home), store.timestamp(), store.timestamp(), "older-signature"),
        )
        context = self.fire("codex", owner, str(self.home))["hookSpecificOutput"][
            "additionalContext"
        ]
        instructions = steering.posting_instructions(self.db, self.path, owner)
        self.assertIn(instructions, context)
        self.assertIn("takes priority over a saved Claude artifact", instructions)
        self.assertEqual(self.fire("codex", owner, str(self.home)), {})
        command = next(line for line in instructions.splitlines() if line.startswith("cd "))
        event = {
            "source": "Test",
            "eventId": "release-date",
            "kind": "decision",
            "title": "Which date?",
            "question": "Which date?",
            "options": ["Monday", "Tuesday"],
        }
        for _ in range(2):
            subprocess.run(
                ["/bin/sh", "-c", command],
                input=json.dumps(event),
                text=True,
                capture_output=True,
                check=True,
                cwd=self.home,
            )
        (card,) = store.state(self.db)["cards"]
        self.assertEqual(
            (card["sessionId"], card["project"], card["view"]), (owner, project, "inbox")
        )
        with self.assertRaisesRegex(ValueError, "linked session"):
            steering.posting_instructions(self.db, self.path, new_id())

    def test_follow_respects_skipped_ids_exact_folder_harness_and_stop(self):
        source = onboarding.sample_scan()["sessions"][0]
        skipped = new_id()
        skipkey = "codex:" + skipped
        index, scan = self.preview([{**source, "id": skipped, "key": skipkey}])
        index.apply(
            self.db, self.path, {"token": scan["token"], "keys": [source["key"]], "follow": True}
        )
        self.assertEqual(self.fire("codex", skipped, source["folder"]), {})
        self.assertEqual(self.fire("codex", new_id(), "/other/Atlas"), {})
        self.assertEqual(self.fire("claude", new_id(), source["folder"]), {})
        fresh = new_id()
        self.assertTrue(self.fire("codex", fresh, source["folder"]))
        self.assertEqual(
            [s["project"] for s in session_links.listed(self.db) if s["id"] == fresh], ["Atlas"]
        )
        onboarding.unfollow(self.db, "codex", source["folder"])
        self.assertEqual(self.fire("codex", new_id(), source["folder"]), {})
        self.assertEqual(len(session_links.listed(self.db)), 2)

    def test_follow_excludes_native_workers_and_reminds_resumed_owners(self):
        index, scan = self.preview()
        row = scan["sessions"][0]
        index.apply(
            self.db, self.path, {"token": scan["token"], "keys": [row["key"]], "follow": True}
        )
        worker = new_id()
        self.registry(
            ".codex/state_5.sqlite", "CREATE TABLE threads(id,source)", [(worker, "exec")]
        )
        self.assertEqual(self.fire("codex", worker, row["folder"]), {})
        self.assertTrue(self.fire("codex", row["id"], row["folder"]))
        self.assertEqual(self.fire("codex", row["id"], row["folder"]), {})
        self.db.execute(
            "UPDATE session_imports SET pickupAt='2001-01-01T00:00:00+00:00' WHERE owner=?",
            (row["id"],),
        )
        self.assertTrue(self.fire("codex", row["id"], row["folder"]))

    def test_native_hook_entrypoint_accepts_invalid_input_without_blocking(self):
        wrapper = pickup_hooks.ROOT / "scripts" / "session_pickup.py"
        for args, stdin in [
            ([], "no JSON"),
            ([str(self.path), "codex"], "invalid"),
            ([str(self.home / "missing.sqlite3"), "claude"], "{}"),
        ]:
            out = subprocess.run(
                [sys.executable, "-I", str(wrapper), *args],
                input=stdin,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(json.loads(out.stdout), {})
            self.assertEqual(out.stderr, "")
