# Project Memory

> 類型：Recent durable context。不是聊天紀錄或完整 changelog；只保存能讓後續任務少走彎路的近期成果。

## Current Focus
See `.ai/status.md`.

## Recent Outcomes

依 .ai/CORE.md，每次專案任務開始固定載入本節，不因當前任務表面相關性而跳過。

1. **ADAE-025 unified V15 delivery:** ADAE-025 #71 MERGED 46b9a1d97120603827f3a3efa6ce6a1c82597c3d; owner explicitly approved on 2026-12-08 Asia/Taipei. Reviewed HEAD 74e019a32f3269e040363be794689fb4d7de8115, identical tree 23537a874a91620c43cc198b8df6c216493176a0. Exact-head Hosted CI 47803838167 (95 PASS/10 skip), 47803838161 (Ubuntu 409 PASS, Windows 408 PASS/1 skip): 912 PASS/11 skip/0 fail. Formal Codex receipt 7479680550 CLEAN, P2 PRRT_kwDOUDbMD87AlHzq resolved, no unresolved findings; PR 71 receipt 7490913338. GitHub normal expected-head merge succeeded; detailed branch protection endpoint forbidden/rules endpoint unsupported, no overrides. #67 auto-merged; #68/#69/#70 exact heads verified ancestors of main and closed as integrated, not independently merged; branches preserved. Post-merge push CI 47883167306 PASS. V15 now on main; V14 byte-identical. Six-original V14 replay on exact #68 (6855 accepted, 5618 reused, no network, unchanged input, byte audit PASS), final merged-runtime six-original replay PASS (47883612048 + two local originals). New V15 real AI output and exact current Stage1/2/3 triple, semantic cleanup and private Windows validation remain pending. No formal data writes, strategy activation, deployment or live acquisition authorized. Prior #65/#66 delivery receipts retained in status/handoff/evidence.

