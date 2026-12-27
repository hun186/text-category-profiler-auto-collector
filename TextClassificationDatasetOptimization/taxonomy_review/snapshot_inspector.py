"""ATEI-004 strictly read-only frozen snapshot verifier, export-root scanner & diff inspector.

Provides CLI and GUI front ends over existing read-only APIs:
- `paired_snapshot_exchange.verify_frozen_snapshot` (cryptographic manifest + CSV verifier)
- `backup_inspector._capture_live_pair_readonly` (locked, double-read live baseline capture)
- `paired_delta_plan` row-level taxonomy diff helpers

Safety guarantees:
- 100% strictly read-only: zero writes, zero lock-file creation, zero snapshot/CSV/journal
  mutations (`FilesModified=False`, `LockFileCreated=False`, `Approved=False`).
- Never follows symlinks or Windows reparse points during directory validation or scanning.
- Bounded directory scans (`MAX_SCAN_ENTRIES = 512`) fail closed on overflow.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
from queue import Empty, Queue
import stat
import sys
import threading

from taxonomy_review import backup_inspector as bi
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_snapshot_exchange as snap_ex
from taxonomy_review import paired_version_store as store
from taxonomy_review import transaction_diagnostics as diag_mod
from taxonomy_review.archive_path_preview import _root
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_readonly_copyable_text,
    get_dpi_scale,
    scaled_px,
)

MAX_SCAN_ENTRIES = 512

_SNAPSHOT_MARKERS = (
    snap_ex.SNAPSHOT_MANIFEST_NAME,
    store.TREE_NAME,
    store.CLASS_NAME,
)
_INSPECT_MODES = ("auto", "single", "export_root")

_ISSUE_LABELS = {
    "SNAPSHOT_VERIFICATION_FAILED": "快照完整性驗證失敗",
    "CASE_COLLISION": "目錄名稱大小寫碰撞",
    "UNSAFE_SNAPSHOT_ENTRY": "不安全項目（符號連結／重解析點／非預期檔案型別）",
    "LEFTOVER_STAGING_DIRECTORY": "殘留匯出暫存目錄（疑似中斷匯出）",
}

_SOURCE_LABELS = {
    "COMMITTED_JOURNAL_PAIR": "已提交交易雙表",
    "UNINITIALIZED_COMPATIBILITY_FALLBACK": "未初始化相容雙表",
}


class SnapshotInspectorError(ValueError):
    """Raised when read-only snapshot inspection or diff cannot proceed."""


def _require_nonblank_path(value, label: str) -> Path | str:
    if isinstance(value, str):
        if not value.strip():
            raise SnapshotInspectorError(f"{label} 不可為空白字串。")
        return value
    if isinstance(value, os.PathLike):
        raw = os.fspath(value)
        if not raw or (isinstance(raw, str) and not raw.strip()):
            raise SnapshotInspectorError(f"{label} 不可為空白路徑。")
        return value
    raise SnapshotInspectorError(f"{label} 必須為有效路徑。")


def _validate_plain_dir(value, label: str) -> Path:
    """Reject symlinks/reparse points/`..` and canonicalize Windows 8.3 short paths."""
    checked = _require_nonblank_path(value, label)
    try:
        _root(checked)
        return diag_mod._directory(checked)
    except (ValueError, OSError) as exc:
        raise SnapshotInspectorError(f"無法存取目錄 {label}：{value}（{exc}）") from exc


def _build_snapshot_entry(verified_desc: dict, live_vid: str | None) -> dict:
    body = verified_desc["Snapshot"]
    files = body["Files"]
    tree_info = files[store.TREE_NAME]
    class_info = files[store.CLASS_NAME]
    vid = body["VersionId"]
    source = body["Source"]
    matches_live = bool(live_vid and vid == live_vid)
    labels = ["已提交快照" if source == "COMMITTED_JOURNAL_PAIR" else "未初始化相容快照"]
    if matches_live:
        labels.append("吻合現行雙表")
    snap_dir = verified_desc["SnapshotDirectory"]
    return {
        "Name": Path(snap_dir).name,
        "SnapshotDirectory": snap_dir,
        "SnapshotId": verified_desc["SnapshotId"],
        "VersionId": vid,
        "Source": source,
        "Generation": body["Generation"],
        "CommittedStateId": body["CommittedStateId"],
        "BackupOwnerMarkerId": body["BackupOwnerMarkerId"],
        "BaselineDirectory": body["BaselineDirectory"],
        "BackupPath": body["BackupPath"],
        "TreeBytes": tree_info["Bytes"],
        "TreeSha256": tree_info["Sha256"],
        "ClassBytes": class_info["Bytes"],
        "ClassSha256": class_info["Sha256"],
        "MatchesLiveBaseline": matches_live,
        "RoleLabel": "／".join(labels),
        "Verified": True,
    }


def _has_snapshot_marker(directory: Path) -> bool:
    return any(os.path.lexists(directory / name) for name in _SNAPSHOT_MARKERS)


def _should_inspect_as_single(target: Path, mode: str) -> bool:
    if mode not in _INSPECT_MODES:
        raise SnapshotInspectorError(f"不支援的檢驗模式：{mode}")
    if mode == "single":
        return True
    if mode == "export_root":
        return False
    if _has_snapshot_marker(target):
        return True
    if target.name.casefold().startswith("snapshot-"):
        count = 0
        try:
            with os.scandir(target) as it:
                for entry in it:
                    count += 1
                    if count > MAX_SCAN_ENTRIES:
                        raise SnapshotInspectorError(
                            f"目錄項目數量超過上限（{MAX_SCAN_ENTRIES}）：{target}"
                        )
                    entry_path = Path(entry.path)
                    try:
                        info = entry_path.lstat()
                    except OSError:
                        continue
                    if (stat.S_ISDIR(info.st_mode)
                            and not stat.S_ISLNK(info.st_mode)
                            and not (getattr(info, "st_file_attributes", 0) & 0x400)):
                        cf = entry.name.casefold()
                        if (cf.startswith("snapshot-")
                                or cf.startswith(".atei-snap-stage-")
                                or _has_snapshot_marker(entry_path)):
                            return False
        except SnapshotInspectorError:
            raise
        except OSError as exc:
            raise SnapshotInspectorError(f"無法掃描目錄：{target}（{exc}）") from exc
        return True
    return False


def inspect_snapshots_readonly(
    target_dir: Path | str,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
    mode: str = "auto",
) -> dict:
    """Strictly read-only verifier for a single frozen snapshot or an export root."""
    if mode not in _INSPECT_MODES:
        raise SnapshotInspectorError(f"不支援的檢驗模式：{mode}")
    target = _validate_plain_dir(target_dir, "target_dir")
    base_dir = _validate_plain_dir(baseline_dir, "baseline_dir")
    single_mode = _should_inspect_as_single(target, mode)
    live_pair = bi._inspect_live_pair_safe(base_dir)
    live_vid = live_pair["VersionId"] if isinstance(live_pair, dict) else None

    verified: list[dict] = []
    issues: list[dict] = []
    unrecognized: list[str] = []

    if single_mode:
        scope = "SINGLE_SNAPSHOT"
        try:
            desc, _ = snap_ex.verify_frozen_snapshot(target)
        except (snap_ex.SnapshotExchangeError, ValueError, OSError) as exc:
            issues.append({
                "Kind": "SNAPSHOT_VERIFICATION_FAILED",
                "Name": target.name,
                "Path": str(target),
                "ErrorType": type(exc).__name__,
                "Message": str(exc),
            })
            overall = "ISSUES_DETECTED"
        else:
            verified.append(_build_snapshot_entry(desc, live_vid))
            overall = "SNAPSHOT_VERIFIED_OK"
    else:
        scope = "EXPORT_ROOT"
        raw_entries = []
        try:
            with os.scandir(target) as it:
                for entry in it:
                    raw_entries.append(entry)
                    if len(raw_entries) > MAX_SCAN_ENTRIES:
                        raise SnapshotInspectorError(
                            f"目錄項目數量超過上限（{MAX_SCAN_ENTRIES}）：{target}"
                        )
        except SnapshotInspectorError:
            raise
        except OSError as exc:
            raise SnapshotInspectorError(f"無法掃描匯出目錄：{target}（{exc}）") from exc

        raw_entries.sort(key=lambda e: e.name)
        by_casefold: dict[str, list] = defaultdict(list)
        for entry in raw_entries:
            by_casefold[entry.name.casefold()].append(entry)

        collided_names: set[str] = set()
        for group in by_casefold.values():
            if len(group) > 1:
                names = sorted(e.name for e in group)
                collided_names.update(names)
                issues.append({
                    "Kind": "CASE_COLLISION",
                    "Name": ", ".join(names),
                    "Path": str(target),
                    "ErrorType": "CaseCollision",
                    "Message": f"偵測到僅大小寫不同的重複名稱：{', '.join(names)}",
                })

        for entry in raw_entries:
            if entry.name in collided_names:
                continue
            entry_path = Path(entry.path)
            try:
                info = entry_path.lstat()
            except OSError as exc:
                issues.append({
                    "Kind": "UNSAFE_SNAPSHOT_ENTRY",
                    "Name": entry.name,
                    "Path": str(entry_path),
                    "ErrorType": type(exc).__name__,
                    "Message": str(exc),
                })
                continue

            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                issues.append({
                    "Kind": "UNSAFE_SNAPSHOT_ENTRY",
                    "Name": entry.name,
                    "Path": str(entry_path),
                    "ErrorType": "UnsafeEntry",
                    "Message": "不允許符號連結或重解析點。",
                })
                continue

            cf = entry.name.casefold()
            if stat.S_ISDIR(info.st_mode):
                if cf.startswith(".atei-snap-stage-"):
                    issues.append({
                        "Kind": "LEFTOVER_STAGING_DIRECTORY",
                        "Name": entry.name,
                        "Path": str(entry_path),
                        "ErrorType": "LeftoverStaging",
                        "Message": "偵測到殘留的快照匯出暫存目錄，疑似先前匯出未完成。",
                    })
                elif _has_snapshot_marker(entry_path) or cf.startswith("snapshot-"):
                    try:
                        desc, _ = snap_ex.verify_frozen_snapshot(entry_path)
                    except (snap_ex.SnapshotExchangeError, ValueError, OSError) as exc:
                        issues.append({
                            "Kind": "SNAPSHOT_VERIFICATION_FAILED",
                            "Name": entry.name,
                            "Path": str(entry_path),
                            "ErrorType": type(exc).__name__,
                            "Message": str(exc),
                        })
                    else:
                        verified.append(_build_snapshot_entry(desc, live_vid))
                else:
                    unrecognized.append(entry.name)
            else:
                if cf.startswith("snapshot-") or cf == snap_ex.SNAPSHOT_MANIFEST_NAME:
                    issues.append({
                        "Kind": "UNSAFE_SNAPSHOT_ENTRY",
                        "Name": entry.name,
                        "Path": str(entry_path),
                        "ErrorType": "UnexpectedFileType",
                        "Message": "保留命名項目必須為一般快照目錄。",
                    })
                else:
                    unrecognized.append(entry.name)

        verified.sort(
            key=lambda e: (
                0 if e["MatchesLiveBaseline"] else 1,
                0 if isinstance(e["Generation"], int) else 1,
                -e["Generation"] if isinstance(e["Generation"], int) else 0,
                e["SnapshotId"],
                e["Name"],
            )
        )
        if issues:
            overall = "ISSUES_DETECTED"
        elif verified:
            overall = "EXPORT_ROOT_VERIFIED_OK"
        else:
            overall = "EMPTY_EXPORT_ROOT"

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_SNAPSHOT_INSPECTOR",
        "InspectionScope": scope,
        "OverallStatus": overall,
        "TargetDirectory": str(target),
        "BaselineDirectory": str(base_dir),
        "LivePair": live_pair,
        "VerifiedCount": len(verified),
        "Snapshots": verified,
        "Issues": issues,
        "UnrecognizedEntries": unrecognized,
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def compare_frozen_snapshots(
    source_snapshot_dir: Path | str,
    *,
    target_snapshot_dir: Path | str | None = None,
    base_tree: Path | str = DEFAULT_TREE,
    base_class: Path | str = DEFAULT_CSV,
) -> dict:
    """Strictly read-only exact diff between a verified snapshot and live baseline or another snapshot."""
    src_dir = _validate_plain_dir(source_snapshot_dir, "source_snapshot_dir")
    try:
        src_desc, src_pair = snap_ex.verify_frozen_snapshot(src_dir)
    except (snap_ex.SnapshotExchangeError, ValueError, OSError) as exc:
        raise SnapshotInspectorError(f"來源快照驗證失敗：{src_dir}（{exc}）") from exc

    if target_snapshot_dir is not None:
        tgt_dir = _validate_plain_dir(target_snapshot_dir, "target_snapshot_dir")
        try:
            tgt_desc, tgt_pair = snap_ex.verify_frozen_snapshot(tgt_dir)
        except (snap_ex.SnapshotExchangeError, ValueError, OSError) as exc:
            raise SnapshotInspectorError(f"目標快照驗證失敗：{tgt_dir}（{exc}）") from exc
        target_kind = "FROZEN_SNAPSHOT"
        target_label = f"已匯出快照 {tgt_desc['SnapshotId'][:12]}"
        target_snap_id = tgt_desc["SnapshotId"]
        target_snap_dir = tgt_desc["SnapshotDirectory"]
    else:
        try:
            tgt_pair = bi._capture_live_pair_readonly(base_tree, base_class)
        except (bi.BackupInspectorError, OSError, ValueError) as exc:
            raise SnapshotInspectorError(f"無法讀取現行基準雙表：{exc}") from exc
        target_kind = "LIVE_BASELINE"
        target_label = "現行基準雙表"
        target_snap_id = None
        target_snap_dir = None

    _, _, src_tree_rows = delta._parse_csv_bytes(src_pair.tree_bytes, delta.TREE_HEADERS, "source TopicTree")
    _, _, tgt_tree_rows = delta._parse_csv_bytes(tgt_pair.tree_bytes, delta.TREE_HEADERS, "target TopicTree")
    _, _, src_class_rows = delta._parse_csv_bytes(src_pair.class_bytes, delta.HEADERS, "source ClassTable")
    _, _, tgt_class_rows = delta._parse_csv_bytes(tgt_pair.class_bytes, delta.HEADERS, "target ClassTable")

    added_edges, removed_edges = bi._row_multiset_diff(src_tree_rows, tgt_tree_rows)
    src_nodes = delta._nodes(src_tree_rows)
    tgt_nodes = delta._nodes(tgt_tree_rows)

    def to_meta_map(rows):
        return {
            row[0]: {"CT": row[1], "Explanation": row[2], "Notes": row[3]}
            for row in rows
        }

    src_meta = to_meta_map(src_class_rows)
    tgt_meta = to_meta_map(tgt_class_rows)
    added_classes = [{"ClassLabel": label, **tgt_meta[label]} for label in sorted(tgt_meta.keys() - src_meta.keys())]
    removed_classes = [{"ClassLabel": label, **src_meta[label]} for label in sorted(src_meta.keys() - tgt_meta.keys())]
    modified_classes = [
        {"ClassLabel": label, "Before": src_meta[label], "After": tgt_meta[label]}
        for label in sorted(src_meta.keys() & tgt_meta.keys())
        if src_meta[label] != tgt_meta[label]
    ]

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_SNAPSHOT_DIFF",
        "SourceSnapshotDirectory": src_desc["SnapshotDirectory"],
        "SourceSnapshotId": src_desc["SnapshotId"],
        "SourceVersionId": src_pair.version_id,
        "TargetSnapshotDirectory": target_snap_dir,
        "TargetSnapshotId": target_snap_id,
        "TargetVersionId": tgt_pair.version_id,
        "TargetKind": target_kind,
        "TargetLabel": target_label,
        "Identical": src_pair.version_id == tgt_pair.version_id,
        "TopicTreeDiff": {
            "SourceEdgeCount": len(src_tree_rows),
            "TargetEdgeCount": len(tgt_tree_rows),
            "SourceNodeCount": len(src_nodes),
            "TargetNodeCount": len(tgt_nodes),
            "AddedEdges": added_edges,
            "RemovedEdges": removed_edges,
            "NewNodes": sorted(tgt_nodes - src_nodes),
            "RemovedNodes": sorted(src_nodes - tgt_nodes),
        },
        "ClassTableDiff": {
            "SourceClassCount": len(src_class_rows),
            "TargetClassCount": len(tgt_class_rows),
            "AddedClasses": added_classes,
            "RemovedClasses": removed_classes,
            "ModifiedClasses": modified_classes,
        },
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def format_snapshot_summary_text(bundle: dict) -> str:
    """Format Traditional Chinese executive summary for a snapshot inspector bundle."""
    scope = bundle.get("InspectionScope", "UNKNOWN")
    scope_label = {
        "SINGLE_SNAPSHOT": "單一凍結快照驗證模式",
        "EXPORT_ROOT": "匯出根目錄掃描驗證模式",
    }.get(scope, scope)
    live = bundle.get("LivePair")
    snapshots = bundle.get("Snapshots") or []
    issues = bundle.get("Issues") or []
    unrecognized = bundle.get("UnrecognizedEntries") or []

    lines = [
        "【ATEI-004 已匯出雙表快照唯讀驗證總覽】",
        f"檢視模式：{scope_label}",
        f"整體狀態：{bundle.get('OverallStatus', 'UNKNOWN')}",
        f"檢驗目標：{bundle.get('TargetDirectory', '')}",
        f"參考基準目錄：{bundle.get('BaselineDirectory', '')}",
    ]
    if isinstance(live, dict) and live.get("VersionId"):
        lines.append(
            f"現行基準雙表 VersionId：{live['VersionId'][:16]}…"
            f"（TopicTree {bi._format_bytes(live.get('TreeBytes', 0))}、"
            f"ClassTable {bi._format_bytes(live.get('ClassBytes', 0))}）"
        )
    else:
        lines.append("現行基準雙表：無法讀取或不存在")

    matching_count = sum(1 for item in snapshots if item.get("MatchesLiveBaseline"))
    lines.extend([
        "",
        f"已通過驗證快照數：{bundle.get('VerifiedCount', len(snapshots))} 個"
        f"（吻合現行基準雙表：{matching_count} 個）",
    ])
    if issues:
        lines.append(f"⚠ 異常／驗證失敗項目：{len(issues)} 筆（請切換至「快照與異常明細」分頁檢視）")
    if unrecognized:
        lines.append(f"ℹ 未識別檔案／目錄：{len(unrecognized)} 筆（請切換至「快照與異常明細」分頁檢視）")
    if not snapshots and not issues:
        lines.append("目前目錄中尚未找到已匯出的雙表快照。")

    lines.extend([
        "",
        "安全聲明：本檢驗器完全唯讀（FilesModified=False、LockFileCreated=False、"
        "Approved=False），未建立鎖檔、未修改或刪除任何快照或基準 CSV。",
    ])
    return "\n".join(lines)


def format_snapshot_details_text(bundle: dict) -> str:
    """Format Traditional Chinese per-snapshot details, issues, and unrecognized entries."""
    snapshots = bundle.get("Snapshots") or []
    issues = bundle.get("Issues") or []
    unrecognized = bundle.get("UnrecognizedEntries") or []

    lines = ["【1. 已驗證凍結快照明細】"]
    if not snapshots:
        lines.append("目前無已驗證的凍結快照。")
    else:
        for idx, item in enumerate(snapshots, 1):
            gen = f"Generation {item['Generation']}" if isinstance(item.get("Generation"), int) else "未初始化相容"
            src_label = _SOURCE_LABELS.get(item.get("Source"), str(item.get("Source", "")))
            lines.extend([
                f"{idx}. {item['Name']}  [{item['RoleLabel']}]",
                f"   SnapshotId：{item['SnapshotId']}",
                f"   VersionId：{item['VersionId']}｜{gen}｜來源：{src_label}",
                f"   TopicTree：{bi._format_bytes(item['TreeBytes'])}（SHA256 {item['TreeSha256'][:12]}）｜"
                f"ClassTable：{bi._format_bytes(item['ClassBytes'])}（SHA256 {item['ClassSha256'][:12]}）",
            ])

    lines.extend(["", "【2. 異常／驗證失敗項目】"])
    if not issues:
        lines.append("無異常項目。")
    else:
        for idx, issue in enumerate(issues, 1):
            kind = issue.get("Kind", "UNKNOWN")
            label = _ISSUE_LABELS.get(kind, kind)
            err = f"（{issue['ErrorType']}）" if issue.get("ErrorType") else ""
            msg = f"：{issue['Message']}" if issue.get("Message") else ""
            lines.append(f"{idx}. [{label}] {issue.get('Name', '')}{err}{msg}")

    lines.extend(["", "【3. 未識別檔案／目錄】"])
    if not unrecognized:
        lines.append("無未識別項目。")
    else:
        for idx, name in enumerate(unrecognized, 1):
            lines.append(f"{idx}. {name}")
    return "\n".join(lines)


def format_snapshot_diff_text(diff_report: dict, *, max_items: int = 200) -> str:
    """Format Traditional Chinese exact diff report between a frozen snapshot and target pair."""
    if type(max_items) is not int or max_items < 1:
        max_items = 200
    tree_diff = diff_report.get("TopicTreeDiff") or {}
    cls_diff = diff_report.get("ClassTableDiff") or {}
    lines = [
        "【ATEI-004 凍結快照版本差異唯讀比對】",
        f"來源快照：{diff_report.get('SourceSnapshotId', '')}（{diff_report.get('SourceSnapshotDirectory', '')}）",
        f"來源 VersionId：{diff_report.get('SourceVersionId', '')}",
        f"目標對象：{diff_report.get('TargetLabel', '')}（{diff_report.get('TargetVersionId', '')}）",
    ]
    if diff_report.get("Identical"):
        lines.extend(["", "結果：兩者位元組完全相同（Identical=True，零差異）。"])
        return "\n".join(lines)

    added_edges = tree_diff.get("AddedEdges") or []
    removed_edges = tree_diff.get("RemovedEdges") or []
    new_nodes = tree_diff.get("NewNodes") or []
    removed_nodes = tree_diff.get("RemovedNodes") or []
    added_cls = cls_diff.get("AddedClasses") or []
    removed_cls = cls_diff.get("RemovedClasses") or []
    mod_cls = cls_diff.get("ModifiedClasses") or []

    lines.extend([
        "",
        f"TopicTree：邊 {tree_diff.get('SourceEdgeCount', 0)} → {tree_diff.get('TargetEdgeCount', 0)}"
        f"（新增 {len(added_edges)}、移除 {len(removed_edges)}）；"
        f"節點 {tree_diff.get('SourceNodeCount', 0)} → {tree_diff.get('TargetNodeCount', 0)}"
        f"（新增 {len(new_nodes)}、移除 {len(removed_nodes)}）",
        f"ClassTable：條目 {cls_diff.get('SourceClassCount', 0)} → {cls_diff.get('TargetClassCount', 0)}"
        f"（新增 {len(added_cls)}、移除 {len(removed_cls)}、異動 {len(mod_cls)}）",
    ])

    def append_section(title: str, items: list, fmt):
        if not items:
            return
        lines.extend(["", f"【{title}（共 {len(items)} 筆）】"])
        for entry in items[:max_items]:
            lines.append(fmt(entry))
        if len(items) > max_items:
            lines.append(f"…（尚餘 {len(items) - max_items} 筆未展開，完整內容請見「原始 JSON」分頁）")

    append_section("新增節點", new_nodes, lambda n: f"+ {n}")
    append_section("移除節點", removed_nodes, lambda n: f"- {n}")
    append_section("新增邊", added_edges, lambda r: f"+ {r}")
    append_section("移除邊", removed_edges, lambda r: f"- {r}")
    append_section("新增 ClassTable 條目", added_cls, lambda c: f"+ {c['ClassLabel']}（CT={c['CT']}）")
    append_section("移除 ClassTable 條目", removed_cls, lambda c: f"- {c['ClassLabel']}（CT={c['CT']}）")
    append_section(
        "異動 ClassTable 條目",
        mod_cls,
        lambda c: f"~ {c['ClassLabel']}：{c['Before']} → {c['After']}",
    )
    lines.extend(["", "（本比對完全唯讀，未修改任何檔案。）"])
    return "\n".join(lines)


def run_snapshot_inspect_worker(kwargs: dict, results: Queue) -> None:
    """Off-thread worker for read-only snapshot inspection (no Tk calls)."""
    try:
        bundle = inspect_snapshots_readonly(**kwargs)
        results.put(("inspect_result", bundle))
    except Exception as exc:
        results.put(("inspect_error", f"{type(exc).__name__}: {exc}"))


def run_snapshot_diff_worker(kwargs: dict, results: Queue) -> None:
    """Off-thread worker for read-only snapshot diff (no Tk calls)."""
    try:
        diff_report = compare_frozen_snapshots(**kwargs)
        results.put(("diff_result", diff_report))
    except Exception as exc:
        results.put(("diff_error", f"{type(exc).__name__}: {exc}"))


def open_snapshot_inspector_window(
    parent,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
    initial_target_dir: Path | str | None = None,
):
    """Open HiDPI strictly read-only frozen snapshot verifier & diff inspector window."""
    import tkinter as tk
    from tkinter import filedialog, ttk

    win = tk.Toplevel(parent)
    win.title("ATEI-004 已匯出雙表快照唯讀檢驗與比對")
    scale = get_dpi_scale(win)
    apply_scaled_window_bounds(win, 1120, 760, 860, 560, scale)

    base_tree_path = Path(baseline_dir) / store.TREE_NAME
    base_class_path = Path(baseline_dir) / store.CLASS_NAME
    results: Queue = Queue()
    state = {
        "busy": False,
        "target_dir": None,
        "last_bundle": None,
        "last_diff": None,
    }
    target_var = tk.StringVar(master=win, value="尚未選擇快照目錄或匯出根目錄（唯讀檢驗）")
    status_var = tk.StringVar(master=win, value="請點選「選擇快照／匯出目錄…」以開始唯讀完整性驗證。")
    copy_callbacks: dict[str, object] = {}

    frame = ttk.Frame(win, padding=scaled_px(12, scale))
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(4, weight=1)

    header = ttk.Frame(frame)
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(0, weight=1)
    ttk.Label(header, textvariable=target_var).grid(row=0, column=0, sticky="w")
    pick_btn = ttk.Button(header, text="選擇快照／匯出目錄…")
    pick_btn.grid(row=0, column=1, padx=(scaled_px(6, scale), 0))
    refresh_btn = ttk.Button(header, text="重新驗證（唯讀）", state="disabled")
    refresh_btn.grid(row=0, column=2, padx=(scaled_px(6, scale), 0))

    tv_wrap = ttk.LabelFrame(
        frame, text="已驗證凍結快照（選取 1 筆可比對現行基準；Ctrl/Shift 選取 2 筆可互相比較）",
        padding=scaled_px(6, scale),
    )
    tv_wrap.grid(row=1, column=0, sticky="ew", pady=(scaled_px(8, scale), 0))
    tv_wrap.columnconfigure(0, weight=1)

    cols = ("role", "generation", "snapshot_id", "version_id", "source", "folder")
    tv = ttk.Treeview(tv_wrap, columns=cols, show="headings", height=7, selectmode="extended")
    headings = (
        ("role", "角色狀態", 160),
        ("generation", "世代", 70),
        ("snapshot_id", "SnapshotId", 150),
        ("version_id", "VersionId", 150),
        ("source", "來源類型", 130),
        ("folder", "快照資料夾", 260),
    )
    for col, title, width in headings:
        tv.heading(col, text=title)
        tv.column(col, width=scaled_px(width, scale), anchor="w")
    tv.grid(row=0, column=0, sticky="ew")
    tv_y = ttk.Scrollbar(tv_wrap, orient="vertical", command=tv.yview)
    tv_y.grid(row=0, column=1, sticky="ns")
    tv_x = ttk.Scrollbar(tv_wrap, orient="horizontal", command=tv.xview)
    tv_x.grid(row=1, column=0, sticky="ew")
    tv.configure(yscrollcommand=tv_y.set, xscrollcommand=tv_x.set)

    actions = ttk.Frame(frame)
    actions.grid(row=2, column=0, sticky="ew", pady=(scaled_px(8, scale), scaled_px(4, scale)))
    diff_live_btn = ttk.Button(actions, text="與現行基準比對差異（唯讀）", state="disabled")
    diff_live_btn.pack(side="left")
    diff_pair_btn = ttk.Button(actions, text="比對所選兩快照（唯讀）", state="disabled")
    diff_pair_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    copy_btn = ttk.Button(actions, text="複製目前分頁")
    copy_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    progress = ttk.Progressbar(actions, mode="indeterminate", length=scaled_px(130, scale))
    progress.pack(side="left", padx=(scaled_px(8, scale), 0))

    ttk.Label(
        frame, textvariable=status_var, wraplength=scaled_px(1040, scale),
    ).grid(row=3, column=0, sticky="w", pady=(0, scaled_px(6, scale)))

    notebook = ttk.Notebook(frame)
    notebook.grid(row=4, column=0, sticky="nsew")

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

    summary_pane, summary_txt = make_tab("快照驗證總覽")
    _, detail_txt = make_tab("快照與異常明細")
    diff_pane, diff_txt = make_tab("版本差異比對")
    _, json_txt = make_tab("原始 JSON", monospace=True)

    def set_text(widget, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def update_action_buttons(_event=None) -> None:
        sel = tv.selection()
        if state["busy"]:
            refresh_btn.configure(state="disabled")
            diff_live_btn.configure(state="disabled")
            diff_pair_btn.configure(state="disabled")
            return
        refresh_btn.configure(state="normal" if state["target_dir"] else "disabled")
        if not state["last_bundle"]:
            diff_live_btn.configure(state="disabled")
            diff_pair_btn.configure(state="disabled")
            return
        diff_live_btn.configure(state="normal" if len(sel) == 1 else "disabled")
        diff_pair_btn.configure(state="normal" if len(sel) == 2 else "disabled")

    def set_busy(busy: bool) -> None:
        state["busy"] = busy
        for b in (pick_btn, copy_btn):
            b.configure(state="disabled" if busy else "normal")
        update_action_buttons()
        if busy:
            progress.start(15)
        else:
            progress.stop()

    def populate_treeview(snapshots: list[dict]) -> None:
        for item_id in tv.get_children():
            tv.delete(item_id)
        for item in snapshots:
            gen_text = str(item["Generation"]) if isinstance(item.get("Generation"), int) else "相容"
            src_label = _SOURCE_LABELS.get(item.get("Source"), str(item.get("Source", "")))
            tv.insert(
                "", "end", iid=item["SnapshotDirectory"],
                values=(
                    item["RoleLabel"],
                    gen_text,
                    item["SnapshotId"][:12] + "…",
                    item["VersionId"][:12] + "…",
                    src_label,
                    item["Name"],
                ),
            )
        update_action_buttons()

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
            if kind == "inspect_result":
                state["last_bundle"] = value
                state["last_diff"] = None
                set_text(summary_txt, format_snapshot_summary_text(value))
                set_text(detail_txt, format_snapshot_details_text(value))
                set_text(diff_txt, "")
                set_text(json_txt, json.dumps(value, ensure_ascii=False, indent=2))
                populate_treeview(value.get("Snapshots") or [])
                notebook.select(summary_pane)
                target_var.set(f"檢驗目標（唯讀）：{value['TargetDirectory']}")
                status_var.set(
                    f"唯讀快照驗證完成：{value['OverallStatus']}｜"
                    f"已驗證 {value['VerifiedCount']} 個｜異常 {len(value['Issues'])} 筆（未建立鎖檔或修改檔案）。"
                )
            elif kind == "diff_result":
                state["last_diff"] = value
                set_text(diff_txt, format_snapshot_diff_text(value))
                set_text(json_txt, json.dumps(value, ensure_ascii=False, indent=2))
                notebook.select(diff_pane)
                status_var.set(
                    "快照差異比對完成：兩者完全相同。"
                    if value["Identical"]
                    else f"快照差異比對完成：{value['SourceSnapshotId'][:12]} vs {value['TargetLabel']}（唯讀）。"
                )
            elif kind == "diff_error":
                state["last_diff"] = None
                set_text(diff_txt, str(value))
                notebook.select(diff_pane)
                status_var.set("唯讀快照差異比對失敗，請檢視「版本差異比對」分頁。")
            else:
                state["last_bundle"] = None
                state["last_diff"] = None
                populate_treeview([])
                set_text(summary_txt, str(value))
                set_text(detail_txt, "")
                set_text(diff_txt, "")
                set_text(json_txt, "")
                notebook.select(summary_pane)
                status_var.set("唯讀快照檢驗失敗，已清除先前結果，請檢視總覽訊息。")
        finally:
            if win.winfo_exists():
                set_busy(False)

    def start_inspect(directory: str) -> None:
        if state["busy"]:
            return
        state["target_dir"] = directory
        set_busy(True)
        status_var.set("正在執行唯讀快照完整性驗證（未建立鎖檔或修改任何檔案）…")
        kwargs = {
            "target_dir": directory,
            "baseline_dir": baseline_dir,
        }
        threading.Thread(
            target=run_snapshot_inspect_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def pick_target_dir() -> None:
        if state["busy"]:
            return
        chosen = filedialog.askdirectory(
            parent=win,
            title="選擇單一已匯出快照目錄或匯出根目錄（唯讀檢驗）",
            initialdir=state["target_dir"] or None,
            mustexist=True,
        )
        if not win.winfo_exists():
            return
        if chosen:
            start_inspect(chosen)

    def diff_with_live() -> None:
        if state["busy"]:
            return
        sel = tv.selection()
        if len(sel) != 1:
            return
        set_busy(True)
        status_var.set("正在比對所選凍結快照與現行基準雙表（唯讀）…")
        kwargs = {
            "source_snapshot_dir": sel[0],
            "target_snapshot_dir": None,
            "base_tree": base_tree_path,
            "base_class": base_class_path,
        }
        threading.Thread(
            target=run_snapshot_diff_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def diff_two_snapshots() -> None:
        if state["busy"]:
            return
        sel = tv.selection()
        if len(sel) != 2:
            return
        set_busy(True)
        status_var.set("正在比對所選兩份凍結快照差異（唯讀）…")
        kwargs = {
            "source_snapshot_dir": sel[0],
            "target_snapshot_dir": sel[1],
            "base_tree": base_tree_path,
            "base_class": base_class_path,
        }
        threading.Thread(
            target=run_snapshot_diff_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def copy_current_tab() -> None:
        if state["busy"]:
            return
        cb = copy_callbacks.get(str(notebook.select()))
        if cb is not None:
            cb()
            status_var.set("已複製目前分頁全文至剪貼簿。")

    tv.bind("<<TreeviewSelect>>", update_action_buttons)
    pick_btn.configure(command=pick_target_dir)
    refresh_btn.configure(command=lambda: start_inspect(state["target_dir"]) if state["target_dir"] else None)
    diff_live_btn.configure(command=diff_with_live)
    diff_pair_btn.configure(command=diff_two_snapshots)
    copy_btn.configure(command=copy_current_tab)

    if initial_target_dir is not None and Path(initial_target_dir).is_dir():
        start_inspect(str(initial_target_dir))
    else:
        set_text(
            summary_txt,
            "【ATEI-004 已匯出雙表快照唯讀檢驗與比對】\n\n"
            "請點選右上角「選擇快照／匯出目錄…」，可選擇：\n"
            "1. 單一凍結快照目錄（包含 snapshot-manifest.json）\n"
            "2. 隔離匯出根目錄（批次掃描所有 snapshot-* 目錄並偵測殘留暫存或異常項目）\n\n"
            "安全聲明：本工具 100% 唯讀，不會建立鎖檔、不會修改或刪除任何快照與基準 CSV。",
        )
    return win


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_TREE.parent)
    parser.add_argument("--diff-live", action="store_true")
    parser.add_argument("--against-snapshot", type=Path)
    parser.add_argument(
        "--mode", choices=_INSPECT_MODES, default="auto",
        help="Inspection mode: auto (default), single snapshot, or export_root.",
    )
    parser.add_argument(
        "--summary", action="store_true",
        help="Print human-readable Traditional Chinese output instead of JSON.",
    )
    args = parser.parse_args(argv)
    if args.diff_live and args.against_snapshot is not None:
        parser.error("--diff-live and --against-snapshot are mutually exclusive")
    if args.mode == "export_root" and (args.diff_live or args.against_snapshot is not None):
        parser.error("--mode export_root cannot be combined with --diff-live or --against-snapshot")
    try:
        if args.diff_live or args.against_snapshot is not None:
            diff_report = compare_frozen_snapshots(
                args.target,
                target_snapshot_dir=args.against_snapshot,
                base_tree=Path(args.baseline_dir) / store.TREE_NAME,
                base_class=Path(args.baseline_dir) / store.CLASS_NAME,
            )
            if args.summary:
                bi._safe_write(sys.stdout, format_snapshot_diff_text(diff_report) + "\n")
            else:
                print(json.dumps(diff_report, ensure_ascii=True, indent=2))
            return 0
        bundle = inspect_snapshots_readonly(
            args.target,
            baseline_dir=args.baseline_dir,
            mode=args.mode,
        )
    except (OSError, SnapshotInspectorError) as exc:
        bi._safe_write(sys.stderr, f"ERROR: {exc}\n")
        parser.exit(2)
    if args.summary:
        bi._safe_write(sys.stdout, format_snapshot_summary_text(bundle) + "\n")
        bi._safe_write(sys.stdout, "\n" + "=" * 60 + "\n\n")
        bi._safe_write(sys.stdout, format_snapshot_details_text(bundle) + "\n")
    else:
        print(json.dumps(bundle, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
