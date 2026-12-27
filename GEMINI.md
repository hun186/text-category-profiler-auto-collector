# Platform entry
任何 Git 工作區探查前，先以唯讀檔案方式讀 repo root 的 AGENTS.md，再讀 .ai/CORE.md；依根入口共同啟動順序區分環境準備、正式探查、自主遵循、環境保護及停止條件。已可核對實際載入根入口時不重讀；首次未安裝依根入口與 BOOTSTRAP 固定來源及既有規範處理，不因讀取候選即生效。
Gemini CLI 原生入口：先讀 repo root 的 .ai/CORE.md，再按需載入。確認 context file 設定及作用範圍；必要時使用 /memory show 或 /memory reload 檢查。禁止將全部記憶與 archive 匯入常駐上下文。
確認 repo、branch、HEAD、工具及授權，不得因平台差異繞過共用規範。
