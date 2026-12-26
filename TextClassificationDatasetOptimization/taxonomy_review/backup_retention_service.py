"""ATEI-003 human-confirmed backup retention management service.

Provides strict two-phase (`prepare_*` read-only preflight -> human confirmation ->
`execute_*` locked re-verification) wrappers over `paired_backup_retention.py` for:
- Pin / unpin verified backup versions
- Adjust `RetainCompleteVersions` cap (never deletes backups)
- Synchronize the retention ledger with the latest committed generation
- Confirmed pruning of verified obsolete committed backups

Safety guarantees:
- All `prepare_*` functions are strictly read-only and acquire ONLY the existing
  no-create writer lock (`transaction_diagnostics._existing_writer_lock`).
- Never calls `pair_writer_lock` (which uses `O_CREAT`) and never initializes an
  uninitialized baseline.
- Every `execute_*` function requires strict `confirmed is True`, re-acquires the
  existing writer lock, re-verifies idle intact state + verified `BackupOwner` +
  exact `PairStateId` and `RetentionStateId`, and delegates directly to
  `paired_backup_retention.py`.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path

from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review import transaction_diagnostics as diag_mod
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _root
from taxonomy_review.class_table_metadata import DEFAULT_TREE


class BackupRetentionServiceError(ValueError):
    """Raised when backup retention preflight or confirmed execution cannot proceed."""


def _require_confirmed(confirmed) -> None:
    if confirmed is not True:
        raise BackupRetentionServiceError("此操作須經明確人工勾選確認（confirmed=True）才能執行。")


def _require_nonblank_path(value, label: str) -> Path | str:
    if isinstance(value, str):
        if not value.strip():
            raise BackupRetentionServiceError(f"{label} 不可為空白字串。")
        return value
    if isinstance(value, os.PathLike):
        raw = os.fspath(value)
        if not raw or (isinstance(raw, str) and not raw.strip()):
            raise BackupRetentionServiceError(f"{label} 不可為空白路徑。")
        return value
    raise BackupRetentionServiceError(f"{label} 必須為有效路徑。")


def _validate_baseline_dir(baseline_dir: Path | str) -> Path:
    checked = _require_nonblank_path(baseline_dir, "baseline_dir")
    try:
        _root(checked)
        return diag_mod._directory(checked)
    except (ValueError, OSError) as exc:
        raise BackupRetentionServiceError(f"無法存取基準表目錄：{baseline_dir}（{exc}）") from exc


def _validate_version_id(version_id: str, label: str = "VersionId") -> str:
    if not isinstance(version_id, str) or not store.VERSION.fullmatch(version_id):
        raise BackupRetentionServiceError(f"{label} 必須為 64 位元小寫十六進位字串。")
    return version_id


def _validate_retain(retain, label: str = "保留上限") -> int:
    if type(retain) is not int or not 1 <= retain <= 512:
        raise BackupRetentionServiceError(f"{label}必須為介於 1 與 512 之間的整數。")
    return retain


def _require_plan(plan, expected_action: str) -> dict:
    if (not isinstance(plan, dict)
            or plan.get("Status") != "READY_FOR_CONFIRMATION"
            or plan.get("Action") != expected_action):
        raise BackupRetentionServiceError(
            f"無效或尚未通過預覽的確認計畫（預期 Action={expected_action}）。"
        )
    for key in ("BaselineDirectory",):
        if key not in plan:
            raise BackupRetentionServiceError(f"確認計畫缺少必要欄位：{key}")
        _require_nonblank_path(plan[key], key)
    for key in ("PairStateId", "RetentionStateId"):
        if key not in plan:
            raise BackupRetentionServiceError(f"確認計畫缺少必要欄位：{key}")
        _validate_version_id(plan[key], key)

    if expected_action in ("PIN", "UNPIN"):
        if "VersionId" not in plan:
            raise BackupRetentionServiceError("確認計畫缺少必要欄位：VersionId")
        _validate_version_id(plan["VersionId"], "VersionId")
    elif expected_action == "SET_RETAIN":
        for key in ("CurrentRetain", "NewRetain"):
            if key not in plan:
                raise BackupRetentionServiceError(f"確認計畫缺少必要欄位：{key}")
            _validate_retain(plan[key], key)
    elif expected_action == "PRUNE":
        for key in ("ArchiveRoot", "TrainingScanRoots", "CommittedVersionId", "PrunePreviewId", "VersionsToPrune"):
            if key not in plan:
                raise BackupRetentionServiceError(f"確認計畫缺少必要欄位：{key}")
        _require_nonblank_path(plan["ArchiveRoot"], "ArchiveRoot")
        _validate_version_id(plan["CommittedVersionId"], "CommittedVersionId")
        _validate_version_id(plan["PrunePreviewId"], "PrunePreviewId")
        raw_roots = plan["TrainingScanRoots"]
        if not isinstance(raw_roots, (list, tuple)):
            raise BackupRetentionServiceError("確認計畫欄位 TrainingScanRoots 必須為路徑序列。")
        to_prune = plan["VersionsToPrune"]
        if not isinstance(to_prune, (list, tuple)) or not to_prune:
            raise BackupRetentionServiceError("確認計畫欄位 VersionsToPrune 必須為非空清單。")
        seen = set()
        for vid in to_prune:
            _validate_version_id(vid, "VersionsToPrune 項目")
            if vid in seen:
                raise BackupRetentionServiceError("確認計畫欄位 VersionsToPrune 不可包含重複版本。")
            seen.add(vid)
    return plan


@contextmanager
def _open_existing_lock(base_dir: Path):
    if not os.path.lexists(base_dir / diag_mod.LOCK_NAME):
        if any(
            os.path.lexists(base_dir / name)
            for name in diag_mod.SIDECARS
            if name != diag_mod.LOCK_NAME
        ):
            raise BackupRetentionServiceError(
                "基準目錄存在交易狀態檔但缺少寫入鎖檔，已拒絕備份保留管理。"
            )
        raise BackupRetentionServiceError(
            "基準目錄尚未初始化交易日誌與備份保留帳本，無法執行備份保留管理。"
        )
    try:
        with diag_mod._existing_writer_lock(base_dir, timeout=0.0) as lease:
            yield lease
    except diag_mod.PairLockBusy as exc:
        raise BackupRetentionServiceError(
            "目前有另一個 ATEI 寫入／復原交易正在持有基準目錄鎖，請稍後再試。"
        ) from exc
    except (FileNotFoundError, diag_mod.PairLockError, OSError) as exc:
        raise BackupRetentionServiceError(f"基準目錄寫入鎖異常：{exc}") from exc


def _require_healthy_retention_context(
    lease,
    *,
    expected_pair_state_id: str | None = None,
    expected_retention_state_id: str | None = None,
    require_expected_ids: bool = False,
):
    if require_expected_ids:
        _validate_version_id(expected_pair_state_id, "PairStateId")
        _validate_version_id(expected_retention_state_id, "RetentionStateId")
    task_info = coord.inspect_task_state(lease)
    pair_info = task_info["PairState"]
    pair_body = pair_info["State"]
    pair_diag = pair_info["Diagnosis"]
    if pair_diag["Status"] != "COMMITTED_PAIR_INTACT" or pair_body["Pending"] is not None:
        raise BackupRetentionServiceError(
            f"基準表目前非閒置完整狀態（{pair_diag['Status']}），已拒絕備份保留異動。"
        )
    if task_info["RecoveryRequired"]:
        raise BackupRetentionServiceError("偵測到未完成或須復原的交易，請先執行復原。")
    task_state = task_info["TaskState"]
    if task_state is not None and task_state["State"]["Active"] is not None:
        raise BackupRetentionServiceError("目前仍有進行中的任務交易，已拒絕備份保留異動。")

    backup_root_str = pair_body["BackupRoot"]
    backup_root = _root(backup_root_str).resolve(strict=True)
    if str(backup_root) != backup_root_str:
        raise BackupRetentionServiceError("已綁定備份目錄路徑身分已變更。")
    journal.verify_backup_owner(lease, backup_root)

    ret_record = retention.inspect_retention_policy(lease)
    if ret_record["State"]["BackupRoot"] != backup_root_str:
        raise BackupRetentionServiceError("備份保留帳本與雙表交易日誌的備份目錄不一致。")

    if expected_pair_state_id is not None and pair_info["StateId"] != expected_pair_state_id:
        raise BackupRetentionServiceError("基準表交易狀態已變更，請重新預覽並確認。")
    if (expected_retention_state_id is not None
            and ret_record["RetentionStateId"] != expected_retention_state_id):
        raise BackupRetentionServiceError("備份保留帳本狀態已變更，請重新預覽並確認。")
    return pair_info, ret_record, backup_root


def _normalize_prune_scan_roots(
    archive_root: Path | str,
    training_scan_roots,
) -> tuple[Path, tuple[Path, ...]]:
    arch_raw = _require_nonblank_path(archive_root, "archive_root")
    if not Path(arch_raw).is_absolute():
        raise BackupRetentionServiceError("archive_root 必須為絕對路徑。")
    if training_scan_roots is None or isinstance(training_scan_roots, (str, bytes, os.PathLike)):
        raise BackupRetentionServiceError(
            "請明確提供 training_scan_roots（路徑序列；無額外掃描目錄時請傳入空集合）。"
        )
    try:
        _root(arch_raw)
        arch = diag_mod._directory(arch_raw)
        roots = [arch]
        for item in training_scan_roots:
            checked = _require_nonblank_path(item, "training_scan_roots 項目")
            if not Path(checked).is_absolute():
                raise BackupRetentionServiceError(f"額外訓練掃描根目錄必須為絕對路徑：{checked}")
            _root(checked)
            resolved = diag_mod._directory(checked)
            if resolved not in roots:
                roots.append(resolved)
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, TypeError) as exc:
        raise BackupRetentionServiceError(f"無效的歸檔或訓練掃描根目錄：{exc}") from exc
    return arch, tuple(roots)


def prepare_pin_backup_plan(
    version_id: str,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
) -> dict:
    """Strictly read-only preflight plan to pin a verified backup version."""
    vid = _validate_version_id(version_id)
    base_dir = _validate_baseline_dir(baseline_dir)
    try:
        with _open_existing_lock(base_dir) as lease:
            pair_info, ret_record, backup_root = _require_healthy_retention_context(lease)
            store.load_pair_version(backup_root, vid)
            ret_body = ret_record["State"]
            if vid in ret_body["PinnedVersionIds"]:
                return {
                    "Status": "ALREADY_PINNED",
                    "Action": "PIN",
                    "BaselineDirectory": str(base_dir),
                    "BackupRoot": str(backup_root),
                    "PairStateId": pair_info["StateId"],
                    "RetentionStateId": ret_record["RetentionStateId"],
                    "VersionId": vid,
                }
            text = (
                "預計操作：釘選備份版本（加入保留保護，避免日後裁剪刪除）\n\n"
                f"基準目錄：{base_dir}\n"
                f"備份目錄：{backup_root}\n"
                f"目標 VersionId：{vid}\n"
                f"目前保留上限：{ret_body['RetainCompleteVersions']} 版\n"
                f"目前釘選數量：{len(ret_body['PinnedVersionIds'])} 版 → "
                f"{len(ret_body['PinnedVersionIds']) + 1} 版\n\n"
                "此操作只更新 .atei-backup-retention.json，不會修改 CSV 或刪除任何備份檔。"
            )
            return {
                "Status": "READY_FOR_CONFIRMATION",
                "Action": "PIN",
                "BaselineDirectory": str(base_dir),
                "BackupRoot": str(backup_root),
                "PairStateId": pair_info["StateId"],
                "RetentionStateId": ret_record["RetentionStateId"],
                "VersionId": vid,
                "ConfirmationText": text,
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"無法準備釘選計畫：{exc}") from exc


def execute_pin_backup_plan(plan: dict, *, confirmed: bool = False) -> dict:
    _require_confirmed(confirmed)
    checked = _require_plan(plan, "PIN")
    base_dir = _validate_baseline_dir(checked["BaselineDirectory"])
    vid = _validate_version_id(checked["VersionId"])
    try:
        with _open_existing_lock(base_dir) as lease:
            _require_healthy_retention_context(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                require_expected_ids=True,
            )
            updated = retention.pin_backup_version(
                lease,
                expected_retention_state_id=checked["RetentionStateId"],
                version_id=vid,
            )
            return {"Status": "PINNED", "VersionId": vid, "RetentionState": updated}
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"執行釘選失敗：{exc}") from exc


def prepare_unpin_backup_plan(
    version_id: str,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
) -> dict:
    """Strictly read-only preflight plan to remove a backup version pin."""
    vid = _validate_version_id(version_id)
    base_dir = _validate_baseline_dir(baseline_dir)
    try:
        with _open_existing_lock(base_dir) as lease:
            pair_info, ret_record, backup_root = _require_healthy_retention_context(lease)
            ret_body = ret_record["State"]
            if vid not in ret_body["PinnedVersionIds"]:
                return {
                    "Status": "NOT_PINNED",
                    "Action": "UNPIN",
                    "BaselineDirectory": str(base_dir),
                    "BackupRoot": str(backup_root),
                    "PairStateId": pair_info["StateId"],
                    "RetentionStateId": ret_record["RetentionStateId"],
                    "VersionId": vid,
                }
            text = (
                "預計操作：取消釘選備份版本\n\n"
                f"基準目錄：{base_dir}\n"
                f"備份目錄：{backup_root}\n"
                f"目標 VersionId：{vid}\n"
                f"目前釘選數量：{len(ret_body['PinnedVersionIds'])} 版 → "
                f"{len(ret_body['PinnedVersionIds']) - 1} 版\n\n"
                "重要說明：取消釘選「不會」立即刪除任何備份檔；"
                "只更新 .atei-backup-retention.json。若該版本超出保留上限且非目前提交世代，"
                "日後仍須透過「裁剪過期備份…」並再次人工確認才會刪除。"
            )
            return {
                "Status": "READY_FOR_CONFIRMATION",
                "Action": "UNPIN",
                "BaselineDirectory": str(base_dir),
                "BackupRoot": str(backup_root),
                "PairStateId": pair_info["StateId"],
                "RetentionStateId": ret_record["RetentionStateId"],
                "VersionId": vid,
                "ConfirmationText": text,
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"無法準備取消釘選計畫：{exc}") from exc


def execute_unpin_backup_plan(plan: dict, *, confirmed: bool = False) -> dict:
    _require_confirmed(confirmed)
    checked = _require_plan(plan, "UNPIN")
    base_dir = _validate_baseline_dir(checked["BaselineDirectory"])
    vid = _validate_version_id(checked["VersionId"])
    try:
        with _open_existing_lock(base_dir) as lease:
            _require_healthy_retention_context(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                require_expected_ids=True,
            )
            updated = retention.unpin_backup_version(
                lease,
                expected_retention_state_id=checked["RetentionStateId"],
                version_id=vid,
            )
            return {"Status": "UNPINNED", "VersionId": vid, "RetentionState": updated}
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"執行取消釘選失敗：{exc}") from exc


def prepare_set_retain_count_plan(
    retain: int,
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
) -> dict:
    """Strictly read-only preflight plan to update `RetainCompleteVersions`."""
    new_retain = _validate_retain(retain)
    base_dir = _validate_baseline_dir(baseline_dir)
    try:
        with _open_existing_lock(base_dir) as lease:
            pair_info, ret_record, backup_root = _require_healthy_retention_context(lease)
            current = ret_record["State"]["RetainCompleteVersions"]
            if new_retain == current:
                return {
                    "Status": "NO_CHANGE",
                    "Action": "SET_RETAIN",
                    "BaselineDirectory": str(base_dir),
                    "BackupRoot": str(backup_root),
                    "PairStateId": pair_info["StateId"],
                    "RetentionStateId": ret_record["RetentionStateId"],
                    "CurrentRetain": current,
                    "NewRetain": new_retain,
                }
            text = (
                "預計操作：調整完整備份保留上限\n\n"
                f"基準目錄：{base_dir}\n"
                f"備份目錄：{backup_root}\n"
                f"目前保留上限：{current} 版\n"
                f"調整後保留上限：{new_retain} 版\n\n"
                "重要說明：調整保留上限「不會」刪除任何既有備份檔；"
                "只更新 .atei-backup-retention.json。實際刪除仍須透過「裁剪過期備份…」並再次人工確認。"
            )
            return {
                "Status": "READY_FOR_CONFIRMATION",
                "Action": "SET_RETAIN",
                "BaselineDirectory": str(base_dir),
                "BackupRoot": str(backup_root),
                "PairStateId": pair_info["StateId"],
                "RetentionStateId": ret_record["RetentionStateId"],
                "CurrentRetain": current,
                "NewRetain": new_retain,
                "ConfirmationText": text,
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"無法準備保留上限調整計畫：{exc}") from exc


def execute_set_retain_count_plan(plan: dict, *, confirmed: bool = False) -> dict:
    _require_confirmed(confirmed)
    checked = _require_plan(plan, "SET_RETAIN")
    base_dir = _validate_baseline_dir(checked["BaselineDirectory"])
    new_retain = _validate_retain(checked["NewRetain"])
    try:
        with _open_existing_lock(base_dir) as lease:
            _, ret_record, _ = _require_healthy_retention_context(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                require_expected_ids=True,
            )
            actual_retain = ret_record["State"]["RetainCompleteVersions"]
            if checked["CurrentRetain"] != actual_retain:
                raise BackupRetentionServiceError(
                    f"目前保留上限已變更（計畫預期 {checked['CurrentRetain']} 版，實際 {actual_retain} 版），請重新預覽並確認。"
                )
            updated = retention.set_retain_count(
                lease,
                expected_retention_state_id=checked["RetentionStateId"],
                retain=new_retain,
            )
            return {
                "Status": "RETAIN_COUNT_UPDATED",
                "PreviousRetain": checked["CurrentRetain"],
                "NewRetain": new_retain,
                "RetentionState": updated,
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"執行保留上限調整失敗：{exc}") from exc


def prepare_sync_retention_plan(
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
) -> dict:
    """Strictly read-only preflight plan to sync retention ledger with committed generation."""
    base_dir = _validate_baseline_dir(baseline_dir)
    try:
        with _open_existing_lock(base_dir) as lease:
            pair_info, ret_record, backup_root = _require_healthy_retention_context(lease)
            pair_body = pair_info["State"]
            ret_body = ret_record["State"]
            latest = ret_body["CommittedHistory"][-1]
            committed_gen = pair_body["Generation"]
            committed_vid = pair_body["CommittedVersionId"]
            if (latest["Generation"] == committed_gen
                    and latest["VersionId"] == committed_vid):
                return {
                    "Status": "ALREADY_SYNCHRONIZED",
                    "Action": "SYNC_RETENTION",
                    "BaselineDirectory": str(base_dir),
                    "BackupRoot": str(backup_root),
                    "PairStateId": pair_info["StateId"],
                    "RetentionStateId": ret_record["RetentionStateId"],
                    "CommittedGeneration": committed_gen,
                    "CommittedVersionId": committed_vid,
                    "LatestHistoryGeneration": latest["Generation"],
                }
            if committed_gen <= latest["Generation"]:
                raise BackupRetentionServiceError(
                    "提交世代小於或衝突於保留帳本最新紀錄，已拒絕同步。"
                )
            store.load_pair_version(backup_root, committed_vid)
            text = (
                "預計操作：同步備份保留帳本至最新已提交雙表世代\n\n"
                f"基準目錄：{base_dir}\n"
                f"備份目錄：{backup_root}\n"
                f"帳本最新紀錄：Generation {latest['Generation']}（{latest['VersionId'][:16]}…）\n"
                f"現行已提交世代：Generation {committed_gen}（{committed_vid[:16]}…）\n\n"
                "此操作只將最新已驗證世代附加寫入 .atei-backup-retention.json，"
                "不會修改基準 CSV 或刪除任何備份檔。"
            )
            return {
                "Status": "READY_FOR_CONFIRMATION",
                "Action": "SYNC_RETENTION",
                "BaselineDirectory": str(base_dir),
                "BackupRoot": str(backup_root),
                "PairStateId": pair_info["StateId"],
                "RetentionStateId": ret_record["RetentionStateId"],
                "CommittedGeneration": committed_gen,
                "CommittedVersionId": committed_vid,
                "LatestHistoryGeneration": latest["Generation"],
                "ConfirmationText": text,
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"無法準備保留帳本同步計畫：{exc}") from exc


def execute_sync_retention_plan(plan: dict, *, confirmed: bool = False) -> dict:
    _require_confirmed(confirmed)
    checked = _require_plan(plan, "SYNC_RETENTION")
    base_dir = _validate_baseline_dir(checked["BaselineDirectory"])
    try:
        with _open_existing_lock(base_dir) as lease:
            _require_healthy_retention_context(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                require_expected_ids=True,
            )
            updated = retention.record_committed_version(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
            )
            return {"Status": "RETENTION_SYNCHRONIZED", "RetentionState": updated}
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"執行保留帳本同步失敗：{exc}") from exc


def prepare_prune_backups_plan(
    *,
    baseline_dir: Path | str = DEFAULT_TREE.parent,
    archive_root: Path | str = DEFAULT_ARCHIVE_ROOT,
    training_scan_roots,
) -> dict:
    """Strictly read-only preflight plan to prune verified obsolete committed backups."""
    base_dir = _validate_baseline_dir(baseline_dir)
    arch, scan_roots = _normalize_prune_scan_roots(archive_root, training_scan_roots)
    try:
        with _open_existing_lock(base_dir) as lease:
            pair_info, ret_record, backup_root = _require_healthy_retention_context(lease)
            proposal = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=pair_info["StateId"],
                expected_retention_state_id=ret_record["RetentionStateId"],
                training_scan_roots=scan_roots,
                archive_root=arch,
            )
            to_prune = list(proposal["VersionsToPrune"])
            if not to_prune:
                return {
                    "Status": "NO_PRUNE_CANDIDATES",
                    "Action": "PRUNE",
                    "BaselineDirectory": str(base_dir),
                    "BackupRoot": str(backup_root),
                    "ArchiveRoot": str(arch),
                    "TrainingScanRoots": [str(p) for p in scan_roots],
                    "PairStateId": pair_info["StateId"],
                    "RetentionStateId": ret_record["RetentionStateId"],
                    "PrunePreviewId": proposal["PrunePreviewId"],
                    "VersionsToPrune": [],
                    "ProtectedVersionIds": list(proposal["ProtectedVersionIds"]),
                    "UntrackedVerifiedVersions": list(proposal["UntrackedVerifiedVersions"]),
                }

            hashes = proposal.get("PruneFileSha256") or {}
            lines = [
                "⚠ 警告：確認後將永久刪除下列已驗證且超出保留上限的過期備份檔！",
                "",
                f"基準目錄：{base_dir}",
                f"備份目錄：{backup_root}",
                f"受保護訓練掃描根目錄（共 {len(scan_roots)} 個）：",
                *[f"  - {p}" for p in scan_roots],
                f"PrunePreviewId：{proposal['PrunePreviewId']}",
                "",
                f"【即將刪除之備份檔案（共 {len(to_prune)} 個）】",
            ]
            for idx, vid in enumerate(to_prune, 1):
                sha = hashes.get(vid, "未知")
                lines.append(f"  {idx}. pair-{vid}.zip")
                lines.append(f"     SHA256：{sha}")
            protected = list(proposal["ProtectedVersionIds"])
            lines.extend(["", f"【受保護保留、絕不刪除（共 {len(protected)} 個）】"])
            for vid in protected:
                lines.append(f"  - pair-{vid}.zip")
            untracked = list(proposal["UntrackedVerifiedVersions"])
            if untracked:
                lines.extend([
                    "",
                    f"【未列管已驗證備份（永不自動刪除，共 {len(untracked)} 個）】",
                    *[f"  - pair-{vid}.zip" for vid in untracked],
                ])
            lines.extend([
                "",
                "其他未識別檔案與基準 CSV 絕不會被觸動。刪除後無法從此工具復原，請務必逐筆核對。",
            ])
            return {
                "Status": "READY_FOR_CONFIRMATION",
                "Action": "PRUNE",
                "BaselineDirectory": str(base_dir),
                "BackupRoot": str(backup_root),
                "ArchiveRoot": str(arch),
                "TrainingScanRoots": [str(p) for p in scan_roots],
                "PairStateId": pair_info["StateId"],
                "RetentionStateId": ret_record["RetentionStateId"],
                "CommittedVersionId": proposal["CommittedVersionId"],
                "PrunePreviewId": proposal["PrunePreviewId"],
                "VersionsToPrune": to_prune,
                "ProtectedVersionIds": protected,
                "UntrackedVerifiedVersions": untracked,
                "Proposal": proposal,
                "ConfirmationText": "\n".join(lines),
            }
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"無法準備備份裁剪計畫：{exc}") from exc


def execute_prune_backups_plan(plan: dict, *, confirmed: bool = False) -> dict:
    _require_confirmed(confirmed)
    checked = _require_plan(plan, "PRUNE")
    base_dir = _validate_baseline_dir(checked["BaselineDirectory"])
    arch, scan_roots = _normalize_prune_scan_roots(
        checked["ArchiveRoot"],
        checked["TrainingScanRoots"],
    )
    try:
        with _open_existing_lock(base_dir) as lease:
            _require_healthy_retention_context(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                require_expected_ids=True,
            )
            current = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                training_scan_roots=scan_roots,
                archive_root=arch,
            )
            if (current["PrunePreviewId"] != checked["PrunePreviewId"]
                    or current["CommittedVersionId"] != checked["CommittedVersionId"]
                    or list(current["VersionsToPrune"]) != list(checked["VersionsToPrune"])):
                raise BackupRetentionServiceError(
                    "裁剪預覽狀態或候選清單已變更，已拒絕刪除；請重新預覽並確認。"
                )
            human_confirmation = {
                "PrunePreviewId": checked["PrunePreviewId"],
                "PairStateId": checked["PairStateId"],
                "RetentionStateId": checked["RetentionStateId"],
                "CommittedVersionId": checked["CommittedVersionId"],
                "VersionsToPrune": list(checked["VersionsToPrune"]),
                "Decision": retention.CONFIRM_PRUNE_DECISION,
            }
            return retention.prune_old_backups(
                lease,
                expected_pair_state_id=checked["PairStateId"],
                expected_retention_state_id=checked["RetentionStateId"],
                training_scan_roots=scan_roots,
                archive_root=arch,
                human_confirmation=human_confirmation,
            )
    except BackupRetentionServiceError:
        raise
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        raise BackupRetentionServiceError(f"執行過期備份裁剪失敗：{exc}") from exc
