# 自主開發、Review 與交付協定

## 授權與執行
使用者的任務範圍決定可執行操作。分析、讀取、修改、提交、PR、合併、發布、部署分開判定；工具具備權限不等於已獲授權。不得把其他 repo 或過去對話的授權自動套用。預設不合併。明確授權條件式 Auto-Merge 時，只適用指定 repo、工項及一般低風險變更；高風險、不可逆、正式資料、安全權限、破壞性契約、部署等需相應明確授權。代理人框架遷移是高風險操作，不適用一般 Auto-Merge；須依 .ai/UPGRADE_VERIFICATION.md 全部必要驗收及綁定候選 SHA 的人工核准後才可正式切換、退役或合併。

## 循環
1. 讀取 status、handoff、backlog；核對 remote HEAD、現有 PR、未完成工項及最新證據。
2. 選已授權且依賴已滿足的工項，依 COLLABORATION.md 認領；小改動直接做，跨模組先列計畫及不變量。
3. 在隔離分支最小實作，先定向測試、再依風險擴大。確認實際行為，不以 mock 或靜態結果冒充實機。
4. 檢查完整 diff、敏感資訊、無關改動及契約；建立 PR 並記錄 task ID、base/head、測試及未驗證項。
5. 核對最新 HEAD 的 CI、審查、未解 Finding。修正後重新測試及 Review；不得以舊 HEAD 的 PASS 充當新證據。
6. 通過所有 Gate 且有目標 repo 合併授權才合併。合併前再核對 head/base，使用 expected HEAD（工具支援時）；若分支改變或 Gate 不可判定，停止並重新檢查。不可管理員強制繞過、停用檢查或自行核准代替必要獨立審查。
7. 查證合併結果及 main 的實際 SHA，更新記憶與 backlog，再處理下一項；達使用者指定上限、能力限制或安全阻擋即交接。

## Merge Gate（全部適用項均須有證據）
| Gate | 可接受證據 |
|---|---|
| Authorization | 本 repo、操作及範圍的有效明確授權；框架遷移須有專項人工核准及等價性驗收 |
| Scope | PR diff 符合工項，無未授權高風險改動 |
| Test | 相關測試實際通過；必要檢查缺失即阻擋 |
| CI | 最新 HEAD 的必要 jobs 成功，非 pending、skipped 或舊 SHA |
| Review | 所需獨立審查已通過，無未解阻擋 finding；空 review 清單不是通過 |
| Security | 適用的敏感資訊及安全檢查結果可查證 |
| Branch | 無衝突、符合保護規則；mergeable 不代表 Gate 通過 |
| Evidence | PR、SHA、命令、結果及限制可追溯 |
任一不明或失敗：記錄 BLOCKED/REVIEW，禁止宣稱完成或合併。工具無法觀測 Gate 也不得猜測。發布及部署另行判定授權與驗收。
