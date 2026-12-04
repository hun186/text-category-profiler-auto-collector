# 綜合任務指示：TopicTree 核心分類圖 × ClassTable 中文顯示優先、解釋選填與 AI 備註 × 中英文訓練資料（修訂版 v12）

> **重要定位修正：** TopicTree.csv 是系統真正使用的分類／關係圖主體；ClassTable.csv 只是提供部分 label 的中文顯示名稱與必要解釋之選擇性輔助資料，歷來刻意不要求覆蓋所有 TopicTree 節點。本版保留原有類別設計、非階層語意關係、A／B1／B2 蒐文、繪圖及打包要求，維持「有價值才提出」的 ClassTable 建議，並增加全域 label 命名一致性與既有異常檢查，不為了填表而建立無用定義或阻擋蒐文。

我有一個以 CSV 儲存的混合式類別關係圖，結構為「母類別,子類別」，允許同一節點具有多個父類別。圖中主要包含階層上下位邊，也允許少量具有明確方向與獨立建模價值的非階層語意關係邊。現在想要擴充新類別。

此類別圖同時具有兩種用途：

1. 類別、主題與語意關係的結構化建模。
2. 資訊檢索時，由使用者選定較上層類別後，向下展開其後代節點並取得相關文章。

因此，新增類別與關係時，除了考量語意正確性、上下位結構及避免捷徑，也必須兼顧：

* 上層類別向下展開檢索時的合理召回率。
* 不同分類維度之間必要且有實質意義的檢索橋接。
* 未來新增相近主題時的可擴充性。
* 避免為提高召回率而建立過度寬泛、偶發或沒有穩定語意的關係。

針對【人工智慧與資料中心的電力及水資源需求】，依照既有的類別命名風格、分類粒度、連字號使用方式與層級設計，給出合適的類別 label，並完成下列工作。

> **本次目標類別／擴增主題定義：** 本提詞開頭 `針對【……】` 中括號內的文字，就是本次執行的「目標類別／擴增主題」。後續所有由 ChatGPT 新增或建議的邊，其「備註」欄都必須原樣帶入這個目標類別文字，不得自行翻譯、縮寫或改寫。若日後把本行改成 `針對【中國海警對臺離島灰色地帶施壓】`，則備註中應寫 `目標類別：中國海警對臺離島灰色地帶施壓`。


## 0. 執行前資料權威、輸入基準與交付模式（新增）
### 0.1 明確區分核心與選擇性輔助資料

1. `TopicTree.csv` 是**分類與檢索的主要依據**，正式關係邊格式 `#母類別,子類別,日期,關係,備註`。分類器流程、TXT 的 `#T#[正式 label]`、標籤目錄、主／次分類，以及圖的上下位可達性皆以 TopicTree 正式 label 為基準。原始圖節點集合是第一、二欄端點的聯集，包含非階層語意邊端點。
2. `ClassTable.csv` 是**選擇性的 UI 顯示／解釋表**，正式欄位 `ClassLabel,CT,Explanation,Notes`。介面欄位 `Chinese` 顯示資料鍵 `CT` 的繁體中文名稱，`Explanation` 顯示分類解釋，`Notes` 用來保存來源、建議理由與審核狀態；提供 Notes 不代表目前的 ColorTable UI 已顯示 Notes 欄（若要求顯示須另外修改介面）。**不是分類器判定 label 或決定 TopicTree 關係的權威**，也不是 TopicTree 全節點字典。
3. 歷來某些英文 label 不需額外顯示或解釋，因此**刻意沒有 ClassTable 記錄**。這是正常狀態，不得解讀成 CSV 不完整、阻擋蒐文的資料錯誤或必須補全的項目；但**「英文已清楚」不等於中文翻譯沒有顯示價值**，本次可為新 label 積極提供精確、自然的繁體中文顯示候選。
4. 兩表所記載的**相同 ClassLabel 字串**必須一致，但**兩份表的節點集合不需要相等**。`TopicTree` 新增節點不以存在 ClassTable 記錄為必要條件。缺少 CT 時仍可使用正式英文 label，中文繪圖可附臨時的中文顯示翻譯，不得將該翻譯誤稱為正式 ClassTable 內容。
5. 專案目前權威檔案路徑為 `ClassesTree/data/TopicTree.csv` 及 `BertScript/ClassTable.csv`；如使用者指定較新的附件快照，應以該快照作本次候選提議基準，報告記錄檔名與版本，不得悄悄混用。既有資料不得因提議自動覆寫。

### 0.2 分類節點盤點與 ClassTable 建議候選

以原樣 label（大小寫、空白、標點、半形連字號均需精確對應）定義：

- `T0`：本次原始 TopicTree 邊之 Source／Target 端點聯集。
- `C0`：本次原始 ClassTable 的 `ClassLabel` 集合。
- `E1`：本次 `新增邊.csv` 的 Source／Target 端點聯集。
- `N = E1 − T0`：**本次真正新增的圖節點**，完全由 TopicTree 的新增邊判定。
- `M`：本次建議為**真正新圖節點**新增 UI 中文名稱、必要解釋或維護備註的 ClassTable `ClassLabel` 集合。滿足 `M ⊆ N − C0`；對每個新增圖節點都應**主動評估中文顯示價值**，能給出正確、自然的繁體中文翻譯，即可構成建議理由，**不必等到 Explanation 有內容**。仍允許部分或全部節點不建議 metadata。

| 狀況 | 正確處理 |
| --- | --- |
| 圖中真正新增節點 `N` | 先考量分類結構與可檢索性，**不要求逐一建立 ClassTable 記錄** |
| 新圖節點能提供有用、準確的中文顯示名稱 | **優先提出 `CT`**，將合適節點列入 `ClassTable_新增條目.csv`；`Explanation` 可空白，不得為了填解釋而杜撰 |
| 既有 TopicTree 節點不在 ClassTable：`T0 − C0` | **正常、允許**；本次直接使用的舊節點若中文翻譯可提升顯示效果，也可**選擇性**列入 `ClassTable_既有節點補充建議.csv`（實際為新增 ClassTable row，Notes 使用 `AI新增`） |
| 既有 ClassTable 項不在 TopicTree：`C0 − T0` | 記錄供參考，不自動認定錯誤；可有歷史、獨立顯示等因素，不得強加圖邊 |
| 已在 ClassTable 但需說明修訂 | 僅有充分理由時另列 `ClassTable_既有條目修訂建議.csv`，不直接覆寫原表 |
| 新圖節點名稱已在 `C0` | 表示 metadata 已存在而圖上尚未出現；可評估重用此 metadata，**不是必然衝突**。若語意不同才判定撞名並要求人工查核 |

**三欄判定應分開：** `CT` 主要是改善介面中文閱讀，**即使英文 label 清楚，好的中文翻譯本身就有價值**；`Explanation` 只在縮寫、專有名詞、容易誤解、細部分類邊界或近義兄弟差異等情況補充，沒有必要即空白；`Notes` 是新增／修訂的可追溯 AI 提議標記，**不能被當成內容定義或核准紀錄**。以本次新圖節點及直接使用的既有圖節點為評估範圍，不必掃描所有歷史節點補齊。沒有合適中文翻譯、來源／語意不明或不值得增加維護成本時，可不新增該列；不得用機翻硬套、假資料或無意義解釋湊筆數。

### 0.2.1 ColorTable 畫面欄位與 ClassTable 的實際關係

使用者提供的介面「Colortable for Labels」目前可看到 `Color`、`Label`、`InfoScore`、`Chinese`、`nAnotSamples`、`Explanation` 等欄位，這不表示每一欄均儲存在 ClassTable。對本次模板新增的 metadata 而言：

- `Label`：原始 TopicTree 的正式英文 label，**不由 CT 取代**。
- `Chinese`：對應 `ClassTable.csv` 的 `CT`（繁體中文顯示）。**這是鼓勵增加候選 ClassTable row 的首要理由。**
- `Explanation`：對應 `ClassTable.csv` 的 `Explanation`，**可空白**，只在需要釐清專有名詞或分類邊界時撰寫。
- `Notes`：ClassTable 維護用的 AI 來源、理由、待審核狀態；**使用者提供的畫面未顯示 Notes 欄**，本任務只要求將 Notes 寫入候選 CSV，不要求改造介面或宣稱備註目前可見。
- `Color`、`InfoScore`、`nAnotSamples` 不屬於 ClassTable 四欄的新增候選任務；不可自行產生或宣稱它們來自 CT／Notes。

### 0.3 執行優先順序與審核邊界

依序優先完成：**TopicTree 類別與邊設計 → 結構／方向／捷徑／無環檢查 → 蒐集並核驗分類文本 → 在設計與蒐文中評估有價值的 ClassTable 建議**。ClassTable 可在設計階段先提出初稿、蒐文後補強，但**不得把它當作進入蒐文或完成 TopicTree 提案的必要閘門**。

本任務輸出候選邊與有價值的 metadata 建議；正式 `TopicTree.csv` 與 `ClassTable.csv` 均不應直接被覆寫，尚未核准的候選圖節點也不得宣稱已部署。若本次目標已有適合的 TopicTree 節點，優先重用並蒐文，不得為了新增 ClassTable 列而改建同義分類節點。

## 1. 建立新增類別、必要中間節點、階層邊、檢索橋接及必要語意關係邊

### 1.1 類別命名與主要路徑

請先分析現有 CSV 的類別命名風格、分類粒度、上下位關係、整體層級結構，以及半形連字號 `-` 在類別 label 中的使用方式，再完成下列事項：

1. 為新增主題、新增中間節點及底層細緻類別設計合適的類別 label。

2. 類別 label 必須延續原始 CSV 中最接近之既有分支與兄弟節點的命名慣例，但「延續命名慣例」不等於把完整祖先路徑機械式串入每一個子類別名稱。

2.1 **英文 label 大小寫一致性規則：**

   * 新增英文類別 label 原則上採用每個英文單字首字母大寫的命名方式，包括介系詞、連接詞及冠詞，例如 `And`、`Or`、`Of`、`In`、`On`、`For`、`To`、`With`、`By`、`From`、`The` 等。
   * 不採用一般英文標題中將部分介系詞、連接詞及冠詞小寫的慣例。
   * 專有名詞、品牌名稱、技術縮寫、國家代碼及具有特殊大小寫語意的名稱，應保留其正確寫法，例如 `COVID-19`、`US`、`CN`、`AI`、`OpenAI`、`iPhone` 等，不得機械式轉換大小寫。具有特定識別用途的既有名稱（例如惡意程式家族識別名稱）也應保留合理的原始寫法。
   * 本規則同樣適用於半形連字號 `-` 前後的各語意區塊。

   例如：

   正確：

   `Climate And Resource Security`

   `CN Coast Guard Pressure On TW Offshore Islands`

   `Extreme Heat-Heatwave Trends And Attribution`

   錯誤：

   `Climate and Resource Security`

   `CN Coast Guard Pressure on TW Offshore Islands`

   `Extreme Heat-Heatwave Trends and Attribution`

   此規則屬於本分類系統的全域命名慣例，優先於個別既有分支中偶發、不一致的大小寫寫法，但不代表可以直接修改既有正式 label。

