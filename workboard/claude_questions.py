"""Import the explicit question from Claude's next-step box for a linked session."""

import re
import sqlite3

from . import intake, store

WRAP_UP = "mcp__ccd_turn__wrap_up"


def receipt(message):
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": message,
        }
    }


def existing_card(db, owner, project, question, labels, recap):
    # An explicit pointer also covers a native box that paraphrases the richer local card.
    pointer = re.search(r"(?m)^Work Board decision: (ev-[0-9a-f]{32})[ \t]*$", recap)
    pointer_id = pointer[1] if pointer else ""
    rows = db.execute(
        "SELECT id,data,version FROM cards WHERE json_extract(data,'$.sessionId')=? "
        "AND json_extract(data,'$.project')=? AND json_extract(data,'$.kind')='decision' "
        "AND (id=? OR (json_extract(data,'$.status')='open' AND json_extract(data,'$.question')=? "
        "AND json_extract(data,'$.body')=?)) ORDER BY (id=?) DESC",
        (owner, project, pointer_id, question, recap, pointer_id),
    )
    for row in rows:
        if row["id"] == pointer_id:
            return row["id"]
        options = store.unpack(row)["options"]
        if [c["label"] if isinstance(c, dict) else c for c in options] == labels:
            return row["id"]
    return None


def capture(db, owner, event):
    form = event.get("tool_input")
    if (
        not isinstance(form, dict)
        or not isinstance(form.get("ask"), str)
        or not form["ask"].strip()
    ):
        return {}
    result = event.get("tool_response")
    if isinstance(result, dict) and (result.get("isError") or result.get("is_error")):
        return {}
    try:
        with store.transaction(db):
            session = db.execute(
                "SELECT label,project FROM sessions WHERE id=? AND harness='claude' "
                "AND NOT EXISTS (SELECT 1 FROM session_lifecycle WHERE owner=? AND archivedAt IS NOT NULL)",
                (owner, owner),
            ).fetchone()
            if not session:
                return {}
            tool_id = store.text_value(event.get("tool_use_id"), "tool use ID", 220, True)
            event_id = owner + "/" + tool_id
            cursor = "claude:wrap-up:" + event_id
            saved = db.execute("SELECT value FROM cursors WHERE key=?", (cursor,)).fetchone()
            if saved:
                card_id = saved["value"]
            else:
                question = store.text_value(form["ask"], "question", 1200, True)
                recap = store.text_value(form.get("recap", ""), "recap")
                choices = intake.options(form.get("actions", []))
                labels = [c["label"] if isinstance(c, dict) else c for c in choices]
                card_id = existing_card(db, owner, session["project"], question, labels, recap)
                if not card_id:
                    payload = {
                        "source": "Claude Code",
                        "eventId": event_id,
                        "kind": "decision",
                        "title": question[:500],
                        "question": question,
                        "options": choices,
                        "body": recap,
                        "session": session["label"],
                    }
                    card_id, _ = intake.ingest(db, payload, session["project"], owner)
                db.execute("INSERT INTO cursors(key,value) VALUES(?,?)", (cursor, card_id))
        return receipt(
            f"Local Work Board card {card_id} holds this question. Check this board for its answer."
        )
    except (ValueError, sqlite3.Error):
        return receipt(
            "Work Board could not record this next-step question. Post it with the linked session's local ingest command and verify the card ID."
        )
