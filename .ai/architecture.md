# Architecture

> 類型：Current state。描述目前有效的系統模型；不要追加按日期排列的改動紀錄。

## 系統邊界

- 系統負責：AI 代理人式資料擴增（Auto-Collector / ATEI），包含三階段任務 ZIP 盤點與 payload 驗證、雙表（TopicTree / ClassTable）唯讀增量預覽與候選合成、清校覆蓋率與任務配對證據、歸檔目標路徑預覽、隔離暫存、內容定址雙表備份、本機合作式寫入鎖與唯讀桌面預覽 GUI。
- 系統不負責：模型訓練、推論與正式分類使用（屬於 `hun186/text-category-profiler`）；現階段亦不含正式資料發布寫入、跨 repo 自動同步或分支合併實作。
- 上游：人工與 ChatGPT 產出之三階段任務 ZIP、既有的 `ChatGPT提問模板/` 基準雙表與爬文工具輸出。
- 下游：`ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/` 歸檔語料（未來經明確批次確認發布）與 `hun186/text-category-profiler`（未來透過 opt-in 不可變版本交換讀取）。

## 高階元件

| 元件／模組 | 責任 | 輸入 | 輸出 | 主要位置 |
| --- | --- | --- | --- | --- |
| 唯讀候選審核引擎（移植） | 候選分類規則／證據／語意（opt-in Ollama）唯讀審核 | 候選 CSV、基準雙表 | 審核診斷 JSON | `TextClassificationDatasetOptimization/taxonomy_review/class_table_ai_proposals.py`, `class_table_metadata.py`, `article_*_review.py` |
| 三階段 ZIP 盤點與驗證 | 角色檢查、成員路徑／大小與 STORED/DEFLATED raw stream/CRC 驗證 | Stage 1/2/3 ZIP | 盤點／驗證報告與內存候選 CSV bytes | `TextClassificationDatasetOptimization/taxonomy_review/task_zip_plan.py` |
| 雙表增量預覽 | 嚴格 CSV 解析、圖與中繼資料衝突偵測 | 基準雙表 + 候選 CSV | 差異計畫報告與 `PlanId` | `TextClassificationDatasetOptimization/taxonomy_review/paired_delta_plan.py` |
| 任務配對與清校覆蓋率 | 跨 Stage 2/3 爬文報告雜湊比對、清校紀錄與文章盤點對照 | 已驗證 ZIP 報告成員與文章清冊 | 配對提示與覆蓋率診斷 | `TextClassificationDatasetOptimization/taxonomy_review/task_pairing.py`, `cleaning_record_coverage.py` |
| 統一唯讀入口與歸檔路徑預覽 | 串接 ZIP 驗證、雙表差異、配對、清校覆蓋與安全目標路徑預覽 | 三階段 ZIP、基準雙表、可選目標參數 | `TaskPreviewId` 報告與 `PathPreviewId` | `TextClassificationDatasetOptimization/taxonomy_review/task_review.py`, `archive_path_preview.py` |
| 桌面 GUI、分類拓撲可視化與受保護正式執行橋接 | Windows 雙擊啟動之 High-DPI 多執行緒桌面介面：保留完全唯讀「執行唯讀審核預覽」、可選取／複製分頁、互動式 DAG 拓撲與零落盤 `127.0.0.1` 記憶體快取瀏覽器檢閱、對齊表格／HTML KPI 報表；並提供經兩階段勾選確認之「正式執行入庫…」與「交易診斷／復原」 | 檔案選擇器、歸檔根目錄、隔離執行期目錄（`backups/`、`staging/`、`kpi_ledger/`）與明確人工確認 | 分頁摘要／JSON／歸檔預覽、DAG 拓撲、KPI 報表，以及經確認之受保護雙表備份／更新與三階段歸檔原子發布 | `TextClassificationDatasetOptimization/taxonomy_review/task_gui.py`, `gui_execution_service.py`, `taxonomy_topology_view.py`, `kpi_report.py`, `Start_ATEI_GUI.bat` |
| KPI 歷史掃描與附加式帳本 | 唯讀掃描 `ChatGPT提供/` 與基準雙表產出月份／領域／逐次任務與累積總數 KPI 報表（`ttk.Treeview`／HTML／Markdown／Excel UTF-8-SIG CSV），並提供隔離目錄之附加式 SHA-256 校驗 KPI 帳本與不重複合併 | `ChatGPT提供/`、基準雙表、可選隔離 `atei-kpi-history.json` | KPI 結構化 JSON／HTML／Markdown／Excel CSV 與隔離帳本 | `TextClassificationDatasetOptimization/taxonomy_review/kpi_report.py` |
| 隔離暫存與同檔案系統歸檔發布（開發內部） | context-managed 獨立暫存、快照重驗、三階段萃取與核心原子不覆蓋目錄發布 | 三階段 ZIP、雜湊、宣告之訓練掃描根目錄與確認 | 暫存目錄、`.atei-pub-stage.json` 標記與經驗證之任務歸檔目錄 | `TextClassificationDatasetOptimization/taxonomy_review/archive_staging.py`, `archive_publication.py` |
| 雙表交易、提交、回滾、備份保留、唯讀診斷與完整任務協調（ATEI-003 內部元件） | 內容定址雙表備份 ZIP、純加法候選雙表合成、本機 OS 獨占寫入鎖、雙表／任務交易日誌與獨占備份擁有權、前向提交、保守回滾、跨階段當機復原、唯讀備份盤點、持久保留／確認裁剪與統一唯讀健康診斷 CLI | 經驗證基準雙表、三階段 ZIP 預覽與明確人工確認 | 不可變 `PairVersion`、備份包、鎖租約、`.atei-pair-state.json`／`.atei-task-state.json`／`.atei-backup-retention.json`／`.atei-backup-owner.json` 診斷與受確認協調提交／復原／裁剪 | `TextClassificationDatasetOptimization/taxonomy_review/paired_version_store.py`, `paired_candidate_materialization.py`, `paired_writer_lock.py`, `paired_transaction_journal.py`, `paired_rollback_recovery.py`, `paired_commit_orchestrator.py`, `task_commit_coordinator.py`, `paired_backup_inventory.py`, `paired_backup_retention.py`, `transaction_diagnostics.py` |
| 不可變雙表快照交換（ATEI-004 產出端） | 唯讀解析已提交雙表（或顯式 opt-in 未初始化相容回退）、隔離原子不覆蓋匯出與消費端唯讀驗證 CLI | canonical 基準目錄或匯出快照目錄 | `snapshot-manifest.json`（`SnapshotId`、`FrozenPerRun=True`）與經驗證 `PairVersion` | `TextClassificationDatasetOptimization/taxonomy_review/paired_snapshot_exchange.py` |
| 多任務三方合併唯讀預覽（ATEI-006） | 以單一不可變共同基準執行 2..N 任務三方合併衝突／循環／大小寫／不對稱偵測與序列提交位元組等價驗證（無靜默合併或寫入） | 共同基準 `PairVersion` 與多任務候選 CSV bytes | `MergePreviewId` 報告、明確揭露之共用新增與（無衝突時）記憶體候選 `PairVersion` | `TextClassificationDatasetOptimization/taxonomy_review/paired_three_way_merge.py` |

