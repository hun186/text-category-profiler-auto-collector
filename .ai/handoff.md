# Active handoff

## ATEI-002 / KI-001 — actual historical replay and split-format fix
- Repo: `hun186/text-category-profiler-auto-collector`; verified base `cd9d82b09368d9e359addc449dfdbe4993e565eb`; branch `fix/atei-historical-split-segment-format`.
- PR #38 historical replay CLI merged; main CI pass. Three genuine 2026-11-30 original three-stage ZIP sets and original report-identified paired baseline CSVs were replayed (32 source blobs verified against main, temporary source-only workflow run 47281035681; no private inputs uploaded).
- Heat and AI debt coverage consistent; private credit P1/P2 false diagnostics on main. Isolated candidate module blob `d2a1f50fe90764735d663cc8969e2a07d7f49b8a`: 3/3 real replays complete, 169 raw / 161 cleaned, 0 coverage/taxonomy/label/pairing issues, all 15 input fingerprints unchanged, 11/11 targeted split-format checks. See `.ai/evidence.md` receipts.
- Next: check candidate PR HEAD, Hosted CI and formal review, then merge if gates pass. Do not infer formal input approval or semantic correctness; local Windows GUI and power-loss durability still unverified.
- Temporary branch `tmp/atei-historical-replay-source-20261204` used only to package source files; not a product PR or main change. Artifact one-day retention.

## Existing Windows scraper PR #1 — Review / Pending
- Verified base `cd9d82b09368d9e359addc449dfdbe4993e565eb`; HEAD `876c121a41cbd952c39b3c3831fba314eb4f54c0`, branch `fix/windows-bat-venv-diagnostics-20261031`. Original three-file scope preserved. Both [bootstrap](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47281134770) and [ATEI CI](https://github.com/hun186/text-category-profiler-auto-collector/actions/runs/47281135058) successful, Tier 1 Code Review completed clean; current independent security request has no completion receipt.
- Recheck refs, review/security and all applicable gates before merging; no local user Windows execution in this session.

## ATEI-003/005 — acceptance reconciliation
- PR #36 code merged `ebfece9`; final CI/Code Review passed and P2 threads closed on evidence. Exact explicit Tier 3 merge approval provenance remains unverified; do not infer ADR-0005 Accepted or any formal data-operation authorization.
- Authorization: normal conditional PR merge only; no formal baseline/archive writes, cross-repo modifications, framework migration or deployment. One-time framework migration COMPLETE.
- No uncommitted work in repo; local candidate copies and original private inputs are isolated outside Git. Verify actual remote refs before resuming.
