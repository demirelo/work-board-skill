"""Reversible session archive and outstanding board work."""

import shutil
import subprocess
from functools import lru_cache
from urllib.parse import parse_qs, urlsplit

from scripts.board_jobs import CLOSED
from . import session_links, store, t3


def work(cards, jobs, directions):
    result = {}

    def count(owner, kind):
        if owner:
            row = result.setdefault(owner, {})
            row[kind] = row.get(kind, 0) + 1

    for card in cards:
        owner = card.get("sessionId")
        if card.get("status") == "answered":
            count(owner, "completed" if card.get("pickedUp") else "handoffs")
            continue
        if card.get("bucket") != "reference" and card.get("view") != "reference":
            count(owner, "decisions")
        for msg in card.get("questions", []):
            if msg.get("engine") == "owner" and msg.get("answer") is None and not msg.get("error"):
                count(owner, "questions")
    for job in jobs:
        if job.get("stage") not in CLOSED:
            count(job.get("sessionId"), "jobs")
        elif job.get("stage") == "done":
            count(job.get("sessionId"), "completed")
    for direction in directions:
        if not direction["receivedAt"]:
            count(direction["owner"], "queued")
    return result


@lru_cache(maxsize=8)
def codex_archive_available(binary):
    if not binary:
        return False
    try:
        for action in ("archive", "unarchive"):
            result = subprocess.run(
                [binary, action, "--help"], capture_output=True, text=True, timeout=3
            )
            if result.returncode or "codex " + action + " " not in result.stdout:
                return False
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def native_kind(session, demo=False):
    if demo:
        return ""
    if (
        session["harness"] == "codex"
        and session_links.native_id(session["id"])
        and codex_archive_available(shutil.which("codex"))
    ):
        if not parse_qs(urlsplit(session.get("url") or "").query).get("hostId"):
            return "codex"
    if session["harness"] == "t3":
        env = t3.environment(t3.base())
        if env and t3.link_environment(session.get("url") or "", session["id"]) == env:
            return "t3"
    return ""


def change(db, path, data, access, demo=False):
    owner = store.text_value(data.get("id"), "session ID", 180, True)
    action = data.get("action")
    if (
        action not in ("archive", "restore")
        or type(data.get("version")) is not int
        or type(data.get("native", False)) is not bool
    ):
        raise ValueError("Choose an archive action and the current session version.")
    archive = action == "archive"
    with store.transaction(db):
        session = db.execute(
            "SELECT s.*,l.url FROM sessions s LEFT JOIN session_links l ON l.owner=s.id WHERE s.id=?",
            (owner,),
        ).fetchone()
        if not session:
            raise ValueError("This session is not linked.")
        session = dict(session)
        old = db.execute("SELECT * FROM session_lifecycle WHERE owner=?", (owner,)).fetchone()
        version = old["version"] if old else 0
        if data["version"] != version:
            raise store.Conflict("This session changed. Review its current state.")
        use_native = data.get("native", False)
        restoring_harness = not archive and use_native and old and old["nativeArchived"]
        if bool(old and old["archivedAt"]) == archive and not restoring_harness:
            raise store.Conflict("This session already has that archive state.")
        if use_native:
            kind = native_kind(session, demo)
            if not kind:
                raise ValueError("This session supports the Work Board archive.")
            if archive:
                current = store.state(db)
                counts = work(current["cards"], current["jobs"], current["directions"]).get(
                    owner, {}
                )
                if any(n for k, n in counts.items() if k != "completed"):
                    raise store.Conflict(
                        "This session still has board work. Finish it or choose the board archive."
                    )
            if kind == "codex":
                try:
                    run = subprocess.run(
                        [shutil.which("codex"), "archive" if archive else "unarchive", owner],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    raise ValueError(
                        "Codex did not confirm the change. Check the session in Codex."
                    ) from None
                if run.returncode:
                    raise ValueError(
                        "Codex declined the change. Check this session in Codex or use the board archive."
                    )
            else:
                access.organize(path, owner, session["url"], archive)
        db.execute(
            "INSERT OR REPLACE INTO session_lifecycle(owner,archivedAt,version,nativeArchived) VALUES(?,?,?,?)",
            (
                owner,
                store.timestamp() if archive else None,
                version + 1,
                (archive if use_native else bool(old and old["nativeArchived"])),
            ),
        )
    return {"id": owner, "version": version + 1, "archived": archive}
