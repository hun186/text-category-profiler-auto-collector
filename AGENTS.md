# Platform entry (AGENTS.md)
Codex 原生入口：在 repo root 或相關子模組啟動。先讀 repo root 的 `.ai/CORE.md`，再依任務按需載入（`project.md`、`status.md`、`memory.md` 為每次任務必讀；契約／排程／流程見 `.ai/contracts.md`、`.ai/backlog.md`、`.ai/workflows.md`）。核對目前作用範圍的 `AGENTS.md` / `AGENTS.override.md`；若 override 隱藏根入口，明確補讀 `.ai/CORE.md`。不得以局部指令降低安全或授權要求。
確認 repo、branch、HEAD、工具及授權，不得因平台差異繞過共用規範。

## 專案專屬核心規則（所有平台同受約束，亦載於 `.ai/project.md`）
- 本專案負責 AI 代理人式資料擴增、正文取得、清校與候選分類審核；模型訓練／推論及正式分類使用屬於 `hun186/text-category-profiler`。
- 保留既有提詞、爬文工具、資料與未合併分支；不把 AI 結果或 Notes 當成正式批准。不得提交私人文章、憑證或本機資料。
- 兩張提詞基準表（`TextClassificationDatasetOptimization/ChatGPT提問模板/2-1.TopicTree_old.csv`、`2-2.ClassTable_old.csv`）是成對關鍵資產。現階段僅允許唯讀；任何更新實作必須先有雙表版本、備份、復原、鎖與明確人工確認，不允許自行覆蓋或刪除歷史。
- 所有 PR 須最新 HEAD CI、依 `.ai/DELIVERY.md` 多層次獨立審查規則完成審查（Tier 1 優先正式 Codex Review；外部配額耗盡／不可用時，僅一般低風險 PR 允許 Tier 2 備援：最新 HEAD 完整 Hosted CI + 獨立乾淨上下文對抗式子代理人審查，嚴禁偽裝並於回報建議可選強化如 Codex GitHub Bot；高風險 PR 不得降級）與必要核准通過；不得繞過保護。資料寫入與跨 repo 清除另行驗收。