2.2 **大小寫、空白字元、重複節點與既有命名異常檢查：**

   由於正式 label 同時作為分類圖節點識別鍵、ClassTable 索引鍵、訓練資料標籤及檔案系統目錄名稱，英文大小寫差異、多餘空白及不可見字元可能造成實際的資料一致性與分類結構問題，而非僅是文字顯示差異。

   每次執行分類擴增任務時，均應對原始 TopicTree、ClassTable 及本次候選新增 label 執行全域名稱一致性檢查，而不僅限於本次目標類別所涉及的既有分支。應以原始 CSV 欄位值為基準，不得在讀入時先行 strip、轉換大小寫或正規化而遺失異常證據；表頭之前的正常 UTF-8 BOM 不屬於 label 異常。

   新增類別前，必須執行：

   * 區分大小寫的精確名稱比對。
   * 不區分大小寫的名稱比對。
   * 是否符合第 2.1 點英文 label 大小寫一致性規則的檢查。
   * 前置空白、尾端空白及連續多餘空格檢查。
   * Tab、換行字元、不換行空格（Non-Breaking Space）、零寬字元（Zero-Width Character）、label 欄位內的 BOM 或其他非預期不可見字元檢查。
   * 全形與半形英數字元、空白及標點符號的異常混用檢查。
   * 外觀相近但實際 Unicode 字元不同的連字號、破折號及其他符號檢查，例如 U+002D、U+2010、U+2011、U+2013、U+2014、U+2212、U+FF0D；不得假設 Unicode 正規化必然將它們全部轉為同一字元。
   * 去除前後空白後的名稱比對。
   * 去除前後空白且不區分大小寫的名稱比對。
   * 必要的 Unicode 正規化及空白字元正規化比對，以辨識可能因字元編碼或顯示方式不同而產生的名稱衝突。
   * TopicTree 內部節點的名稱衝突及疑似重複節點檢查；同一正式節點正常出現在多條邊中，不等於重複節點異常。
   * ClassTable 內部 ClassLabel 的重複與名稱衝突檢查。
   * TopicTree 與 ClassTable 之間的疑似同義但字串不一致的 label 檢查。
   * 本次候選新增節點彼此之間，以及與既有節點之間的名稱衝突檢查。
   * 因上述名稱異常而可能造成的階層路徑斷裂、祖先／後代可達性異常及檢索範圍不完整檢查。

   例如，下列名稱雖然在語意上可能相同，但在實際程式字串比對中可能被視為不同的 label：

   `Climate and Resource Security`

   `Climate And Resource Security`

   `Climate And Resource Security␣`

   此處 `␣` 僅用於示意原始名稱中存在的尾端空白，不是正式 label 的一部分。

   若發現上述名稱異常或疑似重複節點，應進一步檢查：

   1. 是否實際代表相同的語意類別。
   2. 是否因大小寫、空白、不可見字元或其他字元差異而形成不同的圖節點。
   3. 是否造成既有階層路徑斷裂、祖先／後代可達性異常或檢索範圍不完整。
   4. 是否造成 TopicTree 與 ClassTable 之間的正式 label 無法精確對應。
   5. 是否可能造成訓練資料標籤分裂、資料目錄名稱不一致或其他程式相容性問題。
   6. 若依建議名稱進行統一，是否可能產生新的重複邊、自我指向邊、階層循環或其他結構衝突。只在獨立的模擬圖上評估，與正式候選邊檢核分開記錄，不得改寫原始圖。
   7. 特殊大小寫、符號或字元差異是否具有合理的專有名詞、品牌名稱、技術識別名稱或其他獨立語意，不應被機械式修正。

   上述大小寫轉換、空白清理、Unicode 正規化及其他名稱正規化處理，均僅作為異常偵測及疑似衝突辨識的輔助手段，不得直接取代原始正式 label，也不得僅因正規化後的字串相同，就直接認定兩個節點必須合併。

   TopicTree 與 ClassTable 的節點集合不要求完全相等。單純存在於其中一份 CSV 而未出現在另一份 CSV 的 label，不得因此直接判定為命名異常；只有具備具體名稱衝突、語意重複或其他異常證據時，才應列入修正建議。

   若確認為既有命名異常，應優先建議符合第 2.1 點命名規則、無非預期空白或不可見字元，且與實際類別語意一致的統一名稱，但不得擅自修改既有正式 CSV、合併節點或重新命名既有資料目錄。

   若發現相關異常，請另外輸出（UTF-8 BOM、標準 CSV quoting）：

   `既有類別命名異常與修正建議.csv`

   至少包含：

   * 異常所在檔案。
   * 原始資料列號及欄位名稱（說明列號計算方式；如含跨行欄位，應可定位原始 CSV 記錄）。
   * 原始類別名稱（必須保留實際原始字元，不得預先清理）。
   * 原始類別名稱的可視化表示（必要時標示空白、不可見字元或 Unicode Code Point）。
   * 建議統一名稱。
   * 異常類型。
   * 是否存在疑似相同的既有類別。
   * 受影響的既有關係邊。
   * TopicTree 結構及檢索影響。
   * ClassTable 可能受影響的項目。
   * 訓練資料目錄及 TXT 標籤的同步修正建議。
   * 名稱統一後可能產生的結構衝突。
   * 修正理由。
   * 審核狀態（待人工審核）。

   若同一異常 label 出現在多筆資料列或不同檔案，應完整列出其出現位置，不得只記錄其中一處，以利後續人工同步修正。

   應在新增邊檢核報告中明確記載已執行的檢查項目、掃描範圍、節點數量、異常數量及未執行項目；即使未發現異常亦須記載，不得在未實際執行檢查的情況下宣稱通過。

   若未取得實際訓練資料目錄、TXT 文件、模型標籤映射或其他相關檔案，只能提出可能受影響的項目及同步修正建議，不得宣稱已完成該等資料的實際檢查或修正。

   不得為了規避既有名稱異常，而另外建立語意相同的新類別或沒有實質意義的橋接邊。

   尚未經人工核准的既有 label 修正建議，不得視為已完成正式名稱遷移；本次新增邊若引用既有節點，仍須使用原始 TopicTree 中實際存在的精確 label，並在檢核報告中說明相關限制。

   若既有名稱衝突導致無法可靠判定本次新增邊應引用哪一個節點，應將受影響的候選邊列為待人工確認，不得任意選擇、擅自合併或以新增同義節點的方式規避問題。

3. 新增 label 時，應區分：

   * **圖上的結構路徑**：由 `contains` 邊保留完整祖先／父子關係。
   * **label 內的語意前綴**：只保留對辨識、分類邊界與維護真正有價值的最短穩定前綴。

   上層節點已經透過圖邊表達的資訊，若再寫進 label 並沒有增加辨識力，就屬於冗餘前綴，不應只是因為它是祖先節點而強制保留。

4. 若某個較下層主題本身已經形成清楚、穩定且具特殊性的「語意錨點（semantic anchor）」，其子類別應優先以該語意錨點作為前綴，而不是繼續把更上層的一般類別一路串入。

   例如，若圖上的結構為：

   `Grey Zone Conflicts`
   → `Maritime Coercion`
   → `CN Coast Guard Pressure On TW Offshore Islands`
   → `Patrol And Restricted Waters Operations`

   且 `CN Coast Guard Pressure On TW Offshore Islands` 已足以表達特殊主題與管理邊界，則底層 label 優先命名為：

   `CN Coast Guard Pressure On TW Offshore Islands-Patrol And Restricted Waters Operations`

   而不是機械式命名為：

   `Grey Zone Conflicts-Maritime Coercion-CN Coast Guard Pressure On TW Offshore Islands-Patrol And Restricted Waters Operations`

   前面的 `Grey Zone Conflicts → Maritime Coercion` 應繼續保留在圖的階層路徑中，但不必重複序列化到每個更下層 label。

5. 多層語意前綴仍然可以保留，但每一層都必須有實際辨識價值。特別是「具特殊性的主題／事件／政策／對象」加上「通用的下層分類概念」時，保留一至數層前綴通常有助於理解及管理。

   例如：

   `COVID-19 IPC For Community-Inspirational Story`

   `COVID-19 IPC For Community-Government Activity`

   此處 `COVID-19 IPC For Community` 是具特殊性的穩定語意錨點，而 `Inspirational Story`、`Government Activity` 是可泛化的通用分類概念，因此這種前綴繼承具有實質意義。

6. 若決定在 label 中保留語意前綴，半形連字號 `-` 僅用於分隔「保留的語意前綴」與「新增下層細項」。下層細項名稱本身仍以一般空格分隔英文單字，不得把每個英文單字都改成連字號連接。

   例如，若保留：

   `2026 US-Iran War`

   作為必要語意錨點，則：

   正確：

   `2026 US-Iran War-Humanitarian And Economic Impact`

   錯誤：

   `2026 US-Iran War Humanitarian And Economic Impact`

7. 同一直接父類別下的兄弟節點，應盡量採一致的「語意錨點層級」與命名方式；但不得為了表面一致而強迫所有後代承接完整父 label。若某一層祖先只提供一般性結構背景，而直接父類別或較短前綴已能完整辨識主題，可省略該祖先文字。

   判定時依序檢查：

   1. 去掉某一段祖先前綴後，是否仍能清楚辨識此類別的特殊主題？
   2. 是否仍能與最接近的兄弟／近鄰類別區分？
   3. 是否仍能從圖上的父子邊還原完整結構位置？
   4. 保留該前綴是否真的增加管理或閱讀價值，而非只是重複祖先資訊？

   若以上 1～3 皆為「是」，而第 4 為「否」，應優先省略該冗餘前綴。

7.1 **label 緊湊度檢查（軟性規則，不得用截斷或雜湊破壞正式 label）：**

   * 若 label 超過約 `100` 個字元，或出現超過 `3` 段以層級連字號串接的語意區塊，必須重新檢查是否存在只是在重複祖先路徑的前綴。
   * 若超過約 `120` 個字元仍決定保留，必須在結果說明中簡要說明每一段前綴不可省略的原因。
   * 此長度規則只是促使重新檢查語意冗餘，不是硬性裁切上限。不得把正式 label 截短、加 hash、加 `__xxxxxxxx`、任意縮寫，或為了檔案系統長度而改寫類別名稱。
   * 檔案系統路徑長度應由後續程式透過縮短「文章檔名」或其他技術方式處理，`#T#[正式類別 label]` 目錄名稱必須保持正式 label。

7.2 若原始 CSV 中最接近的既有兄弟節點具有不同的局部命名風格，在符合第 2.1 點全域大小寫規則及第 2.2 點名稱一致性要求的前提下，仍應優先尊重該局部分支的語意前綴、縮寫使用、命名粒度及結構慣例，但必須同時執行上述「語意錨點／冗餘前綴」判定，不得只因既有個別案例很長就無條件複製其全部祖先字串。

   既有分支中偶發的大小寫錯誤或名稱不一致，不得視為應繼承的局部命名慣例。

   結果說明中應列出所觀察到的既有命名範例及最終取捨理由。

8. 建立從既有上層類別到新增主題類別的完整主要分類路徑。

9. 若現有結構缺少必要的中間層級，應新增適當的中間節點，不得為縮短路徑而省略必要層級。

10. 依主題內容建立分類邊界清楚、粒度合理，且可取得足夠訓練資料的底層細緻類別。

11. 底層細緻類別不得僅是新聞標題、單一短期情節或過度狹窄的個別事件描述；應具有可持續蒐集多篇資料及進行文本分類的獨立價值。

12. 同一直接父類別下的底層兄弟節點，應盡可能採用相近且一致的分類維度。

   例如：

   * 不宜將「產業供應鏈角色」與「市場情緒」無條件放在同一層作為平行兄弟類別。
   * 不宜將「事件類型」與「事件影響結果」無條件混為同一分類軸。
   * 不宜將「技術種類」與「地理區域」直接作為同一層的互斥分類。

   若主題具有多個互相正交的分類維度，應優先選擇一個最適合作為主要分類軸；其他維度可透過：

   * 多父類別。
   * 檢索型橋接節點。
   * 非階層語意關係。
   * 其他合理的檢索路徑。

   加以表達。

13. 新增類別結構時，除了分類語意之外，必須同時評估：

   * 使用者由上層節點向下展開時，能否取得合理且有用的相關資訊。
   * 新增節點是否具有未來容納其他兄弟節點的擴充空間。
   * 是否為了解決單一案例而建立過度專用、難以重用的結構。

14. 類別 label 一經確定，必須在下列所有成果中完全一致，包括英文大小寫、空格、標點及半形連字號：

   * `新增邊.csv` 中的母類別與子類別名稱。
   * 中文與英文子圖中的正式節點名稱。
   * TXT 第一行的 `#T#[類別名稱]`。
   * TXT 所在子目錄的 `#T#[類別名稱]`。
   * 來源清單。
   * B1 單篇直接來源候選清單。
   * 資料統計表。
   * 正文抓取失敗或受限來源紀錄。
   * 待核驗或被剔除來源紀錄。
   * B1 後續核驗／轉換紀錄。


### 1.2 結構型交叉父類別、檢索型主題包含及橋接節點

本類別圖同時服務：

1. 類別結構建模。
2. 上層節點向下展開檢索。

因此，使用 `contains` 的階層邊可分為：

* 結構型直接包含。
* 檢索型主題包含。

兩者都可以形成祖先／後代關係，但建立標準不同。


#### 1.2.1 結構型直接包含

若 X 是 Y 的直接上位類別、類型、地區、事件、產業或其他明確的直接上位概念，可以建立：

`X → Y`

關係：

`contains`

此類關係表示一般分類結構中的直接上下位。


#### 1.2.2 檢索型主題包含

若 X 與 Y 並非嚴格集合論或本體論上的 subtype 關係，但符合下列條件：

1. 使用者選擇 X 並向下展開所有後代時，通常會合理期待取得 Y 所代表的資訊。

2. Y 是 X 主題範圍中穩定、可持續存在的資訊分支，而不是一次性事件、偶發關聯或單篇新聞造成的暫時關係。

3. 將 Y 納入 X 的向下檢索範圍具有明確且長期的資訊檢索價值。

4. 此關係具有可泛化性，未來可以合理容納其他相近兄弟節點。

5. 此關係不是單純的：
   * 因果關係。
   * 影響關係。
   * 支持關係。
   * 促進關係。
   * 共同出現。
   * 一般相關性。

則允許建立：

`檢索型主題包含`

此類邊的「關係」欄仍使用：

`contains`

但「備註」欄必須明確標記：

`新增檢索型主題包含`

以便與一般結構型 `contains` 區分。


#### 1.2.3 跨分類維度時應優先建立橋接節點

若 X 與 Y 橫跨明顯不同的分類維度，例如：

* 技術 → 公司。
* 技術 → 金融市場。
* 產業 → 區域市場。
* 政策 → 企業。
* 基礎設施 → 商業供應鏈。
* 研究領域 → 產業應用。

即使兩者具有高度檢索價值，原則上也不得直接跨越多個語意層次建立：

`X → Y`

應先檢查：

1. 原始 CSV 是否已有合適的橋接節點。
2. 是否可以重用既有中間層級。
3. 若沒有，是否有必要建立一個或多個具有實際分類意義的橋接中間節點。

例如：

`Renewable Energy`
→ `Renewable Energy-Industry And Market`
→ `Renewable Energy-Industry And Market-Energy Storage Companies`
→ `Energy Storage Company Development`

此例只用來說明跨分類維度時的橋接方法，不表示上述節點一定存在於原始 CSV，也不得機械式套用到本次主題。

此例中：

* `Renewable Energy` 是技術／主題領域。
* `Industry And Market` 將技術主題轉入產業與市場維度。
* `Energy Storage Companies` 再轉入企業維度。
* 最後才與公司發展類別形成合理檢索路徑。

這比直接建立：

`Renewable Energy → Energy Storage Company Development`

更能維持結構語意，也具有較好的未來擴充性。


#### 1.2.4 橋接中間節點的品質要求

橋接節點必須符合：

1. 本身具有可理解、穩定且可持續的主題意義。

2. 不得只是為了把 X 與 Y 接起來，而建立沒有實質語意的虛構節點。

