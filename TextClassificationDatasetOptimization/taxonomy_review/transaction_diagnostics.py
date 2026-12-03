"""Strictly read-only unified diagnostics for ATEI transaction & backup state.

Inspects a canonical baseline directory across:
- Compatibility CSV pair (`2-1.TopicTree_old.csv`, `2-2.ClassTable_old.csv`)
- Pair transaction journal (`.atei-pair-state.json`)
- Coordinated task journal (`.atei-task-state.json`)
- Exclusive backup-root ownership marker (`.atei-backup-owner.json`)
- Durable backup retention ledger (`.atei-backup-retention.json`)
- Bounded read-only backup inventory (`paired_backup_inventory`)
- Optional read-only prune advisory (`preview_backup_pruning`)

Safety invariants:
- NEVER creates `.atei-pair-writer.lock` or any other file (opens an existing
  lock inode without `O_CREAT`; if no lock exists, never touches disk).
- NEVER modifies baseline CSVs, journals, backups, or archive directories.
- Safe to run directly against an uninitialized production baseline directory.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import time

from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_backup_inventory as inv
from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _root
from taxonomy_review.class_table_metadata import DEFAULT_TREE
from taxonomy_review.paired_writer_lock import (
    LOCK_NAME, MAX_WAIT_SECONDS, POLL_SECONDS, PairLockBusy, PairLockError,
    PairWriterLease, _check_identity, _directory, _regular, _try_lock, _unlock,
)

SIDECARS = (
    LOCK_NAME,
    journal.STATE_NAME,
    coord.TASK_STATE_NAME,
    retention.RETENTION_STATE_NAME,
)
OK_STATUSES = (
    "UNINITIALIZED_READ_ONLY_BASELINE",
    "HEALTHY_IDLE",
    "HEALTHY_PRUNE_ADVISORY",
)


def _error_item(stage, exc):
    return {"Stage": stage, "ErrorType": type(exc).__name__, "Message": str(exc)}


@contextmanager
def _existing_writer_lock(directory, *, timeout=0.0):
    """Acquire an ALREADY-EXISTING writer lock inode without O_CREAT."""
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or not 0 <= timeout <= MAX_WAIT_SECONDS):
        raise PairLockError("timeout must be finite and between 0 and 60 seconds")
    path = directory / LOCK_NAME
    try:
        previous = path.lstat()
    except FileNotFoundError:
        raise FileNotFoundError("persistent writer lock file does not exist") from None
    if not _regular(previous):
        raise PairLockError("unsafe existing lock file")
    flags = (os.O_RDWR | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOINHERIT", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(path, flags)
    acquired = False
    lease = None
    owner = os.getpid()
    try:
        os.set_inheritable(fd, False)
        _check_identity(path, fd)
        if not os.path.samestat(previous, os.fstat(fd)):
            raise PairLockError("lock file replaced while opening")
        deadline = time.monotonic() + timeout
        while True:
            _check_identity(path, fd)
            acquired = _try_lock(fd)
            if acquired:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PairLockBusy("another ATEI writer owns the baseline lock")
            time.sleep(min(POLL_SECONDS, remaining))
        _check_identity(path, fd)
        lease = PairWriterLease(directory, fd)
        yield lease
    finally:
        if lease is not None:
            lease._active = False
        try:
            if acquired and owner == os.getpid():
                _unlock(fd)
        finally:
            os.close(fd)


def _inspect_live_pair_readonly(directory):
    tree_path = directory / store.TREE_NAME
    class_path = directory / store.CLASS_NAME
    for path in (tree_path, class_path):
        info = path.lstat()
        if not _regular(info):
            raise store.PairVersionError(f"baseline must be a plain single-link file: {path.name}")
    first = (
        store._read_plain(tree_path, store.MAX_CSV_BYTES),
        store._read_plain(class_path, store.MAX_CSV_BYTES),
    )
    pair = store.make_pair_version(*first)
    second = (
        store._read_plain(tree_path, store.MAX_CSV_BYTES),
        store._read_plain(class_path, store.MAX_CSV_BYTES),
    )
    if first != second:
        raise store.PairVersionError("baseline pair changed during read-only inspection")
    return {
        "VersionId": pair.version_id,
        "TreeSha256": pair.tree_sha256,
        "ClassSha256": pair.class_sha256,
        "TreeBytes": len(pair.tree_bytes),
        "ClassBytes": len(pair.class_bytes),
    }


def _base_report(directory, present):
    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_TRANSACTION_DIAGNOSTICS",
        "BaselineDirectory": str(directory),
        "OverallStatus": "INTEGRITY_STOP",
        "SidecarsPresent": dict(present),
        "LivePair": None,
        "PairJournal": None,
        "TaskCoordinator": None,
        "BackupOwner": None,
        "BackupRetention": None,
        "BackupInventory": None,
        "PruneAdvisory": None,
        "RecoveryRequired": False,
        "RecommendedAction": None,
        "Errors": [],
        "FilesModified": False,
        "LockFileCreated": False,
        "RetentionPruned": False,
        "PowerLossDurabilityVerified": False,
        "Approved": False,
    }


def _diagnose_uninitialized(directory, present):
    report = _base_report(directory, present)
    try:
        report["LivePair"] = _inspect_live_pair_readonly(directory)
    except (ValueError, OSError) as exc:
        report["Errors"].append(_error_item("live_pair", exc))
        report["OverallStatus"] = "INTEGRITY_STOP"
        return report
    report["OverallStatus"] = "UNINITIALIZED_READ_ONLY_BASELINE"
    return report


def _diagnose_locked(lease, present, *, training_scan_roots, archive_root):
    report = _base_report(lease.directory, present)
    has_pair = os.path.lexists(lease.directory / journal.STATE_NAME)
    has_task = os.path.lexists(lease.directory / coord.TASK_STATE_NAME)
    has_ret = os.path.lexists(lease.directory / retention.RETENTION_STATE_NAME)
    report["SidecarsPresent"] = {
        LOCK_NAME: True,
        journal.STATE_NAME: has_pair,
        coord.TASK_STATE_NAME: has_task,
        retention.RETENTION_STATE_NAME: has_ret,
    }

    if not has_pair:
        if has_task or has_ret:
            report["Errors"].append({
                "Stage": "sidecar_consistency",
                "ErrorType": "ConsistencyError",
                "Message": "task or retention sidecar present without pair journal",
            })
            report["OverallStatus"] = "INTEGRITY_STOP"
            return report
        return _diagnose_uninitialized(lease.directory, report["SidecarsPresent"])

    try:
        task_info = coord.inspect_task_state(lease)
    except (ValueError, OSError) as exc:
        report["Errors"].append(_error_item("pair_and_task", exc))
        report["OverallStatus"] = "INTEGRITY_STOP"
        return report

    pair_info = task_info["PairState"]
    pair_body = pair_info["State"]
    pair_diag = pair_info["Diagnosis"]
    report["PairJournal"] = {
        "StateId": pair_info["StateId"],
        "BackupRoot": pair_body["BackupRoot"],
        "Generation": pair_body["Generation"],
        "Revision": pair_body["Revision"],
        "CommittedVersionId": pair_body["CommittedVersionId"],
        "HasPending": pair_body["Pending"] is not None,
        "Status": pair_diag["Status"],
        "CompatibilityFiles": dict(pair_diag["CompatibilityFiles"]),
        "RecoveryRequired": pair_diag["RecoveryRequired"],
    }
    task_state = task_info["TaskState"]
    report["TaskCoordinator"] = {
        "Initialized": task_state is not None,
        "TaskStateId": None if task_state is None else task_state["TaskStateId"],
        "Status": task_info["Status"],
        "HasActive": False if task_state is None else task_state["State"]["Active"] is not None,
        "ObservedArchiveStatus": task_info.get("ObservedArchiveStatus"),
        "StagingWorkDirExists": task_info.get("StagingWorkDirExists"),
        "RecoveryRequired": task_info["RecoveryRequired"],
        "RecommendedAction": task_info["RecommendedAction"],
    }
    report["RecoveryRequired"] = bool(task_info["RecoveryRequired"])
    report["RecommendedAction"] = task_info["RecommendedAction"]

    backup_root_str = pair_body["BackupRoot"]
    owner_verified = False
    try:
        backup_root = _root(backup_root_str).resolve(strict=True)
        if str(backup_root) != backup_root_str:
            raise journal.JournalError("backup root identity changed")
        owner = journal.verify_backup_owner(lease, backup_root)
        owner_verified = True
        report["BackupOwner"] = {
            "Verified": True,
            "OwnerMarkerId": owner["OwnerMarkerId"],
            "BackupRoot": str(backup_root),
        }
    except (ValueError, OSError) as exc:
        report["BackupOwner"] = {"Verified": False, "BackupRoot": backup_root_str}
        report["Errors"].append(_error_item("backup_owner", exc))
        backup_root = None

    retention_record = None
    retention_sync = False
    protected_ids = {pair_body["CommittedVersionId"]}
    if pair_body["Pending"] is not None:
        protected_ids.add(pair_body["Pending"]["CandidateVersionId"])
    retain_target = store.DEFAULT_RETAIN_COMPLETE_VERSIONS

    try:
        retention_record = retention._read_state(lease, missing_ok=True)
    except (ValueError, OSError) as exc:
        report["BackupRetention"] = {"Initialized": True, "Valid": False}
        report["Errors"].append(_error_item("backup_retention", exc))
    else:
        if retention_record is None:
            report["BackupRetention"] = {
                "Initialized": False,
                "Valid": True,
                "SynchronizedWithCommittedGeneration": False,
            }
        else:
            ret_body = retention_record["State"]
            latest = ret_body["CommittedHistory"][-1]
            retention_sync = (
                latest["Generation"] == pair_body["Generation"]
                and latest["VersionId"] == pair_body["CommittedVersionId"]
            )
            retain_target = ret_body["RetainCompleteVersions"]
            protected_ids.update(
                retention._compute_protected_versions(ret_body, pair_body["CommittedVersionId"])
            )
            report["BackupRetention"] = {
                "Initialized": True,
                "Valid": True,
                "RetentionStateId": retention_record["RetentionStateId"],
                "Revision": ret_body["Revision"],
                "RetainCompleteVersions": ret_body["RetainCompleteVersions"],
                "HistoryLength": len(ret_body["CommittedHistory"]),
                "LatestHistoryGeneration": latest["Generation"],
                "LatestHistoryVersionId": latest["VersionId"],
                "SynchronizedWithCommittedGeneration": retention_sync,
                "PinnedVersionIds": list(ret_body["PinnedVersionIds"]),
                "PrunedCount": len(ret_body["PrunedVersionIds"]),
                "LastPrune": ret_body["LastPrune"],
            }
            if ret_body["BackupRoot"] != backup_root_str:
                report["Errors"].append({
                    "Stage": "backup_retention",
                    "ErrorType": "RetentionError",
                    "Message": "backup root mismatch between pair journal and retention state",
                })

    if backup_root is not None:
        try:
            inventory = inv.inspect_backup_inventory(
                backup_root,
                protected_version_ids=sorted(protected_ids),
                retain=retain_target,
            )
            unrecognized = [
                name for name in inventory["UnrecognizedEntries"]
                if not (owner_verified and name == journal.BACKUP_OWNER_NAME)
            ]
            report["BackupInventory"] = {
                "VerifiedCount": inventory["VerifiedCount"],
                "ProtectedVersionIds": list(inventory["ProtectedVersionIds"]),
                "ProtectedVersionsNotVerified": list(inventory["ProtectedVersionsNotVerified"]),
                "RetentionTarget": inventory["RetentionTarget"],
                "CountAboveTarget": inventory["CountAboveTarget"],
                "Issues": list(inventory["Issues"]),
                "UnrecognizedEntries": unrecognized,
            }
            if inventory["ProtectedVersionsNotVerified"]:
                report["Errors"].append({
                    "Stage": "backup_inventory",
                    "ErrorType": "BackupInventoryError",
                    "Message": "protected backup version missing or failed verification",
                })
            if any(item["Kind"] == "CASE_COLLISION" for item in inventory["Issues"]):
                report["Errors"].append({
                    "Stage": "backup_inventory",
                    "ErrorType": "BackupInventoryError",
                    "Message": "backup directory case collision detected",
                })
        except (ValueError, OSError) as exc:
            report["Errors"].append(_error_item("backup_inventory", exc))

    idle_clean = (
        not report["Errors"]
        and not report["RecoveryRequired"]
        and pair_diag["Status"] == "COMMITTED_PAIR_INTACT"
        and (task_state is None or task_state["State"]["Active"] is None)
    )

    if training_scan_roots is not None and backup_root is not None and not report["Errors"]:
        try:
            staging._isolated_root(backup_root, training_scan_roots, archive_root)
        except (ValueError, OSError) as exc:
            report["Errors"].append(_error_item("backup_isolation", exc))

    if (idle_clean and not report["Errors"]
            and retention_record is not None and retention_sync
            and training_scan_roots is not None):
        try:
            advisory = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=pair_info["StateId"],
                expected_retention_state_id=retention_record["RetentionStateId"],
                training_scan_roots=training_scan_roots,
                archive_root=archive_root,
            )
            report["PruneAdvisory"] = {
                "PrunePreviewId": advisory["PrunePreviewId"],
                "VersionsToPrune": list(advisory["VersionsToPrune"]),
                "PruneCandidateCount": len(advisory["VersionsToPrune"]),
                "UntrackedVerifiedVersions": list(advisory["UntrackedVerifiedVersions"]),
                "RequiresExplicitConfirmation": True,
                "FilesDeleted": False,
            }
        except (ValueError, OSError) as exc:
            report["Errors"].append(_error_item("prune_advisory", exc))

    # Classify overall status deterministically.
    if report["Errors"]:
        report["OverallStatus"] = "INTEGRITY_STOP"
    elif pair_diag["Status"] in ("STOP_COMMITTED_PAIR_DIVERGED", "STOP_UNKNOWN_COMPATIBILITY_CONTENT"):
        report["OverallStatus"] = "INTEGRITY_STOP"
    elif task_info["Status"] in ("STOP_MANUAL_INTERVENTION_REQUIRED", "STOP_ARCHIVE_MISMATCH"):
        report["OverallStatus"] = "INTEGRITY_STOP"
    elif report["RecoveryRequired"]:
        report["OverallStatus"] = "RECOVERY_REQUIRED"
    elif retention_record is not None and not retention_sync:
        report["OverallStatus"] = "RETENTION_SYNC_REQUIRED"
    elif (report["PruneAdvisory"] is not None
          and report["PruneAdvisory"]["PruneCandidateCount"] > 0):
        report["OverallStatus"] = "HEALTHY_PRUNE_ADVISORY"
    else:
        report["OverallStatus"] = "HEALTHY_IDLE"
    return report


def diagnose_baseline_state(baseline_dir=DEFAULT_TREE.parent, *,
                            training_scan_roots=None,
                            archive_root=DEFAULT_ARCHIVE_ROOT,
                            timeout=0.0):
    """Strictly read-only health diagnosis for an ATEI baseline directory."""
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or not 0 <= timeout <= MAX_WAIT_SECONDS):
        raise PairLockError("timeout must be finite and between 0 and 60 seconds")
    directory = _directory(baseline_dir)
    present = {name: os.path.lexists(directory / name) for name in SIDECARS}

    if not present[LOCK_NAME]:
        if any(present[name] for name in SIDECARS if name != LOCK_NAME):
            report = _base_report(directory, present)
            report["Errors"].append({
                "Stage": "writer_lock",
                "ErrorType": "ConsistencyError",
                "Message": "ATEI state sidecars present without persistent writer lock file",
            })
            report["OverallStatus"] = "INTEGRITY_STOP"
            return report
        return _diagnose_uninitialized(directory, present)

    try:
        with _existing_writer_lock(directory, timeout=timeout) as lease:
            return _diagnose_locked(
                lease,
                present,
                training_scan_roots=training_scan_roots,
                archive_root=archive_root,
            )
    except PairLockBusy as exc:
        report = _base_report(directory, present)
        report["OverallStatus"] = "LOCK_BUSY"
        report["Errors"].append(_error_item("writer_lock", exc))
        return report
    except (FileNotFoundError, PairLockError, OSError) as exc:
        report = _base_report(directory, present)
        report["OverallStatus"] = "INTEGRITY_STOP"
        report["Errors"].append(_error_item("writer_lock", exc))
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only diagnostics for ATEI transaction journals and backup health."
    )
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_TREE.parent)
    parser.add_argument("--training-scan-root", action="append", dest="training_scan_roots",
                        type=Path, default=None)
    parser.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    parser.add_argument("--timeout", type=float, default=0.0)
    args = parser.parse_args(argv)
    try:
        report = diagnose_baseline_state(
            args.baseline_dir,
            training_scan_roots=args.training_scan_roots,
            archive_root=args.archive_root,
            timeout=args.timeout,
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["OverallStatus"] in OK_STATUSES else 2


if __name__ == "__main__":
    raise SystemExit(main())
