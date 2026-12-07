# Backlog
| ID | Priority | Status | Acceptance |
|---|---|---|---|
| ATEI-001 | P0 | In Progress | Destination port #2 merged `931fcf9` (61/61 tests each Ubuntu/Windows, formal zero findings); source cleanup in `hun186/text-category-profiler` pending caller/parity audit. |
| ATEI-002 | P0 | In Progress | #3/#4/#5/#6/#8–#13 merged; strictly read-only per-member full destination path verification (`verify_member_destinations`, wired into read-only GUI) merged #29 `7d76a4d` (297/297 tests/OS, formal clean). PR #38 historical replay receipt merged; three actual 2026-11-30 original tasks replayed with their intended historical baselines. P1/P2 split-format fix #39 merged 09dd9b4, post-merge CI 47282252224 PASS; isolated candidate replay evidence retained. Full local Windows GUI remains a separate acceptance gap (`KI-001`). |
| ATEI-003 | P0 | In Progress | Internal transaction engines, exclusive backup-root ownership, durable retention ledger & confirmed pruning, strictly read-only unified diagnostics CLI, and post-commit/post-recovery retention sync merged (#14–#18, #21–#24, #26–#28; #28 `b273d2d`, 294/294 tests/OS, all formal clean). Tier 3 PR #36 GUI execution code merged `ebfece9`; latest HEAD CI, Tier 1 Codex Code Review and post-merge CI pass; explicit high-risk merge approval provenance remains unverified in accessible records; real historical ZIP replay & power-loss scope remain documented. |
| ATEI-004 | P1 | In Progress | Producer-side opt-in immutable paired snapshot exchange, atomic no-replace isolated export, and cross-OS read-only consumer verification (`paired_snapshot_exchange.py`) merged #30 `bb82f21` (303/303 tests/OS, formal clean); producer GUI export #47 merged `c3daa106` (exact-head Ubuntu 380 PASS, Windows 379 PASS + 1 SKIP, Codex CLEAN); consumer BL-002 #422 merged `cc557c4d` in `hun186/text-category-profiler`. Code delivery complete; real committed-pair export and private Windows four-stage consumer acceptance pending. |
| ATEI-005 | P1 | In Progress | Read-only GUI, copyable tabs, interactive DAG topology + loopback in-memory browser preview, Windows High-DPI ClearType UI, and KPI historical Treeview/HTML/CSV/Markdown report merged (#7, #32–#35; #35 `586b2d0`, 328/328 tests/OS, all formal clean). Tier 3 PR #36 merged GUI `"正式執行入庫…"` + `"交易診斷／復原"` preserving `"執行唯讀審核預覽"`; latest HEAD and main Hosted CI pass, Tier 1 Codex Code Review clean; exact human approval provenance and real user-machine execution remain unverified. |
| ATEI-006 | P2 | Done (Read-Only Engine) | Strictly read-only multi-task three-way paired taxonomy merge preview (`paired_three_way_merge.py`) merged #31 `1598b09` (309/309 tests/OS, formal clean); serial write execution remains gated behind ATEI-003 human acceptance. |

| ADAE-001 | P0 | Done (Code delivery) | V13/V14, strict body contract, adaptive acquisition, aggregate input limits and Stage3 prompt merged in #45; synthetic integrated pipeline PASS; real input acceptance tracked separately. |
| ADAE-002 | P1 | Done (Code delivery) | Read-only Stage1/2 reported member byte-hash audit merged in #45, no semantic derivation/identity/approval claim. |
| ADAE-003 | P1 | Done (Code delivery) | ATEI advisory GUI source audit and per-task URL reuse KPI merged in #45. |
| ADAE-004 | P1 | Done (Code delivery) | Optional Windows scraper GUI, UTF-8 subprocess output, isolated run directories merged in #45; hosted smoke PASS, user-machine use pending. |
| ADAE-005 | P1 | Done (Code delivery) | Historical report-only KPI and AI source counts merged #46; both P2 fixes and CI/Codex PASS; main push CI 47308099270 and docs-only 47308421340 PASS. |
| ADAE-006 | P0 | In Progress | Actual native six V14 ZIPs on #68: 6855/6855 parser accepted, 5618 reused offline, all unchanged, CRC and byte audits PASS; prior historical Stage3 pair structural coverage verified. Final #71 replay PASS (47883612048 + two local originals); historical Stage2/3 payload and coverage PASS (1065 raw/1021 clean), source identity not matched. Actual V15 same-task triple, semantic cleaning and private Windows remain pending. No formal writes. |
| ADAE-007 | P0 | Done (Code delivery) | Adaptive body-quality gate, ranking and safe fallback merged #65; actual live acquisition not accepted. |
| ADAE-008 | P1 | Done (Code delivery) | Bounded exact-URL free-access JSON-LD merged #65. |
| ADAE-009 | P1 | Done (Code delivery) | Opt-in Linux offline renderer merged #65; actual Chromium trusted fixtures pass; OS isolation/lifecycle and live/Windows renderer not accepted. |
| ADAE-017 | P0 | Done (Code delivery) | Unified acquisition and delivery candidate #62 integrated by #65. |
| ADAE-018 | P1 | Done (Code delivery) | Optional model observation fields integrated by #65. |
| ADAE-019 | P1 | Done (Code delivery) | Model KPI GUI and Markdown/HTML integrated by #65; parser acceptance only, not semantic or verified billing. |
| ADAE-020 | P0 | Done (Code delivery) | #65 merged 1ed73d7, 908 PASS / 11 SKIP, 0 FAIL, formal CLEAN, P2 resolved; previous candidates concluded. Real native triple, Stage3 and actual Windows acceptance remain ADAE-006. |

| ADAE-021 | P0 | Done (Code delivery) | Complete manifest aliases integrated #71; six native original replay on #68 accepted. |

| ADAE-022 | P0 | Done (Code delivery) | Compact B1 and bounded exact basename identity integrated #71; 6855/6855 original V14 sources accepted at #68. |

| ADAE-023 | P0 | Done (Code delivery) | V15 template and independent structural checker integrated #71; actual V15 AI delivery pending. |

| ADAE-024 | P0 | Done (Code delivery) | Optional V15 history/GUI/Markdown/HTML and schema 3 integrated #71; old tasks not evaluated. |

| ADAE-025 | P0 | Done (Code delivery) | Unified #71 merged 46b9a1d97120603827f3a3efa6ce6a1c82597c3d; 912 PASS/11 skip/0 fail, formal CLEAN/P2 resolved. Final-head replay PASS; actual V15 / exact triple / Stage3 semantics / private Windows pending. |
