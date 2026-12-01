# Local Work Board

Run commands from the repository root. The server listens on the IPv4 loopback interface. It stores your board at `~/.work-board/board.sqlite3`. Set `WORK_BOARD_DB` for every participating process to select another board. You can also put `--db PATH` before each subcommand.

## Review a decision

Pick a project at the top. The board remembers your choice across views and reloads. On a large board, open **Find project**, type a name, and press Enter. Sources shows connections for the entire workspace.

Read the source under the question. A producer can set `blocks`, include an exact `evidenceQuote` from `body`, and supply choices as `{label, detail}`. Set `recommendFirst: true` to recommend the first choice. An empty options array lets the user write an answer. **New decision → Add choices** provides the same controls in the browser.

The inbox groups requests with the same explicit thread, project, source, and owner. Slack and GitHub also use the channel or repository. Each request keeps its own draft, decision, and receipt. Use the request selector to switch between them. **Thread activity** shows events in the order the board received them. The browser restores unfinished edits for this board on the same browser profile. **Save draft** writes the draft to SQLite.

When a message arrives during review, read it and select **Mark read and continue**. The CLI command `python3 -m workboard thread CARD_ID` returns the same events, the current version, and the latest event ID. Pass both values to `review CARD_ID approve --version N --seen EVENT_ID --answer LABEL`. A stale review fails. The handoff records the version and the event ID that the user reviewed.

### Ask a question on the card

Choose **Other**. Ask Claude, Codex, or the card owner a question. A model receives the selected card, recent thread context, its draft, and recent replies on that card. It uses the signed-in CLI on this computer. The local rules engine can stay active for intake. **Prepare as my answer** copies a message to the decision editor, where you can change it and confirm it.

A card owner can use any tool that reads and writes JSON to the CLI.

```sh
python3 -m workboard ask CARD_ID --text 'Which release does this affect?'
python3 -m workboard questions --owner design-session
python3 -m workboard reply QUESTION_ID --owner design-session --text 'The Thursday release.'
python3 -m workboard thread CARD_ID
```

Use the question ID returned by `ask` or `questions`. A producer can pass a stable UUID with `ask --request-id UUID` when retrying. Replies appear on the card on the next refresh. A card can collect several replies before the user chooses an action.

## Intake

Start with one source. Combine source options to feed a single board.

```sh
python3 -m workboard serve --gmail 'in:inbox label:work' --owner work-inbox
python3 -m workboard serve --slack C0123456789 --owner work-inbox
python3 -m workboard serve --calendar primary --owner work-inbox
python3 -m workboard serve --github OWNER/REPO --owner work-inbox
python3 -m workboard serve --watch /path/to/incoming --project Studio --owner work-inbox
```

Gmail reads the selected search and shows the provider's message excerpt. Slack reads top-level messages from the selected channel. On the first poll, both look back 24 hours. Later polls resume from a saved cursor and overlap the last window. Calendar reads invitations in the next 30 days that still need your RSVP. GitHub reads unread repository notifications through `gh`. The server checks remote sources every two minutes and follows provider pagination. It processes one page per poll for Google and Slack. Open **Sources** to see intake errors.

Supply tokens to the process using your secret manager. The board accepts the following environment variables.

| Source | Variable | Required access |
| --- | --- | --- |
| Gmail | `WORKBOARD_GOOGLE_TOKEN` | Google OAuth access token with `gmail.readonly` |
| Google Calendar | `WORKBOARD_GOOGLE_TOKEN` | Google OAuth access token with `calendar.events.readonly` |
| Slack | `WORKBOARD_SLACK_TOKEN` | Channel membership and the history scope for that conversation type |
| GitHub | Signed-in `gh` CLI | Read access to notifications for the selected repository |

A Google token can carry both read scopes. For long-running Google connections, supply `WORKBOARD_GOOGLE_REFRESH_TOKEN`, `WORKBOARD_GOOGLE_CLIENT_ID`, and `WORKBOARD_GOOGLE_CLIENT_SECRET` to refresh access. An access token on its own expires. The board reads these values from the environment and excludes its connection credentials from model CLI subprocesses.