3. 應盡可能具有未來容納其他兄弟節點的能力。

4. 優先考慮可泛化的橋接概念，例如：

   * Industry And Market
   * Companies And Organizations
   * Supply Chain
   * Commercial Applications
   * Regional Market
   * Economic And Market Impact

   但這些僅是可能的語意形式，不得不分析原始 CSV 就直接套用。

5. 不得建立只服務單一葉節點、且沒有其他合理擴充可能的人工橋接節點。

6. 若已有語意相同或高度近似的既有節點，應優先重用，不得重複建立近義中間節點。

7. 橋接節點的命名仍必須遵守第 1.1 節的局部命名風格與半形連字號規則。

8. 若建立橋接路徑後已能由 X 到達 Y，不得再另外建立跨越橋接節點的直接 `X → Y` 捷徑。


#### 1.2.5 多父類別

同一新增節點可以同時具有：

* 一條主要結構分類路徑。
* 一條或多條結構型交叉父類別路徑。
* 一條或多條檢索型主題包含路徑。

只要每條路徑：

1. 都具有獨立且明確的分類或檢索意義。
2. 不形成傳遞性捷徑。
3. 不形成循環。
4. 不只是一般相關關係。

即可保留。

不得因新增節點已有主要父類別，就忽略其他真正具有分類或檢索價值的合理父路徑。


### 1.3 新增邊的關係類型與判定規則

原始 CSV 為混合式類別關係圖，同時包含：

1. 結構型階層邊。
2. 檢索型主題包含階層邊。
3. 少量具有明確語意的非階層關係邊。

新增邊必須先判定屬於哪一種類型。


#### 1.3.1 階層包含邊

`contains` 可以表示：

A. 結構型直接包含。

B. 經第 1.2 節判定成立的檢索型主題包含。

兩者都會進入本類別圖的：

* 祖先關係。
* 後代關係。
* 多父類別路徑。
* 上層類別向下展開檢索。

主要分類路徑、必要中間節點、底層細緻類別及結構型交叉父類別，原則上屬於結構型階層包含。

具有穩定檢索價值但跨越分類維度的關係，則必須依第 1.2 節判斷是否應透過橋接節點建立檢索型主題包含。

不得僅因兩個類別：

* 主題相關。
* 經常共同出現。
* 彼此影響。
* 存在因果、時間、政策、軍事、外交或協作關係。
* 偶爾適合互相檢索。

就直接使用 `contains`。

「適合互相檢索」本身仍不足以建立 `contains`。

只有在：

* 檢索需求穩定。
* 主題範圍合理。
* 具有長期結構價值。
* 必要時已透過合理橋接節點跨越分類維度。

的情況下，才能建立檢索型主題包含。


#### 1.3.2 明確的非階層語意關係邊

若 X 與 Y 不構成：

* 結構型上下位包含。
* 合理的檢索型主題包含。

但兩者具有直接、明確且有獨立建模價值的方向性關係，可以建立非階層語意關係邊。

##### 1.3.2.1 非階層語意關係邊的欄位方向

對非階層語意關係邊而言，CSV 欄位名稱雖仍沿用：

`#母類別,子類別,日期,關係,備註`

但「母類別」與「子類別」僅為歷史欄位名稱，不表示該兩個節點具有真正的父子或上下位關係。

非階層語意關係邊一律解讀為：

`第一欄節點（Source） → 關係（Relation） → 第二欄節點（Target）`

亦即每一條非階層語意邊必須能直接讀成：

`Source Relation Target`

不得先決定哪一個節點較像「母類別」、哪一個較像「新增類別」，再為了套用既有關係詞而反向排列兩個節點。

對具有明確施動者、提供者、支持者、影響來源或能力來源的關係，應優先將真正的語意施動者／來源置於第一欄 Source，將接受作用、支持或影響的對象置於第二欄 Target；關係詞則必須與此方向一致。

尤其在「支持」關係中，若本次真正希望建模的是：

`支持者 → 被支持對象`

則應優先表示為：

`支持者 → 被支持對象 → supports`

例如：

`PLA Navy → PLA Capability To Blockade And Quarantine TW-Maritime Interdiction And Sea Control → supports`

應直接解讀為：

`PLA Navy supports PLA Capability To Blockade And Quarantine TW-Maritime Interdiction And Sea Control.`

不應僅為了沿用被動語態 `is supported by`，而把兩個節點倒置成：

`PLA Capability To Blockade And Quarantine TW-Maritime Interdiction And Sea Control → PLA Navy → is supported by`

除非本次建模確實希望以「被支持對象 → 支持來源」作為 Source → Target 的方向。

##### 1.3.2.2 關係名稱沿用與反向對應關係

應優先沿用原始 CSV 已存在、拼寫完全一致，且「語意與方向均適用」的非階層關係名稱，例如：

* `is affected by`
* `is supported by`
* `can be improved with`
* `can be achieved with`

`is the type of` 原則上表示類型上的上下位關係，不列入一般非階層語意關係。

原始 CSV 中既有的 `is the type of` 邊，應依第 1.3.3 節判斷是否納入階層可達性檢查；本次新增的階層邊仍統一使用：

`contains`

為保持既有資料相容性，原始 CSV 已存在的關係名稱與舊邊不要求在本次任務中回溯修改。

但「沿用既有關係名稱」不得凌駕於本次新增邊的 Source／Target 語意方向正確性之上。

若原始 CSV 目前只存在某關係的反向／被動形式，而直接沿用該形式會迫使 Source 與 Target 顛倒，造成與本次真正希望建模的自然方向不一致，則不得僅為沿用既有拼寫而交換兩個節點。

此時只有在本提詞已明確定義「正向／反向對應關係詞」時，才可使用其對應形式；不得自行創造新的同義詞、反義詞、主動詞或模糊關係。

目前明確允許的正反向關係對為：

`is supported by` ↔ `supports`

其語意方向為：

`A is supported by B`

等價於：

`B supports A`

因此，若本次新增邊真正希望表達「B 支持 A」，且希望以支持者 B 作為 Source，則應輸出：

`B → A → supports`

而不是為了沿用 `is supported by` 而輸出：

`A → B → is supported by`

原始 CSV 中既有的 `is supported by` 邊可以保留原狀；本規則只決定本次新增邊的方向與關係詞。

若日後確有其他關係需要正反向表示，應先在本節明確加入對應表，再允許新增邊使用；不得由模型自行推導後擴充 relation vocabulary。

例如，若原始 CSV 目前使用拼寫不一致的舊關係名稱：

`is supporting by`

在原始資料尚未統一修正前，不得自行把它局部改寫成其他近義拼寫；除非本提詞已像 `is supported by ↔ supports` 一樣明確定義其正反向對應規則。

##### 1.3.2.3 非階層語意關係的建立條件

非階層語意關係邊屬於例外性補充，不是每個新增節點都必須建立，也沒有最低數量要求。

若沒有直接、明確且有獨立建模價值的語意關係，可以是：

`0 條`

不得為了增加圖面連線或替節點安排位置而勉強新增。

建立非階層語意關係邊時，必須符合：

1. 能以完整句子清楚說明 X 與 Y 之間的方向性關係。

2. 關係具有獨立建模價值，不是只為了讓節點在圖中看起來有位置。

3. 不得僅因兩者相關、共同出現或適合互相檢索而建立。

4. 禁止使用語意過度寬泛的：

   * `related_to`
   * `associated_with`
   * `linked_to`

5. 若原始 CSV 中沒有適合的關係名稱，且本提詞也沒有明確定義可使用的正反向對應關係詞，不得自行創造模糊或未定義關係；應省略該邊，並在結果說明中列為未採用候選邊。

6. 非階層語意關係邊不得稱為主要層級邊、結構型交叉父類別邊或檢索型主題包含邊。

7. 非階層語意關係邊不得被當作上下位祖先、後代或多重父類別路徑。

8. 若實際需求是：

   `使用者選擇 X 時，希望能透過向下展開機制取得 Y`

   不得只因 X 與 Y 不是嚴格 subtype，就一律改成非階層語意關係。

   此時應先依第 1.2 節檢查：

   * 是否具有長期穩定檢索價值。
   * 是否能建立具有實質意義的橋接節點。
   * 是否適合形成檢索型主題包含路徑。

   只有不適合形成穩定祖先／後代關係時，才使用非階層語意邊。

例如，原始 CSV 中若存在：

`Agriculture → Agricultural Biotechnology`

其關係為：

`can be improved with`

依照 Source 到 Target 的方向，這條邊表示：

`Agriculture can be improved with Agricultural Biotechnology.`

這不是：

`Agriculture contains Agricultural Biotechnology`

的上下位關係，而是「農業可以透過農業生物技術獲得改善」的直接方法關係，因此適合使用：

`can be improved with`

此例中既有方向與既有關係詞本身一致，因此不需要交換節點或創造新的關係詞。

這類具有明確方向及具體語意的關係可以保留；但不得僅因兩個節點在主題上相關，就改用一般性的 `related_to`。


#### 1.3.3 傳遞性捷徑與循環檢查

對每一條候選階層邊：

`X → Y`

必須以：

`原始既有階層邊＋本次其他候選階層邊`

共同檢查。

階層可達圖必須同時納入：

1. 原始 CSV 中關係為 `contains` 的邊。

2. 原始 CSV 中關係欄為空白，但依母類別與子類別語意可以確認為舊式階層邊者。

3. 原始 CSV 中使用 `is the type of`，且實際語意確實為類型上下位關係者。

4. 本次候選新增的結構型 `contains`。

5. 本次候選新增的檢索型主題包含 `contains`。

檢查候選邊：

`X → Y`

時，應先暫時移除該候選邊。

然後：

1. 若 X 仍可經由一個或多個中間節點到達 Y：

   則：

   `X → Y`

   為傳遞性捷徑，必須刪除。

2. 若 X 無法經由其他階層路徑到達 Y，才進一步檢查其是否符合：
   * 結構型直接包含；
   * 或第 1.2 節規定的檢索型主題包含。

3. 多個不同父類別連向同一子類別，只有在各自具有獨立結構或檢索意義，且不存在替代路徑時，才能保留。

4. 不得產生：

   `A → B → C → A`

   等階層循環。

5. 若已存在：

   `A → Bridge1 → Bridge2 → B`

   則不得再建立：

   `A → B`

   即使直接連線在檢索上也具有價值。

6. 不得建立橋接節點後，又另外保留原本跨越橋接層級的直接捷徑。

7. 不得為了規避捷徑檢查，刻意新增沒有實質分類意義的橋接節點。

8. 不得把被判定為捷徑或不成立的 `contains` 候選邊，改成：

   * `related_to`
   * `associated_with`
   * `linked_to`

   或其他模糊關係後保留。

9. 只有在 X 與 Y 另外存在可清楚命名、可獨立驗證的直接語意關係時，才可另行建立非階層語意邊；不得只為規避捷徑規則而更換關係名稱。


### 1.4 新增邊 CSV

將本次所有新增邊存成：

`新增邊.csv`

內容應包括：

* 主要分類路徑的邊。
* 新增必要中間節點產生的邊。
* 新增類別與底層細緻類別之間的邊。
* 結構型交叉父類別邊。
* 檢索型主題包含邊。
* 檢索橋接中間節點產生的階層邊。
* 必要且符合第 1.3.2 節規定的明確非階層語意關係邊。

不得重複輸出原始 CSV 已存在的邊。

欄位名稱、順序及內容格式必須完全比照原始 CSV，例如：

`#母類別,子類別,日期,關係,備註`

所有由 ChatGPT 分析、設計或建議新增的邊，其「備註」欄都必須同時包含：

1. 這條邊的新增目的／判定理由。
2. `目標類別：本次提詞開頭【……】中的原始文字`。
3. 最後統一以 `；＠ChatGPT` 結尾。

固定格式：

`[新增目的／判定理由]；目標類別：[本次目標類別]；＠ChatGPT`

例如，若本次提詞為 `針對【中國海警對臺離島灰色地帶施壓】`：

`新增主要層級；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

`新增必要中間節點；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

`新增底層細緻類別；依海上灰色地帶施壓手段區分巡航與禁限制水域行動；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

`新增結構型交叉父類別；補充其他分類維度的直接上下位關係；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

`新增檢索型主題包含；供上層主題向下展開取得相關資訊；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

`新增檢索橋接中間節點；建立跨分類維度之穩定檢索路徑；目標類別：中國海警對臺離島灰色地帶施壓；＠ChatGPT`

不得只寫 `＠ChatGPT` 而漏掉本次目標類別，也不得把「實際新增子類別名稱」誤當成本次目標類別；此處的目標類別固定指提詞開頭 `針對【……】` 的內容。

新增階層邊的「關係」欄統一填寫：

`contains`

新增非階層語意關係邊時，必須依第 1.3.2 節執行 Source／Relation／Target 方向判定。

對非階層語意邊而言，CSV 雖仍使用歷史欄位名稱 `#母類別,子類別`，但實際語意固定解讀為：

`第一欄 Source → 關係 Relation → 第二欄 Target`

應優先使用原始 CSV 已存在，且「語意與方向均確實適用」的明確關係名稱。

若既有關係只有反向／被動形式，可使用第 1.3.2 節已明確定義的正反向對應關係。

目前明確允許：

`is supported by` ↔ `supports`

因此，若語意為「PLA Navy 支持某項能力」，應輸出：

`PLA Navy,能力類別,日期,supports,備註`

而不得僅為了沿用 `is supported by`，反向輸出成：

`能力類別,PLA Navy,日期,is supported by,備註`

除非真正希望建模的 Source → Target 方向就是「能力類別 → PLA Navy」。

