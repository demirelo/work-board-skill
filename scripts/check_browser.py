"""Run isolated Work Board UI checks in a local Chromium executable."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = {
    "focus": dict(auto=True, retained=True, range=True, noSteal=True, removed=True),
    "job_link_focus": dict(initial=True, preserved=True, ambiguous=True, linkChanged=True, removed=True,
                           groupChanged=True, outsideRetained=True, hiddenDuplicate=True, noNavigation=True),
    "integrity": dict(unknownStageShown=True, unexpectedError=False, wroteActualId=True),
    "write": dict(preservedOnSuccess=True, preservedOnError=True, writeShape=True),
    "stale_scale": dict(initiallyWorking=True, onlyOldStale=True, ageAdvanced=True, draftRetained=True),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chromium", type=Path, help="Path to local Chromium or chrome-headless-shell")
    chromium = parser.parse_args().chromium.resolve(strict=True)
    board = (HERE.parent / "assets" / "board.html").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="work-board-browser-test-") as scratch:
        scratch = Path(scratch)
        for case, expected in EXPECTED.items():
            page = scratch / f"{case}.html"
            fixture = (HERE / "browser_fixtures" / f"{case}.js").read_text(encoding="utf-8")
            page.write_text(board.replace("<script>", f"<script>\n{fixture}\n</script>\n<script>", 1),
                            encoding="utf-8")
            result = subprocess.run(
                [str(chromium), "--headless", "--disable-background-networking", "--disable-sync",
                 "--no-first-run", f"--user-data-dir={scratch / case}", "--dump-dom",
                 "--virtual-time-budget=1500", page.as_uri()],
                capture_output=True, text=True, timeout=30, check=True,
            )
            match = re.search(fr'<output id="{case}-output">(.*?)</output>', result.stdout)
            if not match:
                raise AssertionError(f"{case}: fixture did not finish")
            actual = json.loads(match.group(1))
            if actual != expected:
                raise AssertionError(f"{case}: expected {expected}, got {actual}")
            print(f"{case}: pass")


if __name__ == "__main__":
    main()
