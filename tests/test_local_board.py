import base64
import json
import mailbox
import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from workboard import (
    connections,
    delivery,
    discussion,
    intake,
    server,
    store,
    triage,
    worker,
)


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "board.sqlite3"
        self.db = store.connect(self.path)
        self.addCleanup(self.db.close)
        store.initialize(self.db)
        self.when = store.now()
        self.after = self.when + timedelta(seconds=31)

    def add(self, event_id="test", project="Product", source="Email", provider=None, **extra):
        event = dict(
            source=source,
            eventId=event_id,
            title="Review the message?",
            project=project,
            body="Please check this text.",
            destination="Sam <sam@example.com>",
            thread="discussion",
            draft="Ready for review.",
        )
        event.update(extra)
        key, _ = intake.ingest(self.db, event, project, "owner", provider=provider)
        return store.read(self.db, "cards", key)

    def act(self, card, action="approve", when=None, **extra):
        return store.update_card(
            self.db,
            card["id"],
            card["version"],
            action,
            {"answer": "Approve draft", **extra},
            when or self.when,
        )

    def test_dedup_before_model_and_independent_projects(self):
        card = self.add()
        _, added = intake.ingest(
            self.db,
            {"source": "Email", "eventId": "test"},
            "Product",
            "x",
            runner=lambda e: self.fail("duplicate spent a model call"),
        )
        self.assertFalse(added)
        self.assertNotEqual(card["id"], self.add(project="Studio")["id"])
        self.assertNotEqual(card["id"], self.add(source="Slack")["id"])

    def test_source_content_cannot_approve_or_enable_a_sender(self):
        card = self.add(
            status="answered",
            handoff={"key": "fake"},
            claimedBy="fake",
            sessionId="fake",
            replyProvider="gmail",
        )
        self.assertEqual((card["status"], card["sessionId"]), ("open", "owner"))
        self.assertFalse({"handoff", "claimedBy", "replyProvider"} & card.keys())
        with self.assertRaises(ValueError):
            self.act(card, "send", draft="A reply")

    def test_each_approval_names_the_latest_thread_event_and_one_request(self):
        first = self.add("ask-a", provider="gmail")
        second = self.add("ask-b", provider="gmail")
        self.add("news", kind="fyi", provider="gmail")
        with self.assertRaises(store.Conflict):
            self.act(first, "send", draft="An outdated reply")
        with self.assertRaises(store.Conflict):
            self.act(second)
        context = store.thread_context(self.db, first["id"])
        self.assertEqual([c["eventId"] for c in context["events"]], ["ask-a", "ask-b", "news"])
        fresh = store.read(self.db, "cards", first["id"])
        with self.assertRaises(store.Conflict):
            self.act(fresh, seen="ask-b", remember=True)
        self.assertEqual(store.rules(self.db), [])
        approved = self.act(fresh, seen="news")
        self.assertEqual(approved["handoff"]["seenEventId"], "news")
        self.assertEqual(approved["handoff"]["reviewedVersion"], context["version"])
        other = store.read(self.db, "cards", second["id"])
        self.assertEqual(other["status"], "open")
        self.act(approved, "undo")
        self.assertEqual(store.read(self.db, "cards", other["id"]), other)

    def test_scope_and_replay_cannot_dirty_an_unrelated_review(self):
        first = self.add("ask", source="Slack")
        self.add("ask", source="Slack")  # replay
        self.add("another-team", source="Slack", destination="another-team/channel")
        self.add("another-project", source="Slack", project="Studio")
        self.add("another-source", source="Email")
        self.add("no-thread", source="Slack", thread="")
        intake.ingest(
            self.db,
            {
                "source": "Slack",
                "eventId": "other-owner",
                "title": "Review?",
                "thread": "discussion",
                "destination": first["destination"],
            },
            "Product",
            "other",
        )
        self.assertEqual(store.thread_context(self.db, first["id"])["events"], [first])
        self.assertEqual(self.act(first)["status"], "answered")

    def test_old_board_threads_backfill_once_without_changing_versions(self):
        with closing(store.connect(Path(self.directory.name) / "old.db")) as old:
            old.execute(
                "CREATE TABLE cards (id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL)"
            )
            first = self.add("old-a")
            second = self.add("old-b")
            for card in (first, second):
                store.write(old, "cards", card["id"], card, 0)
            store.initialize(old)
            board_id = store.settings(old)["boardId"]
            store.initialize(old)
            self.assertEqual(store.settings(old)["boardId"], board_id)
            context = store.thread_context(old, first["id"])
            self.assertEqual((context["version"], context["latestEventId"]), (1, "old-b"))
            self.assertEqual(len(context["events"]), 2)

    def test_email_references_group_imported_replies_without_subject_matching(self):
        def source(message_id, headers=""):
            return intake.email_event(
                BytesParser(policy=policy.default).parsebytes(
                    f"Message-ID: <{message_id}>\nSubject: Same title\n{headers}\nBody".encode()
                )
            )

        self.assertEqual(source("reply", "References: <root> <parent>\n")["thread"], "<root>")
        self.assertEqual(source("reply", "In-Reply-To: <root>\n")["thread"], "<root>")
        self.assertEqual(source("independent")["thread"], "<independent>")

    def test_chat_survives_restart_and_never_changes_an_approval(self):
        card = self.add()
        key = uuid.uuid4().hex
        message, created = discussion.ask(self.db, card["id"], key, "What does this change?")
        self.assertTrue(created)
        retry, created = discussion.ask(self.db, card["id"], key, message["question"])
        self.assertEqual(retry, message)
        self.assertFalse(created)
        with self.assertRaises(store.Conflict):
            discussion.ask(self.db, card["id"], key, "A different question")
        with self.assertRaises(store.Conflict):
            discussion.answer(self.db, key, "another-owner", "A reply.")
        with closing(store.connect(self.path)) as reopened:
            self.assertEqual(discussion.pending(reopened, "owner"), [message])
            answered = discussion.answer(reopened, key, "owner", "Only the launch note changes.")
            self.assertEqual(
                discussion.answer(reopened, key, "owner", answered["answer"]), answered
            )
            with self.assertRaises(store.Conflict):
                discussion.answer(reopened, key, "owner", "Replace the earlier reply.")
            self.assertEqual(discussion.pending(reopened, "owner"), [])
        self.assertEqual(store.read(self.db, "cards", card["id"]), card)
        self.assertEqual(store.rules(self.db), [])
        self.assertFalse(store.ready(card, "owner", self.after))
        self.assertEqual(
            store.state(self.db)["cards"][0]["questions"][0]["answer"], answered["answer"]
        )

    def test_closed_card_stops_queuing_questions_until_undo(self):
        card = self.add()
        question, _ = discussion.ask(self.db, card["id"], uuid.uuid4().hex, "Finish the contracts first.")
        saved = store.update_card(self.db, card["id"], card["version"], "approve", {"answer": question["question"]})
        self.assertEqual(saved["handoff"]["answer"], question["question"])
        self.assertFalse(discussion.pending(self.db, "owner"))
        self.assertEqual(discussion.history(self.db, card["id"]), [question])
        store.update_card(self.db, card["id"], saved["version"], "undo", {})
        self.assertEqual(discussion.pending(self.db, "owner"), [question])

    def test_model_follow_up_gets_only_this_cards_conversation_and_draft(self):
        card = self.add("ask", project="Alpha")
        other = self.add("other", project="Beta")
        for item, response in [(card, "Use the saved date."), (other, "Other project detail.")]:
            msg, _ = discussion.ask(self.db, item["id"], uuid.uuid4().hex, "Which date?")
            discussion.answer(self.db, msg["id"], "owner", response)
        msg, _ = discussion.ask(
            self.db,
            card["id"],
            uuid.uuid4().hex,
            "Who checks it?",
            "codex",
            "Current edited draft.",
        )
        received = []

        def respond(context):
            received.append(context)
            return {"answer": "Ask the release owner."}

        with patch.object(triage, "model_chat", return_value=respond) as call:
            discussion.answer_with_model(self.path, msg)
        call.assert_called_once_with("codex", None)
        self.assertEqual(received[0]["draft"], "Current edited draft.")
        self.assertEqual(
            received[0]["conversation"],
            [{"question": "Which date?", "answer": "Use the saved date."}],
        )
        self.assertNotIn("Other project detail.", json.dumps(received))
        self.assertEqual(store.read(self.db, "cards", card["id"]), card)
        self.assertEqual(
            discussion.history(self.db, card["id"])[-1]["answer"], "Ask the release owner."
        )

    def test_bad_model_reply_leaves_the_question_available_and_decision_open(self):
        card = self.add()
        msg, _ = discussion.ask(self.db, card["id"], uuid.uuid4().hex, "Can you clarify?", "claude")
        with patch.object(triage, "model_chat", side_effect=ValueError("CLI unavailable")):
            discussion.answer_with_model(self.path, msg)
        failed = discussion.history(self.db, card["id"])[0]
        self.assertEqual(failed["error"], "CLI unavailable")
        self.assertIsNone(failed["answer"])
        self.assertEqual(store.read(self.db, "cards", card["id"]), card)

    def test_evidence_stays_verbatim_and_recommendation_is_explicit(self):
        first = self.add(
            "shown", blocks="A launch", recommendFirst=True, evidenceQuote="check this text."
        )
        second = self.add("unsupported", evidenceQuote="A fabricated quote")
        self.assertEqual(
            (first["blocks"], first["recommendFirst"], first["evidenceQuote"]),
            ("A launch", True, "check this text."),
        )
        self.assertNotIn("evidenceQuote", second)
        self.assertNotIn("recommendFirst", second)

    def test_draft_version_and_undo_before_delivery(self):
        card = self.add()
        edited = self.act(card, "draft", draft=" Exact draft.\n")
        with self.assertRaises(store.Conflict):
            self.act(card)
        approved = self.act(edited)
        self.assertEqual(approved["handoff"]["draft"], " Exact draft.\n")
        with self.assertRaises(store.Conflict):
            self.act(approved, "draft", draft="Unapproved revision")
        self.assertFalse(store.ready(approved, "owner", self.when + timedelta(seconds=29)))
        restored = self.act(approved, "undo", self.when + timedelta(seconds=29))
        self.assertNotIn("handoff", restored)
        self.assertFalse(store.ready(restored, "owner", self.after))
        self.assertEqual(store.rules(self.db), [])
        fresh = self.act(restored)
        self.assertNotEqual(approved["handoff"]["key"], fresh["handoff"]["key"])
        with self.assertRaises(store.Conflict):
            self.act(fresh, "undo", self.after)

    def test_concurrent_claim_and_completion(self):
        approved = self.act(self.add())

        def claim(owner):
            with closing(store.connect(self.path)) as db:
                try:
                    return store.pickup(
                        db, approved["id"], approved["version"], owner, "claim", when=self.after
                    )
                except store.Conflict:
                    return None

        self.assertIsNone(claim("someone-else"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ["owner", "owner"]))
        winners = [r for r in results if r]
        self.assertEqual(len(winners), 1)
        won = winners[0]
        with self.assertRaises(store.Conflict):
            store.pickup(self.db, won["id"], won["version"], "owner", "complete", "wrong", "Done")
        done = store.pickup(
            self.db,
            won["id"],
            won["version"],
            "owner",
            "complete",
            won["handoff"]["key"],
            "Confirmed",
        )
        self.assertEqual(done["outcome"], "Confirmed")
        self.assertFalse(store.ready(done, "owner", self.after))

    def test_handler_crash_after_effect_is_never_replayed(self):
        approved = self.act(self.add())
        receipt = Path(self.directory.name) / "sent.jsonl"
        handler = Path(self.directory.name) / "sender"
        handler.write_text(
            "#!/usr/bin/env python3\nimport json,sys\nfrom pathlib import Path\n"
            "packet=json.load(sys.stdin)\nwith Path("
            + repr(str(receipt))
            + ').open("a") as f: f.write(packet["key"]+"\\n")\n'
            "sys.exit(2)\n"
        )
        handler.chmod(0o700)
        self.assertFalse(worker.deliver(self.db, "owner", handler, self.after))
        with closing(store.connect(self.path)) as restarted:
            self.assertTrue(worker.deliver(restarted, "owner", handler, self.after))
            held = store.read(restarted, "cards", approved["id"])
        self.assertFalse(held["pickedUp"])
        self.assertIn("deliveryError", held)
        self.assertEqual(receipt.read_text().splitlines(), [approved["handoff"]["key"]])

    def test_owner_resolves_interrupted_delivery_without_repeating_the_effect(self):
        calls = []

        def interrupted(packet):
            calls.append(packet["key"])
            raise OSError("No receipt")

        for resolution in ("confirmed", "unsent"):
            source = self.add(resolution, provider="gmail")
            approved = self.act(source, "send", draft="Approved exactly.")
            with patch.object(delivery, "send", side_effect=interrupted):
                worker.deliver(self.db, "owner", None, self.after)
                held = store.read(self.db, "cards", source["id"])
                result = store.reconcile(
                    self.db,
                    held["id"],
                    held["version"],
                    resolution,
                    "Checked the original thread.",
                    self.after,
                )
                worker.deliver(self.db, "owner", None, self.after)
            self.assertTrue(result["pickedUp"])
            self.assertEqual(calls.count(approved["handoff"]["key"]), 1)
            if resolution == "unsent":
                reopened = store.read(self.db, "cards", result["newReview"])
                self.assertNotIn("handoff", reopened)
                self.assertEqual(reopened["status"], "open")
                again = self.act(reopened, "send", draft="Approved exactly.")
                self.assertNotEqual(
                    approved["handoff"]["approvalId"], again["handoff"]["approvalId"]
                )

    def test_native_sender_only_for_explicit_approval_and_correct_owner(self):
        ordinary = self.act(self.add("ordinary", provider="gmail"))
        source = self.add("native", provider="gmail")
        with self.assertRaises(ValueError):
            self.act(source, "send", draft="Hi", note="also reschedule")
        native = self.act(source, "send", draft="Exact reply.")
        with patch.object(
            delivery, "send", side_effect=lambda p: {"key": p["key"], "outcome": "Sent"}
        ) as sender:
            worker.deliver(self.db, "owner", None, self.when + timedelta(seconds=29))
            worker.deliver(self.db, "another", None, self.after)
            self.assertFalse(sender.called)
            worker.deliver(self.db, "owner", None, self.after)
            worker.deliver(self.db, "owner", None, self.after)
            sender.assert_called_once_with(native["handoff"])
        self.assertTrue(store.ready(ordinary, "owner", self.after))
        self.assertTrue(store.read(self.db, "cards", native["id"])["pickedUp"])

    def test_snooze_and_reference_recovery(self):
        reference = self.add(kind="noise")
        self.assertEqual(store.view(reference, self.when), "reference")
        moved = self.act(reference, "review")
        snoozed = self.act(moved, "snooze", minutes=1)
        self.assertEqual(store.view(snoozed, self.when), "snoozed")
        self.assertEqual(store.view(snoozed, self.when + timedelta(minutes=1)), "inbox")

    def test_preference_only_changes_order_within_priority_and_can_be_forgotten(self):
        first = self.add("first", source="Slack")
        second = self.add("second", source="Email")
        urgent = self.add("urgent", source="Slack", priority="now")

        # Both candidate cards are ready. The earlier Slack card initially leads within Today.
        def order():
            return [c["id"] for c in store.state(self.db)["cards"] if c["view"] == "inbox"]

        self.assertEqual(order(), [urgent["id"], first["id"], second["id"]])
        self.act(self.add("vote", source="Email"))
        self.assertEqual(order(), [urgent["id"], second["id"], first["id"]])
        store.forget(self.db, ["Product", "Email"])
        self.assertEqual(order(), [urgent["id"], first["id"], second["id"]])

    def test_writing_examples_are_opt_in_scoped_and_reversible(self):
        self.act(self.add("ordinary"), draft="Private message.")
        saved = self.act(self.add("opted-in"), draft="Keep the reply short.", remember=True)
        seen = []

        def model(event):
            seen.append(event.get("writingExamples", []))
            return {}

        for i, project in enumerate(("Product", "Studio")):
            intake.ingest(
                self.db,
                dict(source="Email", eventId=str(i), title="Request"),
                project,
                "owner",
                model,
            )
        self.assertEqual(seen, [["Keep the reply short."], []])
        self.act(saved, "undo")
        self.assertEqual(store.writing_examples(self.db, store.scope(saved)), [])

    def test_eml_mbox_calendar_and_slack(self):
        folder = Path(self.directory.name)
        raw = b"From: Sam <sam@example.com>\nReply-To: team@example.com\nSubject: Plans?\nMessage-ID: <abc@example.com>\n\nPlease confirm.\n"
        (folder / "item.eml").write_bytes(raw)
        with closing(mailbox.mbox(folder / "all.mbox")) as mbox:
            mbox.add(raw)
        for name in ("item.eml", "all.mbox"):
            (event,) = intake.read_file(folder / name)
            self.assertEqual(
                (event["eventId"], event["destination"]), ("<abc@example.com>", "team@example.com")
            )
        (folder / "meet.ics").write_text(
            "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:meet1\nSUMMARY:Review\nDESCRIPTION:First\\nSecon\n d\nEND:VEVENT\nEND:VCALENDAR\n"
        )
        (event,) = intake.read_file(folder / "meet.ics")
        self.assertEqual(event["body"], "First\nSecond")
        (event,) = intake.adapt_json(
            {
                "type": "event_callback",
                "team_id": "T1",
                "event": {
                    "type": "message",
                    "channel": "C1",
                    "ts": "123.4",
                    "thread_ts": "100.2",
                    "text": "Confirm?",
                },
            }
        )
        self.assertEqual((event["destination"], event["thread"]), ("T1/C1", "100.2"))

    def test_suggest_draft_leaves_existing_text_and_rejects_a_concurrent_edit(self):
        card = self.add()

        def generate(event):
            self.assertEqual(event["draftRequest"]["direction"], "Ask for Tuesday.")
            return {"draft": "Does Tuesday work?"}

        result = triage.suggest(self.db, generate, card["id"], 1, "Ask for Tuesday.", "")
        self.assertEqual(result["draft"], "Does Tuesday work?")
        self.assertEqual(store.read(self.db, "cards", card["id"]), card)

        def changed(event):
            self.act(card, "draft", draft="Changed elsewhere")
            return {"draft": "Stale draft"}

        with self.assertRaises(store.Conflict):
            triage.suggest(self.db, changed, card["id"], 1, "", "")

    def test_snapshot_refreshes_on_write_and_timer_expiry(self):
        card = self.add()
        with closing(store.connect(self.path)) as monitor:
            cache = server.BoardSnapshot(monitor, "local", {})
            first, _ = cache.get(self.when)
            self.assertEqual(cache.get(self.when)[0], first)
            self.act(card, "snooze", minutes=1)
            second, body = cache.get(self.when)
            self.assertNotEqual(second, first)
            self.assertEqual(json.loads(body)["cards"][0]["view"], "snoozed")
            third, body = cache.get(self.when + timedelta(minutes=1))
            self.assertNotEqual(third, second)
            self.assertEqual(json.loads(body)["cards"][0]["view"], "inbox")

    def test_page_checkpoint_only_after_success(self):
        seen = []

        def page(target, cursor):
            seen.append(cursor.copy())
            if len(seen) == 2:
                raise connections.ProviderError("temporary", 503)
            return [
                dict(source="Email", eventId="page-" + str(bool(cursor.get("page"))), title="OK?")
            ], ("two" if not cursor.get("page") else None)

        with patch.dict(connections.PROVIDERS, {"gmail": page}):
            connections.poll(self.db, "gmail", "in:inbox", "Product", "owner", None)
            with self.assertRaises(ValueError):
                connections.poll(self.db, "gmail", "in:inbox", "Product", "owner", None)
            connections.poll(self.db, "gmail", "in:inbox", "Product", "owner", None)
        self.assertEqual(seen[1], seen[2])
        self.assertEqual(len(store.records(self.db, "cards")), 2)

    def test_gmail_intake_and_exact_reply_contract(self):
        def gmail(url, token, params=None, body=None):
            if url.endswith("/profile"):
                return {"emailAddress": "owner@example.com"}
            if url.endswith("/messages"):
                return {"messages": [{"id": "m1"}]}
            if url.endswith("/m1"):
                return {
                    "threadId": "t1",
                    "snippet": "Confirm?",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Thursday"},
                            {"name": "Reply-To", "value": "sam@example.com"},
                            {"name": "Message-ID", "value": "<m1@example.com>"},
                        ]
                    },
                }
            if url.endswith("/send"):
                self.assertEqual(body["threadId"], "t1")
                msg = BytesParser(policy=policy.default).parsebytes(
                    base64.urlsafe_b64decode(body["raw"])
                )
                self.assertEqual(str(msg["To"]), "sam@example.com")
                self.assertEqual(str(msg["In-Reply-To"]), "<m1@example.com>")
                self.assertEqual(msg.get_content().strip(), "Here is the exact reply.")
                return {"id": "sent-1"}
            self.fail(url)

        with (
            patch.dict(
                os.environ,
                {"WORKBOARD_GOOGLE_TOKEN": "test", "WORKBOARD_REPLY_GOOGLE_TOKEN": "test"},
            ),
            patch.object(connections, "request", side_effect=gmail),
            patch.object(delivery, "request", side_effect=gmail),
        ):
            connections.poll(self.db, "gmail", "in:inbox", "Work", "owner", None)
            (card,) = store.records(self.db, "cards")
            packet = self.act(card, "send", draft="Here is the exact reply.")["handoff"]
            self.assertEqual(delivery.send(packet)["outcome"], "Sent Gmail reply sent-1")
            with self.assertRaises(ValueError):
                delivery.send({**packet, "destination": "other@example.com"})

    def test_live_slack_and_calendar_adapters(self):
        def read(url, token, params=None, body=None):
            if url.endswith("auth.test"):
                return {"ok": True, "team_id": "T1"}
            if url.endswith("history"):
                return {
                    "ok": True,
                    "messages": [
                        {"type": "message", "text": "Can you review?", "ts": "12.3", "user": "U1"}
                    ],
                }
            if url.endswith("chat.postMessage"):
                self.assertEqual(
                    (body["channel"], body["thread_ts"], body["text"]), ("C1", "12.3", "Exact")
                )
                return {"ok": True, "ts": "22.3"}
            return {
                "items": [
                    {
                        "id": "c1",
                        "summary": "Lunch",
                        "attendees": [
                            {
                                "self": True,
                                "email": "me@example.com",
                                "responseStatus": "needsAction",
                            }
                        ],
                    },
                    {
                        "id": "c2",
                        "summary": "Already accepted",
                        "attendees": [{"self": True, "responseStatus": "accepted"}],
                    },
                ]
            }

        with (
            patch.dict(
                os.environ,
                {
                    "WORKBOARD_SLACK_TOKEN": "test",
                    "WORKBOARD_REPLY_SLACK_TOKEN": "test",
                    "WORKBOARD_GOOGLE_TOKEN": "test",
                },
            ),
            patch.object(connections, "request", side_effect=read),
            patch.object(delivery, "request", side_effect=read),
        ):
            connections.poll(self.db, "slack", "C1", "Work", "owner", None)
            connections.poll(self.db, "calendar", "primary", "Work", "owner", None)
            cards = store.records(self.db, "cards")
            self.assertEqual(len(cards), 2)
            slack = next(c for c in cards if c["source"] == "Slack")
            self.assertEqual(
                delivery.send(self.act(slack, "send", draft="Exact")["handoff"])["outcome"],
                "Sent Slack reply 22.3",
            )

    def test_github_notifications_use_repo_scoped_read(self):
        pages = [
            [
                {
                    "subject": {
                        "url": "https://api.github.com/repos/one/two/pulls/12",
                        "type": "PullRequest",
                        "title": "Review API",
                    },
                    "reason": "review_requested",
                    "id": "7",
                    "updated_at": "2026-01-01",
                }
            ]
        ]
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps(pages)
            (event,) = intake.github_events("one/two")
            self.assertIn("repos/one/two/notifications?per_page=100", run.call_args.args[0])
            self.assertEqual(event["link"], "https://github.com/one/two/pull/12")


if __name__ == "__main__":
    unittest.main()
