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
| ADAE-006 | P0 | In Progress | Partial actual legacy-data acceptance: two real Stage2/3 pairs, 37 V12 records, one real legacy body and derived V14 fixture tested with exact parser. Full Stage2 actual offline runs (legacy/derived V14/V12) and byte audit PASS; actual legacy three-stage replay returns expected attribution review conflict; historical report reader compatibility PASS. Native V14 four original Stage1 ZIPs → actual Stage2 reuse-only: ChatGPT High 0/43, Neon Low 0/59, Neon High 1378/1784, Neon Orchestrator 1685/2039 direct URLs reused. All input/output CRC and byte audits PASS, zero socket attempts, unchanged inputs; run 47657953759. All 48 unselected CLEAN records were <500 chars; run 47662689768. Full native triple, semantic cleaning and private Windows GUI still pending. Keep synthetic vs actual data evidence separate; read-only; no formal writes. |
| ADAE-007 | P0 | Done (Code delivery) | Adaptive body-quality gate, ranking and safe fallback merged #65; actual live acquisition not accepted. |
| ADAE-008 | P1 | Done (Code delivery) | Bounded exact-URL free-access JSON-LD merged #65. |
| ADAE-009 | P1 | Done (Code delivery) | Opt-in Linux offline renderer merged #65; actual Chromium trusted fixtures pass; OS isolation/lifecycle and live/Windows renderer not accepted. |
| ADAE-017 | P0 | Done (Code delivery) | Unified acquisition and delivery candidate #62 integrated by #65. |
| ADAE-018 | P1 | Done (Code delivery) | Optional model observation fields integrated by #65. |
| ADAE-019 | P1 | Done (Code delivery) | Model KPI GUI and Markdown/HTML integrated by #65; parser acceptance only, not semantic or verified billing. |
| ADAE-020 | P0 | Done (Code delivery) | #65 merged 1ed73d7, 908 PASS / 11 SKIP, 0 FAIL, formal CLEAN, P2 resolved; previous candidates concluded. Real native triple, Stage3 and actual Windows acceptance remain ADAE-006. |

| ADAE-021 | P0 | Review | Restore native ZIP interoperability: first narrow complete-manifest aliases; actual replay after CI and formal review; incomplete manifests and exact basename composite matching remain separate follow-up. No merge authorization. |

| ADAE-022 | P0 | Review | Compact manifest B1 only; bounded exact basename+label+intended+URL lookup, no guess or new body permission. Stacked on #67; fresh CI and actual six ZIP replay required. |

| ADAE-023 | P0 | Review | V15 fixed manifest and agent self-check; retain V14 and receiver compatibility. Independent read-only V15 structural KPI checker implemented, fresh CI/Review required; GUI/history integration pending. Six native ZIPs 6855/6855 accepted with candidate #68. |

| ADAE-024 | P0 | Review | Optional V15 evaluation in launcher/CLI, Stage2 receipt schema 3, backwards compatible history and per-model KPI GUI/Markdown/HTML; no new crawler gate. Exact-head CI/Review and real V15 delivery pending. |

| ADAE-025 | P0 | Review | Unified #67–70 candidate against main plus independent V15 preflight logging before parser block and determinate package KPI. Latest full CI/Review and merge authorization pending. Real V15 / Stage3 / user Windows still open. |

> 後續狀態變更依有效交付規範（AG-039 候選採用後生效）：保留完成證據或 Dropped 原因，不無聲移除；新標 `Done` 須附實際程式碼檔案／符號或測試識別與可查證 SHA／PR。既有項目、狀態及歷史證據保留，不因模板更新而宣稱補驗已完成。
