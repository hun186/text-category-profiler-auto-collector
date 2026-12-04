# TopicTree 與 ClassTable 輔助建議檢核報告

日期：2026-11-13。使用附件 `2-1.TopicTree_old(20261113-080425).csv`、`2-2.ClassTable_old(7).csv` 作為本輪快照。

- `T0`：2744 個 TopicTree 端點；`C0`：2756 個 ClassTable label。
- `E1`：14 個新增邊端點；真正新增的圖節點 `N = E1 − T0`：13 個。
- ClassTable 新圖節點候選 M：13；檢查 `M ⊆ N − C0`：**PASS**。
- ClassTable 既有圖節點顯示補充 H：0；檢查 `H ⊆ T0 − C0`：**PASS**。
- M/H 互斥：PASS；既有 ClassTable 撞名：0；候選重複 label：0。
- CT 非空候選：13；Explanation 非空的新圖節點候選：13；Notes 完整 AI新增／日期／來源／理由／待審核：PASS。
- 既有 ClassTable 正式項目修訂：0（沒有可靠證據需要動到舊值），故不產生 review-only 修訂檔。
- 原有 TopicTree 中不在 ClassTable 的項目是容許情況，**不是缺漏／失敗**；本次不全面補齊歷史節點。
- 未使用舊 `python -m BertScript.class_table_metadata merge`：其全量契約不適用於選擇性候選，不代表候選錯誤。
- 未在真實 repository 執行 class_table_metadata validate 指令（無此 repo 的執行環境）；本報告使用本機 CSV schema、子集與唯一性檢查。
- 不生成 `review-ClassTable.csv`，不直接覆寫任何正式檔。
