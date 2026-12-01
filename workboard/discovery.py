"""Read local harness indexes for the session import preview."""

import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import islice
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import session_links, store, t3

HARNESSES = {
    "codex": "Codex",
    "claude": "Claude Code",
    "antigravity": "Antigravity",
    "gemini": "Gemini CLI",
    "t3": "T3 Code",
}
LIMIT = 160


def read_json(path, limit=2_000_000):
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Local index exceeds the read limit.")
    return json.loads(raw)


def local_folder(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        return ""
    if value.startswith("file:"):
        uri = urlsplit(value)
        if uri.netloc not in ("", "localhost"):
            return ""
        value = unquote(uri.path)
    return os.path.normpath(value) if os.path.isabs(value) else ""


def observed(value):
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10**11 else value
            return datetime.fromtimestamp(seconds, timezone.utc)
        if isinstance(value, str):
            value = re.sub(r"(\.\d+)(?=[Z+-]|$)", lambda m: m[1][:7].ljust(7, "0"), value)
            t = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (
                t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
            )
    except (ValueError, OSError, OverflowError):
        pass
    return None


def metadata_db(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def codex_databases(root):
    return sorted(
        (f for f in root.glob("state_*.sqlite") if re.fullmatch(r"state_\d+\.sqlite", f.name)),
        key=lambda f: int(f.stem.split("_")[1]),
        reverse=True,
    )


def codex_user_scope(columns):
    where = []
    if "archived" in columns:
        where.append("COALESCE(archived,0)=0")
    if "source" in columns:
        where.append(
            "COALESCE(source,'') NOT IN ('exec','mcp') AND COALESCE(source,'') NOT LIKE '%subagent%'"
        )
    if "thread_source" in columns:
        where.append(
            "COALESCE(thread_source,'user') NOT IN ('subagent','automation','guardian_review')"
        )
    if "agent_role" in columns:
        where.append("COALESCE(agent_role,'')=''")
    return " AND ".join(where) or "1"


def codex_background(owner):
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    for file in codex_databases(root):
        with closing(metadata_db(file)) as db:
            columns = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
            if "id" not in columns:
                continue
            row = db.execute(
                "SELECT " + codex_user_scope(columns) + " FROM threads WHERE id=?", (owner,)
            ).fetchone()
            return bool(row and not row[0])
    return False


def codex(root, emit, cutoff):
    for file in codex_databases(root):
        with closing(metadata_db(file)) as db:
            columns = {r[1] for r in db.execute("pragma table_info(threads)")}
            if not {"id", "cwd", "updated_at"} <= columns:
                continue
            select = [
                f
                for f in (
                    "id",
                    "cwd",
                    "title",
                    "name",
                    "updated_at",
                    "recency_at",
                    "source",
                    "thread_source",
                    "agent_role",
                    "agent_path",
                )
                if f in columns
            ]
            where = ["updated_at >= ?", codex_user_scope(columns)]
            query = (
                "SELECT "
                + ",".join(select)
                + " FROM threads WHERE "
                + " AND ".join(where)
                + " ORDER BY updated_at DESC LIMIT ?"
            )
            for row in db.execute(query, (int(cutoff.timestamp()), LIMIT)):
                x = dict(row)
                emit(
                    "codex",
                    x["id"],
                    x.get("name") or x.get("title"),
                    x["cwd"],
                    x.get("recency_at") or x["updated_at"],
                )
            return True
    index = root / "session_index.jsonl"
    if not index.is_file():
        return False
    with index.open("rb") as f:
        size = f.seek(0, 2)
        start = max(0, size - 1_000_000)
        f.seek(start)
        if start:
            f.readline()
        for line in f:
            try:
                item = json.loads(line)
                emit("codex", item["id"], item.get("thread_name"), "", item.get("updated_at"))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
    return True


def active_process(record):
    pid = record.get("pid")
    if os.name != "posix" or type(pid) is not int or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        socket = record.get("messagingSocketPath")
        return bool(socket and stat.S_ISSOCK(os.stat(socket).st_mode)) if socket else False
    except (OSError, TypeError, ValueError):
        return False


def claude(root, emit, cutoff):
    current = root / "sessions"
    projects = root / "projects"
    if not current.is_dir() and not projects.is_dir():
        return False
    known_folders = {}
    for file in islice(current.glob("*.json"), 1500):
        try:
            x = read_json(file, 100_000)
            if not isinstance(x, dict) or x.get("kind", "interactive") != "interactive":
                continue
            folder = local_folder(x.get("cwd"))
            if folder:
                slug = re.sub(r"[^a-zA-Z0-9]", "-", folder)
                known_folders[slug] = folder if known_folders.get(slug, folder) == folder else ""
            bridge = x.get("bridgeSessionId")
            url = (
                session_links.destination("claude", bridge)
                if isinstance(bridge, str) and re.fullmatch(session_links.CLOUD_ID, bridge)
                else ""
            )
            emit(
                "claude",
                x.get("sessionId"),
                x.get("name"),
                folder,
                x.get("updatedAt") or x.get("startedAt") or file.stat().st_mtime,
                active_process(x),
                url=url,
            )
        except (OSError, TypeError, ValueError):
            continue
    for directory in islice(
        (p for p in projects.glob("*") if p.is_dir() and not p.is_symlink()), 1500
    ):
        index = directory / "sessions-index.json"
        folder = known_folders.get(directory.name, "")
        sidechains = set()
        if index.is_file():
            try:
                index_data = read_json(index)
                indexed_folders = {
                    local_folder(x.get("projectPath"))
                    for x in index_data.get("entries", [])
                    if isinstance(x, dict)
                }
                indexed_folders.discard("")
                folder = (
                    local_folder(index_data.get("originalPath"))
                    or folder
                    or (next(iter(indexed_folders)) if len(indexed_folders) == 1 else "")
                )
                for x in index_data.get("entries", []):
                    if not isinstance(x, dict):
                        continue
                    if x.get("isSidechain"):
                        if isinstance(x.get("sessionId"), str):
                            sidechains.add(x["sessionId"])
                        continue
                    entry_folder = local_folder(x.get("projectPath")) or folder
                    emit(
                        "claude",
                        x.get("sessionId"),
                        x.get("customTitle") or x.get("summary"),
                        entry_folder,
                        x.get("modified") or x.get("fileMtime"),
                    )
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        # The filename identifies a session. Its transcript contents stay in Claude Code.
        for f in islice(directory.glob("*.jsonl"), 3000):
            try:
                if (
                    f.stem not in sidechains
                    and not f.is_symlink()
                    and session_links.native_id(f.stem)
                ):
                    emit("claude", f.stem, None, folder, f.stat().st_mtime)
            except OSError:
                continue
    return True


def antigravity(root, emit, cutoff):
    found = False
    for name in ("antigravity", "antigravity-cli", "antigravity-ide"):
        base = root / name
        file = base / "conversation_summaries.db"
        cache = base / "cache" / "last_conversations.json"
        if not file.is_file() and not cache.is_file():
            continue
        found = True
        folders = {}
        if cache.is_file():
            try:
                folders = {str(id_): local_folder(path) for path, id_ in read_json(cache).items()}
            except (OSError, ValueError, AttributeError):
                pass
        if file.is_file():
            with closing(metadata_db(file)) as db:
                cols = {r[1] for r in db.execute("pragma table_info(conversation_summaries)")}
                if {"conversation_id", "last_modified_time"} <= cols:
                    select = [
                        f
                        for f in (
                            "conversation_id",
                            "last_modified_time",
                            "title",
                            "workspace_uris",
                            "status",
                            "killed",
                            "parent_conversation_id",
                        )
                        if f in cols
                    ]
                    where = (
                        " WHERE COALESCE(parent_conversation_id,'')=''"
                        if "parent_conversation_id" in cols
                        else ""
                    )
                    for row in db.execute(
                        "SELECT "
                        + ",".join(select)
                        + " FROM conversation_summaries"
                        + where
                        + " ORDER BY last_modified_time DESC LIMIT ?",
                        (LIMIT,),
                    ):
                        x = dict(row)
                        id_ = x["conversation_id"]
                        try:
                            uris = json.loads(x.get("workspace_uris") or "[]")
                        except (ValueError, TypeError):
                            uris = []
                        folder = local_folder(uris[0]) if isinstance(uris, list) and uris else ""
                        emit(
                            "antigravity",
                            id_,
                            x.get("title"),
                            folder or folders.get(id_, ""),
                            x["last_modified_time"],
                        )
        elif cache.is_file():
            for id_, folder in folders.items():
                for suffix in (".db", ".pb"):
                    f = (
                        base / "conversations" / (id_ + suffix)
                        if session_links.native_id(id_)
                        else None
                    )
                    if f and f.is_file():
                        emit("antigravity", id_, None, folder, f.stat().st_mtime)
                        break
    return found


def gemini(root, emit, cutoff):
    tmp = root / "tmp"
    if not tmp.is_dir():
        return False
    mapping = {}
    registry = root / "projects.json"
    if registry.is_file():
        try:
            obj = read_json(registry)
            paths = obj.get("projects", obj)
            mapping = {
                v: local_folder(k)
                for k, v in paths.items()
                if isinstance(v, str) and local_folder(k)
            }
        except (OSError, TypeError, AttributeError, ValueError):
            pass
    for chats in islice(tmp.glob("*/chats"), 1000):
        folder = mapping.get(chats.parent.name, "")
        marker = chats.parent / ".project_root"
        if not folder and marker.is_file():
            try:
                with marker.open() as f:
                    folder = local_folder(f.read(4096).strip())
            except (OSError, UnicodeError):
                pass
        for f in islice(chats.glob("session-*.json*"), 3000):
            if f.suffix not in (".json", ".jsonl") or f.is_symlink():
                continue
            try:
                mtime = f.stat().st_mtime
                if mtime < cutoff.timestamp():
                    continue
                with f.open("rb") as fd:
                    header = fd.readline(4096) if f.suffix == ".jsonl" else fd.read(4096)
                # Only inspect the metadata prefix; never deserialize the messages array.
                header = re.split(rb'"(?:messages|content|prompt)"\s*:', header, maxsplit=1)[0]
                if re.search(rb'"kind"\s*:\s*"subagent"', header):
                    continue
                match = re.search(rb'"sessionId"\s*:\s*"([0-9a-fA-F-]{36})"', header)
                if match:
                    emit("gemini", match[1].decode(), None, folder, mtime)
            except (ValueError, OSError):
                continue
    return True


def scan(home=None, now=None, include_t3_history=False):
    home = Path(home or Path.home())
    now = now or store.now()
    cutoff = now - timedelta(days=14)
    records = {}
    sources = []

    def emit(harness, id_, title, folder, stamp, active=False, url="", project=None, t3_section=""):
        if not isinstance(id_, str) or not (
            t3.valid_id(id_) if harness == "t3" else session_links.native_id(id_)
        ):
            return
        at = observed(stamp)
        if not at or (
            at < cutoff
            and not active
            and t3_section not in ("Active in T3 Code", "Pinned in T3 Code")
        ):
            return
        at = min(at, now)
        folder = local_folder(folder)
        key = harness + ":" + id_
        label = " ".join(title.split())[:130] if isinstance(title, str) else ""
        row = dict(
            key=key,
            id=id_,
            harness=harness,
            label=label or HARNESSES[harness] + " · " + id_[:8],
            project=(
                project.strip()[:160]
                if isinstance(project, str) and project.strip()
                else (Path(folder).name or "Personal")[:160]
                if folder
                else "Unassigned"
            ),
            folder=folder,
            observedAt=store.timestamp(at),
            active=bool(active),
            t3Section=t3_section,
            url=url,
        )
        old = records.get(key)
        if old:
            if not old["folder"] and folder:
                old.update(folder=folder, project=row["project"])
            if label and old["label"] == HARNESSES[harness] + " · " + id_[:8]:
                old["label"] = label
            if old["active"] and not active:
                return
            if old["active"] == bool(active) and old["observedAt"] >= row["observedAt"]:
                return
            if not label:
                row["label"] = old["label"]
            if not folder:
                row.update(folder=old["folder"], project=old["project"])
            if not row["url"]:
                row["url"] = old["url"]
        records[key] = row

    roots = {
        "codex": Path(os.environ.get("CODEX_HOME") or home / ".codex")
        if home == Path.home()
        else home / ".codex",
        "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        if home == Path.home()
        else home / ".claude",
        "antigravity": home / ".gemini",
        "gemini": home / ".gemini",
        "t3": t3.base(home),
    }
    for name, reader in (
        ("codex", codex),
        ("claude", claude),
        ("antigravity", antigravity),
        ("gemini", gemini),
        (
            "t3",
            lambda root, emit, cutoff: t3.threads(
                root, emit, cutoff, include_history=include_t3_history
            ),
        ),
    ):
        try:
            status = "available" if reader(roots[name], emit, cutoff) else "not_found"
        except (OSError, sqlite3.Error, ValueError):
            status = "unavailable"
        sources.append({"harness": name, "status": status})
    ordered = sorted(
        records.values(),
        key=lambda r: (
            r["active"],
            r["t3Section"] in ("Active in T3 Code", "Pinned in T3 Code"),
            r["observedAt"],
        ),
        reverse=True,
    )
    kept = []
    counts = {}
    for row in ordered:
        harness = row["harness"]
        counts[harness] = counts.get(harness, 0) + 1
        if counts[harness] <= LIMIT:
            kept.append(row)
    return {"sessions": kept, "sources": sources}
