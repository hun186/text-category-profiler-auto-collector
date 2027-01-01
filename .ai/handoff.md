# Active handoff

> Completed 2026-12 ADAE candidate/delivery logs (including sections absorbed from superseded PR #72) are archived verbatim in [handoff-2026-12-adae.md](archive/handoff-2026-12-adae.md). Per `AG-038`, routine standalone feature PRs do not need to update this file.

## Open acceptance gaps (no formal data writes authorized)
- **ADAE-006 (real native V15 & Stage 3)**: `ADAE-021–025` (`#71` `46b9a1d9`) code delivered and six-original V14 merged-runtime replay PASS (`47883612048` + 2 local originals; see `.ai/evidence.md`). Still open: authentic native V15 same-task Stage 1/2/3 triple, Stage 3 semantic cleaning quality, and private Windows acceptance.
- **ATEI-004 (cross-project snapshot acceptance)**: Producer GUI export (`#47` `c3daa106`), read-only snapshot verifier/diff inspector (`#83` `5e568cc`), and consumer BL-002 (`#422` `cc557c4d` in `hun186/text-category-profiler`) are delivered. Still open: private user-machine GUI export from an ordinary committed pair and consumer Local Only vs SmartMerge four-stage acceptance (never initialize a baseline purely for testing or use production WorkPool).
- **ATEI-002 / ATEI-005 (`KI-001`)**: Read-only discovery/GUI features through `#78–#84` and `#90` (`db2ea8a1`) are merged. Still open: real Windows GUI visual and end-to-end acceptance (Hosted Windows CI runs `--smoke-test` only).
- **ATEI-003 / `ADR-0005`**: Tier 3 GUI execution PR `#36` (`ebfece9`) merged with CI and Codex CLEAN, but explicit human merge approval provenance remains unverified in accessible records; `ADR-0005` stays `Proposed` and real power-loss durability remains unverified.
- **ATEI-001 (`KI-002`)**: Upstream duplicate read-only review source cleanup in `hun186/text-category-profiler` remains pending caller/parity audit and separate cross-repo acceptance.
- **AARM multi-platform verification**: `v1.2.1` (`ADR-0008`, `#88` `12c11ff`) and `ADR-0009` (`#89` `2fcfabd`: public repo `AARM-OBS:v1 = ON`, local `.ai/logs/framework/ = UNSET`) are active on `main`. Native ChatGPT, Codex CLI/Cloud, Claude Code, Copilot, Web runtimes, and cross-platform live switching remain `UNVERIFIED`.

## Authorization boundaries
- Repo: `hun186/text-category-profiler-auto-collector` (`main` @ `db2ea8a1298aae9294974a2611eeb52c28ccb04c`).
- No standing `AG-042` Auto-Merge ADR. Baseline CSVs remain read-only; no formal data writes, live crawling, deployment, or cross-repo writes authorized without separate explicit approval.
- Updated UTC: `2027-01-01`
