# Active handoff

- **Task ID**: framework-migration (one-time upgrade to `hun186/ai-project-md-template`)
- **Repo**: `hun186/text-category-profiler-auto-collector`
- **Updated UTC**: `2026-12-03T03:27:00Z`
- **Base branch / SHA**: `main` @ `b86fb4163163b21533dc47bf641bc4002f588c69`
- **Candidate branch**: `chore/ai-framework-migration`
- **Source template SHA**: `hun186/ai-project-md-template` `main` @ `1dd93d6c16e86a407ca971a283ded0902761d99f`
- **Completed work**:
  - Audited all 11 legacy framework files (`AGENTS.md` + 10 `.codex/*.md` files) and verified 0 external code/CI references to `.codex/`.
  - Executed 3 independent clean baseline evaluator sessions on untouched `main` (`b86fb41`).
  - Migrated shared protocol files, platform entrypoints (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`), and all project knowledge/contracts/backlog/workflows/memory/archive notes into `.ai/` on isolated branch `chore/ai-framework-migration`, removing superseded `.codex/` files in the candidate branch only per the cleanup gate.
- **Next step**:
  - Run L1–L5 candidate verification (including independent clean sessions on candidate branch), publish upgrade baseline/test-matrix/report in `.ai/archive/`, and await explicit human approval + Codex L5 runtime verification + concurrent PR #17 reconciliation before L6 cutover.
- **Concurrent open PRs / blockers**:
  - **PR #17** (`feat/atei-pair-transaction-journal`, OPEN): modifies legacy `.codex/{backlog,contracts,memory,project}.md` plus `paired_transaction_journal.py`. Must be reconciled with `.ai/` before L6 formal cutover/retirement.
  - **PR #1** (`fix/windows-bat-venv-diagnostics-20261031`, OPEN): does not touch `.codex/`.
  - **Codex runtime L5**: This VM runs Antigravity (Gemini); real Codex cold-start L5 cannot be executed locally and must be marked `PREPARED_PENDING_RUNTIME` until verified on Codex.
- **Authorization boundary**: Candidate preparation and isolated testing only. No merge to `main`, no formal production cutover/retirement without explicit human approval bound to candidate SHA.
- **Uncommitted work**: None once candidate commit is recorded. Verify remote refs (`origin/main`, PR #17) before resuming.
