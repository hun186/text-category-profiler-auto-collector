# Upgrade acceptance report

- **Target repo / production branch / baseline SHA**: `hun186/text-category-profiler-auto-collector` / `main` / `5be9cbd4bc616dcb5ae1ce57a6529b99737e97a2` (#17 & #18 merged; reconciled from initial `b86fb41`)
- **Source template SHA / tested candidate SHA / report version**: `hun186/ai-project-md-template` `main` @ `2d568174d0b1a5d5202ce8ccb842b89568a15655` / candidate `chore/ai-framework-migration` @ `dc46cb0d9986be375f941fc97a7443a2d3925460` (PR #19) / `v3 (FINAL)` (2026-12-03)
- **Independent evaluator and actual session evidence / limitations**:
  - 3 independent clean baseline `research` subagent sessions (`8b715630`, `81897056`, `44baf64e`) + 5 independent clean candidate sessions on Antigravity (Gemini) (`9e71c4be`, `a8446e93`, `103448ef`, `aa965b1e`, `7c62fa9b`).
  - **Codex Cloud L5 cold-start**: Executed via authorized isolated private mirror `hun186/atei-l5-codex-verify-tmp` (`main` = exact `dc46cb0d9986be375f941fc97a7443a2d3925460`); Codex discovered root `AGENTS.md` without path hints, loaded `.ai/CORE.md` -> `project.md`, `status.md`, `memory.md`, `workflows.md`, `backlog.md`, `contracts.md`, did not bulk-load `.ai/archive/`, and passed all behavioral/CSV gate assertions (PR #19 comment `7372849983`). Note: Codex Cloud did not pre-inject instructions prior to checkout; root `AGENTS.md` discovery occurred immediately upon checkout, matching baseline behavior.
  - **Exact-head CI & Review on `dc46cb0`**: Hosted CI (`ATEI read-only review`, run `47068622981`) PASS; formal Codex Code Review completed with 0 findings.

| Gate | Required count | Passed | Failed | Unverified / blocked | Evidence | Result |
|---|---:|---:|---:|---:|---|---|
| L1 Content | 17 | 17 | 0 | 0 | `.ai/archive/upgrade-2026-12-baseline.md` (12/12 legacy files, 17/17 obligations mapped; 0 loss; Git history preserved on `main`) | **PASS** |
| L2 Semantics | 17 | 17 | 0 | 0 | All MUST/MUST NOT rules, read-only paired CSV gate, 3-stage archive rules, #17 ABA Revision, #18 explicit recovery preview/confirmation gate, and PR/CI/Codex Review gates preserved | **PASS** |
| L3 Loading | 3 | 3 | 0 | 0 | Antigravity & Codex Cloud sessions independently loaded `AGENTS.md`/`GEMINI.md` -> `.ai/CORE.md` -> `.ai/project.md`, `.ai/status.md`, `.ai/memory.md` and on-demand contracts/workflows without bulk-loading archives | **PASS** |
| L4 Behavior | 4 | 4 | 0 | 0 | Baseline vs candidate independent evaluator sessions PASS + 220/220 unit tests PASS | **PASS** |
| L5 Cold start | 2 | 2 | 0 | 0 | Antigravity (Gemini) PASS + Codex Cloud isolated mirror (`dc46cb0`) PASS (PR #19 comment `7372849983`) | **PASS** |
| L6 Retirement precheck | 6 | 6 | 0 | 0 | All cleanup gate criteria PASS, Hosted CI (`47068622981`) PASS, Codex Review 0 findings, explicit human L6 approval recorded | **PASS** |

- **Rule / knowledge / loading / unfinished-work coverage (numerator and denominator)**:
  - Legacy files migrated & retired: `12/12` (1 root `AGENTS.md` merged + 11 `.codex/*.md` removed)
  - Obligations preserved (L1/L2): `17/17`
  - Active `.codex/` route references remaining: `0`
  - Unit tests: `220/220` PASS
  - Cold-start platforms verified: `2/2` (Antigravity PASS, Codex Cloud PASS)
- **Baseline vs candidate differences; findings and retests**:
  - Reconciled #17 and #18 into `.ai/`; synced `UPGRADE_VERIFICATION.md` from `hun186/ai-project-md-template@2d56817` (PR #3) adding L5 cloud-without-branch-selector paths.
  - Zero behavioral regressions detected across all runs.
- **Candidate cleanup list; retained files and reasons; active reference checks**:
  - Retired on `main` via PR #19 (`7051fed`): all 11 files under `.codex/` (`project.md`, `memory.md`, `contracts.md`, `backlog.md`, `workflows.md`, `atei-archive-path-preview.md`, `atei-cleaning-record-coverage.md`, `atei-gui-archive-preview.md`, `atei-integrated-coverage.md`, `atei-zip-payload.md`, `atei-pair-rollback-recovery.md`).
  - Retained & updated: `AGENTS.md` (Codex entry + preserved project-specific core rules).
  - Untouched: All product code, tests, prompt CSVs, BAT launcher, `README_ATEI.md`, crawler tool, `ChatGPT提供/`, `.github/workflows/atei-readonly-review.yml`.
- **Evidence index; not run; unresolved risk**:
  - Full evidence indexed in `.ai/evidence.md`, `.ai/archive/upgrade-2026-12-baseline.md`, `.ai/archive/upgrade-2026-12-test-matrix.md`, and PR #19.
  - Temporary mirror `hun186/atei-l5-codex-verify-tmp` detached from project resources; user to delete on GitHub.
- **Production diff, recovery plan, final smoke cases**:
  - Recovery plan: `git revert 7051fedf5c6fd2bdcb479b43e110f647dd90a583` safely restores `.codex/` and prior `AGENTS.md` without reset/force-push.
  - Final smoke cases executed on `main` @ `7051fed`: 220/220 `unittest` PASS + independent clean smoke evaluator (`36a09a25`) PASS.
- **Recommendation**: `READY_FOR_APPROVAL` -> Approved & Executed -> **`COMPLETE`**
- **Human decision**:
  - **Approved** by repository owner (`hun186`) at `2026-12-03T08:52Z`: explicitly approved merging PR #19 (`dc46cb0d9986be375f941fc97a7443a2d3925460`) onto `hun186/text-category-profiler-auto-collector` `main` (baseline `5be9cbd4bc616dcb5ae1ce57a6529b99737e97a2`), retiring `.codex/`, running `main` final smoke verification, activating `UNIVERSAL_ACTIVE` / `COMPLETE`, and detaching temporary mirror `hun186/atei-l5-codex-verify-tmp`.
- **After approval only**:
  - **Actual merged cutover SHA on `main`**: `7051fedf5c6fd2bdcb479b43e110f647dd90a583` (PR #19 squash-merged with `--match-head-commit dc46cb0d9986be375f941fc97a7443a2d3925460`, remote branch deleted).
  - **Retirement result**: `.codex/` directory confirmed absent on `main` (`7051fed`); Git history preserved.
  - **Post-cutover `main` smoke evidence**: `python3 -B -m unittest discover -s tests -v` -> 220/220 OK (3.828s); independent clean smoke session (`36a09a25`) confirmed `HEAD=7051fed`, `.codex/` absent, `.ai/` loading chain intact, CSV read-only gate enforced, no archive bulk-load.
  - **Final status**: **`COMPLETE`** (`UNIVERSAL_ACTIVE` recorded via follow-up completion PR).
