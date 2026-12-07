# ADAE Stage1 格式辨識診斷

實際 Windows GUI 回報 exit=1，使用者提供原始 V14 ZIP 的唯讀離線檢查：1119 個檔案，1097 TXT，全部首行及分類目錄使用缺中括號的 #T#ClassLabel；1097 均有標題與 URL。原解析器略過全部 TXT。914 個 A 有完整 ADAE 標記及正文，183 個 B1 不含正文區段；來源清單記載128 ACCESS_RESTRICTED、55 RETRIEVAL_FAILED。私有來源、網址及正文未提交。使用者取得獨立修正副本（914 BODY 區段雜湊保留；B1 狀態依清單補齊，不升級）。精確 main adae_body_contract.py Git blob 7958219b032fd266c98fb7dbbbaa4494a4128be8 本地核對，1097 筆 parse_record 通過；現行 500 字元決策：892 可重用、77 無可重用正文、128 受限。這不是完整 Stage2 CLI／爬文／Windows 實機通過。

本候選只加強來源解析診斷：TXT 總數、可辨識數、缺標籤、缺中括號、缺標題與 URL、最多三個安全截斷的檔案範例。明確可辨識的缺括號來源即使混有正常來源也阻止部分執行；非來源說明 TXT 仍可略過並回報。保留嚴格標籤、既有資料與所有存取限制，不自動改寫 ZIP 或爬取。四個合成測試，CI/Review 待驗收。基於當前 main，後續須與 #56 整合候選協調同一 scraper 檔案，重新驗收；不授權合併。