除本提詞明確定義的正反向關係對外，不得自行創造新的 relation vocabulary。

不得使用：

* `related_to`
* `associated_with`
* `linked_to`

等一般性關係。

不得把不成立或構成捷徑的 `contains` 邊，改成非階層關係後保留。

結果說明請將新增邊分成：

1. 主要結構層級邊。
2. 結構型交叉父類別邊。
3. 檢索型主題包含／橋接階層邊。
4. 明確非階層語意關係邊。

若存在經分析後未採用的重要候選邊，請另外建立：

`未採用候選邊.csv`

至少包含：

* 候選類型。
* 母類別。
* 子類別。
* 原本考慮的關係。
* 判定。
* 未採用理由。
* 若適用，建議的橋接方式或替代處理方式。


### 1.4.1 ClassTable 新增條目：中文顯示優先、Explanation 選填

`新增邊.csv` 仍是分類圖建模主成果；AI 必須順帶檢視本次新設計的正式英文 label 是否值得提供 `Chinese` 顯示文字，**建議積極提出清楚、自然的繁體中文譯名**，而不是只在英文艱澀時才提出。是否納入 ClassTable 候選仍須考慮維護價值；無候選亦不阻擋 TopicTree 或蒐文成果。

候選檔案：`ClassTable_新增條目.csv`，正式欄位及順序固定：

`ClassLabel,CT,Explanation,Notes`

逐欄規則：

1. **`ClassLabel` 是索引鍵，不是顯示譯名。** 必須與本次 `新增邊.csv` 中確定的、原始 TopicTree 尚不存在的正式英文 label 逐字一致（大小寫、空格、標點、連字號都不得修改），且原本 ClassTable 尚無該 ClassLabel。只針對圖上真正新增節點；existing TopicTree 節點另由 1.4.2 處理。
2. **`CT` 是介面 `Chinese` 欄文字，積極提供。** 使用繁體中文、易讀且忠於原類別含義；有穩定慣用譯名優先採用，專有名詞或縮寫可保留必要原文。即使類別很簡單，中文顯示也可能有價值；沒有可確定譯名時不猜測、不用臆造翻譯硬填。候選 row 一經建立，`CT` 必須非空（符合現行 schema）。
3. **`Explanation` 只在必要時填寫，允許空字串。** 用於縮寫說明、專門範疇、納入／排除邊界、與易混淆兄弟類別的差別，或影響文本分類判斷的必要背景。可以用一至三句清楚描述，不必強迫每列有內容；不得寫同義反覆、空泛套話、新聞猜測或把 Notes 的審核流程寫到 Explanation。
4. **`Notes` 是 AI 來源與審核資訊，不是分類定義。** 所有 AI 提議的候選 row 都使用 `AI新增`，保留來源（可為來源類型或真實可核驗的文章 URL）、簡短具體理由和 `待人工審核`。推薦格式：

   `AI新增｜日期=YYYY-MM-DD｜來源=新聞文本｜理由=新增中文顯示名稱，便於介面辨識｜狀態=待人工審核`

   若主要動機是分類缺口，可寫：

   `AI新增｜日期=YYYY-MM-DD｜來源=新聞文本｜理由=現有類別涵蓋不足｜狀態=待人工審核`

   可依需要加 `｜目標類別=【本次提詞目標原文】` 與可核驗直接網址；但**「來源=新聞文本」僅是來源類型，不代表已核實特定新聞內容**。來源無證據時寫 `來源=本次類別分析（待核驗）`，不得杜撰文章或網址。日期使用實際執行日期，不得將範例日期固定套到日後任務。
5. `AI新增` 語意是**新增 ClassTable 表列的候選建議**，不等同於「此 TopicTree 節點由 AI 新建」、正式 CSV 已修改或已經核准；`Notes` 中的 `狀態=待人工審核` 必須保留直到有實際核准結果。它也與 TopicTree 新邊備註使用 `；＠ChatGPT` 的要求不同，不能混用欄位規則。
6. 候選行按 `ClassLabel` 字典序確定性排序，禁止重複 `ClassLabel`；不同 label 同 CT 不應自行合併，僅在必要時警示。使用 UTF-8 BOM、標準 CSV quoting，保全內含逗號、引號與換行的文字，不新增未定義欄位。

**情境示例（非指示新增這些現有類別）：**

| Label 語意 | CT | Explanation | Notes |
| --- | --- | --- | --- |
| `Scrap` | 垃圾 | 空白即可 | 若原已在 ClassTable，不再提新增 |
| `CN Weak Domestic Demand` | 中國內需疲弱 | 可以留空；若蒐文後發現分類歧義，再說明其與房地產危機或消費信心的區分 | 若圖節點已存在而 ClassTable 尚無，應走「既有節點補充建議」；此 row 的 Notes 仍用 `AI新增` |
| 新增的專業細分類別 | 準確的繁體中文譯名 | 特別容易誤判時，補充納入／排除與相鄰類別差異 | `AI新增｜…｜狀態=待人工審核` |

實際正式候選 CSV 只填真實比對後符合本節條件的項目；上表只說明 CT/Explanation/Notes 的分工。**不為了填滿所有新圖節點而湊 ClassTable 數量，也不因 Explanation 留空而判定該列無效。**

### 1.4.2 既有 TopicTree 節點的中文顯示補充與既有 ClassTable 修訂

有兩種不同操作，不能混淆：

**A. 原 TopicTree 中已有 label，但 ClassTable 完全沒有該 row。**

- 這是正常歷史設計，不當成缺漏或強制修復。
- 如果這次主題實際使用該節點，**適度優先考慮補一筆 `CT` 以改善 Chinese 欄**；需要時才補 Explanation。
- 輸出 `ClassTable_既有節點補充建議.csv`，欄位仍是 `ClassLabel,CT,Explanation,Notes`，且此時 Notes 應用 `AI新增`（因為是在**新增 ClassTable row**），不得只因 TopicTree 節點早已存在就誤寫 `AI補充`。
- 不必掃描整個 TopicTree，為每個沒進 ClassTable 的歷史節點製造候選。

**B. ClassTable 已經有相同 ClassLabel 的 row，但需修訂 CT 或 Explanation。**

- 只在真實中文翻譯錯誤、定義不清或蒐文揭露分類混淆時建議修訂，不得默默覆寫原值。
- 輸出 `ClassTable_既有條目修訂建議.csv`，保留**原值、建議新值、修改欄位、修訂原因、實際來源／例證、建議 Notes**，方便人工審查差異（這個差異檔不是正式四欄 ClassTable，需明確標示為 review-only）。
- 新建議 Notes 用 `AI補充｜日期=YYYY-MM-DD｜來源=…｜理由=…｜狀態=待人工審核`；原有人工 Notes 必須保留在原值或 diff，不能以 AI 新文字不留痕跡覆蓋。
- 若原本 CT 正確且只需要 Explanation，應只建議修改 Explanation；如果只需要優化中文顯示，則只建議修改 CT，不把 Notes 用作分類說明。

**C. 來源和蒐文回饋。**

- 分類邊界或粒度問題先回饋 TopicTree 候選圖設計；如有 UI 顯示與辨識價值，再調整 ClassTable 候選。
- AI 提議須有原因；來源可標示 `新聞文本`、`類別結構分析` 等來源類型，但**若聲稱某篇文章支持某個類別或修訂，必須保留真實直接網址／來源識別**，不得用籠統來源類型取代實證。
- 未確認的來源應明確標 `待核驗`；任何 ClassTable 提議都不應立即更新正式 CSV，也不應將 Notes 視為合併授權。

### 1.4.3 分流驗證、現有工具限制及審核

建立集合：

- `T0`：原始 TopicTree 兩端點聯集；`C0`：原始 ClassTable ClassLabel 集合；`E1`：新增邊兩端點聯集；`N = E1 − T0`。
- `M`：真正新圖節點的 ClassTable 新增建議 ClassLabel；**`M ⊆ N − C0`**，不要求 `M = N`。
- `H`：`ClassTable_既有節點補充建議.csv` 的 ClassLabel；**`H ⊆ T0 − C0`**，只為本次有價值的既有圖節點增添中文顯示。
- 修訂建議的 ClassLabel 必須屬於 `C0`，且保留原值／新值差異；它不是新的 ClassTable row。
- `M` 與 `H` 不可重複；凡被建議新增的 ClassTable row 均應符合固定四欄與 CT 非空；Explanation 可空白，Notes 對 AI 候選不可空白。

**重要：目前 repo 的 `python -m BertScript.class_table_metadata merge` 採用的契約仍是全量候選：** 

`candidate labels == 新增邊的端點 − 原始 TopicTree 的端點`

並且會拒絕與原 ClassTable 同名的新增候選。這是**現有工具限制，不是本次任務的類別完整性要求**。因此若只產生選擇性 `M`，不得為了通過該工具而補齊所有新圖節點；不能拿舊 `merge` 指令驗證部分候選。僅在符合其既有全量契約時，才可將 `merge` 結果輸出為 `review-ClassTable.csv` 供人工審閱。

可在實際專案環境下執行 `python -m BertScript.class_table_metadata validate --json` 做 schema 與既有狀態檢查，**不要使用要求兩表節點集合相等的嚴格模式**來否決正常歷史資料。工具仍可能對 `T0 − C0` 給 warning，這不表示本任務失敗。若沒有實際執行，報告必須說「未執行」，不得虛稱通過。現有正式檔不經人工批准不得覆寫。

### 1.5 類別圖輸出前檢查

請確認：

另須依第 1.1 節 2.1、2.2 完成全域 label 命名一致性檢查，將實際掃描結果及既有異常列入新增邊檢核報告；未核准的名稱遷移不得混入正式候選邊。

1. 主要分類路徑完整。

2. 未省略必要的中間節點。

3. 底層細緻類別的粒度合理。

4. 同一直接父類別下的底層兄弟節點，分類軸基本一致。

5. 已主動檢查可能的結構型交叉父類別。

6. 已主動檢查可能具有長期檢索價值的其他分類路徑。

7. 結構型 `contains` 邊均為合理的直接上下位關係。

8. 檢索型 `contains` 均符合第 1.2 節的穩定主題範圍與檢索價值要求。

9. 未將一般相關關係誤判為上下位或檢索型包含。

10. 不存在可由其他階層路徑取代的捷徑邊。

11. 不存在循環。

12. 未重複輸出原始 CSV 已存在的邊。

13. 所有 ChatGPT 新增邊的備註皆同時包含：

    * 具體新增目的／判定理由。
    * `目標類別：本次提詞開頭【……】中的原始文字`。
    * 並以 `；＠ChatGPT` 結尾。

14. 所有新增下層細項均已執行「語意錨點／冗餘前綴」檢查；只保留對辨識、分類邊界與維護具有實質價值的前綴。若保留層級前綴，已使用半形連字號 `-` 分隔，未以空格取代層級分隔符號。

14.1 已對超過約 `100` 個字元或超過 `3` 段層級語意區塊的 label 重新檢查；若仍超過約 `120` 個字元，結果說明已交代不可省略的理由。正式 label 未被截斷、hash 化或加上 `__xxxxxxxx`。

15. CSV 節點名稱、TXT 第一行、TXT 目錄名稱、來源清單及統計資料中的 label 完全一致；任何檔案路徑長度問題都不得透過改寫 `#T#[正式類別 label]` 解決。

16. 捷徑檢查已納入原始 CSV 中關係欄空白、但實際屬於階層關係的舊邊。

17. 捷徑檢查已同時納入結構型與檢索型 `contains`。

18. 未將被判定為捷徑的 `contains` 邊改成其他關係後保留。

19. 所有非階層語意邊均已執行 Source–Relation–Target 方向檢查：

    * 第一欄視為 Source。
    * 第二欄視為 Target。
    * 必須能直接讀成 `Source Relation Target`。
    * 若存在自然且明確的施動者／提供者／支持者／影響來源，已優先將其置於 Source。
    * 未為了套用既有的被動關係詞，而不必要地反轉 Source 與 Target。
    * 若使用已明確定義的正反向關係對，例如 `is supported by ↔ supports`，其方向與語意完全一致。

19.1 對每一條新增非階層語意邊，輸出前均已在內部改寫成完整句子：

`第一欄 + 關係 + 第二欄`

若該句雖文法成立，但與實際希望建模的「誰對誰產生作用」方向相反，已重新決定 Source／Target，並在本提詞允許的 relation vocabulary 或已明確定義的正反向關係對中選擇正確關係詞。不得為了沿用被動語態而顛倒實際建模方向。

20. 不存在 `related_to`、`associated_with`、`linked_to` 等模糊關係。

21. 非階層語意邊未被誤稱為主要層級邊、交叉父類別邊或檢索型包含邊。

22. 已檢查是否存在具有長期穩定檢索價值、但因跨分類維度而需要橋接的關係。

23. 每個檢索橋接中間節點本身皆具有可理解、可持續且可擴充的主題意義。

24. 未建立只為連接單一葉節點、沒有其他合理擴充可能的人工橋接節點。

25. 若已有橋接可達路徑，未再保留跨越中間節點的直接 `contains` 捷徑。

26. 對重要上層主題已檢查：使用者選定該節點並展開所有後代時，能否取得合理且有價值的相關資訊。

27. 所有檢索型主題包含邊均已在備註中明確標示，未與一般結構型 `contains` 混淆。

28. 結果說明已將：
    * 結構階層邊。
    * 檢索型階層邊。
    * 非階層語意關係邊。
    
    分開列出。


### 1.5.1 類別圖與 UI 輔助 metadata 候選檢查

在繪圖與蒐文前，確認：

