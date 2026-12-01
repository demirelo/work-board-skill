"""Workspace-scoped import selections. Scan results stay out of board storage until selected."""

import secrets
import threading
import time
from datetime import timedelta

from . import discovery, session_links, store, t3


def sample_scan(include_t3_history=False):
    examples = [
        ("codex", "Atlas", "Review the mobile layout", False),
        ("claude", "Atlas", "Choose the release scope", True),
        ("antigravity", "Studio", "Prepare the preview", False),
        ("gemini", "Studio", "Check the onboarding copy", False),
        ("t3", "Studio", "Review the release checklist", False),
    ]
    result = []
    for n, (harness, project, label, active) in enumerate(examples, 1):
        owner = f"a1000000-0000-4000-8000-{n:012d}"
        result.append(
            dict(
                key=harness + ":" + owner,
                id=owner,
                harness=harness,
                project=project,
                label=label,
                active=active,
                t3Section="Active in T3 Code" if harness == "t3" else "",
                folder="/examples/" + project,
                url="https://app.t3.codes/threads/sample/" + owner if harness == "t3" else "",
                observedAt=store.timestamp(store.now() - timedelta(hours=n)),
            )
        )
    return {
        "sessions": result,
        "sources": [{"harness": h, "status": "available"} for h in discovery.HARNESSES],
    }


class Previews:
    def __init__(self, reader=None):
        self.reader = reader or discovery.scan
        self.lock = threading.Lock()
        self.cache = {}

    def preview(self, db, path, include_history=False):
        if type(include_history) is not bool:
            raise ValueError("Choose whether to include T3 Code history.")
        scan = self.reader(include_t3_history=True) if include_history else self.reader()
        now = time.monotonic()
        token = secrets.token_urlsafe(24)
        entries = {x["key"]: x for x in scan["sessions"]}
        with self.lock:
            self.cache = {k: v for k, v in self.cache.items() if v[0] > now}
            if len(self.cache) >= 32:
                del self.cache[next(iter(self.cache))]
            self.cache[token] = (now + 900, str(path), entries)
        owners = {r["id"]: r["harness"] for r in db.execute("SELECT id,harness FROM sessions")}
        archived = {
            r[0]
            for r in db.execute("SELECT owner FROM session_lifecycle WHERE archivedAt IS NOT NULL")
        }
        follows = {
            (r["harness"], r["folder"])
            for r in db.execute("SELECT harness,folder FROM session_folders")
        }
        rows = []
        for x in entries.values():
            rows.append(
                {
                    k: x[k]
                    for k in (
                        "key",
                        "id",
                        "label",
                        "project",
                        "harness",
                        "observedAt",
                        "active",
                        "folder",
                    )
                }
                | {
                    "t3Section": x.get("t3Section", ""),
                    "linked": owners.get(x["id"]) == x["harness"],
                    "archived": x["id"] in archived,
                    "conflict": x["id"] in owners and owners[x["id"]] != x["harness"],
                    "following": (x["harness"], x["folder"]) in follows,
                }
            )
        return {"token": token, "sessions": rows, "sources": scan["sources"]}

    def apply(self, db, path, data):
        with self.lock:
            hit = self.cache.get(data.get("token"))
        if not hit or hit[0] < time.monotonic() or hit[1] != str(path):
            raise ValueError("This preview expired. Scan again before importing.")
        entries = hit[2]
        keys = data.get("keys")
        follow = data.get("follow", False)
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= len(entries)
            or not all(isinstance(k, str) and k in entries for k in keys)
            or type(follow) is not bool
        ):
            raise ValueError("Choose sessions from this preview.")
        added = 0
        existing = 0
        chosen = set(keys)
        folders = set()
        with store.transaction(db):
            for key in sorted(chosen):
                x = entries[key]
                owner = db.execute(
                    "SELECT harness,project FROM sessions WHERE id=?", (x["id"],)
                ).fetchone()
                if owner and owner["harness"] != x["harness"]:
                    raise store.Conflict(
                        "Two harnesses use the same session ID. Choose the session that owns it."
                    )
                if owner:
                    existing += 1
                else:
                    add(db, x)
                    added += 1
                db.execute(
                    "INSERT OR IGNORE INTO session_imports(owner,folder,observedAt) VALUES(?,?,?)",
                    (x["id"], x["folder"], x["observedAt"]),
                )
                if x["folder"] and follow:
                    if x["harness"] == "t3":
                        db.execute(
                            "INSERT OR IGNORE INTO t3_follow_cursors VALUES(?,?,?,?)",
                            (
                                x["folder"],
                                t3.link_environment(x.get("url") or "", x["id"]),
                                store.timestamp(),
                                "",
                            ),
                        )
                    folders.add((x["harness"], x["folder"]))
                    db.execute(
                        "INSERT OR IGNORE INTO session_folders VALUES(?,?,?)",
                        (x["harness"], x["folder"], owner["project"] if owner else x["project"]),
                    )
                db.execute(
                    "DELETE FROM session_exclusions WHERE harness=? AND owner=?",
                    (x["harness"], x["id"]),
                )
            if folders:
                for key, x in entries.items():
                    if key not in chosen and (x["harness"], x["folder"]) in folders:
                        db.execute(
                            "INSERT OR IGNORE INTO session_exclusions VALUES(?,?,?)",
                            (x["harness"], x["folder"], x["id"]),
                        )
        return {
            "added": added,
            "existing": existing,
            "folders": len(folders),
            "harnesses": sorted({entries[k]["harness"] for k in chosen}),
        }


def add(db, item):
    db.execute(
        "INSERT INTO sessions(id,harness,label,project,seenAt) VALUES(?,?,?,?,?)",
        (item["id"], item["harness"], item["label"], item["project"], item["observedAt"]),
    )
    if item.get("url"):
        link = session_links.destination(item["harness"], item["id"], item["url"])
        db.execute("INSERT INTO session_links(owner,url) VALUES(?,?)", (item["id"], link))


def follow_folders(db):
    return [
        dict(r)
        for r in db.execute(
            "SELECT harness,folder,project FROM session_folders ORDER BY project,harness,folder"
        )
    ]


def unfollow(db, harness, folder):
    with store.transaction(db):
        if harness == "t3":
            db.execute("DELETE FROM t3_follow_cursors WHERE folder=?", (folder,))
        db.execute("DELETE FROM session_folders WHERE harness=? AND folder=?", (harness, folder))
        db.execute("DELETE FROM session_exclusions WHERE harness=? AND folder=?", (harness, folder))
    return {"removed": True}
