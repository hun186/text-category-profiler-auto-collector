分類資料主文抓取工具 v3.4（類別目錄保真／Windows Long Paths 自動偵測版）
========================

支援來源
--------
1. 舊式單篇來源：
   - 原文標題／原文連結
2. 新式單篇來源：
   - 來源標題（原文）／原文／索引連結
3. Bing News 搜尋結果集合：
   - 來源型態含「公開新聞搜尋索引」或「候選來源集合」
   - URL 為 https://www.bing.com/news/search?...

處理方式
--------
- 單篇來源預設智慧取得：若 Stage 1 已有可解析正文候選，優先沿用；缺少、過短、衝突或部分正文才交給爬蟲。明確受限不抓取。
- Bing News 搜尋集合會解析 RSS 與搜尋頁 HTML，合併可取得的候選文章並去重。
- 搜尋頁本身不會被當成正文保存。
- 展開後的每篇候選文章會逐一下載，清除廣告、導覽列、推薦區與頁尾等雜訊。
- 同一類別內相同文章網址只保留一次。
- 每個 TXT 只保留清理後正文，不寫入 #T#[類別]、來源網址或元素據摘要。
- 類別由外層 #T#[類別] 目錄表示。
- 進入文章抓取階段後，每完成一篇就立即寫入 TXT。
- 抓取結果.csv 也會逐筆追加並立即刷新到磁碟。

正式模式（預設）
----------------
把來源元素據 ZIP 拖曳到「一鍵抓取主文.bat」。

正式模式預設：
- 每個搜尋集合：不設程式端篇數上限。
- 每個類別：不設篇數上限。

這裡的「不限」是指程式不主動截斷；實際篇數仍取決於 Bing RSS／HTML 當次回傳多少候選結果，以及網站是否能正常存取。

測試模式
--------
把來源元素據 ZIP 拖曳到「測試模式抓取.bat」。

測試模式固定：
- 每個搜尋集合最多展開 10 篇。
- 每個類別最多保留 20 篇。

也可以在命令列使用：

  python scrape_articles.py --input-zip "來源包.zip" --test-mode

或：

  一鍵抓取主文.bat "來源包.zip" test

重要參數
--------
正式模式的預設值均為 0，0 表示不限：

  --max-results-per-index 0
  --max-articles-per-category 0

要自行指定正式模式上限，例如每個索引 30 篇、每類 500 篇：

  --max-results-per-index 30 --max-articles-per-category 500

開啟測試模式：

  --test-mode

注意：開啟 --test-mode 時，程式固定使用 10／20；即使命令列另傳其他上限，也以測試模式限制為準。

同類別內依網址去重（預設）：

  --dedupe-scope category

所有類別共用去重：

  --dedupe-scope global

不依網址去重：

  --dedupe-scope none

只處理單篇來源、不展開搜尋集合：

  --skip-search-index

Windows 輸出
------------
輸出會放在來源 ZIP 同一層：

正式模式：
  主文資料包_YYYYMMDD_HHMMSS\
  主文資料包_YYYYMMDD_HHMMSS.zip

測試模式：
  主文資料包_測試_YYYYMMDD_HHMMSS\
  主文資料包_測試_YYYYMMDD_HHMMSS.zip

另有：
  主文抓取紀錄_模式_YYYYMMDD_HHMMSS\

即時存檔與中途停止
------------------
- 搜尋索引會先展開；畫面顯示 [INDEX ...] 時，尚未開始下載單篇正文。
- 進入 [ARTICLE ...] 階段後，每完成一篇就立刻產生 TXT。
- 抓取結果.csv 會同步逐筆寫入；中途關閉時，已完成的 TXT 與 CSV 記錄仍會保留。
- 最終 ZIP 與抓取摘要.txt 仍需等整次工作正常結束後才會建立。

輸出紀錄
--------
- 抓取結果.csv：每篇文章的成功／失敗、字數、輸出檔名與錯誤原因；文章完成時立即追加。
- 索引展開結果.csv：每個搜尋集合展開出的候選文章、順位與網址。
- 抓取摘要.txt：執行模式、上限設定、各類別成功數與整體統計。

限制
----
- 不會繞過登入、付費牆、CAPTCHA、Cloudflare 驗證或 robots.txt 限制。
- JavaScript 動態載入且 HTML 不含正文的網站可能抓不到。
- 「全部展開」不代表能遍歷搜尋引擎所有歷史分頁，而是保留 RSS 與目前搜尋頁可回傳、可解析的全部候選結果。
- Bing 或新聞網站改版後，搜尋結果解析規則可能需要更新。
- 正式投入訓練前，建議抽查部分 TXT、抓取結果.csv 及索引展開結果.csv。

