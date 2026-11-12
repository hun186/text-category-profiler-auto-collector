# TopicTree 與 ClassTable 候選檢核報告

執行日：2026-11-12｜目標類別：小型模組化反應爐商業化與核安治理

## 權威基準
- TopicTree 原始快照：`2-1.TopicTree_old(20261112-082956).csv`；原始邊 `3198`；端點聯集節點 `2733`。
- ClassTable 原始快照：`2-2.ClassTable_old(6).csv`；原始 rows `2745`；鍵數 `2745`。
- 原始 T0−C0：9 個；原始 C0−T0：21 個，這是允許的歷史覆蓋差異，不是缺陷。
- 未覆寫既有檔。所有新邊與 metadata 只是**待人工審核的候選**。

## 本次候選
- 新增邊：`11`（主要結構層級 3，底層細緻類別 8，交叉父類別 0，檢索型 0，非階層語意 0）。
- E1=12；新圖節點 N=E1−T0：11。
- ClassTable 新圖節點建議 M：11，滿足 `M ⊆ N−C0`：True。
- ClassTable 舊圖節點中文補充 H：0，滿足 `H ⊆ T0−C0`：True。
- M 與 H 不重複：True。
- CT 非空：True；全部 Notes 含待人工審核：True。
- Explanation 非空候選：11；其餘可空白。
- 類別超過100字：[]。

## 自動結構檢查
- 新增邊與舊邊重複：0。
- 新增邊反向形成循環風險：0。
- 新增候選邊經完整可達圖檢查之傳遞捷徑：0。
- 納入舊式空白 relation 的階層邊；原始 is the type of 因方向語意不明，未納入自動推導，需人工確認其實際方向。
- 歷史圖本身是否無環需另外查驗；本次只主張沒有**引入**新循環，不代表修復所有歷史結構。
- 所有候選新邊為 contains，備註一致包含目標原文且以 `；＠ChatGPT` 結尾。
- 因缺乏可靠穩定的跨維度直接關係，本輪刻意不建檢索型或非階層邊；取捨見《未採用候選邊.csv》。

## 工具使用邊界
- 未使用 `python -m BertScript.class_table_metadata merge`（該工具現有全量契約不適用於可選 M）。
- 未執行專案的 `python -m BertScript.class_table_metadata validate --json`，本輪只使用附件資料與獨立結構腳本驗證。
- 沒有生成 `review-ClassTable.csv`，避免誤用全量合併工具。
