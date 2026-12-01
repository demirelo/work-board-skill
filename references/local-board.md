# Local Work Board

Run commands from the repository root. The server listens on the IPv4 loopback interface. It stores your board at `~/.work-board/board.sqlite3`. Set `WORK_BOARD_DB` for every participating process to select another board. You can also put `--db PATH` before each subcommand.

## Import sessions

Choose **Import sessions** in the empty Inbox or in **Sessions**. Work Board scans local session indexes and groups the results by project folder. Search by session title, project, or folder. **Open now** shows Claude Code sessions with a live local process and a session socket. Other rows show the last known activity. Most harnesses show recent activity from the last 14 days. T3 Code starts with its active and pinned threads, even when their last activity was earlier. In the T3 Code filter, choose **Show recent T3 history** to include settled, snoozed, and migrated threads from the last 14 days. Each harness has a preview limit of 160. A thread can be active in the T3 sidebar while its model is idle.

Select individual sessions or use a project checkbox. The import adds their native IDs, titles, folders, and activity times to this workspace. Conversation messages stay in the harness. A native ID keeps a card linked to its owner even if two sessions have the same name. Cloud-only sessions with no local record can use **Link manually**.

Choose **Enable** for each harness that should pick up work. On the next supported turn, the harness gives a linked session the skill path, the board database, its owner ID, and the number of pending items. **Pickup checked** appears after the hook runs. A queued direction shows **Received** only when its owner acknowledges it. Follow any trust or reload prompt in the harness.

With Claude pickup enabled, an explicit question in the native next-step box also creates an Inbox card for its linked session. It includes the question, choices, and recap. A recap alone creates no card. If a session already posted the decision, it can put `Work Board decision: CARD_ID` on its own line in the recap to use that card. Answer on the board for normal owner pickup.

After import, open **View linked sessions**. **Ask a session** drafts a request for its next decision. Choose a session, edit the request, and send it. Select its name to read a reply under **Directions**. Answer its decision card in **Inbox**.

**How sessions post here** shows which apps have pickup configured. On the next turn in each linked session, the hook supplies the posting command for this database, project, and session ID. That local destination takes priority over a saved artifact URL. For a linked T3 Code thread, **Send to T3 Code** delivers the same instructions. For a session with access to this computer but no pickup hook, expand **Get instructions for one session**, choose the session, and paste the instructions into its chat.