類別目錄與 Windows 長路徑（v3.4）
-------------------------------
- `#T#[正式類別 label]` 目錄名稱不做 100 字元截斷，也不會加 `__xxxxxxxx` 雜湊。
- 路徑過長時，程式只會縮短文章標題檔名；類別 label 保持完整。
- 未指定 `--max-path-chars` 時，Windows 會自動讀取登錄值：
  `HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled`。
- 若偵測到 `LongPathsEnabled=1`，自動套用等同 `--max-path-chars 0`，停用舊式 240 字元路徑預算。
- 若未啟用或無法讀取 Long Paths 設定，則保守使用 240 字元安全上限。
- 若使用者明確指定 `--max-path-chars N`，以使用者指定值為準，不被自動偵測覆蓋。
- 程式啟動時會顯示「路徑模式」，可直接確認本次是否已自動採用 Long Paths。
- 在 240 字元模式下，若類別目錄本身已長到無法容納最短文章檔名，程式會明確報錯；建議把來源 ZIP／輸出位置移到較短路徑，例如 `C:\AT`。
- 若正式類別 label 含 Windows 不合法字元，程式會拒絕自動替換，以免破壞分類一致性。



Windows 一鍵啟動：Python 環境建立失敗的處理方式
--------------------------------------------
若只顯示 [1/3] Creating local Python environment，代表尚未安裝抓取套件，
也尚未開始抓取文章；不要先重新整理訓練集 ZIP。

新版 run_scraper.bat 會：
- 先確認可執行的 Python 3.10+（優先 py -3，否則 python）。
- 建立 .venv 前保留完整錯誤日誌，並將診斷檔路徑顯示在視窗中。
- 只有在不存在 .venv 時才建立；若發現殘缺的 .venv，不會刪除或覆寫。
- 若 .venv 已存在，先確認內部 Python 及 pip 可以執行。
- 套件安裝只在必要時呼叫 pip install -r，不會每次強制升級 pip。

若出現 [ERROR] Failed at stage，請查看視窗所示的
%TEMP%\article_scraper_setup_*.log，日誌會列出所選 Python 路徑和失敗訊息。
若要提供日誌給他人，請先遮蔽本機帳號、私人套件來源、Proxy 或憑證資訊。

已確認案例（Windows CMD 找不到 Python）：
  where python
  C:\Users\<使用者>\AppData\Local\Microsoft\WindowsApps\python.exe
  python --version                 (沒有版本)
  python -m venv ...               (Exit code: 9009)

此路徑通常是 Windows App Execution Alias，而非實際可執行的 Python。
先確認電腦是否已有 Anaconda／Miniconda；若有，請開啟 Anaconda Prompt，
執行 python --version（必須正常顯示 3.10+），再從該視窗執行 BAT。
若沒有任何 Python 安裝，請到 https://www.python.org/downloads/windows/
安裝 Python 3.12，若安裝程式提供 Add Python to PATH 請勾選，
安裝後關閉並重開 CMD，先確認 python --version 能正確顯示版本。
不要把 WindowsApps 的 python.exe 當成真正的 Python 安裝位置。

常見修復：
1. Python 找不到／版本太舊：安裝可正常執行的 Python 3.10+，開新 CMD 重試。
2. venv/ensurepip 報錯：確認 Python 安裝完整、磁碟空間和目錄寫入權限。
3. Windows 路徑過長：把整個工具資料夾移到較短路徑（例如 C:\AT），
   但請保留其中的 requirements 與 Python 腳本，避免只搬 BAT。
4. 現有 .venv 損壞：先停止執行中的工作，把 .venv 改名 .venv_backup 後重試；
   不要刪除來源 ZIP、已抓取 TXT 或紀錄 CSV。
5. pip 安裝失敗：檢查日誌中的網路、Proxy、SSL、套件相容性訊息。

僅驗證 Python 環境／套件，不啟動文章抓取：
  run_scraper.bat --setup-only

給自動化測試使用，可避免執行結束時停在 pause：
  set ARTICLE_SCRAPER_NO_PAUSE=1
  call run_scraper.bat --setup-only



ADAE-1.0 / V14 智慧正文取得
--------------------------
A 類使用固定 BODY_START/BODY_END 與 SUMMARY_START/SUMMARY_END 標記（每個完整 ASCII 標記各一行，詳 V14 提詞）。V14 格式錯誤在讀取輸入時明確失敗，不退回舊格式猜測。歷史中文／英文 A 類僅在正文及摘要邊界唯一且已取得正文時重用，仍視為待清校候選。B1/B2 原索引流程維持。

預設拖曳 BAT 即使用 adaptive。進階 CLI：
  --body-mode adaptive    智慧取得（預設）
  --body-mode recrawl     強制重新爬取（仍遵守限制）
  --body-mode reuse-only  僅重用，不展開搜尋索引、不連網抓取

