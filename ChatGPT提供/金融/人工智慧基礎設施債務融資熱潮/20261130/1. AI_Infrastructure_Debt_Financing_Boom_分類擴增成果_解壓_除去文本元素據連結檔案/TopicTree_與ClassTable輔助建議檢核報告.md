# 基準及候選檢核

- TopicTree：`2-1.TopicTree_old(20261130-080256).csv`，3402 邊、2892 節點。
- ClassTable：`2-2.ClassTable_old(20261130-080259).csv`，2904 列、2904 個唯一 label。
- T0−C0=9；C0−T0=21（允許的覆蓋差異）。
- N=7，M=7，H=0，M ⊆ N−C0：PASS；H ⊆ T0−C0：PASS；重複及撞名 0。CT 非空 7，Explanation 非空 4，Notes 皆標 AI新增／待人工審核。
- 既有直接使用的父節點均有 CT；不新增既有條目修訂。正式 CSV 未覆寫；未執行 repo validate 或 merge（只在附件環境做 Python schema 與集合驗證）。未生成 review-ClassTable.csv，無正式核准或部署。
