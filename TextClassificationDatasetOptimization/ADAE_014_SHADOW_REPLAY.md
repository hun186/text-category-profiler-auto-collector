# ADAE-014 — 歷史回放型 Shadow 策略驗證（實驗）

以 #56 整合 HEAD f1f1b711597162a8bdc40c10ddcac5a27f0d00ac 為基礎；三套 Hosted CI 47728049212 / 47728049285 / 47728049239 PASS，正式 Codex Review CLEAN。原候選保留，未合併。

從 TextClassificationDatasetOptimization 執行：

```text
python -m taxonomy_review.adae_shadow_replay --train older1.zip older2.zip --holdout later1.zip
```

使用者須提供較早／較晚且獨立的 Stage2 歸檔；不驗證日期或語意真值。唯讀現有報告讀取、最多40個歸檔及原有64MB總報告上限、各組最多200000 URL；排除重複實體歸檔與完全相同的 train/holdout URL（非 URL alias 或文章內容去重）。各組重複 URL 採第一筆，缺資料、無效排名、無 profile 和回退均獨立計數。預設實驗門檻為每網域至少30份不同 URL 的有效回報、引擎全部可用且至少95%與原全引擎選中候選的啟發式排名一致且非存疑；合格引擎按平均擷取耗時排序。Holdout 假設僅在預測引擎非存疑可用時提前停止，否則保留全掃描。輸出估計節省擷取時間與次數、排名相等／較低次數；時間不含下載、品質判斷及實際策略管理開銷。v1 缺引擎版本、門檻環境、內容類型分層及語意真值，不能據此直接啟用正式策略，且訓練／驗證資料須由操作者選定。沒有任何正式爬蟲行為變更、網路、資料庫、正式寫入。測試使用合成歸檔；真實歷史回放與使用者實機仍待驗收。

## Review 修正

初版 HEAD 540c7d6c6d26a3d75cc6d11bedac95bbc9814ebe Hosted CI 47731410198 PASS；正式 Codex P2 指出 BLOCKED 覆寫 outcome 時仍須依 quality_reason 還原 BodyQuality.usable。修正維持獨立封鎖優先排序，禁止 BLOCKED 提前停止，保留全部封鎖情境的原始擷取成本。新增兩項歸檔回歸；新 HEAD CI 與 Review 待驗收。
