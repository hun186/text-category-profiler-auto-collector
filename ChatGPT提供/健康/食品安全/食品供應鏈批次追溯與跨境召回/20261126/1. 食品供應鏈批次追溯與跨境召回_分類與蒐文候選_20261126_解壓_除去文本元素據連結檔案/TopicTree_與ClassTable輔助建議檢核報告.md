# TopicTree / ClassTable 分流檢核
- TopicTree：2-1.TopicTree_old(20261126-004650).csv，T0=2764。
- ClassTable：2-2.ClassTable_old(10).csv，C0=2776，資料列=2776。
- T0−C0=9；C0−T0=21，歷史差異不視為錯誤。
- N=8，M=8（每個本次新節點均有具體中文顯示價值）；H=0；修訂=0。
- M ⊆ N−C0：PASS；唯一 ClassLabel、CT 非空、待人工審核、固定四欄：PASS。
- 直接使用舊節點 Food Safety、Public Health、International Trade 已有 CT，無須新增舊列。
- 未執行 repo merge／validate，不產生 review-ClassTable.csv，不覆寫原表。
