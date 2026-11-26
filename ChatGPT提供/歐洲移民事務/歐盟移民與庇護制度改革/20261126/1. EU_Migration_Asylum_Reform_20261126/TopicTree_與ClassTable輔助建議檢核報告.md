# 基準及候選分流

- TopicTree：2-1.TopicTree_old(20261126-055635).csv，SHA256 `497dc0c26d6bee1e1198d7511544ff0eacbc0d1486a9b444f86f90168346995f`
- ClassTable：2-2.ClassTable_old(20261126-055637).csv，SHA256 `22a8d5975349afbb35b9a586ea4544b56680e5084db157790ffb49901dcc6813`
- T0=2783；C0=2795；N=6；M=6；H=0。
- M ⊆ N − C0、H ⊆ T0 − C0、M∩H=空集；新候選 CT 全非空，Explanation 5 筆非空，Notes 均待人工審核。
- 兩表覆蓋範圍差異（允許）：T0−C0=9，C0−T0=21；既有 ClassTable 重複列數 0（未修訂）。
- 未執行 repo validate 或 merge（未在實際專案環境）；使用 Python CSV 及 NetworkX 獨立檢查；未生成 review-ClassTable.csv，未覆寫原始檔。
