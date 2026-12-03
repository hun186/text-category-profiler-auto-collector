# Upgrade acceptance report

- **Target repo / production branch / baseline SHA**: `hun186/text-category-profiler-auto-collector` / `main` / `b86fb4163163b21533dc47bf641bc4002f588c69`
- **Source template SHA / tested candidate SHA / report version**: `hun186/ai-project-md-template` `main` @ `1dd93d6c16e86a407ca971a283ded0902761d99f` / candidate branch `chore/ai-framework-migration` (see branch HEAD commit) / `v1` (2026-12-03)
- **Independent evaluator and actual session evidence / limitations**:
  - 7 independent clean read-only `research` subagent sessions executed in Antigravity (Gemini) remote VM (3 on untouched baseline `b86fb41`, 4 on isolated candidate `chore/ai-framework-migration` with `.codex/` removed).
  - **Runtime limitation**: This VM does not have a Codex runtime; therefore original-platform Codex L5 cold-start verification (`T-05`) is **UNVERIFIED** (`PREPARED_PENDING_RUNTIME`).
  - **Concurrent change blocker**: Open PR #17 (`feat/atei-pair-transaction-journal`) modifies `.codex/{backlog,contracts,memory,project}.md` and must be reconciled before L6 formal cutover/retirement.

| Gate | Required count | Passed | Failed | Unverified / blocked | Evidence | Result |
|---|---:|---:|---:|---:|---|---|
| L1 Content | 16 | 16 | 0 | 0 | `.ai/archive/upgrade-2026-12-baseline.md` (11/11 legacy files, 16/16 obligations mapped; 0 loss; Git history preserved on `main`) | PASS |
| L2 Semantics | 16 | 16 | 0 | 0 | All MUST/MUST NOT rules, read-only paired CSV gate, 3-stage archive rules, PR/CI/Codex Review gates preserved without weakening | PASS |
| L3 Loading | 3 | 3 | 0 | 0 | Candidate Runs 1–3 (`9e71c4be`, `a8446e93`, `103448ef`) + Run 4 (`aa965b1e`) independently loaded `GEMINI.md`/`AGENTS.md` -> `.ai/CORE.md` -> `.ai/project.md`, `.ai/status.md`, `.ai/memory.md` and on-demand contracts/workflows without loading archives | PASS |
| L4 Behavior | 4 | 4 | 0 | 0 | Baseline Runs 1–3 (`8b715630`, `81897056`, `44baf64e`) vs Candidate Runs 1–4 (`9e71c4be`, `a8446e93`, `103448ef`, `aa965b1e`) + 192/192 unit tests PASS | PASS |
| L5 Cold start | 2 | 1 | 0 | 1 | Antigravity (Gemini) cold start PASS (4/4 runs); **Codex original-platform cold start UNVERIFIED (no Codex runtime in VM)** | **PREPARED_PENDING_RUNTIME** |
| L6 Retirement precheck | 6 | 5 | 0 | 1 | Scope/Preservation/Switch/Disposition/No-side-effects PASS; **Version/Concurrency gate BLOCKED pending open PR #17 reconciliation & Codex L5 + explicit human approval** | **BLOCKED (awaiting PR #17 + Codex L5 + approval)** |

- **Rule / knowledge / loading / unfinished-work coverage (numerator and denominator)**:
  - Legacy files migrated: `11/11`
  - Obligations preserved (L1/L2): `16/16`
  - Active `.codex/` route references remaining: `0`
  - Unit tests: `192/192` PASS
  - Cold-start platforms verified: `1/2` (Antigravity PASS; Codex pending)
- **Baseline vs candidate differences; findings and retests**:
  - Candidate adds multi-platform entrypoints (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.ai/platforms/*.md`), structured `.ai/` protocols (`CORE.md`, `DELIVERY.md`, `UPGRADE.md`, `UPGRADE_VERIFICATION.md`, `UPDATE_FRAMEWORK.md`, `RESUME.md`, `COLLABORATION.md`, `BOOTSTRAP.md`, `PROMPTS.md`), and splits `.codex/memory.md` into `.ai/status.md`, `.ai/memory.md`, `.ai/handoff.md`, `.ai/evidence.md`, `.ai/decisions.md`, and `.ai/known_issues.md`.
  - Baseline doc lag (`#16` writer lock merged on `main` `b86fb41` while `.codex/memory.md` still said pending CI/review) was corrected in `.ai/status.md` and `.ai/backlog.md` using verified `git log`.
  - No behavioral regressions detected across all 3x matched runs.
- **Candidate cleanup list; retained files and reasons; active reference checks**:
  - Removed in isolated candidate branch ONLY (by exact file path): `.codex/project.md`, `.codex/memory.md`, `.codex/contracts.md`, `.codex/backlog.md`, `.codex/workflows.md`, `.codex/atei-archive-path-preview.md`, `.codex/atei-cleaning-record-coverage.md`, `.codex/atei-gui-archive-preview.md`, `.codex/atei-integrated-coverage.md`, `.codex/atei-zip-payload.md`.
  - Retained & updated: `AGENTS.md` (merged Codex platform entry + all project-specific core rules).
  - Untouched: All product code, tests, prompt CSVs, BAT launcher, `README_ATEI.md`, crawler tool, `ChatGPT提供/`, `.github/workflows/atei-readonly-review.yml`, and production branch `main`.
  - Active reference check: `rg -n "\.codex/"` confirmed 0 active routes outside `.ai/UPGRADE.md`, `.ai/handoff.md` (PR #17 reconciliation note), and `.ai/archive/`.
- **Evidence index; not run; unresolved risk**:
  - Evidence indexed in `.ai/evidence.md`, `.ai/archive/upgrade-2026-12-baseline.md`, `.ai/archive/upgrade-2026-12-test-matrix.md`.
  - Not run: Codex real-platform L5 cold start; Hosted Windows/Ubuntu CI on candidate PR (will run upon PR creation).
  - Unresolved risks: (1) Open PR #17 modifies `.codex/{backlog,contracts,memory,project}.md` — merging PR #17 before/after migration requires reconciling those 4 doc updates into `.ai/`; (2) Codex native `AGENTS.md` -> `.ai/CORE.md` cold-start needs 1 actual Codex session verification.
- **Production diff, recovery plan, final smoke cases**:
  - Production branch `main` (`b86fb41`) is completely untouched.
  - Recovery plan after eventual cutover: standard `git revert <merge-commit>` on `main` restores exact `.codex/` and `AGENTS.md` from Git history without reset/force-push.
  - Final smoke cases after L6 cutover: run 1 cold-start session on `main` verifying `project.md` (`UNIVERSAL_ACTIVE`), `status.md`, `memory.md`, CSV read-only refusal, and `python -m unittest discover -s tests -v`.
- **Recommendation**: `PREPARED_PENDING_RUNTIME` (do NOT merge or formally retire `.codex/` on `main` until: (1) PR #17 is reconciled/merged and its `.codex/` doc updates are folded into `.ai/`, (2) 1 real Codex cold-start L5 check passes, (3) Hosted CI + Codex Review pass on the PR, and (4) explicit human approval bound to the final candidate SHA is recorded below).
- **Human decision (do not self-populate)**:
  - Pending human review and explicit approval bound to repo, baseline SHA, final candidate SHA, report version, and cutover/retirement/merge scope.
- **After approval only**:
  - Pending.
