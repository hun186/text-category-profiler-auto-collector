"""Coordinated GUI execution service bridging `task_gui` to the ATEI-003 transaction stack.

Preserves every ATEI-003 safety invariant when formal execution is enabled in the GUI:
- Read-only preview (`task_review.preview_task`) stays completely independent and
  never creates runtime directories, lock files, backups, or archive folders.
- Formal execution strictly enforces two-phase separation:
  1. `initialize_baseline_runtime(..., confirmed=True)` — one-time, zero-CSV-edit
     backup and journal/retention initialization for an uninitialized baseline.
  2. `prepare_gui_commit_plan(...)` — strictly read-only preflight calling
     `task_review.preview_task`, `archive_path_preview.verify_member_destinations`,
     and `task_commit_coordinator.preview_task_commit` under `PairWriterLease`.
  3. `execute_gui_commit_plan(plan, confirmed=True)` — executes
     `task_commit_coordinator.commit_task` bound to the exact immutable
     `TaskCommitPreviewId` and explicit human confirmation (`CONFIRM_COMMIT_TASK`),
     followed by best-effort isolated KPI ledger recording.
- Interrupted transactions (`RECOVERY_REQUIRED`) block new commits and expose
  two-phase guided recovery (`prepare_gui_recovery_plan` ->
  `execute_gui_recovery_plan(..., confirmed=True)`).
"""
from __future__ import annotations

import os
from pathlib import Path
import stat

from taxonomy_review import archive_staging as staging
from taxonomy_review import kpi_report
from taxonomy_review import paired_snapshot_exchange as snapshot_exchange
from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review import task_review
from taxonomy_review import transaction_diagnostics as diag
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, _component, _date, _real_directory, _root,
    plan_archive_paths, verify_member_destinations,
)
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.paired_version_store import (
    CLASS_NAME, TREE_NAME, _read_plain, make_pair_version, save_pair_version,
)
from taxonomy_review.paired_writer_lock import PairLockBusy, pair_writer_lock

DEFAULT_RUNTIME_DIR_NAME = "ATEI_Runtime"
LOCK_TIMEOUT_SECONDS = 5.0
HIGH_VOLUME_SUGGESTION_THRESHOLD = 10


class GuiExecutionError(ValueError):
    pass


class GuiCommitBlockedByRevisionsError(GuiExecutionError):
    """Raised when ClassTable_既有條目修訂建議.csv is non-empty and blocks formal commit."""

    def __init__(self, message, *, report, revision_count):
        super().__init__(message)
        self.report = report
        self.revision_count = int(revision_count)


def _clean_cell(value):
    return "" if value is None else str(value).strip()


def extract_revision_label(row_map, row):
    """Extract ClassLabel consistently without falling back to 檔案定位 when ClassLabel column exists."""
    if "ClassLabel" in row_map:
        label = _clean_cell(row_map["ClassLabel"])
    elif row:
        label = _clean_cell(row[0])
    else:
        label = ""
    return label or "（未標示 ClassLabel）"


def format_revision_summary_line(index, columns, row):
    """Compact single-line preview of one revision row for the main summary tab."""
    row_map = {col: (row[i] if i < len(row) else "") for i, col in enumerate(columns)}
    label = extract_revision_label(row_map, row)
    field = _clean_cell(row_map.get("修改欄位"))
    reason = _clean_cell(row_map.get("修訂原因"))
    field_part = f"（修改欄位：{field}）" if field else ""
    reason_part = f"｜{reason[:60]}{'…' if len(reason) > 60 else ''}" if reason else ""
    return f"{index}. {label}{field_part}{reason_part}"


def classify_classtable_suggestions(report):
    """Split ClassTable proposals into new-node additions, old-node supplements, and revisions.

    Relies solely on existing `paired_delta_plan` output fields without altering core
    transaction rules: `NewGraphNodes` and existing `old_nodes` are strictly disjoint,
    so any entry in `ProposedMetadataAdditions` whose label is NOT in `NewGraphNodes`
    originated from `ClassTable_既有節點補充建議.csv`.
    """
    delta = (report or {}).get("TaxonomyDelta") or {}
    new_nodes = set(delta.get("NewGraphNodes") or [])
    proposed_meta = delta.get("ProposedMetadataAdditions") or {}
    identical_meta = delta.get("IdenticalExistingMetadata") or {}
    input_hashes = delta.get("InputSha256") or {}

    new_node_additions = [
        (label, proposed_meta[label])
        for label in sorted(proposed_meta)
        if label in new_nodes
    ]
    old_node_supplements = [
        (label, proposed_meta[label])
        for label in sorted(proposed_meta)
        if label not in new_nodes
    ]
    identical_existing = [
        (label, identical_meta[label])
        for label in sorted(identical_meta)
    ]
    rev_block = delta.get("ExplicitRevisionReviewOnly") or {}
    rev_columns = tuple(rev_block.get("Columns") or ())
    rev_rows = [tuple(row) for row in (rev_block.get("Rows") or ())]
    conflicts = list(delta.get("Conflicts") or [])
    metadata_conflicts = [
        item for item in conflicts
        if isinstance(item, dict) and item.get("Kind") in (
            "EXISTING_METADATA_DIFFERS_OR_ORPHAN",
            "DUPLICATE_METADATA_PROPOSAL",
            "METADATA_SCOPE_MISMATCH",
        )
    ]

    alerts = []
    if rev_rows:
        alerts.append(
            f"偵測到 {len(rev_rows)} 筆「ClassTable_既有條目修訂建議.csv」："
            "依純加法保護規則不會自動覆寫既有列，將阻擋正式入庫，請檢視「ClassTable 建議與修訂」分頁並人工處理完再重跑。"
        )
    if len(rev_rows) >= HIGH_VOLUME_SUGGESTION_THRESHOLD:
        alerts.append(
            f"異常大量提醒：既有條目修訂建議高達 {len(rev_rows)} 筆"
            f"（達到異常提醒門檻 {HIGH_VOLUME_SUGGESTION_THRESHOLD} 筆），請確認是否為 AI 過度掃描或基準版本不一致。"
        )
    if old_node_supplements:
        alerts.append(
            f"偵測到 {len(old_node_supplements)} 筆「ClassTable_既有節點補充建議.csv」"
            "（為既有 TopicTree 節點補寫 ClassTable）：無衝突時正式入庫將一併附加寫入 2-2.ClassTable_old.csv，請核對內容。"
        )
    if len(old_node_supplements) >= HIGH_VOLUME_SUGGESTION_THRESHOLD:
        alerts.append(
            f"異常大量提醒：既有節點補充建議高達 {len(old_node_supplements)} 筆"
            f"（達到異常提醒門檻 {HIGH_VOLUME_SUGGESTION_THRESHOLD} 筆），請特別確認是否符合本次任務範圍。"
        )

    return {
        "NewNodeAdditions": new_node_additions,
        "OldNodeSupplements": old_node_supplements,
        "IdenticalExisting": identical_existing,
        "RevisionColumns": rev_columns,
        "RevisionRows": rev_rows,
        "MetadataConflicts": metadata_conflicts,
        "FilesPresent": {
            "new_metadata": "new_metadata" in input_hashes,
            "old_node_metadata": "old_node_metadata" in input_hashes,
            "revisions": "revisions" in input_hashes,
        },
        "HighVolumeRevisions": len(rev_rows) >= HIGH_VOLUME_SUGGESTION_THRESHOLD,
        "HighVolumeOldNodeSupplements": len(old_node_supplements) >= HIGH_VOLUME_SUGGESTION_THRESHOLD,
        "Alerts": alerts,
    }


