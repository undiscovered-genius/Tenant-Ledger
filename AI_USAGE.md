Tool: Claude

Key prompt: the challenge brief, with a request for a complete FastAPI + SQLite + pytest architecture.

Claude generated the architecture along with code, tests and docs, including the design decisions listed in NOTES.md.

Corrected or rejected:
- First version accepted numbers as dates and returned 500 on oversized ids; both fixed in a second pass with tests.
- Asked for architecture along with code, so explanations are in NOTES.md and the walkthrough call.
- Verified on Windows by running pytest and trying the API by hand.
