# Project Profile

> 類型：Current state。只描述目前有效的專案身份與範圍，不保存工作流水帳。

## Metadata

- AI 框架來源：`hun186/ai-project-md-template`
- 框架狀態：`UNIVERSAL_ACTIVE`（已完成一次性跨平台遷移、L1–L6 驗收、人工核准、正式切換 PR #19 `7051fed` 與 `main` 最終煙霧驗證）
- 已導入框架 Commit SHA：`2d568174d0b1a5d5202ce8ccb842b89568a15655`
- 選擇性框架更新：`2026-12-03` 採用 `hun186/ai-project-md-template@9569bb775f3c543e5ef1f16660a80601a4105e08`（`.ai/CORE.md`、`.ai/DELIVERY.md` 多層次獨立審查規範，見 `ADR-0004`）；`2026-12-14` 採用 Stable `v1.1.3`（`0293f35bb868787f653a2c5b1075a8174a6e010a`，PR #76 `364f2ad`，見 `ADR-0006`；共用框架與 Antigravity 實機及 repo-state 接續已驗收，其他平台實機與跨平台實機切換維持 `UNVERIFIED`）；`2026-12-28` 採用 Stable `v1.2.0`（`b1eec8531b00a504f2d7d37db7130f6f146f49b6`，template tree `2cb62627f8acc433fb2bfbb8b3fa1b2af8de11f7`，PR #85 `2ed00cc`，見 `ADR-0007`；共用框架、Antigravity 實機與 repo-state 接續及 `R-10` smoke `72d8aa11` 已驗收，`.ai/TEST_ONLY.md` 已退役，選用模組未自動啟用，其他平台實機與跨平台實機切換維持 `UNVERIFIED`）；`2027-01-01` 採用 Stable `v1.2.1`（`fb55fb95d6cd63c8f45176dc49d02534d839fe19`，template tree `2ae2c6f50ebb2c5f0b9ffbbf0b1f8a27066e93dc`，PR #88 `12c11ff239f707719721edf6113da3f84426af55`，見 `ADR-0008`；共用框架、Antigravity 實機與 repo-state 接續及 `V-08` smoke `8d4256ad` 已驗收，其他平台實機與跨平台實機切換維持 `UNVERIFIED`）
- 選用觀測設定（`AARM-OBS-NOTICE-1` / `ADR-0009`，Accepted — PR #89 `2fcfabd`，已於 2027-01-01 經 owner 直接核准合併生效）：本公開 repo PR 摘要 `AARM-OBS:v1` = **`ON`**（僅隨正常已授權未合併 PR 內文底部附帶，公開可見）；本地活動紀錄 `.ai/logs/framework/` = **`UNSET`**（未啟用）；`.ai/resource-profile.md` 未啟用。
- 初始化狀態：`COMPLETE`
- 最後查證日期：`2026-12-03`
- 查證基準：`hun186/text-category-profiler-auto-collector` `main` @ `a62bc9e7a5d53e4639c29607aee24e05b1a57615`
- 維護責任：`hun186`

## 一句話目的

本專案為 AI 代理人式資料擴增系統（Auto-Collector / ATEI），負責資料擴增、正文取得、清校、候選分類審核、提詞基準表安全自我迭代與三階段歸檔預覽／入庫；模型訓練、推論及正式分類使用屬於 `hun186/text-category-profiler`。

## 使用者與使用情境

- 主要使用者：資料集與分類體系維護者（Windows 本機 GUI 操作與 CLI 自動化）。
- 主要使用情境：對三階段任務 ZIP（Stage 1 候選分類與來源連結、Stage 2 本機爬文原始 ZIP、Stage 3 清整結果 ZIP）執行唯讀驗證、雙表增量差異預覽、清校覆蓋率對照與歸檔路徑預覽，並在完成交易安全閘門後進行人工確認入庫。
- 主要輸入：三階段任務 ZIP、`ChatGPT提問模板/2-1.TopicTree_old.csv`、`2-2.ClassTable_old.csv`、候選分類 CSV。
- 主要輸出：唯讀驗證／差異／覆蓋率／路徑預覽 JSON 與 GUI 報告；開發中隔離暫存、內容定址備份包與候選雙表預覽（現階段無正式寫入或發布）。

## 目標

- 實作 ATEI AI 專用審核、提詞基準表安全自我迭代與智慧入庫。
- 維持既有 `TextClassificationDatasetOptimization/ChatGPT提問模板/`、正文抓取工具、`ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/` 歸檔結構及主系統 label-directory 掃描相容性，不強制 `TrainingManifest` 或逐篇審核。
- 完成雙表版本備份、合作式鎖、日誌、崩潰復原、發布交易與明確人工批次確認後，再啟用正式寫入與 GUI 提交。

