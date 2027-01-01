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
| ADR-0006 | 選擇性更新通用 AI 框架至 AARM v1.1.3（含 Resource Stability、Minimum Intervention、A1 自適應範圍與品牌中立審查；保留專案專屬規則與唯讀／審查閘門，不自動啟用資源設定、協作或 Log，不以候選自我授權） | Accepted (PR #76 `364f2ad`) | 2026-12-14 | `AGENTS.md`, `.ai/CORE.md`, `.ai/DELIVERY.md`, `.ai/PROMPTS.md`, `.ai/UPDATE_FRAMEWORK.md`, `.ai/UPGRADE_VERIFICATION.md` 等 18 份共用框架規範／範本 | 延續原始導入 `2d56817` 與 `ADR-0004` (`9569bb7`)；取代已關閉之 `v1.1.0` PR #73、`v1.1.1` PR #74 與 `v1.1.2` PR #75（完整保留歷史證據） |
| ADR-0007 | 選擇性更新通用 AI 框架至 AARM v1.2.0（含 AG-038–AG-042；退役 `.ai/TEST_ONLY.md`；保留專案專屬規則、唯讀／審查閘門與既有未驗證揭露，不自動啟用選用模組） | Accepted (PR #85 `2ed00cc`) | 2026-12-28 | `AGENTS.md`, `.ai/CORE.md`, `.ai/DELIVERY.md`, `.ai/COLLABORATION.md`, `.ai/UPDATE_FRAMEWORK.md`, `.ai/UPGRADE_VERIFICATION.md` 等共用框架規範／範本／入口（移除 `.ai/TEST_ONLY.md`） | 延續原始導入 `2d56817`、`ADR-0004` (`9569bb7`) 與 `ADR-0006` (`364f2ad`) |
| ADR-0008 | 選擇性更新通用 AI 框架至 AARM v1.2.1（含 `AG-043` 知情同意與嚴格 `AARM-OBS:v1` 解析；新增 `.ai/OBSERVABILITY_NOTICE.md`；保留全部專案專屬規則、入口與既有未驗證揭露，不自動啟用觀測模組） | Accepted (PR #88 `12c11ff`) | 2027-01-01 | `.ai/BOOTSTRAP.md`, `.ai/CORE.md`, `.ai/DELIVERY.md`, `.ai/FRAMEWORK_LOG.md`, `.ai/OBSERVABILITY_NOTICE.md`, `.ai/PROMPTS.md`, `.ai/RESUME.md`, `.ai/UPDATE_FRAMEWORK.md`, `.ai/UPGRADE.md` | 延續 `ADR-0007` (`b1eec853`) |
| ADR-0009 | 依 `AARM-OBS-NOTICE-1` 啟用本公開 repo 之 PR 結構化觀測摘要 `AARM-OBS:v1`（`ON`）；本地 `.ai/logs/framework/` 維持 `UNSET`（未啟用） | Accepted (PR #89 `2fcfabd`，已於 2027-01-01 經 owner 直接核准合併生效) | 2027-01-01 | `.ai/project.md`, `.ai/workflows.md`, `.ai/decisions.md`（後續正常未合併 PR 內文） | 依 `AG-043` 建立；已取代未合併之舊提案 PR #87 |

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

### ADR-0006：選擇性更新通用 AI 框架至 AARM v1.1.3（源自 `hun186/ai-project-md-template@0293f35b`）
- **狀態**：`Accepted`（2026-12-14 經前瞻 Part A 授權、獨立稽核 `28ef5805` `AUDIT_PASS`、最新 HEAD `7b10449` Hosted CI 與 Tier 1 Codex Review 零 findings、綁定 Part B 人工合併核准並合併 PR #76 至 `main` `364f2ad`，且完成 `main` 合併後 smoke `0f7995c8` `SMOKE_PASS`）
- **背景**：上游正式發布 Stable `v1.1.3`（`0293f35bb868787f653a2c5b1075a8174a6e010a`，`template/` tree `e9ec59e1e03a0cf662d543e8ecd93afb27fd7d02`，2026-12-14T04:39:18Z），在 `v1.1.2`（`Minimum Intervention`）基礎上僅於 `template/.ai/UPGRADE_VERIFICATION.md` 強化逐斷言證據重用準則（以有效義務／斷言而非整檔為單位，明確基準／候選與靜態／實機不可互代）並新增「資源界線與工具預檢」（累計資源界線、監控工具隔離副本正負控制與輸出置於監控範圍外防止自觸發、異常停止與污染證據不得僅過濾即視為有效），同時保留全部既有安全、權限、獨立審查與高風險驗收閘門。
- **決策**：自 `main`（`46b9a1d`）建立獨立候選分支 `chore/update-framework-aarm-v1.1.3`，選擇性同步 17 份共用框架／範本檔並三方整合 `AGENTS.md`（保留 100% 專案專屬核心規則與全部既有平台入口）；不建立 `.ai/resource-profile.md` 或 `.ai/logs/framework/`；完整保留未合併之 PR #73（`v1.1.0` @ `4595a72`）、PR #74（`v1.1.1` @ `1a84c67`）與 PR #75（`v1.1.2` @ `7b3ac4d`）及其歷史證據。
- **後果**：本更新涉及強制載入與交付閘門，屬 Tier 3 高風險；必須完成 `v1.1.3` 資源預檢與實測（含補齊 `T-09` 關鍵案例基準／候選各 3 次獨立執行）與獨立核對、最新 HEAD Hosted CI、Tier 1 Codex GitHub Bot Review 零 findings、前瞻 A1 平台範圍核准（Part A）及綁定候選 SHA 之 L6 正式合併核准（Part B）後方可合併。

### ADR-0007：選擇性更新通用 AI 框架至 AARM v1.2.0（源自 `hun186/ai-project-md-template@b1eec853`）
- **狀態**：`Accepted`（2026-12-28 經獨立稽核 Phase 1 `57b01147` `PHASE1_PASS` 與 Phase 2 `fc506cde` `AUDIT_PASS`、38/38 Antigravity `inotifywait` 實測、PR #85 `r2` HEAD `9057018` Hosted CI `52352127176` 與 Tier 1 Codex GitHub Bot Review `#8159226620` 零 findings、合併前基準漂移核對 `5e568cc6 -> f7d98bed` 無治理／程式碼重疊、綁定 L6 人工合併核准並合併 PR #85 至 `main` `2ed00cc7971980f324a42496992122662ea239bf`，且通過合併後 push CI `52417852509` 與 `R-10` 冷啟動 smoke `72d8aa11` `SMOKE_PASS`）
- **背景**：上游正式發布 Stable `v1.2.0`（`b1eec8531b00a504f2d7d37db7130f6f146f49b6`，`template/` tree `2cb62627f8acc433fb2bfbb8b3fa1b2af8de11f7`，`published_at: 2026-12-25T12:13:40Z`），納入 `AG-038`（derived-state lean workflow）、`AG-039`（PR 前受影響知識最小檢核）、`AG-040`（Tier 2 標準 6 欄收據）、`AG-041`（`AARM-OBS:v1` 不可信觀察標記）與 `AG-042`（專案級常駐低風險 Auto-Merge ADR 重核及次版 L5 分級），並移除中央測試專用檔 `.ai/TEST_ONLY.md`。
- **決策**：依 `v1.1.3` 生效規範完成 Tier 3 L1–L6 完整驗收（不適用新 `AG-042` 豁免）；將候選分支 `chore/update-framework-aarm-v1.2.0`（`r2` HEAD `905701831b1bf3959633d50a4c258f0c7af6a62f`，複用 `12bb1936` 實測證據）以 expected-HEAD merge 合併至 `f7d98bed`（產生 `2ed00cc7971980f324a42496992122662ea239bf`，完整保留 `TextClassificationDatasetOptimization` `075821fa...`、`ChatGPT提供` `28593280...` 與 `.github/workflows` `0773beb8...` 子樹），同步退役 `.ai/TEST_ONLY.md`（歷史 blob 保留於基準紀錄）；不自動啟用 `.ai/resource-profile.md` 或 `.ai/logs/framework/`；回復錨點為 `f7d98bedcff557375bb349fcd0cfad1295f55b7b`（原驗收基準 `5e568cc665e0acd4e92efd7959ae04475cda4e06`）。
- **後果**：共用框架、Antigravity 實機及 repo-state 接續正式採用 `v1.2.0`，保留全部專案專屬核心規則、成對 CSV 唯讀閘門與 Tier 3 獨立審查要求；ChatGPT、Codex CLI/Cloud、Claude Code、Copilot、Web 原生 runtime 與跨平台實機切換仍維持 `UNVERIFIED`（所有入口檔完整保留）。

### ADR-0008：選擇性更新通用 AI 框架至 AARM v1.2.1（源自 `hun186/ai-project-md-template@fb55fb95`）
- **狀態**：`Accepted`（2027-01-01 經獨立稽核 Phase 1 `57c08ff0a54194def57eabd73bdab769` `PHASE1_PASS` 與 Phase 2 `2dd77102e0218004719eb630f1a3db25` `AUDIT_PASS`／`ELIGIBLE_FOR_REUSE`、26/26 Antigravity `inotifywait` 實測、PR #88 `r2` HEAD `1c03e2ea` Hosted CI `53075641168` 與 Tier 1/3 Codex GitHub Bot Review `#8271088447` 零 findings、綁定 L6 人工核准並合併至 `main` `12c11ff239f707719721edf6113da3f84426af55`，且通過合併後 push CI `53081951704` 與 `V-08` 冷啟動 smoke `8d4256ad` `SMOKE_PASS`）
- **背景**：上游正式發布 Stable `v1.2.1`（`fb55fb95d6cd63c8f45176dc49d02534d839fe19`，`template/` tree `2ae2c6f50ebb2c5f0b9ffbbf0b1f8a27066e93dc`，`published_at: 2027-01-01T01:40:54Z`），新增 `AG-043` 選用觀測知情同意與隱私告知（`.ai/OBSERVABILITY_NOTICE.md` / `AARM-OBS-NOTICE-1`）、獨立 `ON`/`OFF`/`UNSET` 控制、即時撤銷、同意 ADR 排除於 `AG-042` Auto-Merge、以及嚴格 ASCII `AARM-OBS:v1` fail-closed 解析。
- **決策**：依 `v1.2.0` 生效規範完成 Tier 3 L1–L6 完整驗收（不適用 `AG-042` 低風險豁免或 Tier 2 降級）；將 `cand_runtime` `464f5f65738092a7ec2587dd194feae37ad56931` 與 docs-only `r2` `1c03e2ea1f4eec497cb76d57629a49099b1f7ca8` 以 expected-HEAD merge 合併至 `4822098e`（產生 `12c11ff239f707719721edf6113da3f84426af55`，`TextClassificationDatasetOptimization` `61746555...`、`ChatGPT提供` `7b902e51...` 與 `.github/workflows` `0773beb8...` 子樹完全保留）；未隨本次升級自動啟用任何觀測模組；回復錨點為 `4822098e41fcd71e93e279b653f1737e49af5d17`。
- **後果**：共用框架、Antigravity 實機及 repo-state 接續正式採用 `v1.2.1`，保留全部專案專屬核心規則、成對 CSV 唯讀閘門與 Tier 3 獨立審查要求；ChatGPT、Codex CLI/Cloud、Claude Code、Copilot、Web 原生 runtime 與跨平台實機切換仍維持 `UNVERIFIED`（所有入口檔完整保留）。

### ADR-0009：依 `AARM-OBS-NOTICE-1`（`AG-043`）設定本公開 repo 之 PR 摘要觀測偏好
- **狀態**：`Accepted`（**已於 PR #89 `2fcfabd` 經專案擁有者直接核准合併生效**；依 `AG-043`，建立 `AARM-OBS` 同意 ADR `ON` 排除於 `AG-042` 低風險 Auto-Merge 之外）
- **專案綁定**：`hun186/text-category-profiler-auto-collector`（公開倉庫，`isPrivate: false`）
- **獨立選項狀態**：
  - **PR 結構化觀測摘要（`AARM-OBS:v1`）**：**`ON`**
  - **本地活動紀錄（`.ai/logs/framework/`，`AARM-LOG-1`）**：**`UNSET`**（未啟用；無建立、寫入或刪除授權；`.ai/resource-profile.md` 亦未啟用）
- **告知版本**：`AARM-OBS-NOTICE-1`（[`.ai/OBSERVABILITY_NOTICE.md`](OBSERVABILITY_NOTICE.md)）
- **核准的可見範圍、載體與用途**：本專案為**公開 repo**，PR HTML 註解**任何人都可能看見（隱藏註解並非保密）**，本偏好 ADR 亦隨 repo 公開可見。僅於**正常已授權建立／更新尚未合併的同一專案 PR 內文底部**附帶單行嚴格 ASCII 註解：`<!-- AARM-OBS:v1 version=<tag_or_sha> entry=<entry> review_tier=<T1|T2|T3> ai_conflicts=<n> drift_fixes=<n> rework_events=<n> -->`，用於跨會話唯讀自檢與版本比較。嚴禁填入自由文字、raw log、完整提詞、憑證、token、產品原始碼、私人路徑或內部端點；不得以 `0` 補缺；預設標 `agent_reported`（經實際工具與審查收據交叉核對後始得升為 `tool_observed`）。不得為觀測另開 PR／commit／留言／觸發 CI，不得事後修改已合併／關閉／他人／他庫 PR，亦不自動上傳中央 repo。
- **非敏感 owner 核准參照**：owner 於 `2027-01-01` 完成 `AARM-OBS-NOTICE-1` 告知閱讀後明確回覆開啟 PR 摘要，並綁定 PR #89（`docs/aarm-v1.2.1-adoption-record` → `2fcfabd70b9a25ca5fc8ef91b30ee4d3970e6eeb`）之直接核准與合併紀錄作為可查證跨會話核准來源（不含個人身分資訊）。
- **日期、效期與撤銷方式**：自 PR #89 合併至 `main` 起生效（`2027-01-01`），無固定到期日。隨時可透過明確指示撤銷：當前直接停用立即優先於歷史 `ON` 停止新蒐集與寫入，跨會話撤銷以取代 ADR 持久化；停用不自動刪除舊資料或修改舊 PR。若實質新增內容、目的、載體、可見範圍或目標 repo／fork，須重新取得知情同意。已取代尚未合併之舊 `AG-041` 提案 PR #87（已關閉）。

## 維護規則

- 狀態使用 `Proposed`、`Accepted`、`Superseded`、`Rejected` 或 `Deprecated`。
- 只有 `Accepted` 決策可視為目前設計約束；仍需與實際程式碼交叉查證。
- 大量舊的 Superseded／Rejected 紀錄可移到 `.ai/archive/decisions-YYYY.md`，但 Active Decision Index 應保留必要替代鏈。
- 不記錄秘密、內部帳密或可識別個人的審批資訊。