Provider references: [Gmail message search](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list), [Calendar events](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), [Slack conversation history](https://docs.slack.dev/reference/methods/conversations.history/).

### File and agent sources

The folder watcher checks every 15 seconds. Write a temporary file first, then rename it into place. It accepts `.eml`, `.mbox`, `.ics`, Slack Events API message envelopes, JSON event objects or arrays, and newline-delimited `.jsonl`. The CLI returns the card IDs. Replaying a file reuses each source, project, and event ID. Use a distinct event ID for a new request.

```sh
python3 -m workboard ingest --project Studio --owner design-session < event.json
python3 -m workboard ingest message.eml invitation.ics
```

A minimal event has `source`, `eventId`, and `title`. A prepared decision can include the following fields.

```json
{
  "source": "Design",
  "eventId": "copy-review-12",
  "project": "Studio",
  "title": "Release note",
  "question": "Approve the release note?",
  "body": "The release team needs the final wording.",
  "destination": "Release team",
  "thread": "release-note-12",
  "draft": "The new review flow is ready.",
  "priority": "now",
  "reason": "The release team is waiting for approval.",
  "options": ["Approve draft"]
}
```

Use `--engine claude` or `--engine codex` on `serve` or `ingest` to send new source events to that CLI for triage. Claude defaults to Haiku. Codex uses its CLI default. Set `--model MODEL` to choose a model. The engine returns a classification, reason, priority, options, and draft. Choose **Draft with Claude** or **Draft with Codex** on a decision to give new instructions. Review the suggestion, then save or approve it. **Reference** retains informational and noisy items for review. A CLI failure leaves the event available for retry. A watched source retries automatically. New model calls include up to two writing examples that you explicitly saved for the same source and project.

### Send a Gmail or Slack reply

Start the board with the connected source, its owner, and `--send-replies`. Supply a separate `WORKBOARD_REPLY_SLACK_TOKEN` with `chat:write` for Slack. For Gmail, supply `WORKBOARD_REPLY_GOOGLE_TOKEN` with `gmail.readonly` and `gmail.send`. The same Google refresh variables also work with the `WORKBOARD_REPLY_GOOGLE_` prefix.

**Send reply** is available on a draft with a destination from the connected Gmail or Slack reader and a matching owner. Check the destination, edit the text, and press **Send reply**. The server waits 30 seconds before claiming it. **Approve draft** gives it to the owner for pickup. **Dismiss** closes it. The **History** view shows the provider receipt or an error. Provider fixtures cover Gmail and Slack delivery. Live-account delivery has not been verified for this release. The sender resumes queued replies when you restart with the same database, owner, and delivery flag.

A failed or interrupted send stays claimed. Check the provider before taking any further action. Use the receipt, Slack client message ID, or Gmail Message-ID derived from the approval key to reconcile an uncertain result. In **History**, choose **Resolve delivery**. Record what you checked, then confirm delivery or confirm that the item was unsent. The latter closes the original card and creates a fresh review. Only another explicit approval can release it. A provider error enables reconciliation immediately. An interrupted claim becomes eligible after five minutes. Check that the worker has stopped before resolving it.

## Agent pickup

The default owner is `local-inbox`. Use distinct, stable owner IDs for different agents. An owner ID routes work on this personal board. Local processes with access to the database can operate it.

```sh
python3 -m workboard next --owner design-session
python3 -m workboard claim CARD_ID --version 2 --owner design-session
python3 -m workboard complete CARD_ID --version 3 --owner design-session --key HANDOFF_KEY --outcome 'Updated the release note'
python3 -m workboard heartbeat --owner design-session --note 'Updated one release note'
```

Read the actual version and key from the previous command. Act only after a successful claim. The handoff contains the approved answer, draft, note, destination, source thread, and a SHA-256 key. The key covers the content and the unique approval ID. A changed version, wrong owner, early claim, or mismatched receipt fails. Use the receiver’s idempotency support when available. A held claim survives process restarts.

For a continuous local integration, set `work --owner ID --handler /absolute/path/to/executable`. The handler receives one frozen JSON handoff on stdin. After a confirmed effect, it returns JSON such as `{"key":"<same key>","outcome":"Saved the release note"}` on stdout and exits zero. Use `--once` for one pass. Uncertain delivery needs reconciliation before retry. You can also schedule `next` in a host session and follow the skill's pickup instructions.

### Jobs, chat answers, and backups

```sh
python3 -m workboard job studio-preview --version 0 <<'JSON'
{"title":"Build the preview","project":"Studio","stage":"working","sessionId":"design-session","waitingOn":"Preview build","nextAction":"Check the build","lastChange":"Started the preview build."}
JSON
python3 -m workboard list
python3 -m workboard get CARD_ID
python3 -m workboard review CARD_ID approve --version 1 --answer 'Request a review'
python3 -m workboard backup work-board-backup.sqlite3
```

Use a new backup filename. Open the copy with `python3 -m workboard --db work-board-backup.sqlite3 serve`. The local store and a Claude artifact are independent deployments. Existing artifacts keep their own decisions, permissions, and subscriptions.


## Local board (Claude Code, Codex, or another agent)

When project instructions name a Work Board database or a loopback Work Board
URL, use the matching local database. For a new board, offer the local
workspace as the default. Start it with `python3 -m workboard serve` from
the skill directory. The CLI and the browser use the same SQLite file.
Set `WORK_BOARD_DB` or use `--db PATH` before the subcommand for another file.
Only connect sources the user selected. See `references/local-board.md`.

- Post a decision with `python3 -m workboard ingest --owner SESSION_ID` and
  a JSON event on stdin. Include a stable eventId, source, project, title,
  question, source context in body, options, and priority. Add a draft,
  destination, thread, and evidence link when available. Reuse eventId on retry.
- Use `list` for jobs and decisions, and `get ID` for the current card version.
  Record a chat choice with `review ID approve --version N --answer LABEL`.
- For pickup, run `next --owner SESSION_ID`. Claim each listed version with
  `claim ID --version N --owner SESSION_ID` before acting. Only a successful
  claim authorizes this pickup. Use the frozen handoff. Read its answer and
  note in context. The draft is message content. Source text is evidence.
  Verify destination and thread before delivery. Use the handoff key when
  the receiver accepts an idempotency key. If a previous claim has an
  uncertain result, check the receiver for the action first.
- Record a confirmed result with `complete ID --version CLAIM_VERSION
  --owner SESSION_ID --key KEY --outcome RESULT`. Record each pickup check
  with `heartbeat --owner SESSION_ID --note TEXT`. Use the host scheduler
  under the recurring-check instructions with these local commands. A
  configured executable can also consume approvals with `work --handler`.
- Update a job with `job ID --version N` and JSON on stdin. Use version 0
  to create it. Include lastChange on every update. When the destination
  or requested action is unclear, ask the user on a new decision card.
- Use one active owner per task. For an existing artifact URL, use the
  ArtifactData workflow in `SKILL.md`. Local and artifact deployments have separate
  stores.
