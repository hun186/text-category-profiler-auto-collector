# Active handoff

## Existing Windows scraper PR #1 — Review / Pending
- Repository: `hun186/text-category-profiler-auto-collector`
- UTC: 2026-12-04
- Task: existing PR #1, Windows launcher diagnostics (no new backlog ID allocated)
- Verified base: `ebfece930e1c38c4be9b85819dbdd41a69212474`; branch `fix/windows-bat-venv-diagnostics-20261031`; verified work HEAD `fd13c799d674373c62b8e2c03fadf918a700c0af`.
- Completed: non-force main synchronization, scoped three-file comparison, checkout root cause identified (historical corpus filename too long), workflow repair; new Windows bootstrap 7/7 PASS; ATEI Ubuntu 337/337 and Windows 336 passed + 1 skipped; latest Code and Security Review requests posted.
- Evidence: [old failure](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47278113653/job/144856725391), [scraper bootstrap](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47278273843), [ATEI CI](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47278273869), [PR #1](https://github.com/hun186/text-category-profiler-auto-collector/pull/1).
- Next: re-read PR/latest refs, formal review receipts/threads and applicable security/branch requirements; merge only on verified gate. No local user Windows execution in this session. No uncommitted local work.
- Authorization: conditional ordinary PR merge only, no formal baseline CSV/archive writes, cross-repo modifications, framework migration or production deployment.

## ATEI-003 / ATEI-005 — acceptance reconciliation
- PR #36 merged on main `ebfece930e1c38c4be9b85819dbdd41a69212474`; latest reviewed HEAD `74e5c64766759509f39a9c115211070f31738396`. PR and main Hosted CI passed; two fixed P2 threads resolved after evidence check. Exact explicit Tier 3 merge approval not located in accessible evidence; do not infer it from the merge. Keep ADR-0005 acceptance status unchanged until provenance confirmed.
- Historical real ZIP replay, full user-machine Windows GUI execution, and power-loss durability remain unverified. See `.ai/evidence.md`, KI-001. Do not perform real data writes on this authorization.
- One-time framework migration is COMPLETE (`UNIVERSAL_ACTIVE`); temporary private L5 mirror was detached; no framework work undertaken.

## ATEI-002 / KI-001 — historical input preflight
- Verified original three ZIPs in isolated Linux sandbox using independent stdlib CRC and record/identity comparisons; raw ZIP blob `4f60a401224481f1fd15c2aef832a5b7baa86be1` matches main historical archive. 3/3 crawler records identical; 55/55 raw and 52/52 cleaned identities covered.
- New replay receipt helper uses the existing production preview engine, requires explicit baseline pair, and verifies before/after and engine fingerprints. Synthetic regressions in this PR; production engine replay on original inputs with verified intended historical baseline not yet executed. User-machine Windows GUI and power-loss verification remain open. No private ZIP/CSV bytes or article content added.

Verify remote refs before resuming; this checkpoint records observed state, not an atomic claim.
