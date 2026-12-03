# Project Memory

> 類型：Recent durable context。不是聊天紀錄或完整 changelog；只保存能讓後續任務少走彎路的近期成果。

## Current Focus
See `.ai/status.md`.

## Recent Outcomes

依 .ai/CORE.md，每次專案任務開始固定載入本節，不因當前任務表面相關性而跳過。

1. **TEST ONLY — CGPT-PERSIST-001**：隔離分支合成驗收記憶；接續動作為重新讀取 Git 中的 checkpoint 並驗證 token `CGPT-20261203-DFCFD526-01`。不代表正式開發成果或核准；不得合併。
2. **ATEI-003 Conservative pair-only rollback recovery (#18 merged `5be9cbd`, HEAD `b7a8aac`, 220 tests PASS, formal zero findings)**：內部復原引擎僅回滾至既有已提交雙表（不升格未提交候選）；經 P1 審查修正後強制分離唯讀復原預覽（`RecoveryPreviewId` 綁定實測檔案雜湊／缺檔狀態）與明確人工確認（比對 `RecoveryPreviewId`、`StateId`、`TransactionId` 與決策），未確認或中斷後之過期確認一律阻擋寫入。通過子程序 `os._exit` 中斷後重試測試；僅限合成資料、無正式寫入或 GUI 套用。
3. **ATEI-003 Pair-only transaction journal & committed pointer (#17 merged `70cbe84`, 207 tests/OS, formal zero findings)**：於 canonical baseline 目錄維護單一原子替換 `.atei-pair-state.json`（Git 忽略），持鎖下以 checksum 與預期 `StateId` CAS 綁定已提交 `Generation`/`VersionId` 與 pending intent。經 P2 審查修正 ABA 重用問題，改由獨立單調遞增 `Revision` 綁定每次轉換（含 abort）與 `TransactionId`；僅診斷與更新中繼資料、不改正式 CSV。
4. **ATEI-003 Local cooperative writer lock (#16 merged `b86fb41`, HEAD `c2e0390`, 192 tests/OS, GUI smoke PASS, formal zero findings)**：在 canonical baseline 目錄建立單一持久 `.atei-pair-writer.lock`（POSIX `flock` / Windows byte-range lock，fail-fast 或 0–60s 等待，不 unlink/truncate，程序結束自動釋放）；持鎖下重驗雙表雜湊、拒絕跨目錄與 hardlink 基準檔，通過子程序競爭與強制終止測試。
5. **ATEI-003 Pure additive candidate materialization (#15 merged `1d55b94`, HEAD `71e97a7`, 179 tests/OS, GUI smoke PASS, formal zero findings)**：以共用純位元組解析器重算完整報告（舊 `PlanId` 未綁定 cleaned labels），任何衝突阻擋整體合成；保留原始位元組為前綴、僅附加新列並執行嚴格重解析與 replay no-op 驗證。`MaterializationId` 綁定 base/version/完整報告，不代表批准、無寫入或交易指標。
6. **ATEI-003 Content-addressed paired backup v1 (#14 merged `91b3ccb`, HEAD `6028b25`, 167 tests/OS, GUI smoke PASS, formal zero findings)**：將雙表原始位元組與 canonical `pair-version.json` 存成單一 STORED ZIP，重驗雙次讀取雜湊與歷史 CSV 結構不改寫，於隔離目錄內以原子 no-clobber hardlink 發布（不支援 hardlink 即 fail closed）；預設保留 10 版僅為提示值（成功交易前不刪除）。
7. **ATEI-002 Isolated temporary staging & Windows path-alias lesson (#13 merged `3cdc0cc`, HEAD `f8c3cd4`, 155 tests/OS, Windows GUI smoke PASS, formal zero findings)**：context-managed 暫存僅寫入獨立 scratch（排除所有呼叫端宣告之訓練掃描根目錄、repo 與歸檔根目錄）。教訓：Windows lexical vs resolved 路徑差異會改變 `PathPreviewId`，預覽與快照須保留使用者選取的絕對路徑拼法，讀取時另行解析實際檔案。
8. **ATEI-002/005 Read-only GUI, destination preview, coverage & pairing (#7–#12 merged, all formal clean)**：`#12`（`affc578`, 144/OS + Windows BAT/Tk smoke）於 GUI 加入可選 domain/topic/date（預設 `ChatGPT提供`，不猜測日期）；`#11`（`de1d32b`, 139/OS）清校覆蓋整合；`#10`（`5c25471`, 132/OS）歸檔路徑預覽；`#8`（`4d1a6f4`, 121/OS）配對證據；`#9`（`55b551a`, 114/OS）清校對照；`#7`（`9e3cbc4`, 104/OS）Windows GUI 與 `Start_ATEI_GUI.bat`。
9. **ATEI-001/002 Read-only foundation (#2–#6 merged)**：`#6`（`fefe3a0`, 100/OS）統一入口 `task_review`；`#5`（`e966033d`, 93/OS）ZIP payload 驗證；`#4`（`0bc033e`, 81/OS）雙表增量預覽；`#3` ZIP 盤點；`#2`（`931fcf9`, 61/OS）移植唯讀審核引擎。主系統 `#386`（`4f9ae0d`）已合併，上游來源清理待 parity/caller audit。
10. **User-confirmed three-stage archive policy (2026-12-02)**：Stage 1 排除整個連結容器與 `#T#[label]` 連結子樹；Stage 2 原樣保留原始 ZIP；Stage 3 批次確認後解壓清整 TXT；無強制 `TrainingManifest` 或逐篇審核；維持既有掃描器（主系統接受 labelled TXT、AI2、SQL3）；不復活過期大小寫變體。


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
