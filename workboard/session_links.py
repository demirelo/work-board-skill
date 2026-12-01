"""Exact session destinations. A CLI resume command can create another client."""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID

from . import t3

TOKEN = r"[A-Za-z0-9_-]{1,180}"
CLOUD_ID = r"(?:session_|cse_)[A-Za-z0-9_-]{1,160}"


def native_id(value):
    try:
        normalized = str(UUID(value))
        return normalized if normalized == value.lower() else None
    except (ValueError, AttributeError):
        return None


def destination(harness, owner, supplied=None):
    if not supplied:
        key = native_id(owner)
        if harness == "codex" and key:
            return "codex://threads/" + key
        if harness == "claude" and re.fullmatch(CLOUD_ID, owner):
            return "https://claude.ai/code/" + owner
        return ""
    if not isinstance(supplied, str) or len(supplied) > 2048 or any(ord(c) < 33 for c in supplied):
        raise ValueError("Invalid session link.")
    if harness == "t3":
        env = t3.link_environment(supplied, owner)
        if env:
            return t3.url(env, owner)
        raise ValueError("Paste the T3 Code link for this thread.")
    u = urlsplit(supplied)
    query = parse_qsl(u.query, keep_blank_values=True, strict_parsing=True) if u.query else []
    if not u.fragment:
        if harness == "codex" and u.scheme == "codex" and u.netloc == "threads":
            key = native_id(u.path[1:])
            if (
                key
                and (not native_id(owner) or native_id(owner) == key)
                and (
                    not query
                    or len(query) == 1
                    and query[0][0] == "hostId"
                    and re.fullmatch(r"[\w.:-]{1,160}", query[0][1])
                )
            ):
                return "codex://threads/" + key + ("?" + urlencode(query) if query else "")
        if harness == "claude" and u.netloc == "claude.ai":
            if (
                u.scheme in ("https", "claude")
                and not query
                and u.path.startswith("/chat/")
                and native_id(u.path[6:])
                and (not native_id(owner) or native_id(owner) == native_id(u.path[6:]))
            ):
                return "claude://claude.ai/chat/" + native_id(u.path[6:])
            if (
                u.scheme == "https"
                and re.fullmatch("/code/" + CLOUD_ID, u.path)
                and (not re.fullmatch(CLOUD_ID, owner) or owner == u.path[6:])
                and all(k in ("from", "m") for k, _ in query)
            ):
                return "https://claude.ai" + u.path
        if (
            harness == "antigravity"
            and u.scheme == "https"
            and u.netloc == "antigravity.google.com"
        ):
            if (
                re.fullmatch(r"/r/" + TOKEN, u.path)
                and len(query) == 1
                and query[0][0] == "p"
                and re.fullmatch("c/" + TOKEN, query[0][1])
                and (not native_id(owner) or native_id(owner) == native_id(query[0][1][2:]))
            ):
                return "https://antigravity.google.com" + u.path + "?" + urlencode(query)
    raise ValueError("Paste a link to one existing session from this harness.")


def listed(db):
    rows = db.execute(
        "SELECT s.*, l.url, i.observedAt AS importedActivity, i.pickupAt, a.archivedAt, "
        "COALESCE(a.version,0) AS archiveVersion, COALESCE(a.nativeArchived,0) AS nativeArchived FROM sessions s "
        "LEFT JOIN session_links l ON l.owner=s.id LEFT JOIN session_imports i ON i.owner=s.id LEFT JOIN session_lifecycle a ON a.owner=s.id ORDER BY label,id"
    )
    sessions = []
    for row in rows:
        s = dict(row)
        s["url"] = destination(s["harness"], s["id"], s["url"])
        if s["harness"] == "t3":
            s["canSend"] = not s["nativeArchived"] and t3.can_send(s["id"], s["url"])
        sessions.append(s)
    return sessions
