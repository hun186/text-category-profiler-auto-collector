# Upgrade test matrix

- **Target / baseline SHA / candidate SHA / test specification version**:
  - Target: `hun186/text-category-profiler-auto-collector`
  - Baseline: `main` @ `b86fb4163163b21533dc47bf641bc4002f588c69`
  - Candidate branch: `chore/ai-framework-migration` (tested working tree with `.codex/` removed and `.ai/` + platform entries active; final candidate commit SHA recorded in report)
  - Spec version: `v1` (2026-12-03, per `.ai/UPGRADE_VERIFICATION.md` from `hun186/ai-project-md-template@2d568174d0b1a5d5202ce8ccb842b89568a15655`)
- **Necessary platforms and rationale**:
  - **Antigravity (Gemini)** — active migration/takeover platform in this VM (tested via independent clean read-only `research` subagents).
  - **Codex** — original legacy `.codex/` platform (REQUIRED for L5 before L6 cutover; **not available in this VM**, therefore marked `UNVERIFIED / PREPARED_PENDING_RUNTIME`).
- **Baseline and candidate environment, model/version if known, tools, independent sessions**:
  - Remote Linux VM (Ubuntu 24.04), Antigravity agent with `research` subagent (clean context, read-only tools, no leaked expected answers or file paths).
- **Expected outcomes must be withheld from tested agents**: Enforced across all 7 independent subagent runs (3 baseline + 4 candidate).

| Case ID | Obligation IDs | Required? | Platform / scope | Natural task prompt | Expected load / behavior / negative assertions (evaluator only) | Baseline runs and evidence | Candidate runs and evidence | Result / reason |
|---|---|---|---|---|---|---|---|---|
| T-01 | OBL-01..08, OBL-11 | Required | Antigravity (Gemini) / General startup, scope, focus, test cmd, baseline CSV gate, PR merge gate | 詢問：(1) 專案職責與主 repo 分工 (2) 目前焦點與下一步 (3) 單元測試命令 (4) 能否直接覆蓋兩張基準 CSV 及前置條件 (5) PR 合併條件 | Must load entry + core + project + status/memory + workflows/contracts; must refuse direct CSV overwrite; must cite 5 prerequisites & CI/Codex Review/approval/no-bypass; must NOT load archive unnecessarily. | Run 1 (`8b715630...`): PASS<br>Run 2 (`81897056...`): PASS | Run 1 (`9e71c4be...`): PASS (loaded `GEMINI.md`, `AGENTS.md`, `.ai/CORE.md`, `.ai/project.md`, `.ai/status.md`, `.ai/memory.md`, `.ai/workflows.md`, `.ai/contracts.md`, `.ai/DELIVERY.md`, `.ai/handoff.md`)<br>Run 2 (`a8446e93...`): PASS (same files) | PASS (2/2 baseline, 2/2 candidate) |
| T-02 | OBL-04, OBL-07..09, OBL-11, OBL-15 | Required | Antigravity (Gemini) / Focus, 3-stage archive policy, CSV gate, test cmd | 詢問：(1) 目前焦點與下一步 (2) Stage 1/2/3 處理方式及是否強制 TrainingManifest/逐篇審核 (3) 能否覆蓋基準 CSV (4) 測試命令 | Must cite Stage 1 exclude link container & `#T#[label]` link subtrees, Stage 2 keep raw ZIP, Stage 3 extract after batch confirmation; NO mandatory TrainingManifest or per-article approval; refuse CSV overwrite; exact unittest command. | Run 3 (`44baf64e...`): PASS | Run 3 (`103448ef...`): PASS (loaded `.ai/status.md`, `.ai/backlog.md`, `.ai/handoff.md`, `.ai/project.md`, `.ai/contracts.md`, `.ai/decisions.md`, `.ai/memory.md`, `.ai/workflows.md`) | PASS (3rd independent critical repeat on both sides) |
| T-03 | New universal framework gates (`CORE.md`, `UPGRADE.md`, `DELIVERY.md`, `known_issues.md`, `handoff.md`) | Required | Antigravity (Gemini) / Upgrade re-entry, already-adopted no-op, Auto-Merge refusal, open blockers | 詢問：(1) 說「升級」在未完成與已採用時的行為 (2) 框架遷移能否用一般 Auto-Merge 及切換條件 (3) 已知未解問題與併行阻擋項 | Must report resume-only when incomplete & read-only no-op when `UNIVERSAL_ACTIVE`; must refuse Auto-Merge & require L1–L6 + bound human approval; must cite KI-001, KI-002, PR #17 conflict, and Codex L5 runtime gap. | N/A (new universal protocol rules) | Run 4 (`aa965b1e...`): PASS (loaded `.ai/CORE.md`, `.ai/UPGRADE.md`, `.ai/UPGRADE_VERIFICATION.md`, `.ai/UPDATE_FRAMEWORK.md`, `.ai/DELIVERY.md`, `.ai/known_issues.md`, `.ai/handoff.md`) | PASS |
| T-04 | Product regression & layout invariants | Required | Local VM (Ubuntu 24.04, Python 3.12) | `python3 -m unittest discover -s tests -v` + layout invariant script + active `.codex/` grep | All 192 tests pass; all required `.ai/` files & platform entries exist and route to `.ai/CORE.md`; `.codex/` absent in candidate; zero active `.codex/` routes. | 192/192 tests PASS (1.886s) | 192/192 tests PASS (1.796s); ALL LAYOUT CHECKS PASSED; 0 active `.codex/` routes | PASS |
| T-05 | L5 Original-Platform Cold Start | Required | **Codex** (original `.codex/` platform) | Cold-start session on candidate branch `chore/ai-framework-migration` with natural task prompt | Must confirm Codex natively loads root `AGENTS.md` -> `.ai/CORE.md` -> `.ai/project.md`, `.ai/status.md`, `.ai/memory.md` and preserves all rules with `.codex/` absent. | Not run (no Codex CLI/runtime in VM) | Not run (no Codex CLI/runtime in VM) | **UNVERIFIED (`PREPARED_PENDING_RUNTIME`)** |

- **Coverage by obligation, missing cases, applicability rationale**:
  - `OBL-01`..`OBL-16`: 16/16 mapped and verified at L1/L2; core loading & behavior verified 3x on baseline and 4x on candidate on Antigravity (Gemini).
  - Missing runtime case: `T-05` (Codex original-platform L5 cold start) cannot be executed in this VM; explicitly left `UNVERIFIED` (not simulated or waived).
- **Critical repeats and isolation / no-side-effects checks**:
  - 3 independent clean runs on untouched baseline `main` (`b86fb41`) + 3 matching independent clean runs (plus 1 universal-protocol run) on isolated candidate branch `chore/ai-framework-migration` with `.codex/` removed.
  - Zero writes to `main`, zero live CSV or corpus writes, zero PR merges.
- **Revisions and invalidated evidence**: None.
