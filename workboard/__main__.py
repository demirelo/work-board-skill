"""Start the local work board or exchange records with it."""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing, nullcontext
from pathlib import Path

from scripts.board_jobs import STAGES

from . import (
    connections,
    discussion,
    intake,
    server,
    session_links,
    steering,
    store,
    tasks,
    triage,
    worker,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = Path.home() / ".work-board" / "board.sqlite3"


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def event_flags(parser):
    parser.add_argument("--owner", default="local-inbox", help="Stable pickup owner for new events")
    parser.add_argument("--project", default="Personal")
    parser.add_argument("--engine", choices=["rules", "claude", "codex"], default="rules")
    parser.add_argument("--model", help="Model for Claude Code or Codex CLI")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db", default=os.environ.get("WORK_BOARD_DB", str(DEFAULT_DB)), help="SQLite board file"
    )
    subs = parser.add_subparsers(dest="cmd", required=True)
    start = subs.add_parser("serve", help="Open the local review workspace")
    start.add_argument("--port", type=int, default=8765)
    start.add_argument("--demo", action="store_true", help="Use a temporary board with sample data")
    start.add_argument(
        "--watch", type=Path, metavar="DIRECTORY", help="Import new or changed source files"
    )
    start.add_argument(
        "--github",
        metavar="OWNER/REPO",
        help="Read this repository’s notifications every two minutes",
    )
    for name, metavar in [
        ("gmail", "SEARCH"),
        ("slack", "CHANNEL_ID"),
        ("calendar", "CALENDAR_ID"),
    ]:
        start.add_argument(
            "--" + name, metavar=metavar, help="Poll this source while the board runs"
        )
    start.add_argument(
        "--send-replies", action="store_true", help="Enable explicit Gmail and Slack reply delivery"
    )
    event_flags(start)
    read = subs.add_parser("ingest", help="Read source files, stdin or GitHub notifications")
    read.add_argument("files", nargs="*", type=Path)
    read.add_argument("--github", metavar="OWNER/REPO")
    event_flags(read)
    subs.add_parser("list", help="Print the board as JSON")
    get = subs.add_parser("get", help="Read a card and its current version")
    get.add_argument("id")
    thread = subs.add_parser(
        "thread", help="Read a decision with its source thread in intake order"
    )
    thread.add_argument("id")
    ask = subs.add_parser("ask", help="Ask the owning agent a question on an open card")
    ask.add_argument("id")
    ask.add_argument("--text", required=True)
    ask.add_argument("--request-id", help="Reusable UUID for idempotent intake")
    directions = subs.add_parser("directions", help="Read directions queued for this exact session")
    directions.add_argument("--owner", required=True)
    ack = subs.add_parser(
        "direction-ack", help="Acknowledge a direction and optionally attach a reply"
    )
    ack.add_argument("id")
    ack.add_argument("--owner", required=True)
    ack.add_argument("--reply")
    subs.add_parser(
        "claude-hook", help="Return queued context to an existing Claude Code UserPromptSubmit hook"
    )
    session = subs.add_parser(
        "session", help="Register or refresh the exact owner session for card pickup"
    )
    session.add_argument("id", help="Use this same ID as the card owner")
    session.add_argument(
        "--harness", required=True, help="For example codex, claude or antigravity"
    )
    session.add_argument("--label", required=True)
    session.add_argument("--project", required=True)
    session.add_argument("--url", help="An exact existing session link copied from its harness")
    subs.add_parser("sessions", help="List registered owner sessions and their last contact")
    questions = subs.add_parser("questions", help="Read unanswered card questions for an owner")
    questions.add_argument("--owner", required=True)
    reply = subs.add_parser("reply", help="Answer a card question without recording a decision")
    reply.add_argument("id", help="Question ID")
    reply.add_argument("--owner", required=True)
    reply.add_argument("--text", required=True)
    review = subs.add_parser("review", help="Answer or manage a card at its current version")
    review.add_argument("id")
    review.add_argument("--version", required=True, type=int)
    review.add_argument(
        "action", choices=["approve", "dismiss", "undo", "snooze", "review", "draft"]
    )
    review.add_argument("--answer", default="")
    review.add_argument("--note", default="")
    review.add_argument("--draft")
    review.add_argument("--seen", help="Latest event ID from the thread you reviewed")
    review.add_argument("--minutes", type=int, default=60)
    for command in ("next", "claim", "complete"):
        cmd = subs.add_parser(command)
        cmd.add_argument("--owner", required=True)
        if command != "next":
            cmd.add_argument("id")
            cmd.add_argument("--version", required=True, type=int)
        if command == "complete":
            cmd.add_argument("--key", required=True)
            cmd.add_argument("--outcome", required=True)
    work = subs.add_parser("work", help="Deliver approved handoffs to a local executable")
    work.add_argument("--owner", required=True)
    work.add_argument("--handler", type=Path, required=True)
    work.add_argument("--once", action="store_true", help="Drain ready items and exit")
    job = subs.add_parser("job", help="Write a versioned job from JSON on stdin")
    job.add_argument("id")
    job.add_argument("--version", type=int, required=True)
    health = subs.add_parser("heartbeat", help="Record a pickup check")
    health.add_argument("--owner", required=True)
    health.add_argument("--note", required=True)
    backup = subs.add_parser("backup", help="Copy a consistent board snapshot to a new file")
    backup.add_argument("path", type=Path)
    return parser.parse_args()