1. **TopicTree 優先**：新節點／關係語意、Source/Target 方向、跨維度橋接、傳遞性捷徑、循環與重複檢查成立。
2. `TXT #T#[英文正式 ClassLabel]`、分類目錄、來源清單與統計一律使用 TopicTree 正式 label；CT 僅供中文介面顯示，不是另一套分類 key。
3. 每個新圖節點都已評估**是否可提供良好的中文名稱**，但可以經合理原因不新增 ClassTable；**Explanation 不要求每列都有內容**。
4. 新圖節點的 metadata 候選符合 `M ⊆ N − C0`；既有圖節點但未建 ClassTable 的中文顯示建議符合 `H ⊆ T0 − C0`，兩者分流、不重複。
5. `CT` 繁體中文譯名精確自然，不悄悄擴大原英文分類意義；`Explanation` 有需要才描述定義與邊界，可空白；所有 AI 提議的 `Notes` 標示 `AI新增`（新增 row）或 `AI補充`（修改既有 row）、實際理由、來源／待核驗和 `待人工審核`。
6. 中文類別圖可優先用已有 `CT`；沒有已登錄 CT 時可用臨時翻譯繪圖，**不得宣稱已寫入 ClassTable**。
7. 既有 ClassTable 未登錄某些圖節點是正常狀態，不得要求完全覆蓋，也不得因為有候選中文名而修改 TopicTree 結構。
8. 不修改既有人工 CT／Explanation／Notes 的正式內容，修訂一律以 old/new 差異與 review 狀態呈現；不使用現有全量 merge 工具強迫補齊部分 metadata 候選。
9. 若候選 metadata 出錯，修正其翻譯、類別對應或備註，不得刪除原本合理的 TopicTree 節點來迎合 metadata 規則。

## 2. 繪製新增類別子圖

把新增類別向上及向下可達的相關類別子圖畫出來，分別提供：

* 中文類別名稱 Markdown。
* 中文類別名稱 PNG。
* 英文類別名稱 Markdown。
* 英文類別名稱 PNG。

繪圖要求：

1. 同時呈現：
   * 既有結構型階層邊。
   * 新增結構型階層邊。
   * 結構型交叉父類別邊。
   * 檢索型主題包含／橋接階層邊。
   * 若存在，明確非階層語意關係邊。

2. 檢索型主題包含雖然「關係」欄同樣使用 `contains`，仍應在圖中使用與一般結構型階層不同的：
   * 顏色；
   * 或線型；
   * 或其他清楚可辨識的視覺方式。

3. 非階層語意關係邊亦須使用不同的線條樣式或顏色。

4. 圖例中至少區分：
   * 結構型階層。
   * 檢索型主題包含／橋接階層。
   * 非階層語意關係。

5. PNG 使用美觀、易辨識且能區分節點層級與分支的配色。

6. 節點內文字在不超出外框的前提下盡量放大。

7. 避免節點、文字及連線互相遮蔽。

8. 圖面風格比照提供的範例圖。

9. 中文圖與英文圖的類別結構必須完全一致。

10. 中文圖可把英文正式 label 翻譯成適當中文顯示名稱；如果既有 ClassTable 有 `CT` 可優先使用。**沒有 CT 也可以正常繪圖**，使用清楚標示的臨時中文翻譯即可；若臨時翻譯自然且值得在 Chinese 欄長期顯示，可**另提 ClassTable 候選**，但不得直接寫入正式 CSV。所有正式：

    * CSV。
    * TXT。
    * 目錄。
    * 來源清單。
    * 統計資料。

    仍以最終確定的正式 label 為準。


## 3. 蒐集文本分類訓練資料

### 3.1 數量、語言、A／B1／B2 優先順序及目錄

針對每一個新增的底層細緻類別，中文與英文分別蒐集資料。

每個底層類別、每個語言版本的理想目標為：

`100 份經內容核驗的 A 類單篇來源`

但實務上的主要「單篇來源取得目標」為：

`A + B1 ≥ 100 個單篇直接來源`

B2 搜尋結果集合不計入上述 100 個單篇直接來源。

來源可包括：

* 新聞。
* 智庫分析報告。
* 研究文章。
* 政府資料。
* 國際組織資料。
* 交易所資料。
* 研究機構資料。
* 公司公告。
* 產業研究。
* 其他可信賴來源。


資料依完成程度分為以下三類。


#### A 類：經內容核驗的單篇來源

A 類必須：

1. 已取得真實且特定的單篇文章、報告、研究、公告或其他直接來源網址。

2. 已實際閱讀足以判斷主要內容的：
   * 正文。
   * 報告內容。
   * executive summary。
   * abstract。
   * 導言。
   * 實質摘要。
   * 其他足以判斷主要敘事的來源文字。

3. 已完成分類判定。

4. 已比較最接近的兄弟類別。

5. 可以可靠決定 Primary label。

A 類為最高品質來源，也是已完成分類核驗的正式訓練樣本來源。


#### B1 類：待正文核驗的單篇直接來源候選

B1 必須已取得：

1. 真實且特定的單篇文章、報告、公告、研究或其他直接網址。

2. 真實來源標題。

3. 發布網站或機構。

4. 可取得時的發布日期。

5. 至少一種可支持候選判定的線索，例如：
   * 搜尋結果 snippet。
   * 文章 lead。
   * abstract。
   * 公開摘要。
   * 來源描述。
   * 其他可取得線索。

且目前線索顯示該單篇來源高度可能符合目標類別。

但因尚未取得足夠實質內容，不能依 A 類標準完成最終 label 核驗。

B1：

* 不得宣稱為已核驗 A 類。
* 每份 TXT 只能對應一個單篇直接網址。
* 應作為後續正文抓取程式的最高優先候選來源。
* 成功取得正文後必須重新核驗。
* 核驗後可能：
  * 轉成 A 類。
  * 改標為兄弟類別。
  * 降至上層類別。
  * 剔除。


#### B2 類：Bing News 搜尋結果集合

只有在合理搜尋後仍無法取得足夠 A 類與 B1 類單篇直接來源時，才使用 B2。

B2 的定位是：

`待後續展開、取得單篇直接來源並逐篇核驗的候選來源池`

B2：

* 不是單篇來源。
* 不是已完成分類核驗的訓練樣本。
* 不計入 `A+B1 ≥ 100` 的單篇來源取得目標。
* 不得計入正文數量。
* 不得計入正文總字數。


### 3.1.1 配額與品質原則

1. 每個底層類別、每個語言版本：

   理想：

   `A = 100`

2. A 類數量應盡可能提高。

3. 可將：

   `A 類 ≥ 80%`

   作為品質參考目標，但不再作為停止搜尋、停止交付或拒絕蒐集 B1 的硬性門檻。

4. 當 A 不足時，不得因此停止蒐集。

   應繼續尋找：

   `B1 單篇直接來源`

5. 實務上的主要來源取得目標為：

   `A + B1 ≥ 100 個單篇直接來源`

6. B2 不計入上述 100 個單篇來源。

7. 不得在仍有合理機會取得 B1 時，大量建立 B2。

8. 不得以大量只有細微關鍵字差異的 Bing News query 人為湊足數量。

9. 不得為達到固定配額降低 A 類分類標準。

10. 不得把只有關鍵字相符但尚未確認實際內容的來源建立成 A。

11. 中文與英文配額分開計算，不得互相抵充。

12. 最終若 A 未達理想比例，必須誠實列出：
    * A 數量。
    * B1 數量。
    * B2 數量。
    * 上層補充數量。
    * 正式 A 缺額。
    * A+B1 是否達到 100 個單篇來源。
    * 不足原因。

13. 不得為使統計表看起來完整，而把 B1 或 B2 錯算為已核驗 A 類。


### 3.1.2 TXT 與目錄

理想情況下，每個底層類別的每個語言版本，成功取得之正文總長度至少達：

`10 萬字`

此字數只計算實際成功取得的文章／報告正文，不得以：

* 原創摘要。
* 搜尋頁文字。
* B1 候選說明。
* B2 搜尋結果文字。

充當原始正文。

每份資料必須：

1. 儲存為獨立 TXT。

2. 放入對應類別子目錄。

3. 保持本模板固定標註格式。

4. 使用子目錄格式：

   `#T#[目錄名]`

例如：

`#T#[RU-UA MC-Military Aid To UA]`


### 3.1.3 候選類別與資料蒐集之間的一致性（本版新增）
### 3.1.3 以 TopicTree label 作為蒐文及標註基準

* 蒐文 Primary／底層 label 以**原有或本次已通過圖結構檢查的 TopicTree 正式節點**為準；ClassTable 只是選擇性的中文顯示／解釋輔助，不應成為分類 ID 來源或蒐文前置條件。
* 若本次目標的底層節點原已存在於 TopicTree，就直接重用並蒐文。**即使 ClassTable 沒有該節點，仍可正常標註 TXT、建立 `#T#` 目錄、核驗 A/B1/B2、計算配額與繪圖。**
* 新候選 TopicTree 節點在正式審核前應標明為候選分類設計；是否另外提出 ClassTable metadata 由中文顯示及解釋價值決定，兩者審核狀態不必綁定。
* 若蒐文證據顯示分類粒度或 label 應修訂，先修正候選 TopicTree 與受影響的 TXT／目錄／來源／統計；如已有相應 ClassTable 建議，再同步更新；沒有建議時不必補建。
* 上層補充樣本使用具有合理父類別意義的既有或候選 TopicTree 節點；無 ClassTable metadata 不構成障礙。

### 3.2 上層類別補充資料

若底層分類過細，在合理蒐集 A 與 B1 後仍無法取得足夠資料，可以使用其直接上層類別的已核驗 A 類資料作為上層補充。

例如，A 類別下有 A1、A2：

* A1 已核驗直接樣本 30 份。
* A2 已核驗直接樣本 60 份。

則可以另外尋找 A 類別本身的已核驗來源，建立：

`上層補充樣本`

但必須遵守：

1. 已取得的 A1 資料仍標註為 A1。

2. 已取得的 A2 資料仍標註為 A2。

3. 上層補充資料必須標註為其實際對應的上層類別。

4. 不得把上層來源偽裝成 A1 或 A2。

5. TXT 中明確標示：
   
   `配額角色：上層補充樣本`

6. 應記錄：
   
   `對應底層類別`

   表示該上層資料主要用來補充哪個底層類別的資料不足。

7. 上層補充樣本不得計入該底層類別的：

   `A+B1 單篇直接來源數`

8. 中文與英文分開計算。

9. 同一份實際來源不得因同時可以補充多個底層類別，就被虛增為多個不同來源數量。


### 3.3 資料不足時的固定補充優先順序

當某個底層類別資料不足時，固定依照以下順序：

第一優先：

`底層類別已核驗 A 類單篇來源`

第二優先：

`底層類別 B1 單篇直接來源候選`

第三優先：

`直接上層類別已核驗 A 類來源`

並標記：

`上層補充樣本`

第四優先：

`其他合理上層類別已核驗 A 類來源`

最後備援：

`B2 Bing News 候選來源集合`

即：

`底層 A → 底層 B1 → 直接上層 A → 其他合理上層 A → B2`

不得在仍可合理取得底層 A、底層 B1 或上層 A 時，為快速補足數量而優先大量產生 B2。


## 4. 來源取得方式、內容核驗與 TXT 固定格式

最佳情況是取得實際新聞、智庫報告、研究文章或公告的乾淨正文。

若因：

* 授權。
* 付費牆。
* 網站限制。
* 機器人驗證。
* 工具能力。
* 其他技術限制。

無法在本次成果中保存全文，則可以儲存：

`公開來源索引與原創分類摘要`

但必須誠實區分：

* 是否已完成內容核驗。
* 是否已取得正文。
* 是否只是取得直接網址。
* 是否只取得搜尋集合。

所有資料分為：

* A 類：經內容核驗的單篇來源。
* B1 類：已取得單篇直接網址，但尚待正文層級核驗的候選來源。
* B2 類：尚未展開為單篇來源的 Bing News 搜尋結果集合。


### 4.0 A 類來源的內容核驗與分類判定

A 類不得僅因：

* 搜尋結果標題看似相關。
* 搜尋 query 包含類別名稱。
* 網址中出現相關關鍵字。
* 搜尋結果 snippet 提到相關概念。

就直接建立為 A 類 TXT。

每一筆 A 類來源在建立前，都必須完成內容核驗。


#### 4.0.1 A 類最低核驗要求

至少確認：

1. 該網址對應真實且特定的一篇：
   * 文章。
   * 報告。
   * 研究。
   * 公告。
   * 其他單篇來源。

   而不是：
   * 網站首頁。
   * 分類首頁。
   * 標籤頁。
   * 搜尋頁。
   * 頻道頁。
   * 一般結果集合。

2. 確認實際來源標題。

3. 確認來源網站或發布機構。

4. 能確認發布日期時，記錄真實日期。

   若確實無法確認：

   中文：

   `未確認`

   英文：

   `Unconfirmed`

5. 實際檢查可取得的：
   * 正文。
   * 報告內容。
   * executive summary。
   * abstract。
   * 導言。
   * 可辨識文章主要內容的實質摘要。
   * 其他足以判斷主要敘事的來源文字。

6. 根據實際內容判斷文章主要敘事是否符合預定 label。

7. 必須確認文章支持的是該類別本身，而不是只在背景、附帶描述或單一句話中偶然提及。


#### 4.0.2 分類判定原則

「文章中出現某個關鍵字或概念」不足以成為分類依據。

該類別所代表的主題至少應符合下列其中一項：

* 是文章的主要議題。
* 是文章的重要分析主軸之一。
* 是文章主要事件、政策、影響或分析對象。
* 在文章中具有足以構成獨立分類價值的篇幅。

若某個概念只出現在：

