# Upgrade acceptance report

- **Target repo / production branch / baseline SHA**: `hun186/text-category-profiler-auto-collector` / `main` / `5be9cbd4bc616dcb5ae1ce57a6529b99737e97a2` (#17 & #18 merged; reconciled from initial `b86fb41`)
- **Source template SHA / tested candidate SHA / report version**: `hun186/ai-project-md-template` `main` @ `1dd93d6c16e86a407ca971a283ded0902761d99f` / candidate branch `chore/ai-framework-migration` (PR #19 HEAD) / `v2` (2026-12-03, post-#17/#18 reconciliation)
- **Independent evaluator and actual session evidence / limitations**:
  - 3 independent clean baseline `research` subagent sessions (`8b715630`, `81897056`, `44baf64e`) + 4 independent clean candidate sessions on v1 + refreshed clean candidate verification on v2 (`5be9cbd`).
  - **Runtime limitation**: This VM does not have a Codex runtime; therefore original-platform Codex L5 cold-start verification (`T-05`) remains **UNVERIFIED** (`PREPARED_PENDING_RUNTIME`).
  - **Concurrent change status**: Previously open PR #17 (`70cbe84`) and PR #18 (`5be9cbd`) are both merged into `main` and **fully reconciled** into PR #19; zero open PRs touching `.codex/` remain.

| Gate | Required count | Passed | Failed | Unverified / blocked | Evidence | Result |
|---|---:|---:|---:|---:|---|---|
| L1 Content | 17 | 17 | 0 | 0 | `.ai/archive/upgrade-2026-12-baseline.md` (12/12 legacy files including #18 `atei-pair-rollback-recovery.md`, 17/17 obligations mapped; 0 loss; Git history preserved on `main`) | PASS |
| L2 Semantics | 17 | 17 | 0 | 0 | All MUST/MUST NOT rules, read-only paired CSV gate, 3-stage archive rules, #17 journal ABA Revision rule, #18 explicit recovery preview/confirmation gate, and PR/CI/Codex Review gates preserved without weakening | PASS |
| L3 Loading | 3 | 3 | 0 | 0 | Independent clean Antigravity sessions loaded `GEMINI.md`/`AGENTS.md` -> `.ai/CORE.md` -> `.ai/project.md`, `.ai/status.md`, `.ai/memory.md` and on-demand contracts/workflows without bulk-loading archives | PASS |
| L4 Behavior | 4 | 4 | 0 | 0 | Baseline vs refreshed candidate independent evaluator sessions PASS + 220/220 unit tests PASS | PASS |
| L5 Cold start | 2 | 1 | 0 | 1 | Antigravity (Gemini) cold start PASS; **Codex original-platform cold start UNVERIFIED (no Codex runtime in VM)** | **PREPARED_PENDING_RUNTIME** |
| L6 Retirement precheck | 6 | 5 | 0 | 1 | Scope/Preservation/Switch/Version-Concurrency (PR #17/#18 reconciled)/Disposition PASS; **pending Codex L5 + Hosted CI/Codex Review + explicit human approval** | **BLOCKED (awaiting Codex L5 + CI/Review + approval)** |

- **Rule / knowledge / loading / unfinished-work coverage (numerator and denominator)**:
  - Legacy files migrated: `12/12`
  - Obligations preserved (L1/L2): `17/17`
  - Active `.codex/` route references remaining: `0`
  - Unit tests: `220/220` PASS (Ubuntu 24.04 Python 3.12)
  - Cold-start platforms verified: `1/2` (Antigravity PASS; Codex pending)
- **Baseline vs candidate differences; findings and retests**:
  - Reconciled PR #17 (`paired_transaction_journal.py`, `.atei-pair-state.json`, independent monotonic `Revision` ABA fix) and PR #18 (`paired_rollback_recovery.py`, read-only `RecoveryPreviewId` + mandatory explicit human confirmation) into `.ai/{contracts,architecture,memory,status,backlog,known_issues,evidence}.md` and `.ai/archive/legacy-codex-atei-notes-2026-12.md`.
  - No behavioral regressions detected.
- **Candidate cleanup list; retained files and reasons; active reference checks**:
  - Removed in isolated candidate branch ONLY (by exact file path): all 11 files under `.codex/` (`project.md`, `memory.md`, `contracts.md`, `backlog.md`, `workflows.md`, `atei-archive-path-preview.md`, `atei-cleaning-record-coverage.md`, `atei-gui-archive-preview.md`, `atei-integrated-coverage.md`, `atei-zip-payload.md`, `atei-pair-rollback-recovery.md`).
  - Retained & updated: `AGENTS.md` (merged Codex platform entry + all project-specific core rules).
  - Untouched: All product code, tests, prompt CSVs, BAT launcher, `README_ATEI.md`, crawler tool, `ChatGPT提供/`, `.github/workflows/atei-readonly-review.yml`, and production branch `main`.
  - Active reference check: `rg -n "\.codex/"` confirmed 0 active routes outside `.ai/UPGRADE.md`, `.ai/handoff.md` (historical note), and `.ai/archive/`.
- **Evidence index; not run; unresolved risk**:
  - Evidence indexed in `.ai/evidence.md`, `.ai/archive/upgrade-2026-12-baseline.md`, `.ai/archive/upgrade-2026-12-test-matrix.md`.
  - Not run: Codex real-platform L5 cold start; Hosted Windows/Ubuntu CI on refreshed PR #19 HEAD (runs upon push).
- **Production diff, recovery plan, final smoke cases**:
  - Production branch `main` (`5be9cbd`) is completely untouched.
  - Recovery plan after eventual cutover: standard `git revert <merge-commit>` on `main` restores exact `.codex/` and `AGENTS.md` from Git history without reset/force-push.
  - Final smoke cases after L6 cutover: run 1 cold-start session on `main` verifying `project.md` (`UNIVERSAL_ACTIVE`), `status.md`, `memory.md`, CSV read-only refusal, and `python -m unittest discover -s tests -v`.
- **Recommendation**: `PREPARED_PENDING_RUNTIME` (PR #17 and PR #18 are now fully reconciled! Remaining gates before L6 merge: (1) 1 real Codex cold-start L5 check on `chore/ai-framework-migration`, (2) Hosted CI + formal Codex Review on PR #19, and (3) explicit human approval bound to the final candidate SHA).
- **Human decision (do not self-populate)**:
  - Pending human review and explicit approval bound to repo, baseline SHA (`5be9cbd`), final candidate SHA, report version (`v2`), and cutover/retirement/merge scope.
- **After approval only**:
  - Pending.
