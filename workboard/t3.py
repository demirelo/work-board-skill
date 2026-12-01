"""Local T3 Code thread metadata and native project settings."""

import json
import os
import re
import sqlite3
import shlex
import shutil
import subprocess
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

APP = "https://app.t3.codes"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._~:@%+/\-]{0,179}\Z")
ENVIRONMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
V2 = "orchestration_v2_projection_threads"


def base(home=None):
    if home is None or Path(home) == Path.home():
        return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").expanduser()
    return Path(home) / ".t3"


def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def environment(root):
    try:
        with (root / "userdata" / "environment-id").open() as file:
            value = file.read(140).strip()
        return value if ENVIRONMENT.fullmatch(value) else ""
    except (OSError, UnicodeError):
        return ""


def url(env, owner):
    if not ENVIRONMENT.fullmatch(env) or not valid_id(owner):
        return ""
    return f"{APP}/threads/{env}/{quote(owner, safe='')}"


def link_environment(link, owner):
    parts = urlsplit(link)
    segments = parts.path.split("/")
    if (
        parts.scheme == "https"
        and parts.netloc == "app.t3.codes"
        and not parts.query
        and not parts.fragment
        and len(segments) == 4
        and segments[:2] == ["", "threads"]
        and ENVIRONMENT.fullmatch(segments[2])
        and valid_id(owner)
        and unquote(segments[3]) == owner
    ):
        return segments[2]
    return ""


def index(root):
    for name in ("statev2.sqlite", "state.sqlite"):
        path = root / "userdata" / name
        if path.is_file():
            return path
    return None


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.4)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def columns(db, table):
    return {r[1] for r in db.execute("PRAGMA table_info(" + table + ")")}


def threads(root, emit, cutoff, cursor=None, include_history=False):
    path = index(root)
    if not path:
        return False
    env = environment(root)
    with closing(connect(path)) as db:
        v2 = bool(columns(db, V2))
        table = V2 if v2 else "projection_threads"
        fields = columns(db, table)
        if not {"thread_id", "project_id", "title", "updated_at"} <= fields:
            raise ValueError("Unknown T3 Code thread index.")
        # The v2 database can also contain legacy projections from an earlier version.
        # The current projection owns both visibility and lifecycle.
        projects = columns(db, "projection_projects")
        has_projects = {"project_id", "workspace_root"} <= projects
        join = (
            " LEFT JOIN projection_projects p ON p.project_id=t.project_id" if has_projects else ""
        )
        conditions = []
        params = []

        def field(key, column):
            if v2 and "payload_json" in fields:
                return f"CASE WHEN json_valid(t.payload_json) THEN json_extract(t.payload_json,'$.{key}') END"
            return "t." + column if column in fields else "NULL"

        settled = field("settledOverride", "settled_override")
        settled_at = field("settledAt", "settled_at")
        snooze = field("snoozedUntil", "snoozed_until")
        pinned = field("pinnedAt", "pinned_at")
        origin = field("historyOrigin", "history_origin")
        has_state = ("payload_json" in fields and v2) or "settled_override" in fields
        current = "'Active in T3 Code'" if has_state else "'Recent'"
        section = f"""CASE WHEN julianday({snooze}) > julianday('now') THEN 'Snoozed'
            WHEN {pinned} IS NOT NULL THEN 'Pinned in T3 Code'
            WHEN {settled} = 'settled' OR ({settled_at} IS NOT NULL AND coalesce({settled},'') <> 'active') THEN 'Settled'
            WHEN {origin} = 'v1_import' AND coalesce({settled},'') <> 'active' AND {field("lastVisitedAt", "last_visited_at")} IS NULL THEN 'Migrated history'
            ELSE {current} END"""
        current_sections = "('Active in T3 Code','Pinned in T3 Code')"
        order = "(section IN " + current_sections + ") DESC,t.updated_at DESC,t.thread_id"
        if not cursor and include_history:
            conditions.append(
                "(section IN " + current_sections + " OR julianday(t.updated_at)>=julianday(?))"
            )
            params.append(cutoff.isoformat())
        else:
            conditions.append("section IN " + current_sections)
        if cursor:
            if not has_projects:
                return None
            conditions.extend(
                [
                    "p.workspace_root=?",
                    "(julianday(t.updated_at)>julianday(?) OR (julianday(t.updated_at)=julianday(?) AND t.thread_id>?))",
                ]
            )
            params = [cursor["folder"], cursor["at"], cursor["at"], cursor["afterId"]]
            order = "julianday(t.updated_at),t.thread_id"
        conditions.extend(
            "t." + c + " IS NULL" for c in ("archived_at", "deleted_at") if c in fields
        )
        if has_projects:
            conditions.extend(
                "p." + c + " IS NULL" for c in ("archived_at", "deleted_at") if c in projects
            )
        if v2 and "payload_json" in fields:
            conditions.append(
                "COALESCE(CASE WHEN json_valid(t.payload_json) THEN json_extract(t.payload_json,'$.lineage.relationshipToParent') END,'') NOT IN ('subagent','sidechat','side-chat','side_chat')"
            )
            for key in ("sideChat", "workflowStep"):
                conditions.append(
                    f"coalesce(CASE WHEN json_valid(t.payload_json) THEN json_extract(t.payload_json,'$.lineage.{key}') END,0)<>1"
                )
        if v2 and "child_thread_id" in columns(db, "orchestration_v2_projection_subagents"):
            conditions.append(
                "NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents s WHERE s.child_thread_id=t.thread_id)"
            )
        folder = "p.workspace_root" if has_projects else "NULL"
        title = "p.title" if has_projects and "title" in projects else "NULL"
        query = (
            f"SELECT t.thread_id,t.title,t.updated_at,{folder} AS folder,{title} AS project,{section} AS section FROM {table} t{join} WHERE "
            + " AND ".join(conditions)
            + " ORDER BY "
            + order
            + " LIMIT 160"
        )
        last = None
        for row in db.execute(query, params):
            last = (row["updated_at"], row["thread_id"])
            if valid_id(row["thread_id"]):
                emit(
                    "t3",
                    row["thread_id"],
                    row["title"],
                    row["folder"],
                    row["updated_at"],
                    url=url(env, row["thread_id"]),
                    project=row["project"],
                    t3_section=row["section"],
                )
    return last if cursor else True


