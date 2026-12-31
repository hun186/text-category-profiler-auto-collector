# TopicTree 與 ClassTable 輔助建議檢核報告

- **AI 服務識別（自述）：** `Antigravity`
- **日期：** `2026-12-28`
- **目標類別：** `氣候損失損害基金與發展中國家融資缺口`
- **基準快照：**
  - `2-1.TopicTree_old.csv`（3,422 條啟用邊；8 列 `#` 註解停用列；`T0_active = 2,925`；`T0_raw = 2,933`）
  - `2-2.ClassTable_old.csv`（`C0 = 2,941`，無重複 `ClassLabel`）

---

## 一、定位與覆蓋範圍差異（兩表節點數不必相等）

- `TopicTree.csv` 為分類、檢索與 TXT `#T#[label]` 之唯一核心權威。
- `ClassTable.csv` 僅為 UI（ColorTable）`Chinese` 與 `Explanation` 欄位之選擇性顯示／解釋輔助表。
- 基準兩表覆蓋範圍差異（屬正常歷史狀態，非資料錯誤）：
  - `T0_active − C0 = 0`（全部 2,925 個啟用既有節點均已登錄 `ClassTable_old.csv`）
  - `C0 − T0_active = 16`（含 `Maritime Information` 等 16 筆僅存於 ClassTable 之條目，維持原狀不強加圖邊）

---

## 二、本次候選建議分流與子集檢查

| 集合 / 檔案 | 筆數 | 數學檢查 | 結果 |
|---|---:|---|---|
| 本次真正新圖節點 `N = E1 − T0_active` | 11 | — | — |
| `ClassTable_新增條目.csv`（集合 `M`） | 11 | `M ⊆ N − C0`（且與 `C0` 無撞名） | PASS（11/11 全數提供精確繁體中文 `CT`） |
| `ClassTable_既有節點補充建議.csv`（集合 `H`） | 0 | `H ⊆ T0_active − C0`（且 `M ∩ H = ∅`） | PASS（僅表頭，因 `T0_active − C0 = ∅`） |
| `ClassTable_既有條目修訂建議.csv` | 0 | `label ∈ C0`（review-only diff） | PASS（僅表頭，本次直接使用之既有節點無翻譯錯誤） |

- `N − M = 0`（此指標不作為缺失率或失敗率解釋；本案全部 11 個新節點皆具自然且清楚的繁體中文顯示價值，故主動提供 `CT`）。

---

## 三、三欄品質與 Notes 規範檢查

1. **`ClassLabel`：** 與 `新增邊.csv` 正式英文 label 逐字一致，依 ASCII 字典序排列，無重複。
2. **`CT`（介面 `Chinese` 欄）：** 11 筆全數非空，採用自然繁體中文並忠於原英文分類語意。
3. **`Explanation`（選填）：**
   - 9 筆非空：針對核心節點、中間錨點與 6 個底層葉節點補充專有名詞（如 FRLD、NCQG、UNFCCC）與兄弟類別納入／排除邊界。
   - 2 筆留空：`Climate Finance`（`氣候融資`）與 `Global Climate Governance`（`全球氣候治理`）語意清楚且無特殊歧義，依「Explanation 選填、不必強填」原則留白。
4. **`Notes`：** 11 筆全數採 `AI新增｜AI服務=Antigravity｜日期=2026-12-28｜來源=…｜理由=…｜目標類別=【氣候損失損害基金與發展中國家融資缺口】｜狀態=待人工審核` 格式，無 `[AIService]` 佔位符；底層葉節點標註 `來源=新聞文本`，上層／橋接節點標註 `來源=本次類別分析（待核驗）`。
5. **UI 欄位提醒：** 使用者提供的「Colortable for Labels」畫面目前未顯示 `Notes` 欄；本次僅依規範寫入候選 CSV 備查，未宣稱 `Notes` 目前已於介面可見，亦未修改 `Color`、`InfoScore`、`nAnotSamples`。

---

## 四、既有工具限制與未覆寫聲明

- **未執行 `python -m BertScript.class_table_metadata validate / merge`：** 本執行環境僅包含附件快照，未取得專案 repo 程式碼。此外，即使於本機執行，已知既有 `merge` 指令仍採全量候選契約，不應強迫用於選擇性候選建議。
- **不產製 `review-ClassTable.csv`。**
- **不覆寫任何正式檔案：** 原始 `2-1.TopicTree_old.csv` 與 `2-2.ClassTable_old.csv` 完全維持唯讀原狀，所有建議皆待人工審核後再行合併。
