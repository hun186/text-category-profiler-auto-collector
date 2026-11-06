# TopicTree 與 ClassTable 輔助建議檢核報告

## 原始依據

- `2-1.TopicTree_old(20261105-093129).csv`：原始節點 `T0` 2722。
- `2-2.ClassTable_old(5).csv`：原始 ClassTable `C0` 2734。
- 候選新增邊端點 `E1` 13，真正新圖節點 `N = E1−T0` 11。
- 新圖節點的 ClassTable 中文名稱候選 `M` 11，符合 `M ⊆ N−C0`。
- 既有圖節點補充 `H` 0，符合 `H ⊆ T0−C0`。
- 新圖節點相對既有 ClassTable 撞名：0；新增候選內重複 label：0。
- `CT` 繁體中文譯名 11，Explanation 非空 11，Notes 全部有日期、來源（類別分析待核驗）、理由與待審核狀態。

## 界線

TopicTree 為圖與正式訓練標籤權威；ClassTable 僅提供 `Chinese` 與必要解釋。未要求所有歷史節點都有 CT，未擅改人工條目。

本輪沒有直接使用既有全量 `class_table_metadata merge` 工具；兩份 CSV 節點集合不同是設計上允許的情況，並非錯誤。
