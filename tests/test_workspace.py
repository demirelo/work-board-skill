import json
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

from workboard import discussion, intake, server, session_links, steering, store, tasks


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "board.sqlite3"
        self.db = store.connect(self.path)
        self.addCleanup(self.db.close)
        store.initialize(self.db)
        self.owner = str(uuid.uuid4())

    def task(self, action, **fields):
        return tasks.update(self.db, {"requestId": uuid.uuid4().hex, "action": action, **fields})

    def test_exact_destinations_and_fallback(self):
        k = self.owner
        cloud = "session_example"
        self.assertEqual(session_links.destination("codex", k), "codex://threads/" + k)
        self.assertFalse(session_links.destination("claude", k))
        self.assertFalse(session_links.destination("gemini", k))
        self.assertFalse(session_links.destination("antigravity", k))
        for source, owner, url, target in [
            (
                "codex",
                k,
                "codex://threads/" + k + "?hostId=devbox",
                "codex://threads/" + k + "?hostId=devbox",
            ),
            ("claude", k, "https://claude.ai/chat/" + k, "claude://claude.ai/chat/" + k),
            ("claude", cloud, None, "https://claude.ai/code/" + cloud),
            (
                "claude",
                cloud,
                "https://claude.ai/code/" + cloud + "?from=cli&m=0",
                "https://claude.ai/code/" + cloud,
            ),
            (
                "antigravity",
                k,
                "https://antigravity.google.com/r/box?p=c%2F" + k,
                "https://antigravity.google.com/r/box?p=c%2F" + k,
            ),
        ]:
            with self.subTest(url=url):
                self.assertEqual(session_links.destination(source, owner, url), target)
        for source, owner, url in [
            ("codex", k, "codex://threads/" + str(uuid.uuid4())),
            ("codex", k, "codex://threads/" + k + "?q=wrong"),
            ("claude", k, "claude://code/new"),
            ("claude", k, "https://claude.ai/chat/" + str(uuid.uuid4())),
            ("claude", cloud, "https://claude.ai/code/session_wrong"),
            ("claude", cloud, "https://claude.ai/code/" + cloud + "?q=prompt"),
            ("claude", k, "https://me@claude.ai/chat/" + k),
            ("antigravity", k, "https://antigravity.google.com/r/host?p=c%2Fother"),
            ("antigravity", "alias", "https://antigravity.google.com/r/host?p=c%2Fone&p=c%2Ftwo"),
            ("other", k, "javascript:alert(1)"),
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                session_links.destination(source, owner, url)

    def test_registration_is_atomic_and_keeps_link(self):
        u = "codex://threads/" + self.owner + "?hostId=dev"
        discussion.register(self.db, self.owner, "codex", "Build", "A", u)
        discussion.register(self.db, self.owner, "codex", "Build again", "A")
        with self.assertRaises(ValueError):
            discussion.register(self.db, self.owner, "codex", "Wrong", "B", "https://example.com")
        with self.assertRaises(store.Conflict):
            discussion.register(self.db, self.owner, "claude", "Wrong", "B")
        (row,) = session_links.listed(self.db)
        self.assertEqual((row["label"], row["project"], row["url"]), ("Build again", "A", u))

    def test_direction_requires_exact_receipt_and_survives_restart(self):
        key = uuid.uuid4().hex
        request = {"requestId": key, "owner": self.owner, "text": "Run the preview."}
        with self.assertRaises(ValueError):
            steering.send(self.db, request)
        discussion.register(self.db, self.owner, "codex", "Review", "A")
        pending = steering.send(self.db, request)
        self.assertEqual(steering.send(self.db, request), pending)
        with self.assertRaises(store.Conflict):
            steering.send(self.db, {**request, "text": "Another message"})
        self.assertEqual(steering.pending(self.db, "other"), [])
        with closing(store.connect(self.path)) as another:
            self.assertEqual(steering.pending(another, self.owner), [pending])
            with self.assertRaises(store.Conflict):
                steering.acknowledge(another, key, "other")
            seen = steering.acknowledge(another, key, self.owner)
        self.assertEqual(steering.pending(self.db, self.owner), [])
        done = steering.acknowledge(self.db, key, self.owner, "Passed.")
        self.assertEqual(done["receivedAt"], seen["receivedAt"])
        self.assertEqual(steering.acknowledge(self.db, key, self.owner, "Passed."), done)
        with self.assertRaises(store.Conflict):
            steering.acknowledge(self.db, key, self.owner, "Changed.")

    def test_claude_hook_reads_only_native_owner_and_keeps_decision_open(self):
        event = {
            "hook_event_name": "UserPromptSubmit",
            "cwd": "/samples/Atlas",
            "session_id": self.owner,
        }
        self.assertEqual(steering.claude_context(self.db, {"hook_event_name": "Stop"}), {})
        self.assertEqual(steering.claude_context(self.db, event), {})
        key, _ = intake.ingest(
            self.db, {"eventId": "one", "source": "Test", "title": "Publish?"}, "Atlas", self.owner
        )
        q, _ = discussion.ask(self.db, key, str(uuid.uuid4()), "Which release?")
        msg = steering.send(
            self.db, {"requestId": str(uuid.uuid4()), "owner": self.owner, "text": "Run the tests"}
        )
        self.assertEqual(steering.claude_context(self.db, {**event, "session_id": "other"}), {})
        context = steering.claude_context(self.db, event)["hookSpecificOutput"]["additionalContext"]
        for text in (q["id"], "Which release?", msg["id"], "Run the tests"):
            self.assertIn(text, context)
        self.assertIsNone(steering.pending(self.db, self.owner)[0]["receivedAt"])
        self.assertEqual(store.read(self.db, "cards", key)["status"], "open")

    def test_task_crud_versions_retries_and_activity(self):
        req = {
            "requestId": uuid.uuid4().hex,
            "action": "create",
            "fields": {"title": "Test the app", "project": "Atlas", "effort": 15},
        }
        item = tasks.update(self.db, req)
        self.assertEqual(tasks.update(self.db, req), item)
        with self.assertRaises(store.Conflict):
            tasks.update(self.db, {**req, "fields": {"title": "Someone else"}})
        change = {"requestId": uuid.uuid4().hex, "action": "subtask", "text": "Check focus", **item}
        next_item = tasks.update(self.db, change)
        self.assertEqual(tasks.update(self.db, change), next_item)
        with self.assertRaises(store.Conflict):
            self.task("fields", **item, fields={"title": "Stale"})
        next_item = self.task("toggle", **next_item, subtask=change["requestId"], done=True)
        next_item = self.task("comment", **next_item, text="@me Check mobile")
        next_item = self.task("save", **next_item, saved=True)
        next_item = self.task("fields", **next_item, fields={"stage": "done", "due": "2026-12-12"})
        record = store.read(self.db, "tasks", item["id"])
        self.assertTrue(record["subtasks"][0]["done"])
        self.assertTrue(record["saved"])
        self.assertEqual(record["comments"][0]["text"], "@me Check mobile")
        self.assertIn("Moved to Done", [a["text"] for a in record["activity"]])
        for bad in [{"effort": True}, {"due": "2026-02-30"}, {"priority": "impossible"}]:
            with self.assertRaises(ValueError):
                self.task("fields", **next_item, fields=bad)

    def test_task_metadata_never_releases_decision(self):
        key, _ = intake.ingest(
            self.db, {"eventId": "one", "source": "Test", "title": "Approve?"}, "Atlas", self.owner
        )
        initial = store.read(self.db, "cards", key)
        item = self.task("comment", id=key, version=0, text="@me investigate")
        with self.assertRaises(ValueError):
            self.task("fields", **item, fields={"stage": "done"})
        self.task("fields", **item, fields={"stage": "doing", "due": "2026-12-31"})
        self.assertEqual(initial, store.read(self.db, "cards", key))

    def test_secondary_workspace_is_private_and_persistent(self):
        spaces = server.Workspaces(
            self.path,
            "local",
            {
                "folder": "main",
                "owner": "root",
                "engine": "rules",
                "remote": {"gmail": "query"},
                "replies": True,
            },
        )
        self.addCleanup(spaces.close)
        key = uuid.uuid4().hex
        entry = spaces.create(key, "Studio")
        self.assertEqual(entry, spaces.create(key, "Studio"))
        with self.assertRaises(store.Conflict):
            spaces.create(key, "Another")
        with self.assertRaises(KeyError):
            spaces.board("../other")
        path, snapshot = spaces.board(key)
        self.assertNotEqual(path, self.path)
        with closing(store.connect(path)) as db:
            discussion.register(db, self.owner, "codex", "Private", "Studio")
        data = json.loads(snapshot.get()[1])
        self.assertFalse(data["sources"]["replies"])
        self.assertFalse(data["sources"]["remote"])
        self.assertEqual(data["sessions"][0]["id"], self.owner)
        self.assertEqual(store.state(self.db)["sessions"], [])
        self.assertIn(entry, spaces.catalog())
