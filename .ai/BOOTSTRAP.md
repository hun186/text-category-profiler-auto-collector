# 通用 AI 專案初始化
## 首次使用提詞
請依目前專案的 .ai/BOOTSTRAP.md 初始化共用專案知識。只允許建立或更新代理人文件及依 README 閘門處理 README；不修改產品程式、依賴、資料、外部服務或部署。若模板尚未導入，請從 hun186/ai-project-md-template 的已核准版本取得 template/，逐檔比對後導入；來源唯讀。
## 執行流程
1. 確認來源版本、目標 repo、branch、HEAD、寫入權限與工具能力。若尚無模板，先列出 template/ 內所有文件（含隱藏目錄），僅建立缺少的文件；同名相同略過，同名不同先保留並提出整合差異。舊服務專用框架改讀 .ai/UPGRADE.md；已採用通用框架只補初始化缺漏，不執行版本同步。沒有 Shell 時可用 GitHub Connector 逐檔執行，不需安裝任何程式。
2. 盤點 README、manifest、lockfile、設定、CI、入口、測試、schema 及必要目錄；略過依賴、模型、資料集、產物與歷史歸檔，除非有直接需要。
3. README 閘門：ADEQUATE 保留；NEEDS_UPDATE 局部補強；MISSING_OR_PLACEHOLDER 才依證據建立。目的未知則標示待確認，不捏造命令、授權、功能或部署。
4. 依現行程式與測試填寫 project、workflows、architecture、contracts；只記錄已證實的決策、已知問題及已接受 backlog。status 記錄初始化狀態及查證基準；memory、handoff、evidence 各自分流。沒有資訊時標示待確認或不適用，不植入來源模板的開發歷史。
5. 在 project.md 記錄實際來源 repository 與導入 Commit SHA（無法證實時待確認），核對指引、路徑、README、命令、敏感資訊及完整 diff。只在明確授權時提交或建立 PR；尚未驗證的項目不得列為通過。
6. 已初始化的專案只補缺、查證及局部更新，不重設狀態、不覆寫知識。只有完成驗證後才標記 INITIALIZED，並將正式 project.md 框架狀態標記 UNIVERSAL_ACTIVE；若部分完成記錄 BLOCKED 或 IN_PROGRESS 與接續位置。
## 交付
回報專案目的、README 判定、文件差異、證據及未驗證項、可用的最新 checkpoint SHA（若未提交，明說）。無法存取來源或目標時停止寫入並說明最小所需資訊。
