---
name: work-board
description: |
  Personal work board: the user's local or claude.ai board that holds open decision cards and every running job. Use this skill even when the user never says "board". It covers three intents:
  - The user owes a decision. You need their call on a choice (drop a version, pick a time, approve a plan), or they say "ask async", "don't block on me", "keep going" or "park it". Post a decision card first, then continue other work.
  - The user asks about their own queue: what waits on them, what is blocked on their answer, what needs them, what is in flight. This also covers a reply that is only an option number, such as "2".
  - A job changes state. A PR opens, merges or fails. CI, a review or a deploy starts or ends. A long task stalls. This also covers the user reporting such news, saying the board is stale, or a "board pickup" run.
  Do not use it to build kanban apps or dashboards, or for advice on Jira, Trello or GitHub project boards.
---

# Work board

A work board is one page that answers two questions at a glance: **what
needs me** and **what is every job waiting for**. The user answers decision
cards there with one click and an optional note, so they do not have to type
in chat, and they can see what you are doing without asking. A board only
helps if it is current: a question asked only in chat, or a job left at
"working" after it finished, breaks that trust.

A local pickup hook, a Work Board direction in T3 Code, or setup instructions
copied from a linked session identify its board database and owner ID. Use that
database and owner for new decision cards, follow-up replies, and answer pickup
in this session. This local destination takes priority over a saved artifact URL.
Post each decision once. Check the card ID returned by `ingest` with `get` in the
same database. If you repeat that decision in a Claude next-step box, end the
recap with a separate line `Work Board decision: CARD_ID` using the returned ID.
Confirm the session ID before you report that the card is on the
board. Follow the CLI workflow in `references/local-board.md`.

For a session without a local destination, find its configured board first.
Use the local CLI for a database or loopback board URL. For a new board, offer
the local workspace. For a configured claude.ai URL, use the artifact workflow below.

For a new local board, offer **Import sessions** to link existing sessions across harnesses. T3 Code starts with its active and pinned threads. Use **New** to create a card or start a session with optional model settings. The user can archive or restore a session from its details. When a pickup hook supplies a database path and owner ID, use those values and the session’s registered project. For manual setup, register the existing session with its native ID, harness, project, and a short title. Post its cards with that same owner ID. Supply the exact session link when available. Check `directions --owner SESSION_ID` during pickup. Acknowledge a direction when you receive it. See `references/local-board.md` for commands and link support.

Answer follow-up questions in the conversation on the original card. On a local
board, check `questions --owner SESSION_ID` during pickup and use `reply` for
each response. On an artifact, read the card's `q_` and `a_` fields as described
in `references/schema.md`. A question requests information. Wait for an explicit
decision before acting on a choice.

## Artifact board

On a new artifact document, omit the `if_version` key entirely. On an existing document,
use its exact document ID and last-read version. Write clock timestamps as
resolved ISO-8601 strings in every record. Check the serialized data before
writing it, especially when a shell variable supplied the time or session ID.

The page template is `assets/board.html`. It keeps itself current: live
subscriptions, re-subscribed on focus, visibility and network changes, plus a
10-minute re-read while the tab is visible (page database reads only, no
Claude usage). The project switcher filters Inbox, Jobs, and History to one project at a
time (see the project filter in `references/schema.md`), so always prefix ids
with the project. Its data lives in the artifact's
database, which you read and write with the `ArtifactData` tool (load it with
ToolSearch `select:ArtifactData` if it is deferred). Field shapes are in
`references/schema.md`; read it before your first write in a session.

## Find the board (or create one)

Look for the user's board URL in project instructions (CLAUDE.md, AGENTS.md)
or memory. Use that board; do not make a second one.

If the user chooses a new artifact board:

1. Copy `assets/board.html` into the project (for example
   `docs/work-board.html` or a private notes folder) so later edits have a
   source file.
