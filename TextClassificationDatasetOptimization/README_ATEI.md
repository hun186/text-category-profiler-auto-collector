# ATEI 智慧分類審核工具

在本目錄雙擊 `Start_ATEI_GUI.bat`。需已安裝 Python 3.11 或更新版本及 Tkinter；程式不自行安裝依賴。依序使用「瀏覽」選擇分類擴增 ZIP、本機爬文 ZIP、ChatGPT 清整 ZIP，不必事先解壓縮。

## 兩種模式

- **執行唯讀審核預覽**：預設採用同目錄 `ChatGPT提問模板` 內的成對基準表 `2-1.TopicTree_old.csv` / `2-2.ClassTable_old.csv`；顯示候選、衝突、配對及清校紀錄覆蓋率。不修改分類表、不解壓歸檔、不建立交易備份或鎖檔。歸檔預覽可選既有根目錄（預設 `ChatGPT提供`），輸入領域、主題與日期 YYYYMMDD；全部留空只審核。
- **正式執行入庫…**：PR #36 已合併 GUI 入口。此模式不是唯讀；必須填寫歸檔資訊、使用同磁碟區且與 repo、歸檔及訓練掃描根隔離的執行期目錄（預設 repo 同層 `ATEI_Runtime`），並通過既有交易閘門及人工勾選確認。首次安全初始化先備份原始雙表位元組並建立交易狀態，不改寫雙表；完成後需再次點選正式入庫及確認。請先確認正式執行的適用授權和本機驗收，不將預覽、AI 結果或這份說明視為核准。
- **匯出已提交雙表快照…**：不需要選取任務 ZIP；選擇既有隔離匯出根目錄，填寫所有其他訓練掃描根目錄（歸檔根自動保護），確認版本及目錄後才匯出。僅接受已提交、完整的雙表，不初始化、不入庫、不覆寫快照、不修改原 CSV。匯出結果的 SnapshotDirectory、SnapshotId、VersionId 可直接供主系統 Smart Merge 使用；匯出不代表主系統已載入或正式資料驗收。
- **交易診斷／復原**：若交易中斷，先讀取診斷，依既有復原預覽及人工確認流程處理；不要手動刪除鎖檔、備份或交易日誌。

配對紀錄一致只能提供佐證，不證明三階段任務身分；候選審核不是正式批准。保留既有雙表備份、寫入鎖、交易日誌及不覆蓋歷史歸檔規則。Hosted GUI smoke test 不是使用者本機正式入庫驗收。

## 歷史任務唯讀重播（ATEI-002 / KI-001）

請保留同一歷史任務的三個原始 ZIP、當時配對的兩張基準 CSV，不要以重打包的 ZIP 冒充原始位元組，也不要將目前基準表冒充歷史基準。於本目錄執行（Windows CMD 範例）：

```cmd
python -B -m taxonomy_review.historical_replay ^
  --stage1 "D:\task\stage1.zip" ^
  --stage2 "D:\task\stage2.zip" ^
  --stage3 "D:\task\stage3.zip" ^
  --base-tree "D:\snapshot\2-1.TopicTree_old.csv" ^
  --base-class "D:\snapshot\2-2.ClassTable_old.csv"
```

請換成實際原始檔案路徑。工具使用現有正式唯讀預覽引擎，核對五個輸入之前後及引擎 SHA-256，輸出不包含來源路徑、分類名稱、原文、候選列或清校明細的 JSON 摘要。退出碼 0 代表產生重播回執，**不代表無衝突、分類正確、任務身分驗證或入庫核准**；應檢查 EngineStatus、TaxonomyConflictCount、PairingStatus、CleaningCoverageStatus 及對應問題數。退出碼 2 表示未能產生有效回執。詳細診斷請以既有 `python -B -m taxonomy_review.task_review` 與相同五個引數在本機查閱。

不要把私有語料、完整分類表或含私有明細的報告提交 GitHub。這個驗收入口不初始化交易、不建立備份、不入庫、不執行復原，也不宣稱驗證斷電耐久性。


### V13 多 AI 來源識別

新版提詞為 `ChatGPT提問模板/2-0_綜合任務指示_TopicTree核心_中文優先與說明選填_ClassTable候選_v13_20261204.md`；V12 仍保留。TopicTree 邊備註用 `；＠Claude` 等實際 AI 服務，ClassTable Notes 用 `AI新增｜AI服務=Claude｜日期=…｜來源=…｜理由=…｜目標類別=…｜狀態=待人工審核`（修訂使用 AI補充）。舊格式及目標類別在狀態後的歷史格式仍可讀取，不追溯猜填。新候選中只要任一新增邊或 metadata 宣告 AI 服務，其餘新候選必須一致標註；全部未標註的舊格式仍可審閱，已存在且完全相同的歷史列不參與本次檢查。若舊版尚未入庫候選只有邊的＠ChatGPT 而 Notes 無 AI服務，因無法可靠區分新版漏填，列為待複查，不自動猜填。KPI JSON `ByAIService` 統計歸檔 Stage 1 原始候選邊與新增 metadata 列，`Unrecorded` 表示未記錄或不可解析，不等同 `Unknown AI` 的明確自述；不推論清整正文由哪個 AI 產製，也不代表核准或正式新增數。既有帳本及正式資料不變。


### ADAE 正文來源位元組核對（唯讀）

對含 ADAE 欄位的 Stage 2 結果，以 `python -m taxonomy_review.adae_provenance_audit --stage1 原始來源包.zip --stage2 正文包.zip` 核對原始來源成員與輸出正文的 SHA256、報告列與實際正文覆蓋、類別目錄及同一網址取得方式。從兩個 ZIP 的實際位元組計算雜湊，重複／不安全路徑與無法驗證的 ZIP 結構拒絕處理；不解壓或修改輸入。輸出 JSON 分別統計 URL 數及檔案／報告列數，避免跨類別重用造成 URL 數重複計算。舊版缺少 ADAE 欄位時回報 UNAVAILABLE，不能視為通過。BYTE_HASHES_MATCH 只表示所記錄的成員雜湊及覆蓋一致，不代表來源身分、原文完整性、語意分類、正文確實由原始成員擷取或人工核准。此為獨立的診斷入口，不修改既有正式交易閘門或預覽識別碼。


### ADAE 歷史累積 KPI（歸檔紀錄，不是來源重驗）

歷史報表掃描已歸檔的唯一 `2. *.zip` 中 `抓取結果.csv`，只讀取紀錄 CSV、不解壓文章、不重新驗證已排除的 Stage 1 來源或輸出正文 SHA256。單次任務內依網址去重，跨任務同一網址各自計數；重用率為有可用紀錄的重用網址數除以該等任務的唯一網址數，零分母顯示無資料。舊版、缺檔、歧義、紀錄衝突或預算耗盡均不進入分母，另列可用性原因。服務別只統計自述的重用網址數（未記錄與 Unknown AI 分開），不推論各 AI 的成功率或 HTTP 節省量。GUI、JSON、Markdown、HTML 提供月份與服務別統計，CSV 增列任務紀錄狀態及網址數；不修改帳本 schema 或正式資料。歷史掃描最多 1000 個歸檔、累計 64 MB 報告、每報告 16 MB；超限會顯示無可用紀錄而非零效益。

歷史報表僅在統計顯示時將已知 AI 服務的大小寫變體統一（例如 chatgpt → ChatGPT、antigravity → Antigravity）；自訂服務保留原名，不修改來源 CSV 或放寬新分類提案的命名規則。單一 ZIP 的解壓錯誤只標記該任務 REPORT_INVALID，其他任務繼續統計。
