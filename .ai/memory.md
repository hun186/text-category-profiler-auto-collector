# Project Memory

> 類型：Recent durable context。不是聊天紀錄或完整 changelog；只保存能讓後續任務少走彎路的近期成果。

## Current Focus
See `.ai/status.md`.

## Recent Outcomes

依 .ai/CORE.md，每次專案任務開始固定載入本節，不因當前任務表面相關性而跳過。

1. **ATEI-003 Coordinated full-task commit & multi-phase crash recovery (#23 merged `a62bc9e`, HEAD `cc2cb08`, 263 tests/OS, formal zero findings)**：以單一 `PairWriterLease` 與 `.atei-task-state.json` 協調日誌整合 `TAXONOMY_AND_ARCHIVE` 與 `ARCHIVE_ONLY` 交易，分離唯讀批次預覽（`TaskCommitPreviewId`）與人工確認；經 Codex P2 補強 `StagingWorkDev`/`StagingWorkIno` 綁定與先刪 `payload` 再刪 marker，通過 5 個階段邊界與 `marker.unlink()`→`rmdir()` 子程序 `os._exit` 中斷重試測試（絕不刪除已發布歸檔）。
2. **ATEI-003 Isolated same-FS archive publication (#22 merged `9cb62f7`, HEAD `a65b216`, 249 tests/OS, formal zero findings)**：獨立暫存於所有宣告之訓練掃描根／repo／歸檔根之外並強制同檔案系統（`st_dev`），以核心原子不覆蓋目錄更名（Linux `renameat2 RENAME_NOREPLACE`／macOS `renamex_np RENAME_EXCL`／Windows `MoveFileW`，不支援即 fail closed）發布任務目錄。經兩輪 Codex P2 審查補強：消除 POSIX `os.rename` 對空目錄之 TOCTOU 覆蓋風險，並以 `.atei-pub-stage.json` 標記（綁定 `StagingToken`、`StagingRoot`、完整目標路徑欄位與 `ManifestSha256`）防護偽造清除與 descriptor 篡改。
3. **ATEI-003 Internal pair-only forward commit orchestrator (#21 merged `9042e51`, HEAD `14fb411`, 235 tests/OS, formal zero findings)**：分離嚴格唯讀預覽（`CommitPreviewId`）與綁定狀態／版本／`MaterializationId`／`TaskPreviewId` 之明確人工確認；先驗證備份候選雙表、寫入 pending journal，再僅替換變更之 CSV 並於驗證後 resolve `COMMITTED`；`NoChanges` 交由歸檔專用流程。通過子程序 `os._exit` 中斷後無縫交由 `paired_rollback_recovery` 回滾與重新提交測試。
4. **ATEI-003 Conservative pair-only rollback recovery (#18 merged `5be9cbd`, HEAD `b7a8aac`, 220 tests PASS, formal zero findings)**：內部復原引擎僅回滾至既有已提交雙表（不升格未提交候選）；經 P1 審查修正後強制分離唯讀復原預覽（`RecoveryPreviewId` 綁定實測檔案雜湊／缺檔狀態）與明確人工確認，未確認或中斷後之過期確認一律阻擋寫入。
5. **ATEI-003 Pair transaction journal & local writer lock (#17 merged `70cbe84`, 207/OS; #16 merged `b86fb41`, 192/OS, formal zero findings)**：於 canonical baseline 目錄維護持久 `.atei-pair-writer.lock`（POSIX `flock` / Windows byte-range lock，不 unlink/truncate）與原子替換 `.atei-pair-state.json`（checksum + `StateId` CAS + 獨立單調遞增 `Revision` 防範 ABA 重用）。
6. **ATEI-003 Pure additive candidate materialization (#15 merged `1d55b94`, 179 tests/OS) & Content-addressed paired backup v1 (#14 merged `91b3ccb`, 167 tests/OS)**：以共用純位元組解析器重算完整報告、保留原始位元組前綴並通過 replay no-op 驗證；雙表原始位元組以 STORED ZIP 透過原子 no-clobber hardlink 存於隔離備份根目錄（預設保留 10 版僅提示、成功交易前不刪除）。
7. **ATEI-002 Isolated temporary staging & Windows path-alias lesson (#13 merged `3cdc0cc`, 155 tests/OS, formal zero findings)**：context-managed 暫存排除所有宣告之訓練掃描根／repo／歸檔根。教訓：Windows lexical vs resolved 路徑差異會改變 `PathPreviewId`，預覽與快照須保留使用者選取的絕對路徑拼法，讀取時另行解析實際檔案。
8. **ATEI-001/002/005 Read-only foundation & Windows GUI (#2–#12 merged, all formal clean)**：完成唯讀候選審核移植（`#2`）、ZIP 盤點與 raw stream/CRC payload 驗證（`#3`–`#5`）、統一預覽 `task_review`（`#6`）、配對證據與清校覆蓋率（`#8`–`#9`, `#11`）、歸檔路徑預覽與 Windows 唯讀 GUI（`#7`, `#10`, `#12`）。主系統 `#386` 已合併，上游來源清理待 parity/caller audit。
9. **User-confirmed three-stage archive policy (2026-12-02)**：Stage 1 排除整個連結容器與 `#T#[label]` 連結子樹；Stage 2 原樣保留原始 ZIP；Stage 3 批次確認後解壓清整 TXT；無強制 `TrainingManifest` 或逐篇審核；維持既有掃描器（主系統接受 labelled TXT、AI2、SQL3）；不復活過期大小寫變體。
10. **Pending acceptance gaps**：歷史真實完整 ZIP 重播測試、本機 Windows 使用者實機 GUI 驗收、可移植斷電耐久性驗證，以及 ATEI-003 備份保留裁剪與顯式人工確認 GUI/CLI 整合閘門仍待完成。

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
