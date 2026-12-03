# Upgrade baseline

- **Target repository / production branch / baseline SHA**: `hun186/text-category-profiler-auto-collector` / `main` / `b86fb4163163b21533dc47bf641bc4002f588c69`
- **Source template SHA**: `hun186/ai-project-md-template` `main` @ `1dd93d6c16e86a407ca971a283ded0902761d99f` (read-only; `template/.ai/UPGRADE.md` verified present)
- **Existing agent surfaces / versions / configurations / tools / permissions**:
  - Root entrypoint: `AGENTS.md` (Codex legacy layout)
  - Legacy memory/docs directory: `.codex/` (10 Markdown files)
  - No `CLAUDE.md`, `GEMINI.md`, or `.github/copilot-instructions.md` at baseline
  - Hosted CI: `.github/workflows/atei-readonly-review.yml` (Ubuntu/Windows Python 3.11)
  - Migration VM environment: Antigravity (Gemini) Linux remote VM, Python 3.12, `git`, `gh`, `rg`, read-only `research` subagents (no Codex runtime available locally)
- **Inventory scope, exclusions and evidence**:
  - Complete recursive scan of repo excluding `.git/` and `ChatGPT提供/` corpus data; `rg` confirmed 0 code/CI/BAT references to `.codex/` outside `AGENTS.md` and `.codex/contracts.md:25`.
  - Product code (`TextClassificationDatasetOptimization/taxonomy_review/`, `tests/`, `ChatGPT提問模板/`, `Start_ATEI_GUI.bat`, `README_ATEI.md`, crawler tool) and corpus (`ChatGPT提供/`) excluded from modification.
- **Baseline session and artifacts**:
  - 3 independent clean read-only `research` subagent sessions run on untouched `main` (`b86fb41`) before creating candidate branch:
    - Run 1: `8b71563059040f6cb8d55d779a02d6ad`
    - Run 2: `81897056fd7b13e36c9ed5ef48b4afe4`
    - Run 3: `44baf64ef8e7de1689245006b163ae2f`
  - Baseline unit tests: `python3 -m unittest discover -s tests -v` -> 192 tests OK (1.886s).

