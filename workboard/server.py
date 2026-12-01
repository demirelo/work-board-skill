"""Loopback HTTP interface for a single user's board."""

import json
import secrets
import shutil
import subprocess
import threading
from contextlib import closing
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import discussion, feed, intake, store, triage, worker

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "local"
FILES = {
    "/": ("index.html", "text/html"),
    "/board.css": ("board.css", "text/css"),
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

    def get(self, when=None):
        when = when or store.now()
        with self.lock:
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
            "default-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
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
        if path in FILES:
            name, mime = FILES[path]
            return self.reply(200, (ASSETS / name).read_bytes() if name else b"", mime)
        if path != "/api/state":
            return self.reply(404, {"error": "Unknown path."})
        tag, body = self.server.snapshot.get()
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
            with closing(store.connect(self.server.db_path)) as db:
                if self.path == "/api/review":
                    if data["action"] == "send" and (
                        not self.server.replies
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
                    if created and engine != "owner":
                        model = (
                            self.server.model if self.server.sources["engine"] == engine else None
                        )
                        threading.Thread(
                            target=discussion.answer_with_model,
                            args=(self.server.db_path, result, model),
                            daemon=True,
                        ).start()
                elif self.path == "/api/new":
                    title = intake.text(data, "title", 500, True)
                    event = dict(
                        source="Manual",
                        eventId=secrets.token_hex(16),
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
                        self.server.owner,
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
        except (OSError, subprocess.SubprocessError):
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
        monitor = store.connect(path, check_same_thread=False)
        http.snapshot = BoardSnapshot(monitor, mode, http.sources)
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
            with http.snapshot.lock:
                monitor.close()
