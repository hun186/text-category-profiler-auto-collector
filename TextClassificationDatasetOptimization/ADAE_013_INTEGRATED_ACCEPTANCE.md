# ADAE-013 — 隔離整合驗收候選

以最新 main 5c3ae1940768ecdbd1404147de6506283d2f8dbf 為基礎，保留其模板與資料檔 blob；整合 #50–#55 已各自通過的程式差異，保留原 PR 與提交歷史。合併父提交 #52 ac16e71afe61ff825d6b803197cd09c6ad7c0a5e、#54 5596ec077a3e298a3f120c2feb07b18993d76a69、#55 32ede11f9e5a0b42fc7ed307b5716bc3d49b5ef1；唯一產品程式交疊 scrape_articles.py 手動保留雙方渲染及靜態引擎試驗紀錄（含 Stage1 回退及拒絕）。新增實際 Stage2 CLI、合成 HTTP 回應、模擬隔離瀏覽器結果、CSV/ZIP、歷史讀取及來源稽核接續驗收；不接觸真實來源、正式資料或部署。現有 Chromium CI 仍測可信合成網頁，非完整 OS isolation/lifecycle 驗收。未啟用 Shadow 策略或自動選引擎。整合候選須新 HEAD 全部 CI/正式 Review、實機與適用交付門檻；不得未授權合併或關閉原 PR。