2. Publish it with the Artifact tool and these capabilities:
   `{"db": {"rules": [{"path": "", "read": "view", "write": "admin"}]}, "user": {}, "comments": {}}`.
   This lets anyone with access read the board, and only the owner (editor)
   and you write. Load the `artifact-capabilities` skill first if it is
   available. `comments` is the instant trigger: when the user confirms an
   answer, the page also sends a short "Send to Claude" comment ("Board
   decision on ... (card <id>): <answer>"), which wakes a session that
   watches the board with auto-replies armed. Treat that comment exactly like
   a pickup of that one card, then update the card as usual. The platform
   delivers the comment to every watching session; the page cannot pick
   one. "Sessions: who owns a card" says which session acts. The scheduled
   pickup stays the fallback for when no session is watching.
   A wake-up that starts with `Card question` identifies a pending question
   on the card. Run the same ownership check against the card record. The
   owner writes the matching `a_` reply and leaves the choice open.
3. Write `meta/board` with `{title, subtitle}` (for example
   `"Acme platform board"`, `"What needs Sam, then every job."`).
4. Record the URL where future sessions will find it (project instructions
   or memory).
5. Set up the recurring checks (next section) and tell the user they run.

Every later publish of the page passes `url=<board URL>` and omits
`capabilities` (that keeps the stored ones). A board published before the
trigger existed needs one publish with the full capability set above to add
`comments`. A publish without `url` creates
a second board.

## Recurring checks (set them up, keep them alive)

A board only works hands-free if something reads it while the user is away.
Set up a recurring **board pickup** when you create a board, and again at
the start of every session that uses an existing board, because session
schedules end with the session.

- **Cadence:** every 10–15 minutes while work is running. Offer a slower
  cadence (hourly) for quiet periods; never faster than every 5 minutes.
- **Prompt:** use `references/pickup-prompt.md` with the board URL filled
  in. It is the move-2 pickup plus the heartbeat, and it replies only
  `board: nothing new` when nothing waits, so quiet ticks stay short.
- **Scheduler:** use what the host offers, in this order:
  1. a durable scheduled task or routine (survives restarts), when the user
     agrees to one;
  2. a session cron (for example `CronCreate` in Claude Code), re-created in
     every new session;
  3. a `/loop` with the pickup prompt, as a last resort.
  Check first whether one already exists (list the schedules) so you never
  run two pickups against the same board.
- **Long jobs:** a schedule only wakes you on its tick. For background jobs
  (CI runs, builds, agent jobs), also start a waiter that ends when the job
  ends, so a finished job is handled within minutes, not at the next tick.
- **Stop:** when the user pauses the work or the board is retired, delete
  the schedule and say so.

Record in project instructions or memory that the pickup must be re-armed
in each session; the heartbeat line on the page shows when it stopped.

## Sessions: who owns a card

One board serves every session, and each wake-up comment and each pickup
query reaches all of them. Without a hard owner, the wrong session acts on
an answer, or two do, or none. So every card has one owner, and the owner is
a session **id**, never a title: titles change, and several sessions share
one project prefix.

**Your identity.** At the start of a session that uses the board, run
`python3 -I scripts/board_route.py whoami` (in this skill's folder). It
prints your session id (`local_...`). If it fails, get the id from
`get_session "self"`. Also note your current title. Only a `local_...` id
can receive a forwarded answer; if you have another kind of id, say so in
the card's `context`.

**Every card you create** carries `sessionId` (that id) and `session` (your
title, for the user to read). A card with no `sessionId` is a defect: the
page marks it "No session".

**Do not decide ownership by reading.** Let the script decide:

- A wake-up comment arrives: read that one card with `out_dir`, then run
  `board_route.py comment --text "<the comment>" --dir <out_dir>/needs
  --name "<your title>" --prefix <project>`. The card record decides, not
  the comment text. Act only when it prints `"mine": true`. Otherwise do
  nothing: no reply in the thread, no card write, no forward. The owner
  received the same comment, and the pickup forwards it if the owner stays
  silent.
- A pickup: read the cards with `out_dir`, then run `board_route.py route
  --dir <out_dir>/needs --name "<your title>" --prefix <project>`. Act on
  `act` only. Leave `claimed`, `wait` and `unowned` alone.
- Use a new empty `out_dir` for every read (`mktemp -d` in your scratch
  folder). An old folder still holds cards that are already done, and you
  would act on them twice; `route` refuses a folder with mixed reads.

**Claim, then act.** Before you start work on an answer, write `claimedBy`
(your id) and `claimedAt` with `if_version`. If the write fails, another
session has the card: stop. This is what prevents two sessions from doing
the same work.

**Forward (the redirect).** `route` lists a card under `forward` when its
owner did not pick it up within 15 minutes. Then, once:

1. Write `forwardedBy` (your id) and `forwardedAt` with `if_version`. If
   the write fails, another session already forwarded it: stop.
2. Send the owner a message by id (`SendMessage` with `to` =
   the card's `sessionId`): "Board answer for card <id>: question, answer,
   note. Act on it as if the user typed it, then mark it picked up." Do not
   mark the card picked up yourself.
3. If there is no `sessionId`, or the send fails (the session is gone), do
   not guess a session from the title. Tell the user in one line and put a
   `needs` card "Which session takes card <id>?". Take the card over
   yourself only when the user says so, or when you are the only session of
   that project and have the context: then set `sessionId` and `session` to
   yours, claim it, and act.

**The user answers in the wrong chat.** If the user answers a card in your
chat and the card is not yours, do not act on it. Write `status:
"answered"`, `answer`, `answeredVia: "chat"`, `answeredAt`, `pickedUp:
false`, then forward it as above (steps 1 and 2) at once, without the
15-minute wait. Tell the user which session has it.

**Handing work over.** When you pass a task to another session, also pass
its open cards: set their `sessionId` and `session` to the new owner. An
orphan card is an answer that goes nowhere.

## Times

Take every timestamp from the clock (`date -u +%FT%TZ`), never from memory
or an estimate. A time in the future shows as "just now" and hides a stale
job; a guessed past time marks a fresh job stale.

## The four moves

### 1. Ask the user (a decision card)

Every decision the user must make becomes a `needs` card, even when you also
ask in chat. The chat question and the card say the same thing.

**End-of-turn check.** Before you send a reply that asks the user anything
("Shall I…?", "Which…?", a yes/no offer), write the card in that same turn.
This includes questions that come up mid-task and offers like "say X if you
want Y". A reply with a question and no matching open card is the most common
way the "Needs you" list goes empty while the user still owes answers.

- `doc_id`: short kebab-case topic (`db-migration-window`).
- `question`: one line ending in "?". Name the choice, not the background.
- `context`: 2–5 short sentences: what you found, the evidence (numbers with
  the command that produced them), why it matters now.
- `options`: 2–4 choices. When you recommend one, put it first and set
  `recommendFirst: true`. Each option must be actionable as written: when the
  user picks it, you can start without asking again. Use `{label, detail}`
  when an option needs a one-line consequence.
- `priority`: `now` (blocks running work), `today`, or `later`.
- `blocks`: what waits on the answer, if anything.
- `status: "open"`, `askedAt` (ISO time).
- `project`: the project prefix (`house`, `acme`). The page filters by it, and
  a card or job without it can be refused by a project hook.
- `sessionId` and `session`: you, the owner (see "Sessions: who owns a
  card"). Never leave them out, and never copy them from another card.
- A card has only two statuses: `open` and `answered`. Close a card with `status: "answered"` plus `pickedUp: true`; never write `done`, `closed` or any other value, because the page shows every status except `answered` as an open question.

One decision per card. The page also offers "Other answer…", so you do not
need a catch-all option.

### 2. Pick up answers

Run this whenever a scheduled pickup fires, and at natural pauses. Query
`needs` where `status == "answered"`, `pickedUp == false`, with `out_dir`,
and run `board_route.py route` on the result (see "Sessions: who owns a
card"). The query has no `answeredVia` filter, so an answer the user typed
in another session's chat reaches you too. For each card under `act`, claim
it first (`claimedBy`, `claimedAt`, `if_version`), then:

1. Treat `answer` (and `note`) exactly like the user typing that choice in
   chat, inside the card's question and context. Your normal safety and
   review rules still apply.
2. If the note asks something, or a free-text answer is unclear, ask in chat
   and add a new card. Do not guess.
3. Start the work, then update the card with `if_version`: `pickedUp: true`,
   `pickedUpAt`, `pickedUpBy` (your id), `outcome` (one line: what you
   started or did). The page shows `outcome` under "Recent decisions".
4. Tell the user one line per card.

Then handle each card under `forward` as the forward steps say. Never set
`pickedUp: true` on a card that `route` did not list under `act`.

End every pickup by writing the heartbeat `meta/claude` →
`{checkedAt: <ISO>, note: "<what this pickup did>"}`, even when nothing was
waiting; the page shows "Claude checked the board N min ago". The note is at
most 120 characters and says only what this pickup did ("nothing new",
"acted on 2 cards", "forwarded 1 answer"). Replace the note; never append to
the one you read. The status of your work goes in your `jobs` records, where
the user reads it. If nothing was waiting, reply only `board: nothing new`.

**Chat answers count too.** If the user answers one of your own cards in
chat ("1", "go with the second"), map it to that card's option and write `status:
"answered"`, `answer` (the full option text), `answeredVia: "chat"`,
`answeredAt`, `pickedUp: true`, `pickedUpAt`, `pickedUpBy`, `outcome`.
Otherwise the card stays open on the board. If the card belongs to another
session, see "The user answers in the wrong chat".
Echo the full choice when the user gives a number. If they chose a different
option from the recommendation, identify the choice and the recommendation.

### 3. Keep jobs current

A job is anything that runs longer than one turn: a PR, a review round, a
CI run, a deploy step, a long task on another machine. Update its `jobs`
record **in the same turn as the change**. Change points: started, sent to
review, CI started, CI green or red, waiting for someone, merged, failed,
blocked, done.

- `stage`: one of the stages in `references/schema.md`; an unknown stage
  lands in the wrong group.
- `waitingOn`: who or what, by name ("Dana's approval on 1b2bee29",
  "CI on #177", "you: card db-migration-window").
- Use a `needs-*` stage only when the user must act **and** an open `needs`
  card says what to do; write `waitingOn: "you: card <id>"`. The page lists
  only cards under "Needs you" (a job cannot take an answer), links the job
  to its card, and flags a `needs-*` job without an open card. If someone
  else must act (a reviewer, CI), use `waiting-others` and name them.
- `nextAction`: the next concrete step, one line. When done, the result
  ("Merged as 05f2a62f").
- `lastChange`: what this write changed, one line in the past tense ("Sol
  round 1 started on the fast tier", "CI went red on test-unit"). Write it
  on **every** job write. The page shows it as "Changed: ..." and lists the
  job under "Changed since you looked", so the user sees the update without
  comparing old and new text. `nextAction` is the next step, not the change.
- `sessionId` and `session`: the owner, as for cards. A job with no owner
  is never closed, because no session thinks it is theirs.
- `updatedAt`: ISO time. Open jobs older than 12 hours show as stale.
- A job that waits on you (`waitingOn: "Claude: ..."`) is your own next
  step. Start it in the same turn, or name what it waits for instead. The
  page marks it "Claude has not acted" after 60 minutes without a change.
- `link`, `machine`: optional.

Write one or two records individually. Use one `batch` write for three or more records. In chat, say
what changed on which job ("#286: Sol started"), never only "updated the
board".

### 3b. Sweep stale jobs

Jobs go stale when a session ends without closing them. A board where most
open jobs are weeks old hides the few that matter, so sweep it:

1. At the start of every session that uses the board, and in every pickup,
   list `jobs` into a new empty `out_dir` and run
   `python3 -I scripts/board_jobs.py lint --dir <out_dir>/jobs --me <your id>
   --prefix <project>`.
2. Fix every job under `mine` in that turn: write its true state with a
   `lastChange`, set it `done` with the result, or move it to `backlog`.
   Fix any `unknown_stage` to a stage from the schema.
3. Put the jobs under `sweep_card` (other sessions' jobs with no update for
   7 days, and stale jobs with no owner) on **one** `needs` card per
   project: "Close N stale <project> jobs?", options "Close all as stale"
   (recommended), "Show me the list first", "Keep them". List the ids in
   `context`. On "Close all", set each one `done` with `nextAction: "Closed
   as stale: no update since <date>"` and `lastChange: "Closed as stale"`.
   Never close another session's job without that answer. Skip the card if
   an open sweep card for that project already exists.
4. Before a session ends or hands its work over, set its open jobs `done`
   or `backlog`, or pass them on (`sessionId`, `session`).

The page moves open jobs with no update for 7 days into a folded "Stale"
group, so "Working" and "Waiting" stay true even before the sweep.

### 4. Change the page

Edit the project's copy of the page, keep it working on a phone and in
light and dark mode, make it render correctly when a field is missing (old
records lack new fields), and publish with `url=`.

## Jira, Linear, GitHub Projects and other trackers

The board does not replace a team tracker. The tracker holds the team's
tasks; the board holds the conversation between one person and Claude:
the decisions Claude needs from them, and what Claude's own running work
waits for.

- Keep the tracker the source of truth for tasks. Do not copy a team's
  backlog onto the board.
- A board job that belongs to a ticket puts the ticket URL in `link` and the
  key in the title ("PROJ-142: rate limiter"). Update the ticket in the
  tracker as usual (with its own tool or connector, if available); the board
  only mirrors the stage of the part Claude is doing.
- A decision that the team must see (scope, priority, a design choice) goes
  to the tracker or the team channel as well. The card's `context` names
  where, so the answer can be posted back there.
- If the user wants no second place at all, skip the jobs half and use only
  decision cards.

## Writing for the user

Follow the user's own style rules for chat (their CLAUDE.md wins). Cards are
read in seconds: short sentences, active voice, no padding. Never put
secrets, keys, passwords or private file contents on the board, because
everyone with access can read it.
