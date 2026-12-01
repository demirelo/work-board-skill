"""Adapt source events to decision cards. Source content stays separate from approvals."""

import json
import mailbox
import re
import subprocess
from contextlib import closing, nullcontext
from email import policy
from email.parser import BytesParser
from pathlib import Path

from . import store

MAX_INPUT = 16 * 1024 * 1024


def email_event(message):
    body = message.get_body(preferencelist=("plain",))
    content = body.get_content() if body else ""
    references = re.findall(
        r"<[^<>\s]+>", str(message.get("References") or message.get("In-Reply-To") or "")
    )
    return dict(
        source="Email",
        eventId=str(
            message.get("Message-ID")
            or store.digest([str(message.get("From")), str(message.get("Date")), content])
        ),
        title=str(message.get("Subject") or "Email"),
        body=str(content)[:24000],
        sender=str(message.get("From") or ""),
        destination=str(message.get("Reply-To") or message.get("From") or ""),
        thread=references[0] if references else str(message.get("Message-ID") or ""),
    )


def calendar_events(raw):
    lines = re.sub(r"\r?\n[ \t]", "", raw).splitlines()
    event = None
    for line in lines:
        if line.strip() == "BEGIN:VEVENT":
            event = {}
        elif line.strip() == "END:VEVENT" and event is not None:
            uid = event.get("UID")
            if not uid:
                raise ValueError("Calendar event needs a UID.")
            instance = [uid, event.get("RECURRENCE-ID", ""), event.get("SEQUENCE", "0")]
            yield dict(
                source="Calendar",
                eventId=store.digest(instance),
                thread=uid,
                title=event.get("SUMMARY") or "Calendar invitation",
                body="\n".join(
                    filter(
                        None,
                        [event.get("DTSTART"), event.get("LOCATION"), event.get("DESCRIPTION")],
                    )
                ),
                sender=event.get("ORGANIZER", "").removeprefix("mailto:"),
                link=event.get("URL", ""),
                destination=uid,
            )
            event = None
        elif event is not None and ":" in line:
            name, value = line.split(":", 1)
            event[name.partition(";")[0].upper()] = re.sub(
                r"\\([nN,;\\])", lambda m: "\n" if m[1].lower() == "n" else m[1], value
            )
    if event is not None:
        raise ValueError("Incomplete calendar event.")


def adapt_json(data):
    if isinstance(data, list):
        for item in data:
            yield from adapt_json(item)
    elif not isinstance(data, dict):
        raise ValueError("Expected an event object.")
    elif data.get("type") == "event_callback":
        event = data.get("event") or {}
        if event.get("type") not in ("message", "app_mention") or event.get("subtype") in (
            "message_changed",
            "message_deleted",
        ):
            return
        team, channel, ts = data.get("team_id"), event.get("channel"), event.get("ts")
        if not all(isinstance(x, str) and x for x in (team, channel, ts)):
            raise ValueError("Slack event needs a team, channel, and timestamp.")
        body = text(event, "text", required=True)
        yield dict(
            source="Slack",
            eventId=f"{team}/{channel}/{ts}",
            title=body.splitlines()[0][:160],
            body=body,
            sender=event.get("user") or "Slack",
            destination=f"{team}/{channel}",
            thread=event.get("thread_ts") or ts,
            link=f"https://app.slack.com/archives/{channel}/p{ts.replace('.', '')}",
        )
    else:
        yield data


def read_file(path):
    path = Path(path)
    if path.stat().st_size > MAX_INPUT:
        raise ValueError("Split files larger than 16 MiB.")
    suffix = path.suffix.lower()
    if suffix == ".eml":
        yield email_event(BytesParser(policy=policy.default).parsebytes(path.read_bytes()))
    elif suffix == ".mbox":
        with closing(
            mailbox.mbox(
                path, factory=lambda f: BytesParser(policy=policy.default).parse(f), create=False
            )
        ) as messages:
            for message in messages:
                yield email_event(message)
    elif suffix == ".ics":
        yield from calendar_events(path.read_text(encoding="utf-8-sig"))
    elif suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                yield from adapt_json(json.loads(line))
    elif suffix == ".json":
        yield from adapt_json(json.loads(path.read_text(encoding="utf-8-sig")))
    else:
        raise ValueError("Use .eml, .mbox, .ics, .json, or .jsonl.")


