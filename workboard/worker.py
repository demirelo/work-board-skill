"""Deliver frozen approvals to an explicitly selected local handler."""

import json
import subprocess
import sys
import time
from contextlib import closing

from . import delivery, store


def deliver(db, owner, handler, when=None):
    current = when or store.now()
    mode = "reply" if handler is None else "agent"
    for card in store.records(db, "cards"):
        if not store.ready(card, owner, current, mode):
            continue
        try:
            claimed = store.pickup(
                db, card["id"], card["version"], owner, "claim", when=current, delivery=mode
            )
        except store.Conflict:
            continue
        packet = claimed["handoff"]
        try:
            if handler is None:
                receipt = delivery.send(packet)
            else:
                proc = subprocess.run(
                    [str(handler)],
                    input=json.dumps(packet),
                    text=True,
                    capture_output=True,
                    timeout=180,
                )
                if proc.returncode != 0:
                    raise ValueError(f"handler exited {proc.returncode}")
                receipt = json.loads(proc.stdout)
            if not isinstance(receipt, dict) or receipt.get("key") != packet["key"]:
                raise ValueError("receipt does not match the approved handoff")
            store.pickup(
                db,
                card["id"],
                claimed["version"],
                owner,
                "complete",
                packet["key"],
                receipt.get("outcome"),
                when=current,
            )
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            with store.transaction(db):
                latest = store.read(db, "cards", card["id"])
                if latest["version"] == claimed["version"]:
                    latest["deliveryError"] = str(exc)[:500]
                    store.write(db, "cards", card["id"], latest, latest["version"])
            print(
                f"{card['id']}: check delivery before resuming this claim ({exc})", file=sys.stderr
            )
            return False
    return True


def run(db, owner, handler, once):
    while True:
        ok = deliver(db, owner, handler)
        if once or not ok:
            return ok
        time.sleep(2)


def send_loop(path, owner, stop):
    with closing(store.connect(path)) as db:
        while not stop.is_set():
            deliver(db, owner, None)
            stop.wait(2)
