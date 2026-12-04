# TopicTree / ClassTable 輔助建議檢核報告

執行日期：2026-11-04。目標類別：穩定幣監管與金融穩定。

## 資料基準與阻礙
- 指定的 `2-1.TopicTree_old(20261104-074415).csv` **內容並非 TopicTree**：其表頭為 `ClassLabel,CT,Explanation,Notes`，共 2710 筆。不能作為歷史圖的母子關係輸入，亦不能宣稱與此快照一致。
- 暫以 GitHub 的 `hun186/text-category-profiler` `main` 之 `ClassesTree/data/TopicTree.csv` 作暫定圖基準；原始 Blob SHA：`35a172d048d5aceb06f966a2e991b8d1d8eba9f7`；讀取時有 3158 邊、2695 節點。網址：https://github.com/hun186/text-category-profiler/blob/main/ClassesTree/data/TopicTree.csv
- 上傳的 `2-2.ClassTable_old(3).csv` 作為 ClassTable 基準，共 2707 筆。兩個上傳的 ClassTable 相較：第一份僅多 3 個 ClassLabel，另有 4 筆內容不一致；參見 `輸入ClassTable差異.csv`。
- **候選專用**，沒有修改任何正式 CSV 或 GitHub Repository；不可直接視為 11 月 4 日真正 TopicTree 快照的審核通過版。

## 集合與欄位檢查
- `T0`：GitHub SHA 之既有 2695 節點；`C0`：上傳 `2-2.ClassTable_old(3).csv` 之 2707 個 ClassLabel。
- `E1`：本輪 12 條新增邊的端點聯集。`N=E1−T0`：共 12 個真正新增節點；`M=N−C0` 的候選共 12 筆，均提供可用 CT 與非空 Notes。
- 本輪直接使用的既有節點 `International Finance`、`Digital Currency` 已有合理 CT，故 `H`（既有節點新增 ClassTable row）為 0。
- CT 候選：12 筆；Explanation 非空：12 筆；既有條目修訂候選 0；任何候選都帶待人工審核標記。
- 驗證：`M ⊆ N−C0`、`H ⊆ T0−C0`、M/H 不交、無相同 ClassLabel，已在輸出時按來源快照及候選集合檢驗。
- 現有 `class_table_metadata merge` 採全量候選契約；本次**未執行**該 merge，也未執行專案本地 `validate --json`（沒有本機執行環境）。

## 圖結構檢查
- 已在 GitHub main 讀取的完整 3158 邊上，將舊 `contains`、空白關係與 `is the type of` 保守納入可達圖，加上本次 12 條候選 `contains` 進行深度優先循環與替代路徑測試。
- 於此基準上：候選重複邊 0、候選傳遞性捷徑 0、合併後有向階層循環 0。
- 候選直接父類別的合理性仍屬分類語意審核，不等於已被正式核准。
- 結構型新階層 12；交叉父類別 0；檢索型主題包含／橋接 0；非階層語意邊 0。

## 建議人工復核
1. 上傳真正的五欄 `TopicTree.csv`；在該快照重新檢查同名節點、重複、捷徑與環。
2. 審核穩定幣是否始終置於 `Digital Currency` 下，尤其不宜武斷地把它直接歸入 `Distributed Cryptocurrency`。
3. 針對 8 個葉節點的語意邊界抽查文章；決定是否需將部分宏觀風險合併。
4. 以確認版本核准新圖後，方能合併 TopicTree；ClassTable 繁中顯示可另外決定是否採用。