def github_events(repo):
    """Explicitly scoped GitHub notifications. gh handles its own authentication."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Use OWNER/REPO.")
    result = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", f"repos/{repo}/notifications?per_page=100"],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise ValueError("GitHub read failed. Check gh auth status and repository access.")
    for page in json.loads(result.stdout):
        for row in page:
            subject = row["subject"]
            resource = subject.get("url") or ""
            link = f"https://github.com/{repo}"
            match = re.fullmatch(
                r"https://api\.github\.com/repos/[^/]+/[^/]+/(pulls|issues|commits)/([\w-]+)",
                resource,
            )
            if match:
                kind = {"pulls": "pull", "issues": "issues", "commits": "commit"}[match[1]]
                link += f"/{kind}/{match[2]}"
            yield dict(
                source="GitHub",
                eventId=row["id"] + "/" + row["updated_at"],
                project=repo,
                title=subject["title"],
                body=f"{subject['type']} · {row['reason'].replace('_', ' ')}",
                thread=row["id"],
                link=link,
                destination=repo,
            )


def text(data, field, limit=24000, required=False):
    return store.text_value(data.get(field, ""), field, limit, required)


def options(values):
    if not isinstance(values, list) or len(values) > 6:
        raise ValueError("Use up to six choices.")
    result = []
    for value in values:
        if isinstance(value, dict):
            result.append(
                dict(label=text(value, "label", 240, True), detail=text(value, "detail", 1200))
            )
        else:
            result.append(store.text_value(value, "option", 240, True))
    return result


def classify(event):
    content = event["title"] + "\n" + event["body"]
    urgent = re.search(r"\b(urgent|blocking|blocked|outage|failed|asap)\b", content, flags=re.I)
    ask = re.search(
        r"\?|\b(please|approve|approval|review|confirm|request|invitation|rsvp|can you|could you)\b",
        content,
        flags=re.I,
    )
    decision = (
        urgent or ask or event["source"] == "Calendar" or "question" in event or "draft" in event
    )
    return dict(
        kind="decision" if decision else "fyi",
        priority="now" if urgent else "today" if decision else "later",
        reason="The source mentions a blocker."
        if urgent
        else "The source asks for a decision."
        if decision
        else "No direct request detected.",
        question=event["title"],
        options=["Approve draft"] if event.get("draft") else [],
        draft="",
    )


def ingest(db, data, project, owner, runner=None, provider=None):
    if not isinstance(data, dict):
        raise ValueError("Expected an event object.")
    source = text(data, "source", 80, True)
    event_id = text(data, "eventId", 500, True)
    project = store.text_value(data.get("project", project), "project", 160, True)
    owner = store.text_value(owner, "owner", 200, True)
    key = "ev-" + store.digest([source, project, event_id])[:32]
    if db.execute("SELECT 1 FROM cards WHERE id=?", (key,)).fetchone():
        return key, False
    event = dict(
        source=source,
        eventId=event_id,
        title=text(data, "title", 500, True),
        body=text(data, "body"),
        sender=text(data, "sender", 600),
        destination=text(data, "destination", 600),
        thread=text(data, "thread", 600),
        link=text(data, "link", 3000),
        project=project,
    )
    for field in ("question", "draft"):
        if data.get(field):
            event[field] = text(data, field)
    decision = classify(event)
    if runner:
        examples = store.writing_examples(db, store.scope(event))
        decision.update(
            runner({**event, "writingExamples": examples}) if examples else runner(event)
        )
    # Trusted producers can submit pre-triaged events. Never import lifecycle or claim fields.
    for field in ("priority", "kind", "question", "reason", "options", "draft"):
        if field in data:
            decision[field] = data[field]
    if decision["priority"] not in store.PRIORITIES or decision["kind"] not in (
        "decision",
        "fyi",
        "noise",
    ):
        raise ValueError("Invalid kind or priority.")
    for field in ("question", "reason", "draft"):
        decision[field] = text(
            decision, field, 24000 if field == "draft" else 1200, field != "draft"
        )
    decision["options"] = options(decision["options"])
    card = dict(**event)
    if data.get("blocks"):
        card["blocks"] = text(data, "blocks", 1000)
    if data.get("recommendFirst") is True and decision["options"]:
        card["recommendFirst"] = True
    if data.get("evidenceQuote"):
        quote = text(data, "evidenceQuote", 1000)
        if quote and quote in event["body"]:
            card["evidenceQuote"] = quote
    card.update(
        decision,
        sessionId=owner,
        session=text(data, "session", 200) or owner,
        status="open",
        askedAt=store.timestamp(),
        triage="model" if runner else "rules",
    )
    if provider in ("gmail", "slack") and event["destination"] and event["thread"]:
        card["replyProvider"] = provider
    # A native question can also link its source receipt in the caller's transaction.
    with nullcontext() if db.in_transaction else store.transaction(db):
        try:
            created = store.write(db, "cards", key, card, 0)
        except store.Conflict:
            return key, False
        store.index_thread(db, created)
    return key, True


def consume(db, events, project, owner, runner=None, provider=None):
    count = dict(added=0, duplicates=0, ids=[])
    for event in events:
        key, added = ingest(db, event, project, owner, runner, provider)
        count["ids"].append(key)
        count["added" if added else "duplicates"] += 1
    return count
