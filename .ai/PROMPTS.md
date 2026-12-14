# Platform-neutral prompts

**中央實用驗收 TEST_ONLY 限定前提。** 中央實用驗收的明示 TEST_ONLY 入口限 .ai/CORE.md 的專用測試 repo 與經核准精確來源/工項；請依中央同一固定 commit 的 docs/PRACTICAL_TEST_ENTRY.md。此入口不適用其他專案；下列普通指令保留正式路由。

Always specify repository if not already bound. Use platform entry then CORE.md. Prompts grant only their stated scope; no implicit merge or deployment.
- 安裝（推薦）：首次「安裝 https://github.com/hun186/ai-project-md-template」（目標專案已明確），從中央 README 讀取正式版本的 .ai/BOOTSTRAP.md 首次安裝入口；安裝包含適用導入與初始化，不需另下初始化指令。依 .ai/CORE.md 判斷已明確綁定的 repo 與本框架狀態；無框架走 .ai/BOOTSTRAP.md，依 CORE 的來源身分判定，其他已辨識的舊框架走 .ai/UPGRADE.md，已完成本框架採用才回報 ALREADY_INSTALLED，依 .ai/UPDATE_FRAMEWORK.md 唯讀查核版本（明確不要查則略過）、零寫入，有適用更新才詢問是否更新；未獲明確更新授權不執行；未完成相容安裝接續有效候選。未知、失效或衝突先唯讀查證。首次遷移仍須六層驗收及正式切換人工核准；安裝不授權產品、套件、資源、付費或合併。
- 初始化新專案（相容／明確補缺入口，不是首次安裝的額外必須指令）：依 .ai/BOOTSTRAP.md 盤點並初始化共用文件，不修改產品程式。
- 升級：依 .ai/CORE.md 自然語意路由；明確要求遷移或已綁定舊框架語境的獨立升級指令，才一次性將其他已辨識的舊框架（不限服務專用）遷移為本通用框架，依 .ai/UPGRADE.md 執行隔離候選保全式遷移及自動回歸驗收，依 .ai/UPGRADE_VERIFICATION.md 產出報告；正式切換與舊框架退役待人工核准。已採用通用框架時泛稱升級則依更新流程，明確只要求遷移則回報已採用、不寫入；不授權產品升級或其他刪除。
- 更新（推薦；更新框架／更新 AI 框架）：已採用通用框架時，明確維護意圖（包括泛稱升級）依 .ai/UPDATE_FRAMEWORK.md 比對並選擇性採用新版通用規範；明確同一 Stable 通道向前更新不重問相同意圖，代理人自主處理必要技術驗收，已有有效交付授權且 Gate 全通過即完成；高風險仍須精確候選專項核准。不重做遷移，不覆蓋專案知識，不自動追版。舊框架泛稱更新先確認遷移意圖；無框架不擅自初始化。
- 指定版本／嘗鮮／測試／回退（僅生效版本支援）：例如「安裝 AARM v1.0.0」、「安裝 AARM 嘗鮮版」、「安裝指定 SHA 的 AARM 測試版」、「切換到正式版」、「退回上一版」；依 .ai/UPDATE_FRAMEWORK.md 核對已核准來源、當前通道、實際歷史、相容性與目標授權。無框架才初始化，已採用只準備選擇性切換；不回退產品、不借 TEST_ONLY 放寬 Gate、不自動跨通道。
- 檢查更新／檢查 AI 框架有沒有新版：僅唯讀查核與回報，不修改、不建分支或 PR；無適用變更回報不需更新。
- 導入既有專案：依 .ai/UPGRADE.md 先盤點比對，保留現有知識與指引，提出衝突清單；明確要求升級時依同一清理閘門準備隔離候選，正式退役須人工核准。
- 檢查 AI 資源／匯出 AI 資源設定：依 .ai/RESOURCE_MANAGEMENT.md 唯讀查核或產出安全可攜提詞；不寫入、不啟用服務。
- 初始化／更新／匯入 AI 資源設定：依 .ai/RESOURCE_MANAGEMENT.md，僅在明確授權時保存指定層級的安全差異；設定不等於框架升級、購買或操作授權，保留專案硬性限制。
- 檢查 AI 協作環境：依 .ai/RESOURCE_MANAGEMENT.md 的 ACO 診斷，唯讀回報阻擋與最小設定指引。
- 執行協作任務／執行所有專案的協作任務：依 .ai/ADAPTIVE_COLLABORATION.md 僅限已核准範圍、不可變任務版本與執行界線；只查詢則唯讀；不自動排程、擴權或合併。
- 繼續／接續專案工作（含切換 AI 平台）：依 .ai/RESUME.md 核對 HEAD、狀態及交接，接續最近有效檢查點。
- 自主開發：依 .ai/DELIVERY.md 認領已授權工項，實作、測試、Review、修正；符合授權與 Gate 才合併。
- Code Review：依當前 PR HEAD 檢查缺陷及安全，提供證據。
- 測試與驗收：執行可用檢查並區分證據類型。
- 版本發布：先驗證版本及授權，不默認部署。
- 工作交接：持久化檢查點並回報 SHA。
- 記憶持久化：分流有效知識，核對最新版本後更新。
- 跨平台代理人接管：不依賴舊聊天，讀取共用狀態及必要證據。

## 條件式 Auto-Merge（選用，須由使用者明確下達）
本次授權範圍：指定 Repository 與一般低風險工項；單輪上限：由使用者指定。符合 .ai/DELIVERY.md 所有適用 Gate 才允許自動合併；不得跳過獨立審查、CI、安全或分支保護。未授權、高風險或證據不足即停止合併並回報。未指定上限時以單一工項為限。

## AARM 名稱與活動紀錄
- 「安裝 AARM／更新 AARM／檢查 AARM」：AARM = Adaptive AI Resource Management（hun186/ai-project-md-template），依 CORE 原路由，不改 ARPM schema。
- 「檢查 AARM Log／驗收 AARM 作動情況／做一下 AI 框架的 Log 分析」依 .ai/FRAMEWORK_LOG.md 專案自主自檢與效益分析唯讀查核已授權紀錄；只掛載當前專案即可，不安裝、不更新、不清檔；中央按 docs/AARM_FIELD_ACCEPTANCE.md 查核指定專案。
- 「AARM 具體幫了什麼忙」：按實際事件與產物說明觀測成果、證據類型、缺口，不把自述或規範存在當成功，不虛構節省數字。
- 「整理 AARM 問題回報提詞」：產出可由使用者帶回中央的非敏感摘要，不自行開 Issue/PR、外傳或修正。
- 「啟用 AARM Log／設定保留期限」依 .ai/FRAMEWORK_LOG.md 明確核准儲存、模式、寫入/到期清理權限；不授權外傳或修改其他 repo。
