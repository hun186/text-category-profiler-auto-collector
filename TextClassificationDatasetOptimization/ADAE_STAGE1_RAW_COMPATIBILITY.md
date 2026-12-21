# ADAE 原始 Stage1 格式相容性

使用者明確要求直接使用原始 Google AI ZIP，不需人工修復。僅相容可交叉核對的缺括號來源，保留原始 ZIP、member name、SHA；只在記憶體補齊格式。要求首行、唯一分類目錄、明確標註或 B1 目標類別、來源清單原始路徑與 URL 一致。A 保留原本嚴格 ADAE 正文契約，B1 不視為正文、保留存取限制與待核驗身分。無法確認的來源阻斷整批，診斷提供數量與範例。Stage2 輸出仍為標準 #T#[label]；Stage1 原始未加括號子目錄只作排除，不入庫，Stage2/3 不接受非標準分類目錄。無源資料提交，無正式資料寫入／連網爬取。後續須驗證真實 ZIP、全流程及 #56 整合，最新 CI/Review 待驗收。

## 實際原始輸入回歸與格式變體

原始 Google AI ZIP 唯讀執行 Git blob 6ff0ec542735b6eb42e52131eb4a02f64c51ca80 與正式 body contract 7958219b032fd266c98fb7dbbbaa4494a4128be8：1097/1097 成功；914 CLEAN、128 ACCESS_RESTRICTED、55 RETRIEVAL_FAILED，全部正文維持、原 ZIP SHA256 不變；500 字元現行判定 892 reuse／77需重抓／128受限。另一份原始 Carbon Low 的78個標準 B1 使用資料等級、TXT相對路徑、原文／索引連結欄名與訓練資料根下相對路徑，初版相容候選無法讀取。新增唯一欄位別名、唯一 ZIP 路徑對應及 V14 B1 固定否定語句，不猜測路徑；新增兩項格式測試及真實 Stage2 主程式→合成 Stage3→唯讀入庫計畫/原始 SHA 稽核整合測試。新 HEAD 須重驗；不宣稱實際 Stage3 AI 清洗或正式入庫已執行。