| Harness | Local discovery | Pickup event and user settings |
| --- | --- | --- |
| Codex | Local thread database or session index | `UserPromptSubmit` in `~/.codex/hooks.json`. Review and trust the hook in `/hooks`. [Codex hooks](https://developers.openai.com/codex/hooks) |
| Claude Code | Interactive session registry and project indexes or session filenames | `UserPromptSubmit` checks for answers. `PostToolUse` captures next-step questions in `~/.claude/settings.json`. [Claude Code hooks](https://code.claude.com/docs/en/hooks) |
| Antigravity | Conversation summary indexes for the app, CLI, and IDE | `PreInvocation` in `~/.gemini/config/hooks.json`. [Antigravity hooks](https://antigravity.google/docs/hooks) |
| T3 Code | Active and pinned threads in the local T3 Code index. The preview excludes subagents, side chats, and workflow steps. | An explicit direction or owner question goes to the linked local thread through the T3 CLI. [T3 Code thread actions](https://github.com/pingdotgg/t3code/blob/v0.1.13/docs/user/outside-agents.md) |
| Gemini CLI | Session file metadata in its project cache | `BeforeAgent` in `~/.gemini/settings.json`. [Gemini CLI hooks](https://geminicli.com/docs/hooks/reference/) |

Select **Follow these project folders** to link new or resumed sessions when they run in the same folder and harness. Sessions you skip in that preview stay out. You can later follow folders for sessions you already linked. Use **Sessions → Pickup settings** to stop following a folder or disable a hook. The board checks followed T3 Code folders while the board is open. The demo provides sample sessions for trying the import flow.

## Create a card or session

Use **New → Decision card** to write a question in the selected project. Choose a linked owner when the question belongs to a session. Add choices or context if needed.

Use **New → Session** for a first message. Choose the harness and project folder. The session uses the harness defaults. Expand **Model and thinking effort** to change supported settings. T3 Code uses its project default. If the project has no default, Work Board shows the last model used in that project or in T3 Code. For a new setup, choose a provider and model once. T3 Code starts the thread in its registered project. Its receipt includes **Open session**. Codex, Claude Code, Antigravity, and Gemini CLI open in a terminal on this computer. An enabled pickup hook can link the returned session ID at its first turn. You can also use **Import sessions**.

## Archive a session

Open its details in **Sessions** and select **Archive session**. The board keeps its cards, replies, and history. When its last handoff finishes, **Ready to archive** appears in the session list. Choose **Sessions → Archived → Restore** to bring it back.

For a local Codex or T3 Code thread with no pending board work, the confirmation also offers a native archive. T3 Code asks you to approve thread changes. Work Board keeps that grant in memory until it expires or you stop the server. Its native archive stops new messages to that thread until you restore it. The board sends the ordinary archive or restore action to the harness you chose. [T3 Code sidebar and archive](https://github.com/pingdotgg/t3code/blob/v0.1.13/docs/user/thread-sidebar.md)

## Link an existing session

Open **Sessions → Link manually**. Use the same session ID when you register the session and when you post its cards with `ingest --owner`. An active agent can also register from the CLI. For example, run this from a Codex session with its native thread ID in the environment.

```sh
python3 -m workboard session "$CODEX_THREAD_ID" --harness codex --label "Checkout review" --project Atlas
python3 -m workboard ingest --owner "$CODEX_THREAD_ID" --project Atlas /path/to/card.json
```

| Session | What the card opens |
| --- | --- |
| T3 Code thread | The exact environment and thread from its local index. [T3 Code thread links](https://github.com/pingdotgg/t3code/blob/v0.1.13/packages/shared/src/threadLinks.ts) |
| Codex thread | The installed app at `codex://threads/<thread-uuid>`. Register the harness-provided `--url` if the link includes a remote `hostId`. |
| Claude Desktop chat | A copied `https://claude.ai/chat/<uuid>` or native chat link opens that conversation in Claude Desktop. [Claude Desktop links](https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link) |
| Claude Code cloud session | A `session_…` or `cse_…` ID opens the session on the web. You can also register its copied URL. [Claude Code cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web) |
| Antigravity Remote Control | The link printed by an active Remote Control instance opens that conversation in a signed-in browser. Register it with `--url`. [Antigravity Remote Control](https://antigravity.google/docs/remote-control/) |
| Terminal or other harness | **Copy session ID** gives you the ID for manual use when the harness has no supported link. |

Your browser may ask before it opens a native app. A session can receive directions with or without a link. In **Sessions**, choose a session and **Send direction**. Its agent reads the queue and acknowledges each message using its own ID.

```sh
python3 -m workboard directions --owner SESSION_ID
python3 -m workboard direction-ack DIRECTION_ID --owner SESSION_ID
python3 -m workboard direction-ack DIRECTION_ID --owner SESSION_ID --reply 'The revised build passed.'
```

**Queued** means the message is on this board. **Received** means the owner acknowledged it. **Replied** includes the owner's response. A disconnected owner can pick up messages later. Session registration records its last contact.

If you already use the project-level Claude Code integration, you can keep its `UserPromptSubmit` hook. This older integration registers all sessions that run in that project. Choose one pickup method per board and harness. Use your checkout path and the same database as the board. The hook registers the session ID supplied by Claude Code. The agent can then use `reply` or `direction-ack`. [Claude Code hooks](https://code.claude.com/docs/en/hooks)

```json
{"hooks":{"UserPromptSubmit":[{"hooks":[{"type":"command","command":"cd '/path/to/work-board-skill' && python3 -m workboard --db '/path/to/board.sqlite3' claude-hook"}]}]}}
```

## Review a decision

![A checkout decision opens beside the inbox with its session link, source message, and choices](../docs/work-drawer.png)

Pick a project at the top. The board remembers your choice across views and reloads. Open the project filter, type a name, and press Enter. Sources shows connections for the entire workspace.

Read the source under the question. A producer can set `blocks`, include an exact `evidenceQuote` from `body`, and supply choices as `{label, detail}`. Set `recommendFirst: true` to recommend the first choice. An empty options array lets the user write an answer. **New decision → Add choices** provides the same controls in the browser.

Write your decision in **Your answer** and select **Send answer** to finish in one step. To use a suggested choice, select it, add a comment if you want, then select **Confirm choice**. With a keyboard, press the number for the answer and press Enter to confirm. The board saves the answer and comment together. You have 30 seconds to undo. After that, History shows whether the owner has picked up your answer. A linked Claude Code or Codex chat with pickup enabled checks on the next user message.

The dedicated reviewer in **Board tools → Decision inbox** groups requests with the same explicit thread, project, source, and owner. Slack and GitHub also use the channel or repository. Each request keeps its own draft, decision, and receipt. Use the request selector to switch between them. **Thread activity** shows events in the order the board received them. The browser restores unfinished edits for this board on the same browser profile. **Save draft** writes the draft to SQLite.

When a message arrives during review, read it and select **Mark read and continue**. The CLI command `python3 -m workboard thread CARD_ID` returns the same events, the current version, and the latest event ID. Pass both values to `review CARD_ID approve --version N --seen EVENT_ID --answer LABEL`. A stale review fails. The handoff records the version and the event ID that the user reviewed.

### Ask a question on the card

Choose **Ask a question** to ask Claude, Codex, or the card owner. Open **View conversation** to read a reply. A model receives the selected card, recent thread context, its draft, and recent replies on that card. It uses the signed-in CLI on this computer. The local rules engine can stay active for intake. **Send this as my answer** records your earlier message as the decision. The owner picks it up after the Undo window.

A card owner can use any tool that reads and writes JSON to the CLI.

```sh
python3 -m workboard ask CARD_ID --text 'Which release does this affect?'
python3 -m workboard questions --owner design-session
python3 -m workboard reply QUESTION_ID --owner design-session --text 'The Thursday release.'
python3 -m workboard thread CARD_ID
```

Use the question ID returned by `ask` or `questions`. A producer can pass a stable UUID with `ask --request-id UUID` when retrying. The inbox row shows the waiting owner and then the reply status. Open the card to read the reply. A card can collect several replies before the user chooses an action.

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
- Use one active owner per task. A linked local session uses its assigned
  database for new questions. For a session configured to use an artifact,
  follow the ArtifactData workflow in `SKILL.md`.
