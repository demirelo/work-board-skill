"""Directions addressed to an existing native session."""

import shlex
import sys
import uuid
from pathlib import Path

from . import discussion, store


def posting_command(db, path, owner):
    """Build the exact command for this linked session and its registered project."""
    session = db.execute("SELECT project FROM sessions WHERE id=?", (owner,)).fetchone()
    if not session:
        raise ValueError("Choose a linked session.")
    root = Path(__file__).resolve().parents[1]
    command = shlex.join(
        [
            sys.executable,
            "-m",
            "workboard",
            "--db",
            str(Path(path).resolve()),
            "ingest",
            "--owner=" + owner,
            "--project=" + session["project"],
        ]
    )
    return f"cd {shlex.quote(str(root))} && {command}"


def posting_instructions(db, path, owner):
    root = Path(__file__).resolve().parents[1]
    return (
        "Use this local Work Board for this session's new decision questions. "
        "This destination takes priority over a saved Claude artifact for this session. "
        "When you need the user's decision, post one card to the local Inbox with the choices and your recommendation. "
        f"Follow {root / 'references' / 'local-board.md'}. Run this command with the decision JSON on stdin:\n"
        f"{posting_command(db, path, owner)}\n"
        'Include source, a stable eventId, "kind": "decision", title, question, and options. '
        "Reuse the eventId on retry. Check directions and answers with the same database and owner."
    )


def send(db, request):
    key = uuid.UUID(str(request["requestId"])).hex
    owner = store.text_value(request["owner"], "session ID", 180, True)
    text = store.text_value(request["text"], "direction", 8000, True)
    with store.transaction(db):
        if not db.execute("SELECT 1 FROM sessions WHERE id=?", (owner,)).fetchone():
            raise ValueError("Link the owning session first.")
        row = db.execute("SELECT * FROM directions WHERE id=?", (key,)).fetchone()
        if row:
            if (row["owner"], row["text"]) != (owner, text):
                raise store.Conflict("This direction ID already belongs to another message.")
            return dict(row)
        if db.execute(
            "SELECT 1 FROM session_lifecycle WHERE owner=? AND archivedAt IS NOT NULL", (owner,)
        ).fetchone():
            raise store.Conflict("Restore this session before sending a new direction.")
        db.execute(
            "INSERT INTO directions(id,owner,text,createdAt) VALUES(?,?,?,?)",
            (key, owner, text, store.timestamp()),
        )
        return dict(db.execute("SELECT * FROM directions WHERE id=?", (key,)).fetchone())


def pending(db, owner):
    return [
        dict(row)
        for row in db.execute(
            "SELECT * FROM directions WHERE owner=? AND receivedAt IS NULL ORDER BY createdAt,id",
            (owner,),
        )
    ]


def acknowledge(db, key, owner, reply=None):
    if reply is not None:
        reply = store.text_value(reply, "reply", 8000, True)
    with store.transaction(db):
        current = db.execute(
            "SELECT * FROM directions WHERE id=? AND owner=?", (key, owner)
        ).fetchone()
        if not current:
            raise store.Conflict("This direction belongs to another session.")
        if reply and current["reply"] and reply != current["reply"]:
            raise store.Conflict("This direction already has a reply.")
        now = store.timestamp()
        db.execute(
            "UPDATE directions SET receivedAt=COALESCE(receivedAt,?),reply=COALESCE(reply,?),repliedAt=COALESCE(repliedAt,?) WHERE id=?",
            (now, reply, now if reply else None, key),
        )
        return dict(db.execute("SELECT * FROM directions WHERE id=?", (key,)).fetchone())


def claude_context(db, event):
    """UserPromptSubmit is scoped by the session ID supplied by Claude Code."""
    if event.get("hook_event_name") != "UserPromptSubmit":
        return {}
    owner = store.text_value(event["session_id"], "native session ID", 180, True)
    cwd = Path(store.text_value(event["cwd"], "workspace", 4096, True))
    existing = db.execute("SELECT project,label FROM sessions WHERE id=?", (owner,)).fetchone()
    discussion.register(
        db,
        owner,
        "claude",
        existing["label"] if existing else cwd.name or "Claude Code",
        existing["project"] if existing else cwd.name or "Personal",
    )
    messages = pending(db, owner)
    questions = discussion.pending(db, owner)
    if not messages and not questions:
        return {}
    lines = [
        "Work Board has messages for this session. A direction stays queued until you acknowledge it with direction-ack. Reply to a card question with reply. Keep unanswered decisions open."
    ]
    lines.extend(f"Direction {m['id']}: {m['text']}" for m in messages[:20])
    lines.extend(f"Card {q['card']}, question {q['id']}: {q['question']}" for q in questions[:20])
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": "\n".join(lines),
        }
    }
