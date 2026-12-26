"""ATEI-006 strictly read-only multi-task three-way merge preview (CLI + GUI).

Evaluates 2..N Stage 1 ZIP candidate packages against one common baseline pair
(`2-1.TopicTree_old.csv` + `2-2.ClassTable_old.csv`) purely in memory via
`paired_three_way_merge.preview_three_way_merge`.

Safety guarantees:
- Strictly read-only: zero disk writes, zero baseline CSV mutations, zero backup
  or journal modifications, and zero silent conflict resolution.
- Even when conflict-free, `CommitEligible` is always `False`; this tool is for
  human pre-flight inspection and combined DAG topology preview only.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from queue import Empty, Queue
import stat
import sys
import threading

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.gui_execution_service import classify_classtable_suggestions
from taxonomy_review.paired_three_way_merge import (
    MAX_MERGE_TASKS,
    ThreeWayMergeError,
    preview_three_way_merge,
)
from taxonomy_review.paired_version_store import make_pair_version
from taxonomy_review.task_zip_plan import ImportPlanError, verify_partial_stages
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_readonly_copyable_text,
    get_dpi_scale,
    open_topology_window,
    scaled_px,
)


class MultiTaskMergePreviewError(ValueError):
    """Raised when multi-task merge preview inputs or verification fail."""


def _normalize_task_id(path: Path, index: int, seen_ids: set[str]) -> str:
    stem = path.stem.strip()
    if not stem or any(ord(ch) < 32 for ch in stem):
        base_id = f"task-{index + 1}"
    else:
        base_id = stem
    candidate = base_id
    suffix = 2
    while candidate in seen_ids:
        candidate = f"{base_id}#{suffix}"
        suffix += 1
    seen_ids.add(candidate)
    return candidate


def validate_stage1_zip_paths(paths, *, max_tasks: int = MAX_MERGE_TASKS) -> list[tuple[str, Path]]:
    """Validate 2..max_tasks distinct existing Stage 1 ZIP paths and assign TaskIds."""
    if type(max_tasks) is not int or not 2 <= max_tasks <= MAX_MERGE_TASKS:
        raise MultiTaskMergePreviewError(
            f"max_tasks 必須為介於 2 與 {MAX_MERGE_TASKS} 之間的整數。"
        )
    if isinstance(paths, (str, bytes, Path, dict)):
        raise MultiTaskMergePreviewError("paths 必須為 Stage 1 ZIP 路徑序列。")
    try:
        raw_list = list(paths)
    except TypeError as exc:
        raise MultiTaskMergePreviewError("paths 必須為可迭代的 Stage 1 ZIP 路徑序列。") from exc
    if len(raw_list) < 2:
        raise MultiTaskMergePreviewError("多任務合併預覽至少需要 2 個第一階段 ZIP 檔案。")
    if len(raw_list) > max_tasks:
        raise MultiTaskMergePreviewError(f"第一階段 ZIP 數量超過上限（最多 {max_tasks} 個）。")

    resolved_items: list[tuple[str, Path]] = []
    seen_paths: set[Path] = set()
    seen_ids: set[str] = set()
    for idx, raw in enumerate(raw_list):
        if isinstance(raw, Path):
            raw_path = raw
        elif isinstance(raw, str):
            stripped = raw.strip()
            if not stripped:
                raise MultiTaskMergePreviewError(f"第 {idx + 1} 筆 ZIP 路徑為空白。")
            raw_path = Path(stripped)
        else:
            raise MultiTaskMergePreviewError(f"第 {idx + 1} 筆 ZIP 路徑格式無效。")
        try:
            resolved = raw_path.resolve(strict=True)
        except OSError as exc:
            raise MultiTaskMergePreviewError(
                f"找不到第 {idx + 1} 個第一階段 ZIP：{raw_path}"
            ) from exc
        if not resolved.is_file() or resolved.suffix.lower() != ".zip":
            raise MultiTaskMergePreviewError(
                f"第 {idx + 1} 個輸入不是有效的 ZIP 檔案：{resolved}"
            )
        if resolved in seen_paths:
            raise MultiTaskMergePreviewError(
                f"不可重複加入同一個第一階段 ZIP：{resolved.name}"
            )
        seen_paths.add(resolved)
        task_id = _normalize_task_id(resolved, idx, seen_ids)
        resolved_items.append((task_id, resolved))
    return resolved_items


def _read_regular_csv_bytes(path: Path, label: str) -> bytes:
    with path.open("rb") as handle:
        mode = os.fstat(handle.fileno()).st_mode
        if not stat.S_ISREG(mode):
            raise MultiTaskMergePreviewError(f"基準 {label} 必須為一般檔案：{path}")
        raw = handle.read(delta.MAX_CSV_BYTES + 1)
    if len(raw) > delta.MAX_CSV_BYTES:
        raise MultiTaskMergePreviewError(
            f"基準 {label} 檔案超過大小上限（{delta.MAX_CSV_BYTES} bytes）：{path}"
        )
    return raw


def _safe_write(stream, text: str) -> None:
    """Write text safely to streams whose encoding cannot represent all Unicode chars."""
    encoding = getattr(stream, "encoding", None)
    if encoding:
        try:
            text.encode(encoding)
        except UnicodeEncodeError:
            text = text.encode(encoding, errors="replace").decode(encoding)
        except LookupError:
            pass
    stream.write(text)


def preview_stage1_zips_merge(
    stage1_paths,
    *,
    base_tree: Path | str = DEFAULT_TREE,
    base_class: Path | str = DEFAULT_CSV,
    max_tasks: int = MAX_MERGE_TASKS,
) -> dict:
    """Strictly read-only multi-task three-way merge preview for Stage 1 ZIPs."""
    validated = validate_stage1_zip_paths(stage1_paths, max_tasks=max_tasks)
    try:
        base_tree_path = Path(base_tree).resolve(strict=True)
        base_class_path = Path(base_class).resolve(strict=True)
        base_tree_bytes = _read_regular_csv_bytes(base_tree_path, "TopicTree")
        base_class_bytes = _read_regular_csv_bytes(base_class_path, "ClassTable")
        base_pair = make_pair_version(base_tree_bytes, base_class_bytes)
    except MultiTaskMergePreviewError:
        raise
    except (OSError, ValueError) as exc:
        raise MultiTaskMergePreviewError(f"無法讀取基準雙表檔案：{exc}") from exc

    task_specs: list[dict] = []
    input_tasks: list[dict] = []
    identical_edges: list[list[str]] = []
    seen_identical_edges: set[tuple[str, ...]] = set()
    identical_meta: dict[str, dict] = {}
    total_revisions = 0
    total_old_supplements = 0
    tasks_with_revisions: list[str] = []
    hv_revision_tasks: list[str] = []
    hv_old_supplement_tasks: list[str] = []

    for task_id, path in validated:
        try:
            archive_report, candidate_bytes = verify_partial_stages(path)
        except (ImportPlanError, OSError) as exc:
            raise MultiTaskMergePreviewError(
                f"無法驗證第一階段 ZIP「{path.name}」：{exc}"
            ) from exc

        try:
            task_delta = delta.build_delta_plan_from_pair_bytes(
                candidate_bytes,
                base_pair.tree_bytes,
                base_pair.class_bytes,
            )
        except ValueError as exc:
            raise MultiTaskMergePreviewError(
                f"無法解析任務「{path.name}」的雙表差異：{exc}"
            ) from exc

        suggestions = classify_classtable_suggestions({"TaxonomyDelta": task_delta})
        rev_count = len(suggestions["RevisionRows"])
        old_sup_count = len(suggestions["OldNodeSupplements"])
        new_meta_count = len(suggestions["NewNodeAdditions"])
        total_revisions += rev_count
        total_old_supplements += old_sup_count
        if rev_count:
            tasks_with_revisions.append(task_id)
        if suggestions["HighVolumeRevisions"]:
            hv_revision_tasks.append(task_id)
        if suggestions["HighVolumeOldNodeSupplements"]:
            hv_old_supplement_tasks.append(task_id)

        for row in task_delta.get("IdenticalExistingEdges") or []:
            row_key = tuple(row)
            if row_key not in seen_identical_edges:
                seen_identical_edges.add(row_key)
                identical_edges.append(list(row))
        for label, meta in (task_delta.get("IdenticalExistingMetadata") or {}).items():
            identical_meta.setdefault(label, dict(meta))

        archive_sha = (
            archive_report.get("ArchiveVerification", {})
            .get("Stage1", {})
            .get("ArchiveSha256", "")
        )
        input_tasks.append({
            "TaskId": task_id,
            "Path": str(path),
            "Filename": path.name,
            "ArchiveSha256": archive_sha,
            "PlanId": task_delta["PlanId"],
            "Status": task_delta["Status"],
            "ProposedEdgeCount": len(task_delta["ProposedEdgeAdditions"]),
            "ProposedMetadataCount": len(task_delta["ProposedMetadataAdditions"]),
            "ConflictCount": len(task_delta["Conflicts"]),
            "NewNodeAdditionCount": new_meta_count,
            "OldNodeSupplementCount": old_sup_count,
            "RevisionCount": rev_count,
            "HighVolumeRevisions": bool(suggestions["HighVolumeRevisions"]),
            "HighVolumeOldNodeSupplements": bool(suggestions["HighVolumeOldNodeSupplements"]),
            "AIServiceAttribution": dict(task_delta.get("AIServiceAttribution") or {}),
        })
        task_specs.append({
            "TaskId": task_id,
            "BaseVersionId": base_pair.version_id,
            "CandidateBytes": candidate_bytes,
            "ExpectedReview": task_delta,
        })

    try:
        merge_report, merged_pair = preview_three_way_merge(
            base_pair, task_specs, max_tasks=max_tasks,
        )
    except (ThreeWayMergeError, ValueError) as exc:
        raise MultiTaskMergePreviewError(f"三方合併預覽失敗：{exc}") from exc

    topology_preview = None
    if merged_pair is not None and merge_report["Status"] == "MERGE_READY_FOR_HUMAN_REVIEW":
        _, _, base_tree_rows = delta._parse_csv_bytes(
            base_pair.tree_bytes, delta.TREE_HEADERS, "base TopicTree",
        )
        _, _, base_class_rows = delta._parse_csv_bytes(
            base_pair.class_bytes, delta.HEADERS, "base ClassTable",
        )
        _, _, merged_tree_rows = delta._parse_csv_bytes(
            merged_pair.tree_bytes, delta.TREE_HEADERS, "merged TopicTree",
        )
        _, _, merged_class_rows = delta._parse_csv_bytes(
            merged_pair.class_bytes, delta.HEADERS, "merged ClassTable",
        )
        added_edges = [list(r) for r in merged_tree_rows[len(base_tree_rows):]]
        added_meta = {
            r[0]: {"CT": r[1], "Explanation": r[2], "Notes": r[3]}
            for r in merged_class_rows[len(base_class_rows):]
        }
        new_nodes = sorted(delta._nodes(merged_tree_rows) - delta._nodes(base_tree_rows))
        topology_preview = {
            "TaxonomyDelta": {
                "ProposedEdgeAdditions": added_edges,
                "IdenticalExistingEdges": identical_edges,
                "NewGraphNodes": new_nodes,
                "ProposedMetadataAdditions": added_meta,
                "IdenticalExistingMetadata": identical_meta,
                "Conflicts": [],
            }
        }

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_MULTI_TASK_STAGE1_MERGE_PREVIEW",
        "Status": merge_report["Status"],
        "MergePreviewId": merge_report["MergePreviewId"],
        "CommonBase": {
            "TreePath": str(base_tree_path),
            "ClassPath": str(base_class_path),
            "VersionId": base_pair.version_id,
        },
        "InputTasks": input_tasks,
        "MergeReport": merge_report,
        "SuggestionsSummary": {
            "TotalRevisionSuggestions": total_revisions,
            "TotalOldNodeSupplements": total_old_supplements,
            "TasksWithRevisions": tasks_with_revisions,
            "HighVolumeRevisionTasks": hv_revision_tasks,
            "HighVolumeOldNodeSupplementTasks": hv_old_supplement_tasks,
        },
        "TopologyPreview": topology_preview,
        "CommitEligible": False,
        "Approved": False,
        "CommittedGeneration": False,
        "FilesModified": False,
    }


def _format_conflict_entry(index: int, conflict: dict) -> str:
    kind = conflict.get("Kind", "UNKNOWN")
    if kind == "PER_TASK_CONFLICT":
        inner = conflict.get("TaskConflicts") or []
        return (
            f"{index}. [單一任務衝突] 任務「{conflict.get('TaskId')}」"
            f"狀態={conflict.get('TaskStatus')}，內含 {len(inner)} 筆衝突：\n"
            f"   {json.dumps(inner, ensure_ascii=False)}"
        )
    if kind == "CROSS_TASK_NODE_CASE_COLLISION":
        return (
            f"{index}. [跨任務節點大小寫碰撞] 任務「{conflict.get('TaskId')}」節點"
            f"「{conflict.get('Label')}」與「{conflict.get('OtherTaskId')}」既有節點"
            f"「{conflict.get('ConflictingLabel')}」僅大小寫不同。"
        )
    if kind == "CROSS_TASK_EDGE_ATTRIBUTE_CONFLICT":
        return (
            f"{index}. [跨任務邊屬性衝突] ({conflict.get('Parent')} -> {conflict.get('Child')}, "
            f"關係={conflict.get('Relation')})：「{conflict.get('FirstTaskId')}」"
            f"={conflict.get('FirstRow')} vs 「{conflict.get('TaskId')}」"
            f"={conflict.get('ConflictingRow')}。"
        )
    if kind == "CROSS_TASK_EDGE_RELATION_CONFLICT":
        return (
            f"{index}. [跨任務邊關係衝突] ({conflict.get('Parent')} -> {conflict.get('Child')})："
            f"「{conflict.get('OtherTaskId')}」={conflict.get('ConflictingRelations')} vs "
            f"「{conflict.get('TaskId')}」={conflict.get('Relations')}。"
        )
    if kind == "CROSS_TASK_METADATA_CASE_COLLISION":
        return (
            f"{index}. [跨任務 ClassTable 大小寫碰撞] 任務「{conflict.get('TaskId')}」類別"
            f"「{conflict.get('ClassLabel')}」與「{conflict.get('OtherTaskId')}」既有類別"
            f"「{conflict.get('ConflictingLabel')}」僅大小寫不同。"
        )
    if kind == "CROSS_TASK_METADATA_CONFLICT":
        return (
            f"{index}. [跨任務 ClassTable 內容衝突] 類別「{conflict.get('ClassLabel')}」："
            f"「{conflict.get('FirstTaskId')}」={conflict.get('FirstEntry')} vs "
            f"「{conflict.get('TaskId')}」={conflict.get('ConflictingEntry')}。"
        )
    if kind == "CROSS_TASK_NEW_NODE_METADATA_ASYMMETRY":
        return (
            f"{index}. [跨任務新節點說明不對稱] 類別「{conflict.get('ClassLabel')}」："
            f"有 ClassTable 補充={conflict.get('TasksWithMetadata')}；"
            f"缺少 ClassTable={conflict.get('TasksWithoutMetadata')}。"
        )
    if kind == "CROSS_TASK_HIERARCHY_CYCLE":
        return (
            f"{index}. [跨任務階層循環] 合併後出現循環邊："
            f"({conflict.get('Parent')} -> {conflict.get('Child')}, "
            f"關係={conflict.get('Relation')})。"
        )
    return f"{index}. [{kind}] {json.dumps(conflict, ensure_ascii=False)}"


def format_merge_summary_text(bundle: dict) -> str:
    """Format Traditional Chinese executive summary for a merge preview bundle."""
    report = bundle.get("MergeReport") or {}
    base = bundle.get("CommonBase") or {}
    sugg = bundle.get("SuggestionsSummary") or {}
    status = bundle.get("Status") or report.get("Status") or "UNKNOWN"
    status_label = {
        "MERGE_READY_FOR_HUMAN_REVIEW": "無衝突（可合併檢視，仍須人工審核與逐任務正式入庫）",
        "MERGE_CONFLICTS_BLOCKED": "已阻擋（偵測到衝突，禁止靜默覆蓋或合併）",
    }.get(status, status)
    added = report.get("AddedRows") or {"TopicTree": 0, "ClassTable": 0}
    shared_edges = report.get("SharedIdenticalEdgeAdditions") or []
    shared_meta = report.get("SharedIdenticalMetadataAdditions") or []
    conflicts = report.get("Conflicts") or []
    order = report.get("SerializedTaskOrder") or []
    total_rev = sugg.get("TotalRevisionSuggestions", 0)
    total_old = sugg.get("TotalOldNodeSupplements", 0)
    rev_tasks = sugg.get("TasksWithRevisions") or []
    hv_rev_tasks = sugg.get("HighVolumeRevisionTasks") or []
    hv_old_tasks = sugg.get("HighVolumeOldNodeSupplementTasks") or []
    added_line = (
        f"合併後預計新增：TopicTree 邊 {added.get('TopicTree', 0)} 條、"
        f"ClassTable 條目 {added.get('ClassTable', 0)} 筆"
        if status == "MERGE_READY_FOR_HUMAN_REVIEW"
        else "合併後預計新增：（已阻擋，未產生合併候選）"
    )

    lines = [
        "【ATEI-006 多任務三方合併唯讀預覽摘要】",
        f"合併預覽狀態：{status_label}",
        f"MergePreviewId：{bundle.get('MergePreviewId', '')}",
        f"共同基準 VersionId：{base.get('VersionId', '')}",
        f"基準 TopicTree：{base.get('TreePath', '')}",
        f"基準 ClassTable：{base.get('ClassPath', '')}",
        f"任務數量：{len(order)}；序列化順序：{' → '.join(order)}",
        "",
        added_line,
        f"跨任務重複且完全相同（已明確揭露）：邊 {len(shared_edges)} 條、"
        f"ClassTable {len(shared_meta)} 筆",
        f"衝突筆數：{len(conflicts)} 筆",
    ]
    if status == "MERGE_READY_FOR_HUMAN_REVIEW":
        lines.extend([
            f"合併候選 VersionId：{report.get('MergedCandidateVersionId')}",
            "序列提交位元組等價驗證："
            f"{'通過' if report.get('SequentialCommitEquivalenceVerified') else '未通過'}",
            "逐任務重播 no-op 驗證："
            f"{'通過' if report.get('ReplayNoOpVerified') else '未通過'}",
        ])
    if total_rev:
        hv_note = (
            f"（⚠ 異常大量任務：{', '.join(hv_rev_tasks)}）"
            if hv_rev_tasks else ""
        )
        lines.extend([
            "",
            f"⚠ 注意：共偵測到 {total_rev} 筆「ClassTable_既有條目修訂建議.csv」（各任務合計）"
            f"（涉及任務：{', '.join(rev_tasks)}）{hv_note}。"
            "受影響任務在正式入庫時仍會被阻擋，須人工處理完修訂建議後再重跑。",
        ])
    if total_old:
        hv_old_note = (
            f" ⚠ 異常大量任務：{', '.join(hv_old_tasks)}。"
            if hv_old_tasks else ""
        )
        lines.append(
            f"ℹ 提示：共包含 {total_old} 筆「ClassTable_既有節點補充建議.csv」（各任務合計）"
            f"（無衝突時逐任務正式入庫將附加寫入 2-2.ClassTable_old.csv，請核對明細）。{hv_old_note}"
        )
    lines.extend([
        "",
        "安全聲明：本結果完全於記憶體中唯讀計算（FilesModified=False、CommitEligible=False），"
        "未修改任何基準 CSV、ZIP、備份或交易日誌，亦不代表正式核准。",
    ])
    return "\n".join(lines)


def format_merge_details_text(bundle: dict) -> str:
    """Format detailed Traditional Chinese task breakdown, shared items, conflicts, and steps."""
    report = bundle.get("MergeReport") or {}
    tasks = bundle.get("InputTasks") or []
    shared_edges = report.get("SharedIdenticalEdgeAdditions") or []
    shared_meta = report.get("SharedIdenticalMetadataAdditions") or []
    conflicts = report.get("Conflicts") or []
    steps = report.get("SequentialCommitSteps") or []

    lines = ["【1. 各任務摘要】"]
    for idx, item in enumerate(tasks, 1):
        sha_short = (item.get("ArchiveSha256") or "")[:12] or "N/A"
        attr = item.get("AIServiceAttribution") or {}
        services = ", ".join(attr.get("Services") or []) or "未標記"
        rev_flag = " ⚠異常大量" if item.get("HighVolumeRevisions") else ""
        old_flag = " ⚠異常大量" if item.get("HighVolumeOldNodeSupplements") else ""
        lines.extend([
            f"{idx}. {item['TaskId']}（{item['Filename']}）",
            f"   狀態：{item['Status']}｜SHA256：{sha_short}｜AI 來源自述：{services}",
            f"   擬新增邊：{item['ProposedEdgeCount']}｜擬新增 ClassTable："
            f"{item['ProposedMetadataCount']}（新節點 {item['NewNodeAdditionCount']}、"
            f"既有節點補充 {item['OldNodeSupplementCount']}{old_flag}）",
            f"   既有條目修訂建議：{item['RevisionCount']}{rev_flag} 筆｜"
            f"單任務衝突：{item['ConflictCount']} 筆",
        ])

    lines.extend(["", "【2. 跨任務完全相同之重複新增（明確揭露，不靜默合併）】"])
    if not shared_edges and not shared_meta:
        lines.append("無跨任務重複新增項目。")
    else:
        for edge in shared_edges:
            row = edge.get("Row") or []
            owners = ", ".join(edge.get("TaskIds") or [])
            lines.append(f"- 邊：{row}（來源任務：{owners}）")
        for meta in shared_meta:
            owners = ", ".join(meta.get("TaskIds") or [])
            lines.append(f"- ClassTable：{meta.get('ClassLabel')}（來源任務：{owners}）")

    lines.extend(["", "【3. 衝突清單】"])
    if not conflicts:
        lines.append("無衝突。")
    else:
        for idx, conflict in enumerate(conflicts, 1):
            lines.append(_format_conflict_entry(idx, conflict))

    if steps:
        lines.extend(["", "【4. 序列提交等價步驟（依目前清單順序）】"])
        for idx, step in enumerate(steps, 1):
            added = step.get("AddedRows") or {}
            lines.append(
                f"{idx}. {step['TaskId']}：TopicTree +{added.get('TopicTree', 0)} / "
                f"ClassTable +{added.get('ClassTable', 0)}｜"
                f"NoChanges={step.get('NoChanges')}｜"
                f"ResultVersionId={step['ResultVersionId'][:16]}…"
            )
    return "\n".join(lines)


def run_merge_preview_worker(
    paths,
    results: Queue,
    *,
    base_tree: Path | str = DEFAULT_TREE,
    base_class: Path | str = DEFAULT_CSV,
) -> None:
    """Off-thread worker for read-only multi-task merge preview (no Tk calls)."""
    try:
        bundle = preview_stage1_zips_merge(paths, base_tree=base_tree, base_class=base_class)
        results.put(("result", bundle))
    except Exception as exc:
        results.put(("error", f"{type(exc).__name__}: {exc}"))


def open_multi_task_merge_window(
    parent,
    *,
    initial_paths=None,
    base_tree: Path | str = DEFAULT_TREE,
    base_class: Path | str = DEFAULT_CSV,
):
    """Open HiDPI read-only multi-task Stage 1 three-way merge preview window."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    win = tk.Toplevel(parent)
    win.title("ATEI-006 多任務三方合併唯讀預覽")
    scale = get_dpi_scale(win)
    apply_scaled_window_bounds(win, 1080, 740, 820, 560, scale)

    selected_paths: list[str] = []
    seen_resolved: set[Path] = set()
    if initial_paths:
        for raw in initial_paths:
            if not raw:
                continue
            try:
                p = Path(raw).resolve(strict=True)
            except OSError:
                continue
            if p.is_file() and p.suffix.lower() == ".zip" and p not in seen_resolved:
                if len(selected_paths) < MAX_MERGE_TASKS:
                    seen_resolved.add(p)
                    selected_paths.append(str(p))

    results: Queue = Queue()
    state = {"busy": False, "last_bundle": None}
    status_var = tk.StringVar(
        master=win,
        value=f"請加入 2～{MAX_MERGE_TASKS} 個第一階段 ZIP（純記憶體唯讀比對，不修改任何檔案）。",
    )
    copy_callbacks: dict[str, object] = {}

    frame = ttk.Frame(win, padding=scaled_px(12, scale))
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(3, weight=1)

    list_group = ttk.LabelFrame(
        frame, text=f"第一階段 ZIP 清單（依序作為序列提交等價順序，最多 {MAX_MERGE_TASKS} 個）",
        padding=scaled_px(8, scale),
    )
    list_group.grid(row=0, column=0, sticky="ew")
    list_group.columnconfigure(0, weight=1)

    list_wrap = ttk.Frame(list_group)
    list_wrap.grid(row=0, column=0, sticky="nsew")
    list_wrap.columnconfigure(0, weight=1)
    listbox = tk.Listbox(list_wrap, height=6, exportselection=False, selectmode="extended")
    listbox.grid(row=0, column=0, sticky="ew")
    lb_y = ttk.Scrollbar(list_wrap, orient="vertical", command=listbox.yview)
    lb_y.grid(row=0, column=1, sticky="ns")
    lb_x = ttk.Scrollbar(list_wrap, orient="horizontal", command=listbox.xview)
    lb_x.grid(row=1, column=0, sticky="ew")
    listbox.configure(yscrollcommand=lb_y.set, xscrollcommand=lb_x.set)

    list_btns = ttk.Frame(list_group)
    list_btns.grid(row=0, column=1, sticky="ns", padx=(scaled_px(8, scale), 0))

    def set_text(widget, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def invalidate_results() -> None:
        state["last_bundle"] = None
        topo_btn.configure(state="disabled")
        set_text(summary_txt, "")
        set_text(details_txt, "")
        set_text(json_txt, "")

    def refresh_listbox(select_indices=None) -> None:
        listbox.delete(0, "end")
        for idx, p in enumerate(selected_paths, 1):
            listbox.insert("end", f"{idx}. {Path(p).name}  —  {p}")
        if select_indices:
            for idx in select_indices:
                if 0 <= idx < len(selected_paths):
                    listbox.selection_set(idx)

    def add_zips() -> None:
        if state["busy"]:
            return
        chosen = filedialog.askopenfilenames(
            parent=win,
            title="加入第一階段 ZIP（可多選）",
            filetypes=[("ZIP 檔案", "*.zip")],
        )
        if not chosen:
            return
        added = 0
        skipped_dup = 0
        skipped_limit = 0
        for raw in chosen:
            try:
                resolved = Path(raw).resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_file() or resolved.suffix.lower() != ".zip":
                continue
            if resolved in seen_resolved:
                skipped_dup += 1
                continue
            if len(selected_paths) >= MAX_MERGE_TASKS:
                skipped_limit += 1
                continue
            seen_resolved.add(resolved)
            selected_paths.append(str(resolved))
            added += 1
        refresh_listbox()
        if added:
            invalidate_results()
        notes = [f"已加入 {added} 個 ZIP（目前共 {len(selected_paths)} 個）"]
        if skipped_dup:
            notes.append(f"略過重複 {skipped_dup} 個")
        if skipped_limit:
            notes.append(f"超過上限略過 {skipped_limit} 個")
        status_var.set("；".join(notes) + "。")

    def remove_selected() -> None:
        if state["busy"]:
            return
        indices = sorted(listbox.curselection(), reverse=True)
        if not indices:
            return
        for idx in indices:
            removed = Path(selected_paths.pop(idx))
            seen_resolved.discard(removed)
        refresh_listbox()
        invalidate_results()
        status_var.set(f"已移除選取項目（目前共 {len(selected_paths)} 個）。")

    def move_up() -> None:
        if state["busy"]:
            return
        indices = sorted(listbox.curselection())
        if not indices or indices[0] == 0:
            return
        for idx in indices:
            selected_paths[idx - 1], selected_paths[idx] = selected_paths[idx], selected_paths[idx - 1]
        refresh_listbox([idx - 1 for idx in indices])
        invalidate_results()
        status_var.set("已調整任務順序並清除先前結果；請重新執行「執行唯讀合併預覽」。")

    def move_down() -> None:
        if state["busy"]:
            return
        indices = sorted(listbox.curselection(), reverse=True)
        if not indices or indices[0] >= len(selected_paths) - 1:
            return
        for idx in indices:
            selected_paths[idx + 1], selected_paths[idx] = selected_paths[idx], selected_paths[idx + 1]
        refresh_listbox([idx + 1 for idx in indices])
        invalidate_results()
        status_var.set("已調整任務順序並清除先前結果；請重新執行「執行唯讀合併預覽」。")

    def clear_all() -> None:
        if state["busy"]:
            return
        selected_paths.clear()
        seen_resolved.clear()
        refresh_listbox()
        invalidate_results()
        status_var.set(f"已清空清單；請加入 2～{MAX_MERGE_TASKS} 個第一階段 ZIP。")

    add_btn = ttk.Button(list_btns, text="加入第一階段 ZIP…", command=add_zips)
    rm_btn = ttk.Button(list_btns, text="移除選取", command=remove_selected)
    up_btn = ttk.Button(list_btns, text="上移", command=move_up)
    dn_btn = ttk.Button(list_btns, text="下移", command=move_down)
    clr_btn = ttk.Button(list_btns, text="清空清單", command=clear_all)
    for b in (add_btn, rm_btn, up_btn, dn_btn, clr_btn):
        b.pack(fill="x", pady=2)

    actions = ttk.Frame(frame)
    actions.grid(row=1, column=0, sticky="ew", pady=(scaled_px(8, scale), scaled_px(4, scale)))
    run_btn = ttk.Button(actions, text="執行唯讀合併預覽")
    run_btn.pack(side="left")
    topo_btn = ttk.Button(actions, text="檢視合併後分類拓撲圖", state="disabled")
    topo_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    copy_btn = ttk.Button(actions, text="複製目前分頁")
    copy_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    progress = ttk.Progressbar(actions, mode="indeterminate", length=scaled_px(130, scale))
    progress.pack(side="left", padx=(scaled_px(8, scale), 0))

    ttk.Label(
        frame, textvariable=status_var, wraplength=scaled_px(980, scale),
    ).grid(row=2, column=0, sticky="w", pady=(0, scaled_px(6, scale)))

    notebook = ttk.Notebook(frame)
    notebook.grid(row=3, column=0, sticky="nsew")

    def make_tab(title: str, *, monospace: bool = False):
        pane = ttk.Frame(notebook)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(0, weight=1)
        text_font = ("Consolas", 10) if monospace else ("Microsoft JhengHei UI", 10)
        widget = tk.Text(
            pane, wrap="word", font=text_font, padx=6, pady=6, spacing1=1, spacing3=2,
        )
        copy_all = configure_readonly_copyable_text(widget, win)
        bar = ttk.Scrollbar(pane, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=bar.set)
        widget.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        notebook.add(pane, text=title)
        copy_callbacks[str(pane)] = copy_all
        return pane, widget

    summary_pane, summary_txt = make_tab("合併摘要")
    _, details_txt = make_tab("任務明細與衝突")
    _, json_txt = make_tab("原始 JSON", monospace=True)

    control_buttons = (add_btn, rm_btn, up_btn, dn_btn, clr_btn, run_btn, copy_btn)

    def set_busy(busy: bool) -> None:
        state["busy"] = busy
        for b in control_buttons:
            b.configure(state="disabled" if busy else "normal")
        has_topo = (
            state["last_bundle"] is not None
            and state["last_bundle"].get("TopologyPreview") is not None
        )
        topo_btn.configure(state="normal" if (not busy and has_topo) else "disabled")
        if busy:
            progress.start(15)
        else:
            progress.stop()

    def poll() -> None:
        if not win.winfo_exists():
            return
        try:
            kind, value = results.get_nowait()
        except Empty:
            win.after(80, poll)
            return
        if not win.winfo_exists():
            return
        try:
            if kind == "result":
                state["last_bundle"] = value
                set_text(summary_txt, format_merge_summary_text(value))
                set_text(details_txt, format_merge_details_text(value))
                set_text(json_txt, json.dumps(value, ensure_ascii=False, indent=2))
                notebook.select(summary_pane)
                if value["Status"] == "MERGE_READY_FOR_HUMAN_REVIEW":
                    sugg = value["SuggestionsSummary"]
                    rev_n = sugg["TotalRevisionSuggestions"]
                    old_n = sugg["TotalOldNodeSupplements"]
                    hv_rev = bool(sugg.get("HighVolumeRevisionTasks"))
                    hv_old = bool(sugg.get("HighVolumeOldNodeSupplementTasks"))
                    notes = []
                    if rev_n:
                        notes.append(f"⚠ 含 {rev_n} 筆既有條目修訂建議" + ("（異常大量）" if hv_rev else ""))
                    if old_n:
                        notes.append(f"含 {old_n} 筆既有節點補充建議" + ("（⚠ 異常大量）" if hv_old else ""))
                    note_text = f"（{'；'.join(notes)}）" if notes else ""
                    status_var.set(
                        f"唯讀合併預覽完成：無衝突{note_text}；可點擊「檢視合併後分類拓撲圖」。"
                    )
                else:
                    conflict_n = len(value["MergeReport"]["Conflicts"])
                    sugg = value["SuggestionsSummary"]
                    rev_n = sugg["TotalRevisionSuggestions"]
                    hv_rev = bool(sugg.get("HighVolumeRevisionTasks"))
                    rev_note = (
                        f"（⚠ 含 {rev_n} 筆既有條目修訂建議" + ("，異常大量" if hv_rev else "") + "）"
                        if rev_n else ""
                    )
                    status_var.set(
                        f"唯讀合併預覽已阻擋：偵測到 {conflict_n} 筆衝突{rev_note}，請切換至「任務明細與衝突」檢視。"
                    )
            else:
                invalidate_results()
                set_text(summary_txt, str(value))
                notebook.select(summary_pane)
                status_var.set("唯讀合併預覽失敗，請檢視摘要訊息。")
        finally:
            if win.winfo_exists():
                set_busy(False)

    def run_preview() -> None:
        if state["busy"]:
            return
        if len(selected_paths) < 2:
            messagebox.showwarning(
                "輸入不足", "請至少加入 2 個第一階段 ZIP 檔案再執行多任務合併預覽。", parent=win,
            )
            return
        invalidate_results()
        set_busy(True)
        status_var.set("正在驗證各任務 ZIP 並進行三方合併唯讀預覽（未修改任何檔案）…")
        snapshot = tuple(selected_paths)
        threading.Thread(
            target=run_merge_preview_worker,
            args=(snapshot, results),
            kwargs={"base_tree": base_tree, "base_class": base_class},
            daemon=True,
        ).start()
        win.after(80, poll)

    def show_topology() -> None:
        if state["busy"] or state["last_bundle"] is None:
            return
        topo = state["last_bundle"].get("TopologyPreview")
        if topo is None:
            return
        open_topology_window(win, topo, base_class=base_class)

    def copy_current_tab() -> None:
        if state["busy"]:
            return
        cb = copy_callbacks.get(str(notebook.select()))
        if cb is not None:
            cb()
            status_var.set("已複製目前分頁全文至剪貼簿。")

    run_btn.configure(command=run_preview)
    topo_btn.configure(command=show_topology)
    copy_btn.configure(command=copy_current_tab)

    refresh_listbox()
    return win


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage1_zips", nargs="+", type=Path, help="2..32 Stage 1 ZIP files")
    parser.add_argument("--base-tree", type=Path)
    parser.add_argument("--base-class", type=Path)
    parser.add_argument(
        "--summary", action="store_true",
        help="Print human-readable Traditional Chinese summary and conflict details instead of JSON.",
    )
    args = parser.parse_args(argv)
    if (args.base_tree is None) != (args.base_class is None):
        parser.error("custom baseline requires both --base-tree and --base-class")
    try:
        bundle = preview_stage1_zips_merge(
            args.stage1_zips,
            base_tree=args.base_tree or DEFAULT_TREE,
            base_class=args.base_class or DEFAULT_CSV,
        )
    except (OSError, MultiTaskMergePreviewError) as exc:
        _safe_write(sys.stderr, f"ERROR: {exc}\n")
        parser.exit(2)
    if args.summary:
        _safe_write(sys.stdout, format_merge_summary_text(bundle) + "\n")
        _safe_write(sys.stdout, "\n" + "=" * 60 + "\n\n")
        _safe_write(sys.stdout, format_merge_details_text(bundle) + "\n")
    else:
        print(json.dumps(bundle, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