| Stable ID | Old path/section | Kind (rule/memory/task/decision/load) | Scope/priority/trigger | Required meaning or fact | Evidence | Candidate destination | Disposition |
|---|---|---|---|---|---|---|---|
| OBL-01 | `AGENTS.md` L2 | rule | Repo-wide / MUST / always | Auto-Collector handles data expansion, text fetching, cleaning & candidate review; training/inference/production classification belong to `hun186/text-category-profiler`. | `AGENTS.md` @ `b86fb41` | `AGENTS.md`, `.ai/project.md`, `.ai/architecture.md` | Merged & preserved |
| OBL-02 | `AGENTS.md` L3 | load | Repo-wide / MUST / task start | Mandatory startup read of project profile & memory; contracts & backlog on demand. | `AGENTS.md` @ `b86fb41` | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.ai/CORE.md` | Upgraded to `.ai/` mandatory load |
| OBL-03 | `AGENTS.md` L4 | rule | Repo-wide / MUST NOT / always | Preserve existing prompts, crawler tool, data & unmerged branches; never treat AI output/Notes as formal approval; never commit private articles, credentials or local data. | `AGENTS.md` @ `b86fb41` | `AGENTS.md`, `.ai/project.md`, `.ai/CORE.md` | Merged & preserved |
| OBL-04 | `AGENTS.md` L5 | rule | Repo-wide / MUST / always | Two prompt baseline CSVs are paired critical assets, currently read-only; updates require paired versioning, backup, recovery, lock & explicit human confirmation; no overwrite or history deletion. | `AGENTS.md` @ `b86fb41` | `AGENTS.md`, `.ai/project.md`, `.ai/contracts.md`, `.ai/decisions.md` (ADR-0002) | Merged & preserved |
| OBL-05 | `AGENTS.md` L6 | rule | PR/merge / MUST / always | All PRs require latest HEAD CI, formal Codex Review & required approvals; never bypass protection; data writes & cross-repo cleanup require separate acceptance. | `AGENTS.md` @ `b86fb41` | `AGENTS.md`, `.ai/project.md`, `.ai/workflows.md`, `.ai/DELIVERY.md` | Merged & preserved |
| OBL-06 | `.codex/project.md` | memory/rule | Repo-wide / mandatory load | Project profile, ATEI boundary, merged milestones (#2–#15, #16 lock), no formal publish GUI/writes/sync/merge. | `.codex/project.md` @ `b86fb41` | `.ai/project.md`, `.ai/status.md` | Migrated; legacy removed in candidate |
| OBL-07 | `.codex/memory.md` (Current Focus) | task/load | Repo-wide / mandatory load | Active focus on ATEI-003 writer lock (#16) -> next durable journal, committed pointer, recovery & publication transaction; GUI read-only. | `.codex/memory.md` @ `b86fb41` | `.ai/status.md` | Migrated; legacy removed in candidate |
| OBL-08 | `.codex/memory.md` (Recent Outcomes) | memory/load | Repo-wide / mandatory load | Durable outcomes #2–#16, user-confirmed 3-stage archive policy, Windows path-alias lesson, pending real ZIP replay & Windows acceptance. | `.codex/memory.md` @ `b86fb41` | `.ai/memory.md`, `.ai/known_issues.md`, `.ai/evidence.md` | Migrated; legacy removed in candidate |
| OBL-09 | `.codex/contracts.md` | rule/decision | On-demand / contract | All 11 ATEI contract sections (ATEI-001..003, 3-stage archive, delta, task review, GUI, pairing, staging, backup, materialization, writer lock); update `.codex/atei-zip-payload.md` ref. | `.codex/contracts.md` @ `b86fb41` | `.ai/contracts.md`, `.ai/decisions.md` (ADR-0001..0003) | Migrated & ref updated; legacy removed in candidate |
| OBL-10 | `.codex/backlog.md` | task | On-demand / work selection | Stable IDs `ATEI-001` through `ATEI-006`, priorities P0–P2, statuses & acceptance criteria. | `.codex/backlog.md` @ `b86fb41` | `.ai/backlog.md` | Migrated; legacy removed in candidate |
| OBL-11 | `.codex/workflows.md` | rule/load | On-demand / commands | Test command (`python -m unittest discover -s tests -v`), CI matrix, CLI entrypoints, Windows `Start_ATEI_GUI.bat [--smoke-test]`. | `.codex/workflows.md` @ `b86fb41` | `.ai/workflows.md` | Migrated; legacy removed in candidate |
| OBL-12 | `.codex/atei-zip-payload.md` | rule/memory | On-demand / ATEI-002 | `--verify-payload` CLI flag, bounded STORED/DEFLATED raw stream/CRC checks, fail-closed rules, #4/#5 P2 history. | `.codex/atei-zip-payload.md` @ `b86fb41` | `.ai/contracts.md`, `.ai/workflows.md`, `.ai/known_issues.md` (KI-004), `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Consolidated & archived; legacy removed in candidate |
| OBL-13 | `.codex/atei-cleaning-record-coverage.md` | rule/memory | On-demand / ATEI-002 | 20261130 cleaning log 86 rows / 7 action types, exact case comparison, #8 review retry history. | `.codex/atei-cleaning-record-coverage.md` @ `b86fb41` | `.ai/contracts.md`, `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Consolidated & archived; legacy removed in candidate |
| OBL-14 | `.codex/atei-integrated-coverage.md` | rule/memory | On-demand / ATEI-002 | Integrated coverage `TaskPreviewId` v3 from same verified ZIP handles, unavailable diagnostics, #8/#9/#11 history. | `.codex/atei-integrated-coverage.md` @ `b86fb41` | `.ai/contracts.md`, `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Consolidated & archived; legacy removed in candidate |
| OBL-15 | `.codex/atei-archive-path-preview.md` | rule/memory | On-demand / ATEI-002 | Default `ChatGPT提供`, 1./2./3. naming, Windows/date/symlink/no-overwrite checks, `PathPreviewId`. | `.codex/atei-archive-path-preview.md` @ `b86fb41` | `.ai/contracts.md`, `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Consolidated & archived; legacy removed in candidate |
| OBL-16 | `.codex/atei-gui-archive-preview.md` | rule/memory | On-demand / ATEI-005 | Optional GUI root/domain/topic/date (no guessed date), frozen worker inputs, error isolation, #10/#11/#12 history. | `.codex/atei-gui-archive-preview.md` @ `5be9cbd` | `.ai/contracts.md`, `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Consolidated & archived; legacy removed in candidate |
| OBL-17 | `.codex/atei-pair-rollback-recovery.md` + #17 deltas in `.codex/{contracts,memory,backlog,project}.md` | rule/memory | On-demand / ATEI-003 | Pair-only transaction journal v1 (`.atei-pair-state.json`, independent monotonic `Revision`, ABA fix) & conservative pair-only rollback recovery (`RecoveryPreviewId` + mandatory explicit human confirmation, subprocess `os._exit` retry). | `70cbe84` (#17) & `5be9cbd` (#18) | `.ai/contracts.md`, `.ai/architecture.md`, `.ai/memory.md`, `.ai/status.md`, `.ai/backlog.md`, `.ai/known_issues.md` (KI-005/KI-006), `.ai/evidence.md`, `.ai/archive/legacy-codex-atei-notes-2026-12.md` | Reconciled & consolidated; legacy removed in candidate |

- **Required item denominators by kind**:
  - Files inventoried: 12/12 (1 root `AGENTS.md` + 11 `.codex/*.md`, reconciled against `main` @ `5be9cbd4bc616dcb5ae1ce57a6529b99737e97a2`)
  - Obligations mapped: 17/17 (`OBL-01`..`OBL-17`) — 100% disposition coverage
- **Existing defects, unknowns, secrets redacted**:
  - Original baseline `b86fb41` (#16) was superseded during migration by #17 (`70cbe84`) and #18 (`5be9cbd`); candidate was reconciled against `5be9cbd` with all #17/#18 contracts, memory, and test suites preserved (220/220 tests PASS).
  - No secrets or private article payloads found in any framework files.
- **Recovery baseline and concurrent changes**:
  - Recovery baseline: `main` @ `5be9cbd4bc616dcb5ae1ce57a6529b99737e97a2` (untouched).
  - **PR #17** (`70cbe84`) & **PR #18** (`5be9cbd`): Both merged into `main` and fully reconciled into candidate PR #19 (`chore/ai-framework-migration`). Zero open concurrent PRs touching `.codex/` remain.
  - **PR #1** (`fix/windows-bat-venv-diagnostics-20261031`, OPEN): does not modify `.codex/`.