Stage 2 輸出仍為 #T#[label] 正文 TXT、抓取結果.csv、索引展開結果.csv、抓取摘要.txt。抓取結果.csv 追加正文取得方式、重用來源元素據檔與 SHA256、正文來源AI（若可信記錄）、正文SHA256 與正文決策；不改原有欄位及 ZIP 命名。Stage1Reuse 只表示取得候選正文，並不表示乾淨、完整、分類正確或已核准。所有正文一律經 Stage 3 複查，Stage 1 的來源索引仍不得直接入訓練資料。原始 Stage 1 ZIP 不修改。

ADAE 輸入資源限制：ZIP 最多 20,000 個成員；單一 TXT 解壓後最多 8 MiB；所有 TXT 累計解壓後最多 128 MiB（含非來源 TXT）。所有模式及乾跑均在解壓、清除輸出及網路請求前檢查；超限請分批處理，不能靜默截斷。

ADAE GUI（選用）：雙擊 Start_ADAE_GUI.bat，或執行 run_scraper.bat --gui。視窗可選 Stage 1 ZIP、三種取得模式、測試模式及乾跑。GUI 每次在來源 ZIP 同層建立獨立 ADAE_Run_日期時間_隨機尾碼 目錄，內含原命名規則的正文包及紀錄，避免覆蓋舊工作；不使用 --clean-output。原拖曳 BAT 仍維持智慧取得預設與原輸出位置。僅使用既有正文的爬文程序不連網；首次 BAT 初始化／套件安裝本身仍可能需要網路。GUI 執行中阻止一般關窗，若外部終止程序仍應檢查紀錄與部分輸出，不能假定完整。


【ADAE-007 正文品質候選比較】
智慧重用模式先檢查正文有效字元、明確導覽短行、自然句子及受限提示；純導覽與不足正文不直接重用。含少量可疑導覽且仍有足夠有效正文時，才重抓比較；重抓失敗或品質未改善時保留原候選的精確正文。強制重爬及僅重用的模式語意維持不變。擷取引擎候選依品質選擇，不再單以最長候選為準。抓取結果.csv 的選配欄「正文品質決策」記錄原因，既有正文決策與 SHA256 稽核契約保留。這些規則是啟發式，仍須 Stage 3 清校；原始 ZIP 不變，不把受限、截斷或不合格正文當成功。無新增依賴或額外付費 API。

【ADAE-008 JSON-LD 正文候選】
一般 HTTP 取得的同一 HTML 若包含可對應目前文章 URL、明確標記免費公開的 Schema.org articleBody，可作為第四種候選參與既有品質排序。缺少免費聲明、存取受限提示、受限或不明 hasPart、互相衝突的正文及外部文章均不採用；不執行 JavaScript、不請求外部 JSON-LD、不解析內嵌 HTML、不新增套件。這不是內容授權證明，仍須 Stage 3 清校。

【ADAE-009 實驗性隔離離線渲染】
預設關閉。僅使用者明確選擇 CLI --offline-render 才可能在普通 HTTP HTML 擷取不足／存疑時啟動。Linux 非 root、unshare user/net namespace、Playwright >=1.48 及相容 Chromium 須事前安裝；不會自動安裝或下載。無 OS 網路隔離即放棄渲染，Windows GUI/BAT 行為不變。只渲染已合法取得的 HTML 內嵌腳本；禁止瀏覽目標 URL、額外網路請求、外部腳本與 WebSocket，保留 Chromium sandbox。使用獨立新 context、單一併發槽、輸入／輸出及逾時上限；只取得可見文字候選且必須通過既有品質評估。受限訊號不啟動或不採用，不能與 reuse-only / ignore-robots 併用。離線渲染不是網路動態爬取，不能解決需外部 JS/API 的頁面；尚待真實隔離瀏覽器、安全及 Windows 實機驗收。抓取結果新增選配欄「離線渲染決策」。

【ADAE-018 GUI 選填 AI 執行資訊】
可在既有 ADAE GUI 填寫 Stage 1 AI 服務、模型、推理強度、耗時秒數、額度／費用數值與單位（例如 credits、USD）。服務與模型須成對，額度與單位須成對；全部留白沿用既有 v1 紀錄。填寫時採既有 CLI 驗證及 v2 Stage1交付評估.json 的 AIObservation；無效輸入在建立執行目錄前拒絕。此為操作者提供的 Stage 1 觀測，並非 AI 帳戶自動查詢或 Stage 2 實測；不得輸入憑證。不同服務／帳戶的額度不保證可直接比較。原拖曳 BAT、正文取得模式及 Stage 3 清校要求不變。

【ADAE-020 統一候選】
整合智慧正文取得、原始 ZIP 相容、交付 KPI、選填模型資源、歷史比較及 Windows 高 DPI。保留視窗依內容自動調整、兩處文字換行的 DPI 縮放；實際顯示及超長路徑仍須 Windows 實機驗收。離線瀏覽器維持選用實驗，Shadow 不啟用策略。既有拖曳 BAT、原始 ZIP 與正式入庫閘門不變。
