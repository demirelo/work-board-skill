#!/usr/bin/env python3
"""Tests for board_route.py. Run: python3 -I scripts/test_board_route.py"""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "board_route", Path(__file__).resolve().parent / "board_route.py")
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)

ME, OTHER = "local_aaaa", "local_bbbb"
NOW = datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc)


def card(cid, **fields):
    base = {"id": cid, "status": "answered", "answeredVia": "board",
            "pickedUp": False, "answeredAt": "2026-11-24T09:58:00Z", "answer": "Yes"}
    base.update(fields)
    return base


def run(cards, names=(), prefixes=(), me=ME, grace=15):
    out = br.route(cards, me, {br.norm(n) for n in names},
                   {br.norm(p) for p in prefixes}, NOW, grace)
    return {k: [c["id"] for c in v] for k, v in out.items() if k != "me"}


class Route(unittest.TestCase):
    def test_own_id_acts(self):
        self.assertEqual(run([card("acme-a", sessionId=ME)])["act"], ["acme-a"])

    def test_other_id_same_project_does_not_act(self):
        # The reported failure: two sessions in one project, same prefix.
        got = run([card("acme-a", sessionId=OTHER, session="Acme - main")],
                  names=["Acme - main"], prefixes=["acme"])
        self.assertEqual(got["act"], [])
        self.assertEqual(got["wait"], ["acme-a"])

    def test_id_wins_over_a_reused_title(self):
        got = run([card("acme-a", sessionId=OTHER, session="Same title")],
                  names=["Same title"])
        self.assertEqual(got["act"], [])

    def test_legacy_name_match(self):
        got = run([card("acme-a", session="acme   - main")], names=["Acme - main"])
        self.assertEqual(got["act"], ["acme-a"])

    def test_legacy_other_name_is_not_taken_by_prefix(self):
        got = run([card("acme-a", session="Worker low-prio")], prefixes=["acme"])
        self.assertEqual(got["act"], [])

    def test_no_session_falls_back_to_project(self):
        got = run([card("gamma-x"), card("beta-y", project="Beta")],
                  prefixes=["beta"])
        self.assertEqual(got["act"], ["beta-y"])
        self.assertEqual(got["unowned"], ["gamma-x"])

    def test_forward_after_grace_once(self):
        old = "2026-11-24T09:30:00Z"
        got = run([card("acme-a", sessionId=OTHER, answeredAt=old),
                   card("acme-b", sessionId=OTHER, answeredAt=old,
                        forwardedAt="2026-11-24T09:50:00Z", forwardedBy="local_cccc")])
        self.assertEqual(got["forward"], ["acme-a"])
        self.assertEqual(got["wait"], ["acme-b"])

    def test_claim_by_other_blocks_even_my_card(self):
        got = run([card("acme-a", sessionId=ME, claimedBy=OTHER,
                        claimedAt="2026-11-24T09:55:00Z")])
        self.assertEqual(got["act"], [])
        self.assertEqual(got["claimed"], ["acme-a"])

    def test_stale_claim_expires(self):
        got = run([card("acme-a", sessionId=ME, claimedBy=OTHER,
                        claimedAt="2026-11-24T09:00:00Z")])
        self.assertEqual(got["act"], ["acme-a"])

    def test_adopted_card_is_mine(self):
        got = run([card("acme-a", sessionId=OTHER, claimedBy=ME,
                        claimedAt="2026-11-24T09:59:00Z")])
        self.assertEqual(got["act"], ["acme-a"])

    def test_chat_answer_for_owner_is_visible(self):
        got = run([card("acme-a", sessionId=ME, answeredVia="chat")])
        self.assertEqual(got["act"], ["acme-a"])

    def test_picked_up_open_and_old_cards_are_skipped(self):
        old = card("acme-c", sessionId=ME)
        del old["pickedUp"]
        got = run([card("acme-a", sessionId=ME, pickedUp=True),
                   card("acme-b", sessionId=ME, status="open"), old])
        self.assertEqual(sum(len(v) for v in got.values()), 0)