def sync_folders(board):
    from . import onboarding, store

    cursors = list(
        board.execute(
            "SELECT c.*,f.project FROM t3_follow_cursors c JOIN session_folders f ON f.folder=c.folder AND f.harness='t3'"
        )
    )
    if not cursors:
        return False
    root = base()
    env = environment(root)
    changed = False
    for cursor in cursors:
        if cursor["environment"] != env or not env:
            continue
        rows = []

        def collect(h, owner, label, folder, stamp, **meta):
            rows.append(
                dict(
                    id=owner,
                    harness=h,
                    label=" ".join((label or owner).split())[:130],
                    project=cursor["project"],
                    folder=folder,
                    observedAt=stamp,
                    url=meta["url"],
                )
            )

        try:
            last = threads(root, collect, store.now(), cursor)
        except (ValueError, OSError, sqlite3.Error):
            continue
        if not last:
            continue
        with store.transaction(board):
            advanced = board.execute(
                "UPDATE t3_follow_cursors SET at=?,afterId=? WHERE folder=? AND at=? AND afterId=?",
                (*last, cursor["folder"], cursor["at"], cursor["afterId"]),
            ).rowcount
            if not advanced:
                continue
            for row in rows:
                if board.execute(
                    "SELECT 1 FROM sessions WHERE id=? UNION ALL SELECT 1 FROM session_exclusions WHERE harness='t3' AND folder=? AND owner=?",
                    (row["id"], row["folder"], row["id"]),
                ).fetchone():
                    continue
                onboarding.add(board, row)
                board.execute(
                    "INSERT INTO session_imports(owner,folder,observedAt) VALUES(?,?,?)",
                    (row["id"], row["folder"], row["observedAt"]),
                )
                changed = True
    return changed