## 主要資料流

1. 使用者透過 CLI（`task_review`）或 Windows GUI（`Start_ATEI_GUI.bat`）選定 Stage 1/2/3 ZIP 與（預設）提詞基準雙表。
2. `task_zip_plan` 在記憶體串流驗證三階段 ZIP 結構、成員路徑與 STORED/DEFLATED payload（不解壓至磁碟），擷取候選 CSV 與非文章報告位元組。
3. `paired_delta_plan` 以精確位元組計算雙表增量與圖標籤衝突；`task_pairing` 與 `cleaning_record_coverage` 產出既有報告配對與清校覆蓋診斷。
4. 可選由 `archive_path_preview` 驗證 `ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/` 目標路徑與命名規則（不建目錄）。
5. 未來交易層（ATEI-003 開發中）：於 `paired_writer_lock` 持鎖下重驗雜湊 -> `paired_version_store` 備份原始雙表 -> `paired_candidate_materialization` 合成候選並重驗 -> durable journal / atomic committed manifest / crash recovery -> 明確人工批次確認後始可正式發布。

## 依賴方向與模組邊界

- 本專案不於執行期 import `hun186/text-category-profiler`；`taxonomy_review` 為獨立套件。
- 唯讀預覽層（GUI / CLI）不得直接寫入基準雙表、`ChatGPT提供/` 或訓練掃描根目錄。
- 隔離暫存與備份儲存必須位於所有呼叫端宣告之訓練掃描根目錄、repo 與歸檔根目錄之外。

## 核心資料模型與狀態

