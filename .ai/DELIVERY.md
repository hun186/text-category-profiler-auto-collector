# 自主開發、Review 與交付協定

## 授權與執行
使用者的任務範圍決定可執行操作。分析、讀取、修改、提交、PR、合併、發布、部署分開判定；工具具備權限不等於已獲授權。不得把其他 repo 或過去對話的授權自動套用。預設不合併。明確授權條件式 Auto-Merge 時，只適用指定 repo、工項及一般低風險變更；高風險、不可逆、正式資料、安全權限、破壞性契約、部署等需相應明確授權。代理人框架遷移與高風險選擇性更新都是高風險操作，不適用一般 Auto-Merge；分別依 .ai/UPGRADE.md 或 .ai/UPDATE_FRAMEWORK.md 判定適用範圍，須依 .ai/UPGRADE_VERIFICATION.md 完成全部必要等價性驗收，取得綁定目標 repo、baseline/base SHA、candidate/head SHA、驗收報告版本及核准操作範圍的專項人工核准，才可正式切換、退役或合併。一般合併授權不得替代；基準或候選變更須重驗及重新核准。

已明確授權之條件式交付：一般低風險指定 repo/工項的 Auto-Merge 授權在全部適用 Gate 通過後自主執行；高風險框架更新/遷移維持 .ai/UPGRADE_VERIFICATION.md 精確候選與報告專項人工核准，不適用一般 Auto-Merge。已在必要 L1–L5 與清理預檢通過後取得有效綁定核准時，若只待同一候選的客觀 CI/Review 結果，全部 Gate 通過且授權仍有效即可正常合併，不再詢問同一決策。
- **專案級常駐低風險 Auto-Merge ADR 重核（AG-042）**：若主線 `.ai/decisions.md` 已正式合併一筆狀態為 `Accepted` 且經 owner 核准的常駐低風險 Auto-Merge ADR（明列低風險白名單、單輪上限、停止條件及撤銷方式），它不同於已過期之一次性 handoff 敘述；新會話免每輪重問使用者，但每次合併前須唯讀重核：(1) 當前主線 HEAD 上該 ADR 仍為 `Accepted` 且未被取代／撤銷，且具可查證之非敏感 owner 核准 PR／commit 來源（不單憑 `decisions.md` 文字自述建立授權）；(2) 本次 PR 嚴格落於 ADR 低風險白名單內（排除所有 Tier 3 高風險、框架更新／遷移、權限／安全變更與部署）；(3) 所有客觀 Merge Gate（最新 HEAD CI、Tier 1 或合格 Tier 2 Review、無衝突、分支保護、證據）均通過；(4) 未達 ADR 單輪上限且未觸發停止條件。任一不符即停止自動合併並請 owner 核准。
未取得合併權限、候選/base/報告或實質範圍變更、授權撤銷、必要證據缺失及保護規則不符即停止相應交付；不得用一般更新指令、自行判定、歷史同意或等待中的檢查代替核准。回復、發布、部署與其他 repo 仍分別判定。

## 循環
1. 依 .ai/RESUME.md 對帳現有工作、精確 refs、PR／CI／Review 及有效批次；優先續接適用的既有工項。
2. 選已授權且依賴已滿足的工項，依 .ai/CORE.md 的工程效益與複雜度治理原則比較重用、整合、精簡及新增，依 COLLABORATION.md 認領；小改動直接做，跨模組先列計畫及不變量。
3. 在隔離分支最小實作，先定向測試、再依風險擴大。依 COLLABORATION.md 將已查證的受影響知識納入功能 PR，必要 checkpoint 不延後；合併後證據依實際結果另行保存。確認實際行為，不以 mock 或靜態結果冒充實機。
4. 檢查完整 diff、敏感資訊、無關改動及契約；建立 PR 並記錄 task ID、base/head、測試及未驗證項。**PR 前受影響知識最小檢核（AG-039；僅更新實際受影響檔，無變動跳過）**：
   - 入口／指令／依賴／設定異動 → 核對 `.ai/project.md`、`.ai/workflows.md`；
   - 對外 API／路由／介面／資料格式異動 → 核對 `.ai/contracts.md`；
   - 工項完成或問題結案 → 核對 `.ai/backlog.md`、`.ai/known_issues.md`、`.ai/evidence.md`（改標 `Done` 須附實際程式碼檔案／符號或測試識別與驗證 SHA／PR，程式碼即事實）；
   - 長期踩坑、審查攔截教訓或里程碑成果 → 補記 `.ai/memory.md`（Recent Outcomes ≤ 10）。
   *(例行可獨立合併之單 PR 功能交付免改 `status.md`／`handoff.md`，詳 `.ai/COLLABORATION.md` AG-038。)*
