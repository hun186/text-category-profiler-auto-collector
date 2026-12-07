# ADAE-010 — 網域歷史擷取策略觀測（唯讀）

本工項獨立於 ADAE-007/008/009 候選，使用既有歸檔 Stage 2 抓取結果 CSV，由 `adae_history.parse_report` 及 `aggregate` 新增 `DomainObservations` 結構；現有 KPI 計數不變。每個任務對同一原始 URL 只計一次，只計 Stage2Crawler，不把重用或未抓取誤認為爬蟲試驗。按原始 URL hostname 統計嘗試、成功與成功時被選中的引擎；不輸出 URL path/query/credentials，排除 IP/local hostname；不明或衝突方法不猜測。歷史無引擎欄仍提供整體爬蟲成敗，方法列 Unrecorded。跨任務同網址分別計數。

## 證據界限

這只是歷史報告聲明，不證明原始正文、來源雜湊、語意品質、每個引擎實際試用次數、個別引擎成功率或因果優勢。被選中的引擎次數不是最優策略，也不能據此跳過其他引擎。原始 hostname 不一定等於重新導向後網域。僅在報告 JSON 結構中提供觀測，不改動 GUI、CSV/HTML 顯示、爬蟲執行、正式資料、依賴或任何歷史 ZIP。

下一階段需要爬蟲逐候選品質／耗時與實際試驗證據、樣本門檻與回退控制，才可評估自適應策略；本 PR 不實作策略自動排序。候選測試與獨立審查待驗收。