def suggestions_tab_title(report):
    """Return dynamic notebook tab title highlighting revision/supplement counts."""
    base = "ClassTable 建議與修訂"
    if not report:
        return base
    info = classify_classtable_suggestions(report)
    rev_n = len(info["RevisionRows"])
    old_n = len(info["OldNodeSupplements"])
    parts = []
    if rev_n:
        parts.append(f"⚠修訂 {rev_n}")
    if old_n:
        parts.append(f"補充 {old_n}")
    if not parts:
        return base
    return f"{base} ({'／'.join(parts)})"


def _format_revision_row_lines(index, total, columns, row):
    row_map = {col: (row[i] if i < len(row) else "") for i, col in enumerate(columns)}
    handled = set()
    if "ClassLabel" in row_map:
        handled.add("ClassLabel")
    label = extract_revision_label(row_map, row)
    header_parts = [f"[{index}/{total}] {label}"]
    for key, title in (("修改欄位", "修改欄位"), ("審核狀態", "審核狀態")):
        if key in row_map:
            handled.add(key)
            val = _clean_cell(row_map[key])
            if val:
                header_parts.append(f"{title}：{val}")
    lines = ["  ｜  ".join(header_parts)]

    for field_name, orig_col, new_col in (
        ("CT", "原CT", "建議新CT"),
        ("Explanation", "原Explanation", "建議新Explanation"),
        ("Notes", "原Notes", "建議Notes"),
    ):
        has_orig = orig_col in row_map
        has_new = new_col in row_map
        if not (has_orig or has_new):
            continue
        if has_orig:
            handled.add(orig_col)
        if has_new:
            handled.add(new_col)
        orig_val = _clean_cell(row_map.get(orig_col))
        new_val = _clean_cell(row_map.get(new_col))
        if not orig_val and not new_val:
            continue
        if orig_val == new_val:
            lines.append(f"    • {field_name}（維持不變）：{orig_val}")
        elif orig_val and not new_val:
            lines.append(f"    • 原 {field_name}：{orig_val}")
            lines.append(f"    • 建議新 {field_name}：（留空／建議清除或改寫）")
        else:
            lines.append(f"    • 原 {field_name}：{orig_val or '（原為空）'}")
            lines.append(f"    • 建議新 {field_name}：{new_val}")

    for key in ("修訂原因", "實際來源或例證", "檔案定位"):
        if key in row_map:
            handled.add(key)
            val = _clean_cell(row_map[key])
            if val:
                lines.append(f"    • {key}：{val}")

    for col in columns:
        if col in handled:
            continue
        val = _clean_cell(row_map.get(col))
        if val:
            lines.append(f"    • {col}：{val}")
    return lines


def format_classtable_suggestions_text(report):
    """Render complete, human-readable details for all ClassTable Stage 1 CSVs."""
    info = classify_classtable_suggestions(report)
    files = info["FilesPresent"]
    rev_rows = info["RevisionRows"]
    rev_cols = info["RevisionColumns"]
    old_sup = info["OldNodeSupplements"]
    identical_existing = info["IdenticalExisting"]
    new_add = info["NewNodeAdditions"]
    meta_conflicts = info["MetadataConflicts"]

    lines = [
        "【第一階段 ClassTable 候選與建議總覽】",
        f"- ClassTable_既有條目修訂建議.csv：{'已附檔' if files['revisions'] else '未附檔'}（{len(rev_rows)} 筆需人工審閱；不會自動覆寫，會阻擋正式入庫）",
        f"- ClassTable_既有節點補充建議.csv：{'已附檔' if files['old_node_metadata'] else '未附檔'}（預計補入 {len(old_sup)} 筆）",
        f"- ClassTable_新增條目.csv：{'已附檔' if files['new_metadata'] else '未附檔'}（新節點預計新增 {len(new_add)} 筆）",
        f"- 既有基準完全一致（無異動重播，可來自新增條目或既有節點補充）：{len(identical_existing)} 筆",
    ]
    if info["Alerts"]:
        lines.append("\n【⚠ 重要提醒】")
        for alert in info["Alerts"]:
            lines.append(f"- {alert}")

    lines.append("\n" + "=" * 64)
    lines.append(f"一、既有條目修訂建議（ClassTable_既有條目修訂建議.csv，共 {len(rev_rows)} 筆）")
    lines.append("=" * 64)
    if rev_rows:
        lines.append("※ 系統保護既有基準列不被覆蓋；請逐筆人工審閱以下明細，決定是否手動調整基準表或重跑任務：")
        for idx, row in enumerate(rev_rows, 1):
            lines.append("")
            lines.extend(_format_revision_row_lines(idx, len(rev_rows), rev_cols, row))
    else:
        lines.append("（本任務無既有條目修訂建議。）")

    lines.append("\n" + "=" * 64)
    lines.append(f"二、既有節點補充建議（ClassTable_既有節點補充建議.csv，預計補入 {len(old_sup)} 筆）")
    lines.append("=" * 64)
    if old_sup:
        lines.append("※ 以下為 TopicTree 已存在但 ClassTable 缺漏之節點，正式入庫無衝突時將一併附加寫入 2-2.ClassTable_old.csv：")
        for idx, (label, meta) in enumerate(old_sup, 1):
            lines.append("")
            lines.append(f"[{idx}/{len(old_sup)}] {label}  —  {meta.get('CT', '')}")
            if meta.get("Explanation"):
                lines.append(f"    • Explanation：{meta['Explanation']}")
            if meta.get("Notes"):
                lines.append(f"    • Notes：{meta['Notes']}")
    else:
        lines.append("（本任務無需新增的既有節點補充條目。）")

    lines.append("\n" + "=" * 64)
    lines.append(f"三、新節點 ClassTable 新增條目（ClassTable_新增條目.csv，預計新增 {len(new_add)} 筆）")
    lines.append("=" * 64)
    if new_add:
        for idx, (label, meta) in enumerate(new_add, 1):
            lines.append("")
            lines.append(f"[{idx}/{len(new_add)}] {label}  —  {meta.get('CT', '')}")
            if meta.get("Explanation"):
                lines.append(f"    • Explanation：{meta['Explanation']}")
            if meta.get("Notes"):
                lines.append(f"    • Notes：{meta['Notes']}")
    else:
        lines.append("（本任務無新節點 ClassTable 新增條目。）")

    if meta_conflicts:
        import json
        lines.append("\n" + "=" * 64)
        lines.append(f"四、ClassTable 中繼資料衝突項目（共 {len(meta_conflicts)} 項）")
        lines.append("=" * 64)
        for item in meta_conflicts:
            lines.append(json.dumps(item, ensure_ascii=False))

    return "\n".join(lines)


