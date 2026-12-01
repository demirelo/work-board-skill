# Board data schema

Artifact: the user's board URL (see SKILL.md, "Find the board").
Access rule: everyone with access reads; only editors (the owner) and
Claude (via ArtifactData) write. Every write to an existing document needs
`if_version` (the `version` you last read).

## `needs/<id>` — owner decisions

| field | type | notes |
|---|---|---|
| question | string | one line, ends with "?" |
| context | string | 2–5 sentences; the page shows it behind "Why" |
| options | array | strings, or `{label, detail}` objects; recommendation first |
| recommendFirst | bool | true when options[0] is the recommendation |
| priority | `now` \| `today` \| `later` | sort order; missing = `today` |
| blocks | string | what waits on the answer (optional) |
| body, sender | strings | optional original source text and its author |
| evidenceQuote | string | optional exact passage from body to show under the question |
| link | string | evidence file or URL (optional) |
| sessionId | string | the owner session's id (`local_...`, from `scripts/board_route.py whoami`). Ownership is decided on this field only |
| harness | string | optional owner app, such as `codex`, `claude`, or `antigravity` |
| sessionUrl | string | optional link copied from this exact session. The card shows **Open session** for supported destinations. A Codex UUID or Claude cloud ID also works with just `harness` and `sessionId`. |
| session | string | the owner session's title, for the user to read; titles change, so it decides ownership only on old cards with no `sessionId` |
| claimedBy, claimedAt | string, ISO | written with `if_version` before a session acts; a claim older than 30 min no longer blocks |
| forwardedBy, forwardedAt | string, ISO | written once when a non-owner sent the answer to the owner |
| project | string | optional; the page's project filter uses it, else the id prefix before the first dash |
| status | `open` \| `answered` | |
| askedAt | ISO string | older cards may have "2 Nov" text |
| answer | string | the chosen option label, or free text from "Other" |
| note | string | optional owner note |
| answeredVia | `board` \| `chat` | |
| answeredAt | ISO string | |
| pickedUp | bool | false until Claude acts on a board answer |
| pickedUpAt | ISO string | |
| pickedUpBy | string | id of the session that acted |
| outcome | string | one line: what Claude started or did |

The page records confirmed decisions with `status, answer, note, answeredVia: "board",
answeredAt, pickedUp: false`.

**Card conversation.** Each question adds `hasQuestions: true` and one
`q_<id>` field with `{text, at}`. The ID is a 32-character hexadecimal UUID.
The owning session writes its reply into the matching `a_<id>` field with
`{text, at, sessionId}`. Read earlier turns before you reply. Merge the reply
at the current document version. A retry can reuse the same field.
The board keeps the discussion with the card after the decision.

Owner rule, in order: `sessionId` equal to yours; else, on a card without
`sessionId`, `session` equal to your title; else, on a card with neither,
the project prefix. `scripts/board_route.py` applies it; do not apply it by
reading.

## `jobs/<id>` — one record per job

| field | type | notes |
|---|---|---|
| title | string | short name |
| stage | see below | |
| waitingOn | string | who or what, by name |
| nextAction | string | next concrete step, or the result when done |
| lastChange | string | what this write changed, past tense, one line; required on every write; the page shows it as "Changed:" and in "Changed since you looked" |
| sessionId | string | owner session id (`local_...`); required on open jobs |
| harness, sessionUrl | strings | optional source app and exact session link, as on decision cards |
| session | string | owner session title, for the user to read |
| machine | string | where it runs, e.g. laptop, build server, CI (optional) |
| updatedAt | ISO string | older than 12 h shows as stale; an open job older than 7 days moves to the folded Stale group |
| link | string | PR, run or evidence (optional) |
| order | number | lower first within a group (optional) |
| project | string | optional; the page's project filter uses it, else the id prefix before the first dash |

Stages and the group the page shows them in:

| stage | group |
|---|---|
| needs-answer, needs-review, needs-merge | Waiting for others, with an "Answer on the card" link to the open card named in `waitingOn` ("you: card <id>"); a "No card to answer" chip when no open card matches |
| blocked, failed | Blocked |
| working, ci | Working |
| review | Waiting for others (shown as "In review") |
| pr | Waiting for others (shown as "PR open") |
| queued, waiting-others | Waiting for others |
| backlog | Backlog (collapsed) |
| done | Recently done (collapsed) |
| any open stage, no update for 7 days | Stale (collapsed) |

Any other stage value shows an "Unknown stage" chip; `scripts/board_jobs.py lint` reports it.

"Needs you" lists only open `needs` cards, because only a card can take an
answer. A job never appears there; use a `needs-*` stage only together with an
open card.

## `meta/claude` — heartbeat

`{checkedAt: ISO, note: string}` — written at the end of every pickup. The
page shows "Claude checked N min ago" and turns it red after 45 minutes.
`note` is at most 120 characters: what this pickup did, never a status
report (that goes in `jobs`). Every session writes this one record, so write
your own note and do not append to the last one. The page shows it as one
muted line.

## `meta/board` — page header

`{title, subtitle}` — shown as the page heading and subtitle. Missing fields
keep the defaults ("Work board", "What needs you, then every job…").

## Project filter

The project switcher stays at the top of Inbox, Jobs, and History. Use
**Find project** when the project names exceed the space available.
A record's project is its `project` field, else the id prefix
before the first dash (`acme-ci-run` -> `acme`). The choice is
kept per browser (localStorage) and can be set by link: `#project=acme`.
