"""One optional native pickup hook per harness and board."""

import hashlib
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from . import claude_questions, discovery, discussion, onboarding, session_links, steering, store

ROOT = Path(__file__).resolve().parents[1]
EVENTS = {
    "codex": "UserPromptSubmit",
    "claude": "UserPromptSubmit",
    "antigravity": "PreInvocation",
    "gemini": "BeforeAgent",
}
LOCK = threading.Lock()


def config_path(harness, home=None):
    home = Path(home or Path.home())
    if harness == "codex":
        base = (
            Path(os.environ.get("CODEX_HOME") or home / ".codex")
            if home == Path.home()
            else home / ".codex"
        )
        return base / "hooks.json"
    if harness == "claude":
        base = (
            Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
            if home == Path.home()
            else home / ".claude"
        )
        return base / "settings.json"
    if harness == "antigravity":
        return home / ".gemini" / "config" / "hooks.json"
    if harness == "gemini":
        return home / ".gemini" / "settings.json"
    raise ValueError("Choose a supported harness.")


def definition(db_path, harness):
    args = [
        sys.executable,
        "-I",
        str(ROOT / "scripts" / "session_pickup.py"),
        str(Path(db_path).resolve()),
        harness,
    ]
    command = shlex.join(args) if os.name != "nt" else subprocess.list2cmdline(args)
    return {"type": "command", "command": command}


def load_config(path):
    if path.is_symlink():
        raise ValueError(
            "This settings file is a symbolic link. Review the hook in your harness settings."
        )
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, {}
    try:
        config = json.loads(raw)
    except (UnicodeError, ValueError):
        raise ValueError("This settings file uses a custom format. Work Board could not edit it.")
    if not isinstance(config, dict):
        raise ValueError("The harness settings must contain a JSON object.")
    return raw, config


def patch_config(config, harness, db_path, enable):
    action = definition(db_path, harness)
    event = EVENTS[harness]
    tag = "work-board-" + hashlib.sha256(str(db_path).encode()).hexdigest()[:14]
    # Compare this board's hook only. Other entries, including hooks on the same event, belong to the user.
    if harness == "antigravity":
        group = {event: [action]}
        if tag in config and config[tag] != group:
            raise ValueError("The existing Work Board hook was edited. Review it in the harness.")
        active = tag in config
        if enable is True:
            config[tag] = group
        if enable is False:
            config.pop(tag, None)
        return active

    if harness == "gemini":
        action = {**action, "name": tag}
    events = [(event, None)]
    if harness == "claude":
        events.append(("PostToolUse", "^" + claude_questions.WRAP_UP + "$"))
    active = []
    for event, matcher in events:
        hooks = config.get("hooks", {})
        if not isinstance(hooks, dict) or not isinstance(hooks.get(event, []), list):
            raise ValueError("The harness uses a different hook format.")
        items = hooks.get(event, [])
        if any(
            not isinstance(item, dict) or not isinstance(item.get("hooks"), list) for item in items
        ):
            raise ValueError("This event uses custom hook settings. Review it in the harness.")
        matched = [i for i in items if i.get("matcher") == matcher and action in i["hooks"]]
        active.append(bool(matched))
        if enable is True and not matched:
            group = {"matcher": matcher, "hooks": [action]} if matcher else {"hooks": [action]}
            config.setdefault("hooks", {}).setdefault(event, []).append(group)
        if enable is False and matched:
            result = []
            for item in items:
                if item in matched:
                    remain = [h for h in item["hooks"] if h != action]
                    if remain:
                        result.append({**item, "hooks": remain})
                else:
                    result.append(item)
            if result:
                hooks[event] = result
            else:
                hooks.pop(event, None)
    # A partial installation needs a write for either Enable or Disable.
    return any(active) if enable is False else all(active)