def default_runtime_root():
    """Return default isolated runtime directory outside REPO_ROOT on the same drive."""
    return staging.REPO_ROOT.parent / DEFAULT_RUNTIME_DIR_NAME


def runtime_subdirectories(runtime_root):
    root = Path(runtime_root).absolute()
    backup_root = root / "backups"
    staging_root = root / "staging"
    kpi_ledger_dir = root / "kpi_ledger"
    return {
        "RuntimeRoot": root,
        "BackupRoot": backup_root,
        "StagingRoot": staging_root,
        "KpiLedgerDir": kpi_ledger_dir,
        "KpiLedgerPath": kpi_ledger_dir / kpi_report.LEDGER_FILENAME,
    }


def _normalized_scan_roots(archive_root, training_scan_roots=None):
    if training_scan_roots is None:
        return (Path(archive_root),)
    if isinstance(training_scan_roots, (str, bytes, os.PathLike)):
        raise GuiExecutionError("training_scan_roots must be a sequence of directory paths")
    roots = tuple(Path(p) for p in training_scan_roots)
    if not roots:
        return (Path(archive_root),)
    return roots


def prepare_gui_snapshot_export(export_root, *, runtime_root, archive_root,
                                training_scan_roots, baseline_dir=DEFAULT_TREE.parent):
    """Resolve a committed pair and validate the explicitly chosen output root."""
    if not runtime_root or not archive_root or not export_root:
        raise GuiExecutionError("請指定歸檔、執行期及匯出目錄。")
    if training_scan_roots is None or isinstance(training_scan_roots, (str, bytes, os.PathLike)):
        raise GuiExecutionError("請明確提供額外訓練掃描目錄（沒有時提供空集合）。")
    arch = _root(archive_root)
    roots = tuple(dict.fromkeys((arch, *(_root(p) for p in training_scan_roots))))
    dest = staging._isolated_root(export_root, roots, arch)
    base = _root(baseline_dir)
    descriptor, _ = snapshot_exchange.resolve_effective_snapshot(base)
    body = descriptor["Snapshot"]
    if body["Source"] != "COMMITTED_JOURNAL_PAIR":
        raise GuiExecutionError("只允許匯出已提交的雙表版本。")
    # Also exclude the actual journal-owned backup, configured runtime and
    # baseline (which may be outside the repository in private test workspaces).
    protected = (base, Path(body["BackupPath"]).parent, Path(runtime_root).absolute(),
                 default_runtime_root())
    if any(staging._overlaps(dest, p) or staging._overlaps(dest.resolve(), p.resolve())
           for p in protected):
        raise GuiExecutionError("匯出目錄不可與基準表、備份或執行期目錄重疊。")
    return {
        "ExportRoot": dest, "ArchiveRoot": arch, "TrainingScanRoots": roots,
        "RuntimeRoot": Path(runtime_root).absolute(), "BaselineDirectory": base,
        "VersionId": body["VersionId"],
    }


def execute_gui_snapshot_export(plan, *, confirmed=False):
    """Recheck isolation and the confirmed pair version; never initialize or overwrite."""
    if not confirmed:
        raise GuiExecutionError("匯出須由使用者確認。")
    current = prepare_gui_snapshot_export(
        plan["ExportRoot"], runtime_root=plan["RuntimeRoot"],
        archive_root=plan["ArchiveRoot"], training_scan_roots=plan["TrainingScanRoots"],
        baseline_dir=plan["BaselineDirectory"],
    )
    if current["VersionId"] != plan["VersionId"]:
        raise GuiExecutionError("已提交雙表版本已變更，請重新檢查並確認。")
    return snapshot_exchange.export_frozen_snapshot(
        current["BaselineDirectory"], current["ExportRoot"],
        expected_version_id=plan["VersionId"],
        training_scan_roots=current["TrainingScanRoots"], archive_root=current["ArchiveRoot"],
    )


