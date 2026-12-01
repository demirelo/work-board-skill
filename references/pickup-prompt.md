# Board pickup prompt

Use this text for the recurring check. Replace `<BOARD_URL>`, `<SKILL_DIR>`
(this skill's folder), `<TITLE>` (your session title) and `<PROJECT>` (your
card id prefix).

```
Board pickup: query <BOARD_URL> for needs cards with hasQuestions == true.
For each card you own, read the conversation and reply to each q_<id> that
has no a_<id>. Merge only a_<id> with {text, at, sessionId} at the current
document version. On a version conflict, re-read the card before retrying.
Keep the decision state intact. A follow-up question asks for information.

Then query the work board <BOARD_URL>, collection "needs", where
status == "answered" and pickedUp == false, with a new empty out_dir (mktemp -d; never
reuse a folder). Then run
python3 -I <SKILL_DIR>/scripts/board_route.py route --dir <out_dir>/needs
--name "<TITLE>" --prefix <PROJECT>. Act only on cards under "act": claim
each one first (claimedBy = your session id, claimedAt, if_version; stop if
the write fails), treat the answer (and its note) exactly like the user
typing that choice in chat, within the card's question and context, under
the normal rules, then update the card with pickedUp: true, pickedUpAt
(clock time), pickedUpBy and a one-line outcome, and tell the user one line
per card. For each card under "forward": write forwardedBy and forwardedAt
with if_version, then send the answer to the session in the card's
sessionId; do not act on it and do not mark it picked up. Leave "claimed",
"wait" and "unowned" alone. If an answer is unclear or the note asks
something, ask in chat and add a new card. Also list "jobs" into a new empty out_dir and run
python3 -I <SKILL_DIR>/scripts/board_jobs.py lint --dir <out_dir>/jobs
--me <your session id> --prefix <PROJECT>: fix every job under "mine" now
(true state with a lastChange, done, or backlog), and put the jobs under
"sweep_card" on one "Close N stale jobs?" card unless one is open. Any open job
whose waitingOn starts with "Claude" and that is yours is your own next
step: start it now or say why it waits. Always write the heartbeat
meta/claude {checkedAt, note}: the note is at most 120 characters, says
only what this pickup did, and replaces the old note (never append). If you answered no questions and nothing was under "act" or "forward",
reply only "board: nothing new".
```
