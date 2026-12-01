"""Loopback HTTP interface for a single user's board."""

import html
import json
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import closing
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import (
    discussion,
    feed,
    intake,
    launch,
    session_lifecycle,
    t3_access,
    t3,
    onboarding,
    pickup_hooks,
    steering,
    store,
    tasks,
    triage,
    worker,
)

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "local"
FILES = {
    "/": ("workspace.html", "text/html"),
    "/review": ("index.html", "text/html"),
    "/review/": ("index.html", "text/html"),
    "/work-icons.woff2": ("work-icons.woff2", "font/woff2"),
    "/board.css": ("board.css", "text/css"),
    "/items.js": ("items.js", "text/javascript"),
    "/item-drawer.js": ("item-drawer.js", "text/javascript"),
    "/session-actions.js": ("session-actions.js", "text/javascript"),
    "/session-guide.js": ("session-guide.js", "text/javascript"),
    "/session-import.js": ("session-import.js", "text/javascript"),
    "/workspace.js": ("workspace.js", "text/javascript"),
    "/workspace.css": ("workspace.css", "text/css"),
    "/board.js": ("board.js", "text/javascript"),
    "/drafts.js": ("drafts.js", "text/javascript"),
    "/favicon.ico": (None, "image/x-icon"),
}


class BoardSnapshot:
    """Reuse one snapshot until a writer commits or a visible timer expires."""

    def __init__(self, db, mode, sources):
        self.db = db
        self.mode = mode
        self.sources = sources
        self.lock = threading.Lock()
        self.revision = None
        self.expires = None
        self.next_follow_scan = 0

    def get(self, when=None):
        when = when or store.now()
        with self.lock:
            if self.mode != "demo" and time.monotonic() >= self.next_follow_scan:
                self.next_follow_scan = time.monotonic() + 30
                if t3.sync_folders(self.db):
                    self.revision = None
            revision = self.db.execute("PRAGMA data_version").fetchone()[0]
            if revision != self.revision or (self.expires and when >= self.expires):
                with self.db:
                    self.db.execute("BEGIN")
                    state = store.state(self.db, when)
                deadlines = []
                for card in state["cards"]:
                    for field in ("undoUntil", "snoozedUntil"):
                        deadline = store.parse_time(card.get(field))
                        if deadline and deadline > when:
                            deadlines.append(deadline)
                    if (
                        card.get("claimedBy")
                        and not card.get("pickedUp")
                        and not card["canReconcile"]
                    ):
                        deadlines.append(store.parse_time(card["claimedAt"]) + timedelta(minutes=5))
                self.expires = min(deadlines, default=None)
                self.body = json.dumps(
                    {**state, "mode": self.mode, "sources": self.sources}
                ).encode()
                self.tag = '"' + secrets.token_hex(12) + '"'
                self.revision = revision
            return self.tag, self.body