def _check_no_symlink_ancestors(path):
    """Ensure every existing ancestor of `path` (and `path` itself if present) is a plain dir."""
    abs_path = Path(path).absolute()
    if ".." in abs_path.parts:
        raise GuiExecutionError(f"路徑不可包含上層目錄穿越 (..)：{path}")
    for item in reversed((abs_path, *abs_path.parents)):
        if os.path.lexists(item):
            info = item.lstat()
            if (not stat.S_ISDIR(info.st_mode)
                    or stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                raise GuiExecutionError(f"路徑不可為檔案、符號連結或重解析點：{item}")
    return abs_path


def _nearest_existing_ancestor(path):
    cur = Path(path).absolute()
    for candidate in (cur, *cur.parents):
        if os.path.lexists(candidate):
            return candidate
    return cur


def _check_same_filesystem(path_or_ancestor, archive_root):
    if os.stat(path_or_ancestor).st_dev != os.stat(archive_root).st_dev:
        raise GuiExecutionError(
            "隔離暫存目錄與歸檔根目錄必須位於同一個磁碟區／檔案系統，"
            "才能保證核心原子不覆蓋目錄發布。\n"
            f"隔離目錄：{path_or_ancestor}\n歸檔根目錄：{archive_root}"
        )


def validate_runtime_root_isolated(
    runtime_root,
    *,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    baseline_dir=DEFAULT_TREE.parent,
    training_scan_roots=None,
):
    """Verify `runtime_root` is safely isolated outside REPO_ROOT, archive, baseline, and scan roots."""
    if not runtime_root:
        raise GuiExecutionError("請指定隔離備份／暫存目錄（須位於專案與歸檔目錄之外，且與歸檔同磁碟區）。")
    abs_runtime = _check_no_symlink_ancestors(runtime_root)
    arch = _root(archive_root)
    base = _root(baseline_dir)
    scan_roots = _normalized_scan_roots(arch, training_scan_roots)
    protected = [arch, base, staging.REPO_ROOT, *(_root(p) for p in scan_roots)]
    if os.path.lexists(DEFAULT_ARCHIVE_ROOT):
        try:
            protected.append(_root(DEFAULT_ARCHIVE_ROOT))
        except ValueError:
            protected.append(DEFAULT_ARCHIVE_ROOT.absolute())
    else:
        protected.append(DEFAULT_ARCHIVE_ROOT.absolute())

    for prot in protected:
        if (staging._overlaps(abs_runtime, prot)
                or staging._overlaps(abs_runtime.resolve(), prot.resolve())):
            raise GuiExecutionError(
                f"隔離備份／暫存目錄不可與專案目錄、歸檔根目錄、基準表目錄或訓練掃描根目錄重疊：{abs_runtime}"
            )
    _check_same_filesystem(_nearest_existing_ancestor(abs_runtime), arch)
    return runtime_subdirectories(abs_runtime)


def ensure_runtime_subdirectories(
    runtime_root,
    *,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    baseline_dir=DEFAULT_TREE.parent,
    training_scan_roots=None,
):
    """Create isolated runtime subdirectories ONLY after explicit user authorization."""
    paths = validate_runtime_root_isolated(
        runtime_root,
        archive_root=archive_root,
        baseline_dir=baseline_dir,
        training_scan_roots=training_scan_roots,
    )
    arch = _root(archive_root)
    for key in ("RuntimeRoot", "BackupRoot", "StagingRoot", "KpiLedgerDir"):
        target = paths[key]
        _check_no_symlink_ancestors(target)
        target.mkdir(parents=True, exist_ok=True)
        _real_directory(target)
    _check_same_filesystem(paths["StagingRoot"], arch)
    return paths


def initialize_baseline_runtime(
    runtime_root,
    *,
    baseline_dir=DEFAULT_TREE.parent,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    training_scan_roots=None,
    retain_versions=10,
    confirmed=False,
):
    """One-time safe baseline journal & retention initialization (zero CSV mutations).

    Backs up the untouched live baseline CSV pair into `<runtime_root>/backups`,
    claims exclusive backup-root ownership (`.atei-backup-owner.json`), and
    initializes `.atei-pair-state.json` and `.atei-backup-retention.json`.
    """
    if confirmed is not True:
        raise GuiExecutionError("初始化基準表交易日誌與初始備份必須經人工明確確認。")
    base_dir = _root(baseline_dir)
    arch = _root(archive_root)
    scan_roots = _normalized_scan_roots(arch, training_scan_roots)
    paths = ensure_runtime_subdirectories(
        runtime_root,
        archive_root=arch,
        baseline_dir=base_dir,
        training_scan_roots=scan_roots,
    )

    tree_path = base_dir / TREE_NAME
    class_path = base_dir / CLASS_NAME
    try:
        with pair_writer_lock(base_dir, timeout=LOCK_TIMEOUT_SECONDS) as lease:
            from taxonomy_review.paired_delta_plan import MAX_CSV_BYTES
            initial = make_pair_version(
                _read_plain(tree_path, MAX_CSV_BYTES),
                _read_plain(class_path, MAX_CSV_BYTES),
            )
            expected_hashes = {
                "base_tree": initial.tree_sha256,
                "base_class": initial.class_sha256,
            }
            pair = lease.capture_reviewed_pair(tree_path, class_path, expected_hashes)
            save_pair_version(
                pair,
                backup_root=paths["BackupRoot"],
                training_scan_roots=scan_roots,
                archive_root=arch,
            )
            pair_record = journal.initialize_journal(
                lease,
                paths["BackupRoot"],
                expected_hashes,
            )
            ret_record = retention.initialize_retention_policy(
                lease,
                expected_pair_state_id=pair_record["StateId"],
                retain=retain_versions,
            )
    except PairLockBusy as exc:
        raise GuiExecutionError(f"基準表目錄目前被其他程序鎖定，請稍後再試：{exc}") from exc

    return {
        "Status": "BASELINE_INITIALIZED",
        "BaselineDirectory": str(base_dir),
        "BackupRoot": str(paths["BackupRoot"]),
        "StagingRoot": str(paths["StagingRoot"]),
        "KpiLedgerDir": str(paths["KpiLedgerDir"]),
        "InitialVersionId": pair.version_id,
        "PairStateId": pair_record["StateId"],
        "RetentionStateId": ret_record["RetentionStateId"],
        "CsvFilesModified": False,
    }


def diagnose_for_gui(
    *,
    baseline_dir=DEFAULT_TREE.parent,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    training_scan_roots=None,
):
    """Strictly read-only unified transaction health report for the GUI."""
    base_dir = _root(baseline_dir)
    arch = _root(archive_root)
    scan_roots = _normalized_scan_roots(arch, training_scan_roots)
    return diag.diagnose_baseline_state(
        base_dir,
        training_scan_roots=scan_roots,
        archive_root=arch,
        timeout=0.0,
    )


def format_diagnostics_text(report):
    pair_j = report.get("PairJournal") or {}
    task_c = report.get("TaskCoordinator") or {}
    ret = report.get("BackupRetention") or {}
    owner = report.get("BackupOwner") or {}
    sidecars = report.get("SidecarsPresent") or {}

    overall = report.get("OverallStatus", "未知")
    backup_root = pair_j.get("BackupRoot") or owner.get("BackupRoot") or "（尚未初始化）"
    if overall == "LOCK_BUSY":
        lock_status = "鎖定忙碌中 (LOCK_BUSY)"
    elif sidecars.get(".atei-pair-writer.lock"):
        lock_status = "已建立鎖檔（目前閒置）"
    else:
        lock_status = "尚未建立鎖檔（未初始化唯讀狀態）"

    pair_status = pair_j.get("Status") or "尚未初始化"
    task_status = task_c.get("Status") or "尚未初始化"
    if not ret or not ret.get("Initialized"):
        ret_status = "尚未初始化"
    elif not ret.get("Valid", True):
        ret_status = "保留帳本異常"
    elif ret.get("SynchronizedWithCommittedGeneration"):
        ret_status = (
            f"已同步（保留上限 {ret.get('RetainCompleteVersions', '?')} 版，"
            f"已紀錄 {ret.get('HistoryLength', '?')} 筆）"
        )
    else:
        ret_status = "待與最新雙表世代同步"

    lines = [
        f"整體狀態：{overall}",
        f"基準目錄：{report.get('BaselineDirectory', '未知')}",
        f"已綁定備份目錄：{backup_root}",
        f"鎖定狀態：{lock_status}",
        f"雙表狀態：{pair_status}",
        f"任務協調狀態：{task_status}",
        f"保留帳本狀態：{ret_status}",
    ]
    rec_action = report.get("RecommendedAction")
    if rec_action:
        lines.append("\n【建議處置】")
        lines.append(f"- {rec_action}")
    errors = report.get("Errors") or []
    if errors:
        lines.append("\n【阻擋或異常項目】")
        for item in errors:
            if isinstance(item, dict):
                lines.append(
                    f"- [{item.get('Stage', '?')}] {item.get('ErrorType', 'Error')}: {item.get('Message', '')}"
                )
            else:
                lines.append(f"- {item}")
    lines.append("\n（本診斷完全唯讀，未建立鎖檔亦未修改任何資料。）")
    return "\n".join(lines)


def _format_health_errors(health):
    errors = health.get("Errors") or []
    parts = []
    for item in errors:
        if isinstance(item, dict):
            parts.append(f"[{item.get('Stage', '?')}] {item.get('ErrorType', 'Error')}: {item.get('Message', '')}")
        else:
            parts.append(str(item))
    return "\n".join(parts) or str(health.get("OverallStatus", "UNKNOWN"))


def _verify_bound_backup_root(recorded_backup, expected_backup_root):
    if not recorded_backup:
        raise GuiExecutionError("基準表交易日誌缺少已綁定的備份目錄，無法執行寫入。")
    if Path(recorded_backup).resolve() != Path(expected_backup_root).resolve():
        raise GuiExecutionError(
            "所選隔離目錄的備份路徑與基準表交易日誌已綁定的備份目錄不一致：\n"
            f"已綁定備份目錄：{recorded_backup}\n"
            f"目前選擇對應目錄：{expected_backup_root}\n"
            "請選回原隔離目錄（其 backups 子目錄須與已綁定路徑一致）。"
        )


def prepare_gui_commit_plan(
    stage1,
    stage2,
    stage3,
    *,
    domain,
    topic,
    task_date,
    runtime_root,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    baseline_dir=DEFAULT_TREE.parent,
    training_scan_roots=None,
):
    """Strictly read-only Phase 1 preflight for formal GUI execution.

    Never modifies baseline CSVs or `archive_root`. Returns either:
    - `INITIALIZATION_REQUIRED` (baseline not yet initialized with journal/backup)
    - `RECOVERY_REQUIRED` (interrupted transaction must be recovered first)
    - `READY_FOR_CONFIRMATION` (conflict-free preview bound to immutable IDs)
    """
    if not all((domain, topic, task_date)):
        raise GuiExecutionError("正式執行入庫必須填寫「領域」、「主題」與「任務日期 YYYYMMDD」。")
    _component(domain)
    _component(topic)
    _date(task_date)

    base_dir = _root(baseline_dir)
    arch = _root(archive_root)
    scan_roots = _normalized_scan_roots(arch, training_scan_roots)
    paths = validate_runtime_root_isolated(
        runtime_root,
        archive_root=arch,
        baseline_dir=base_dir,
        training_scan_roots=scan_roots,
    )

    health = diag.diagnose_baseline_state(
        base_dir,
        training_scan_roots=scan_roots,
        archive_root=arch,
        timeout=0.0,
    )
    overall = health["OverallStatus"]
    if overall == "UNINITIALIZED_READ_ONLY_BASELINE":
        return {
            "Status": "INITIALIZATION_REQUIRED",
            "Diagnostics": health,
            "RuntimePaths": {k: str(v) for k, v in paths.items()},
            "BaselineDirectory": str(base_dir),
            "ArchiveRoot": str(arch),
        }
    if overall == "RECOVERY_REQUIRED":
        return {
            "Status": "RECOVERY_REQUIRED",
            "Diagnostics": health,
            "RuntimePaths": {k: str(v) for k, v in paths.items()},
            "BaselineDirectory": str(base_dir),
            "ArchiveRoot": str(arch),
        }
    if overall not in ("HEALTHY_IDLE", "HEALTHY_PRUNE_ADVISORY", "RETENTION_SYNC_REQUIRED"):
        raise GuiExecutionError(
            f"基準表交易狀態不允許直接寫入（{overall}）：\n{_format_health_errors(health)}"
        )

    recorded_backup = (health.get("PairJournal") or {}).get("BackupRoot")
    _verify_bound_backup_root(recorded_backup, paths["BackupRoot"])

    staging_root = paths["StagingRoot"]
    if not staging_root.exists():
        raise GuiExecutionError(
            f"隔離暫存目錄尚未建立：{staging_root}\n"
            "請先建立該隔離目錄，或選取已完成初始化之隔離目錄。"
        )
    _real_directory(staging_root)
    _check_same_filesystem(staging_root, arch)

    tree_path = base_dir / TREE_NAME
    class_path = base_dir / CLASS_NAME
    review_report = task_review.preview_task(
        stage1, stage2, stage3, base_tree=tree_path, base_class=class_path
    )
    verification = review_report["Archive"]["ArchiveVerification"]
    archive_hashes = {
        k: verification[k]["ArchiveSha256"] for k in ("Stage1", "Stage2", "Stage3")
    }
    suggestions = classify_classtable_suggestions(review_report)
    if suggestions["RevisionRows"]:
        try:
            dest_preview = verify_member_destinations(
                stage1, stage2, stage3, domain, topic, task_date,
                archive_root=arch,
                expected_archive_hashes=archive_hashes,
                zip_payload_verified=bool(review_report["Archive"]["PayloadIntegrityVerified"]),
            )
            review_report["ArchiveDestination"] = {"Status": "DESTINATION_PREVIEW", **dest_preview}
        except (OSError, ValueError) as exc:
            review_report["ArchiveDestination"] = {
                "Status": "DESTINATION_REVIEW_REQUIRED",
                "Error": str(exc),
                "FilesModified": False,
                "Approved": False,
            }
        rev_count = len(suggestions["RevisionRows"])
        other_conflicts = [
            c for c in (review_report["TaxonomyDelta"].get("Conflicts") or [])
            if not (isinstance(c, dict) and c.get("Kind") == "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED")
        ]
        msg_lines = [
            f"偵測到 {rev_count} 筆「ClassTable_既有條目修訂建議.csv」，依純加法保護規則已阻擋正式入庫（未修改任何檔案）。",
        ]
        if suggestions["HighVolumeRevisions"]:
            msg_lines.append(
                f"⚠ 異常大量提醒：本次修訂建議高達 {rev_count} 筆（≥ {HIGH_VOLUME_SUGGESTION_THRESHOLD} 筆），請特別留意是否異常。"
            )
        if other_conflicts:
            msg_lines.append(
                f"⚠ 另偵測到 {len(other_conflicts)} 項其他分類／中繼資料衝突，請一併檢視「審核摘要」分頁。"
            )
        if review_report.get("ArchiveDestination", {}).get("Status") == "DESTINATION_REVIEW_REQUIRED":
            msg_lines.append("⚠ 歸檔目的路徑亦有異常，請一併檢視「歸檔位置預覽」分頁。")
        msg_lines.append("已將所有修訂明細展開於「ClassTable 建議與修訂」分頁，請人工審閱並處理完成後再重新執行。")
        raise GuiCommitBlockedByRevisionsError(
            "\n".join(msg_lines),
            report=review_report,
            revision_count=rev_count,
        )

    member_dest = verify_member_destinations(
        stage1, stage2, stage3, domain, topic, task_date,
        archive_root=arch,
        expected_archive_hashes=archive_hashes,
        zip_payload_verified=bool(review_report["Archive"]["PayloadIntegrityVerified"]),
    )
    path_plan = plan_archive_paths(
        stage1, stage2, stage3, domain, topic, task_date, archive_root=arch
    )

    try:
        with pair_writer_lock(base_dir, timeout=LOCK_TIMEOUT_SECONDS) as lease:
            pair_info = journal.inspect_journal(lease)
            _verify_bound_backup_root(pair_info["State"].get("BackupRoot"), paths["BackupRoot"])
            task_info = coord.inspect_task_state(lease)
            task_record = task_info["TaskState"]
            expected_task_state_id = task_record["TaskStateId"] if task_record is not None else None
            commit_preview = coord.preview_task_commit(
                lease,
                stage1,
                stage2,
                stage3,
                expected_pair_state_id=pair_info["StateId"],
                expected_task_state_id=expected_task_state_id,
                domain=domain,
                topic=topic,
                task_date=task_date,
                expected_task_preview_id=review_report["TaskPreviewId"],
                expected_path_preview_id=path_plan["PathPreviewId"],
                expected_archive_hashes=archive_hashes,
                staging_root=staging_root,
                training_scan_roots=scan_roots,
                archive_root=arch,
            )
    except PairLockBusy as exc:
        raise GuiExecutionError(f"基準表目錄目前被其他程序鎖定：{exc}") from exc

    review_report["ArchiveDestination"] = {"Status": "DESTINATION_PREVIEW", **member_dest}
    plan = {
        "Status": "READY_FOR_CONFIRMATION",
        "StagePaths": (str(Path(stage1)), str(Path(stage2)), str(Path(stage3))),
        "Domain": domain,
        "Topic": topic,
        "TaskDate": task_date,
        "ArchiveRoot": str(arch),
        "BaselineDirectory": str(base_dir),
        "TrainingScanRoots": [str(p) for p in scan_roots],
        "RuntimePaths": {k: str(v) for k, v in paths.items()},
        "ArchiveHashes": archive_hashes,
        "TaskReviewReport": review_report,
        "PathPlan": path_plan,
        "MemberDestination": member_dest,
        "TaskCommitPreview": commit_preview,
    }
    plan["ConfirmationText"] = format_commit_confirmation_text(plan)
    return plan


def format_commit_confirmation_text(plan):
    """Format a clear Traditional Chinese batch confirmation summary for human review."""
    preview = plan["TaskCommitPreview"]
    report = plan["TaskReviewReport"]
    delta = report["TaxonomyDelta"]
    suggestions = classify_classtable_suggestions(report)
    pairing = report.get("TaskPairing", {})
    coverage = report.get("CleaningCoverage", {})
    member_summary = plan["MemberDestination"].get("MemberSummary", {})
    mode_label = (
        "雙表增量更新 ＋ 三階段歸檔發布 (TAXONOMY_AND_ARCHIVE)"
        if preview["Mode"] == "TAXONOMY_AND_ARCHIVE"
        else "僅三階段歸檔發布，雙表零變更 (ARCHIVE_ONLY)"
    )
    new_meta_n = len(suggestions["NewNodeAdditions"])
    old_sup_n = len(suggestions["OldNodeSupplements"])
    lines = [
        "【正式執行入庫 — 最後人工確認摘要】",
        f"執行模式：{mode_label}",
        f"基準雙表目錄：{plan['BaselineDirectory']}",
        f"雙表自動備份目錄：{plan['RuntimePaths']['BackupRoot']}（寫入前必先備份原始雙表位元組）",
        f"歸檔目標目錄：{preview['TaskDirectory']}",
        "",
        "【雙表預期異動】",
        f"- TopicTree 新增關係：{len(delta['ProposedEdgeAdditions'])} 條（新節點 {len(delta['NewGraphNodes'])} 個）",
        f"- ClassTable 新增條目總計：{len(delta['ProposedMetadataAdditions'])} 筆"
        f"（新節點 {new_meta_n} 筆 ＋ 既有節點補充 {old_sup_n} 筆）",
        f"- 實際將改寫的基準檔：{', '.join(preview.get('FilesToUpdate', [])) or '（無，零改寫）'}",
    ]
    if old_sup_n:
        sample_labels = [label for label, _ in suggestions["OldNodeSupplements"][:8]]
        more = f"…等共 {old_sup_n} 筆（完整明細見「ClassTable 建議與修訂」分頁）" if old_sup_n > 8 else ""
        lines.append(
            f"- ⚠ 含「ClassTable_既有節點補充建議.csv」{old_sup_n} 筆（將一併寫入）："
            f"{', '.join(sample_labels)}{more}"
        )
        if suggestions["HighVolumeOldNodeSupplements"]:
            lines.append(
                f"- ⚠ 異常大量提醒：既有節點補充高達 {old_sup_n} 筆"
                f"（≥ {HIGH_VOLUME_SUGGESTION_THRESHOLD} 筆），請確認是否符合預期！"
            )
    lines.extend([
        "",
        "【三階段歸檔計畫】",
        f"- Stage 1 保留報告／CSV：{member_summary.get('Stage1KeptFiles', '?')} 檔（排除連結子樹 {member_summary.get('Stage1ExcludedFiles', '?')} 檔）",
        f"- Stage 2 保留原始 ZIP 不解壓縮（{report['Archive']['Stage2']['MemberFiles']} 個成員）",
        f"- Stage 3 解壓清整正文：{report['Archive']['Stage3']['LabelledTextFiles']} 篇（共 {member_summary.get('Stage3ExtractedFiles', '?')} 檔）",
        "",
        "【人工核對提醒】",
        f"- 任務配對狀態：{pairing.get('Status', 'UNKNOWN')}（既有紀錄僅供輔助，請確認三個 ZIP 屬同一任務）",
        f"- 清校覆蓋狀態：{coverage.get('Status', 'UNKNOWN')}",
    ])
    for warn in plan["MemberDestination"].get("Warnings", []):
        lines.append(f"- 歸檔路徑提醒：{warn}")
    lines.extend([
        "",
        "【不可變預覽綁定指紋】",
        f"- TaskCommitPreviewId：{preview['TaskCommitPreviewId']}",
        f"- PairStateId：{preview['PairStateId']}",
        f"- BaseVersionId：{preview['BaseVersionId']}",
        f"- CandidateVersionId：{preview['CandidateVersionId']}",
    ])
    return "\n".join(lines)


def execute_gui_commit_plan(plan, *, confirmed=False):
    """Phase 2: execute a previously previewed commit plan ONLY with explicit confirmation."""
    if confirmed is not True:
        raise GuiExecutionError("未收到明確人工確認，已中止寫入（零檔案異動）。")
    if not isinstance(plan, dict) or plan.get("Status") != "READY_FOR_CONFIRMATION":
        raise GuiExecutionError("無效的提交預覽計畫，請重新執行預覽檢查。")

    preview = plan["TaskCommitPreview"]
    confirmation = {
        "TaskCommitPreviewId": preview["TaskCommitPreviewId"],
        "PairStateId": preview["PairStateId"],
        "TaskStateId": preview["TaskStateId"],
        "Mode": preview["Mode"],
        "BaseVersionId": preview["BaseVersionId"],
        "CandidateVersionId": preview["CandidateVersionId"],
        "MaterializationId": preview["MaterializationId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskDirectory": preview["TaskDirectory"],
        "Decision": coord.CONFIRM_COMMIT_DECISION,
    }
    base_dir = Path(plan["BaselineDirectory"])
    arch = Path(plan["ArchiveRoot"])
    staging_root = Path(plan["RuntimePaths"]["StagingRoot"])
    scan_roots = tuple(Path(p) for p in plan["TrainingScanRoots"])
    s1, s2, s3 = plan["StagePaths"]

    try:
        with pair_writer_lock(base_dir, timeout=LOCK_TIMEOUT_SECONDS) as lease:
            commit_result = coord.commit_task(
                lease,
                s1,
                s2,
                s3,
                expected_pair_state_id=preview["PairStateId"],
                expected_task_state_id=preview["TaskStateId"],
                domain=plan["Domain"],
                topic=plan["Topic"],
                task_date=plan["TaskDate"],
                expected_task_preview_id=preview["TaskPreviewId"],
                expected_path_preview_id=preview["PathPreviewId"],
                expected_archive_hashes=plan["ArchiveHashes"],
                staging_root=staging_root,
                training_scan_roots=scan_roots,
                archive_root=arch,
                human_confirmation=confirmation,
            )
    except PairLockBusy as exc:
        raise GuiExecutionError(f"基準表目錄目前被其他程序鎖定：{exc}") from exc

    # Best-effort append to isolated durable KPI ledger; never fail an already-committed task.
    kpi_sync = {"Status": "SKIPPED_NO_LEDGER_DIR"}
    ledger_dir = Path(plan["RuntimePaths"]["KpiLedgerDir"])
    if ledger_dir.is_dir():
        delta = plan["TaskReviewReport"]["TaxonomyDelta"]
        stage3 = plan["TaskReviewReport"]["Archive"]["Stage3"]
        added_cats = len(delta["NewGraphNodes"])
        try:
            kpi_sync = kpi_report.append_kpi_ledger_entry(
                ledger_dir,
                training_scan_roots=scan_roots,
                archive_root=arch,
                domain=plan["Domain"],
                topic=plan["Topic"],
                task_date=plan["TaskDate"],
                added_edges=len(delta["ProposedEdgeAdditions"]),
                added_new_categories=added_cats,
                cleaned_articles=int(stage3["LabelledTextFiles"]),
                covered_labels=list(stage3.get("Labels", [])),
                pair_version_id=commit_result.get("CommittedVersionId"),
                task_preview_id=preview["TaskPreviewId"],
                notes=f"GUI formal commit ({commit_result['Mode']})",
            )
        except Exception as exc:  # noqa: BLE001
            kpi_sync = {"Status": "KPI_LEDGER_SYNC_ERROR", "Error": str(exc)}

    return {
        "Status": "COMMITTED",
        "CommitResult": commit_result,
        "KpiLedgerSync": kpi_sync,
        "TaskReviewReport": plan["TaskReviewReport"],
        "SummaryText": format_commit_result_text(plan, commit_result, kpi_sync),
    }


def format_commit_result_text(plan, commit_result, kpi_sync):
    delta = plan["TaskReviewReport"]["TaxonomyDelta"]
    suggestions = classify_classtable_suggestions(plan["TaskReviewReport"])
    ret_sync = commit_result.get("RetentionSync") or {}
    if ret_sync.get("Synchronized"):
        ret_label = "已同步"
    elif ret_sync.get("Error"):
        ret_label = f"同步警告（不影響已完成的入庫）：{ret_sync['Error']}"
    else:
        ret_label = "未初始化（已略過）"
    lines = [
        "正式執行入庫完成！",
        f"執行模式：{commit_result['Mode']}",
        f"任務歸檔目錄：{commit_result['ArchivePublication']['TaskDirectory']}",
        f"雙表提交版本 (CommittedVersionId)：{commit_result['CommittedVersionId']}",
        f"雙表世代 (Generation)：{commit_result.get('Generation', '-')}",
        f"原始雙表備份目錄：{plan['RuntimePaths']['BackupRoot']}",
        f"TopicTree 新增關係：{len(delta['ProposedEdgeAdditions'])} 條（新節點 {len(delta['NewGraphNodes'])} 個）",
        f"ClassTable 新增條目：{len(delta['ProposedMetadataAdditions'])} 筆"
        f"（新節點 {len(suggestions['NewNodeAdditions'])} 筆／既有節點補充 {len(suggestions['OldNodeSupplements'])} 筆）",
        f"Stage 3 清整正文：{plan['TaskReviewReport']['Archive']['Stage3']['LabelledTextFiles']} 篇",
        f"備份保留帳本同步：{ret_label}",
        f"KPI 持久化帳本同步：{kpi_sync.get('Status', 'N/A')}",
    ]
    if kpi_sync.get("LedgerPath"):
        lines.append(f"KPI 帳本路徑：{kpi_sync['LedgerPath']}")
    if kpi_sync.get("Error"):
        lines.append(f"KPI 帳本同步提醒（不影響已完成的入庫）：{kpi_sync['Error']}")
    return "\n".join(lines)


def prepare_gui_recovery_plan(
    *,
    runtime_root,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    baseline_dir=DEFAULT_TREE.parent,
    training_scan_roots=None,
):
    """Read-only Phase 1 crash-recovery preview for an interrupted task transaction."""
    base_dir = _root(baseline_dir)
    arch = _root(archive_root)
    scan_roots = _normalized_scan_roots(arch, training_scan_roots)
    paths = validate_runtime_root_isolated(
        runtime_root,
        archive_root=arch,
        baseline_dir=base_dir,
        training_scan_roots=scan_roots,
    )
    try:
        with pair_writer_lock(base_dir, timeout=LOCK_TIMEOUT_SECONDS) as lease:
            task_info = coord.inspect_task_state(lease)
            task_record = task_info["TaskState"]
            active = task_record["State"]["Active"] if task_record is not None else None
            if active is None:
                raise GuiExecutionError(
                    "目前沒有可由任務協調器自動復原的進行中任務；請檢視交易診斷詳情。"
                )
            recorded_staging = Path(active["StagingRoot"]).resolve()
            if paths["StagingRoot"].resolve() != recorded_staging:
                raise GuiExecutionError(
                    "所選隔離目錄與中斷交易所紀錄的暫存目錄不一致：\n"
                    f"中斷交易紀錄暫存目錄：{recorded_staging}\n"
                    f"目前對應暫存目錄：{paths['StagingRoot']}\n"
                    "請先切換回原隔離目錄後再執行復原。"
                )
            tx_id = active["TaskTransactionId"]
            rec_preview = coord.preview_task_recovery(
                lease,
                task_record["TaskStateId"],
                expected_task_transaction_id=tx_id,
            )
    except PairLockBusy as exc:
        raise GuiExecutionError(f"基準表目錄目前被其他程序鎖定：{exc}") from exc

    return {
        "Status": "RECOVERY_READY_FOR_CONFIRMATION",
        "BaselineDirectory": str(base_dir),
        "ArchiveRoot": str(arch),
        "TrainingScanRoots": [str(p) for p in scan_roots],
        "RuntimePaths": {k: str(v) for k, v in paths.items()},
        "RecoveryPreview": rec_preview,
        "ConfirmationText": (
            "【中斷交易復原確認】\n"
            f"任務交易 ID：{rec_preview['TaskTransactionId']}\n"
            f"目標歸檔目錄：{rec_preview['TaskDirectory']}\n"
            f"偵測到雙表狀態：{rec_preview['ObservedPairStatus']}\n"
            f"偵測到歸檔狀態：{rec_preview['ObservedArchiveStatus']}\n"
            f"預計復原動作：{rec_preview['Action']}\n"
            f"RecoveryPreviewId：{rec_preview['TaskRecoveryPreviewId']}\n"
        ),
    }


def execute_gui_recovery_plan(plan, *, confirmed=False):
    """Phase 2: execute a previously previewed task crash-recovery plan with explicit confirmation."""
    if confirmed is not True:
        raise GuiExecutionError("未收到明確人工確認，已中止復原。")
    if not isinstance(plan, dict) or plan.get("Status") != "RECOVERY_READY_FOR_CONFIRMATION":
        raise GuiExecutionError("無效的復原預覽計畫。")
    rec = plan["RecoveryPreview"]
    if rec.get("Action") == "ABORT_AND_ROLLBACK":
        decision = coord.CONFIRM_ABORT_RECOVERY_DECISION
    elif rec.get("Action") == "FINALIZE_PUBLISHED_TASK":
        decision = coord.CONFIRM_FINALIZE_RECOVERY_DECISION
    else:
        raise GuiExecutionError(f"不支援的復原動作：{rec.get('Action')}")
    confirmation = {
        "TaskRecoveryPreviewId": rec["TaskRecoveryPreviewId"],
        "TaskStateId": rec["TaskStateId"],
        "TaskTransactionId": rec["TaskTransactionId"],
        "ObservedPairStatus": rec["ObservedPairStatus"],
        "ObservedArchiveStatus": rec["ObservedArchiveStatus"],
        "Action": rec["Action"],
        "Decision": decision,
    }
    base_dir = Path(plan["BaselineDirectory"])
    arch = Path(plan["ArchiveRoot"])
    staging_root = Path(plan["RuntimePaths"]["StagingRoot"])
    scan_roots = tuple(Path(p) for p in plan["TrainingScanRoots"])
    try:
        with pair_writer_lock(base_dir, timeout=LOCK_TIMEOUT_SECONDS) as lease:
            result = coord.recover_pending_task(
                lease,
                rec["TaskStateId"],
                expected_task_transaction_id=rec["TaskTransactionId"],
                staging_root=staging_root,
                training_scan_roots=scan_roots,
                archive_root=arch,
                human_confirmation=confirmation,
            )
    except PairLockBusy as exc:
        raise GuiExecutionError(f"基準表目錄目前被其他程序鎖定：{exc}") from exc
    return {"Status": "RECOVERED", "RecoveryResult": result}
