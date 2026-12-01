"""Hand a new session to an installed harness. Keep only the launch receipt."""

import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing
from pathlib import Path

from . import discovery, session_links, store, t3

BINS = {"codex": "codex", "claude": "claude", "t3": "t3", "antigravity": "agy", "gemini": "gemini"}
EFFORT = {
    "codex": ["low", "medium", "high", "xhigh"],
    "claude": ["low", "medium", "high", "xhigh", "max"],
    "antigravity": ["low", "medium", "high", "max"],
    "gemini": [],
}
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9@:/._+\-]{0,139}\Z")


def codex_models():
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    try:
        rows = discovery.read_json(path, 20_000_000)["models"]
        return {
            m["slug"]: [
                x["effort"]
                for x in m.get("supported_reasoning_levels", [])
                if isinstance(x, dict) and MODEL.fullmatch(str(x.get("effort", "")))
            ]
            for m in rows
            if isinstance(m, dict)
            and MODEL.fullmatch(str(m.get("slug", "")))
            and m.get("visibility") != "hide"
        }
    except (OSError, KeyError, ValueError, TypeError):
        return {}


def t3_models():
    root = t3.base()
    path = t3.index(root)
    result = {}
    try:
        manifest = discovery.read_json(root / "userdata" / "model-manifest.json", 8_000_000)[
            "manifest"
        ]["currentModels"]
        for driver, models in manifest.items():
            if MODEL.fullmatch(driver) and isinstance(models, list):
                result[driver] = {
                    "driver": driver,
                    "models": [m for m in models if isinstance(m, str) and MODEL.fullmatch(m)],
                }
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        pass
    if not path:
        return result
    with closing(t3.connect(path)) as db:
        if {"payload_json", "updated_at", "default_provider"} <= t3.columns(db, t3.V2):
            rows = db.execute(
                "SELECT json_extract(payload_json,'$.modelSelection.instanceId'),json_extract(payload_json,'$.modelSelection.model'),default_provider FROM "
                + t3.V2
                + " WHERE json_valid(payload_json) ORDER BY updated_at DESC LIMIT 1500"
            )
            for provider, model, driver in rows:
                if not all(isinstance(v, str) and MODEL.fullmatch(v) for v in (provider, model)):
                    continue
                opts = result.setdefault(provider, {"driver": driver or provider, "models": []})
                if model not in opts["models"]:
                    opts["models"].append(model)
    return result


def catalog(db, demo=False):
    folders = {
        (r["project"], r["folder"])
        for r in db.execute(
            "SELECT s.project,i.folder FROM sessions s JOIN session_imports i ON i.owner=s.id WHERE i.folder<>''"
        )
    }
    available = list(BINS) if demo else [h for h, binary in BINS.items() if shutil.which(binary)]
    cm = {} if demo else codex_models()
    models = {
        "codex": list(cm),
        "claude": ["sonnet", "opus", "haiku"],
        "antigravity": [],
        "gemini": ["auto"],
    }
    providers = {
        "codex": {"driver": "codex", "models": list(cm)},
        "claudeAgent": {"driver": "claudeAgent", "models": []},
    }
    t3_projects = []
    if demo:
        t3_projects = [
            {"name": "Atlas", "folder": "/examples/Atlas", "hasDefault": True, "lastUsed": None}
        ]
        folders.add(("Atlas", "/examples/Atlas"))
    elif "t3" in available:
        try:
            t3_projects = t3.projects(t3.base())
            folders.update((r["name"], r["folder"]) for r in t3_projects)
            providers.update(t3_models())
        except (OSError, ValueError, sqlite3.Error):
            pass
    return {
        "harnesses": available,
        "projects": [{"name": n, "folder": f} for n, f in sorted(folders)],
        "models": models,
        "codexEfforts": cm,
        "t3Projects": t3_projects,
        "efforts": EFFORT,
        "providers": providers,
        "demo": demo,
    }


