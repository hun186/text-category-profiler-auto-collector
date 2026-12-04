# Project Memory

> 類型：Recent durable context。不是聊天紀錄或完整 changelog；只保存能讓後續任務少走彎路的近期成果。

## Current Focus
See `.ai/status.md`.

## Recent Outcomes

依 .ai/CORE.md，每次專案任務開始固定載入本節，不因當前任務表面相關性而跳過。

1. **ATEI-005 GUI selectable/copyable tabs & interactive DAG topology popup (#32 merged `21de570`, HEAD `ca15c22`, 318 tests/OS, formal zero findings)**：新增 `taxonomy_topology_view.py` 並串接 `task_gui.py`，所有分頁文字改為可拖曳選取、`Ctrl+C`/`Ctrl+Insert`/`Ctrl+A`／右鍵複製且維持嚴格唯讀，新增互動式 DAG 分類拓撲視窗（經 Codex P2 修正 `tag_bind` 移出 `draw()` 避免重繪回呼累積）與離線 HTML 匯出。
2. **ATEI-006 Multi-task three-way merge preview (#31 merged `1598b09`, 309/OS, formal zero findings) & ATEI-004 Immutable paired snapshot exchange (#30 merged `bb82f21`, 303/OS, formal zero findings)**：完成純記憶體 2..32 任務三方合併衝突／循環／順序無關關係比對與序列提交位元組等價驗證；以及唯讀快照解析、隔離原子匯出與跨 OS 驗證。
3. **ATEI-002 Per-member archive destination path verification (#29 merged `7d76a4d`, HEAD `5957b8a`, 297 tests/OS, formal zero findings)**：新增唯讀 `archive_path_preview.verify_member_destinations` 並串接唯讀 GUI；逐檔驗證 Stage 1 排除連結子樹後與 Stage 3 解壓成員完整路徑、保留裝置名、大小寫／檔名目錄碰撞與長路徑警告。
4. **ATEI-003 Coordinator retention sync (#28 `b273d2d`, 294/OS), Read-only diagnostics CLI (#27 `e9dde50`, 291/OS) & Durable backup retention (#26 `51f2cff`, 285/OS; #24 `59da067`, 274/OS, all formal zero findings)**：完成獨占備份擁有權 `.atei-backup-owner.json`、保留帳本與確認裁剪、不帶 `O_CREAT` 唯讀診斷 CLI（已實測於真實 `ChatGPT提問模板/` 零寫入）及提交／復原後非破壞式保留帳本同步。
5. **Framework multi-tier independent review policy (#25 `eb520fd`, `ADR-0004`, formal zero findings)**：選擇性導入 `hun186/ai-project-md-template@9569bb7` 三級獨立審查規則（Tier 1 Codex 優先、Tier 2 僅低風險配額耗盡備援並建議 Codex GitHub Bot、Tier 3 高風險不降級）。
6. **ATEI-003 Core transaction engines (#14–#18, #21–#23 merged, all formal clean)**：完成內容定址備份、純加法合成、本機 OS 鎖、雙表／任務交易日誌、保守回滾、前向提交、隔離同 FS 核心原子不覆蓋歸檔發布與跨階段子程序 `os._exit` 當機復原。
7. **ATEI-002 Isolated temporary staging & Windows path-alias lesson (#13 merged `3cdc0cc`, 155/OS, formal zero findings)**：context-managed 暫存排除所有宣告之訓練掃描根／repo／歸檔根。教訓：Windows lexical vs resolved 路徑差異會改變 `PathPreviewId`，預覽與快照須保留使用者選取的絕對路徑拼法，讀取時另行解析實際檔案。
8. **ATEI-001/002/005 Read-only foundation & Windows GUI (#2–#12 merged, all formal clean)**：完成唯讀候選審核移植（`#2`）、ZIP 盤點與 raw stream/CRC payload 驗證（`#3`–`#5`）、統一預覽 `task_review`（`#6`）、配對證據與清校覆蓋率（`#8`–`#9`, `#11`）、歸檔路徑預覽與 Windows 唯讀 GUI（`#7`, `#10`, `#12`）。使用者已於 Windows 實測 `Start_ATEI_GUI.bat`（真實多母類別 DAG 任務），並提出分頁文字可複製、圖形拓撲可視化與 KPI 歷史統計報表需求。
9. **User-confirmed three-stage archive policy (2026-12-02)**：Stage 1 排除整個連結容器與 `#T#[label]` 連結子樹；Stage 2 原樣保留原始 ZIP；Stage 3 批次確認後解壓清整 TXT；無強制 `TrainingManifest` 或逐篇審核；維持既有掃描器（主系統接受 labelled TXT、AI2、SQL3）；不復活過期大小寫變體。
10. **Pending acceptance gaps**：歷史真實完整 ZIP 自動化重播、可移植斷電耐久性驗證，以及正式資料寫入／GUI 執行整合閘門與跨 repo `ATEI-001`/`ATEI-004` 消費端整合（須另行人工驗收）仍待完成。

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