* 背景介紹。
* 附帶說明。
* 歷史回顧。
* 單一句文字。
* 人物或事件列表。
* 與文章主要敘事無關的段落。

不得因此將文章標入該底層類別。


#### 4.0.3 鄰近類別、兄弟類別與 Primary／Secondary label

當一筆來源可能同時符合多個相近底層類別時，不得看到其中一個關鍵字就直接歸類。

應至少比較：

1. 預定底層類別。
2. 同一直接父類別下的其他兄弟類別。
3. 其他具有高度語意重疊的新增類別。

再根據文章的：

* 主要敘事重心。
* 標題。
* 導言。
* 正文篇幅。
* 主要分析問題。
* 結論。

決定：

`Primary label`

一篇來源同時涵蓋多個兄弟類別，不代表必須自動排除。

只要目標類別：

1. 是主要議題或重要分析主軸之一。
2. 在文章中具有足夠實質內容。
3. 具有獨立分類價值。
4. 不是只有背景或單一句提及。

即可保留為候選或正式樣本。

若本次文本分類任務採單一 label：

* TXT 第一行只使用 Primary label。
* 正式 A 類原則上歸入一個最主要類別。
* 其他具有實質內容支持的相近類別可以記錄為：

  `Secondary candidate labels`

Secondary candidate labels 可供：

* 後續人工審查。
* 多標籤模型。
* 檢索擴展。
* 混淆矩陣分析。
* 錯標分析。

不得因存在 Secondary candidate label，就自動否定 Primary label。

也不得因存在 Secondary candidate label，就在單一標籤訓練集內機械式複製同一文章到多個兄弟類別。

若未來資料集明確採多標籤任務，才可另依多標籤規則處理。

例如：

一篇同時出現「荷莫茲海峽」與「油價上漲」的文章：

若主要內容為：

* 軍艦部署。
* 海峽封鎖。
* 水雷。
* 商船安全。
* 海上護航。
* 海事軍事行動。

Primary label 較適合：

`2026 US-Iran War-Military And Regional Operations-Strait Of Hormuz And Maritime Security`

若主要內容為：

* 原油價格。
* 全球能源供應。
* 市場波動。
* 通膨。
* 航運成本。
* 全球經濟影響。

Primary label 較適合：

`2026 US-Iran War-Humanitarian And Economic Impact-Energy And Global Economic Impact`

不得僅因文章出現：

`Strait of Hormuz`

就自動歸入第一類。


#### 4.0.4 不確定時的處理方式

若經檢查後：

A. 已有足夠實質內容，可以可靠確認底層 label：

→ 建立底層 A 類直接樣本。

B. 已取得真實單篇直接網址，但可取得內容不足以完成最終分類：

→ 建立 B1。

→ 不得冒充 A。

→ 等待正文抓取後重新核驗。

C. 已完成內容核驗，但只能確認符合直接父類別，無法可靠支持特定底層類別：

→ 不得強行標成底層類別。

→ 標註為實際上層類別的：

`上層補充樣本`

D. 尚未取得單篇直接網址，只有 Bing News 候選搜尋集合：

→ 建立 B2。

E. 連合理父類別都無法支持：

→ 不得納入正式訓練資料。

→ 應：
   * 捨棄；
   * 或列入待核驗紀錄；
   * 或列入失敗／受限來源紀錄。


### 4.1 通用規格

1. 每份 TXT 只能代表一筆來源紀錄。

2. A 類 TXT 第一行必須是：

   `#T#[實際 Primary label]`

3. B1 與 B2 因尚未完成最終分類，TXT 第一行使用：

   `#T#[目標底層類別名稱]`

   但內文必須明確標示：
   * 尚未完成最終核驗。
   * 不等同於正式 A 類 label。

4. 第一行前不得有空白行或其他文字。

5. A 類 TXT 所在目錄：

   `#T#[實際 Primary label]`

6. B1／B2 TXT 所在目錄：

   `#T#[目標底層類別名稱]`

7. 中文與英文資料應維持相同核心欄位結構。

8. 所有網址必須是純文字完整網址，不得使用 Markdown 超連結。

   正確：

   `原文／索引連結：https://example.com/article`

   錯誤：

   `原文／索引連結：[https://example.com/article](https://example.com/article)`

9. 欄位名稱必須依本模板固定使用，不得自行改成：
   * 新聞網址。
   * 參考網址。
   * 搜尋頁。
   * 資料來源連結。
   * 或其他未定義名稱。

10. 已取得單篇直接網址，但未完成足夠內容核驗時：

    必須優先建立 B1，不得退回只保存為 B2。

11. 已取得並內容核驗單篇來源時：

    必須建立 A，不得繼續標記為 B1 或 B2。

12. B2 只可作為 A、B1 與合理上層 A 都不足時的最後備援候選池。

13. 網站首頁、頻道首頁、分類頁、標籤頁或一般搜尋首頁，不得當作單篇來源。

14. 同一個直接網址在同一實際 Primary label 中不得重複建立多份正式 A TXT。

15. 若單一標籤任務下同一來源同時具有多個可疑 label，應以 Primary label 為正式分類，其他類別記為 Secondary candidate labels。


### 4.2 A 類型：經內容核驗的單篇文章／單篇報告

只有同時符合下列條件，才能建立 A：

1. 已取得特定單篇文章、報告、公告、研究或其他來源直接網址。

2. 已實際開啟或取得足以辨識來源內容的資料。

3. 已閱讀正文、摘要、導言或其他足以判斷主要內容的文字。

4. 已確認來源主要內容確實符合所標註類別。

5. 已完成與最接近兄弟類別的基本比較。

6. 已確定 Primary label。

7. 中文分類摘要／English classification summary 必須根據實際核驗內容重新撰寫。

僅符合下列情況者，不得建立為 A：

* 只看到搜尋結果標題。
* 只看到搜尋引擎 snippet。
* 只根據 URL 判斷。
* 只因文章提到相關人物、國家或事件。
* 無法確認文章實際主要內容。
* 搜尋結果疑似相關，但尚未取得足夠實質內容。

若已取得單篇直接網址但內容不足：

→ B1。

若連單篇直接網址都尚未取得：

→ B2 或待核驗紀錄。


#### 中文 A 類固定格式

#T#[實際 Primary label]

語言版本：中文

記錄類型：單篇來源

資料單位：公開單篇來源索引＋已核驗分類資訊；若工具、授權及取得條件允許，可另外保存乾淨正文

配額角色：底層直接樣本／上層補充樣本

對應底層類別：原始目標底層類別名稱

實際標註類別：實際 Primary label

次要候選類別：無；或列出其他具有實質內容支持的 Secondary candidate labels

主要母類別：實際標註類別之直接母類別名稱

所有母類別：由近至遠列出完整主要母類別路徑；若存在其他多父路徑，可另列補充

來源標題（原文）：文章或報告的真實原始標題

來源網站：來源網站網域

來源型態：新聞媒體／智庫報告／研究機構報告／公司公告／政府資料／其他實際來源型態

來源語言索引：中文

發布時間：可確認的發布日期；無法確認時寫「未確認」

蒐集日期：YYYY-MM-DD

內容核驗：已核驗

核驗依據：正文／文章摘要／報告摘要／導言／其他足以確認主要內容的實際來源文字

主要分類線索：根據實際來源內容列出支持 Primary label 的主要敘事、分析主軸及分類線索，不得只列搜尋關鍵字

原文／索引連結：https://實際單篇文章或報告網址

正文取得：是／否

正文狀態：已取得乾淨正文／僅完成內容核驗但未保存全文／其他真實狀態

正文：

若本次確實取得且可合法／可合理保存正文，存放乾淨正文。

若未保存正文，明確寫：

`本次未保存原始正文`

不得以原創摘要冒充正文。

中文分類摘要：

請以重新撰寫的文字說明：

1. 此來源的主要內容。
2. 為何支持實際 Primary label。
3. 支持分類的主要內容線索。
4. 與最接近兄弟類別的區別。
5. 若存在 Secondary candidate labels，說明它們為何不是 Primary label。
6. 本資料適用的分類範圍與使用界線。

不得僅依標題或搜尋 query 撰寫摘要。


#### 英文 A 類固定格式

#T#[Actual primary label]

Language version: English

Record type: single source

Data unit: public single-source index plus verified classification information; clean body text may additionally be stored when retrieval and usage conditions permit

Quota role: direct fine-grained sample / parent-category supplement

Intended fine-grained label: Original intended fine-grained label

Actual assigned label: Actual primary label after content verification

Secondary candidate labels: None, or other labels substantively supported by the source

Primary parent label: Direct parent label of the actual assigned label

All parent labels: Complete primary parent-label path ordered from nearest to farthest; additional multi-parent paths may be listed separately

Source title: Original article or report title

Source domain: Source domain

Source type: news media / think-tank report / research report / corporate filing / government source / other actual source type

Indexed source language: English

Publication date: Confirmed date; use “Unconfirmed” if unavailable

Collection date: YYYY-MM-DD

Content verification: verified

Verification basis: article body / abstract / executive summary / introduction / other substantive source text sufficient to determine the main topic

Primary classification cues: Main narrative and substantive content cues supporting the actual primary label; do not merely repeat search keywords

Original or index URL: https://direct-article-or-report-url

Body retrieved: yes / no

Body status: clean body retrieved / content verified but full body not stored / other truthful status

Body text:

Store clean body text only when actually retrieved and appropriate to retain.

If no body is stored, explicitly write:

`Original body text not stored in this record.`

Do not present an original classification summary as the article body.

English classification summary:

Explain in newly written text:

1. The source’s main topic.
2. Why it supports the primary label.
3. The main classification cues.
4. How it differs from the nearest sibling labels.
5. Why any secondary candidate label is not the primary label.
6. The appropriate category scope and usage boundary.

Do not write the classification summary solely from the title or search query.


### 4.3 B1 類型：待正文核驗的單篇直接來源候選

只有已取得：

`特定單篇文章／報告／公告／研究的直接網址`

才能建立 B1。

B1 不是已核驗 A 類。

但與 B2 不同，B1 已經完成：

`搜尋集合 → 特定單篇來源`

這一步，因此應優先交由後續正文抓取工具處理。

B1 至少必須確認：

1. 單篇直接網址。
2. 真實標題。
3. 來源網站／機構。
4. 可取得時的發布日期。
5. 至少一項候選分類線索。
6. 不是搜尋頁、首頁、分類頁或結果集合。

若搜尋結果中已經能取得直接文章網址：

不得繼續只保存成 B2。


#### 中文 B1 固定格式

#T#[目標底層類別名稱]

語言版本：中文

記錄類型：單篇直接來源候選

資料單位：公開單篇來源索引與候選分類摘要（尚未完成正文層級核驗）

配額角色：B1 單篇直接來源候選

對應底層類別：目標底層類別

實際標註類別：待正文核驗

次要候選類別：無／其他可能類別／待核驗

主要母類別：目標底層類別之直接母類別

所有母類別：由近至遠列出目標底層類別之完整主要母類別路徑

來源標題（原文）：真實單篇來源標題

來源網站：來源網站網域

來源型態：實際來源型態

來源語言索引：中文

發布時間：可確認日期；無法確認寫「未確認」

蒐集日期：YYYY-MM-DD

內容核驗：待正文核驗

候選判定依據：標題／搜尋 snippet／文章 lead／abstract／公開摘要／其他實際可取得線索

主要候選分類線索：說明目前為何認為此來源高度可能符合目標類別，不得宣稱已完成最終分類

原文／索引連結：https://實際單篇直接網址

正文取得：否／尚未取得足夠正文

中文候選分類摘要：

請說明：

1. 目前可確認的來源主題。
2. 為何高度可能符合目標類別。
3. 尚未完成確認的部分。
4. 最容易混淆的兄弟類別。
5. 後續取得正文時應重點確認哪些內容。

最後必須明確寫明：

`本紀錄為 B1 單篇直接來源候選，尚未完成正文層級內容核驗，不屬於已驗證 A 類訓練樣本。`


#### 英文 B1 固定格式

#T#[Fine-grained target label]

Language version: English

Record type: direct single-source candidate

Data unit: public single-source index and candidate classification summary; full content-level verification is pending

Quota role: B1 direct-source candidate

Intended fine-grained label: Fine-grained target label

Actual assigned label: Pending body-level verification

Secondary candidate labels: None / other possible labels / pending verification

Primary parent label: Direct parent of the intended fine-grained label

All parent labels: Complete primary parent-label path ordered from nearest to farthest

Source title: Actual single-source title

Source domain: Source domain

Source type: Actual source type

Indexed source language: English

Publication date: Confirmed date; use “Unconfirmed” if unavailable

Collection date: YYYY-MM-DD

Content verification: pending body-level verification

Candidate verification basis: title / search snippet / article lead / abstract / public summary / other actually available evidence

Primary candidate classification cues: Explain why the source is highly likely to fit the intended label without claiming that final classification has been completed

Original or index URL: https://direct-single-source-url

Body retrieved: no / insufficient substantive body retrieved

English candidate classification summary:

Explain:

1. What can currently be confirmed about the source.
2. Why it is highly likely to fit the intended label.
3. What remains unverified.
4. The nearest potentially confusable sibling labels.
5. What should be checked after the article body is retrieved.

End with:

`This record is a B1 direct single-source candidate. Body-level content verification has not yet been completed, so it is not a verified A-type training sample.`


### 4.3.1 B1 後續轉換流程

後續正文抓取工具取得 B1 正文後，固定依照：

取得正文
↓
檢查主要敘事
↓
比較兄弟類別
↓
決定 Primary label

然後只能進入下列結果之一：

A. 符合原目標底層類別：

`B1 → A`

