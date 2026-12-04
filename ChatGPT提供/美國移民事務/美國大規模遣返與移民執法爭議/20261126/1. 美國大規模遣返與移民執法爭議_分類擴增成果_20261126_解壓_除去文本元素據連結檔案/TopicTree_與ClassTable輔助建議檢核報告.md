# TopicTree 與 ClassTable 檢核

原始檔：2-1.TopicTree_old(20261126-054006).csv、2-2.ClassTable_old(20261126-054009).csv。T0=2778；C0=2790（原始 ClassTable 資料列 2790）；N=11；M=11；H=0。原始兩表覆蓋範圍差異 T0−C0=9、C0−T0=21，不是缺陷。

M ⊆ N−C0：PASS；H ⊆ T0−C0：PASS；M∩H=∅；新增 CT 全部非空，Explanation 非空 7 筆，其餘留白；Notes 全部 AI新增、待人工審核。所有直接使用的舊節點已有 CT，不再新增重複 row；未發現需修改既有條目的必要理由。

本次只提供候選 CSV，不改原表。未執行專案環境中的 merge 或 validate；本地 Python 集合與圖結構檢查不等同專案工具驗收。不提供 review-ClassTable.csv。
