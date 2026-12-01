"""Questions provide context for a decision. Only the review flow can approve it."""

import uuid
from contextlib import closing
from subprocess import SubprocessError

from . import session_links, store, triage


def register(db, key, harness, label, project, url=None):
    key = store.text_value(key, "session ID", 180, True)
    harness = store.text_value(harness, "harness", 64, True).lower()
    label = store.text_value(label, "session label", 160, True)
    project = store.text_value(project, "project", 160, True)
    with store.transaction(db):
        existing = db.execute("SELECT harness FROM sessions WHERE id=?", (key,)).fetchone()
        if existing and existing["harness"] != harness:
            raise store.Conflict("This session ID belongs to another harness.")
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,project=excluded.project,seenAt=excluded.seenAt",
            (key, harness, label, project, store.timestamp()),
        )
        if url is not None:
            target = session_links.destination(harness, key, url)
            db.execute("INSERT OR REPLACE INTO session_links VALUES(?,?)", (key, target))
        return dict(db.execute("SELECT * FROM sessions WHERE id=?", (key,)).fetchone())


def history(db, card):
    return [
        dict(row)
        for row in db.execute("SELECT * FROM questions WHERE card=? ORDER BY askedAt,id", (card,))
    ]


def ask(db, card_id, request_id, question, engine="owner", draft=None):
    request_id = uuid.UUID(store.text_value(request_id, "question ID", 36, required=True)).hex
    question = store.text_value(question, "question", 2000, required=True)
    if engine not in ("owner", "claude", "codex"):
        raise ValueError("Choose the card owner, Claude, or Codex.")
    with store.transaction(db):
        card = store.read(db, "cards", card_id)
        previous = db.execute("SELECT * FROM questions WHERE id=?", (request_id,)).fetchone()
        if previous:
            if (previous["card"], previous["question"], previous["engine"]) != (
                card_id,
                question,
                engine,
            ):
                raise store.Conflict("This question ID is already in use.")
            return dict(previous), False
        if card["status"] != "open":
            raise store.Conflict("This decision has closed.")
        draft = store.text_value(
            card.get("draft", "") if draft is None else draft, "draft", preserve=True
        )
        db.execute(
            "INSERT INTO questions(id,card,owner,engine,question,askedAt,draft) VALUES (?,?,?,?,?,?,?)",
            (request_id, card_id, card["sessionId"], engine, question, store.timestamp(), draft),
        )
        return dict(
            db.execute("SELECT * FROM questions WHERE id=?", (request_id,)).fetchone()
        ), True


def pending(db, owner):
    return [
        dict(row)
        for row in db.execute(
            "SELECT q.* FROM questions q JOIN cards c ON c.id=q.card "
            "WHERE q.owner=? AND q.engine='owner' AND q.answer IS NULL AND q.error IS NULL "
            "AND json_extract(c.data,'$.status')='open' ORDER BY q.askedAt,q.id",
            (owner,),
        )
    ]


def answer(db, key, owner, text, engine="owner"):
    text = store.text_value(text, "reply", 8000, required=True)
    with store.transaction(db):
        row = db.execute("SELECT * FROM questions WHERE id=?", (key,)).fetchone()
        if not row or row["owner"] != owner or row["engine"] != engine:
            raise store.Conflict("This question belongs to another responder.")
        if row["answer"] is not None and row["answer"] != text:
            raise store.Conflict("This question already has a reply.")
        if row["answer"] is None:
            db.execute(
                "UPDATE questions SET answer=?,answeredAt=?,error=NULL WHERE id=?",
                (text, store.timestamp(), key),
            )
        return dict(db.execute("SELECT * FROM questions WHERE id=?", (key,)).fetchone())


def answer_with_model(path, message, model=None):
    with closing(store.connect(path)) as db:
        try:
            thread = store.thread_context(db, message["card"])
            card = next(c for c in thread["events"] if c["id"] == message["card"])
            prior = [
                {"question": q["question"], "answer": q["answer"]}
                for q in history(db, card["id"])
                if q["answer"] and q["askedAt"] <= message["askedAt"]
            ]
            context = {
                "decision": {
                    k: card.get(k)
                    for k in (
                        "project",
                        "source",
                        "sender",
                        "question",
                        "body",
                        "reason",
                        "options",
                        "blocks",
                        "destination",
                        "recommendFirst",
                    )
                },
                "thread": [
                    {k: event.get(k) for k in ("sender", "title", "body")}
                    for event in thread["events"][-5:]
                ],
                "draft": message["draft"],
                "conversation": prior[-8:],
                "question": message["question"],
            }
            result = triage.model_chat(message["engine"], model)(context)
            answer(db, message["id"], message["owner"], result["answer"], message["engine"])
        except (KeyError, ValueError, OSError, SubprocessError) as exc:
            error = (
                str(exc)
                if isinstance(exc, ValueError)
                else "The responder did not finish. Ask again to retry."
            )
            db.execute(
                "UPDATE questions SET error=? WHERE id=? AND answer IS NULL", (error, message["id"])
            )
