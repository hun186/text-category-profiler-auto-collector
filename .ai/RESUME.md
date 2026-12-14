# 中斷恢復與跨平台代理人接管

**中央實用驗收 TEST_ONLY 限定前提。** 若為 .ai/CORE.md TEST_ONLY 專用工作線，先重新核對來源、實際 repo/HEAD、授權及當前工項；歷史交接或 TEST_ONLY_ADOPTED 標記不是新授權。僅接續已核准的測試工作，不自動更新、啟用資源或切換正式狀態。

提詞：接續目前專案工作（若未綁定，附 repo 名稱）。
1. 查明 repo、目前分支、remote HEAD、權限及工具，讀 CORE、project、status 及 memory 的 Recent Outcomes（固定載入）；若為接續，再讀 handoff，按工項讀 backlog、evidence 或必要文件。不得無條件讀 archive 或完整聊天。
2. 依 CORE 的跨代理人知識與證據保真原則，區分來源框架與目標專案；保留轉交證據的來源與查證範圍，未獨立核對不得提升為本次實測。確認目前有效授權，不把舊交接當成新授權。對照 checkpoint 的 base/head、PR 狀態與實際 refs。若 PR 已合併，不再重做；若 HEAD 變動，重讀差異，標記舊驗收失效；若分支不存在，查證歷史及現有工項，不猜測遺失成果。
3. 檢查未提交修改、工作認領及其他代理人 PR；不以 Markdown 當鎖，不覆寫、force-push 或重做重疊工項。無法核對時限於分析。
若工項明確需要 AI 資源或協作，按需讀取已有效的 .ai/RESOURCE_MANAGEMENT.md、.ai/ADAPTIVE_COLLABORATION.md 及專案安全摘要；核對當前會話能力、任務版本、授權、既有結果與認領。一般接續不初始化資源、不自動啟動輪詢、外部派遣或跨 repo 寫入；無資源設定仍依原流程。
4. 按 next action 繼續，依 DELIVERY.md 驗收。若工具不足，明確記錄哪些事沒做；不把未持久化的草稿視為遠端成果。
5. 每一個有意義的進度、PR/CI 狀態改變、預期中斷前，依 COLLABORATION.md 持久化 status/handoff 與必要 evidence；回報實際 checkpoint commit（不要求檔案包含自己的 SHA，記錄已驗證工作基準 SHA，交接提交 SHA 由 Git 查證）。
6. 若突然中斷，以最後已存在的 Git 狀態及 PR/CI 為準，重新發現後續變動；不假設上一代理人仍執行，也不自動重啟高風險操作。

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 記錄 RESUME 的實際 checkpoint、已查核讀取、續接/跳過與結果；新會話在已授權 checkpoint 按需維護，不載入歷史 Log。