## 非目標

- 模型訓練、推論及正式分類推論服務（屬於 `hun186/text-category-profiler`）。
- 現階段不提供正式發布 GUI、正式資料寫入、跨 repo 自動同步或分支自動合併實作。
- 不取代主系統 `DatasetConverter` 既有 label-directory 掃描，不強制訓練清單或逐篇人工批准。

## 技術與執行環境

| 面向 | 目前狀態 | 證據位置 |
| --- | --- | --- |
| 主要語言 | Python 3.11+（CI 測試使用 Python 3.11） | `.github/workflows/atei-readonly-review.yml` |
| Framework / runtime | Python 標準函式庫（`unittest`, `tkinter`, `csv`, `zipfile`, `zlib`, `hashlib` 等）；無外部服務依賴；Ollama 僅為明確 opt-in | `TextClassificationDatasetOptimization/taxonomy_review/` |
| 套件與 lockfile | 無外部 pip 依賴需求（`Start_ATEI_GUI.bat` 不自行安裝依賴） | `TextClassificationDatasetOptimization/README_ATEI.md` |
| 儲存與外部服務 | 本機檔案系統、CSV 基準表、ZIP 歸檔、隔離暫存／內容定址備份 | `.ai/contracts.md` |
| 支援平台 | Ubuntu Linux 與 Windows（含 Windows Long Paths 與本機 BAT/Tkinter 啟動器） | `.github/workflows/atei-readonly-review.yml`, `Start_ATEI_GUI.bat` |

## Repository 地圖

| 路徑 | 責任 | 何時優先查看 |
| --- | --- | --- |
| `TextClassificationDatasetOptimization/taxonomy_review/` | ATEI 唯讀審核、ZIP 驗證、雙表增量、清校對照、路徑預覽、隔離暫存、備份、候選合成、寫入鎖與 GUI | 任何 ATEI 功能開發與除錯 |
| `TextClassificationDatasetOptimization/tests/` | ATEI 單元測試套件（基準 `a62bc9e` 共 263 項測試） | 執行測試與新增回歸測試 |
| `TextClassificationDatasetOptimization/ChatGPT提問模板/` | 既有提詞模板與成對基準表 `2-1.TopicTree_old.csv`、`2-2.ClassTable_old.csv`（現階段僅唯讀） | 查詢基準表結構與契約（禁止未授權修改） |
| `TextClassificationDatasetOptimization/Start_ATEI_GUI.bat` | Windows 雙擊 GUI 啟動器與 `--smoke-test` 入口 | GUI 啟動與 Windows smoke 測試 |
| `TextClassificationDatasetOptimization/README_ATEI.md` | ATEI 工具使用說明 | 確認使用者面向操作描述 |
| `TextClassificationDatasetOptimization/分類資料主文抓取工具_v3.4_Windows_Long_Paths自動偵測/` | 既有正文抓取工具（保持原位） | 查閱既有爬文工具或 PR #1 相關修復 |
| `ChatGPT提供/` | 既有主題／日期歸檔語料目錄結構（`<domain>/<topic>/<YYYYMMDD>/`） | 確認既有歸檔命名慣例（不可覆蓋） |
| `.github/workflows/atei-readonly-review.yml` | Ubuntu/Windows Python 3.11 CI 與 Windows GUI smoke test | 驗證 PR CI 要求 |

## 主要入口

| 入口類型 | 路徑／命令 | 用途 | 狀態 |
| --- | --- | --- | --- |
| 單元測試 | `python -m unittest discover -s tests -v`（於 `TextClassificationDatasetOptimization`） | 執行完整 ATEI 單元測試 | Active |
| 統一唯讀預覽 CLI | `python -m taxonomy_review.task_review --stage1 PATH --stage2 PATH --stage3 PATH` | 三階段 ZIP 驗證、配對證據、清校覆蓋與雙表增量預覽 | Active |
| ZIP 盤點／驗證 CLI | `python -m taxonomy_review.task_zip_plan --stage1 PATH --stage2 PATH --stage3 PATH [--verify-payload]` | 三階段 ZIP 結構盤點與 payload 驗證 | Active |
| 雙表增量預覽 CLI | `python -m taxonomy_review.paired_delta_plan --candidate-dir PATH` | 唯讀雙表增量差異與衝突預覽 | Active |
| 候選審核 CLI | `python -m taxonomy_review.class_table_ai_proposals --candidates PATH --json` | 移植自上游之唯讀候選分類審核 | Active |
| Windows GUI | `TextClassificationDatasetOptimization/Start_ATEI_GUI.bat`（CI 測試加 `--smoke-test`） | 唯讀桌面審核與歸檔路徑預覽 | Active（實機驗收待補） |

