# TopicTree 與 ClassTable 輔助建議檢核

基準：2-1.TopicTree_old(20261128-095616).csv；2-2.ClassTable_old(20261128-095623).csv

T0=2847；C0=2859；N=10；M=10；H=0。原圖與UI metadata覆蓋範圍差異（原本允許）：T0−C0=9，C0−T0=21。

M ⊆ N − C0：PASS；H ⊆ T0 − C0：PASS；M/H 不重複；CT非空 10；Explanation非空 10（本次各新節點均有相鄰分類邊界價值）；Notes 均 AI新增、日期與待人工審核。既有直接相關節點已有 CT，因此不新增既有補充，沒有既有條目修訂。

未執行專案 validate 或 merge 工具；本次用獨立 Python 集合/schema 檢查，未使用全量合併工具，未寫回正式表。
