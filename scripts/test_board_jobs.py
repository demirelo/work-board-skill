#!/usr/bin/env python3
"""Tests for board_jobs.py. Run: python3 -I scripts/test_board_jobs.py"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("board_jobs", HERE / "board_jobs.py")
bj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bj)

ME, OTHER = "local_aaaa", "local_bbbb"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def job(jid, **f):
    base = {"id": jid, "stage": "working", "updatedAt": "2026-11-30T11:00:00Z",
            "sessionId": ME, "lastChange": "Started Sol round 1", "waitingOn": "Sol"}
    base.update(f)
    return base


def ids(out, key):
    return sorted(j["id"] for j in out[key])


class Lint(unittest.TestCase):
    def test_clean_job_has_no_problem(self):
        out = bj.lint([job("p-a")], ME, NOW)
        self.assertEqual(out["problems"], 0)

    def test_unknown_stage_is_flagged(self):
        out = bj.lint([job("p-a", stage="fix round 2 queued"), job("p-b", stage="running")], ME, NOW)
        self.assertEqual(ids(out, "unknown_stage"), ["p-a", "p-b"])

    def test_known_stage_is_not_flagged(self):
        stages = ["needs-answer", "needs-review", "needs-merge", "blocked", "failed", "working",
                  "ci", "review", "pr", "queued", "waiting-others", "backlog", "done"]
        out = bj.lint([job("p-%d" % i, stage=s) for i, s in enumerate(stages)], ME, NOW)
        self.assertEqual(out["unknown_stage"], [])

    def test_stale_and_abandoned_split_by_age(self):
        out = bj.lint([job("p-13h", updatedAt="2026-11-29T23:00:00Z"),
                       job("p-8d", updatedAt="2026-11-22T12:00:00Z")], ME, NOW)
        self.assertEqual(ids(out, "stale"), ["p-13h"])
        self.assertEqual(ids(out, "abandoned"), ["p-8d"])

    def test_done_and_backlog_are_never_stale(self):
        out = bj.lint([job("p-d", stage="done", updatedAt="2026-10-01T00:00:00Z"),
                       job("p-b", stage="backlog", updatedAt="2026-10-01T00:00:00Z")], ME, NOW)
        self.assertEqual(out["stale"] + out["abandoned"], [])

    def test_missing_owner_and_missing_last_change(self):
        j = job("p-a"); del j["sessionId"]; del j["lastChange"]
        out = bj.lint([j], ME, NOW)
        self.assertEqual(ids(out, "no_owner"), ["p-a"])
        self.assertEqual(ids(out, "no_last_change"), ["p-a"])

    def test_future_time_is_flagged(self):
        out = bj.lint([job("p-a", updatedAt="2026-11-30T13:00:00Z")], ME, NOW)
        self.assertEqual(ids(out, "future_time"), ["p-a"])

    def test_mine_lists_only_my_jobs_with_a_problem(self):
        out = bj.lint([job("p-ok"), job("p-old", updatedAt="2026-11-20T00:00:00Z"),
                       job("p-other", sessionId=OTHER, updatedAt="2026-11-20T00:00:00Z")], ME, NOW)
        self.assertEqual(ids(out, "mine"), ["p-old"])
        self.assertEqual(ids(out, "sweep_card"), ["p-other"])

    def test_sweep_card_takes_abandoned_jobs_of_others_and_orphans(self):
        orphan = job("p-orphan", updatedAt="2026-11-20T00:00:00Z"); del orphan["sessionId"]
        out = bj.lint([orphan, job("p-fresh-other", sessionId=OTHER)], ME, NOW)
        self.assertEqual(ids(out, "sweep_card"), ["p-orphan"])

    def test_prefix_filter(self):
        out = bj.lint([job("house-a", stage="x"), job("touch-b", stage="x")], ME, NOW, {"house"})
        self.assertEqual(ids(out, "unknown_stage"), ["house-a"])


class Cli(unittest.TestCase):
    def test_cli_reads_out_dir_and_exits_1_on_problems(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p-a.json"
            p.write_text(json.dumps({"stage": "running", "updatedAt": "2026-11-30T11:00:00Z",
                                     "sessionId": ME, "lastChange": "x"}))
            r = subprocess.run([sys.executable, "-I", str(HERE / "board_jobs.py"), "lint", "--dir", d,
                                "--me", ME, "--now", "2026-11-30T12:00:00Z"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertEqual([j["id"] for j in json.loads(r.stdout)["unknown_stage"]], ["p-a"])

    def test_cli_accepts_artifactdata_wrapped_docs(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "p-a.json").write_text(json.dumps({"id": "p-a", "version": 3, "data": job("p-a")}))
            r = subprocess.run([sys.executable, "-I", str(HERE / "board_jobs.py"), "lint", "--dir", d,
                                "--me", ME, "--now", "2026-11-30T12:00:00Z"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_unreadable_file_is_a_problem_and_other_jobs_are_still_checked(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "p-a.json").write_text(json.dumps(job("p-a", stage="running")))
            (Path(d) / "p-b.json").write_text("{broken")
            (Path(d) / "p-c.json").write_text("[]")
            r = subprocess.run([sys.executable, "-I", str(HERE / "board_jobs.py"), "lint", "--dir", d,
                                "--me", ME, "--now", "2026-11-30T12:00:00Z"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stderr)
            out = json.loads(r.stdout)
            self.assertEqual(out["unreadable"], ["p-b.json", "p-c.json"])
            self.assertEqual(ids(out, "unknown_stage"), ["p-a"])
            self.assertEqual(out["problems"], 3)

    def test_missing_folder_and_bad_time_are_errors_not_a_clean_board(self):
        with tempfile.TemporaryDirectory() as d:
            for args in (["--dir", d + "/missing"], ["--dir", d, "--now", "yesterday"]):
                r = subprocess.run([sys.executable, "-I", str(HERE / "board_jobs.py"), "lint", *args],
                                   capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)


if __name__ == "__main__":
    unittest.main()