def checked(data, demo):
    harness = data.get("harness")
    if harness not in BINS:
        raise ValueError("Choose an available harness.")
    binary = BINS[harness] if demo else shutil.which(BINS[harness])
    if not binary:
        raise ValueError(discovery.HARNESSES[harness] + " is not installed on this computer.")
    prompt = store.text_value(data.get("prompt"), "first message", 12000, True, True)
    folder = store.text_value(data.get("folder"), "project folder", 4096, True)
    folder = Path(folder).expanduser()
    if not folder.is_absolute() or (not demo and not folder.is_dir()):
        raise ValueError("Choose an existing project folder on this computer.")
    folder = folder.resolve()
    project = store.text_value(
        data.get("project") or folder.name or "Personal", "project", 160, True
    )
    model = data.get("model", "")
    effort = data.get("effort", "")
    provider = data.get("provider", "")
    if not all(
        isinstance(x, str) and (not x or MODEL.fullmatch(x)) for x in (model, effort, provider)
    ):
        raise ValueError("Use a valid model, provider, and effort.")
    if harness == "t3":
        if bool(provider) != bool(model):
            raise ValueError(
                "Choose both a T3 Code provider and a model, or use the project default."
            )
        if not provider and not demo:
            candidates = [
                r
                for r in t3.projects(t3.base())
                if folder.is_relative_to(Path(r["folder"]).resolve())
            ]
            current = max(candidates, key=lambda r: len(r["folder"]), default=None)
            if current and not current["hasDefault"]:
                previous = current["lastUsed"]
                if not previous or not all(
                    MODEL.fullmatch(previous[k]) for k in ("model", "provider")
                ):
                    raise ValueError(
                        "This T3 Code project has no default model. Choose a provider and model under Model and thinking effort."
                    )
                provider, model = previous["provider"], previous["model"]
        driver = provider
        if provider and not demo:
            try:
                driver = t3_models().get(provider, {}).get("driver") or provider
            except (OSError, ValueError, sqlite3.Error):
                pass
        levels = (
            EFFORT["codex"]
            if driver == "codex"
            else EFFORT["claude"]
            if driver in ("claude", "claudeAgent", "claude-code")
            else []
        )
        if effort and not model:
            raise ValueError("Select a T3 Code model before setting effort.")
    else:
        if provider:
            raise ValueError("Only T3 Code accepts a separate provider.")
        driver = harness
        levels = EFFORT.get(harness, [])
        if harness == "codex" and model and not demo:
            levels = codex_models().get(model, levels)
    if effort and effort not in levels:
        raise ValueError("Choose an effort supported by this model and harness.")
    return harness, binary, prompt, str(folder), project, model, effort, provider, driver


