# Legacy ATEI PR Process Notes (Archived 2026-12-03)

> 非權威唯讀歷史歸檔。原存於舊框架 5 份階段性筆記（`atei-zip-payload.md`、`atei-cleaning-record-coverage.md`、`atei-integrated-coverage.md`、`atei-archive-path-preview.md`、`atei-gui-archive-preview.md`）；其中仍有效的技術契約均已完整整合至 `.ai/contracts.md` 與 `.ai/workflows.md`，本檔僅保留當時 PR 審查／合併過程之歷史備註供追溯。

- **PR #4 / #5 (`atei-zip-payload.md`)**：#4 merged `0bc033e`（81/81 per OS，經兩項 P2 修正後 formal zero findings）。#5 審查發現 1 項 P2（`ZipExtFile` 可能依宣告大小截斷解碼輸出），後續補齊獨立 STORED/DEFLATED raw stream 驗證並合併（`e966033d`）。
- **PR #7 / #8 / #9 (`atei-cleaning-record-coverage.md`)**：#7 merged `9e3cbc4`（104/104 per OS + BAT/Tk smoke）。PR #8 初次與重試 Codex review 曾因 usage-limit 訊息失敗（111/111 per OS），當時為避免相依分支衝突，#9 先僅新增檔案不改共享檔，並嚴守未過 formal review 不合併；其後 #9 (`55b551a`) 與 #8 (`4d1a6f4`) 均已通過正式審查並合併。
- **PR #10 (`atei-archive-path-preview.md`)**：原於 #9 合併（`55b551a`, 114/114）與 #8 更新期間以獨立唯讀引擎開發，避免與 #8 共享檔衝突；後已合併（`5c25471`, 132/132）。
- **PR #11 (`atei-integrated-coverage.md`)**：#8 (`4d1a6f4`, 121/OS) 與 #9 (`55b551a`, 114/OS) 合併後整合清校覆蓋率至 `task_review`（`TaskPreviewId` v3），已合併（`de1d32b`, 139/OS）。
- **PR #12 (`atei-gui-archive-preview.md`)**：#10 (`5c25471`) 與 #11 (`de1d32b`) 整合後於既有 GUI 揭露歸檔目標預覽，已合併（`affc578`, 144/OS + Windows BAT/Tk smoke）。
- **PR #17 (`memory.md` / `contracts.md`)**：初版 204/204 per OS，正式審查發現 P2 ABA 過期狀態重用問題；修正為獨立單調遞增 `Revision` 與 `TransactionId` 並補 3 項回歸測試後以 207/207 per OS、formal clean 合併（`70cbe84`）。
- **PR #18 (`atei-pair-rollback-recovery.md`)**：相依於 #17，初版 218 tests PASS，正式審查發現 P1（archive-status 斷言不足以作為覆寫授權）；分離唯讀復原預覽（`RecoveryPreviewId`）與明確人工確認並補 2 項回歸測試後，以 HEAD `b7a8aac`（220 tests PASS、formal clean）合併至 `main`（`5be9cbd`）。