def seed(db):
    owners = {"Northstar": "sample-release", "Studio": "sample-studio", "Atlas": "demo-agent"}
    for event in intake.read_file(ROOT / "examples/inbox.json"):
        intake.ingest(db, event, "Personal", owners.get(event.get("project"), "demo-agent"))
    job = dict(
        project="Atlas",
        title="Verify the checkout fix",
        stage="ci",
        sessionId="demo-agent",
        lastChange="The preview build passed.",
        nextAction="Run the checkout suite.",
        waitingOn="Checkout CI",
        updatedAt=store.timestamp(),
    )
    store.write(db, "jobs", "atlas-checkout", job, 0)
    tasks.seed_demo(db)
    seed_sessions(db)


def seed_sessions(db):
    for key, harness, label, project in [
        ("demo-agent", "codex", "Checkout review", "Atlas"),
        ("sample-studio", "antigravity", "Partner walkthrough", "Studio"),
        ("sample-release", "claude", "Release notes", "Northstar"),
    ]:
        if not db.execute("SELECT 1 FROM sessions WHERE id=?", (key,)).fetchone():
            discussion.register(db, key, harness, label, project)


def write_job(db, args):
    record = json.load(sys.stdin)
    if not isinstance(record, dict):
        raise ValueError("Expected a job object.")
    with store.transaction(db):
        data = store.read(db, "jobs", args.id) if args.version else {}
        data.update(record)
        data["lastChange"] = intake.text(record, "lastChange", 2000, True)
        for field in ("title", "sessionId", "stage"):
            intake.text(data, field, 500, True)
        if data["stage"] not in STAGES:
            raise ValueError("Unknown job stage.")
        data["updatedAt"] = store.timestamp()
        return store.write(db, "jobs", args.id, data, args.version)


def execute(db, args):
    if args.cmd == "ingest":
        runner = triage.model_triage(args.engine, args.model) if args.engine != "rules" else None
        streams = [intake.read_file(f) for f in args.files]
        if args.github:
            streams.append(intake.github_events(args.github))
        if not streams:
            streams.append(intake.adapt_json(json.load(sys.stdin)))
        return intake.consume(
            db, (event for stream in streams for event in stream), args.project, args.owner, runner
        )
    if args.cmd == "list":
        return store.state(db)
    if args.cmd == "get":
        return store.read(db, "cards", args.id)
    if args.cmd == "thread":
        return {
            **store.thread_context(db, args.id),
            "conversation": discussion.history(db, args.id),
        }
    if args.cmd == "ask":
        row, _ = discussion.ask(db, args.id, args.request_id or uuid.uuid4().hex, args.text)
        return row
    if args.cmd == "directions":
        return steering.pending(db, args.owner)
    if args.cmd == "direction-ack":
        return steering.acknowledge(db, args.id, args.owner, args.reply)
    if args.cmd == "claude-hook":
        return steering.claude_context(db, json.load(sys.stdin))
    if args.cmd == "session":
        return discussion.register(db, args.id, args.harness, args.label, args.project, args.url)
    if args.cmd == "sessions":
        return session_links.listed(db)
    if args.cmd == "questions":
        return discussion.pending(db, args.owner)
    if args.cmd == "reply":
        return discussion.answer(db, args.id, args.owner, args.text)
    if args.cmd == "next":
        current = store.now()
        return [
            dict(id=c["id"], version=c["version"], question=c["question"])
            for c in store.records(db, "cards")
            if store.ready(c, args.owner, current)
        ]
    if args.cmd == "review":
        params = {k: v for k, v in vars(args).items() if v is not None}
        return store.update_card(db, args.id, args.version, args.action, params, via="chat")
    if args.cmd in ("claim", "complete"):
        return store.pickup(
            db,
            args.id,
            args.version,
            args.owner,
            args.cmd,
            getattr(args, "key", ""),
            getattr(args, "outcome", ""),
        )
    if args.cmd == "work":
        handler = args.handler.expanduser().resolve(strict=True)
        if not handler.is_file() or not os.access(handler, os.X_OK):
            raise ValueError("Choose an executable handler.")
        if not worker.run(db, args.owner, handler, args.once):
            raise ValueError("Delivery needs reconciliation. See History for the claimed item.")
        return {"ok": True}
    if args.cmd == "job":
        return write_job(db, args)
    if args.cmd == "heartbeat":
        row = dict(
            owner=store.text_value(args.owner, "owner", 200, True),
            note=store.text_value(args.note, "note", 120, True),
            checkedAt=store.timestamp(),
        )
        store.set_setting(db, "heartbeat", json.dumps(row))
        return row
    if args.cmd == "backup":
        # Exclusive creation prevents overwriting a live board or an earlier backup.
        fd = os.open(args.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(args.path)) as dest:
                db.backup(dest)
        except BaseException:
            args.path.unlink()
            raise
        return {"path": str(args.path)}


def main():
    args = arguments()
    demo = getattr(args, "demo", False)
    remote = {
        name: getattr(args, name) for name in connections.PROVIDERS if getattr(args, name, None)
    }
    if demo and (args.watch or args.github or remote or args.send_replies):
        raise ValueError("Use a persistent board for connected sources.")
    if getattr(args, "watch", None) and not args.watch.is_dir():
        raise ValueError("Choose an existing watch directory.")
    with tempfile.TemporaryDirectory(prefix="work-board-") if demo else nullcontext() as tmp:
        path = Path(tmp) / "demo.sqlite3" if demo else Path(args.db).expanduser().resolve()
        with closing(store.connect(path)) as db:
            store.initialize(db)
            if demo:
                seed(db)
            if args.cmd != "serve":
                print_json(execute(db, args))
                return
        runner = triage.model_triage(args.engine, args.model) if args.engine != "rules" else None
        server.serve(
            path,
            args.port,
            "demo" if demo else "local",
            args.watch,
            args.github,
            args.project,
            args.owner,
            args.engine,
            runner,
            remote,
            args.send_replies,
            args.model,
        )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"work-board: {exc}")
