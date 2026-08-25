# 中共對臺介選與選舉干預：完整任務成果

本成果包建立 `TW Election-CPC Election Interference` 及三個機制型葉節點，輸出10條新階層邊、子圖、A/B1/B2雙語資料、來源與完整QA紀錄。

## 正式底層 labels

1. `TW Election-CPC Election Interference-Information And Digital Operations`
2. `TW Election-CPC Election Interference-United Front Networks And Political Influence`
3. `TW Election-CPC Election Interference-Military Coercion And Threat Signaling`

## 資料層級

- **A**：已開啟並核驗正文、摘要、導言或足以判定主要內容的單篇直接來源。本包未保存原始全文，只保存公開索引與原創分類資訊。
- **B1**：已取得真實單篇直接URL、標題與公開候選線索，但尚未完成正文層級核驗；不是已驗證A。
- **B2**：少量Bing News搜尋結果集合，作為後續展開候選池；不是單篇來源，不計入A+B1完成率。

## 統計摘要

| 語言 | 底層 label | A | B1 | B2 | A+B1 | 單篇缺額 |
|---|---|---:|---:|---:|---:|---:|
| English | `TW Election-CPC Election Interference-Information And Digital Operations` | 4 | 15 | 2 | 19 | 81 |
| 中文 | `TW Election-CPC Election Interference-Information And Digital Operations` | 4 | 21 | 2 | 25 | 75 |
| English | `TW Election-CPC Election Interference-United Front Networks And Political Influence` | 4 | 5 | 2 | 9 | 91 |
| 中文 | `TW Election-CPC Election Interference-United Front Networks And Political Influence` | 4 | 17 | 2 | 21 | 79 |
| English | `TW Election-CPC Election Interference-Military Coercion And Threat Signaling` | 4 | 3 | 2 | 7 | 93 |
| 中文 | `TW Election-CPC Election Interference-Military Coercion And Threat Signaling` | 4 | 14 | 2 | 18 | 82 |
| **TOTAL** | 3類別×2語言 | **24** | **75** | **12** | **99** | **501** |

A佔A+B1的總體比例為 24.24%；A+B1佔600個理想單篇來源配額的 16.50%。六組均未達100，缺額已如實列出，不以B2、模糊相關來源或未核驗正文冒充。

## 使用注意

- TXT首行與目錄的 `#T#[label]` 已保持一致。
- 正式訓練前仍建議人工抽查A，並對B1逐篇取得正文、重新比較兄弟類別後再決定是否轉為A。
- 不得在未重新檢查正文的情況下批次將B1升級。
- 來源連結及發布狀態可隨時變動；本包蒐集日期為2026-08-11。
