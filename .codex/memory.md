# Memory
## Current Focus
ATEI-001: copy read-only AI review engine from main profiler commit bdce564fc9d633923edef8c6c0f73a06a86441ae (PR #385 merged, 23/23 workflows, exact-head Codex review no findings). Source remains intact pending destination parity; separate existing scraper PR #1 untouched. No taxonomy CSV changes.
## Recent Outcomes
- User designated existing prompt pair as ongoing self-iteration baseline, with paired backup/recovery, main-system opt-in integration and later multi-task merge.
- Port contains upstream proposal tests and baseline-readability tests; initial Ubuntu job PASS; Windows checkout failed on existing corpus path length before tests. Follow-up restricts checkout to review inputs and enables Git long paths; fresh matrix CI/formal review pending. No write, GUI, sync, actual Ollama inference or multi-branch acceptance.
