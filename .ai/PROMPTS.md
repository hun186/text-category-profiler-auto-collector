# Platform-neutral prompts
Always specify repository if not already bound. Use platform entry then CORE.md. Prompts grant only their stated scope; no implicit merge or deployment.
- 初始化新專案：依 .ai/BOOTSTRAP.md 盤點並初始化共用文件，不修改產品程式。
- 升級：一次性將舊服務專用框架遷移為通用框架，依 .ai/UPGRADE.md 執行隔離候選保全式遷移及自動回歸驗收，依 .ai/UPGRADE_VERIFICATION.md 產出報告；正式切換與舊框架退役待人工核准。已採用通用框架只回報、不寫入，不授權產品升級或其他刪除。
- 更新框架：只在明確要求時依 .ai/UPDATE_FRAMEWORK.md 比對並選擇性採用新版通用規範；不重做遷移，不覆蓋專案知識，不自動追版。
- 導入既有專案：依 .ai/UPGRADE.md 先盤點比對，保留現有知識與指引，提出衝突清單；明確要求升級時依同一清理閘門準備隔離候選，正式退役須人工核准。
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