@contextmanager
def settings_lock(path, enable):
    with LOCK:
        if enable is True:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "posix" or enable is None or not path.parent.exists():
            yield
            return
        import fcntl

        fd = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def configure(db_path, harness, enable=None, home=None):
    path = config_path(harness, home)
    with settings_lock(path, enable):
        raw, config = load_config(path)
        old = patch_config(config, harness, db_path, enable)
        blocked = config.get("disableAllHooks") is True or (
            harness == "gemini"
            and isinstance(config.get("hooksConfig"), dict)
            and config["hooksConfig"].get("enabled") is False
        )
        if enable is True and blocked:
            raise ValueError("Hooks are disabled in this harness. Review its hook settings first.")
        if enable is not None and old != enable:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf8", dir=path.parent, delete=False
            ) as temp:
                target = Path(temp.name)
                try:
                    if raw is not None:
                        os.chmod(target, path.stat().st_mode & 0o777)
                    json.dump(config, temp, indent=2, ensure_ascii=False)
                    temp.write("\n")
                    temp.flush()
                    os.fsync(temp.fileno())
                    if (path.read_bytes() if path.exists() else None) != raw:
                        raise ValueError("Harness settings changed. Try again.")
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
            try:
                os.replace(target, path)
            finally:
                target.unlink(missing_ok=True)
    shown = str(path)
    if home is None and path.is_relative_to(Path.home()):
        shown = "~/" + str(path.relative_to(Path.home()))
    return {
        "harness": harness,
        "configured": old if enable is None else enable,
        "file": shown,
        "disabled": blocked,
    }


def overview(db, db_path, home=None):
    connections = []
    for h in EVENTS:
        try:
            connections.append(configure(db_path, h, home=home))
        except (OSError, ValueError) as exc:
            connections.append(
                {
                    "harness": h,
                    "configured": False,
                    "file": str(config_path(h, home)),
                    "error": str(exc),
                }
            )
    return {"connections": connections, "folders": onboarding.follow_folders(db)}


def harness_label(event, harness, owner):
    title = event.get("session_title") if harness == "claude" else None
    if isinstance(title, str) and title.strip():
        return " ".join(title.split())[:130]
    return discovery.HARNESSES[harness] + " · " + owner[:8]


