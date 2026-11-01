# TopicTree 與 ClassTable 輔助建議檢核報告

日期：2026-10-31　目標類別：關鍵礦產供應鏈與出口管制

## 權威輸入

- TopicTree 快照：`2-1.TopicTree_old(20261031-140407).csv`；既有關係邊 3140、節點 2679。
- ClassTable 快照：`2-2.ClassTable_old.csv`；既有 metadata 列 1994、不同 ClassLabel 1994。
- 原有節點集合差異：`T0−C0` = 709；`C0−T0` = 24，屬歷史允許差異，**不是缺漏錯誤**。
- 正式檔完全未覆寫；本包為人工審核候選。

## 本次增量

- 新圖節點 `N=E1−T0`：16；新增邊：18。
- ClassTable 新圖節點候選 `M`：16；既有圖節點新 metadata `H`：3。
- 已證實 `M⊆N−C0`、`H⊆T0−C0`；`M` 與 `H` 無交集；候選 ClassLabel 不重複；CT 非空；Notes 均含 `待人工審核`。
- 非空 Explanation 的新圖候選：13；可直接作 UI Chinese 欄的候選 CT：19。
- 既有 ClassTable 修訂：0；沒有提供需覆蓋舊值的差異項。
- 暫不使用既有 `BertScript.class_table_metadata merge`，因其全量候選契約不適用於選擇性 metadata。
- 未執行 GitHub 專案環境的 `python -m BertScript.class_table_metadata validate --json`（本次只持有快照，非專案執行環境）。

## 特別注意的既有結構問題

原始 TopicTree 同時存在 `Climate and Resource Security`（隸屬 Strategy And Security）與 `Climate And Resource Security`（為 Resource Security 的直接上層）。兩個文字不同，不能當作相同正式 label；本次不自動修復，建議另外進行專案資料治理檢查。

`ClassTable.csv` 僅供顯示用；未提供 metadata 的正式英文 label 仍然合法，並非未完成標籤。