class Workspaces:
    def __init__(self, path, mode, sources):
        self.path = Path(path)
        self.mode = mode
        self.sources = sources
        self.home = "Demo workspace" if mode == "demo" else "Personal workspace"
        self.lock = threading.Lock()
        self.boards = {}
        self.directory = self.path.parent / (self.path.name + ".workspaces")

    def catalog(self):
        with closing(store.connect(self.path)) as db:
            saved = [
                dict(row) for row in db.execute("SELECT id,name FROM workspaces ORDER BY name")
            ]
        return [{"id": "home", "name": self.home}, *saved]

    def create(self, key, name):
        key = uuid.UUID(str(key)).hex
        name = store.text_value(name, "workspace name", 80, True)
        with closing(store.connect(self.path)) as db, store.transaction(db):
            old = db.execute("SELECT name FROM workspaces WHERE id=?", (key,)).fetchone()
            if old:
                if old["name"] != name:
                    raise store.Conflict("This workspace ID is already in use.")
                return {"id": key, "name": name}
            if (
                name.casefold() == self.home.casefold()
                or db.execute("SELECT 1 FROM workspaces WHERE name=?", (name,)).fetchone()
            ):
                raise ValueError("A workspace already uses that name.")
            with closing(store.connect(self.directory / (key + ".sqlite3"))) as board:
                store.initialize(board)
            db.execute("INSERT INTO workspaces VALUES (?,?)", (key, name))
        return {"id": key, "name": name}

    def board(self, key):
        with self.lock:
            if key not in self.boards:
                path = self.path
                sources = {**self.sources, "workspace": self.home}
                if key != "home":
                    with closing(store.connect(self.path)) as db:
                        row = db.execute(
                            "SELECT name FROM workspaces WHERE id=?", (key,)
                        ).fetchone()
                    if not row:
                        raise KeyError("Unknown workspace")
                    path = self.directory / (key + ".sqlite3")
                    sources.update(
                        workspace=row["name"], folder="", github="", remote={}, replies=False
                    )
                db = store.connect(path, check_same_thread=False)
                store.initialize(db)
                self.boards[key] = (path, BoardSnapshot(db, self.mode, sources))
            return self.boards[key]

    def close(self):
        with self.lock:
            for _, snapshot in self.boards.values():
                with snapshot.lock:
                    snapshot.db.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def reply(self, code, data, content_type="application/json", tag=None):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if tag:
            self.send_header("ETag", tag)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors "
            + ("'self'" if urlsplit(self.path).path.rstrip("/") == "/review" else "'none'"),
        )
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "Use the local board address."})
        path = urlsplit(self.path).path
        if path == "/t3/callback":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.server.t3.finish(
                    "http://" + self.headers["Host"],
                    params.get("state", [""])[0],
                    params.get("code", [""])[0],
                )
                message = (
                    "T3 Code is connected. Return to Work Board to confirm your session action."
                )
                status = 200
            except (ValueError, OSError, KeyError) as error:
                message = str(error)
                status = 400
            return self.reply(
                status,
                (
                    "<!doctype html><meta charset=utf-8><title>Work Board</title><main><h1>Work Board</h1><p>"
                    + html.escape(message)
                    + "</p></main>"
                ).encode(),
                "text/html",
            )
        if path in FILES:
            name, mime = FILES[path]
            return self.reply(200, (ASSETS / name).read_bytes() if name else b"", mime)
        if path == "/api/workspaces":
            return self.reply(200, self.server.workspaces.catalog())
        if path != "/api/state":
            return self.reply(404, {"error": "Unknown path."})
        try:
            _, snapshot = self.server.workspaces.board(
                self.headers.get("X-Workboard-Workspace", "home")
            )
        except KeyError:
            return self.reply(404, {"error": "Unknown workspace."})
        tag, body = snapshot.get()
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.end_headers()
            return
        self.reply(200, body, tag=tag)

    def do_POST(self):
        if not self.local() or self.headers.get("Origin") != "http://" + self.headers.get(
            "Host", ""
        ):
            return self.reply(403, {"error": "Use the board on this computer."})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "Send JSON."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 192000:
                return self.reply(413, {"error": "Request exceeds the board limit."})
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Expected an object.")
            if self.path == "/api/workspaces":
                return self.reply(
                    200, self.server.workspaces.create(data["requestId"], data["name"])
                )
            path, snapshot = self.server.workspaces.board(
                self.headers.get("X-Workboard-Workspace", "home")
            )
            with closing(store.connect(path)) as db:
                if self.path == "/api/review":
                    if data["action"] == "send" and (
                        not snapshot.sources["replies"]
                        or store.read(db, "cards", data["id"])["sessionId"] != self.server.owner
                    ):
                        raise ValueError("Start this board with --send-replies to enable delivery.")
                    result = store.update_card(
                        db, data["id"], data["version"], data["action"], data
                    )
                elif self.path == "/api/suggest":
                    result = triage.suggest(
                        db,
                        self.server.runner,
                        data["id"],
                        data["version"],
                        data.get("direction", ""),
                        data.get("draft", ""),
                    )
                elif self.path == "/api/ask":
                    engine = data.get("engine", "owner")
                    if engine != "owner" and engine not in self.server.sources["chatEngines"]:
                        raise ValueError("Choose a responder available on this computer.")
                    result, created = discussion.ask(
                        db,
                        data["id"],
                        data["requestId"],
                        data["question"],
                        engine,
                        data.get("draft"),
                    )
                    if engine == "owner" and self.server.mode != "demo":
                        result["nativeDelivery"] = t3.deliver(db, path, result, "question")
                    if created and engine != "owner":
                        model = (
                            self.server.model if self.server.sources["engine"] == engine else None
                        )
                        threading.Thread(
                            target=discussion.answer_with_model,
                            args=(path, result, model),
                            daemon=True,
                        ).start()
                elif self.path == "/api/session":
                    result = discussion.register(
                        db,
                        data["id"],
                        data["harness"],
                        data["label"],
                        data["project"],
                        data.get("url"),
                    )
                elif self.path == "/api/session/instructions":
                    if self.server.mode == "demo":
                        raise ValueError("Open a personal board to connect a session.")
                    result = {"instructions": steering.posting_instructions(db, path, data["owner"])}
                elif self.path == "/api/session/options":
                    result = launch.catalog(db, self.server.mode == "demo")
                elif self.path == "/api/session/start":
                    result = launch.create(db, path, data, self.server.mode == "demo")
                elif self.path == "/api/session/archive-info":
                    session = next(
                        (s for s in store.state(db)["sessions"] if s["id"] == data.get("id")), None
                    )
                    if not session:
                        raise ValueError("This session is not linked.")
                    kind = session_lifecycle.native_kind(session, self.server.mode == "demo")
                    result = {
                        "native": kind,
                        "connected": self.server.t3.connected(path) if kind == "t3" else bool(kind),
                        "session": session,
                    }
                elif self.path == "/api/session/archive":
                    result = session_lifecycle.change(
                        db, path, data, self.server.t3, self.server.mode == "demo"
                    )
                elif self.path == "/api/t3/connect":
                    if self.server.mode == "demo":
                        raise ValueError("Use a personal board to connect T3 Code.")
                    result = self.server.t3.begin(path, "http://" + self.headers["Host"])
                elif self.path == "/api/import/preview":
                    result = self.server.previews.preview(
                        db, path, data.get("includeT3History", False)
                    )
                elif self.path == "/api/import/apply":
                    result = self.server.previews.apply(db, path, data)
                elif self.path == "/api/import/pickup":
                    demo = self.server.mode == "demo"
                    if "enabled" in data:
                        if demo:
                            raise ValueError("Open a personal board to enable session pickup.")
                        if type(data["enabled"]) is not bool:
                            raise ValueError("Choose Enable or Disable.")
                        pickup_hooks.configure(path, data["harness"], data["enabled"])
                    result = (
                        {"connections": [], "folders": onboarding.follow_folders(db)}
                        if demo
                        else pickup_hooks.overview(db, path)
                    )
                    result["demo"] = demo
                elif self.path == "/api/import/unfollow":
                    harness = store.text_value(data["harness"], "harness", 32, True)
                    folder = store.text_value(data["folder"], "project folder", 4096, True)
                    result = onboarding.unfollow(db, harness, folder)
                elif self.path == "/api/direction":
                    result = steering.send(db, data)
                    if data.get("native") is True and self.server.mode != "demo":
                        result["nativeDelivery"] = t3.deliver(db, path, result, "direction")
                elif self.path == "/api/task":
                    result = tasks.update(db, data)
                elif self.path == "/api/new":
                    title = intake.text(data, "title", 500, True)
                    owner = data.get("owner") or self.server.owner
                    if (
                        owner != self.server.owner
                        and not db.execute(
                            "SELECT 1 FROM sessions s LEFT JOIN session_lifecycle a ON a.owner=s.id WHERE s.id=? AND a.archivedAt IS NULL",
                            (owner,),
                        ).fetchone()
                    ):
                        raise ValueError("Choose an active owning session.")
                    event = dict(
                        source="Manual",
                        kind="decision",
                        eventId=uuid.UUID(str(data["requestId"])).hex
                        if "requestId" in data
                        else secrets.token_hex(16),
                        title=title,
                        question=title,
                        body=intake.text(data, "body"),
                        priority=data.get("priority", "today"),
                        options=data.get("options", []),
                        blocks=intake.text(data, "blocks", 1000),
                        recommendFirst=data.get("recommendFirst") is True,
                        reason="You added this decision.",
                    )
                    key, _ = intake.ingest(
                        db,
                        event,
                        intake.text(data, "project", 160) or "Personal",
                        owner,
                    )
                    result = dict(id=key)
                elif self.path == "/api/reconcile":
                    result = store.reconcile(
                        db, data["id"], data["version"], data["resolution"], data["evidence"]
                    )
                elif self.path == "/api/forget":
                    group = data["scope"]
                    if (
                        not isinstance(group, list)
                        or len(group) != 2
                        or not all(isinstance(s, str) for s in group)
                    ):
                        raise ValueError("Invalid preference.")
                    store.forget(db, group)
                    result = {"ok": True}
                else:
                    return self.reply(404, {"error": "Unknown path."})
                self.reply(200, result)
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            self.reply(
                503, {"error": "The local service could not complete this request. Try again."}
            )
        except store.Conflict as exc:
            self.reply(409, {"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(400, {"error": str(exc)})


def serve(
    path, port, mode, folder, github, project, owner, engine, runner, remote, replies, model=None
):
    stop = threading.Event()
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.db_path, http.mode, http.owner = path, mode, owner
        http.runner = runner
        http.model = model
        http.replies = replies
        http.sources = dict(
            folder=str(folder or ""),
            github=github,
            engine=engine,
            owner=owner,
            remote=remote,
            replies=replies,
            chatEngines=[name for name in ("claude", "codex") if shutil.which(name)],
        )
        http.workspaces = Workspaces(path, mode, http.sources)
        http.t3 = t3_access.Access()
        http.previews = onboarding.Previews(onboarding.sample_scan if mode == "demo" else None)
        if replies:
            threading.Thread(target=worker.send_loop, args=(path, owner, stop), daemon=True).start()
        if folder or github or remote:
            threading.Thread(
                target=feed.watch,
                args=(path, folder, github, project, owner, runner, remote, stop),
                daemon=True,
            ).start()
        print(f"Work board listening at http://127.0.0.1:{http.server_port}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            http.workspaces.close()
