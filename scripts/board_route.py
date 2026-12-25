#!/usr/bin/env python3
"""Decide which board answers belong to this session.

One board serves many sessions, and the board's wake-up comment reaches all
of them. A session's title changes, so ownership is decided on the session
id, and by this script instead of by reading names.

  board_route.py whoami
  board_route.py route --dir <needs dump> [--me ID] [--name TITLE ...]
                       [--prefix PROJECT ...] [--grace MIN] [--now ISO]
  board_route.py comment --text "For session ... (card x): answer"
                       [--dir <needs dump>] [--me ID] [--name TITLE ...]
                       [--prefix PROJECT ...]

`route` reads the JSON files that ArtifactData wrote with `out_dir`
(collection "needs") and prints one JSON object. The files hold no version:
take each card's `version` from the ArtifactData result for `if_version`.

  act      answered cards this session must act on now
  claimed  cards another session is acting on (leave them)
  wait     another session's cards, answered less than --grace minutes ago
  forward  another session's cards past the grace time: tell the owner
  unowned  cards with no owner that this session has no claim to
  unreadable  files that hold no card: an answer can be in them, so read
              the board again into a new out_dir

Exit code 0 always for a valid run; 2 for bad input.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ID_ENV = ("CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_CODE_SESSION_ID")
# The turn may start with a host header, and a title may itself end in
# brackets, so search anywhere and accept only a real session id as the id.
SESSION_ID = r"(?:local_[A-Za-z0-9-]+|[0-9a-f]{8}-[0-9a-f-]{27})"
COMMENT_RE = re.compile(
    r"For session (?P<name>.*?)(?: \[(?P<id>" + SESSION_ID + r")\])?: Board decision on ",
    re.S,
)
CARD_RE = re.compile(r"\(card (?P<card>[A-Za-z0-9_.~:@+-]+)\)")
CLAIM_STALE_MIN = 30


def my_id(explicit=None, env=os.environ):
    if explicit:
        return explicit
    for key in ID_ENV:
        if env.get(key):
            return env[key]
    return ""


def norm(text):
    return " ".join(str(text or "").split()).casefold()


def project_of(card):
    if card.get("project"):
        return norm(card["project"])
    return norm(str(card.get("id", "")).split("-", 1)[0])


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def owner(card, me, names, prefixes):
    """Return 'me', 'other' or 'none' for one card."""
    sid = str(card.get("sessionId") or "").strip()
    if sid:
        return "me" if me and sid == me else "other"
    name = norm(card.get("session"))
    if name:
        return "me" if name in names else "other"
    return "me" if project_of(card) in prefixes else "none"


def minutes_since(card, field, now):
    when = parse_time(card.get(field))
    return None if when is None else (now - when).total_seconds() / 60


def classify(card, me, names, prefixes, now, grace):
    """Return (bucket, reason) for an answered card that is not picked up."""
    who = owner(card, me, names, prefixes)
    claimer = str(card.get("claimedBy") or "").strip()
    claim_age = minutes_since(card, "claimedAt", now)
    live_claim = claimer and (claim_age is None or claim_age < CLAIM_STALE_MIN)
    if live_claim and claimer != me:
        return "claimed", f"claimed by {claimer}"
    if who == "me" or (claimer and claimer == me):
        return "act", "your card"
    if who == "none":
        return "unowned", "no session and not your project"
    age = minutes_since(card, "answeredAt", now)
    if age is not None and age < grace:
        return "wait", f"owner has {int(grace - age)} min left"
    if card.get("forwardedAt"):
        return "wait", f"already forwarded by {card.get('forwardedBy') or 'a session'}"
    return "forward", "owner did not pick it up"


def load_cards(folder, unreadable=None):
    """Read the cards. Names of files that hold no card go in `unreadable`."""
    unreadable = [] if unreadable is None else unreadable
    cards = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict):
            unreadable.append(path.name)
            continue
        data = doc.get("data") if isinstance(doc.get("data"), dict) else doc
        card = dict(data)
        card.setdefault("id", path.stem)
        cards.append(card)
    return cards


def route(cards, me, names, prefixes, now, grace):
    out = {"me": me, "act": [], "claimed": [], "wait": [], "forward": [], "unowned": []}
    for card in cards:
        # Old cards have no pickedUp field at all; they were closed in chat.
        if card.get("status") != "answered" or card.get("pickedUp") is not False:
            continue
        bucket, reason = classify(card, me, names, prefixes, now, grace)
        out[bucket].append({
            "id": card["id"],
            "session": card.get("session") or "",
            "sessionId": card.get("sessionId") or "",
            "answer": card.get("answer") or "",
            "note": card.get("note") or "",
            "answeredVia": card.get("answeredVia") or "",
            "reason": reason,
        })
    return out


def comment(text, me, names, prefixes, cards=None):
    """Say whether a board wake-up comment is for this session.

    The card record decides when it is at hand. The text alone decides only
    as a fallback, and an addressed comment never falls back to the prefix.
    """
    found = CARD_RE.search(text or "")
    card_id = found.group("card") if found else ""
    head = COMMENT_RE.search(text or "")
    record = next((c for c in cards or [] if c.get("id") == card_id), None)
    if record is not None:
        mine = owner(record, me, names, prefixes) == "me"
        to = record.get("sessionId") or record.get("session") or ""
        basis = "card record"
    elif head:
        sid, name = head.group("id") or "", norm(head.group("name"))
        mine = (bool(me) and sid == me) if sid else name in names
        to = sid or head.group("name").strip()
        basis = "comment address"
    elif "For session" in (text or ""):
        mine, to, basis = False, "", "address not readable"
    else:
        mine = bool(card_id) and norm(card_id.split("-", 1)[0]) in prefixes
        to, basis = "", "no address: project prefix"
    return {"card": card_id, "addressedTo": to, "mine": mine, "basis": basis,
            "do": "act" if mine else "nothing now; the pickup forwards it if the owner stays silent"}


def stale_dump(folder, now=None):
    """A reused out_dir holds cards from an earlier pickup; refuse it."""
    times = [p.stat().st_mtime for p in Path(folder).glob("*.json")]
    if not times:
        return ""
    if max(times) - min(times) > 120:
        return "the folder holds files from more than one read; use a new empty out_dir"
    if now is not None and now - max(times) > 600:
        return "the files are older than 10 minutes; read the board again into a new out_dir"
    return ""


def main(argv=None, env=os.environ):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    for name in ("route", "comment"):
        p = sub.add_parser(name)
        p.add_argument("--me")
        p.add_argument("--name", action="append", default=[])
        p.add_argument("--prefix", action="append", default=[])
        if name == "route":
            p.add_argument("--dir", required=True)
            p.add_argument("--grace", type=float, default=15)
            p.add_argument("--now")
        else:
            p.add_argument("--text", required=True)
            p.add_argument("--dir", help="needs dump that holds the card (decides on the record)")
    args = parser.parse_args(argv)

    me = my_id(getattr(args, "me", None), env)
    if args.cmd == "whoami":
        if not me:
            print("no session id in the environment; use get_session \"self\"", file=sys.stderr)
            return 2
        print(me)
        return 0
    names = {norm(n) for n in args.name if norm(n)}
    prefixes = {norm(p) for p in args.prefix if norm(p)}
    if not me and not names:
        print("give --me or --name: without an identity every card looks foreign", file=sys.stderr)
        return 2
    if args.cmd == "comment":
        cards = load_cards(args.dir) if args.dir and Path(args.dir).is_dir() else None
        print(json.dumps(comment(args.text, me, names, prefixes, cards), indent=1))
        return 0
    if not Path(args.dir).is_dir():
        print(f"not a directory: {args.dir}", file=sys.stderr)
        return 2
    problem = stale_dump(args.dir, None if args.now else datetime.now(timezone.utc).timestamp())
    if problem:
        print(f"refused: {problem}", file=sys.stderr)
        return 2
    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    if now is None:
        print(f"--now is not an ISO time: {args.now}", file=sys.stderr)
        return 2
    unreadable = []
    out = route(load_cards(args.dir, unreadable), me, names, prefixes, now, args.grace)
    out["unreadable"] = unreadable
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
