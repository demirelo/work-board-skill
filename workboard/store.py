"""Local board state. Every review and pickup transition is one SQLite transaction."""

import hashlib
import json
import os
import sqlite3
import uuid

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.board_route import parse_time

from . import session_links

PRIORITIES = ("now", "today", "later")
UNDO_SECONDS = 30


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc)


def timestamp(when=None):
    return (when or now()).astimezone(timezone.utc).isoformat(timespec="microseconds")


def digest(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def connect(path, *, check_same_thread=True):
    path = Path(path).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.close(fd)
    db = sqlite3.connect(
        path, timeout=15, isolation_level=None, check_same_thread=check_same_thread
    )
    db.row_factory = sqlite3.Row
    return db


def initialize(db):
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS session_links (owner TEXT PRIMARY KEY, url TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS directions (id TEXT PRIMARY KEY, owner TEXT NOT NULL, text TEXT NOT NULL, createdAt TEXT NOT NULL, receivedAt TEXT, reply TEXT, repliedAt TEXT);
        CREATE INDEX IF NOT EXISTS direction_owner ON directions(owner,createdAt);
        CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, harness TEXT NOT NULL, label TEXT NOT NULL, project TEXT NOT NULL, seenAt TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS t3_follow_cursors (folder TEXT PRIMARY KEY, environment TEXT NOT NULL, at TEXT NOT NULL, afterId TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS t3_delivery (id TEXT PRIMARY KEY, status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS session_launches (id TEXT PRIMARY KEY, digest TEXT NOT NULL, harness TEXT NOT NULL, folder TEXT NOT NULL, project TEXT NOT NULL, label TEXT NOT NULL, state TEXT NOT NULL, owner TEXT);
        CREATE TABLE IF NOT EXISTS session_lifecycle (owner TEXT PRIMARY KEY, archivedAt TEXT, version INTEGER NOT NULL, nativeArchived INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS session_imports (owner TEXT PRIMARY KEY, folder TEXT NOT NULL, observedAt TEXT NOT NULL, pickupAt TEXT, signature TEXT);
        CREATE TABLE IF NOT EXISTS session_folders (harness TEXT NOT NULL, folder TEXT NOT NULL, project TEXT NOT NULL, PRIMARY KEY(harness,folder));
        CREATE TABLE IF NOT EXISTS session_exclusions (harness TEXT NOT NULL, folder TEXT NOT NULL, owner TEXT NOT NULL, PRIMARY KEY(harness,folder,owner));
        CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS task_ops (id TEXT PRIMARY KEY, digest TEXT NOT NULL, result INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS workspaces (id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE);
        CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback (card TEXT PRIMARY KEY, scope TEXT NOT NULL, vote INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS examples (card TEXT PRIMARY KEY, scope TEXT NOT NULL, draft TEXT NOT NULL, saved TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cursors (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS thread_items (
            sequence INTEGER PRIMARY KEY, card TEXT NOT NULL UNIQUE, thread_key TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS thread_order ON thread_items(thread_key, sequence);
        CREATE TABLE IF NOT EXISTS questions (
            id TEXT PRIMARY KEY, card TEXT NOT NULL, owner TEXT NOT NULL, engine TEXT NOT NULL,
            question TEXT NOT NULL, askedAt TEXT NOT NULL, draft TEXT NOT NULL,
            answer TEXT, answeredAt TEXT, error TEXT
        );
        CREATE INDEX IF NOT EXISTS question_order ON questions(card, askedAt);
    """)
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        with transaction(db):
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                old = sorted(records(db, "cards"), key=lambda c: (c.get("askedAt", ""), c["id"]))
                for card in old:
                    index_thread(db, card, advance=False)
                set_setting(db, "boardId", uuid.uuid4().hex)
                db.execute("PRAGMA user_version=1")


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def unpack(row):
    return {**json.loads(row["data"]), "id": row["id"], "version": row["version"]}


def records(db, table):
    return [unpack(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]


def read(db, table, key):
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
    if row is None:
        raise KeyError(key)
    return unpack(row)


def index_thread(db, card, advance=True):
    """Index a source event in its writer's transaction. Names alone never link threads."""
    thread = card.get("thread")
    source = card.get("source")
    channel = card.get("destination", "") if source in ("Slack", "GitHub") else ""
    group = (
        digest([card.get("project"), source, card.get("sessionId"), channel, thread])
        if thread
        else card["id"]
    )
    if advance and thread:
        siblings = db.execute(
            "SELECT c.id, c.data FROM cards c JOIN thread_items t ON t.card=c.id WHERE t.thread_key=?",
            (group,),
        )
        open_ids = [
            (row["id"],) for row in siblings if json.loads(row["data"]).get("status") == "open"
        ]
        db.executemany("UPDATE cards SET version=version+1 WHERE id=?", open_ids)
    db.execute("INSERT INTO thread_items(card,thread_key) VALUES (?,?)", (card["id"], group))


def thread_context(db, key):
    """Return events in intake order, with the review version from the same snapshot."""
    rows = db.execute(
        """SELECT c.* FROM thread_items t JOIN cards c ON c.id=t.card
           WHERE t.thread_key=(SELECT thread_key FROM thread_items WHERE card=?)
           ORDER BY t.sequence""",
        (key,),
    )
    events = [unpack(row) for row in rows]
    if not events:
        raise KeyError(key)
    current = next(c for c in events if c["id"] == key)
    return {
        "card": key,
        "version": current["version"],
        "latestEventId": events[-1]["eventId"],
        "events": events,
    }


def write(db, table, key, data, version):
    """Create with version zero, or replace the exact version the caller saw."""
    payload = json.dumps({k: v for k, v in data.items() if k not in ("id", "version")})
    if version == 0:
        cur = db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?,1,?)", (key, payload))
    else:
        cur = db.execute(
            f"UPDATE {table} SET version=version+1,data=? WHERE id=? AND version=?",
            (payload, key, version),
        )
    if cur.rowcount != 1:
        raise Conflict("This item changed. Review the latest version.")
    return read(db, table, key)


def settings(db):
    return dict(db.execute("SELECT key,value FROM settings"))


def set_setting(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))


def scope(card):
    return json.dumps(
        [card.get("project") or "Personal", card.get("source") or "Agent"], ensure_ascii=False
    )


def rules(db):
    return [
        dict(
            examples=writing_examples(db, row["scope"]),
            scope=json.loads(row["scope"]),
            approvals=row["yes"],
            dismissals=row["no"],
            weight=max(-3, min(3, row["yes"] - row["no"])),
        )
        for row in db.execute(
            "SELECT scope, sum(vote=1) AS yes, sum(vote=-1) AS no FROM feedback GROUP BY scope ORDER BY scope"
        )
    ]


def writing_examples(db, group):
    return [
        row[0]
        for row in db.execute(
            "SELECT draft FROM examples WHERE scope=? ORDER BY saved DESC LIMIT 2", (group,)
        )
    ]


def forget(db, group):
    with transaction(db):
        db.execute("DELETE FROM examples WHERE scope=?", (json.dumps(group, ensure_ascii=False),))
        db.execute("DELETE FROM feedback WHERE scope=?", (json.dumps(group, ensure_ascii=False),))


def view(card, when):
    if card.get("status") == "answered":
        return "history"
    until = parse_time(card.get("snoozedUntil"))
    if until and until > when:
        return "snoozed"
    return "reference" if card.get("kind") in ("fyi", "noise") else "inbox"


def can_reconcile(card, when):
    claimed = parse_time(card.get("claimedAt"))
    return bool(
        card.get("claimedBy")
        and not card.get("pickedUp")
        and (card.get("deliveryError") or (claimed and when - claimed >= timedelta(minutes=5)))
    )


def reconcile(db, key, version, resolution, evidence, when=None):
    when = when or now()
    evidence = text_value(evidence, "delivery evidence", 1000, required=True)
    if resolution not in ("confirmed", "unsent"):
        raise ValueError("Choose confirmed or unsent.")
    with transaction(db):
        card = read(db, "cards", key)
        if card["version"] != version or not can_reconcile(card, when):
            raise Conflict("The claim changed. Check its current state.")
        if resolution == "unsent":
            fields = (
                "source",
                "eventId",
                "project",
                "sessionId",
                "session",
                "title",
                "question",
                "body",
                "sender",
                "destination",
                "thread",
                "link",
                "draft",
                "options",
                "priority",
                "reason",
                "replyProvider",
                "triage",
                "blocks",
                "recommendFirst",
                "evidenceQuote",
            )
            fresh = {field: card[field] for field in fields if field in card}
            fresh.update(
                kind="decision", status="open", askedAt=timestamp(when), previousDecision=key
            )
            card["newReview"] = "review-" + uuid.uuid4().hex
            reopened = write(db, "cards", card["newReview"], fresh, 0)
            index_thread(db, reopened)
        card.update(
            resolution=resolution,
            pickedUp=True,
            pickedUpAt=timestamp(when),
            pickedUpBy="board owner",
            outcome=("Confirmed delivery. " if resolution == "confirmed" else "Confirmed unsent. ")
            + evidence,
        )
        return write(db, "cards", key, card, version)


def state(db, when=None):
    when = when or now()
    prefs = rules(db)
    weights = {tuple(rule["scope"]): rule["weight"] for rule in prefs}
    cards = records(db, "cards")
    threads = {row["card"]: row for row in db.execute("SELECT * FROM thread_items")}
    conversations = {}
    for row in db.execute(
        "SELECT q.id,q.card,q.engine,q.question,q.askedAt,q.answer,q.answeredAt,q.error,t.status AS nativeDelivery FROM questions q LEFT JOIN t3_delivery t ON t.id=('question:' || q.id) ORDER BY q.askedAt,q.id"
    ):
        conversations.setdefault(row["card"], []).append(dict(row))
    for card in cards:
        if card["id"] in conversations:
            card["questions"] = conversations[card["id"]]
        thread = threads.get(card["id"])
        if thread:
            card.update(threadKey=thread["thread_key"], sequence=thread["sequence"])
        card["view"] = view(card, when)
        card["canReconcile"] = can_reconcile(card, when)
        card["weight"] = weights.get(tuple(json.loads(scope(card))), 0)

    def order(card):
        priority = card.get("priority", "today")
        return (
            PRIORITIES.index(priority) if priority in PRIORITIES else 1,
            -card["weight"],
            card.get("askedAt") or "",
            card["id"],
        )

    from .session_lifecycle import work

    jobs = records(db, "jobs")
    directions = [
        dict(row)
        for row in db.execute(
            "SELECT d.*,t.status AS nativeDelivery FROM directions d LEFT JOIN t3_delivery t ON t.id=('direction:' || d.id) ORDER BY createdAt,d.id"
        )
    ]
    workload = work(cards, jobs, directions)
    sessions = session_links.listed(db)
    for s in sessions:
        s["work"] = workload.get(s["id"], {})
    return dict(
        cards=sorted(cards, key=order),
        jobs=jobs,
        tasks=records(db, "tasks"),
        directions=directions,
        sessions=sessions,
        rules=prefs,
        settings=settings(db),
        time=timestamp(when),
    )


def text_value(value, field, limit=24000, required=False, preserve=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Invalid {field}.")
    return value if preserve else value.strip()


def update_card(db, key, version, action, params, when=None, via="board"):
    when = when or now()
    with transaction(db):
        card = read(db, "cards", key)
        if card["version"] != version:
            raise Conflict("This item changed. Review the latest version.")
        status = card.get("status", "open")
        if action == "undo":
            if (
                status != "answered"
                or card.get("claimedBy")
                or when >= (parse_time(card.get("undoUntil")) or when)
            ):
                raise Conflict("The undo period has ended.")
            for field in (
                "answer",
                "note",
                "answeredAt",
                "answeredVia",
                "pickedUp",
                "handoff",
                "undoUntil",
                "pickedUpAt",
                "outcome",
                "decision",
                "approvalId",
            ):
                card.pop(field, None)
            card["status"] = "open"
            db.execute("DELETE FROM feedback WHERE card=?", (key,))
            db.execute("DELETE FROM examples WHERE card=?", (key,))
        elif status != "open":
            raise Conflict("This decision is already recorded.")
        elif action == "draft":
            card["draft"] = text_value(params.get("draft"), "draft", required=True, preserve=True)
        elif action == "snooze":
            if "draft" in params:
                card["draft"] = text_value(params["draft"], "draft", preserve=True)
            minutes = params.get("minutes", 60)
            if type(minutes) is not int or not 1 <= minutes <= 10080:
                raise ValueError("Choose 1 minute to 7 days.")
            card["snoozedUntil"] = timestamp(when + timedelta(minutes=minutes))
        elif action == "review":
            card["kind"] = "decision"
            card.pop("snoozedUntil", None)
        elif action in ("approve", "dismiss", "send"):
            approve = action != "dismiss"
            if action == "send" and (
                card.get("replyProvider") not in ("slack", "gmail")
                or not text_value(params.get("draft", ""), "draft")
                or params.get("note")
            ):
                raise ValueError(
                    "A native reply requires an eligible source, an exact draft, and no agent note."
                )
            answer = (
                text_value(params.get("answer", ""), "answer", required=approve)
                if approve
                else "Dismissed"
            )
            draft = (
                text_value(params.get("draft", card.get("draft", "")), "draft", preserve=True)
                if approve
                else ""
            )
            note = text_value(params.get("note", ""), "note") if approve else ""
            if approve and card.get("draft") and not draft.strip():
                raise ValueError("Enter a draft before approval.")
            if approve and draft and params.get("remember") is True:
                db.execute(
                    "INSERT OR REPLACE INTO examples VALUES (?,?,?,?)",
                    (key, scope(card), draft[:2000], timestamp(when)),
                )
            if approve and draft:
                card["draft"] = draft
            card.update(
                status="answered",
                answer=answer,
                note=note,
                answeredVia=via,
                answeredAt=timestamp(when),
                decision=action,
                pickedUp=not approve,
                undoUntil=timestamp(when + timedelta(seconds=UNDO_SECONDS)),
            )
            if approve:
                context = thread_context(db, key)
                if "seen" in params and params["seen"] != context["latestEventId"]:
                    raise Conflict("A new message arrived. Review the thread before you approve.")
                # A unique approval identity also distinguishes undo followed by a new approval.
                payload = dict(
                    approvalId=str(uuid.uuid4()),
                    reviewedVersion=version,
                    seenEventId=context["latestEventId"],
                    card=key,
                    owner=card["sessionId"],
                    source=card["source"],
                    eventId=card["eventId"],
                    project=card["project"],
                    destination=card.get("destination", ""),
                    thread=card.get("thread", ""),
                    link=card.get("link", ""),
                    question=card["question"],
                    answer=answer,
                    draft=draft,
                    note=note,
                )
                payload["delivery"] = "reply" if action == "send" else "agent"
                payload["provider"] = card.get("replyProvider", "")
                card["handoff"] = {**payload, "key": digest(payload)}
            else:
                card.update(outcome="Dismissed", pickedUpAt=timestamp(when))
            db.execute(
                "INSERT OR REPLACE INTO feedback VALUES (?,?,?)",
                (key, scope(card), 1 if approve else -1),
            )
        else:
            raise ValueError("Unknown review action.")
        return write(db, "cards", key, card, version)


def ready(card, owner, when, delivery="agent"):
    return (
        card.get("decision") in ("approve", "send")
        and card.get("handoff", {}).get("delivery", "agent") == delivery
        and not card.get("pickedUp")
        and not card.get("claimedBy")
        and card.get("sessionId") == owner
        and parse_time(card["undoUntil"]) <= when
    )


def pickup(
    db, key, version, owner, action, handoff_key="", outcome="", when=None, delivery="agent"
):
    when = when or now()
    with transaction(db):
        card = read(db, "cards", key)
        if card["version"] != version or card.get("sessionId") != owner:
            raise Conflict("The owner or version does not match.")
        packet = card.get("handoff", {})
        if not packet or digest({k: v for k, v in packet.items() if k != "key"}) != packet["key"]:
            raise Conflict("The approval does not match the handoff.")
        if action == "claim" and ready(card, owner, when, delivery):
            card.update(claimedBy=owner, claimedAt=timestamp(when))
        elif (
            action == "complete"
            and card.get("claimedBy") == owner
            and not card.get("pickedUp")
            and packet["key"] == handoff_key
        ):
            card.pop("deliveryError", None)
            card.update(
                pickedUp=True,
                pickedUpBy=owner,
                pickedUpAt=timestamp(when),
                outcome=text_value(outcome, "outcome", 2000, required=True),
            )
        else:
            raise Conflict("The handoff is unavailable or its approval key does not match.")
        return write(db, "cards", key, card, version)
