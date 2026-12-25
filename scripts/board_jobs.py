#!/usr/bin/env python3
"""Lint the board's job records so stale and malformed jobs cannot pile up.

Read the jobs with ArtifactData (action list, collection "jobs", a new empty
out_dir), then run:

    python3 -I board_jobs.py lint --dir <out_dir>/jobs --me <your session id> [--prefix <project>]

It prints JSON and exits 1 when any job has a problem, or 2 for bad input:
  unknown_stage   stage not in the schema (the page files it in the wrong group)
  future_time     updatedAt ahead of the clock (a guessed time)
  stale           open and not updated for 12 h to 7 days
  abandoned       open and not updated for 7 days or more
  no_owner        no sessionId, so no session will ever close it
  no_last_change  no lastChange line, so the user cannot see what changed
  unreadable      files that hold no JSON object: read the jobs again
  mine            your own jobs with any problem: fix them now
  sweep_card      abandoned jobs of other sessions and ownerless stale jobs:
                  put them on one needs card, never close them silently
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

STAGES = {"needs-answer", "needs-review", "needs-merge", "blocked", "failed", "working",
          "ci", "review", "pr", "queued", "waiting-others", "backlog", "done"}
CLOSED = {"done", "backlog"}
STALE = timedelta(hours=12)
ABANDONED = timedelta(days=7)
FUTURE = timedelta(minutes=5)


def parse_time(v):
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def prefix_of(j):
    p = j.get("project") or (j["id"].split("-")[0] if "-" in j["id"] else "other")
    return str(p).lower()


def lint(jobs, me, now, prefixes=None):
    keys = ("unknown_stage", "future_time", "stale", "abandoned", "no_owner", "no_last_change",
            "mine", "sweep_card")
    out = {k: [] for k in keys}
    for j in sorted(jobs, key=lambda x: x["id"]):
        if prefixes and prefix_of(j) not in prefixes:
            continue
        row = {"id": j["id"], "stage": j.get("stage"), "updatedAt": j.get("updatedAt"),
               "sessionId": j.get("sessionId"), "title": j.get("title")}
        hits = []
        stage = j.get("stage")
        if stage not in STAGES:
            hits.append("unknown_stage")
        t = parse_time(j.get("updatedAt"))
        open_ = stage not in CLOSED
        if t and t - now > FUTURE:
            hits.append("future_time")
        age = (now - t) if t else None
        if open_ and (age is None or age >= ABANDONED):
            hits.append("abandoned")
        elif open_ and age > STALE:
            hits.append("stale")
        if open_ and not j.get("sessionId"):
            hits.append("no_owner")
        if open_ and not j.get("lastChange"):
            hits.append("no_last_change")
        for h in hits:
            out[h].append(row)
        if not hits:
            continue
        owner = j.get("sessionId")
        if owner == me:
            out["mine"].append(dict(row, problems=hits))
        elif ("abandoned" in hits) or (not owner and "stale" in hits):
            out["sweep_card"].append(dict(row, problems=hits))
    out["problems"] = sum(len(out[k]) for k in keys[:6])
    return out


def load(d):
    """Return the jobs, and the names of the files that hold no readable job."""
    jobs, unreadable = [], []
    for f in sorted(Path(d).glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict):
            unreadable.append(f.name)
            continue
        data = doc.get("data") if isinstance(doc.get("data"), dict) else doc
        jobs.append(dict(data, id=str(doc.get("id") or data.get("id") or f.stem)))
    return jobs, unreadable


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("lint")
    lp.add_argument("--dir", required=True)
    lp.add_argument("--me", default="")
    lp.add_argument("--prefix", action="append", default=[])
    lp.add_argument("--now", default=None)
    a = ap.parse_args(argv)
    now = parse_time(a.now) if a.now else datetime.now(timezone.utc)
    if now is None:
        print(f"--now is not an ISO time: {a.now}", file=sys.stderr)
        return 2
    # Without this, a mistyped folder looks like a board with no problems.
    if not Path(a.dir).is_dir():
        print(f"not a directory: {a.dir}", file=sys.stderr)
        return 2
    jobs, unreadable = load(a.dir)
    out = lint(jobs, a.me, now, {p.lower() for p in a.prefix} or None)
    out["unreadable"] = unreadable
    out["problems"] += len(unreadable)
    print(json.dumps(out, indent=1))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
