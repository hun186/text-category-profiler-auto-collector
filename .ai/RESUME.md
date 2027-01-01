# 中斷恢復與跨平台代理人接管

已綁定專案時，可直接說「繼續開發」；尚未綁定時附 repo 名稱。

1. 查明 repo、正式分支、本地工作分支與遠端 refs、權限及工具。依 .ai/CORE.md 讀 project、status、memory 的 Recent Outcomes 及 handoff（若有未完交接），按工項讀 backlog、evidence 或必要文件，archive 按需讀取。現有 PR（含 Draft）、候選 HEAD、CI／Review 與未解 threads 一律直接從 Git 與平台 API 即時對帳（AG-038），不依賴 status/handoff 中的過期快照。依 CORE 區分來源框架與目標專案；轉交證據保留原範圍，未獨立核對不得提升為本次實測。
2. 查證當前有效授權、已使用資源與剩餘上限。既有 owner 授權在相同 repo、工作範圍、操作與界線仍有效時直接沿用；正式合併於主線 `.ai/decisions.md` 且經 owner 核准之常駐低風險 Auto-Merge ADR，在新會話唯讀重核「ADR 仍 `Accepted` 未撤銷且具可查證核准 PR／commit 來源＋PR 屬低風險白名單＋客觀 Gate 全過＋未達單輪上限／停止條件」後可沿用（AG-042），但不把舊交接當成新授權（也不以文件自述建立授權）。缺少來源、已逾期或撤銷、範圍有變、必要餘額不明時，停止受影響的操作。一般接續不初始化資源、不自行更新框架、不啟動外部輪詢、派遣或跨 repo 寫入；需要已授權資源／協作時按需讀 .ai/RESOURCE_MANAGEMENT.md、.ai/ADAPTIVE_COLLABORATION.md。
3. 先續接適用的既有工項及其未完 CI／Review，再選已接受、依賴滿足且在批次內的工作。可依既有認領或交接續作已授權的相容 Draft，交付仍依 DELIVERY。成果已合併時核對正式結果並接續必要後續工作；HEAD 變動時查閱差異並重核適用證據；分支找不到時先查證歷史與現有 PR。已有他人重疊工作時先核對歸屬或選獨立工項。尊重現有修改，認領與並行寫入依 COLLABORATION。工作歸屬、重疊或授權不能核對時，該工項限於分析。
4. 依當前工作區、終端機或已授權 Connector 等實際能力選擇方法，按 .ai/DELIVERY.md 完成開發、測試、修正、PR、CI、獨立審查及已授權的交付，在批次內續作。若遠端、工具或實機不可用，僅推進仍能以已驗證本地基準、有效授權與隔離證明可安全執行的工作；區分本地成果、待查 CI／Review 與未驗證實機，暫停依賴缺失證據的操作。恢復連線先對帳再寫入或交付。
5. 僅在確實中斷、尚有未完工作、未解阻擋、跨會話批次或上下文即將耗盡時，依 COLLABORATION 保存最小 status／handoff 與 evidence，讀回實際 checkpoint 與 Git SHA；例行可獨立合併的功能 PR 免改 `handoff.md`（AG-038）。突然中斷時從最後可查證的 Git 與平台狀態恢復，重新核對後續變動、未提交修改和仍在進行的操作；高風險操作依原授權與條件另行判定。

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 記錄 RESUME 的實際 checkpoint、已查核讀取、續接/跳過與結果；新會話在已授權 checkpoint 按需維護，不載入歷史 Log。有開發寫入授權之會話依 FRAMEWORK_LOG.md 最小唯讀重核主線 Accepted 觀測偏好 ADR，未授權不蒐集或寫入。