2. **ATEI-005 GUI UX, High-DPI, DAG topology & KPI reporting (#32 `21de570`, 318/OS; #33 `369b68e`, 325/OS; #34 `2af65fa`, 326/OS; #35 `586b2d0`, 328/OS, all formal zero findings)**：分頁文字改為唯讀可選取／複製、新增互動式 DAG 分類拓撲視窗、離線 HTML 匯出與零落盤 `127.0.0.1` 記憶體快取「瀏覽器檢閱」（`taxonomy_topology_view.py`）；啟用 Windows High-DPI (`PER_MONITOR_AWARE_V2`) 與 ClearType 字型；並新增唯讀 `ChatGPT提供/`＋雙表 KPI 歷史掃描報表（`ttk.Treeview` 對齊表格、主管用 HTML「瀏覽器美觀檢閱」／匯出、Excel UTF-8-SIG CSV／Markdown 匯出與隔離 OS 鎖定附加式 KPI 帳本 `kpi_report.py`）。
3. **ATEI-006 Multi-task three-way merge preview (#31 merged `1598b09`, 309/OS, formal zero findings) & ATEI-004 Immutable paired snapshot exchange (#30 merged `bb82f21`, 303/OS, formal zero findings)**：完成純記憶體 2..32 任務三方合併衝突／循環／順序無關關係比對與序列提交位元組等價驗證；以及唯讀快照解析、隔離原子匯出與跨 OS 驗證。#47 merged `c3daa106146ba41776f8394cab4ab8b1699e91e7`; exact HEAD `bb7f8685991a66f19d22c4ccee32893a4e1d52a2`, CI 47640532886 (Ubuntu 380 PASS, Windows 379 PASS + 1 SKIP, GUI smoke PASS), formal Codex Code Review CLEAN, no unresolved findings, explicit owner merge approval 2026-12-06. Post-merge run 47645875035 completed: Ubuntu and Windows jobs both PASS. GUI selects existing isolated root, explicitly declares all additional scan roots, confirms committed VersionId, rechecks and uses existing atomic no-replace API; reports SnapshotDirectory/SnapshotId/VersionId. No source CSV mutation.
4. **ATEI-002 Per-member archive destination path verification (#29 merged `7d76a4d`, HEAD `5957b8a`, 297 tests/OS, formal zero findings)**：新增唯讀 `archive_path_preview.verify_member_destinations` 並串接唯讀 GUI；逐檔驗證 Stage 1 排除連結子樹後與 Stage 3 解壓成員完整路徑、保留裝置名、大小寫／檔名目錄碰撞與長路徑警告。
5. **ATEI-003 Coordinator retention sync (#28 `b273d2d`, 294/OS), Read-only diagnostics CLI (#27 `e9dde50`, 291/OS) & Durable backup retention (#26 `51f2cff`, 285/OS; #24 `59da067`, 274/OS, all formal zero findings)**：完成獨占備份擁有權 `.atei-backup-owner.json`、保留帳本與確認裁剪、不帶 `O_CREAT` 唯讀診斷 CLI（已實測於真實 `ChatGPT提問模板/` 零寫入）及提交／復原後非破壞式保留帳本同步。
6. **Framework multi-tier independent review policy (#25 `eb520fd`, `ADR-0004`, formal zero findings)**：選擇性導入 `hun186/ai-project-md-template@9569bb7` 三級獨立審查規則（Tier 1 Codex 優先、Tier 2 僅低風險配額耗盡備援並建議 Codex GitHub Bot、Tier 3 高風險不降級）。
7. **ATEI-003 Core transaction engines (#14–#18, #21–#23 merged, all formal clean)**：完成內容定址備份、純加法合成、本機 OS 鎖、雙表／任務交易日誌、保守回滾、前向提交、隔離同 FS 核心原子不覆蓋歸檔發布與跨階段子程序 `os._exit` 當機復原。
8. **ATEI-002 Isolated temporary staging & Windows path-alias lesson (#13 merged `3cdc0cc`, 155/OS, formal zero findings)**：context-managed 暫存排除所有宣告之訓練掃描根／repo／歸檔根。教訓：Windows lexical vs resolved 路徑差異會改變 `PathPreviewId`，預覽與快照須保留使用者選取的絕對路徑拼法，讀取時另行解析實際檔案。
9. **ATEI-001/002/005 Read-only foundation & Windows GUI (#2–#12 merged, all formal clean)**：完成唯讀候選審核移植（`#2`）、ZIP 盤點與 raw stream/CRC payload 驗證（`#3`–`#5`）、統一預覽 `task_review`（`#6`）、配對證據與清校覆蓋率（`#8`–`#9`, `#11`）、歸檔路徑預覽與 Windows 唯讀 GUI（`#7`, `#10`, `#12`）。使用者已於 Windows 實測 `Start_ATEI_GUI.bat`（真實多母類別 DAG 任務），並於 2026-12-03 明確授權啟用 GUI 正式執行入庫（保留預覽功能）。
10. **User-confirmed three-stage archive policy (2026-12-02)**：Stage 1 排除整個連結容器與 `#T#[label]` 連結子樹；Stage 2 原樣保留原始 ZIP；Stage 3 批次確認後解壓清整 TXT；無強制 `TrainingManifest` 或逐篇審核；維持既有掃描器（主系統接受 labelled TXT、AI2、SQL3）；不復活過期大小寫變體。
   **Pending acceptance gaps / ADAE-006**：Six original V14 ZIPs on exact #68: 6855/6855 parser accepted; 5618 bodies reused offline, unchanged inputs, zero network, byte audit PASS. Final #71 exact-head native replay PASS; historical Stage2/3 coverage PASS 1065/1021, same-task source not confirmed. Actual V15 Stage3 triple remains pending. See evidence.md. Tier 3 GUI 正式執行 PR #36 已合併 `ebfece9`，最新 HEAD `74e5c64` Hosted CI（Ubuntu 337 passed，Windows 336 passed + 1 skipped）、正式 Codex Code Review 與 main CI 通過；兩個舊 P2 threads 已依實際修正／測試證據結清。可取得的紀錄尚未確認明確人工合併核准，不能據此認定 ADR-0005 Accepted 或授權正式資料寫入；既有 PR #1 已合併 `0fc43635`、main CI PASS；歷史真實完整 ZIP 自動化重播及可移植斷電耐久性仍未完整驗收。ATEI-004 producer GUI #47 與主系統 consumer BL-002 #422 已交付；真實已提交版本、Windows 私人 WorkPool 及模型驗收仍待完成。

## Open Handoffs
See `.ai/handoff.md`.

## Archive Index

- 詳細索引見 `.ai/archive/README.md`。
- 一般任務不讀 archive，除非 Current Focus／Recent Outcomes 明確引用或使用者要求追溯。

## 記錄準則

值得記錄：

- 任務的可觀察結果與重要範圍。
- 實際通過的驗證，或具體未驗證原因。
- 後續修改會用到的相容性、不變條件或教訓。
- 尚未完成但已存在的交接。

不要記錄：

- 完整命令輸出、聊天逐字稿與每一步操作。
- 可直接從 Git diff 得知的瑣碎檔名清單。
- 已失效的猜測、一次性 typo、無後續價值的失敗命令。
- 尚未接受的改善靈感。
- 秘密、個資、真實連線資料或敏感 payload。

## 濃縮規則

符合任一條件時濃縮：超過 10 筆 Recent Outcomes、約 200 行、24 KB，或內容出現明顯重複／失效。

1. 在 `.ai/status.md` 更新 Current Focus 為目前仍有效的摘要；本檔只保留指向 status 的入口。
2. 近期 5～10 筆留在 active memory。
3. 將仍有追溯價值的較舊條目移到 `.ai/archive/memory-YYYY-MM.md`；不要複製整份 active memory。
4. 更新 `.ai/archive/README.md`。
5. 可由 Git 歷史充分回答且沒有持久價值的細節直接移除。
