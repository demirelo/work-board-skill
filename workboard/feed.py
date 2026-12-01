"""Run the same adapters once or while a board is open."""

import json
import subprocess
import time
from contextlib import closing

from . import connections, intake, store

EXTENSIONS = {".eml", ".mbox", ".ics", ".json", ".jsonl"}


def watch(path, folder, github, project, owner, runner, remote, stop):
    seen = {}
    next_github = 0
    next_poll = {}
    while not stop.is_set():
        errors = []
        with closing(store.connect(path)) as db:
            try:
                files = sorted(folder.iterdir()) if folder else []
            except OSError as exc:
                files = []
                errors.append(str(exc))
            for file in files:
                if stop.is_set():
                    return
                if file.suffix.lower() not in EXTENSIONS or not file.is_file() or file.is_symlink():
                    continue
                try:
                    stat = file.stat()
                    mark = (stat.st_size, stat.st_mtime_ns)
                    if seen.get(file) == mark:
                        continue
                    intake.consume(db, intake.read_file(file), project, owner, runner)
                    seen[file] = mark
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    errors.append(f"{file.name}: {exc}")
            if github and time.monotonic() >= next_github:
                try:
                    intake.consume(db, intake.github_events(github), project, owner, runner)
                    store.set_setting(db, "githubError", "")
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    store.set_setting(db, "githubError", str(exc))
                next_github = time.monotonic() + 120
            for name, target in remote.items():
                if time.monotonic() < next_poll.get(name, 0):
                    continue
                delay = 120
                try:
                    connections.poll(db, name, target, project, owner, runner)
                    store.set_setting(db, name + "Error", "")
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    delay = max(delay, getattr(exc, "retry_after", 0))
                    store.set_setting(db, name + "Error", str(exc))
                next_poll[name] = time.monotonic() + delay
            store.set_setting(
                db, "intake", json.dumps(dict(checkedAt=store.timestamp(), errors=errors[:5]))
            )
        stop.wait(15)
