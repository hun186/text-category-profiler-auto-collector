# Known Issues

> 類型：Verified open problems。只保存已證實、尚未解決，而且可能影響後續開發或使用的問題。

## Open Issues

| ID | 嚴重度 | 問題 | 影響範圍 | Workaround | 證據 | 狀態 |
| --- | --- | --- | --- | --- | --- | --- |
| KI-001 | Medium | 三組真實歷史三階段 ZIP 已完成正式引擎唯讀重播；歷史 P1/P2 片段格式相容性修正待 CI／Review／合併，使用者 Windows 實機 GUI 驗收仍未完成 | `taxonomy_review/`、Windows GUI | 3 組歷史原始任務＋原始雙表的 Linux 沙箱重播證據已取得；Windows GUI 仍僅 Hosted smoke 與既有預覽驗證 | `.ai/memory.md`, `.ai/workflows.md` | Open |
| KI-002 | Low | `hun186/text-category-profiler` 上游重複之唯讀審核原始檔尚未清理 | 跨 repo 維護（`ATEI-001`） | 兩邊無執行期交叉 import；維持現狀直到完成 parity/caller audit | `.ai/backlog.md`, `.ai/contracts.md` | Open |

## Issue Details

### KI-001：真實歷史 ZIP 重播與本機 Windows GUI 實機驗收待補
- **首次確認**：2026-12-02（`#7`–`#15` 交付紀錄）
- **影響**：Hosted Windows CI smoke test 僅驗證 Tk root 建立與銷毀，尚未涵蓋使用者本機正式入庫／復原端對端操作。PR #38 後已有 3 組歷史原始 ZIP＋原始雙表正式唯讀重播；P1/P2 相容性修正候選三組均零衝突、零覆蓋率問題，待 Hosted CI／Review／Merge；詳見 evidence.md。
- **相關 Backlog**：`ATEI-002`、`ATEI-005`
- **狀態**：Open

### KI-002：上游主 repo 重複審核模組清理待驗收
- **首次確認**：2026-12-02（`#2` 合併後）
- **影響**：上游 `hun186/text-category-profiler` 尚保留被移植之原始檔案，跨 repo 清除須另行驗收。
- **相關 Backlog**：`ATEI-001`
- **狀態**：Open

## Recently Resolved

| ID | 解決摘要 | 驗證 | 日期 | 相關變更／決策 |
| --- | --- | --- | --- | --- |
| KI-003 | Windows 下 lexical 與 resolved 來源路徑不一致導致 `PathPreviewId` 變動（#13 初版 2 failures / 3 errors）；改為預覽與快照保留選取的絕對路徑拼法，讀取時另行解析不同實際檔案 | 補 alias 回歸測試，Ubuntu/Windows 各 155 tests PASS | 2026-12-02 | PR #13 (`3cdc0cc`) |
| KI-004 | `ZipExtFile` 可能依宣告大小截斷實際解碼輸出（#5 Review P2）；改為獨立驗證完整 STORED/DEFLATED raw stream 與實際 CRC | Ubuntu/Windows 各 93 tests PASS，formal zero findings | 2026-12-02 | PR #5 (`e966033d`) |
| KI-005 | Journal 重複 abort/retry 可能引發 ABA 過期 `StateId`/`TransactionId` 重用（#17 Review P2）；改由獨立單調遞增 `Revision` 綁定所有轉換與 `TransactionId` | 補 3 項回歸測試，Ubuntu/Windows 各 207 tests PASS，formal zero findings | 2026-12-03 | PR #17 (`70cbe84`) |
| KI-006 | 復原 API 僅依賴 archive-status 斷言不足以作為覆寫授權（#18 Review P1）；分離唯讀復原預覽（`RecoveryPreviewId`）與綁定實測狀態之明確人工確認 | 補 2 項未確認／過期確認回歸測試，220 tests PASS，formal zero findings | 2026-12-03 | PR #18 (`5be9cbd`) |

## 維護規則

- 解決後保留近期摘要與驗證，不讓同一問題被重複診斷。
- Recently Resolved 超過約 20 筆時，將較舊條目移到 `.ai/archive/known-issues-YYYY.md` 並更新索引。
- Workaround 不得掩蓋真實失敗或降低安全邊界而未說明風險。
