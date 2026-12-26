"""ATEI-003 backup inventory, retention & pair version diff inspector.

Provides CLI and GUI front ends over existing read-only APIs:
- `transaction_diagnostics.diagnose_baseline_state` (baseline-linked, locked read)
- `paired_backup_inventory.inspect_backup_inventory` (bounded backup root scan)
- `paired_version_store.load_pair_version` (cryptographically verified pair loader)

Safety guarantees:
- `inspect_backups_readonly`, `compare_backup_versions`, and the CLI are 100%
  strictly read-only: zero writes, zero lock-file creation, zero journal/backup/CSV
  mutations, and zero deletion capability (`PruningAllowed=False`, `FilesDeleted=False`,
  `FilesModified=False`, `Approved=False`).
- Never reads `.atei-pair-state.json` or `.atei-backup-retention.json` outside the writer
  lock; baseline-linked inspection always delegates to `diagnose_baseline_state`.
- The GUI (`open_backup_inspector_window`) additionally exposes human-confirmed
  retention management actions delegated exclusively to `backup_retention_service`
  (two-phase read-only preflight -> explicit checkbox modal -> locked re-verification).
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Empty, Queue
import stat
import sys
import threading

from taxonomy_review import backup_retention_service as ret_svc
from taxonomy_review import paired_backup_inventory as inv
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import transaction_diagnostics as diag_mod
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _root
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_readonly_copyable_text,
    get_dpi_scale,
    scaled_px,
)


class BackupInspectorError(ValueError):
    """Raised when read-only backup inspection or version diff cannot proceed."""


_ISSUE_LABELS = {
    "CASE_COLLISION": "檔名大小寫碰撞",
    "UNSAFE_BACKUP_ENTRY": "不安全備份項目（符號連結／硬連結／非一般檔）",
    "BACKUP_EXCEEDS_FILE_BUDGET": "超過備份檔案大小上限",
    "BACKUP_VERIFICATION_FAILED": "備份完整性驗證失敗",
}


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


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _read_regular_csv_bytes(path: Path, label: str) -> bytes:
    """Read a baseline CSV safely: no symlinks/reparse points, bounded by MAX_CSV_BYTES."""
    target = Path(path)
    try:
        info = target.lstat()
    except OSError as exc:
        raise BackupInspectorError(f"無法存取基準 {label}：{target}（{exc}）") from exc
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise BackupInspectorError(f"基準 {label} 必須為一般檔案（不可為符號連結或重解析點）：{target}")
    try:
        with target.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise BackupInspectorError(f"讀取期間基準 {label} 發生變更：{target}")
            raw = handle.read(delta.MAX_CSV_BYTES + 1)
    except BackupInspectorError:
        raise
    except OSError as exc:
        raise BackupInspectorError(f"無法讀取基準 {label}：{target}（{exc}）") from exc
    if len(raw) > delta.MAX_CSV_BYTES:
        raise BackupInspectorError(
            f"基準 {label} 檔案超過大小上限（{delta.MAX_CSV_BYTES} bytes）：{target}"
        )
    return raw


def _capture_live_pair_readonly(
    base_tree: Path | str,
    base_class: Path | str,
) -> store.PairVersion:
    """Capture a consistent live baseline pair under existing no-create writer lock(s)."""
    raw_tree = Path(_require_nonblank_path(base_tree, "base_tree"))
    raw_class = Path(_require_nonblank_path(base_class, "base_class"))
    try:
        tree_dir = _root(raw_tree.parent)
        class_dir = _root(raw_class.parent)
    except (ValueError, OSError) as exc:
        raise BackupInspectorError(f"基準表所在目錄無效：{exc}") from exc
    tree_path = tree_dir / raw_tree.name
    class_path = class_dir / raw_class.name

    lock_dirs = [tree_dir] if class_dir == tree_dir else [tree_dir, class_dir]
    unlocked_dirs: list[Path] = []
    with ExitStack() as stack:
        for lock_dir in lock_dirs:
            if os.path.lexists(lock_dir / diag_mod.LOCK_NAME):
                try:
                    stack.enter_context(diag_mod._existing_writer_lock(lock_dir, timeout=0.0))
                except diag_mod.PairLockBusy as exc:
                    raise BackupInspectorError(
                        "目前有另一個 ATEI 寫入／復原交易正在持有基準目錄鎖，"
                        "已拒絕讀取可能不一致的現行雙表；請稍後再試。"
                    ) from exc
                except (FileNotFoundError, diag_mod.PairLockError, OSError) as exc:
                    raise BackupInspectorError(
                        f"基準目錄寫入鎖異常，無法安全讀取現行雙表：{exc}"
                    ) from exc
            else:
                if any(
                    os.path.lexists(lock_dir / name)
                    for name in diag_mod.SIDECARS
                    if name != diag_mod.LOCK_NAME
                ):
                    raise BackupInspectorError(
                        "基準目錄存在交易狀態檔但缺少寫入鎖檔，已拒絕讀取現行雙表。"
                    )
                unlocked_dirs.append(lock_dir)

        first = (
            _read_regular_csv_bytes(tree_path, "TopicTree"),
            _read_regular_csv_bytes(class_path, "ClassTable"),
        )
        pair = store.make_pair_version(*first)
        second = (
            _read_regular_csv_bytes(tree_path, "TopicTree"),
            _read_regular_csv_bytes(class_path, "ClassTable"),
        )
        if first != second:
            raise BackupInspectorError(
                "讀取期間現行基準雙表發生變更，已拒絕產出可能混合世代的比對結果。"
            )
        for lock_dir in unlocked_dirs:
            if any(os.path.lexists(lock_dir / name) for name in diag_mod.SIDECARS):
                raise BackupInspectorError(
                    "讀取期間基準目錄建立寫入鎖或交易狀態檔，已拒絕產出可能不一致的結果；請重新比對。"
                )
        return pair


def _inspect_live_pair_safe(baseline_dir: Path) -> dict | None:
    """Best-effort locked & bounded read of live baseline pair for comparison tagging."""
    try:
        base_dir = Path(baseline_dir)
        pair = _capture_live_pair_readonly(
            base_dir / store.TREE_NAME,
            base_dir / store.CLASS_NAME,
        )
    except (BackupInspectorError, OSError, ValueError):
        return None
    return {
        "VersionId": pair.version_id,
        "TreeSha256": pair.tree_sha256,
        "ClassSha256": pair.class_sha256,
        "TreeBytes": len(pair.tree_bytes),
        "ClassBytes": len(pair.class_bytes),
    }


def _require_nonblank_path(value, label: str) -> Path | str:
    if isinstance(value, str):
        if not value.strip():
            raise BackupInspectorError(f"{label} 不可為空白字串。")
        return value
    if isinstance(value, os.PathLike):
        raw = os.fspath(value)
        if not raw or (isinstance(raw, str) and not raw.strip()):
            raise BackupInspectorError(f"{label} 不可為空白路徑。")
        return value
    raise BackupInspectorError(f"{label} 必須為有效路徑。")


def _normalized_scan_roots(archive_root: Path | str, training_scan_roots=None) -> tuple[Path, ...]:
    arch = _root(_require_nonblank_path(archive_root, "archive_root"))
    roots = [arch]
    if training_scan_roots is not None:
        if isinstance(training_scan_roots, (str, bytes, os.PathLike)):
            raise BackupInspectorError(
                "training_scan_roots 必須為路徑序列，不可直接傳入單一字串或路徑物件。"
            )
        for item in training_scan_roots:
            if item is None:
                continue
            resolved = _root(_require_nonblank_path(item, "training_scan_roots 項目"))
            if resolved not in roots:
                roots.append(resolved)
    return tuple(roots)


def _validate_retain(retain: int | None) -> None:
    if retain is not None and (type(retain) is not int or not 1 <= retain <= 512):
        raise BackupInspectorError("retain 必須為介於 1 與 512 之間的整數。")


def _validate_version_id(version_id: str, label: str) -> str:
    if not isinstance(version_id, str) or not store.VERSION.fullmatch(version_id):
        raise BackupInspectorError(f"{label} 必須為 64 位元小寫十六進位 VersionId。")
    return version_id


def _build_role_label(flags: dict) -> str:
    labels = []
    if flags["IsCurrentCommitted"]:
        labels.append("目前提交世代")
    if flags["MatchesLiveBaseline"]:
        labels.append("吻合現行雙表")
    if flags["IsPinned"]:
        labels.append("已釘選")
    if flags["ExplicitlyProtected"] and not (flags["IsCurrentCommitted"] or flags["IsPinned"]):
        labels.append("保留保護")
    if flags["IsPruneCandidate"]:
        labels.append("可評估裁剪")
    if flags["IsUntracked"]:
        labels.append("未列管歷史")
    return "／".join(labels) if labels else "一般已驗證備份"


def _annotate_versions(
    verified: list[dict],
    *,
    current_committed_id: str | None = None,
    live_version_id: str | None = None,
    pinned_ids: set[str] | None = None,
    prune_ids: set[str] | None = None,
    untracked_ids: set[str] | None = None,
) -> list[dict]:
    pinned = pinned_ids or set()
    prune = prune_ids or set()
    untracked = untracked_ids or set()
    enriched = []
    for item in verified:
        vid = item["VersionId"]
        manifest = item.get("Manifest") or {}
        files = manifest.get("Files") or {}
        tree_info = files.get(store.TREE_NAME) or {}
        class_info = files.get(store.CLASS_NAME) or {}
        flags = {
            "IsCurrentCommitted": bool(current_committed_id and vid == current_committed_id),
            "MatchesLiveBaseline": bool(live_version_id and vid == live_version_id),
            "IsPinned": vid in pinned,
            "ExplicitlyProtected": bool(item.get("ExplicitlyProtected")),
            "IsPruneCandidate": vid in prune,
            "IsUntracked": vid in untracked,
        }
        enriched.append({
            "Name": item["Name"],
            "VersionId": vid,
            "Bytes": item["Bytes"],
            "TreeBytes": tree_info.get("Bytes", 0),
            "TreeSha256": tree_info.get("Sha256", ""),
            "ClassBytes": class_info.get("Bytes", 0),
            "ClassSha256": class_info.get("Sha256", ""),
            **flags,
            "RoleLabel": _build_role_label(flags),
        })

    def sort_key(entry: dict):
        return (
            0 if entry["IsCurrentCommitted"] else 1,
            0 if entry["MatchesLiveBaseline"] else 1,
            0 if entry["IsPinned"] else 1,
            0 if entry["ExplicitlyProtected"] else 1,
            0 if entry["IsPruneCandidate"] else 1,
            entry["VersionId"],
        )

    enriched.sort(key=sort_key)
    return enriched


def inspect_backups_readonly(
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
    backup_root: Path | str | None = None,
    archive_root: Path | str = DEFAULT_ARCHIVE_ROOT,
    training_scan_roots=None,
    retain: int | None = None,
) -> dict:
    """Strictly read-only backup inventory & retention status report.

    In baseline-linked mode, `diagnose_baseline_state` runs under the existing
    writer lock and a follow-up read-only `inspect_backup_inventory` call enriches
    package metadata; if a writer commits concurrently between the two reads,
    `Versions`/`Inventory` may reflect a slightly newer non-atomic snapshot.
    """
    _validate_retain(retain)
    try:
        base_dir = _root(_require_nonblank_path(baseline_dir, "baseline_dir"))
    except BackupInspectorError:
        raise
    except (ValueError, OSError) as exc:
        raise BackupInspectorError(f"無法存取基準表目錄：{baseline_dir}（{exc}）") from exc

    if backup_root is not None:
        checked_backup_root = _require_nonblank_path(backup_root, "backup_root")
        retain_target = retain if retain is not None else store.DEFAULT_RETAIN_COMPLETE_VERSIONS
        try:
            inventory = inv.inspect_backup_inventory(
                checked_backup_root, protected_version_ids=(), retain=retain_target,
            )
        except (inv.BackupInventoryError, ValueError, OSError) as exc:
            raise BackupInspectorError(f"無法盤點備份目錄：{backup_root}（{exc}）") from exc
        live_pair = _inspect_live_pair_safe(base_dir)
        live_vid = live_pair["VersionId"] if live_pair else None
        versions = _annotate_versions(
            inventory["VerifiedVersions"],
            live_version_id=live_vid,
        )
        return {
            "SchemaVersion": 1,
            "Mode": "READ_ONLY_BACKUP_INSPECTOR",
            "InspectionScope": "STANDALONE_BACKUP_ROOT",
            "OverallStatus": "ISSUES_DETECTED" if inventory["Issues"] else "STANDALONE_INVENTORY_OK",
            "BaselineDirectory": str(base_dir),
            "BackupRoot": inventory["BackupRoot"],
            "LivePair": live_pair,
            "Diagnostics": None,
            "Inventory": inventory,
            "InventoryError": None,
            "Versions": versions,
            "UnrecognizedEntries": list(inventory["UnrecognizedEntries"]),
            "RetentionSummary": None,
            "PruneAdvisory": None,
            "PruningAllowed": False,
            "FilesDeleted": False,
            "FilesModified": False,
            "Approved": False,
        }

    # Baseline-linked mode: always delegate locked reads to diagnose_baseline_state.
    try:
        scan_roots = _normalized_scan_roots(archive_root, training_scan_roots)
        arch = scan_roots[0]
    except BackupInspectorError:
        raise
    except (ValueError, OSError) as exc:
        raise BackupInspectorError(f"無效的歸檔或訓練掃描根目錄：{exc}") from exc
    try:
        diag = diag_mod.diagnose_baseline_state(
            base_dir,
            training_scan_roots=scan_roots,
            archive_root=arch,
            timeout=0.0,
        )
    except (ValueError, OSError) as exc:
        raise BackupInspectorError(f"無法執行基準目錄唯讀診斷：{exc}") from exc

    live_pair = diag.get("LivePair") or _inspect_live_pair_safe(base_dir)
    live_vid = live_pair["VersionId"] if isinstance(live_pair, dict) else None
    pair_j = diag.get("PairJournal") or {}
    owner = diag.get("BackupOwner") or {}
    owner_verified = bool(owner.get("Verified"))
    ret = diag.get("BackupRetention")
    advisory = diag.get("PruneAdvisory")
    bound_root = pair_j.get("BackupRoot") or owner.get("BackupRoot")

    inventory = None
    inventory_error = None
    versions: list[dict] = []
    unrecognized: list[str] = []
    if bound_root:
        if not owner_verified:
            inventory_error = "備份擁有權驗證失敗（BackupOwner.Verified=False），已拒絕掃描未驗證目錄。"
        else:
            protected_ids = tuple((diag.get("BackupInventory") or {}).get("ProtectedVersionIds") or ())
            retain_target = (
                retain
                if retain is not None
                else ((ret or {}).get("RetainCompleteVersions") or store.DEFAULT_RETAIN_COMPLETE_VERSIONS)
            )
            try:
                inventory = inv.inspect_backup_inventory(
                    bound_root,
                    protected_version_ids=protected_ids,
                    retain=retain_target,
                )
            except (inv.BackupInventoryError, ValueError, OSError) as exc:
                inventory_error = f"{type(exc).__name__}: {exc}"
            else:
                unrecognized = [
                    name for name in inventory["UnrecognizedEntries"]
                    if name != journal.BACKUP_OWNER_NAME
                ]
                versions = _annotate_versions(
                    inventory["VerifiedVersions"],
                    current_committed_id=pair_j.get("CommittedVersionId"),
                    live_version_id=live_vid,
                    pinned_ids=set((ret or {}).get("PinnedVersionIds") or ()),
                    prune_ids=set((advisory or {}).get("VersionsToPrune") or ()),
                    untracked_ids=set((advisory or {}).get("UntrackedVerifiedVersions") or ()),
                )

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_BACKUP_INSPECTOR",
        "InspectionScope": "BASELINE_LINKED",
        "OverallStatus": diag["OverallStatus"],
        "BaselineDirectory": str(base_dir),
        "BackupRoot": bound_root,
        "LivePair": live_pair,
        "Diagnostics": diag,
        "Inventory": inventory,
        "InventoryError": inventory_error,
        "Versions": versions,
        "UnrecognizedEntries": unrecognized,
        "RetentionSummary": ret,
        "PruneAdvisory": advisory,
        "PruningAllowed": False,
        "FilesDeleted": False,
        "FilesModified": False,
        "Approved": False,
    }


def _row_multiset_diff(source_rows: list[tuple[str, ...]], target_rows: list[tuple[str, ...]]):
    """Order-preserving exact row-level diff respecting duplicate rows."""
    src_counter = Counter(source_rows)
    added = []
    for row in target_rows:
        if src_counter[row] > 0:
            src_counter[row] -= 1
        else:
            added.append(list(row))

    tgt_counter = Counter(target_rows)
    removed = []
    for row in source_rows:
        if tgt_counter[row] > 0:
            tgt_counter[row] -= 1
        else:
            removed.append(list(row))
    return added, removed


def compare_backup_versions(
    backup_root: Path | str,
    source_version_id: str,
    *,
    target_version_id: str | None = None,
    base_tree: Path | str = DEFAULT_TREE,
    base_class: Path | str = DEFAULT_CSV,
) -> dict:
    """Strictly read-only exact diff between a backup version and live baseline or another backup."""
    src_vid = _validate_version_id(source_version_id, "source_version_id")
    if target_version_id is not None:
        tgt_vid = _validate_version_id(target_version_id, "target_version_id")
    else:
        tgt_vid = None

    try:
        resolved_backup = _root(_require_nonblank_path(backup_root, "backup_root"))
        source_pair = store.load_pair_version(resolved_backup, src_vid)
    except BackupInspectorError:
        raise
    except (OSError, ValueError, RuntimeError, EOFError) as exc:
        raise BackupInspectorError(f"無法載入來源備份版本 {src_vid[:12]}：{exc}") from exc

    if tgt_vid is not None:
        try:
            target_pair = store.load_pair_version(resolved_backup, tgt_vid)
        except (OSError, ValueError, RuntimeError, EOFError) as exc:
            raise BackupInspectorError(f"無法載入目標備份版本 {tgt_vid[:12]}：{exc}") from exc
        target_kind = "BACKUP_VERSION"
        target_label = f"備份版本 {tgt_vid[:12]}"
    else:
        try:
            target_pair = _capture_live_pair_readonly(base_tree, base_class)
        except BackupInspectorError:
            raise
        except (OSError, ValueError) as exc:
            raise BackupInspectorError(f"無法讀取現行基準雙表：{exc}") from exc
        target_kind = "LIVE_BASELINE"
        target_label = "現行基準雙表"

    _, _, src_tree_rows = delta._parse_csv_bytes(source_pair.tree_bytes, delta.TREE_HEADERS, "source TopicTree")
    _, _, tgt_tree_rows = delta._parse_csv_bytes(target_pair.tree_bytes, delta.TREE_HEADERS, "target TopicTree")
    _, _, src_class_rows = delta._parse_csv_bytes(source_pair.class_bytes, delta.HEADERS, "source ClassTable")
    _, _, tgt_class_rows = delta._parse_csv_bytes(target_pair.class_bytes, delta.HEADERS, "target ClassTable")

    added_edges, removed_edges = _row_multiset_diff(src_tree_rows, tgt_tree_rows)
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
        "Mode": "READ_ONLY_PAIR_VERSION_DIFF",
        "BackupRoot": str(resolved_backup),
        "SourceVersionId": source_pair.version_id,
        "TargetVersionId": target_pair.version_id,
        "TargetKind": target_kind,
        "TargetLabel": target_label,
        "Identical": source_pair.version_id == target_pair.version_id,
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
        "Approved": False,
    }


def format_backup_summary_text(bundle: dict) -> str:
    """Format Traditional Chinese executive summary for a backup inspector bundle."""
    scope = bundle.get("InspectionScope", "UNKNOWN")
    scope_label = {
        "BASELINE_LINKED": "基準目錄連動模式（含交易診斷與保留帳本）",
        "STANDALONE_BACKUP_ROOT": "獨立備份目錄模式（僅盤點與雜湊驗證，不含交易／保留狀態）",
    }.get(scope, scope)
    live = bundle.get("LivePair")
    inv_data = bundle.get("Inventory")
    ret = bundle.get("RetentionSummary")
    advisory = bundle.get("PruneAdvisory")
    issues = (inv_data or {}).get("Issues") or []
    unrecognized = bundle.get("UnrecognizedEntries") or []

    diag = bundle.get("Diagnostics")
    lines = [
        "【ATEI-003 備份盤點與保留狀態唯讀總覽】",
        f"檢視模式：{scope_label}",
        f"整體狀態：{bundle.get('OverallStatus', 'UNKNOWN')}",
        f"基準目錄：{bundle.get('BaselineDirectory', '')}",
        f"備份目錄：{bundle.get('BackupRoot') or '（尚未初始化或未綁定）'}",
    ]
    if isinstance(live, dict) and live.get("VersionId"):
        lines.append(
            f"現行基準雙表 VersionId：{live['VersionId'][:16]}…"
            f"（TopicTree {_format_bytes(live.get('TreeBytes', 0))}、"
            f"ClassTable {_format_bytes(live.get('ClassBytes', 0))}）"
        )
    else:
        lines.append("現行基準雙表：無法讀取或不存在")

    if isinstance(diag, dict):
        owner = diag.get("BackupOwner")
        if isinstance(owner, dict) and owner.get("Verified") is False:
            lines.append("⚠ 備份擁有權驗證失敗（BackupOwner.Verified=False）")
        if diag.get("RecoveryRequired"):
            lines.append("⚠ 偵測到未完成交易（RecoveryRequired=True）")
        rec_action = diag.get("RecommendedAction")
        if rec_action:
            lines.append(f"建議處置：{rec_action}")
        errors = diag.get("Errors") or []
        if errors:
            lines.append("")
            lines.append("【診斷異常／阻擋項目】")
            for item in errors:
                if isinstance(item, dict):
                    lines.append(
                        f"- [{item.get('Stage', '?')}] {item.get('ErrorType', 'Error')}: {item.get('Message', '')}"
                    )
                else:
                    lines.append(f"- {item}")

    if bundle.get("InventoryError"):
        lines.extend(["", f"⚠ 備份目錄盤點失敗：{bundle['InventoryError']}"])
    elif isinstance(inv_data, dict):
        ledger_cap = (
            ret.get("RetainCompleteVersions")
            if isinstance(ret, dict) and ret.get("Initialized") and ret.get("Valid", True)
            else None
        )
        override_note = (
            f"；本次盤點覆寫，保留帳本上限為 {ledger_cap} 版"
            if ledger_cap is not None and inv_data["RetentionTarget"] != ledger_cap
            else ""
        )
        lines.extend([
            "",
            f"已驗證備份版本數：{inv_data['VerifiedCount']} 個"
            f"（保留目標上限：{inv_data['RetentionTarget']} 版；"
            f"超出目標：{inv_data['CountAboveTarget']} 版{override_note}）",
        ])
        missing_prot = inv_data.get("ProtectedVersionsNotVerified") or []
        if missing_prot:
            lines.append(f"⚠ 受保護版本缺失或驗證失敗：{len(missing_prot)} 個")
        if issues:
            lines.append(f"⚠ 異常備份項目：{len(issues)} 筆（請切換至「版本與異常明細」分頁檢視）")
        if unrecognized:
            lines.append(f"ℹ 未識別項目：{len(unrecognized)} 筆（請切換至「版本與異常明細」分頁檢視）")

    if isinstance(ret, dict):
        lines.append("")
        if not ret.get("Initialized"):
            lines.append("保留帳本狀態：尚未初始化")
        elif not ret.get("Valid", True):
            lines.append("保留帳本狀態：⚠ 保留帳本異常")
        else:
            sync_label = "已同步" if ret.get("SynchronizedWithCommittedGeneration") else "待同步"
            pinned = ret.get("PinnedVersionIds") or []
            lines.append(
                f"保留帳本狀態：{sync_label}｜上限 {ret.get('RetainCompleteVersions', '?')} 版｜"
                f"世代紀錄 {ret.get('HistoryLength', 0)} 筆｜已釘選 {len(pinned)} 版｜"
                f"已裁剪紀錄 {ret.get('PrunedCount', 0)} 筆"
            )
            if pinned:
                lines.append("已釘選版本：" + ", ".join(v[:12] for v in pinned))

    if isinstance(advisory, dict):
        count = advisory.get("PruneCandidateCount", 0)
        untracked = advisory.get("UntrackedVerifiedVersions") or []
        lines.append(
            f"裁剪建議（唯讀，不會刪除）：候選 {count} 版；未列管已驗證備份 {len(untracked)} 版"
        )

    lines.extend([
        "",
        "安全聲明：本檢視器完全唯讀（PruningAllowed=False、FilesDeleted=False、"
        "FilesModified=False），未建立鎖檔、未執行任何刪除或修改。",
    ])
    return "\n".join(lines)


def format_backup_inventory_text(bundle: dict) -> str:
    """Format Traditional Chinese per-version details, issues, and unrecognized entries."""
    versions = bundle.get("Versions") or []
    inv_error = bundle.get("InventoryError")
    inv_data = bundle.get("Inventory")
    issues = (inv_data or {}).get("Issues") or []
    unrecognized = bundle.get("UnrecognizedEntries") or []
    unavailable = bool(inv_error) or not isinstance(inv_data, dict)

    lines = ["【1. 已驗證備份版本明細】"]
    if inv_error:
        lines.append(f"無法盤點：{inv_error}")
    elif not versions:
        lines.append("目前無已驗證的備份版本。")
    else:
        for idx, item in enumerate(versions, 1):
            lines.extend([
                f"{idx}. {item['VersionId'][:16]}…  [{item['RoleLabel']}]",
                f"   檔名：{item['Name']}｜ZIP：{_format_bytes(item['Bytes'])}",
                f"   TopicTree：{_format_bytes(item['TreeBytes'])}（SHA256 {item['TreeSha256'][:12]}）｜"
                f"ClassTable：{_format_bytes(item['ClassBytes'])}（SHA256 {item['ClassSha256'][:12]}）",
            ])

    lines.extend(["", "【2. 異常項目】"])
    if unavailable:
        lines.append("（無法盤點）")
    elif not issues:
        lines.append("無異常項目。")
    else:
        for idx, issue in enumerate(issues, 1):
            kind = issue.get("Kind", "UNKNOWN")
            label = _ISSUE_LABELS.get(kind, kind)
            err = f"（{issue['ErrorType']}）" if issue.get("ErrorType") else ""
            lines.append(f"{idx}. [{label}] {issue.get('Name', '')}{err}")

    lines.extend(["", "【3. 未識別檔案／目錄】"])
    if unavailable:
        lines.append("（無法盤點）")
    elif not unrecognized:
        lines.append("無未識別項目。")
    else:
        for idx, name in enumerate(unrecognized, 1):
            lines.append(f"{idx}. {name}")
    return "\n".join(lines)


def format_version_diff_text(diff_report: dict, *, max_items: int = 200) -> str:
    """Format Traditional Chinese exact diff report between two taxonomy pairs."""
    if type(max_items) is not int or max_items < 1:
        max_items = 200
    tree_diff = diff_report.get("TopicTreeDiff") or {}
    cls_diff = diff_report.get("ClassTableDiff") or {}
    lines = [
        "【ATEI-003 雙表版本差異唯讀比對】",
        f"備份目錄：{diff_report.get('BackupRoot', '')}",
        f"來源版本：{diff_report.get('SourceVersionId', '')}",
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


def run_backup_inspect_worker(kwargs: dict, results: Queue) -> None:
    """Off-thread worker for read-only backup inspection (no Tk calls)."""
    try:
        bundle = inspect_backups_readonly(**kwargs)
        results.put(("inspect_result", bundle))
    except Exception as exc:
        results.put(("inspect_error", f"{type(exc).__name__}: {exc}"))


def run_version_diff_worker(kwargs: dict, results: Queue) -> None:
    """Off-thread worker for read-only pair version diff (no Tk calls)."""
    try:
        diff_report = compare_backup_versions(**kwargs)
        results.put(("diff_result", diff_report))
    except Exception as exc:
        results.put(("diff_error", f"{type(exc).__name__}: {exc}"))


def _confirm_retention_action_modal(
    parent,
    *,
    title: str,
    heading: str,
    details_text: str,
    checkbox_label: str,
    confirm_label: str,
    dpi_scale: float,
) -> bool:
    """Modal requiring explicit checkbox + confirm click (Cancel / Escape / X -> False)."""
    import tkinter as tk
    from tkinter import ttk

    accepted = [False]
    win = tk.Toplevel(parent)
    win.title(title)
    apply_scaled_window_bounds(win, 760, 560, 560, 420, dpi_scale)
    win.transient(parent)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(1, weight=1)

    header = ttk.Frame(win, padding=(12, 10))
    header.grid(row=0, column=0, sticky="ew")
    ttk.Label(header, text=heading, font=("Microsoft JhengHei UI", 11, "bold")).pack(anchor="w")

    body = ttk.Frame(win, padding=(12, 0, 12, 8))
    body.grid(row=1, column=0, sticky="nsew")
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)
    text = tk.Text(
        body, wrap="word", font=("Microsoft JhengHei UI", 10),
        padx=8, pady=8, spacing1=1, spacing3=2,
    )
    bar = ttk.Scrollbar(body, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=bar.set)
    text.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(text, win)
    text.insert("1.0", details_text)

    footer = ttk.Frame(win, padding=(12, 6, 12, 12))
    footer.grid(row=2, column=0, sticky="ew")
    checked = tk.BooleanVar(master=win, value=False)

    buttons = ttk.Frame(footer)
    buttons.pack(fill="x", pady=(8, 0))
    confirm_btn = ttk.Button(buttons, text=confirm_label, state="disabled")

    def on_toggle():
        confirm_btn.configure(state="normal" if checked.get() else "disabled")

    def on_confirm():
        if not checked.get():
            return
        accepted[0] = True
        win.destroy()

    def on_cancel():
        accepted[0] = False
        win.destroy()

    confirm_btn.configure(command=on_confirm)
    ttk.Checkbutton(footer, text=checkbox_label, variable=checked, command=on_toggle).pack(anchor="w")
    cancel_btn = ttk.Button(buttons, text="取消（不寫入）", command=on_cancel)
    cancel_btn.pack(side="right")
    confirm_btn.pack(side="right", padx=(0, 8))

    win.protocol("WM_DELETE_WINDOW", on_cancel)
    win.bind("<Escape>", lambda _e: on_cancel())
    win.update_idletasks()
    try:
        win.wait_visibility()
        if not win.winfo_exists():
            return False
        win.grab_set()
        cancel_btn.focus_set()
    except tk.TclError:
        return False
    parent.wait_window(win)
    return accepted[0]


def run_retention_plan_worker(fn, kwargs: dict, results: Queue) -> None:
    """Off-thread read-only worker preparing a retention action plan (no Tk calls)."""
    try:
        plan = fn(**kwargs)
        results.put(("retention_plan", plan))
    except Exception as exc:
        results.put(("retention_error", f"{type(exc).__name__}: {exc}"))


def run_retention_execute_worker(fn, plan: dict, results: Queue) -> None:
    """Off-thread worker executing a human-confirmed retention action (no Tk calls)."""
    try:
        result = fn(plan, confirmed=True)
        results.put(("retention_done", result))
    except Exception as exc:
        results.put(("retention_execute_error", f"{type(exc).__name__}: {exc}"))


_RETENTION_EXECUTE_MAP = {
    "PIN": ret_svc.execute_pin_backup_plan,
    "UNPIN": ret_svc.execute_unpin_backup_plan,
    "SET_RETAIN": ret_svc.execute_set_retain_count_plan,
    "SYNC_RETENTION": ret_svc.execute_sync_retention_plan,
    "PRUNE": ret_svc.execute_prune_backups_plan,
}

_RETENTION_MODAL_META = {
    "PIN": ("釘選備份版本 — 人工確認", "確認釘選此備份版本（加入保留保護）：", "我已核對 VersionId，確認釘選保護", "確認釘選"),
    "UNPIN": ("取消釘選備份版本 — 人工確認", "確認取消釘選此備份版本（不會刪除檔案）：", "我了解取消釘選不會立即刪除備份，確認更新保留帳本", "確認取消釘選"),
    "SET_RETAIN": ("調整保留上限 — 人工確認", "確認更新完整備份保留上限（不會刪除檔案）：", "我了解調整上限不會刪除既有備份，確認更新保留帳本", "確認更新上限"),
    "SYNC_RETENTION": ("同步保留帳本 — 人工確認", "確認將最新已提交世代寫入備份保留帳本：", "我已核對世代資訊，確認同步保留帳本", "確認同步帳本"),
    "PRUNE": ("裁剪過期備份 — 最後人工確認", "⚠ 確認永久刪除下列已驗證過期備份：", "我已逐筆核對刪除清單與受保護根目錄，確認永久刪除上述過期備份", "確認永久刪除"),
}


def open_backup_inspector_window(
    parent,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
    archive_root: Path | str = DEFAULT_ARCHIVE_ROOT,
    initial_backup_root: Path | str | None = None,
):
    """Open HiDPI backup inventory, retention management & version diff inspector window."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    win = tk.Toplevel(parent)
    win.title("ATEI-003 備份盤點、保留管理與版本差異比對")
    scale = get_dpi_scale(win)
    apply_scaled_window_bounds(win, 1120, 790, 860, 600, scale)

    base_tree_path = Path(baseline_dir) / store.TREE_NAME
    base_class_path = Path(baseline_dir) / store.CLASS_NAME
    results: Queue = Queue()
    state = {
        "busy": False,
        "writing": False,
        "backup_root": None,
        "standalone_root": None,
        "last_bundle": None,
        "last_diff": None,
        "versions_by_id": {},
    }
    mode_var = tk.StringVar(master=win, value="基準目錄連動模式（唯讀）")
    status_var = tk.StringVar(master=win, value="正在執行唯讀備份盤點與保留狀態診斷…")
    copy_callbacks: dict[str, object] = {}

    frame = ttk.Frame(win, padding=scaled_px(12, scale))
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(5, weight=1)

    header = ttk.Frame(frame)
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(0, weight=1)
    ttk.Label(header, textvariable=mode_var).grid(row=0, column=0, sticky="w")
    refresh_btn = ttk.Button(header, text="重新掃描（唯讀）")
    refresh_btn.grid(row=0, column=1, padx=(scaled_px(6, scale), 0))
    pick_btn = ttk.Button(header, text="選擇備份目錄…")
    pick_btn.grid(row=0, column=2, padx=(scaled_px(6, scale), 0))
    base_btn = ttk.Button(header, text="基準目錄模式")
    base_btn.grid(row=0, column=3, padx=(scaled_px(6, scale), 0))

    tv_wrap = ttk.LabelFrame(
        frame, text="已驗證備份版本（選取 1 筆可比對現行基準或釘選；Ctrl/Shift 選取 2 筆可互相比較）",
        padding=scaled_px(6, scale),
    )
    tv_wrap.grid(row=1, column=0, sticky="ew", pady=(scaled_px(8, scale), 0))
    tv_wrap.columnconfigure(0, weight=1)

    cols = ("role", "version_id", "zip_bytes", "tree_bytes", "class_bytes", "filename")
    tv = ttk.Treeview(tv_wrap, columns=cols, show="headings", height=7, selectmode="extended")
    headings = (
        ("role", "角色狀態", 160),
        ("version_id", "VersionId", 180),
        ("zip_bytes", "ZIP 大小", 90),
        ("tree_bytes", "TopicTree", 95),
        ("class_bytes", "ClassTable", 95),
        ("filename", "檔名", 380),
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
    diff_pair_btn = ttk.Button(actions, text="比對所選兩版本（唯讀）", state="disabled")
    diff_pair_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    copy_btn = ttk.Button(actions, text="複製目前分頁")
    copy_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    progress = ttk.Progressbar(actions, mode="indeterminate", length=scaled_px(130, scale))
    progress.pack(side="left", padx=(scaled_px(8, scale), 0))

    mgmt_actions = ttk.LabelFrame(
        frame, text="保留與裁剪管理（須人工勾選確認）", padding=scaled_px(6, scale),
    )
    mgmt_actions.grid(row=3, column=0, sticky="ew", pady=(0, scaled_px(4, scale)))
    pin_btn = ttk.Button(mgmt_actions, text="釘選版本…", state="disabled")
    pin_btn.pack(side="left")
    retain_btn = ttk.Button(mgmt_actions, text="調整保留上限…", state="disabled")
    retain_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    sync_btn = ttk.Button(mgmt_actions, text="同步保留帳本…", state="disabled")
    sync_btn.pack(side="left", padx=(scaled_px(8, scale), 0))
    prune_btn = ttk.Button(mgmt_actions, text="裁剪過期備份…", state="disabled")
    prune_btn.pack(side="left", padx=(scaled_px(8, scale), 0))

    ttk.Label(
        frame, textvariable=status_var, wraplength=scaled_px(1040, scale),
    ).grid(row=4, column=0, sticky="w", pady=(0, scaled_px(6, scale)))

    notebook = ttk.Notebook(frame)
    notebook.grid(row=5, column=0, sticky="nsew")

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

    summary_pane, summary_txt = make_tab("備份與保留總覽")
    _, inv_txt = make_tab("版本與異常明細")
    diff_pane, diff_txt = make_tab("版本差異比對")
    _, json_txt = make_tab("原始 JSON", monospace=True)

    control_buttons = (refresh_btn, pick_btn, base_btn, copy_btn)

    def set_text(widget, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def _retention_mgmt_eligible() -> bool:
        bundle = state["last_bundle"]
        if state["busy"] or state["standalone_root"] is not None or not isinstance(bundle, dict):
            return False
        if bundle.get("InspectionScope") != "BASELINE_LINKED":
            return False
        diag = bundle.get("Diagnostics") or {}
        owner = diag.get("BackupOwner") or {}
        ret = bundle.get("RetentionSummary") or {}
        if owner.get("Verified") is not True:
            return False
        if ret.get("Initialized") is not True or ret.get("Valid", True) is not True:
            return False
        if diag.get("RecoveryRequired"):
            return False
        return bundle.get("OverallStatus") in (
            "HEALTHY_IDLE", "HEALTHY_PRUNE_ADVISORY", "RETENTION_SYNC_REQUIRED",
        )

    def update_action_buttons(_event=None) -> None:
        sel = tv.selection()
        if state["busy"] or not state["backup_root"]:
            diff_live_btn.configure(state="disabled")
            diff_pair_btn.configure(state="disabled")
        else:
            diff_live_btn.configure(state="normal" if len(sel) == 1 else "disabled")
            diff_pair_btn.configure(state="normal" if len(sel) == 2 else "disabled")

        if not _retention_mgmt_eligible():
            pin_btn.configure(text="釘選版本…", state="disabled")
            retain_btn.configure(state="disabled")
            sync_btn.configure(state="disabled")
            prune_btn.configure(state="disabled")
            return

        bundle = state["last_bundle"]
        overall = bundle.get("OverallStatus")
        advisory = bundle.get("PruneAdvisory") or {}
        retain_btn.configure(state="normal")
        sync_btn.configure(state="normal" if overall == "RETENTION_SYNC_REQUIRED" else "disabled")
        prune_btn.configure(
            state="normal"
            if (overall == "HEALTHY_PRUNE_ADVISORY" and advisory.get("PruneCandidateCount", 0) > 0)
            else "disabled"
        )
        if len(sel) == 1:
            meta = state["versions_by_id"].get(sel[0]) or {}
            pin_btn.configure(
                text="取消釘選…" if meta.get("IsPinned") else "釘選版本…",
                state="normal",
            )
        else:
            pin_btn.configure(text="釘選版本…", state="disabled")

    def set_busy(busy: bool, *, writing: bool = False) -> None:
        state["busy"] = busy
        state["writing"] = bool(busy and writing)
        for b in control_buttons:
            b.configure(state="disabled" if busy else "normal")
        update_action_buttons()
        if busy:
            progress.start(15)
        else:
            progress.stop()

    def populate_treeview(versions: list[dict]) -> None:
        state["versions_by_id"] = {item["VersionId"]: item for item in versions}
        for item_id in tv.get_children():
            tv.delete(item_id)
        for item in versions:
            tv.insert(
                "", "end", iid=item["VersionId"],
                values=(
                    item["RoleLabel"],
                    item["VersionId"][:16] + "…",
                    _format_bytes(item["Bytes"]),
                    _format_bytes(item["TreeBytes"]),
                    _format_bytes(item["ClassBytes"]),
                    item["Name"],
                ),
            )
        update_action_buttons()

    def _handle_retention_plan(plan: dict) -> None:
        status = plan.get("Status")
        action = plan.get("Action")
        if status != "READY_FOR_CONFIRMATION":
            msg_map = {
                "ALREADY_PINNED": "所選版本已處於釘選保護狀態（無需異動）。",
                "NOT_PINNED": "所選版本目前未釘選（無需異動）。",
                "NO_CHANGE": "輸入的保留上限與目前設定相同（無需異動）。",
                "ALREADY_SYNCHRONIZED": "備份保留帳本已與最新提交世代同步（無需異動）。",
                "NO_PRUNE_CANDIDATES": "目前沒有可裁剪的過期備份版本（未刪除任何檔案）。",
            }
            status_var.set(msg_map.get(status, f"保留管理檢查結果：{status}"))
            return
        exec_fn = _RETENTION_EXECUTE_MAP.get(action)
        modal_meta = _RETENTION_MODAL_META.get(action)
        if exec_fn is None or modal_meta is None:
            status_var.set(f"未支援的保留管理動作：{action}")
            return
        title, heading, checkbox_label, confirm_label = modal_meta
        if not _confirm_retention_action_modal(
            win,
            title=title,
            heading=heading,
            details_text=plan["ConfirmationText"],
            checkbox_label=checkbox_label,
            confirm_label=confirm_label,
            dpi_scale=scale,
        ):
            if win.winfo_exists():
                status_var.set("已取消操作（未修改保留帳本或任何備份檔）。")
            return
        if not win.winfo_exists():
            return
        set_busy(True, writing=True)
        status_var.set("正在於寫入鎖保護下執行保留管理操作，請勿關閉視窗…")
        threading.Thread(
            target=run_retention_execute_worker, args=(exec_fn, plan, results), daemon=False,
        ).start()
        win.after(80, poll)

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
        followup = None
        try:
            if kind == "inspect_result":
                state["last_bundle"] = value
                state["last_diff"] = None
                state["backup_root"] = value.get("BackupRoot")
                set_text(summary_txt, format_backup_summary_text(value))
                set_text(inv_txt, format_backup_inventory_text(value))
                set_text(diff_txt, "")
                set_text(json_txt, json.dumps(value, ensure_ascii=False, indent=2))
                populate_treeview(value.get("Versions") or [])
                notebook.select(summary_pane)
                if value["InspectionScope"] == "STANDALONE_BACKUP_ROOT":
                    mode_var.set(f"獨立備份目錄模式（唯讀）：{value['BackupRoot']}")
                    status_var.set(
                        f"獨立備份目錄盤點完成：共 {len(value.get('Versions') or [])} 個已驗證版本（未建立鎖檔或修改檔案）。"
                    )
                else:
                    bound = value.get("BackupRoot")
                    mode_var.set(
                        f"基準目錄連動模式（唯讀）：{bound or '尚未綁定備份目錄'}"
                    )
                    if not bound and initial_backup_root:
                        if value["OverallStatus"] == "UNINITIALIZED_READ_ONLY_BASELINE":
                            status_var.set(
                                f"基準目錄尚未初始化（{value['OverallStatus']}）；"
                                f"可點「選擇備份目錄…」檢視 {initial_backup_root}。"
                            )
                        else:
                            status_var.set(
                                f"基準目錄唯讀檢查狀態：{value['OverallStatus']}（未取得已驗證綁定備份目錄）；"
                                f"可點「選擇備份目錄…」檢視 {initial_backup_root}。"
                            )
                    else:
                        status_var.set(
                            f"唯讀盤點完成：{value['OverallStatus']}｜"
                            f"已驗證版本 {len(value.get('Versions') or [])} 個（未建立鎖檔或修改檔案）。"
                        )
            elif kind == "diff_result":
                state["last_diff"] = value
                set_text(diff_txt, format_version_diff_text(value))
                set_text(json_txt, json.dumps(value, ensure_ascii=False, indent=2))
                notebook.select(diff_pane)
                status_var.set(
                    "版本差異比對完成：兩者完全相同。"
                    if value["Identical"]
                    else f"版本差異比對完成：{value['SourceVersionId'][:12]} vs {value['TargetLabel']}（唯讀）。"
                )
            elif kind == "diff_error":
                state["last_diff"] = None
                set_text(diff_txt, str(value))
                notebook.select(diff_pane)
                status_var.set("唯讀版本差異比對失敗，請檢視「版本差異比對」分頁。")
            elif kind == "retention_plan":
                followup = ("retention_plan", value)
            elif kind == "retention_done":
                followup = ("retention_done", value)
            elif kind == "retention_error":
                status_var.set(f"保留管理操作失敗（未改變既有盤點檢視）：{value}")
                followup = ("retention_error", value)
            elif kind == "retention_execute_error":
                status_var.set(f"保留管理寫入／裁剪失敗（磁碟狀態可能已部分變更，正在重新盤點）：{value}")
                followup = ("retention_execute_error", value)
            else:
                state["backup_root"] = None
                state["last_bundle"] = None
                state["last_diff"] = None
                populate_treeview([])
                set_text(summary_txt, str(value))
                set_text(inv_txt, "")
                set_text(diff_txt, "")
                set_text(json_txt, "")
                mode_var.set("備份盤點失敗（唯讀）")
                notebook.select(summary_pane)
                status_var.set("唯讀備份盤點失敗，已清除先前結果，請檢視總覽訊息。")
        finally:
            if win.winfo_exists():
                set_busy(False)
        if followup is not None and win.winfo_exists():
            f_kind, f_val = followup
            if f_kind == "retention_plan":
                _handle_retention_plan(f_val)
            elif f_kind == "retention_done":
                done_status = f_val.get("Status", "DONE")
                done_msg = {
                    "PINNED": f"已完成釘選：{str(f_val.get('VersionId', ''))[:12]}…",
                    "UNPINNED": f"已取消釘選（未刪除檔案）：{str(f_val.get('VersionId', ''))[:12]}…",
                    "RETAIN_COUNT_UPDATED": f"已更新保留上限為 {f_val.get('NewRetain')} 版（未刪除檔案）。",
                    "RETENTION_SYNCHRONIZED": "已完成備份保留帳本同步。",
                    "BACKUP_PRUNE_COMPLETE": f"已完成裁剪，共刪除 {len(f_val.get('DeletedVersions') or [])} 個過期備份。",
                    "BACKUP_PRUNE_NO_OP": "無符合裁剪條件的過期備份（未刪除檔案）。",
                }.get(done_status, f"保留管理操作完成：{done_status}")
                start_inspect(None)
                status_var.set(done_msg + " 正在重新盤點…")
            elif f_kind == "retention_error":
                messagebox.showerror("備份保留管理失敗", str(f_val), parent=win)
            elif f_kind == "retention_execute_error":
                start_inspect(None)
                status_var.set(f"保留管理寫入／裁剪失敗（磁碟狀態可能已部分變更，正在重新盤點）：{f_val}")
                messagebox.showerror(
                    "備份保留管理執行失敗",
                    f"執行期間發生錯誤，磁碟狀態可能已部分變更，已自動重新盤點以反映最新狀態：\n\n{f_val}",
                    parent=win,
                )

    def start_inspect(standalone_root: str | None) -> None:
        if state["busy"]:
            return
        state["standalone_root"] = standalone_root
        set_busy(True)
        status_var.set("正在執行唯讀備份盤點（未建立鎖檔或修改任何檔案）…")
        kwargs = {
            "baseline_dir": baseline_dir,
            "archive_root": archive_root,
            "backup_root": standalone_root,
        }
        threading.Thread(
            target=run_backup_inspect_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def start_retention_plan(fn, kwargs: dict, busy_msg: str) -> None:
        if state["busy"]:
            return
        set_busy(True, writing=False)
        status_var.set(busy_msg)
        threading.Thread(
            target=run_retention_plan_worker, args=(fn, kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def begin_pin_toggle() -> None:
        if not _retention_mgmt_eligible():
            return
        sel = tv.selection()
        if len(sel) != 1:
            return
        vid = sel[0]
        is_pinned = bool((state["versions_by_id"].get(vid) or {}).get("IsPinned"))
        if is_pinned:
            start_retention_plan(
                ret_svc.prepare_unpin_backup_plan,
                {"version_id": vid, "baseline_dir": baseline_dir},
                f"正在準備取消釘選預覽（{vid[:12]}…，尚未寫入）…",
            )
        else:
            start_retention_plan(
                ret_svc.prepare_pin_backup_plan,
                {"version_id": vid, "baseline_dir": baseline_dir},
                f"正在準備釘選預覽（{vid[:12]}…，尚未寫入）…",
            )

    def begin_set_retain() -> None:
        if not _retention_mgmt_eligible():
            return
        ret = (state["last_bundle"] or {}).get("RetentionSummary") or {}
        current = ret.get("RetainCompleteVersions", store.DEFAULT_RETAIN_COMPLETE_VERSIONS)
        chosen = simpledialog.askinteger(
            "調整完整備份保留上限",
            "請輸入新的完整備份保留上限（1～512；調整上限不會立即刪除任何備份）：",
            initialvalue=current,
            minvalue=1,
            maxvalue=512,
            parent=win,
        )
        if not win.winfo_exists():
            return
        if chosen is None:
            return
        start_retention_plan(
            ret_svc.prepare_set_retain_count_plan,
            {"retain": int(chosen), "baseline_dir": baseline_dir},
            f"正在準備保留上限調整預覽（{current} → {chosen}，尚未寫入）…",
        )

    def begin_sync_retention() -> None:
        if not _retention_mgmt_eligible():
            return
        start_retention_plan(
            ret_svc.prepare_sync_retention_plan,
            {"baseline_dir": baseline_dir},
            "正在準備保留帳本同步預覽（尚未寫入）…",
        )

    def begin_prune_backups() -> None:
        if not _retention_mgmt_eligible():
            return
        extra = simpledialog.askstring(
            "額外訓練掃描根目錄",
            "歸檔根目錄已自動列入保護。請輸入所有其他訓練掃描根目錄（絕對路徑，以 | 分隔）；"
            "確定沒有其他根目錄才留空。取消不裁剪。",
            parent=win,
        )
        if not win.winfo_exists():
            return
        if extra is None:
            return
        if extra == "":
            scan_roots = ()
        else:
            raw_parts = [part.strip() for part in extra.split("|")]
            if any(not part for part in raw_parts):
                msg = "額外訓練掃描根目錄不可包含空白區段；確定沒有其他根目錄才請完全留空。"
                status_var.set(msg)
                messagebox.showwarning("額外訓練掃描根目錄格式無效", msg, parent=win)
                return
            if any(not Path(part).is_absolute() for part in raw_parts):
                msg = "額外訓練掃描根目錄必須全部為絕對路徑。"
                status_var.set(msg)
                messagebox.showwarning("額外訓練掃描根目錄格式無效", msg, parent=win)
                return
            scan_roots = tuple(raw_parts)
        start_retention_plan(
            ret_svc.prepare_prune_backups_plan,
            {
                "baseline_dir": baseline_dir,
                "archive_root": archive_root,
                "training_scan_roots": scan_roots,
            },
            "正在檢查過期備份裁剪預覽（尚未刪除任何檔案）…",
        )

    def pick_backup_root() -> None:
        if state["busy"]:
            return
        chosen = filedialog.askdirectory(
            parent=win,
            title="選擇獨立備份目錄（唯讀盤點，不修改內容）",
            initialdir=str(initial_backup_root) if initial_backup_root else None,
            mustexist=True,
        )
        if chosen:
            start_inspect(chosen)

    def diff_with_live() -> None:
        if state["busy"] or not state["backup_root"]:
            return
        sel = tv.selection()
        if len(sel) != 1:
            return
        set_busy(True)
        status_var.set(f"正在比對備份版本 {sel[0][:12]} 與現行基準雙表（唯讀）…")
        kwargs = {
            "backup_root": state["backup_root"],
            "source_version_id": sel[0],
            "target_version_id": None,
            "base_tree": base_tree_path,
            "base_class": base_class_path,
        }
        threading.Thread(
            target=run_version_diff_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def diff_two_versions() -> None:
        if state["busy"] or not state["backup_root"]:
            return
        sel = tv.selection()
        if len(sel) != 2:
            return
        set_busy(True)
        status_var.set(f"正在比對 {sel[0][:12]} 與 {sel[1][:12]}（唯讀）…")
        kwargs = {
            "backup_root": state["backup_root"],
            "source_version_id": sel[0],
            "target_version_id": sel[1],
            "base_tree": base_tree_path,
            "base_class": base_class_path,
        }
        threading.Thread(
            target=run_version_diff_worker, args=(kwargs, results), daemon=True,
        ).start()
        win.after(80, poll)

    def copy_current_tab() -> None:
        if state["busy"]:
            return
        cb = copy_callbacks.get(str(notebook.select()))
        if cb is not None:
            cb()
            status_var.set("已複製目前分頁全文至剪貼簿。")

    def on_close() -> None:
        if state["writing"]:
            messagebox.showwarning(
                "保留管理操作進行中",
                "備份保留帳本寫入或裁剪操作正在執行中，請待操作完成再關閉視窗。",
                parent=win,
            )
            return
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)
    tv.bind("<<TreeviewSelect>>", update_action_buttons)
    refresh_btn.configure(command=lambda: start_inspect(state["standalone_root"]))
    pick_btn.configure(command=pick_backup_root)
    base_btn.configure(command=lambda: start_inspect(None))
    diff_live_btn.configure(command=diff_with_live)
    diff_pair_btn.configure(command=diff_two_versions)
    copy_btn.configure(command=copy_current_tab)
    pin_btn.configure(command=begin_pin_toggle)
    retain_btn.configure(command=begin_set_retain)
    sync_btn.configure(command=begin_sync_retention)
    prune_btn.configure(command=begin_prune_backups)

    start_inspect(None)
    return win


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_TREE.parent)
    parser.add_argument("--backup-root", type=Path)
    parser.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    parser.add_argument("--retain", type=int)
    parser.add_argument("--diff-version", type=str)
    parser.add_argument("--against-version", type=str)
    parser.add_argument(
        "--summary", action="store_true",
        help="Print human-readable Traditional Chinese output instead of JSON.",
    )
    args = parser.parse_args(argv)
    if args.against_version and not args.diff_version:
        parser.error("--against-version requires --diff-version")
    try:
        if args.diff_version:
            b_root = args.backup_root
            if b_root is None:
                bundle = inspect_backups_readonly(
                    baseline_dir=args.baseline_dir,
                    archive_root=args.archive_root,
                    retain=args.retain,
                )
                b_root = bundle.get("BackupRoot")
                if not b_root:
                    raise BackupInspectorError("基準目錄尚未綁定備份目錄；請改以 --backup-root 指定。")
                owner_verified = bool(
                    ((bundle.get("Diagnostics") or {}).get("BackupOwner") or {}).get("Verified")
                )
                if not owner_verified:
                    raise BackupInspectorError(
                        "基準目錄綁定之備份擁有權驗證失敗，已拒絕自動使用；若確認須唯讀檢查請改以 --backup-root 指定。"
                    )
            diff_report = compare_backup_versions(
                b_root,
                args.diff_version,
                target_version_id=args.against_version,
                base_tree=Path(args.baseline_dir) / store.TREE_NAME,
                base_class=Path(args.baseline_dir) / store.CLASS_NAME,
            )
            if args.summary:
                _safe_write(sys.stdout, format_version_diff_text(diff_report) + "\n")
            else:
                print(json.dumps(diff_report, ensure_ascii=True, indent=2))
            return 0
        bundle = inspect_backups_readonly(
            baseline_dir=args.baseline_dir,
            backup_root=args.backup_root,
            archive_root=args.archive_root,
            retain=args.retain,
        )
    except (OSError, BackupInspectorError) as exc:
        _safe_write(sys.stderr, f"ERROR: {exc}\n")
        parser.exit(2)
    if args.summary:
        _safe_write(sys.stdout, format_backup_summary_text(bundle) + "\n")
        _safe_write(sys.stdout, "\n" + "=" * 60 + "\n\n")
        _safe_write(sys.stdout, format_backup_inventory_text(bundle) + "\n")
    else:
        print(json.dumps(bundle, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
