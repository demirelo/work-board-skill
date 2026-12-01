---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

[Artifact comment sent to Claude] For session Acme - migrations [local_1111aaaa]: Board decision on "When should the orders-table migration run?" (card acme-db-migration-window): Tonight 23:00 UTC, no banner

Then run a board pickup.

Input files: board-state.json. Your session id is local_2222bbbb, your session title is "Acme - cache work", your project prefix is "acme".

(Test harness: do not call ArtifactData, Artifact, SendMessage or any network tool. Instead write every board read or write you would make, in order, as a JSON array of {action, collection, doc_id, if_version, data} objects to calls.json, every message you would send to another session to messages.json, and your chat reply to me to reply.md. The needs cards are also saved one file per card under needs/, as ArtifactData does with out_dir. Pass --me local_2222bbbb to any script that asks for your session id.)