## 事實來源

1. 程式碼與測試：`TextClassificationDatasetOptimization/taxonomy_review/`、`TextClassificationDatasetOptimization/tests/`
2. CI 設定：`.github/workflows/atei-readonly-review.yml`
3. 契約與介面規格：`.ai/contracts.md`
4. 工作流與命令：`.ai/workflows.md`
5. 基準表實檔（唯讀）：`TextClassificationDatasetOptimization/ChatGPT提問模板/2-1.TopicTree_old.csv`、`2-2.ClassTable_old.csv`

## 資料、模型與產物邊界

- 應提交 Git：程式碼、單元測試、模板說明、CI workflow、`.ai/` 共用文件與平台入口。
- 不應提交 Git：私人文章、憑證、本機資料、執行期鎖檔（`.atei-pair-writer.lock` 等見 `.gitignore`）、未核准暫存產物。
- 可供測試的最小 fixture：測試內建合成（synthetic）ZIP / CSV fixtures（不依賴外部服務或真實私人文章）。
- 大型／敏感資料位置：私人文章、憑證與本機資料不得提交至 repo 或寫入 `.ai/` 記憶與報告。

## 外部系統與相鄰專案

| 系統／專案 | 本專案依賴方式 | 交接契約 | 可用性／限制 |
| --- | --- | --- | --- |
| `hun186/text-category-profiler` | 無執行期 import；`taxonomy_review` 唯讀引擎移植自上游 `@bdce564fc9d633923edef8c6c0f73a06a86441ae` | 後續以 opt-in 明確版本交換消費本專案已提交之不可變雙表版本；主系統不修改本專案提詞表 | 主系統保留自有分類資料與既有 label-directory 掃描；上游來源清理待 parity/caller audit |

## 專案專屬安全閘門與不變條件（強制遵守）

- **職責邊界**：本專案負責資料擴增、正文取得、清校與候選分類審核；模型訓練／推論及正式分類使用屬於 `hun186/text-category-profiler`。
- **既有資產與資料保護**：保留既有提詞、爬文工具、資料與未合併分支；不把 AI 結果或 Notes 當成正式批准；不得提交私人文章、憑證或本機資料。
- **成對提詞基準表唯讀閘門**：`TextClassificationDatasetOptimization/ChatGPT提問模板/2-1.TopicTree_old.csv` 與 `2-2.ClassTable_old.csv` 是成對關鍵資產。現階段僅允許唯讀；任何更新實作必須先有雙表版本、備份、復原、鎖與明確人工確認，不允許自行覆蓋或刪除歷史。
- **PR 與合併保護**：所有 PR 須最新 HEAD CI、依 `.ai/DELIVERY.md` 多層次獨立審查規則完成審查（Tier 1 優先正式 Codex Review；外部配額耗盡／不可用時，僅一般低風險 PR 允許 Tier 2 備援：最新 HEAD 完整 Hosted CI + 獨立乾淨上下文對抗式子代理人審查，嚴禁偽裝並於回報建議可選強化如 Codex GitHub Bot；高風險 PR 不得降級）與必要核准通過；不得繞過保護。資料寫入與跨 repo 清除另行驗收。
- **歸檔不變條件**：維持 `ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/` 結構；Stage 1 排除整個連結容器與 `#T#[label]` 連結子樹；Stage 2 原樣保留原始 ZIP；Stage 3 批次確認後解壓清整 TXT；無強制 `TrainingManifest` 或逐篇審核；不復活過期大小寫變體。

## 待確認事項

- [ ] 歷史真實完整 ZIP 重播測試與 Windows 使用者本機 GUI 實機驗收尚未完成。
- [ ] `hun186/text-category-profiler` 上游重複來源清理待 parity/caller audit 後驗收。
- [ ] 開啟中之 PR #1（`fix/windows-bat-venv-diagnostics-20261031`）待獨立處置（PR #17 與 PR #18 已合併並完成對齊）。

## 維護規則

- 專案目的、範圍、主要技術、入口或 repository 地圖改變時原地更新。
- 不追加日期型變更紀錄；變更結果寫入 `.ai/memory.md`，重大取捨寫入 `.ai/decisions.md`。
- 任何「待確認」在取得證據後應改成事實或刪除，不要永久保留模糊占位符。
