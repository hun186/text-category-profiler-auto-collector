# TW AI Technology Stocks 成果包

生成日期：2026-07-28

## 本次正式 label

`TW AI Technology Stocks`

## 四個底層細緻類別

- `TW AI Technology Stocks-AI Semiconductor And Advanced Packaging`
- `TW AI Technology Stocks-AI Server And System Manufacturing`
- `TW AI Technology Stocks-AI Networking And High-Speed Connectivity`
- `TW AI Technology Stocks-AI Power Thermal And Electronic Components`

## 成果內容

- `新增邊.csv`：11 條新增 hierarchy/retrieval hierarchy 邊。
- `未採用候選邊.csv`：記錄被捷徑、跨維度或模糊關係規則排除的重要候選。
- `新增邊檢核報告.csv`：逐邊重複、替代路徑與循環檢查。
- 中文/英文類別子圖：Markdown + PNG。
- `training_data/`：A、B1、B2 TXT。
- `來源清單.csv`、`B1單篇直接來源候選清單.csv`、`B1後續核驗轉換狀態.csv`。
- `資料統計表.csv` 與正文/待核驗/剔除紀錄。

## 重要品質說明

本次沒有用大量 B2 搜尋 query 假裝完成 100 份單篇來源。只有取得足以判定主要敘事的單篇來源才列 A；只有真實直接文章 URL、但未在本成果包完成 body-level verification 的列 B1。B2 僅保留每類每語言 3 個互有區別的候選搜尋池，且不計入 A+B1。

由於單次執行的可核驗來源與全文取得條件有限，本成果包**未達每個底層類別、每個語言 A+B1 ≥ 100**；缺額已在 `資料統計表.csv` 明列。這是刻意遵守「錯標比缺資料嚴重」與「B1/B2 不冒充 A」原則的結果。

## 正文

為避免把原創摘要或搜尋結果冒充新聞正文，A 記錄均標明「已核驗但未保存全文」；B1 標明「待正文核驗」。因此本輪成功保存的原始正文數與正文總字數均為 0。後續可直接將 `B1單篇直接來源候選清單.csv` 交給既有正文抓取工具，再依模板執行 B1 → A / 重新歸類 / 上層補充 / 剔除。