| 名稱 | 意義 | 擁有者 | 儲存／生命週期 | 權威定義 |
| --- | --- | --- | --- | --- |
| `2-1.TopicTree_old.csv` | 分類圖權威基準表（`#母類別,子類別,日期,關係,備註`） | Auto-Collector（現階段唯讀） | Git 追蹤 CSV | `TextClassificationDatasetOptimization/ChatGPT提問模板/2-1.TopicTree_old.csv` |
| `2-2.ClassTable_old.csv` | 分類中繼資料基準表（`ClassLabel,CT,Explanation,Notes`；可選覆蓋） | Auto-Collector（現階段唯讀） | Git 追蹤 CSV | `TextClassificationDatasetOptimization/ChatGPT提問模板/2-2.ClassTable_old.csv` |
| `PairVersion` | 綁定雙表原始位元組與角色順序 SHA256 之不可變版本物件 | `paired_version_store` | 記憶體／隔離備份 STORED ZIP | `taxonomy_review/paired_version_store.py` |
| `TaskPreviewId` / `PlanId` / `PathPreviewId` / `MaterializationId` | 預覽結果雜湊指紋（非授權或已提交證明） | `taxonomy_review` | 預覽報告 JSON | `.ai/contracts.md` |

## 不變條件

- 兩張提詞基準表必須成對一致管理，現階段僅允許唯讀；不得隱式覆蓋、刪除或改寫歷史。
- `TopicTree` 為圖結構權威，`ClassTable` 中繼資料為可選，不強制兩表節點集合相等。
- Stage 1 連結子樹與 Stage 2 原始 ZIP 絕不可解壓進入訓練語料庫；不強制 `TrainingManifest` 或逐篇審核。
- 所有預覽 ID 均不構成寫入授權、任務身分證明或語意正確性證明。

## 錯誤、重試與回復邊界

- 失敗如何傳遞：任何衝突、不支援壓縮／旗標、雜湊變動、不安全路徑或硬連結不支援皆 fail closed，不靜默降級或自動修正。
- 重試責任：由呼叫端重新驗證輸入；`paired_writer_lock` 支援預設 fail-fast 或 0–60 秒有界等待。
- idempotency／去重：`paired_version_store` 同內容重播具冪等性（atomic no-replace hardlink），既有檔案損毀則 fail closed。
- rollback／補償：隔離暫存於 context exit 清理；正式交易之 journal、committed pointer 與 crash recovery 屬於 ATEI-003 待實作／進行中項目。

## 安全與信任邊界

- 身分與權限：無外部服務認證需求；所有正式寫入與跨 repo 清除需獨立人工確認與驗收。
- 敏感資料：私人文章、憑證與本機資料不得提交 Git 或寫入報告／記憶。
- 外部輸入驗證：ZIP 成員路徑穿越、Windows 保留名稱、大小寫衝突、symlink／reparse point、解壓位元組上限與實際 CRC 均在讀取時檢查。
- 高風險操作：基準表更新、歸檔發布、歷史備份裁剪、PR 合併與框架遷移皆屬高風險閘門控制項目。

## 效能與營運邊界

- 主要規模假設：單機本機檔案系統與合作式多程序（Windows / Linux），不假設分散式檔案系統鎖。
- 可能的瓶頸：大型 ZIP 串流解壓驗證受有界位元組／列數上限保護；GUI 於背景執行緒執行以免阻塞 Tk 主執行緒。
- 可觀測性：結構化 JSON 診斷報告、GUI 錯誤顯示與 `unittest` 回歸測試。
- 已知部署限制：無伺服器部署；Windows 使用者本機實機 GUI 驗收與歷史完整 ZIP 重播仍待補完。

## 架構導覽

| 想修改的能力 | 優先查看 | 相關測試／契約 |
| --- | --- | --- |
| ZIP 驗證與任務預覽 | `taxonomy_review/task_zip_plan.py`, `task_review.py` | `tests/test_task_zip_*.py`, `tests/test_task_review.py`, `.ai/contracts.md` |
| 雙表增量、備份、合成與鎖 | `taxonomy_review/paired_*.py` | `tests/test_paired_*.py`, `.ai/contracts.md` |
| 隔離暫存與歸檔路徑 | `taxonomy_review/archive_path_preview.py`, `archive_staging.py` | `tests/test_archive_*.py`, `.ai/contracts.md` |
| Windows 唯讀 GUI | `taxonomy_review/task_gui.py`, `Start_ATEI_GUI.bat` | `tests/test_task_gui.py`, `.ai/workflows.md` |

## 維護規則

- 模組責任、資料流、依賴方向、信任邊界或不變條件改變時原地更新。
- 不在本檔保存「某日新增某檔」的工作紀錄；結果放 `.ai/memory.md`，原因與取捨放 `.ai/decisions.md`。
- 若現況與舊決策不同，先確認是實作偏離還是決策被取代，再同步兩者。
