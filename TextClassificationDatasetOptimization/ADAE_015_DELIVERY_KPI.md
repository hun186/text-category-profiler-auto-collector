# ADAE-015 AI 交付效益評估

基於 #59 c1c9857eeee55568b2e487038893472568e21cfa（Windows/ATEI CI PASS、正式 Review CLEAN）。原始格式可用率定義為實際解析未經相容層接受的來源 TXT 數／可辨識來源 TXT 數；相容後可用率則包含相容層接受數，B1 必須核對 manifest 的情形亦列相容層。不是全部 V14 語意合規率或獨立的舊版重跑。所有 TXT、來源候選、旁支文件、拒絕與整批是否可執行分開計算。提早致命錯誤沒有完整分母，回報 UNAVAILABLE。正常 Stage2 產出及執行紀錄附加 Stage1交付評估.json，歷史 ADAE KPI JSON 讀取有界選配 receipt、按來源 TXT 總數加權，舊報告無紀錄不當作零。未重新驗證原始來源與正文，不將接受率當作清洗品質。

可單獨唯讀評估原始 ZIP（不連網、不修改 ZIP）：
`python adae_delivery_eval.py --source raw.zip --service Antigravity --model "Gemini Carbon Low" --elapsed-seconds 3060`

費用與最終合格正文數只在使用者提供時記錄；例如 `--quota 20 --unit credits --qualified-count 800`。不同服務/額度單位不可直接混算，切割片段不可當原始文章數；合格篇數須由操作者以同一任務 Stage3 確認並去重，無法自行驗證的輸入明標 OPERATOR_REPORTED_NOT_VERIFIED。無資料或零分母不輸出成本比率。CLI 結果可導出 JSON，成本未自動寫入正式歸檔；GUI 與各 AI 型號比較視圖後續接續。新 HEAD CI/Review 待驗收，未授權合併。與 #56/#58 整合需保留雙方 parser/history 修改，不覆蓋既有智慧檢索候選。
