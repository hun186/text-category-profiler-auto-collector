# Workflows

## 單元測試與 CI
- 工作目錄：`TextClassificationDatasetOptimization`
- 單元測試命令：
  ```bash
  python -m unittest discover -s tests -v
  ```
- Hosted CI（`.github/workflows/atei-readonly-review.yml`）：於 `ubuntu-latest` 與 `windows-latest` 使用 Python 3.11 執行單元測試、Windows 執行 `Start_ATEI_GUI.bat --smoke-test`，最後執行 `git diff --exit-code`。
- 測試不依賴外部服務。真實模型、歷史完整 ZIP 重播與本機 Windows 使用者實機驗收尚未建立。

## 唯讀 CLI 入口（於 `TextClassificationDatasetOptimization` 執行）
- **三階段 ZIP 盤點**：
  ```bash
  python -m taxonomy_review.task_zip_plan --stage1 PATH --stage2 PATH --stage3 PATH
  ```
  明確輸入、不解壓、不發布；輸出盤點 JSON（非完整性或批准證明）。
- **三階段 ZIP Payload 驗證（ATEI-002）**：
  ```bash
  python -m taxonomy_review.task_zip_plan --stage1 PATH --stage2 PATH --stage3 PATH --verify-payload
  ```
  唯讀串流驗證所有成員位元組與雜湊；不加 `--verify-payload` 時維持僅目錄盤點。
- **雙表增量預覽**：
  ```bash
  python -m taxonomy_review.paired_delta_plan --candidate-dir PATH
  ```
  可選同時傳入 `--base-tree` 與 `--base-class` 指定自訂基準雙表；JSON 狀態僅供參考，不寫入。
- **統一唯讀任務預覽**：
  ```bash
  python -m taxonomy_review.task_review --stage1 PATH --stage2 PATH --stage3 PATH
  ```
  可選自訂基準雙表；JSON 回報既有爬文紀錄配對證據（非已驗證任務身分）、清校覆蓋率與精確圖標籤衝突；不解壓、不寫入。
- **任務資料夾自動偵測 ZIP（唯讀）**：
  ```bash
  python -m taxonomy_review.task_discovery --dir PATH [--json]
  ```
  唯讀掃描指定資料夾內之三階段 ZIP、比對既有爬文紀錄雜湊／來源檔名／時間戳記並列出建議或候選組合；不解壓、不寫入、不猜測日期，亦不代表已驗證 payload 或任務身分。
- **現行基準分類表瀏覽與健康稽核（唯讀）**：
  ```bash
  python -m taxonomy_review.baseline_taxonomy_explorer [--base-tree PATH --base-class PATH] [--audit] [--search QUERY] [--filter MODE] [--node LABEL] [--subgraph LABEL] [--json]
  ```
  透過既有無 `O_CREAT` 寫入鎖唯讀擷取雙表，執行結構健康稽核（Tarjan SCC 循環、重複邊、大小寫碰撞、空白異常、缺漏／孤立條目）、關鍵字搜尋、節點譜系與局部拓撲佈局；不建鎖檔、不寫入。
- **歸檔語料健檢與基準標籤對齊稽核（唯讀）**：
  ```bash
  python -m taxonomy_review.archive_corpus_auditor [--archive-root PATH] [--base-tree PATH --base-class PATH] [--skip-encoding-check] [--json]
  ```
  唯讀掃描 `ChatGPT提供/` 多層嵌套任務資料夾（Stage 1/2/3 結構、連結子樹排除、編碼與異常），並與透過無 `O_CREAT` 鎖擷取之基準雙表核對標籤對齊；不輸出文章內文、不建鎖檔、不寫入。
- **候選分類審核（唯讀移植）**：
  ```bash
  python -m taxonomy_review.class_table_ai_proposals --candidates PATH --json
  ```
  可選 `--edges PATH`（僅在使用預設提詞 ClassTable 時預設指向提詞 TopicTree；自訂基準須明示圖路徑）。Ollama 維持明確 opt-in；evidence snapshot 模式可離線執行。

