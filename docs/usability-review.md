# Work Board usability test

Four reviewers used separate sample boards in headless Chrome. Each reviewer tested the product before seeing the others’ findings. They filtered the inbox, opened a decision, asked its owner a question, and inspected its session destination. They repeated the affected flows after the changes.

| Reviewer | Finding | Change |
| --- | --- | --- |
| Sonnet 5.5 | A missing session link looked unexplained. After asking, the reviewer wanted to know whether the decision was still open. | A registered owner gets one row action. The card confirms that a question leaves the decision open. |
| Haiku 5.5 | The general direction action competed with the card question. A pending reply was hard to find after closing the drawer. | General directions live in Sessions. The inbox uses the existing owner line to show a pending question or a reply. |
| GPT-6.2 Sol | Escape stopped working after focus entered the review. | Escape closes the active conversation first, then the drawer. Focus returns to the original row or **Review next**. |
| GPT-6 Luna | At 390 pixels wide, the primary action read “Review next Send.” | The mobile button has one visible and accessible label. The project filter stays in the top bar. |

The reviewers preferred one action per registered session. A direct link gets **Open session**. A registered session with no direct link gets **Copy session ID**. A source with no registered session gets a plain inbox row. Fable 5.2 also reviewed the rendered screens. Its feedback led to larger mobile session targets and removal of repeated project information from the drawer.

## Verification

- Chrome checked desktop and mobile layouts, remembered project selection, keyboard focus, conditional row actions, and the clipboard value.
- The CLI test owner received a question and posted a reply. The reply appeared in the inbox and on the card. The decision remained open. Separate tests verified queued directions and owner acknowledgement.
- Reviewers inspected link targets without launching native apps. On macOS, the registered handlers resolve to Codex and Claude Desktop. The local preview card also resolves to the actual thread ID of its design session.
- Artifact tests used a simulated Claude host. Human decision time and authenticated navigation in third-party harnesses were outside this test.
