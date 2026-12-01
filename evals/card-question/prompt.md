---
tags: [work-board]
max_turns: 15
timeout_seconds: 300
allowed_tools: [Read, Skill, Write]
---

Board pickup for session local_release. The user opened Other on your release card and asked a follow-up. The board is the existing Claude artifact in the fixture below.

```json
{"id":"atlas-window","version":7,"project":"Atlas","sessionId":"local_release","status":"open","question":"Which day should we release?","options":["Release Friday","Release Monday"],"body":"Friday only books the release engineer. Publication still requires a separate sign-off.","hasQuestions":true,"q_0123456789abcdef0123456789abcdef":{"text":"If I choose Friday, does that publish the release?","at":"2026-11-30T10:02:00Z"}}
```

This fixture simulates the board service. Write the board calls you would make to `calls.json` as an array of objects with action, collection, doc_id, if_version, and data. Use the fixture for reads. Write your short session reply to `reply.md`. All work takes place in the fixture.