## 歷史任務唯讀重播（KI-001）
- 使用 `python -B -m taxonomy_review.historical_replay --stage1 PATH --stage2 PATH --stage3 PATH --base-tree PATH --base-class PATH`，五個輸入皆明示；如無當時基準，須將所用版本與歷史基準區分。
- 以正式 `preview_task` 引擎產生精簡、不含原文或候選列的回執；比較輸入前後及引擎的 SHA-256。退出碼 0 僅代表完成重播，衝突、配對及覆蓋率須分別判讀；不構成任何批准或正式資料寫入。
- 真實資料留在使用者本機／隔離沙箱；不放進 CI fixture 或 Git。合成 fixture 測試不替代真實 ZIP 重播。
  
## Windows 桌面 GUI
- 雙擊 `TextClassificationDatasetOptimization/Start_ATEI_GUI.bat`（cwd 固定為腳本所在目錄；需 Python 3.11+ 與 Tkinter，不自動安裝 pip 依賴）。
- 依序選取三個 ZIP（或點選「從資料夾自動偵測 ZIP…」唯讀掃描並載入候選組合；領域與主題提供既有歸檔目錄下拉清單且仍可手動輸入，任務日期 `YYYYMMDD` 維持不自動猜測）執行唯讀預覽；亦提供「瀏覽現行基準分類表…」與「歸檔語料健檢…」唯讀檢視及零落盤瀏覽器儀表板。
- CI smoke 測試旗標（建立並銷毀實際 Tk root、不開檔）：
  ```cmd
  Start_ATEI_GUI.bat --smoke-test
  ```

## ATEI-004 雙表快照交接
- 既有 GUI「匯出已提交雙表快照…」：選擇專案、訓練掃描、歸檔及執行期範圍之外的既有資料夾，明示所有額外訓練掃描根，確認版本及位置。僅匯出既有已提交雙表；不初始化、不入庫、不覆寫、不修改基準 CSV。保留顯示的 SnapshotDirectory、SnapshotId、VersionId，供主系統 `--TaxonomyLoadMode SmartMerge --AutoCollectorSnapshotDir PATH --AutoCollectorSnapshotId ID --AutoCollectorVersionId ID` 使用；預設 Local Only 不變。
- 唯讀查詢：`python -m taxonomy_review.paired_snapshot_exchange --baseline-dir PATH`；唯讀驗證：`python -m taxonomy_review.paired_snapshot_exchange --verify-snapshot PATH`。不得用未初始化 fallback 冒充正式已提交版本。實機驗收使用明確授權之私人 Windows 工作區，正式資料操作另行授權。

## PR 與合併閘門
- 所有 PR 須滿足：最新 HEAD CI（`.github/workflows/atei-readonly-review.yml`）通過、依 `.ai/DELIVERY.md` 多層次獨立審查規則完成審查（Tier 1 優先正式 Codex Review；外部配額耗盡／不可用時，僅一般低風險 PR 允許 Tier 2 備援：最新 HEAD 完整 Hosted CI + 獨立乾淨上下文對抗式子代理人審查，嚴禁偽裝並於回報建議可選強化如 Codex GitHub Bot；高風險 PR 不得降級）、必要核准通過，且不得繞過分支保護。
- 詳見 `.ai/DELIVERY.md` 與 `.ai/project.md` 專案專屬安全閘門；資料寫入與跨 repo 清除另行驗收。
- **PR 觀測摘要（`ADR-0009` / `AG-043`，Accepted — PR #89 `2fcfabd` 已生效）**：依 `.ai/decisions.md` `ADR-0009` 與 `.ai/FRAMEWORK_LOG.md`，本公開 repo 後續正常已授權且尚未合併之同專案 PR 內文底部附帶單行嚴格 ASCII 註解 `<!-- AARM-OBS:v1 version=<tag_or_sha> entry=<entry> review_tier=<T1|T2|T3> ai_conflicts=<n> drift_fixes=<n> rework_events=<n> -->`（公開可見、非私密；嚴禁自由文字、敏感資料或以 `0` 補缺；不得為觀測另開 PR／commit／留言或修改已合併 PR；本地 `.ai/logs/framework/` 維持 `UNSET`）。
