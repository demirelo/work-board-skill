"""Native harness entrypoint. An unavailable board must not block the user's turn."""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workboard import pickup_hooks  # noqa: E402

if __name__ == "__main__":
    try:
        result = pickup_hooks.run(Path(sys.argv[1]), sys.argv[2], sys.stdin.buffer)
    except (IndexError, OSError, ValueError, sqlite3.Error):
        result = {}
    print(json.dumps(result))
