# TopicTree 與 ClassTable 輔助建議檢核報告

**基準**：`2-1.TopicTree_old(20261120-064630).csv`、`2-2.ClassTable_old(8).csv`；執行日期 2026-11-20。兩份原始附件均未覆寫。

**資料權威**：TopicTree 是分類與檢索主體；ClassTable 只用作部分 label 的選擇性繁中顯示與必要解釋。兩表節點集合無須相等。

| 項目 | 數量 |
|---|---:|
| 原始 TopicTree 邊 | 3222 |
| 原始 TopicTree 節點 | 2757 |
| 原始 ClassTable 條目 | 2769 |
| 原始 ClassTable 與圖節點覆蓋差異 T0−C0（允許） | 9 |
| 原始 ClassTable 與圖節點覆蓋差異 C0−T0（允許） | 21 |
| 新增階層邊（結構型） | 7 |
| 新增階層邊（檢索型） | 1 |
| 新增非階層語意邊 | 0 |
| 新圖節點 N | 7 |
| 新圖節點 ClassTable 建議 M | 7 |
| 既有圖節點中文補充建議 H | 0 |
| 現有 ClassTable 修訂建議 | 0 |
| M ∩ C0 | 0 |
| M ∩ H | 0 |

- `M ⊆ N−C0`：**PASS**；`H ⊆ T0−C0`：**PASS**；四欄固定、中文 CT 非空、Notes 標示 `AI新增` 與待人工審核：**PASS**。
- Explanation 只在確需澄清語意、分類邊界時提供；不要求其他舊節點補全。
- 已檢查新增邊不與原始邊重複、未造成 DAG 循環、無傳遞性捷徑；既有空白關係邊視為可確認的上下位關係，`is the type of` 原始邊亦納入可達性檢查。
- 檢索型 `Long-Term Care → Aging And Long-Term Care Crisis` 使用明確備註和圖上虛線；不把它當成嚴格 subtype。
- `BertScript.class_table_metadata merge` **未執行**，因其全量候選契約不適合本次選擇性 metadata 的管理規則；`validate --json` **未執行**（無本機完整 repo 環境），不聲稱 CI 或正式版驗收成功。
- 本 ZIP **未包含 `review-ClassTable.csv`**，因未使用合法的全量合併流程。候選均須人工審核後再決定部署。