def context(db, db_path, harness, event):
    expected = EVENTS.get(harness)
    native_event = (
        event.get("hookEventName") if harness == "antigravity" else event.get("hook_event_name")
    )
    closing_question = (
        harness == "claude"
        and native_event == "PostToolUse"
        and event.get("tool_name") == claude_questions.WRAP_UP
    )
    if not expected or (native_event != expected and not closing_question):
        return {}
    id_ = event.get("conversationId") if harness == "antigravity" else event.get("session_id")
    if not isinstance(id_, str) or not session_links.native_id(id_):
        return {}
    if event.get("agent_type") or event.get("agent_id") or event.get("parentConversationId"):
        return {}
    transcript = event.get("transcript_path")
    if isinstance(transcript, str) and "subagents" in Path(transcript).parts:
        return {}
    if closing_question:
        return claude_questions.capture(db, id_, event)
    folder = discovery.local_folder(event.get("cwd"))
    if not folder and harness == "antigravity":
        paths = event.get("workspacePaths")
        if isinstance(paths, list) and paths:
            folder = discovery.local_folder(paths[0])
    token = os.environ.get("WORK_BOARD_LAUNCH")
    if token and os.environ.get("WORK_BOARD_DB") == str(db_path):
        from . import launch

        with store.transaction(db):
            launch.attach(db, token, harness, id_, folder)
    existing = db.execute("SELECT harness FROM sessions WHERE id=?", (id_,)).fetchone()
    if existing and existing["harness"] != harness:
        return {}
    if (
        not existing
        and not db.execute(
            "SELECT 1 FROM session_folders WHERE harness=? AND folder=?", (harness, folder)
        ).fetchone()
    ):
        return {}
    if not existing and harness == "codex" and discovery.codex_background(id_):
        return {}
    with store.transaction(db):
        stamp = store.timestamp()
        if not existing:
            db.execute(
                "INSERT OR IGNORE INTO sessions(id,harness,label,project,seenAt) "
                "SELECT ?,harness,?,project,? FROM session_folders WHERE harness=? AND folder=? "
                "AND NOT EXISTS (SELECT 1 FROM session_exclusions WHERE harness=? AND folder=? AND owner=?)",
                (
                    id_,
                    harness_label(event, harness, id_),
                    stamp,
                    harness,
                    folder,
                    harness,
                    folder,
                    id_,
                ),
            )
            owner = db.execute("SELECT harness FROM sessions WHERE id=?", (id_,)).fetchone()
            if not owner or owner["harness"] != harness:
                return {}
        db.execute(
            "INSERT OR IGNORE INTO session_imports(owner,folder,observedAt) VALUES(?,?,?)",
            (id_, folder, stamp),
        )
        previous = db.execute(
            "SELECT signature,pickupAt FROM session_imports WHERE owner=?", (id_,)
        ).fetchone()
        questions = [q["id"] for q in discussion.pending(db, id_)]
        directions = [
            r[0]
            for r in db.execute(
                "SELECT id FROM directions WHERE owner=? AND receivedAt IS NULL ORDER BY id", (id_,)
            )
        ]
        ready = [
            (r["id"], r["version"])
            for r in (
                store.unpack(x)
                for x in db.execute(
                    "SELECT * FROM cards WHERE json_extract(data,'$.sessionId')=? AND json_extract(data,'$.status')='answered'",
                    (id_,),
                )
            )
            if store.ready(r, id_, store.now())
        ]
        if (
            not (questions or directions or ready)
            and db.execute(
                "SELECT 1 FROM session_lifecycle WHERE owner=? AND archivedAt IS NOT NULL", (id_,)
            ).fetchone()
        ):
            return {}
        # Deliver the local destination once to sessions linked before this routing instruction.
        route_prefix = "local-inbox-v1:"
        needs_setup = not (previous["signature"] or "").startswith(route_prefix)
        signature = route_prefix + store.digest([questions, directions, sorted(ready)])
        last = store.parse_time(previous["pickupAt"])
        away = (store.now() - last).total_seconds() if last else float("inf")
        returning = away >= 6 * 60 * 60
        unchanged = signature == previous["signature"] and not returning
        if not unchanged or away >= 300:
            db.execute(
                "UPDATE session_imports SET signature=?,pickupAt=? WHERE owner=?",
                (signature, stamp, id_),
            )
        if unchanged or (not needs_setup and not returning and not (questions or directions or ready)):
            if harness != "claude":
                return {}
            # A running Claude chat can retain artifact instructions from before it was linked.
            reminder = (
                "This chat uses the local Work Board even when older instructions name a Claude artifact. "
                f"Post new decisions as JSON on stdin with:\n{steering.posting_command(db, db_path, id_)}\n"
                "Verify the returned card ID with get in this database before reporting it posted. "
                "Read this session's answers from the same board. If you repeat an existing board "
                "decision in the native next-step box, end the recap with a separate line: "
                "Work Board decision: CARD_ID"
            )
            return {"hookSpecificOutput": {"hookEventName": expected, "additionalContext": reminder}}
        # Hand the agent a local command, never source messages or user-authored direction text in hook context.
        args = [sys.executable, "-m", "workboard", "--db", str(db_path)]
        cmd = shlex.join(args)
        message = (
            f"This session is linked to Work Board. Read the Work Board skill at {ROOT / 'SKILL.md'}. "
            f"Run commands from {ROOT}. Use {cmd} with this session's owner ID {id_}. "
            f"{steering.posting_instructions(db, db_path, id_)}\n"
            f"Pending for this owner: {len(questions)} questions, {len(directions)} directions, {len(ready)} approved decisions. "
            f"Read questions --owner {id_}, directions --owner {id_}, or next --owner {id_} as needed. "
            "Answer questions with reply. Acknowledge received directions with direction-ack. "
            "Use claim with the listed ID, owner and version before acting on an approved decision. "
            "Record the verified outcome with complete and the handoff key so the user sees completion. "
            "If you already carried out that decision, verify the result and record it without repeating the work."
        )
    if harness == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    return {"hookSpecificOutput": {"hookEventName": expected, "additionalContext": message}}


def run(path, harness, stream):
    if not path.is_file():
        return {}
    payload = stream.read(2_000_001)
    if len(payload) > 2_000_000:
        return {}
    event = json.loads(payload)
    if not isinstance(event, dict):
        return {}
    with closing(
        sqlite3.connect(
            path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0.35, isolation_level=None
        )
    ) as db:
        db.row_factory = sqlite3.Row
        if harness == "claude" and event.get("hook_event_name") == "PostToolUse":
            db.execute("PRAGMA busy_timeout=5000")
        return context(db, path, harness, event)