def open_terminal(args, folder, extra):
    # Fixed program, separate argv. Only the launcher file for a macOS terminal needs shell quoting.
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "CODEX_THREAD_ID",
            "CLAUDECODE",
            "CLAUDE_CODE_SESSION_ID",
            "T3CODE_THREAD_ID",
            "WORK_BOARD_LAUNCH",
        )
    }
    env.update(extra)
    if sys.platform == "darwin":
        with tempfile.NamedTemporaryFile(
            "w", prefix="work-board-", suffix=".command", delete=False, encoding="utf8"
        ) as f:
            wrapper = Path(f.name)
            os.chmod(wrapper, 0o700)
            f.write(
                '#!/bin/sh\n/bin/rm -f "$0"\ncd '
                + shlex.quote(folder)
                + " || exit 1\nunset CODEX_THREAD_ID CLAUDECODE CLAUDE_CODE_SESSION_ID T3CODE_THREAD_ID WORK_BOARD_LAUNCH\n"
            )
            for key, value in extra.items():
                f.write("export " + key + "=" + shlex.quote(value) + "\n")
            f.write("exec " + shlex.join(args) + "\n")
        try:
            subprocess.run(
                ["/usr/bin/open", "-b", "com.apple.Terminal", str(wrapper)],
                check=True,
                timeout=8,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            wrapper.unlink(missing_ok=True)
            raise ValueError("Terminal could not open the session.") from None
    elif os.name == "nt":
        subprocess.Popen(args, cwd=folder, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        terminal = shutil.which("x-terminal-emulator") or shutil.which("xterm")
        if not terminal:
            raise ValueError("Install a desktop terminal to open this harness.")
        subprocess.Popen([terminal, "-e", *args], cwd=folder, env=env, start_new_session=True)


def attach(db, token, harness, owner, folder):
    row = db.execute("SELECT * FROM session_launches WHERE id=?", (token,)).fetchone()
    if (
        not row
        or row["harness"] != harness
        or row["folder"] != folder
        or row["state"] not in ("starting", "opened", "linked")
        or (row["owner"] and row["owner"] != owner)
    ):
        return False
    old = db.execute("SELECT harness FROM sessions WHERE id=?", (owner,)).fetchone()
    if old and old[0] != harness:
        raise store.Conflict("The returned session ID belongs to another harness.")
    stamp = store.timestamp()
    db.execute(
        "INSERT OR IGNORE INTO sessions VALUES(?,?,?,?,?)",
        (owner, harness, row["label"], row["project"], stamp),
    )
    db.execute(
        "INSERT OR IGNORE INTO session_imports(owner,folder,observedAt) VALUES(?,?,?)",
        (owner, folder, stamp),
    )
    db.execute("UPDATE session_launches SET state='linked',owner=? WHERE id=?", (owner, token))
    return True


def receipt(db, token):
    row = db.execute(
        "SELECT state,owner,harness FROM session_launches WHERE id=?", (token,)
    ).fetchone()
    if row["state"] == "uncertain":
        raise store.Conflict(
            "The harness did not confirm a session. Check the app or import its session before starting another."
        )
    result = dict(row)
    if row["owner"]:
        found = db.execute(
            "SELECT url FROM session_links WHERE owner=?", (row["owner"],)
        ).fetchone()
        result["url"] = session_links.destination(
            row["harness"], row["owner"], found[0] if found else None
        )
    return result


def create(db, path, data, demo=False):
    token = uuid.UUID(str(data["requestId"])).hex
    digest = store.digest(
        [
            data.get(key) or ""
            for key in ("harness", "prompt", "folder", "project", "model", "effort", "provider")
        ]
    )
    existing = db.execute("SELECT digest FROM session_launches WHERE id=?", (token,)).fetchone()
    if existing:
        if existing[0] != digest:
            raise store.Conflict("This launch request already has different settings.")
        return receipt(db, token)
    h, binary, prompt, folder, project, model, effort, provider, driver = checked(data, demo)
    label = " ".join(prompt.split())[:110]
    with store.transaction(db):
        row = db.execute("SELECT digest FROM session_launches WHERE id=?", (token,)).fetchone()
        if row:
            if row[0] != digest:
                raise store.Conflict("This launch request already has different settings.")
            return receipt(db, token)
        db.execute(
            "INSERT INTO session_launches(id,digest,harness,folder,project,label,state) VALUES(?,?,?,?,?,?,'starting')",
            (token, digest, h, folder, project, label),
        )
    owner = None
    link = ""
    try:
        if demo:
            owner = str(uuid.uuid4())
            if h == "t3":
                link = t3.url("sample", owner)
        elif h == "t3":
            args = [binary, "thread", "start", "--json", "--base-dir", str(t3.base())]
            if provider:
                args += ["--provider", provider, "--model", model]
            if effort:
                args += [
                    "--option",
                    ("reasoningEffort" if driver == "codex" else "effort") + "=" + effort,
                ]
            env = t3.environment(t3.base())
            args += [folder, "-"]
            run = subprocess.run(
                args,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=25,
                cwd=folder,
                check=True,
            )
            native = json.loads(run.stdout)
            owner = native["threadId"]
            if not t3.valid_id(owner):
                raise ValueError("T3 Code returned an invalid thread ID.")
            env = (
                env
                or t3.link_environment(native.get("link") or "", owner)
                or t3.environment(t3.base())
            )
            link = t3.url(env, owner)
        else:
            args = [binary]
            if model:
                args += ["--model", model]
            if h == "codex":
                if effort:
                    args += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
                args += ["--", prompt]
            elif h == "claude":
                owner = str(uuid.uuid4())
                args += ["--session-id", owner, "--name=" + label]
                if effort:
                    args += ["--effort", effort]
                args += ["--", prompt]
            else:
                if effort:
                    args += ["--effort", effort]
                args += ["--prompt-interactive", prompt]
            open_terminal(args, folder, {"WORK_BOARD_DB": str(path), "WORK_BOARD_LAUNCH": token})
        with store.transaction(db):
            if owner:
                if not attach(db, token, h, owner, folder):
                    raise store.Conflict("The launch receipt could not be linked.")
                if link:
                    db.execute("INSERT OR REPLACE INTO session_links VALUES(?,?)", (owner, link))
            else:
                db.execute(
                    "UPDATE session_launches SET state='opened' WHERE id=? AND state='starting'",
                    (token,),
                )
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
        sqlite3.Error,
    ) as error:
        if (
            h == "t3"
            and isinstance(error, subprocess.CalledProcessError)
            and isinstance(error.stderr, str)
        ):
            reason = error.stderr.strip()
            known = (
                "Choose a project that is open in T3 Code."
                if reason.startswith("No T3 Code project matches")
                else "Choose a T3 Code provider and model under Model and thinking effort."
                if reason.startswith("Pass modelSelection: the project has no default model.")
                else ""
            )
            if known:
                with store.transaction(db):
                    db.execute(
                        "DELETE FROM session_launches WHERE id=? AND state=\x27starting\x27",
                        (token,),
                    )
                raise ValueError(known) from None
        with store.transaction(db):
            db.execute(
                "UPDATE session_launches SET state='uncertain' WHERE id=? AND state IN ('starting','opened')",
                (token,),
            )
        raise ValueError(
            "The harness did not confirm the launch. Check the app, then use Import sessions if it opened."
        ) from None
    return receipt(db, token)
