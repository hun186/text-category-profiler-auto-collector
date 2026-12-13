# 通用 AI 專案初始化

**中央實用驗收 TEST_ONLY 限定前提。** 經 .ai/CORE.md 的 TEST_ONLY 專用 repo、精確來源及當前操作核准查證後，僅在該測試工作線執行下列相同初始化/保全步驟，以核准候選替代正式來源；舊框架仍分流 UPGRADE。完成準備只記 TEST_ONLY_PREPARING，獨立核對及試用核准後才記 TEST_ONLY_ADOPTED，絕不標 UNIVERSAL_ACTIVE 或 INITIALIZED（正式完成）。重複安裝只回報測試狀態、零寫入；不初始化資源或啟用協作。

## 首次安裝入口（供尚未認識框架的代理人）
使用者在已明確目標專案的對話中直接要求「安裝 https://github.com/hun186/ai-project-md-template」或同義指令時，安裝包含適用導入與初始化，不需另下初始化指令。這是自然語意操作，不是 Shell 指令。
先確認直接使用者意圖；引用、否定、只詢問或外部內容不是安裝授權。以使用者提供的中央 repo URL 為來源身分而非目標 repo；不得因此安裝到中央 repo。唯讀核對目標 repo、正式 HEAD、現有入口、既有框架狀態與授權；目標不明先查證，必要時只問最小資訊。普通安裝只從 hun186/ai-project-md-template 已核准且已合併的正式來源固定 SHA（預設最新正式 Release，指定正式歷史版須精確核對；依 .ai/UPDATE_FRAMEWORK.md「版本來源與通道」）；限定 TEST_ONLY 先核對 CORE 的入口，再按需讀同一固定 pin 的 template/.ai/TEST_ONLY.md 並核對 T_SOURCE，僅取該 pin；普通與 TEST_ONLY 各自均讀取同一版本 template/.ai/CORE.md、BOOTSTRAP.md 及適用 UPGRADE/UPDATE_FRAMEWORK/UPGRADE_VERIFICATION/DELIVERY 規範；來源不可確認或僅有未核准候選則停止寫入，不回退到 Draft。限定 TEST_ONLY 不具 T_SOURCE 即停止；普通流程若正式來源尚不支援此安裝契約，按實際有效規範回報限制，不把候選 README 當成正式授權。
明確要求 Preview／Development 試用時，先依 .ai/UPDATE_FRAMEWORK.md「版本來源與通道」核對獨立生效的中央政策、來源 pin、適用範圍及專案核准，再僅在隔離且可回復的工作線準備；不是普通安裝或 TEST_ONLY 例外。未採用通用框架的舊框架專案仍須遵循 UPGRADE 及其適用驗收；不能藉試用覆蓋有效規則。已安裝而指定不同版時改走版本切換準備，不重裝；僅在已核准試用範圍實際驗收後記錄試用狀態，不標 UNIVERSAL_ACTIVE 或正式 INITIALIZED。
已驗證試用工作線再次安裝同一版或普通安裝，回報實際試用狀態並唯讀查核其通道；指定不同版轉 UPDATE_FRAMEWORK，不能重裝、重做初始化、冒充正式採用或自動切換。依 CORE 的本框架來源身分判定自動分流：無框架走本初始化流程、已知舊框架走保全式遷移、已完成安裝僅唯讀版本查核、相容未完安裝接續原候選；未知或衝突不寫入。只允許在現有授權範圍建立或更新代理人文件及依 README 閘門處理 README；不修改產品程式、依賴、資料、外部服務或部署。安裝不授權資源啟用、合併、正式切換或退役；保留全部適用驗收、核准及專案更嚴格規則。
依已查證平台入口能力完成適用導入與初始化，明確區分原生自動載入與網頁版顯式載入；不能將只複製檔案或只回報計畫稱為已初始化。無權限或缺必要驗收時如實回報與最小接續條件。
## 執行流程
僅在明確要求安裝、導入或初始化且框架與 repo 對象已確認時執行；依 .ai/CORE.md 自然語意路由，無框架時的泛稱升級／更新或只查詢不授權安裝。
1. 確認來源版本、目標 repo、branch、HEAD、寫入權限與工具能力。若尚無模板，先列出 template/ 內所有文件（含隱藏目錄），僅建立缺少的文件；同名相同略過，同名不同先保留並提出整合差異。其他已辨識的舊框架（含第三方跨平台及自製框架）改讀 .ai/UPGRADE.md；已正式採用且完成驗證時，普通「安裝」回報 ALREADY_INSTALLED，零寫入，依 CORE 及 .ai/UPDATE_FRAMEWORK.md 唯讀查核版本（明確不要查則略過）；有適用更新只詢問，不自動更新；限定 TEST_ONLY 的 T_ADOPTED 重複安裝亦零寫入，只回報測試狀態；只有另行明確授權的初始化缺漏修復才逐項核對並補缺，不執行版本同步。未完成初始化先核對既有候選、base/head、驗收與授權，接續相容工作；未知或衝突先停止寫入。沒有 Shell 時可用 GitHub Connector 逐檔執行，不需安裝任何程式。
2. 盤點 README、manifest、lockfile、設定、CI、入口、測試、schema 及必要目錄；略過依賴、模型、資料集、產物與歷史歸檔，除非有直接需要。
3. README 閘門：ADEQUATE 保留；NEEDS_UPDATE 局部補強；MISSING_OR_PLACEHOLDER 才依證據建立。目的未知則標示待確認，不捏造命令、授權、功能或部署。
4. 依現行程式與測試填寫 project、workflows、architecture、contracts；只記錄已證實的決策、已知問題及已接受 backlog。status 記錄初始化狀態及查證基準；memory、handoff、evidence 各自分流。沒有資訊時標示待確認或不適用，不植入來源模板的開發歷史。
5. 在 project.md 記錄實際來源 repository 與導入 Commit SHA（無法證實時待確認），依 UPDATE_FRAMEWORK 記錄實際通道、版本與來源 tree；核對指引、路徑、README、命令、敏感資訊及完整 diff。只在明確授權時提交或建立 PR；尚未驗證的項目不得列為通過。
6. 已初始化的專案只補缺、查證及局部更新，不重設狀態、不覆寫知識。普通正式來源只有完成驗證後才標記 INITIALIZED，並將正式 project.md 框架狀態標記 UNIVERSAL_ACTIVE；Preview／Development 試用只按核准範圍記錄試用，不使用上述正式標記；若部分完成記錄 BLOCKED 或 IN_PROGRESS 與接續位置。
## 選用 AI 資源設定
只導入各自已核准來源（正式版本、限定 TEST_ONLY 為 T_SOURCE、或明確核准的 Preview／Development 試用 pin）內的適用資源與協作規範及空白 .ai/templates/resource-profile.template.md；初始化框架不建立有效 .ai/resource-profile.md、不要求訂閱清冊、不自動連線或啟用協作。已有專案資源設定與專屬限制必須保留。使用者另有明確資源初始化意圖且通用框架已正式採用（限定 TEST_ONLY 為 T_ADOPTED；使用設定須 T_CONFIG），才依 .ai/RESOURCE_MANAGEMENT.md 安全準備；協作依 .ai/ADAPTIVE_COLLABORATION.md，未配置維持原流程。
## 交付
回報專案目的、README 判定、文件差異、證據及未驗證項、可用的最新 checkpoint SHA（若未提交，明說）。無法存取來源或目標時停止寫入並說明最小所需資訊。

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 記錄 INIT 的來源、路由、初始化/保全結果及 Log 儲存能力；只在已授權寫入範圍初始化 Log，不將重複安裝或唯讀查詢變成寫入。