class Comment(unittest.TestCase):
    TEXT = 'For session Acme - main [local_bbbb]: Board decision on "Merge?" (card acme-merge-1): Yes'

    def test_other_id_is_not_mine(self):
        got = br.comment(self.TEXT, ME, {br.norm("Acme - main")}, {"acme"})
        self.assertFalse(got["mine"])
        self.assertEqual(got["card"], "acme-merge-1")

    def test_own_id_is_mine(self):
        self.assertTrue(br.comment(self.TEXT, OTHER, set(), set())["mine"])

    def test_old_format_uses_name(self):
        text = 'For session Acme - main: Board decision on "Merge?" (card acme-merge-1): Yes'
        self.assertTrue(br.comment(text, ME, {br.norm("Acme - main")}, set())["mine"])
        self.assertFalse(br.comment(text, ME, {br.norm("Beta")}, {"acme"})["mine"])

    def test_host_header_does_not_open_the_prefix_path(self):
        # The real turn starts with a header; same project, other session.
        text = "[Artifact comment sent to Claude] " + self.TEXT
        got = br.comment(text, ME, {br.norm("Acme")}, {"acme"})
        self.assertFalse(got["mine"])
        self.assertEqual(got["addressedTo"], OTHER)
        self.assertTrue(br.comment(text, OTHER, set(), set())["mine"])

    def test_title_that_ends_in_brackets_is_not_an_id(self):
        text = 'For session Ask Kim ... [54a337]: Board decision on "Q?" (card acme-x): Yes'
        self.assertTrue(br.comment(text, ME, {br.norm("Ask Kim ... [54a337]")}, set())["mine"])
        self.assertFalse(br.comment(text, "54a337", set(), {"acme"})["mine"])

    def test_unreadable_address_is_never_mine(self):
        text = 'For session X Board decision (card acme-x): Yes'
        self.assertFalse(br.comment(text, ME, set(), {"acme"})["mine"])

    def test_card_record_decides(self):
        text = 'Board decision on "Q?" (card acme-x): Yes'
        cards = [card("acme-x", sessionId=OTHER)]
        self.assertFalse(br.comment(text, ME, set(), {"acme"}, cards)["mine"])
        self.assertTrue(br.comment(text, OTHER, set(), set(), cards)["mine"])

    def test_no_address_uses_prefix(self):
        text = 'Board decision on "Merge?" (card acme-merge-1): Yes'
        self.assertTrue(br.comment(text, ME, set(), {"acme"})["mine"])
        self.assertFalse(br.comment(text, ME, set(), {"beta"})["mine"])


class Cli(unittest.TestCase):
    def test_reads_artifactdata_dump_and_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            flat = {k: v for k, v in card("x", sessionId=ME).items() if k != "id"}
            Path(tmp, "acme-a.json").write_text(json.dumps(flat))
            Path(tmp, "acme-b.json").write_text(json.dumps({"version": 7, "data": flat}))
            self.assertEqual([c["id"] for c in br.load_cards(tmp)], ["acme-a", "acme-b"])
        self.assertEqual(br.my_id(None, {"CLAUDE_CODE_HOST_SESSION_ID": "local_x",
                                         "CLAUDE_CODE_SESSION_ID": "y"}), "local_x")

    def test_unreadable_files_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "acme-a.json").write_text("{broken")
            Path(tmp, "acme-b.json").write_text("[]")
            unreadable = []
            self.assertEqual(br.load_cards(tmp, unreadable), [])
            self.assertEqual(unreadable, ["acme-a.json", "acme-b.json"])

    def test_reused_folder_is_refused(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            flat = {k: v for k, v in card("x", sessionId=ME).items() if k != "id"}
            for name in ("acme-a", "acme-b"):
                Path(tmp, name + ".json").write_text(json.dumps(flat))
            self.assertEqual(br.main(["route", "--dir", tmp, "--me", ME], env={}), 0)
            old = Path(tmp, "acme-a.json").stat().st_mtime - 3600
            os.utime(Path(tmp, "acme-a.json"), (old, old))
            self.assertEqual(br.main(["route", "--dir", tmp, "--me", ME], env={}), 2)

    def test_no_identity_is_an_error(self):
        self.assertEqual(br.main(["route", "--dir", "."], env={}), 2)


if __name__ == "__main__":
    unittest.main()
