# Collaboration protocol
Each item has stable ID, scope, owner/session, status, base SHA, branch/PR, acceptance and evidence. Use Ready, In Progress, Blocked, Review, Done, Dropped. Check latest backlog, remote refs and open PRs before claim; coordinate overlapping work via owner or repository mechanism. Markdown claim is advisory, not atomic; use exclusive branch/ref creation or external transactional lock if available; otherwise serialize overlapping tasks. Never force-push shared state. Before updating knowledge fetch latest HEAD, compare changes, reconcile by item ID, preserve others' work; reject stale writes, use expected-head checks and retry only after reinspection. No blind overwrite. Handoff includes repo, task ID, timestamp UTC, base/head SHA, branch, PR, completed work, next action, evidence links, blockers, authorization boundaries and uncommitted work (not durable until persisted). New agent verifies checkpoint against current refs and revalidates stale evidence. Completion requires acceptance evidence, not merely an agent assertion.

## Persisted checkpoint rules
Status is a concise pointer, not duplicate backlog. Handoff records only unfinished work and references evidence by task ID, tested SHA and link. When writing multiple related files use one commit if supported; otherwise mark partial checkpoint IN_PROGRESS and record final checkpoint only after all writes verified. A commit cannot include its own SHA; use verified work base in document and report actual resulting commit separately. If write fails, record what exists and what remains. See .ai/RESUME.md and .ai/DELIVERY.md.

有可跨會話沿用的批次時，於既有 status／handoff 保存可核對的 owner 授權參照、repo／工項與允許操作、適用上限、已對帳用量與剩餘量、效期或停止原因。只索引原授權與用量證據；未觀測值標 UNKNOWN。新會話重新核對原授權、撤銷與後續消耗，換會話或工具不重置上限。保存未提交修改的位置及復原方式，區分本地 checkpoint 與已讀回的遠端結果。

## 自適應知識維護與濃縮（AG-001 / AG-002）
在已授權的既有工作及 checkpoint 內，依實際變更判斷受影響文件，不全面掃描或無差異重寫。project 僅記相對穩定的身份、入口及不變量；status 指向目前重點、handoff 記未完工作、backlog 記已接受且未完事項、contracts 記現行契約、known_issues 記已查證問題、memory 記長期教訓、evidence 保存原始驗收索引。短期 PR/ref/CI 狀態由 Git/平台查證，不在 project 重複保存；需要時在 status/handoff 註明查證基準及時間，不能把舊 snapshot 當即時狀態。API/入口變更核對 project/contracts；工項進展核對 backlog/status/handoff；問題修復核對 known_issues/evidence。僅更新實際受影響內容，保留專案客製必要規則。證據不明標未知，無授權、競爭或零寫入意圖不修復。
容量門檻（CORE）不是等待條件：已完成且無需常駐的歷史、重複敘述或過時狀態干擾選工時，可於已授權 checkpoint 提早濃縮。按穩定 ID 與來源逐項核對：保留所有未完成、阻擋、接受工項、未驗證限制、有效決策、必要證據及歷史索引；完成狀態須有適用證據，混合或矛盾紀錄不可僅因 PR 已合併而整段移除。原文先保存至可追溯的 archive（或既有等效核准位置），核對最終保存內容及索引後才移出 active；可原子提交時以同一 commit 驗證完整 diff 及可讀回的 archive，非原子時先讀回 archive 再移轉。無法確保保全或授權時保留原文。此規則不授權刪除歷史、Log 或其他檔案；既有 Log 保留協定不變。

## 智慧 Checkpoint（AG-003）
必要保存時機不變：實質進度、上下文壓縮或停止前均依 RESUME 及專案規則保存必要接續資訊（即時 PR/CI 暫態狀態由平台 API／必要時 `.ai/evidence.md` 保存，不重複寫入 `status.md`/`handoff.md`，詳 AG-038）。優先把可事先確認的相關知識更新納入同一功能 PR；不得預寫合併後的 SHA、CI 或 Review 結果，後續核對結果可在下一個已授權、及時且不衝突的持久化時機保存。Checkpoint 不等於獨立 PR；若安全接續需要即時持久化、既有 PR 不適用、會話即將中斷或專案規則要求，才依授權建立獨立 checkpoint。不得為減少 PR 而拖延必要保存或降低 CI、Review、branch protection、精確 HEAD、授權等 Gate；不得修改他人分支或已驗收 HEAD 後沿用舊證據。無實質變化不重寫，批次上限不是配額；單純查詢仍零寫入。無可用持久化能力時回報未保存及恢復指引。

## 派生狀態不落盤與抗衝突（AG-038）
可由 Git 或平台 PR API 即時推導的暫態欄位（開放 PR 清單、候選分支 HEAD/SHA、進行中或已通過的 CI 狀態、近期已合併 PR 清單）**不得**在一般單 PR 功能開發中重複寫入 `.ai/status.md` 或 `.ai/handoff.md`，避免平行 PR 必衝突與合併後 `main` 一版滯後：
- `.ai/status.md` 僅保存低頻里程碑、Current Focus（≤ 8 項）與持續存在的阻擋；一般不改變階段焦點或阻擋的獨立功能 PR **免改 `status.md`**。
- `.ai/handoff.md` 僅在會話確實中斷／暫停且仍有未完成工作、未解阻擋或跨會話授權批次時更新；可直接準備合併的例行獨立功能 PR **免改 `handoff.md`**（合併與 PR 紀錄本身即為交付狀態）。
- 此規則不省略必要的安全交接、壓縮前 checkpoint 或明確要求之持久化紀錄。

## AARM 活動紀錄
依 .ai/FRAMEWORK_LOG.md 在既有持久化時機記錄 CHECKPOINT、交接與讀回結果；批次寫入、不同會話分檔、競爭時停止維護。Log 不是任務鎖或權威記憶。
