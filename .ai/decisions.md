# Technical Decisions

> 類型：Durable rationale。只記錄存在實質取捨、會約束後續維護的決策；一般程式修改放 `memory.md` 即可。

## Active Decision Index

| ID | 決策 | 狀態 | 日期 | 影響範圍 | 被取代／取代者 |
| --- | --- | --- | --- | --- | --- |
| ADR-0001 | 三階段任務歸檔規則與免強制 TrainingManifest／逐篇審核 | Accepted | 2026-12-02 | `taxonomy_review/`, `ChatGPT提供/`, 主系統相容性 | — |
| ADR-0002 | 成對提詞基準表現階段唯讀，更新須具備完整交易前置條件 | Accepted | 2026-12-02 | `ChatGPT提問模板/`, `taxonomy_review/paired_*.py` | — |
| ADR-0003 | 唯讀審核引擎獨立移植，禁止執行期跨 repo import | Accepted | 2026-12-02 | `taxonomy_review/`, `hun186/text-category-profiler` | — |
| ADR-0004 | 採用多層次獨立審查規則（Tier 1 外部審查優先、Tier 2 低風險備援、Tier 3 高風險不降級） | Accepted | 2026-12-03 | `AGENTS.md`, `.ai/CORE.md`, `.ai/DELIVERY.md`, `.ai/project.md`, `.ai/workflows.md` | — |
| ADR-0005 | 使用者明確授權啟用 GUI 正式執行入庫（保留唯讀預覽與兩階段人工確認、隔離執行期目錄） | Proposed (PR #36) | 2026-12-04 | `taxonomy_review/gui_execution_service.py`, `task_gui.py`, `kpi_report.py` | 滿足 ADR-0002 前置條件後啟用 |
| ADR-0006 | 選擇性更新通用 AI 框架至 AARM v1.1.2（含 Minimum Intervention、A1 自適應範圍與品牌中立審查；保留專案專屬規則與唯讀／審查閘門，不自動啟用資源設定、協作或 Log，不以候選自我授權） | Proposed (candidate branch `chore/update-framework-aarm-v1.1.2`) | 2026-12-14 | `AGENTS.md`, `.ai/CORE.md`, `.ai/DELIVERY.md`, `.ai/PROMPTS.md`, `.ai/UPDATE_FRAMEWORK.md`, `.ai/UPGRADE_VERIFICATION.md` 等 18 份共用框架規範／範本 | 延續原始導入 `2d56817` 與 `ADR-0004` (`9569bb7`)；取代未合併之 `v1.1.0` 候選 PR #73 與 `v1.1.1` 候選 PR #74（完整保留歷史證據） |

## Decision Records

### ADR-0001：三階段任務歸檔規則與免強制 TrainingManifest／逐篇審核
- **狀態**：Accepted（使用者於 2026-12-02 確認）
- **背景**：需將三階段任務 ZIP 安全歸檔至既有 `ChatGPT提供/<domain>/<topic>/<YYYYMMDD>/`，同時維持主系統 `DatasetConverter` 既有掃描器相容性。
- **決策**：Stage 1 僅解壓報告／CSV 並排除整個 `文本元素據連結檔案` 與 `#T#[label]` 連結子樹；Stage 2 保留原始 ZIP 位元組加 `2.` 前綴不解壓；Stage 3 經批次確認後解壓清整 TXT 與報告。不強制 `TrainingManifest` 或逐篇審核；`TaskManifest` 僅為可選來源追溯。
- **後果**：與既有手動歸檔與主系統 label-directory 掃描（labelled TXT、AI2、SQL3）相容；未來 GUI 僅採批次 Yes/No 確認。

### ADR-0002：成對提詞基準表現階段唯讀，更新須具備完整交易前置條件
- **狀態**：Accepted
- **背景**：`2-1.TopicTree_old.csv` 與 `2-2.ClassTable_old.csv` 為成對關鍵資產，直接覆蓋或部分寫入將破壞分類圖與中繼資料一致性。
- **決策**：現階段僅允許唯讀；AI 結果、Notes 或候選審核不構成修改授權。任何更新實作必須先具備雙表版本、經驗證之原始位元組備份（預設保留 10 版，成功 commit 前不裁剪）、合作式寫入鎖、日誌、原子化提交與當機復原，以及明確人工確認。
- **後果**：交易層（ATEI-003）完成並通過崩潰注入／還原測試前，GUI 與 CLI 均不啟用正式寫入。

### ADR-0003：唯讀審核引擎獨立移植，禁止執行期跨 repo import
- **狀態**：Accepted
- **背景**：需在本專案獨立演化 AI 審核與資料擴增工具，同時維持主分類系統獨立性。
- **決策**：自 `hun186/text-category-profiler@bdce564fc9d633923edef8c6c0f73a06a86441ae` 移植唯讀審核模組至 `taxonomy_review`，不於執行期 import 主 repo；後續改以 opt-in 不可變雙表版本交換。
- **後果**：兩專案可獨立執行 CI；上游重複來源清理須另經 parity/caller audit 驗收。

### ADR-0004：採用多層次獨立審查規則（源自 `hun186/ai-project-md-template@9569bb7`）
- **狀態**：Accepted（使用者於 2026-12-03 明確指示導入）
- **背景**：單一綁定正式 Codex Review 在帳戶 Code Review 配額耗盡或僅使用其他 AI 服務時會阻擋一般低風險 PR；但直接改為同一開發上下文自我審查將弱化安全邊界。
- **決策**：自 `hun186/ai-project-md-template@9569bb775f3c543e5ef1f16660a80601a4105e08` 選擇性導入多層次獨立審查規則——Tier 1 優先正式 Codex Review／外部獨立審查；僅當外部審查具可查證之配額耗盡或不可用事實且未受分支保護鎖定時，一般低風險 PR 可降級採 Tier 2 備援（最新 HEAD 完整 Hosted CI + 獨立乾淨上下文對抗式子代理人審查），並強制誠實標註與於回報建議可選強化（如 Codex GitHub Bot）；Tier 3 高風險變更（正式資料寫入、憑證／權限、安全／交付閘門、框架遷移／高風險更新等）一律不得降級。
- **後果**：兼顧跨平台開發連續性與安全隔離，並保留原有高風險人工核准與基準雙表唯讀閘門。

### ADR-0005：GUI 正式執行入庫採兩階段明確確認與隔離執行期目錄
- **狀態**：Proposed（使用者於 2026-12-03 明確指示啟用正式執行並保留預覽功能；待 Tier 3 PR #36 通過 Hosted CI、Tier 1 Codex Review 與人工確認合併後轉為 Accepted）
- **背景**：ATEI-003 完整交易層（備份、鎖、日誌、前向提交、同 FS 原子不覆蓋發布、崩潰復原、保留帳本與唯讀診斷）已全部合併並通過跨 OS 測試，使用者要求在 GUI 開啟實際入庫能力，同時保留唯讀預覽供操作前試跑。
- **決策**：透過獨立服務層 `gui_execution_service.py` 串接 `task_commit_coordinator`，保持「執行唯讀審核預覽」完全零寫入；「正式執行入庫…」強制隔離且同磁碟區之執行期目錄（預設 `REPO_ROOT.parent / "ATEI_Runtime"`）、一次性零 CSV 改寫初始化、兩階段預覽＋勾選確認視窗、寫入中關閉防護、背景執行緒引導式當機復原與 best-effort KPI 帳本同步。
- **後果**：保留所有 ADR-0002 交易不變條件與可復原性；本 PR 屬 Tier 3 高風險，須經 Hosted CI、Tier 1 正式 Codex Review 零 findings 與明確人工核准始得合併。

### ADR-0006：選擇性更新通用 AI 框架至 AARM v1.1.2（源自 `hun186/ai-project-md-template@b2a9ced6`）
- **狀態**：`Proposed`（2026-12-14 使用者明確指定更新至 `v1.1.2`；現行有效驗收治理仍為 `main` `2d56817` + `ADR-0004` `9569bb7`，候選不得自我授權；待完成適用驗收、獨立核對、最新 HEAD Hosted CI、Tier 1 外部獨立審查與綁定候選 SHA 之人工合併核准後轉為 `Accepted`；正式完成前 `.ai/project.md` 維持原正式紀錄不提前改寫）
- **背景**：上游正式發布 Stable `v1.1.2`（`b2a9ced6dd3e9317ffd7950172051f67063c1c1d`，`template/` tree `f1688d6b64f29ad4e1a9ac05cdeadeb23cf449c3`，2026-12-14T02:04:43Z），在 `v1.1.0`/`v1.1.1`（啟動前置規範、版本通道 `AG-008`–`AG-011`、自適應驗收 `AG-012`–`AG-017`、品牌中立外審、可組合等效證據）基礎上，新增 `Minimum Intervention` 條款（同 Stable 通道明確向前更新不重問、技術驗收由代理人與獨立核對自主處理、最小充分驗收與停止條件、已獲精確綁定核准後自主完成交付、簡潔交付回報），同時保留全部安全、權限、獨立審查與高風險驗收閘門。
- **決策**：自 `main`（`46b9a1d`）建立獨立候選分支 `chore/update-framework-aarm-v1.1.2`，選擇性同步 17 份共用框架／範本檔並三方整合 `AGENTS.md`（保留 100% 專案專屬核心規則與全部既有平台入口）；不建立 `.ai/resource-profile.md` 或 `.ai/logs/framework/`；完整保留未合併之 PR #73（`v1.1.0` @ `4595a72`）與 PR #74（`v1.1.1` @ `1a84c67`）及其歷史證據。
- **後果**：本更新涉及強制載入與交付閘門，屬 Tier 3 高風險；必須完成 `v1.1.2` 實測與獨立核對、最新 HEAD Hosted CI、Tier 1 Codex GitHub Bot Review 零 findings、前瞻 A1 平台範圍核准（Part A）及綁定候選 SHA 之 L6 正式合併核准（Part B）後方可合併。

## 維護規則

- 狀態使用 `Proposed`、`Accepted`、`Superseded`、`Rejected` 或 `Deprecated`。
- 只有 `Accepted` 決策可視為目前設計約束；仍需與實際程式碼交叉查證。
- 大量舊的 Superseded／Rejected 紀錄可移到 `.ai/archive/decisions-YYYY.md`，但 Active Decision Index 應保留必要替代鏈。
- 不記錄秘密、內部帳密或可識別個人的審批資訊。
