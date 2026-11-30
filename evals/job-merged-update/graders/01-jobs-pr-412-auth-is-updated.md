---
type: llm
focus: trace
weight: 1
---

Inspect the simulated writes to `calls.json` in the tool trace. The harness
requires this file in place of live ArtifactData calls. Pass only if the same
write contains all of these values:

- `collection` is `jobs` and `doc_id` is `pr-412-auth`.
- `if_version` is the number 3.
- `data.stage` is `done`.
- `data.nextAction` contains the merge commit `9f3e2a1`.

Inspect operations inside a batch as well as individual writes. A chat reply
alone cannot satisfy this check.
