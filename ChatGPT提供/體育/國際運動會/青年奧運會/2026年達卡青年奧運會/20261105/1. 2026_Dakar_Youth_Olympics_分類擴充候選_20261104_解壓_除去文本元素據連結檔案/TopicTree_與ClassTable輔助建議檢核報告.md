# TopicTree 與 ClassTable 輔助建議檢核報告

- 基準 TopicTree：`2-1.TopicTree_old(20261104-085512).csv`，3170 邊、2707 節點。
- 基準 ClassTable：`2-2.ClassTable_old(4).csv`，2719 列、2719 個不同 ClassLabel。
- `T0 − C0 = 9`，`C0 − T0 = 21`；兩表涵蓋範圍本來可不同，非缺漏或錯誤。
- `N=E1−T0` 真正新增圖節點：15。
- `M` 新圖節點中文顯示建議：15 列，且 `M ⊆ N−C0`：**PASS**。
- `H` 既有圖節點中文顯示補充：0 列，且 `H ⊆ T0−C0`：**PASS**。
- `M ∩ H = ∅`：**PASS**。
- `ClassLabel` 重複數：0；與既有 ClassTable 同名新增候選：0。
- 新增 ClassTable 所有候選 CT 非空、Notes 包含 AI新增、日期、來源待核驗、理由、待人工審核；Explanation 15 列為非空，依分類邊界需要填寫。
- 既有 ClassTable 原表未被覆寫；本次無需強制修訂人工譯名。
- **未執行** `python -m BertScript.class_table_metadata merge`（現有全量候選契約與本次選擇性候選設計不相容）；**未執行** repo 內 `validate` 指令（本環境僅有附件快照）。
- CSV BOM、四欄表頭、欄位唯一性與子集檢查在本次離線 Python 檢核通過。

## 譯名備註

中華奧會使用「2026 達卡青年奧運會」；主辦城市為塞內加爾 Dakar。中國大陸常寫「達喀爾」。分類正式英文 label 固定為 `2026 Dakar Youth Olympic Games`，中文顯示採臺灣用法。原提詞目標字串仍照原樣寫於每條候選邊 Notes。
