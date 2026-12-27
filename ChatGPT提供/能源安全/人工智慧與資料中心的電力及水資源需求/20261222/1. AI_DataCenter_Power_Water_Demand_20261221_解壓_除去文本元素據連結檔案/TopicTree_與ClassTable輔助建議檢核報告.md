# TopicTree 與 ClassTable 輔助建議檢核報告

- **本次目標類別（提詞原文）：** `人工智慧與資料中心的電力及水資源需求`
- **執行日期：** `2026-12-21`
- **AI 服務（自述）：** `Antigravity`（產製來源為自述，非身分驗證或人工核准證明）
- **輸入基準檔案快照：**
  - `2-1.TopicTree_old.csv`（3,413 條邊、`T0` = 2,921 個唯一節點）
  - `2-2.ClassTable_old.csv`（2,929 條正式記錄、`C0` = 2,929 個唯一 `ClassLabel`）

---

## 1. 核心定位與兩表覆蓋範圍說明

1. **`TopicTree.csv` 為唯一分類與檢索權威**：所有正式 label、層級路徑、TXT `#T#[正式 label]`、目錄名稱與來源清單均以 `TopicTree` 正式英文 label 為基準。
2. **`ClassTable.csv` 為選擇性 UI 顯示／解釋輔助表**：歷來不要求兩表節點集合相等。
   - **兩表覆蓋範圍差異（原本允許，非本次待修復缺陷）：**
     - `T0 − C0` = **8** 個項目（均為 `2-1.TopicTree_old.csv` 中以 `#` 開頭之人工註解停用列：`#Academic Conference`、`#Battery Technology`、`#Biology`、`#Energy Technology`、`#Furniture Affairs`、`#Hepatology`、`#Medicine`、`#Oncology`；已列入全域命名異常檢核報告供人工確認解析規範）。
     - `C0 − T0` = **16** 個項目（歷史或獨立顯示條目，如 `Commerce`、`CN Tax`、`TW Culture`、`Maritime Information` 等；不強加圖邊）。
3. **不覆寫規則**：本任務不修改既有 `2-1.TopicTree_old.csv` 或 `2-2.ClassTable_old.csv`；所有候選僅輸出於對應候選 CSV 並標記 `狀態=待人工審核`。

---

## 2. 集合分流與子集驗證

| 集合定義 | 節點／列數 | 驗證結果 |
| --- | ---: | --- |
| `T0`（原始 TopicTree 端點聯集） | 2,921 | 已讀入基準快照 |
| `C0`（原始 ClassTable ClassLabel 集合） | 2,929 | 無重複 `ClassLabel` |
| `E1`（`新增邊.csv` 兩端點聯集） | 18 | 引用 6 個既有 `T0` 節點 ＋ 12 個新圖節點 |
| `N = E1 − T0`（本次真正新增圖節點） | 12 | 全部符合第 1.1 節 2.1 大小寫規則與緊湊度檢查（最大 74 字元） |
| `N ∩ C0`（新圖節點與既有 ClassTable 撞名檢查） | 0 | **無撞名（PASS）** |
| `M`（`ClassTable_新增條目.csv` 建議列） | 12 | 滿足 **`M ⊆ N − C0`**（12 ⊆ 12，PASS） |
| `H`（`ClassTable_既有節點補充建議.csv` 建議列） | 0 | 滿足 **`H ⊆ T0 − C0`**（0 ⊆ 8，PASS；本次直接引用之 6 個既有節點及其全部祖先皆已在 `C0` 具有正確繁體中文 `CT`） |
| `M ∩ H`（兩類新增候選重疊檢查） | 0 | **無重疊（PASS）** |
| 既有條目修訂建議（`ClassTable_既有條目修訂建議.csv`） | 0 | 本次直接引用之 6 個既有節點於 `C0` 的 `CT` 與 `Explanation` 經檢核均正確無誤，故無須修訂 |

---

## 3. `CT` / `Explanation` / `Notes` 欄位品質檢核

- **四欄固定 Schema（`ClassLabel,CT,Explanation,Notes`）**：UTF-8 BOM、標準 CSV quoting、依 `ClassLabel` 字典序排列、無重複 `ClassLabel`。
- **可直接用於 `Chinese` 欄之繁體中文 `CT` 譯名數**：**12 筆**（`ClassTable_新增條目.csv` 12 筆全部非空，譯名精準自然、忠於原英文分類語意，未擅自擴大範疇）。
- **`Explanation` 選填原則執行結果**：
  - 非空列數：**10 筆**（焦點節點、雙支柱節點、跨維度橋接節點與六項底層細緻類別，明確界定納入／排除範圍與兄弟類別區分）。
  - 刻意留空列數：**2 筆**（`Data Centers`＝「資料中心」、`Water Consumption And Efficiency`＝「用水與效率」，英文與中文譯名皆已自明且與既有 `Energy Consumption And Efficiency` 風格一致，不為填表而杜撰空泛說明）。
- **`Notes` 追溯格式檢核**：
  - 全部 12 筆新增 row 均採 `AI新增｜AI服務=Antigravity｜日期=2026-12-21｜來源=...｜理由=...｜目標類別=【人工智慧與資料中心的電力及水資源需求】｜狀態=待人工審核`。
  - 無未替換佔位符 `[AIService]`，未誤用 `AI補充`，未將 `Notes` 冒充分類定義或核准紀錄，亦不宣稱現行 ColorTable UI 已顯示 `Notes` 欄。

---

## 4. 專案既有驗證／合併工具執行狀態

- **`python -m BertScript.class_table_metadata validate --json`**：**未執行**（本遠端執行環境僅附使用者上傳之 CSV 快照，未掛載 `BertScript` 專案程式碼庫；已改以獨立 Python 腳本完成 UTF-8 BOM、四欄 Schema、`M ⊆ N − C0`、`H ⊆ T0 − C0`、撞名、唯一性與排序程式化驗證，並於本報告誠實標註原專案工具未執行）。
- **`python -m BertScript.class_table_metadata merge`**：**未使用**（本環境無該 repo 工具，且即使在專案內亦僅於人工核准後才進行正式合併；不輸出未經合法工具產製之 `review-ClassTable.csv`）。