B. 更符合其他兄弟類別：

`重新歸類 → A`

C. 只能支持較上層類別：

`降至上層類別 → A 類上層補充樣本`

D. 內容與候選判定不符：

`剔除`

E. 正文仍無法取得：

`保留 B1／失敗受限紀錄`

不得在沒有重新檢查正文的情況下，批次將 B1 直接升級成 A。


### 4.4 B2 類型：未核驗候選來源搜尋集合

只有合理搜尋後仍無法取得足夠：

* A。
* B1。
* 合理上層 A。

才可以使用 B2。

B2 不是已完成分類核驗的正式單篇來源，而是：

`待後續展開、取得單篇直接來源並進行內容核驗的候選來源池`

目前只允許使用：

`Bing News`

允許格式：

`https://www.bing.com/news/search?q=查詢詞...`

中文建議加入：

`&setlang=zh-tw`

英文建議加入：

`&setlang=en-us`

不得使用：

* `https://www.bing.com/search?q=...`
* `https://www.google.com/search?q=...`
* `https://news.google.com/search?q=...`
* 搜尋引擎首頁。
* 網站內部搜尋頁。
* 其他一般網頁搜尋網址。
* 未明確支援的搜尋引擎。

必要規則：

1. 每份 TXT 只能放一個 Bing News 搜尋索引網址。

2. 同一份 TXT 不得另外列出多個候選文章網址。

3. 後續程式可自行展開搜尋結果並逐篇取得候選直接網址。

4. 搜尋頁不是單篇新聞，不得把搜尋頁摘要、導覽列或結果集合文字當成正文。

5. 中文「記錄類型」固定為：

   `搜尋結果集合`

6. 中文「配額角色」固定為：

   `B2 候選來源集合／底層資料補充`

7. 中文「來源型態」固定為：

   `公開新聞搜尋索引；候選來源集合，非單篇全文`

8. 來源網站固定為：

   `bing.com`

9. 原文／索引連結必須是純文字 Bing News 搜尋網址。

10. 搜尋關鍵字必須直接對應 TXT 所屬目標底層類別，避免過度寬泛。

11. 不得將 B2 視為與 A 或 B1 同等的單篇來源。

12. 不得因 Bing News 查詢詞與底層類別一致，就宣稱搜尋集合中的文章均符合該 label。

13. B2 TXT 中的 label 只代表：

    `該搜尋集合的目標分類`

    不代表搜尋集合內每篇文章都已通過分類驗證。

14. 取得候選文章的直接單篇網址後：

    原則上先建立 B1。

15. 若取得直接網址的同時，也已取得足夠實質內容完成核驗：

    可直接建立 A。

16. 不符合原預定 label 的候選文章：
    * 必須捨棄；
    * 或依實際內容重新歸類。

17. 不得為增加 B2 數量而機械式建立大量僅有細微關鍵字差異、實際搜尋結果高度重複的 Bing News query。


#### 中文 B2 固定格式

#T#[目標底層類別名稱]

語言版本：中文

記錄類型：搜尋結果集合

資料單位：公開新聞搜尋索引與原創候選分類摘要（不含新聞全文）

配額角色：B2 候選來源集合／底層資料補充

對應底層類別：目標底層類別名稱

實際標註類別：未完成逐篇核驗

主要母類別：直接母類別名稱

所有母類別：由近至遠列出完整主要母類別路徑

來源標題（原文）：公開新聞索引：[搜尋主題簡述]

來源網站：bing.com

來源型態：公開新聞搜尋索引；候選來源集合，非單篇全文

來源語言索引：中文

發布時間：候選結果涵蓋期間；無法確認時寫「未確認」

蒐集日期：YYYY-MM-DD

內容核驗：未完成逐篇核驗

核驗依據：Bing News 候選來源搜尋集合

主要分類線索：本搜尋 query 所鎖定的目標概念；此欄不得宣稱搜尋結果中的每篇文章均已符合類別

原文／索引連結：https://www.bing.com/news/search?q=查詢詞&setlang=zh-tw

正文取得：否

中文候選分類摘要：

說明：

1. 本次搜尋使用的主要查詢詞。
2. 目標底層類別。
3. 預期取得的候選新聞範圍。
4. 與容易混淆兄弟類別的基本界線。
5. 明確說明此紀錄只是搜尋索引，不是單篇新聞，也尚未完成搜尋集合內各文章的逐篇分類核驗。


#### 英文 B2 固定格式

#T#[Fine-grained target label]

Language version: English

Record type: search-result collection

Data unit: public news-search index and original candidate classification summary; no article body is reproduced

Quota role: B2 candidate-source collection / fine-grained data supplement

Intended fine-grained label: Fine-grained target label

Actual assigned label: Not individually verified

Primary parent label: Direct parent label

All parent labels: Complete primary parent-label path ordered from nearest to farthest

Source title: Public news index: [brief search-topic description]

Source domain: bing.com

Source type: public news-search index; candidate-source collection, not a single article

Indexed source language: English

Publication date: Candidate-result date range; use “Unconfirmed” if unavailable

Collection date: YYYY-MM-DD

Content verification: individual articles not yet verified

Verification basis: Bing News candidate-source search collection

Primary classification cues: Search concepts used to retrieve candidate articles; do not imply that every result has already passed label verification

Original or index URL: https://www.bing.com/news/search?q=query+terms&setlang=en-us

Body retrieved: no

English candidate classification summary:

Explain:

1. The search terms.
2. The intended fine-grained label.
3. The expected candidate-news scope.
4. The basic boundary against nearby sibling labels.
5. Clearly state that this record is a search index rather than a single article and that individual articles have not yet completed content-level label verification.


## 5. 資料品質、統計與成果打包

### 5.1 資料品質

#### 5.1.1 基本來源品質

1. 優先使用可信賴的：
   * 新聞媒體。
   * 智庫。
   * 研究機構。
   * 政府機關。
   * 國際組織。
   * 交易所。
   * 上市櫃公司公告。
   * 產業研究來源。
   * 學術或專業研究來源。

2. 同一網址不得在同一實際 Primary label 重複建立多份 A TXT。

3. 若為單一標籤分類任務，同一來源原則上只正式歸入一個 Primary label。

4. 其他具有實質支持的類別應記錄於：

   `Secondary candidate labels`

   而不是機械式複製成多個兄弟類別的正式 A 樣本。

5. 若未來明確採多標籤資料集，才依多標籤規則另外處理。

6. 不得捏造不存在的：
   * 標題。
   * 網址。
   * 日期。
   * 作者。
   * 來源網站。
   * 報告名稱。

7. 無法確認發布日期時：

   中文：

   `未確認`

   英文：

   `Unconfirmed`

   不得臆測。

8. B1 必須是真實單篇直接網址。

9. 搜尋頁不能建立為 B1。

10. B2 搜尋結果集合不得計入單篇來源數量。

11. B1 尚未核驗前不得計入已核驗 A 類數。

12. 只有成功取得實際正文者，才能計入：
    * 正文數量。
    * 正文總字數。

13. 正文抓取失敗時，應保留失敗原因。

14. 不得將：
    * 搜尋頁。
    * 登入頁。
    * 驗證頁。
    * Cloudflare 頁面。
    * 廣告頁。
    * 導覽文字。
    * Cookie 頁。
    * 網站首頁。

    冒充新聞或報告正文。

15. 若因工具限制無法實際保存全文，必須誠實說明，不得把原創摘要宣稱為原始全文。


#### 5.1.2 分類品質優先原則

訓練資料品質優先於配額完整度。

核心原則：

`錯標比缺少資料更嚴重。`

但同時必須注意：

`尚未完成核驗，不等於沒有蒐集價值。`

因此：

1. 不確定來源是否符合底層類別時，不得勉強建立 A。

2. 已取得單篇直接網址但內容不足時，應建立 B1，而不是直接放棄來源。

3. 若完成內容核驗後只能支持較上層類別，應標註為實際上層類別的：

   `上層補充樣本`

4. 若連上層類別也無法可靠確認：
   * 捨棄；
   * 或保留於待核驗紀錄；
   * 或列入失敗／受限來源紀錄。

5. 不得因某底層類別尚缺 N 份，就降低 A 類分類判定門檻。

6. A 類數量不足應如實呈現。

7. 不得利用大量 B2 搜尋集合掩蓋 A 與 B1 蒐集不足。

8. 不得把：

   `文章有提到此概念`

   等同於：

   `文章應以此概念作為 Primary label`

9. 分類以文章主要敘事與實際內容為準。

10. A 類應優先追求 label precision，而不是單純追求數量。

11. 若候選文章更適合兄弟類別，應重新歸類，不得為填補原類別配額而保留錯誤 Primary label。

12. 多主題文章不必自動捨棄；應先判定 Primary label，再視需要記錄 Secondary candidate labels。

13. 不得因 A 暫時不足，就停止尋找可供後續自動抓取及核驗的 B1。


#### 5.1.3 避免資料重複與事件偏斜

除了 URL 去重之外，也應盡可能檢查：

* 完全相同文章的轉載。
* 同一通訊社稿件被多家網站原封不動轉載。
* 同一內容的不同網址版本。
* 同一新聞事件大量近乎相同的短篇報導。
* B1 候選來源是否其實是相同文章的不同追蹤網址。
* B2 搜尋 query 是否高度重複。

若某類別資料幾乎全部集中於單一：

* 事件。
* 日期。
* 新聞來源。
* 公司。
* 國家。
* 研究機構。
* 分析角度。

應適度擴充不同時間、來源與觀點，以降低訓練資料偏斜。


#### 5.1.4 B1 轉換品質

B1 後續取得正文時，必須逐篇重新核驗。

不得：

* 只因原本是某類別 B1，就自動升級成相同類別 A。
* 只因正文出現原搜尋關鍵字，就自動升級。
* 批次假設所有 B1 都正確。

每筆 B1 應記錄最終狀態，例如：

* `Pending`
* `Promoted To A`
* `Reclassified`
* `Moved To Parent`
* `Rejected`
* `Body Retrieval Failed`

若使用中文，可對應記錄：

* 待處理。
* 已轉 A。
* 已重新歸類。
* 已降至上層。
* 已剔除。
* 正文抓取失敗。


### 5.2 統計資料

最終成果應附來源清單及資料統計表。

至少針對每個底層類別、每個語言版本分別列出：

* A 類底層直接樣本數。
* B1 單篇直接來源候選數。
* A 類上層補充樣本數。
* B2 搜尋結果集合數。

並計算：

* A 類總數。
* B1 總數。
* B2 總數。
* A+B1 單篇直接來源總數。
* A 類占 100 份理想正式配額比例。
* A 類占 A+B1 單篇來源比例。
* A+B1 是否達到每類每語言 100 個單篇來源目標。
* A+B1 單篇來源缺額。
* 正式 A 類缺額。
* 已完成內容核驗 A 類數。
* 尚待正文核驗 B1 數。
* 尚待展開 B2 搜尋集合數。
* 成功取得正文數。
* 正文總字數。
* 因分類不符而被剔除的來源數。
* 因無法支持底層 label 而降至上層類別的來源數。
* 重複或近似重複來源剔除數。
* 上層補充樣本數。
* 失敗或受限來源數及原因。

若已執行 B1 後續正文抓取，也應統計：

* B1 → A 成功轉換數。
* B1 重新歸入兄弟類別數。
* B1 降至上層類別數。
* B1 剔除數。
* B1 正文取得失敗數。

建議另外提供總體統計：

`A 類總數 / 全部單篇直接來源 A+B1`

以及：

`A+B1 / 目標單篇來源總數`

並分開呈現：

`B2 搜尋集合數`

不得把 B2 混入單篇來源完成率。


### 5.2.1 TopicTree 核心擴充與中文顯示候選統計

應提供**以 TopicTree 為主**的分類圖與蒐文統計，另附可選 metadata 建議統計：

* 原始 TopicTree edge 數、節點數、候選新圖節點 `N` 數，及本次結構型、交叉父類別、檢索型與非階層語意邊數。
* 候選圖邊的重複、循環、捷徑、方向與分類維度檢查結果；以及實際蒐文 A／B1／B2 數量與標註品質。
* ClassTable 新增候選數、既有圖節點中文顯示補充數、既有條目修訂數；統計**可直接用於 Chinese 欄的 CT 譯名數**、Explanation 非空候選數及 Notes 來源／待核驗情形；不要求每列 Explanation 有內容。
* `ClassTable_新增條目.csv` 是否符合 `M ⊆ N − C0`、`ClassTable_既有節點補充建議.csv` 是否符合 `H ⊆ T0 − C0`、有無重複或撞名，以及 CT、Explanation、Notes 的品質。`N − M`（圖上有但未建 metadata）**不是缺漏／失敗數，不用達成率表達**。
* 如需統計 `T0 − C0`、`C0 − T0`，請標示為「兩表覆蓋範圍差異（原本允許）」；不得稱為待修復缺陷或完成率不足。
* 說明既有 `merge` 工具只支援全量候選，若本次採用選擇性建議，應明寫「未使用此 merge，因其全量契約不適用」，不要虛報 candidate mismatch 為分類圖失敗。

### 5.3 訓練資料輸出前品質檢查

在最後打包前，必須逐類別完成以下檢查：

1. A 類是否真的對應單篇直接來源。

2. A 類是否已完成足夠內容核驗。

3. 是否存在只靠標題判定 label 的 A。

4. 是否存在只靠搜尋 query 或關鍵字判定 label 的 A。

5. 是否實際比較過最接近的兄弟類別。

6. 是否有文章主要敘事實際更符合其他 Primary label。

7. 多主題文章是否合理區分 Primary label 與 Secondary candidate labels。

