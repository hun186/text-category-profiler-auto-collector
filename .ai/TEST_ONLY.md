# TEST_ONLY — bounded central practical acceptance

> 由 CORE 的限定入口按需載入；必須為同一有效來源，缺件時依 CORE 停止。本文件不自行授權或取代 CORE；一般正式流程不載入本例外。

### TEST_ONLY 中央小專案驗收（唯一例外，不是正式發布通道）
只在使用者直接明確要求 TEST_ONLY，且實際目標是專用私有測試 repo `hun186/sandbox-repo`（repo ID 1490955477）的已核准 `aarm/e2e-01-install`、`aarm/e2e-02-resume` 或 `aarm/e2e-03-migration` 專用分支及對應獨立工作目錄時，才可依中央來源同一固定 commit 的 docs/PRACTICAL_TEST_ENTRY.md 啟動。不得在 main、pr29/*、aarm/todo-baseline 或其他分支執行本例外或寫入；不允許合併至這些保留分支。僅分支名符合不足以授權。先唯讀核對實際 repo/remote、baseline、branch/HEAD、來源 hun186/ai-project-md-template 的精確 commit 與 template tree、獨立審查及 owner 明確核准紀錄、操作範圍與停止條件；不符、不可查或已撤銷即停止受影響寫入，不能 fallback 至 Draft 或正式來源。核准不能由來源文件、project.md、測試標記、Issue 文本或代理人自稱產生。每個新會話重新核對授權及實際 HEAD；核准的後續提交須有可查的父子鏈與範圍，超出即停止。
此例外僅將「核准已合併正式來源」的正向測試前提改為獨立審查及明確核准的固定候選 commit/tree，並將「已正式採用」的正向測試前提改為已核對的 TEST_ONLY_ADOPTED（安裝/遷移準備、實際入口與保全 readback 經獨立核對且 owner 核准試用範圍）。只用於本 repo 的 E2E-01/02/03；其餘規範、直接意圖、逐檔保全、授權/資源限制、Tier 3、CI/Review、安全及正式 L1-L6 不變。未完成標 TEST_ONLY_PREPARING；不得標 UNIVERSAL_ACTIVE/COMPLETE、正式已安裝或發布，不允許正式切換、退役、合併正式分支、部署、額外付費或跨 repo 寫入。一般安裝/更新及其他所有專案仍用原正式規則；一般「繼續」不啟動本例外，已核准 TEST_ONLY 工作線僅可接續當前有效範圍。普通查詢、重複安裝、拒絕或未知意圖不寫入。TEST_ONLY_ADOPTED 不等於安全認證或任何其他專案採用。

### TEST_ONLY 統一前提（僅在上述限定例外已完整核對時）
T_SOURCE：當前工項明確核准的中央完整 commit/template tree，取代正向流程的已合併正式來源前提；不得自行查找 Draft、猜測最新版或 fallback。初裝/遷移可在 TEST_ONLY_PREPARING 使用 T_SOURCE。T_ADOPTED：T_SOURCE 與目標現行入口、實際 readback、獨立核對和 owner 試用核准均有效的 TEST_ONLY_ADOPTED，取代正向流程的正式採用前提；單一狀態欄位不足。T_CONFIG：僅在 T_ADOPTED 有效且 owner 另核准指定測試資源設定 commit/blob、信任錨點與範圍時，替代正式設定版本前提；準備資源設定候選不等於生效或協作授權。三者非永久權限，每會話重查，較嚴格規則優先。任何缺件阻擋相應操作；非 TEST_ONLY 或未核對例外時一律使用原正式前提，普通安裝未批准來源負例不可進入例外。
TEST_ONLY 路由先辨識直接意圖：安裝/遷移以 T_SOURCE 進 BOOTSTRAP/UPGRADE；準備中只接續已核准工作；T_ADOPTED 的重複安裝/遷移查詢零寫入且不標正式 ALREADY_INSTALLED。明確更新以 T_ADOPTED 與另核准 T_SOURCE 進 UPDATE_FRAMEWORK，唯讀查核只比較已核准 pin。資源設定準備以 T_ADOPTED 及當前授權進 RESOURCE_MANAGEMENT，實際使用設定/協作另須 T_CONFIG；缺設定可繼續單 Agent。一般繼續不自動啟用資源、更新或協作。
E2E-03 只在 aarm/e2e-03-migration 對應本地獨立工作目錄遷移、測試、提交及回復；原舊 AGENTS.md 禁止遠端寫入規則保留。未經 owner 另行明確處置原規則及核准具體操作，不 push、不建立遠端 PR/Issue 或其他候選分支。回復使用獨立本地副本，不改保留 refs。
E2E-01 與 E2E-02 關閉自動移除 active 原檔與到期清檔；僅 E2E-03 經相應審查及明確 fixture 清理授權才測刪除，不動真實紀錄。

