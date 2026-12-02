# ATEI 智慧分類審核工具

在本目錄雙擊 `Start_ATEI_GUI.bat`。需已安裝 Python 3.11 或更新版本及 Tkinter；程式不自行安裝依賴。依序使用「瀏覽」選擇分類擴增 ZIP、本機爬文 ZIP、ChatGPT 清整 ZIP，再按「執行唯讀審核預覽」。不必解壓縮，也不必設定命令列引數。

基準表固定採用同目錄下 `ChatGPT提問模板` 內的 `2-1.TopicTree_old.csv` / `2-2.ClassTable_old.csv`。摘要及完整差異分頁顯示驗證結果、候選與衝突。現階段僅唯讀：三階段任務配對尚未驗證，不會寫入分類表、解壓歸檔或修改訓練資料。正式入庫及 Yes/No 提交尚待實作。
