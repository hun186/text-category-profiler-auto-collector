# Technical Decisions

> 類型：Durable rationale。只記錄存在實質取捨、會約束後續維護的決策；一般程式修改放 `memory.md` 即可。

## Active Decision Index

| ID | 決策 | 狀態 | 日期 | 影響範圍 | 被取代／取代者 |
| --- | --- | --- | --- | --- | --- |
| ADR-0001 | 三階段任務歸檔規則與免強制 TrainingManifest／逐篇審核 | Accepted | 2026-12-02 | `taxonomy_review/`, `ChatGPT提供/`, 主系統相容性 | — |
| ADR-0002 | 成對提詞基準表現階段唯讀，更新須具備完整交易前置條件 | Accepted | 2026-12-02 | `ChatGPT提問模板/`, `taxonomy_review/paired_*.py` | — |
| ADR-0003 | 唯讀審核引擎獨立移植，禁止執行期跨 repo import | Accepted | 2026-12-02 | `taxonomy_review/`, `hun186/text-category-profiler` | — |

## Decision Records

### ADR-0001：三階段任務歸檔規則與免強制 TrainingManifest／逐篇審核
- **狀態**：Accepted（使用者於 2026-12-02 確認）
- **背景**：需將三階段任務 ZIP 安全歸檔至既有 `ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/`，同時維持主系統 `DatasetConverter` 既有掃描器相容性。
- **決策**：Stage 1 僅解壓報告／CSV 並排除整個 `文本元素據連結檔案` 與 `#T#[label]` 連結子樹；Stage 2 保留原始 ZIP 位元組加 `2.` 前綴不解壓；Stage 3 經批次確認後解壓清整 TXT 與報告。不強制 `TrainingManifest` 或逐篇審核；`TaskManifest` 僅為可選來源追溯。
- **後果**：與既有手動歸檔與主系統 label-directory 掃描（labelled TXT、AI2、SQL3）相容；未來 GUI 僅採批次 Yes/No 確認。

### ADR-0002：成對提詞基準表現階段唯讀，更新須具備完整交易前置條件
- **狀態**：Accepted
- **背景**：`2-1.TopicTree_old.csv` 與 `2-2.ClassTable_old.csv` 為成對關鍵資產，直接覆蓋或部分寫入將破壞分類圖與中繼資料一致性。
- **決策**：現階段僅允許唯讀；AI 結果、Notes 或候選審核不構成修改授權。任何更新實作必須先具備雙表版本、經驗證之原始位元組備份（預設保留 10 版，成功 commit 前不裁剪）、合作式寫入鎖、日誌、原子化提交與當機復原，以及明確人工確認。
- **後果**：交易層（ATEI-003）完成並通過崩潰注入／還原測試前，GUI 與 CLI 均不啟用正式寫入。

### ADR-0003：唯讀審核引擎獨立移植，禁止執行期跨 repo import
- **狀態**：Accepted
- **背景**：需在本專案獨立演化 AI 審核與資料擴增工具，同時維持主分類系統獨立性。
- **決策**：自 `hun186/text-category-profiler@bdce564fc9d633923edef8c6c0f73a06a86441ae` 移植唯讀審核模組至 `taxonomy_review`，不於執行期 import 主 repo；後續改以 opt-in 不可變雙表版本交換。
- **後果**：兩專案可獨立執行 CI；上游重複來源清理須另經 parity/caller audit 驗收。

## 維護規則

- 狀態使用 `Proposed`、`Accepted`、`Superseded`、`Rejected` 或 `Deprecated`。
- 只有 `Accepted` 決策可視為目前設計約束；仍需與實際程式碼交叉查證。
- 大量舊的 Superseded／Rejected 紀錄可移到 `.ai/archive/decisions-YYYY.md`，但 Active Decision Index 應保留必要替代鏈。
- 不記錄秘密、內部帳密或可識別個人的審批資訊。
