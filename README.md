# Work Board

Work Board gives you one inbox for decisions from sessions you already use. Pick a project, read the question, and choose an answer. Type a decision under **Your answer**, or use **Ask a question** if you need more information. Use **Open session** to continue in the original app when it provides a session link.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/local-dark.png">
  <img alt="The Work Board inbox groups open decisions by priority and links to their owning sessions" src="docs/local-inbox.png" width="1000">
</picture>

## Try the local board

Use Python 3.9 or later. The local board uses the Python standard library and SQLite.

```sh
git clone https://github.com/demirelo/work-board-skill.git
cd work-board-skill
python3 -m workboard serve --demo
```

Open [the local board](http://127.0.0.1:8765). The demo uses sample data in a temporary database. To keep your own decisions, run `python3 -m workboard serve`. Choose **Import sessions** on a new board or open it from **Sessions**. Pick a project or individual sessions from Codex, Claude Code, T3 Code, Antigravity, or Gemini CLI. The T3 Code preview opens with its active and pinned threads. Enable **Session pickup** once per harness to let each linked session find its board on a normal turn. [Session setup](references/local-board.md#import-sessions)

- **New** creates a decision card or starts a session. A session uses the selected harness and project. Expand **Model and thinking effort** to override its defaults.
- **Archive session** moves a linked session to the board archive. You can also archive it in a supported native app. Restore it from **Sessions → Archived**.
- **Pick a project** at the top. Your inbox, work views, and history keep that selection. **Review next** opens the first decision for that project.
- **Review** the source and the consequence of each choice. A drawer keeps the inbox in view. Each decision keeps its own answer. Use the dedicated reviewer in **Board tools** for thread activity and keyboard triage.
- Type your own decision and select **Send answer**, or select **Ask a question** for a follow-up. Claude, Codex, or the card owner can reply. The conversation stays on the card. Only an explicit decision releases work to its owner.
- **Open session** on a linked card to continue in Codex, T3 Code, Claude Desktop, Claude Code on the web, or an Antigravity Remote Control conversation. Other sessions can expose their ID for manual pickup. See [supported session links](references/local-board.md#link-an-existing-session).
- **Send direction** in Sessions to leave a message for an exact owner. Work Board shows when the owner picks it up or replies.
- **All work** holds the Board, List, and Table views. Add a task inline or open its drawer for subtasks, comments, and activity.
- **Connect** a Gmail search, a Slack channel, Google Calendar invitations, or GitHub notifications. A watched folder also accepts email, calendar, Slack event, and JSON files.
- **Draft** with Claude Code or Codex through your signed-in CLI. The default rules engine sorts events on your machine. Select the model engine when you want model-generated drafts.
- **Approve** a versioned handoff for its owner. With reply delivery enabled, **Send reply** sends the exact approved text to the original Gmail or Slack thread after a 30-second undo period.
- **Teach** the board through approvals and dismissals. They adjust the order within a priority. You can also save a draft as a writing example for that project and source. Inspect or forget preferences at any time.

See [source setup, CLI commands, and pickup](references/local-board.md). Agents can install [the Work Board skill](SKILL.md) in their host’s skills directory. Run local commands from this repository or the installed skill directory.

## Claude artifact

The original live artifact works on claude.ai. Use its own database and pickup flow when the project already names an artifact URL.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/board-dark.png">
  <img alt="The artifact inbox with project filters, a decision queue, and choices for the selected request" src="docs/board-light.png" width="880">
</picture>

*The artifact and local screenshots use sample decisions.*

### What the artifact shows

- **Needs you** — only decision cards you can answer, urgent first, recommended
  option marked. A job that waits on you links to its card instead.
- **Other** opens the card conversation. The owning session replies through its active watcher or its next pickup. You can ask another question or confirm a choice.
- **Answered, waiting for Claude** — your clicks Claude has not acted on yet.
- **Blocked / Working / Waiting for others** — every job and who it waits for.
- **Recent decisions, Recently done, Backlog** — collapsed by default.
- **Changed since you looked** — every job updated since you last left the
  page, each with a one-line "Changed: ...".
- A heartbeat line ("Claude checked the board 5 min ago") and a stale mark on
  jobs not updated for 12 hours. Open jobs with no update for 7 days fold
  into **Stale**; Claude closes them or asks you on one card
  (`scripts/board_jobs.py lint`).

### Install the artifact

Copy this folder to `~/.claude/skills/work-board/` (or a project's
`.claude/skills/`). Then ask Claude: "set up a work board for this project".
Claude publishes `assets/board.html` as a private artifact and records its
URL in your project instructions.

Claude also sets up the recurring check that reads your answers while you
are away (every 10–15 minutes; a scheduled task if you allow one, otherwise
a session schedule it re-arms each session). The prompt it uses is in
`references/pickup-prompt.md`.

### Artifact FAQ

**We already use Jira (or Linear, GitHub Projects, Asana). Is this a second
tracker?**
No. Your tracker stays the source of truth for the team's tasks. The board
is the channel between you and Claude: the questions Claude needs you to
answer, and the status of the work Claude itself is running. A board job
that belongs to a ticket carries the ticket link and key; Claude keeps
updating the ticket in your tracker as usual. Decisions the team should see
also go to the tracker or team channel. If you want no second place at all,
use only the decision cards.

**Who can see the board?**
It is a private claude.ai artifact: only you, until you share it from the
page's Share menu. Everyone you share it with can read it; only you (the
owner or editors) and Claude can change it. Never put secrets on it.

**I run several Claude sessions on one board. Which one gets my answer?**
The session that asked. Every card stores the id of its session, and
`scripts/board_route.py` decides ownership on that id (session titles
change). Another session that sees the answer leaves it alone; if the owner
stays silent for 15 minutes, it sends the answer to the owner once. A card
with no session shows a "No session" mark. Tests:
`python3 -I scripts/test_board_route.py`.

**Why do old jobs pile up, and what clears them?**
A job stays open when its session ends without closing it. Every job now
carries its owner (`sessionId`) and a one-line `lastChange`. Each pickup runs
`scripts/board_jobs.py lint`: Claude fixes its own stale jobs at once and
puts other sessions' week-old jobs on one "Close N stale jobs?" card. Tests:
`python3 -I scripts/test_board_jobs.py`.

**How does Claude see my answers?**
At once, when a Claude session watches the board: confirming an answer also
sends a short "Send to Claude" comment that wakes that session (the page's
`comments` capability). As a fallback, a scheduled prompt ("board pickup",
for example every 15 minutes) makes Claude read new answers, act on them and
write a heartbeat. The page shows when Claude last checked.

**Can I answer in chat instead?**
Yes. Reply with the option number or your own words; Claude records the
answer on the card so the board stays complete.

## Files

- `SKILL.md` — the workflow Claude follows.
- `references/schema.md` — data fields and stages.
- `references/pickup-prompt.md` — the recurring check prompt.
- `assets/board.html` — the page template.
- `evals/` — test cases (`claude plugin eval .` runs them).
- `docs/` — README pictures.

## Run the checks

```sh
python3 -m unittest discover -s tests
python3 -I scripts/test_board_jobs.py
python3 -I scripts/test_board_route.py
```

For the desktop and mobile browser replay, install `playwright-core` in a development environment, set `CHROME_PATH` to a Chromium executable, and run `node tests/browser.cjs`. The replay creates a temporary board. See the [usability findings and fixes](docs/usability-review.md) for the four-reviewer product test.

## License

The project uses the [MIT license](LICENSE). The bundled Material Symbols font uses the [Apache 2.0 license](assets/local/work-icons-LICENSE.txt).
