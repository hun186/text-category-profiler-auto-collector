# 自主開發、Review 與交付協定

**中央實用驗收 TEST_ONLY 限定前提。** TEST_ONLY 例外依 .ai/CORE.md 僅改來源與試用採用前提，不改本協定。測試 repo 的實際產品 PR/CI/Review 可在明確授權範圍內驗證，不自行合併正式分支、發布、部署、退役或跨 repo；CI/Review/高風險限制不因 TEST_ONLY 而降級。


## 授權與執行
使用者的任務範圍決定可執行操作。分析、讀取、修改、提交、PR、合併、發布、部署分開判定；工具具備權限不等於已獲授權。不得把其他 repo 或過去對話的授權自動套用。預設不合併。明確授權條件式 Auto-Merge 時，只適用指定 repo、工項及一般低風險變更；高風險、不可逆、正式資料、安全權限、破壞性契約、部署等需相應明確授權。代理人框架遷移與高風險選擇性更新都是高風險操作，不適用一般 Auto-Merge；分別依 .ai/UPGRADE.md 或 .ai/UPDATE_FRAMEWORK.md 判定適用範圍，須依 .ai/UPGRADE_VERIFICATION.md 完成全部必要等價性驗收，取得綁定目標 repo、baseline/base SHA、candidate/head SHA、驗收報告版本及核准操作範圍的專項人工核准，才可正式切換、退役或合併。一般合併授權不得替代；基準或候選變更須重驗及重新核准。

## 循環
1. 讀取 status、handoff、backlog；核對 remote HEAD、現有 PR、未完成工項及最新證據。
2. 選已授權且依賴已滿足的工項，依 CORE.md 的工程效益與複雜度治理原則比較重用、整合、精簡及新增，依 COLLABORATION.md 認領；小改動直接做，跨模組先列計畫及不變量。
3. 在隔離分支最小實作，先定向測試、再依風險擴大。依 COLLABORATION.md 將已查證的受影響知識納入功能 PR，必要 checkpoint 不延後；合併後證據依實際結果另行保存。確認實際行為，不以 mock 或靜態結果冒充實機。
4. 檢查完整 diff、敏感資訊、無關改動及契約；建立 PR 並記錄 task ID、base/head、測試及未驗證項。
5. 核對最新 HEAD 的 CI、審查、未解 Finding。修正後重新測試及 Review；不得以舊 HEAD 的 PASS 充當新證據。
6. 通過所有 Gate 且有目標 repo 合併授權才合併。合併前再核對 head/base，使用 expected HEAD（工具支援時）；若分支改變或 Gate 不可判定，停止並重新檢查。不可管理員強制繞過、停用檢查或自行核准代替必要獨立審查。
7. 查證合併結果及 main 的實際 SHA，確認重要工項的實際新增能力、整合成果或工程／管理效益，明示未驗證效益，更新記憶與 backlog，再依 CORE.md 的工程效益原則處理下一項；達使用者指定上限、能力限制或安全阻擋即交接。

## 多層次獨立審查規則（Tiered Review Policy）
- **Tier 1（首選 — 外部獨立審查）**：專案若已設定外部獨立審查機制（如 Codex GitHub Bot、其他外部獨立 Review App 或必要人工／CODEOWNERS Review）且配額與服務可用，**優先使用外部獨立審查**。同一 HEAD 審查進行中不重複觸發；不得因改用其他 AI 平台而略過可用之外部審查。
- **Tier 2（有條件備援 — 僅限一般低風險 PR）**：僅當外部獨立審查因**配額耗盡、帳戶未啟用或服務不可用**（須有可查證錯誤訊息或未安裝事實；不得因仍在執行、嫌慢或未觸發而跳過），且專案未另以更嚴格專屬規則或 GitHub 分支保護強制鎖定外部審查時，一般低風險 PR 始可降級採用：
  1. **最新 HEAD 完整 Hosted CI 通過**（含全部必要自動化測試與適用安全／靜態檢查）；加上
  2. **獨立乾淨上下文對抗式子代理人審查**（全新獨立會話、不繼承開發對話記憶、將 PR diff 視為不受信任變更執行邊界／競態／安全檢視，具執行環境時實際驗證；所有有效阻擋性 Finding 修復並重測）。
  - 降級審查須明確標註（例如 `Fallback: Independent-Context Subagent Review`）並附外部審查不可用證據，**嚴禁偽裝成外部正式 Review 或 Codex Review**，亦不得以同一開發上下文之自我審查充數。
  - **回報與強化安全建議（強制）**：凡觸發 Tier 2 降級或專案尚未配置外部 Review Bot，代理人於回報中必須誠實說明本次採備援審查與同模型／信任邊界限制，並建議可選的強化安全性做法——於 GitHub 設定獨立外部審查機器人（例如安裝／啟用 **Codex GitHub Bot** 進行跨平台 PR Review）。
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

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 記錄 GATE/OUTCOME 的實際驗收、阻擋、交付及證據索引；失敗或缺證據不標通過，Log 不替代 CI、Review 或授權。