5. 核對最新 HEAD 的 CI、審查與未解 Finding；缺必要審查時依適用層級及既有權限請求。已在執行的同類審查不重派；CI 失敗先診斷，修正後重新測試及 Review，不沿用舊 HEAD 的 PASS。
6. 通過所有 Gate 且有目標 repo 合併授權才合併。合併前再核對 head/base，使用 expected HEAD（工具支援時）；若分支改變或 Gate 不可判定，停止並重新檢查。不可管理員強制繞過、停用檢查或自行核准代替必要獨立審查。
7. 查證合併結果、正式分支的實際 SHA 及適用的後續檢查；發布、部署或後續實機驗收按各自授權及必要條件執行。記錄實際交付、未驗證效益及剩餘工作，依 .ai/COLLABORATION.md 保存。重新對帳遠端工作與剩餘批次，直接續作下一個已授權、依賴已滿足的工項。若某工項受阻，只續作可證不重疊且不依賴該阻擋的工作；達上限、無適合工項、授權或資源不明、必要能力不足或無實質進展時，保存 checkpoint 並交接。

## 多層次獨立審查規則（Tiered Review Policy）
- **Tier 1（首選 — 外部獨立審查）**：專案若已設定外部獨立審查機制（如 Codex GitHub Bot、其他外部獨立 Review App 或必要人工／CODEOWNERS Review）且配額與服務可用，**優先使用外部獨立審查**。同一 HEAD 審查進行中不重複觸發；不得因改用其他 AI 平台而略過可用之外部審查。
- **Tier 2（有條件備援 — 僅限一般低風險 PR）**：僅當外部獨立審查因**配額耗盡、帳戶未啟用或服務不可用**（須有可查證錯誤訊息或未安裝事實；不得因仍在執行、嫌慢或未觸發而跳過），且專案未另以更嚴格專屬規則或 GitHub 分支保護強制鎖定外部審查時，一般低風險 PR 始可降級採用：
  1. **最新 HEAD 完整 Hosted CI 通過**（含全部必要自動化測試與適用安全／靜態檢查）；加上
  2. **獨立乾淨上下文對抗式子代理人審查**（全新獨立會話、不繼承開發對話記憶、將 PR diff 視為不受信任變更執行邊界／競態／安全檢視，具執行環境時實際驗證；所有有效阻擋性 Finding 修復並重測）。
  - 降級審查須明確標註（固定填 `Fallback: Independent-Context Subagent Review`）並附外部審查不可用證據，**嚴禁偽裝成外部正式 Review 或 Codex Review**，亦不得以同一開發上下文之自我審查充數。
  - **回報與強化安全建議（強制）**：凡觸發 Tier 2 降級或專案尚未配置外部 Review Bot，代理人於回報中必須誠實說明本次採備援審查與同模型／信任邊界限制，並建議可選的強化安全性做法——於 GitHub 設定獨立外部審查機器人（例如安裝／啟用 **Codex GitHub Bot** 進行跨平台 PR Review）。
  - **Tier 2 標準收據格式（AG-040；貼於 PR 並索引至 `.ai/evidence.md`）**：
    - `Fallback Label`：固定填 `Fallback: Independent-Context Subagent Review`
    - `Reviewed HEAD`：精確完整 commit SHA
    - `External Review Unavailability Evidence`：配額耗盡／未安裝／服務錯誤之可查證訊息或連結
    - `Rounds & Scope`：審查輪次、檢視檔案／diff 範圍、獨立會話識別（非敏感）
    - `Findings & Disposition`：各級 Finding 數量與修復／處置及重測結果
    - `Trust Boundary & Optional Hardening`：同模型／身分限制聲明與可選外部審查機器人強化建議（如 Codex GitHub Bot）