def projects(root):
    path = index(root)
    if not path:
        return []
    with closing(connect(path)) as db:
        fields = columns(db, "projection_projects")
        if not {"project_id", "workspace_root", "title"} <= fields:
            return []
        where = (
            " AND ".join(c + " IS NULL" for c in ("archived_at", "deleted_at") if c in fields)
            or "1"
        )
        default_column = (
            "default_model_selection_json" if "default_model_selection_json" in fields else "NULL"
        )
        last_used = {}
        cols = columns(db, V2)
        if {"payload_json", "updated_at", "project_id"} <= cols:
            for row in db.execute(f"""SELECT project_id,json_extract(payload_json,'$.modelSelection.instanceId') AS provider,
                json_extract(payload_json,'$.modelSelection.model') AS model FROM {V2} WHERE json_valid(payload_json)
                AND coalesce(json_extract(payload_json,'$.lineage.relationshipToParent'),'')<>'subagent'
                AND coalesce(json_extract(payload_json,'$.lineage.sideChat'),0)=0
                AND coalesce(json_extract(payload_json,'$.lineage.workflowStep'),0)=0
                AND (json_extract(payload_json,'$.historyOrigin') IS NULL OR json_extract(payload_json,'$.lastVisitedAt') IS NOT NULL)
                AND json_type(payload_json,'$.modelSelection.instanceId')='text' AND json_type(payload_json,'$.modelSelection.model')='text'
                ORDER BY updated_at DESC LIMIT 2000"""):
                selection = {"provider": row["provider"], "model": row["model"]}
                last_used.setdefault(row["project_id"], selection)
                last_used.setdefault(None, selection)
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "folder": r["folder"],
                "hasDefault": bool(r["configured"] and r["configured"] not in ("null", "{}")),
                "lastUsed": last_used.get(r["id"]) or last_used.get(None),
            }
            for r in db.execute(
                f"SELECT project_id AS id,title AS name,workspace_root AS folder,{default_column} AS configured FROM projection_projects WHERE "
                + where
                + " ORDER BY title,project_id"
            )
            if r["folder"] and os.path.isabs(r["folder"])
        ]


def can_send(owner, link, root=None):
    env = environment(root or base())
    return bool(env and link_environment(link or "", owner) == env and shutil.which("t3"))


def deliver(db, board, record, kind):
    """Hand an explicit user message to T3 once. The owner acknowledges it separately."""
    from . import steering, store

    owner = record["owner"]
    target = db.execute(
        "SELECT l.url FROM session_links l JOIN sessions s ON s.id=l.owner LEFT JOIN session_lifecycle a ON a.owner=s.id WHERE s.harness='t3' AND l.owner=? AND COALESCE(a.nativeArchived,0)=0",
        (owner,),
    ).fetchone()
    root = base()
    if not target or not can_send(owner, target[0], root):
        return "queued"
    key = kind + ":" + record["id"]
    with store.transaction(db):
        existing = db.execute("SELECT status FROM t3_delivery WHERE id=?", (key,)).fetchone()
        if existing:
            return existing[0]
        if (kind == "direction" and record.get("receivedAt")) or (
            kind == "question" and record.get("answer")
        ):
            return "received"
        db.execute("INSERT INTO t3_delivery VALUES(?, 'unconfirmed')", (key,))
    answer = (
        ["direction-ack", record["id"], "--owner", owner]
        if kind == "direction"
        else ["reply", record["id"], "--owner", owner, "--text", "YOUR ANSWER"]
    )
    command = (
        "cd "
        + shlex.quote(str(Path(__file__).resolve().parents[1]))
        + " && "
        + shlex.join(["python3", "-m", "workboard", "--db", str(board), *answer])
    )
    message = record.get("text") or record["question"]
    prompt = (
        message
        + "\n\nWork Board "
        + kind
        + ". Record your "
        + ("acknowledgment" if kind == "direction" else "answer")
        + " on the board with this command:\n"
        + command
        + (
            "\nFor a written reply, append --reply followed by your reply in quotes."
            if kind == "direction"
            else ""
        )
        + "\n\n"
        + steering.posting_instructions(db, board, owner)
    )
    try:
        result = subprocess.run(
            [shutil.which("t3"), "thread", "send", "--base-dir", str(root), "--json", owner, "-"],
            input=prompt,
            text=True,
            capture_output=True,
            timeout=15,
            check=True,
        )
        receipt = json.loads(result.stdout)
        if receipt.get("threadId") != owner or receipt.get("delivery") not in (
            "queued",
            "started",
            "steered",
            "restarted",
        ):
            return "unconfirmed"
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return "unconfirmed"
    with store.transaction(db):
        db.execute("UPDATE t3_delivery SET status='sent' WHERE id=?", (key,))
    return "sent"


def local_origin(root):
    try:
        with (root / "userdata" / "server-runtime.json").open() as f:
            runtime = json.loads(f.read(16384))
        port = runtime["port"]
        if type(port) is int and 1 <= port <= 65535:
            return "http://127.0.0.1:" + str(port)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        pass
    raise ValueError("Open T3 Code on this computer and try again.")