8. 是否有只能支持父類別，卻被錯誤標成底層 A 的資料。

9. 是否有無法支持任何合理類別卻仍被納入正式 A 的來源。

10. B1 是否真的對應單篇直接文章／報告網址。

11. 是否存在搜尋頁被錯誤建立成 B1。

12. B1 是否均明確標記：

    `待正文核驗`

13. 是否把 B1 錯算成已核驗 A。

14. 是否存在已取得單篇直接網址，卻仍只保存為 B2 的情況。

15. B2 是否均明確標記：

    `候選來源集合`

16. B2 是否被錯誤計入單篇來源數。

17. B2 是否被錯誤計入正文數或正文總字數。

18. 是否存在大量 B2，而其實仍有合理 B1 來源尚未嘗試取得。

19. B2 query 是否存在大量細微改詞、結果高度重複的情況。

20. 是否存在大量內容高度相似的轉載文章。

21. 是否某一類別過度集中於單一事件、單一日期、單一媒體或單一公司。

22. 所有 A 類分類摘要是否根據實際來源內容撰寫，而非只依搜尋 query 生成。

23. 所有 B1 候選摘要是否清楚區分「候選判定」與「已完成核驗」。

24. A 類未達 80% 參考目標時，是否已清楚列出原因。

25. 是否已盡合理努力使：

    `A+B1 ≥ 100`

26. 是否依固定順序：

    `底層 A → 底層 B1 → 直接上層 A → 其他合理上層 A → B2`

27. 是否存在為達成固定筆數而犧牲 label 正確性的情況。

28. 是否存在因 A 不足而過早停止蒐集 B1 的情況。

29. TXT 第一行 label、目錄 label、來源清單 label、統計表 label 是否完全符合 A／B1／B2 對應規則。

30. 是否把原創分類摘要冒充原始正文。

31. 是否把搜尋結果文字冒充原始正文。

32. 所有最終資料是否符合：

    `錯標比缺資料更嚴重`

    同時也符合：

    `尚未完成核驗的單篇來源應保留為 B1，而不是直接失去蒐集價值`


### 5.4 ZIP 成果包

全部處理完成後，保持既有 TXT 標註格式、檔名規格及子目錄結構，將下列成果打包成一個 ZIP 並提供下載：

* `新增邊.csv`
* `ClassTable_新增條目.csv`（**有選擇性中文顯示建議時提供**；積極為新圖節點提出繁體中文 CT，Explanation 選填，Notes 記錄 `AI新增`；無建議可提供僅表頭 CSV 或在 README 說明）。
* `ClassTable_既有節點補充建議.csv`（本次直接相關、原有 TopicTree 已存在而 ClassTable 未登錄的 label；若值得補一筆中文顯示，Notes 使用 `AI新增`，不要求補齊所有舊節點）。
* `ClassTable_既有條目修訂建議.csv`（僅有充分理由修訂既有 ClassTable row 時提供，保留舊值／新值／證據，Notes 建議使用 `AI補充`，不直接覆寫）。
* `TopicTree_與ClassTable輔助建議檢核報告.md`（若有 metadata 建議，記錄基準版本、新節點 M 與既有圖節點 H 的分流子集／撞名檢查、CT/Explanation/Notes 品質及不覆寫規則；兩表節點數不必一致）。
* `類別設計與蒐文反饋報告.md`（有分類粒度或邊／metadata 調整建議時）。
* `review-ClassTable.csv`（**只有實際使用合法的全量候選合併流程時**才提供，僅供審核；部分候選不應直接用既有 merge 工具）。
* 分類設計說明。
* 新增邊檢核報告（含第 1.1 節 2.2 全域名稱一致性檢查結果）。
* `既有類別命名異常與修正建議.csv`（若發現異常，依第 1.1 節 2.2 輸出，僅供人工審核）。
* `未採用候選邊.csv`（若有重要未採用候選）。
* 中文類別子圖 Markdown。
* 中文類別子圖 PNG。
* 英文類別子圖 Markdown。
* 英文類別子圖 PNG。
* 所有類別及語言版本的 A／B1／B2 TXT。
* 來源清單。
* B1 單篇直接來源候選清單。
* B1 後續核驗／轉換狀態紀錄。
* 資料統計表。
* 正文抓取失敗或受限來源紀錄。
* 待核驗來源紀錄。
* 因分類不符而剔除的候選來源紀錄。
* 必要時提供重複或近似重複來源剔除紀錄。
* 成果清單／README。

B1 單篇直接來源候選清單至少應包含：

* 語言。
* 目標底層類別。
* 來源標題。
* 來源網站。
* 發布日期。
* 直接單篇 URL。
* 候選判定依據。
* 目前核驗狀態。
* 後續處理優先級。
* 備註。

B1 後續核驗／轉換狀態紀錄至少應包含：

* 原目標類別。
* 來源 URL。
* 正文抓取狀態。
* 最終 Primary label。
* Secondary candidate labels。
* 最終處理結果。
* 處理日期。
* 失敗或重新歸類原因。

ZIP 內必須保持：

`#T#[類別名稱]`

的原始目錄結構，不得因打包而改變正式類別 label。


## 6. 最終執行原則

整體工作應遵循以下優先順序。


### 6.1 類別設計

原始 CSV 局部命名風格
↓
分析主要分類軸
↓
建立正確結構上下位關係
↓
補足必要中間節點
↓
檢查結構型交叉父類別
↓
檢查上層向下展開的檢索需求
↓
檢查是否存在跨分類維度但具有長期穩定檢索價值的關係
↓
優先重用既有橋接節點
↓
必要時建立具有實質語意及未來擴充性的橋接中間節點
↓
建立檢索型主題包含路徑
↓
補充必要的非階層明確語意關係
↓
逐條進行傳遞性捷徑檢查
↓
檢查階層循環
↓
檢查未來擴充性
↓
建立可實際蒐集資料的底層細緻類別

↓
以 TopicTree 為主確認正式與候選 label，檢查分類圖邊、無環與捷徑
↓
依 TopicTree 節點規劃中英文分類文本蒐集；不以 ClassTable 覆蓋率為前置條件
↓
讀取既有 ClassTable，對本次新 label 及直接相關的既有圖節點，主動評估提供繁體中文 CT 的介面價值
↓
提出有用的 ClassTable 中文顯示候選，Explanation 視需要選填；區分新增 row（AI新增）與既有 row 修訂（AI補充）
↓
檢查新增 metadata 候選 M ⊆ N − C0、既有圖節點新 metadata H ⊆ T0 − C0、四欄 schema、CT 非空與 Notes 來源追溯
↓
不要求新圖節點全部填 ClassTable；不拿既有全量 merge 工具檢查部分候選
↓
蒐文與候選圖結構可先完成；正式資料異動仍依各自審核流程執行


### 6.2 A 類訓練資料蒐集

搜尋單篇來源
↓
取得單篇直接網址
↓
取得足夠實際內容
↓
閱讀正文／摘要／導言／實質內容
↓
確認文章主要敘事
↓
與鄰近／兄弟 label 比較
↓
確定 Primary label
↓
必要時記錄 Secondary candidate labels
↓
建立 A 類


### 6.3 B1 單篇直接來源候選流程

搜尋單篇來源
↓
已取得真實單篇直接網址
↓
目前內容不足以完成正式分類核驗
↓
保存真實標題、網站、日期及候選線索
↓
建立 B1
↓
交由後續正文抓取工具
↓
取得正文
↓
重新閱讀主要敘事
↓
重新比較兄弟類別
↓
確定 Primary label

若符合原目標：
↓
`B1 → A`

若更適合兄弟類別：
↓
`重新歸類 → A`

若只能支持父類別：
↓
`上層補充 A`

若不符合：
↓
`剔除`

若正文仍無法取得：
↓
`保留 B1／失敗受限紀錄`


### 6.4 上層補充流程

若底層 A 與 B1 仍不足：

尋找直接上層類別 A
↓
完成內容核驗
↓
以實際上層類別作為 Primary label
↓
標記：

`上層補充樣本`

不得把上層來源錯標成底層類別。


### 6.5 B2 候選來源集合流程

若：

`底層 A + 底層 B1 + 合理上層 A`

仍不足：

建立少量 B2 Bing News 搜尋集合
↓
後續展開搜尋結果
↓
取得特定單篇文章直接網址

若內容仍不足：
↓
`B2 → B1`

取得正文並完成核驗：
↓
`B1 → A`

不得：

搜尋 label 關鍵字
↓
產生 Bing News query
↓
直接算成一份正式訓練資料
↓
更換少量關鍵字
↓
大量重複建立搜尋集合
↓
宣稱已完成 100 份高品質單篇訓練資料


### 6.6 最終核心原則

1. 本類別圖同時服務：
   * 分類結構建模。
   * 上層向下展開檢索。

2. `contains` 可以是：
   * 結構型直接包含。
   * 經嚴格判定的檢索型主題包含。

3. 檢索型主題包含不是一般「相關」關係。

4. 跨分類維度具有長期穩定檢索需求時，應優先建立具有實質語意的橋接中間節點。

5. 不得為提高檢索召回率，直接建立沒有合理語意結構的跨維度捷徑。

6. 也不得為保持本體論純度，而忽略明確、長期且具有實用價值的檢索路徑。

7. 若已有合理橋接路徑，不得再建立跨越中間節點的直接捷徑。

8. 橋接節點本身必須具有：
   * 可理解性。
   * 穩定性。
   * 可擴充性。

9. 非階層語意關係必須具有明確方向與獨立建模價值。

10. 不得使用：
    * `related_to`
    * `associated_with`
    * `linked_to`

    等模糊關係逃避階層判定或捷徑規則。

11. A 類是：
    
    `已完成內容核驗的單篇直接來源`

12. B1 是：

    `已取得單篇直接網址，但尚待正文層級核驗的候選來源`

13. B2 是：

    `尚未展開為單篇直接來源的 Bing News 候選來源集合`

14. 資料蒐集順序固定為：

    `底層 A → 底層 B1 → 直接上層 A → 其他合理上層 A → B2`

15. 理想目標為每類每語言：

    `100 A`

16. 實務上的主要單篇來源取得目標為每類每語言：

    `A + B1 ≥ 100`

17. B2 不計入上述 100 個單篇直接來源。

18. A 類比例越高越好；`A ≥ 80%` 可作為品質參考目標，但不得因目前無法立即達成而停止蒐集 B1。

19. B1、B2 未完成內容核驗前，不得冒充正式 A 類。

20. 多主題文章不必自動排除；應確定 Primary label，必要時記錄 Secondary candidate labels。

21. 單一標籤任務下，不得因存在 Secondary candidate labels，就機械式複製同一來源到多個兄弟類別。

22. label 判定仍以文章實際主要敘事與實質內容為準，不以搜尋關鍵字出現與否為準。

23. 必須比較鄰近與兄弟類別，以降低語意相近類別之間的錯標。

24. 不確定時不得強行建立 A 類。

25. 已取得單篇直接來源但尚未完成核驗時，應保留為 B1，而不是直接失去其後續自動處理價值。

26. 錯標比缺少資料更嚴重。

27. 但「尚未完成核驗」不等於「沒有資料蒐集價值」。

28. 資料品質優先於表面上的固定配額完成率。

29. 不得用大量高度重複 B2 query 掩蓋 A 或 B1 不足。

30. 所有統計必須誠實區分：
    * A。
    * B1。
    * B2。
    * 上層補充。
    * 已取得正文。
    * 未取得正文。
    * 已完成分類核驗。
    * 尚待正文核驗。
    * 尚待展開搜尋集合。

31. 不得將：
    * 原創分類摘要。
    * B1 候選摘要。
    * B2 搜尋結果文字。
    * 未取得之內容。

    宣稱為原始文章正文。

32. 最終成果必須同時兼顧：

    `分類正確性`
    +
    `檢索可用性`
    +
    `未來擴充性`
    +
    `後續自動化資料取得能力`

    不得只最佳化其中單一一項。


33. **TopicTree.csv 是核心分類與檢索資料**，ClassTable.csv 只是**選擇性顯示／解釋 metadata**；不得要求兩者節點集合完全相同，也不得讓 ClassTable 限制合理的新圖節點。

34. AI 必須積極評估本次新 label 與直接相關的既有 label 是否值得在 `Chinese` 欄顯示自然的繁體中文 `CT`，**單純有好的中文顯示用途即可建議新增 ClassTable row**；每個新圖節點仍不強制建立 row，`Explanation` 只在有額外解釋需求時填寫，否則留空。

35. ClassTable 新 row（不論是新圖節點或既有圖節點）使用 `AI新增`；對既有 ClassTable row 的 CT／Explanation 修訂才用 `AI補充`。Notes 建議 `AI新增｜日期=YYYY-MM-DD｜來源=新聞文本｜理由=…｜狀態=待人工審核`，這不構成自動核准，也不表示畫面已顯示 Notes。

36. 既有圖節點未登錄 ClassTable 是正常狀態，不稱為資料缺漏或強迫補齊；若有可改善中文顯示的價值，允許選擇性補充。新圖節點 metadata、既有圖節點新增 metadata、既有 metadata 修訂應分開處理。

37. 新圖節點新增 metadata 候選以 `M ⊆ N − C0`；既有圖節點新增 metadata 候選以 `H ⊆ T0 − C0`。兩者均是**子集檢查**，不能以全量集合相等要求；目前 GitHub 合併程式仍是全量候選契約，部分建議不能直接用它合併。

38. 蒐文發現的新分類缺口先回饋 TopicTree；再積極評估中文 CT 顯示與必要的 Explanation，使用 Notes 保留 AI 提議緣由。任何候選均不得直接修改正式表或假裝已上線。