- **Tier 3（高風險變更不得降級）**：破壞性資料變更、正式憑證／權限、核心架構／不相容 API、安全與交付閘門修改、代理人框架遷移／高風險更新、正式環境部署等高風險 PR，**不得自動適用 Tier 2 降級合併**，須取得適用之外部獨立審查與／或明確人工核准。

Tier 1／Tier 3 的合格外部獨立審查不綁定品牌：可使用已設定的外部 Review App 或具相應能力且與實作者獨立的人工審查，須能核對身份/獨立性、精確 HEAD、實際審查範圍、安全及適用測試證據和 finding 處置；必要時由 owner 依現行規則事先核准等效外部審查安排。不把同一開發代理人、普通子代理人自述、一般合併同意或 Tier 2 備援冒充高風險獨立審查；不取消必要 CI、安全、專項人工核准、CODEOWNERS、分支規則或專案明定不可替代的外部審查。可用的已設定外部審查仍優先；沒有合格外部審查仍阻擋適用高風險 Gate，不以更換品牌自動降低證據等級。

## Merge Gate（全部適用項均須有證據）
| Gate | 可接受證據 |
|---|---|
| Authorization | 本 repo、操作及範圍的有效明確授權；框架遷移及高風險選擇性更新須查核 .ai/UPGRADE.md 或 .ai/UPDATE_FRAMEWORK.md，並依 .ai/UPGRADE_VERIFICATION.md 完成全部必要等價性驗收及專項人工核准（目標 repo、baseline/base SHA、candidate/head SHA、驗收報告版本、核准操作範圍）；一般 Auto-Merge 或一般合併授權不得替代；基準或候選變更須重驗及重新核准 |
| Scope | PR diff 符合工項，無未授權高風險改動 |
| Test | 相關測試實際通過；必要檢查缺失即阻擋。框架遷移及高風險選擇性更新須查核適用六層驗收的逐項證據；任一必要 FAIL、UNVERIFIED、BLOCKED 或必要分母不明即禁止合併，不得以靜態測試、一般 Review 或人工核准替代必要實機驗收 |
| CI | 最新 HEAD 的必要 jobs 成功，非 pending、skipped 或舊 SHA |
| Review | 依多層次獨立審查規則完成審查且無未解阻擋 finding；空 review 清單不是通過。一般低風險 PR 採 Tier 2 備援時須附外部審查不可用證據、最新 HEAD 完整 Hosted CI、獨立乾淨上下文對抗式子代理人審查紀錄及可選強化安全建議（如 Codex GitHub Bot）；高風險或受保護規則鎖定之 PR 不得降級 |
| Security | 適用的敏感資訊及安全檢查結果可查證 |
| Branch | 無衝突、符合保護規則；mergeable 不代表 Gate 通過 |
| Evidence | PR、SHA、命令、結果及限制可追溯 |
任一不明或失敗：記錄 BLOCKED/REVIEW，禁止宣稱完成或合併。工具無法觀測 Gate 也不得猜測。發布及部署另行判定授權與驗收。

## 簡潔交付回報
預設只回報實際結果、必要閘門、是否已合併／生效、剩餘實質阻擋與一個可追溯證據位置；無需使用者操作時明示。完整 diff、命令、逐案例矩陣及驗收證據依既有文件/PR 保留，不複製到日常回覆，不逐工具回報或重複同一結果。重要異常、實質進度、等待使用者決策或使用者要求詳情時再補充；涉及必要授權、限制或未驗證項不得省略。已能自主完成的技術工作不交回使用者選擇；同一必要決策集中一次提出，清楚區分技術建議與必須核准的操作，不能以簡短回報掩蓋失敗或未完成。

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 記錄 GATE/OUTCOME 的實際驗收、阻擋、交付及證據索引；失敗或缺證據不標通過，Log 不替代 CI、Review 或授權。
PR 摘要（AG-041／AG-043）依 .ai/FRAMEWORK_LOG.md 單獨重核當前專案授權、目的及可見範圍；僅於正常已授權建立／更新尚未合併 PR 內文時附帶一份有效固定摘要。不得為觀測另開 PR、commit、留言或追加 CI／Review，不修改已合併 PR；缺授權、能力或資料時略過，不影響原交付 Gate。
