"""Internal pair-only forward commit engine with explicit human confirmation.

No GUI/CLI apply, archive publication, backup pruning, or production baseline
writes. Callers must hold the canonical directory's cooperative writer lease,
separately establish that archive publication is not being coordinated here,
present the read-only commit preview, and supply explicit confirmation bound
to the exact preview, state, versions, materialization, and task preview IDs.
Assumes cooperating local writers; actual power-loss durability is not verified.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile

from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review.archive_staging import _isolated_root
from taxonomy_review.paired_candidate_materialization import materialize_candidate_pair
from taxonomy_review.paired_version_store import (
    CLASS_NAME, TREE_NAME, load_pair_version, save_pair_version,
)
from taxonomy_review.paired_writer_lock import _regular


class CommitError(ValueError):
    pass


NAMES = (TREE_NAME, CLASS_NAME)
CONFIRM_DECISION = "CONFIRM_COMMIT_CANDIDATE_PAIR"


def _snapshot_base(lease, record, base):
    """Verify journal is unchanged and live files still match exact committed bytes."""
    if journal._expected(lease, record["StateId"]) != record:
        raise CommitError("journal changed during commit inspection")
    live = tuple(journal._live_bytes(lease, name) for name in NAMES)
    if live != tuple(journal._live_bytes(lease, name) for name in NAMES):
        raise CommitError("compatibility files changed during commit inspection")
    if live != (base.tree_bytes, base.class_bytes):
        raise CommitError("live compatibility pair diverged from committed version")
    return live


def _snapshot_pending(lease, pending_record, base, candidate):
    """Reject stale pending journal and any unknown or mutating live content."""
    if journal._expected(lease, pending_record["StateId"]) != pending_record:
        raise CommitError("journal changed during pair commit")
    live = tuple(journal._live_bytes(lease, name) for name in NAMES)
    if live != tuple(journal._live_bytes(lease, name) for name in NAMES):
        raise CommitError("compatibility files changed during pair commit")
    for value, old, new in zip(live, (base.tree_bytes, base.class_bytes),
                               (candidate.tree_bytes, candidate.class_bytes)):
        if value is None or (value != old and value != new):
            raise CommitError("missing or unknown compatibility content during pair commit")
    return live


def _replace_committed_file(lease, index, desired, expected_live, pending_record, base, candidate):
    """Stage, fsync, verify, and atomically replace one compatibility CSV."""
    name = NAMES[index]
    target = lease.directory / name
    fd, temporary = tempfile.mkstemp(prefix=".atei-pair-commit-", suffix=".tmp",
                                     dir=lease.directory)
    draft = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(desired)
            handle.flush()
            os.fsync(handle.fileno())
        if journal._read_plain(draft, journal.MAX_CSV_BYTES) != desired:
            raise CommitError("staged commit bytes differ")
        if _snapshot_pending(lease, pending_record, base, candidate) != expected_live:
            raise CommitError("compatibility files changed before replacement")
        info = target.lstat()
        if not _regular(info):
            raise CommitError("unsafe commit target")
        if os.name == "posix":
            os.chmod(draft, stat.S_IMODE(info.st_mode))
        lease.check()
        os.replace(draft, target)
        journal._sync_directory(lease.directory)
        expected_after = list(expected_live)
        expected_after[index] = desired
        if _snapshot_pending(lease, pending_record, base, candidate) != tuple(expected_after):
            raise CommitError("updated compatibility pair changed")
        return tuple(expected_after)
    finally:
        draft.unlink(missing_ok=True)


def _build_commit_preview(lease, expected_state_id, candidate_bytes, expected_review, *,
                          expected_task_preview_id, expected_materialization_id=None,
                          cleaned_labels=None, pair_only_no_publication=False):
    if pair_only_no_publication is not True:
        raise CommitError("pair-only commit requires confirmed no archive publication")
    task_preview_id = journal._id(expected_task_preview_id)
    if expected_materialization_id is not None:
        expected_materialization_id = journal._id(expected_materialization_id)
    record = journal._expected(lease, expected_state_id)
    body = record["State"]
    if body["Pending"] is not None:
        raise CommitError("unresolved pending transaction exists; recover before committing")
    diagnosis = journal._diagnose(lease, body)
    if diagnosis["Status"] != "COMMITTED_PAIR_INTACT":
        raise CommitError("committed pair diverged; refusing commit")
    base, _ = journal._load_versions(body)
    live = _snapshot_base(lease, record, base)
    mat_report, candidate = materialize_candidate_pair(
        base, candidate_bytes, expected_review, cleaned_labels=cleaned_labels)
    if (expected_materialization_id is not None
            and mat_report["MaterializationId"] != expected_materialization_id):
        raise CommitError("materialization identity mismatch")
    if mat_report["NoChanges"] or candidate.version_id == base.version_id:
        raise CommitError("no-change candidate pair requires archive-only orchestration")
    files_to_update = [
        name for name, old, new in zip(
            NAMES, (base.tree_bytes, base.class_bytes),
            (candidate.tree_bytes, candidate.class_bytes))
        if old != new
    ]
    proposal = {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_PAIR_COMMIT_PREVIEW",
        "StateId": record["StateId"],
        "BaselineDirectory": body["BaselineDirectory"],
        "BackupRoot": body["BackupRoot"],
        "CurrentGeneration": body["Generation"],
        "CurrentRevision": body["Revision"],
        "BaseVersionId": base.version_id,
        "CandidateVersionId": candidate.version_id,
        "MaterializationId": mat_report["MaterializationId"],
        "TaskPreviewId": task_preview_id,
        "BaseFiles": {TREE_NAME: base.tree_sha256, CLASS_NAME: base.class_sha256},
        "CandidateFiles": {TREE_NAME: candidate.tree_sha256, CLASS_NAME: candidate.class_sha256},
        "FilesToUpdate": files_to_update,
        "AddedRows": dict(mat_report["AddedRows"]),
        "Action": "COMMIT_CANDIDATE_PAIR",
        "PairOnlyNoPublication": True,
        "ArchivePublicationCheckedByEngine": False,
        "Approved": False,
        "CommittedGeneration": False,
        "FilesModified": False,
    }
    proposal["CommitPreviewId"] = journal._digest(["ATEI_PAIR_COMMIT_PREVIEW_V1", proposal])
    return record, base, candidate, mat_report, live, proposal


def preview_pair_commit(lease, expected_state_id, candidate_bytes, expected_review, *,
                        expected_task_preview_id, expected_materialization_id=None,
                        cleaned_labels=None, pair_only_no_publication=False):
    """Read-only commit preview; writes nothing and implies no consent."""
    _, _, _, _, _, proposal = _build_commit_preview(
        lease, expected_state_id, candidate_bytes, expected_review,
        expected_task_preview_id=expected_task_preview_id,
        expected_materialization_id=expected_materialization_id,
        cleaned_labels=cleaned_labels,
        pair_only_no_publication=pair_only_no_publication,
    )
    return proposal


def commit_candidate_pair(lease, expected_state_id, candidate_bytes, expected_review, *,
                          expected_task_preview_id, training_scan_roots,
                          archive_root=DEFAULT_ARCHIVE_ROOT,
                          expected_materialization_id=None, cleaned_labels=None,
                          pair_only_no_publication=False, human_confirmation=None):
    """Back up candidate, record pending intent, update changed CSVs, and commit.

    Explicit pair-only assertion and separate human confirmation matching the
    current preview are required before any backup, journal, or CSV write.
    This local API cannot authenticate an operator or verify archive status.
    If interrupted after preparing the journal, the pending state remains
    recoverable via paired_rollback_recovery. No backup pruning is performed.
    """
    record, base, candidate, mat_report, live, proposal = _build_commit_preview(
        lease, expected_state_id, candidate_bytes, expected_review,
        expected_task_preview_id=expected_task_preview_id,
        expected_materialization_id=expected_materialization_id,
        cleaned_labels=cleaned_labels,
        pair_only_no_publication=pair_only_no_publication,
    )
    required = {
        "CommitPreviewId": proposal["CommitPreviewId"],
        "StateId": record["StateId"],
        "BaseVersionId": base.version_id,
        "CandidateVersionId": candidate.version_id,
        "MaterializationId": mat_report["MaterializationId"],
        "TaskPreviewId": proposal["TaskPreviewId"],
        "Decision": CONFIRM_DECISION,
    }
    if not isinstance(human_confirmation, dict) or human_confirmation != required:
        raise CommitError("explicit human confirmation for current commit preview required")

    backup_root = record["State"]["BackupRoot"]
    _isolated_root(backup_root, training_scan_roots, archive_root)
    if load_pair_version(backup_root, base.version_id) != base:
        raise CommitError("committed base backup verification failed")

    backup_result = save_pair_version(
        candidate, backup_root=backup_root,
        training_scan_roots=training_scan_roots, archive_root=archive_root)
    if load_pair_version(backup_root, candidate.version_id) != candidate:
        raise CommitError("candidate backup verification failed")

    if _snapshot_base(lease, record, base) != live:
        raise CommitError("live compatibility pair changed after confirmation")

    pending = journal.prepare_transaction(
        lease, record["StateId"],
        candidate_version_id=candidate.version_id,
        task_preview_id=proposal["TaskPreviewId"],
        materialization_id=mat_report["MaterializationId"],
    )
    tx_id = pending["State"]["Pending"]["TransactionId"]

    updated = []
    for index, desired in enumerate((candidate.tree_bytes, candidate.class_bytes)):
        if live[index] == desired:
            continue
        live = _replace_committed_file(
            lease, index, desired, live, pending, base, candidate)
        updated.append(NAMES[index])

    committed = journal.resolve_transaction(
        lease, pending["StateId"], disposition="COMMITTED")
    return {
        "Status": "PAIR_COMMIT_COMPLETE",
        "State": committed,
        "TransactionId": tx_id,
        "BaseVersionId": base.version_id,
        "CommittedVersionId": candidate.version_id,
        "Generation": committed["State"]["Generation"],
        "MaterializationId": mat_report["MaterializationId"],
        "TaskPreviewId": proposal["TaskPreviewId"],
        "CommitPreviewId": proposal["CommitPreviewId"],
        "UpdatedFiles": updated,
        "AddedRows": mat_report["AddedRows"],
        "CandidateBackupPath": backup_result["BackupPath"],
        "CandidateBackupCreated": backup_result["BackupCreated"],
        "ConfirmationMatched": True,
        "RetentionPruned": False,
        "ArchivePublicationCheckedByEngine": False,
        "ArchiveFilesModified": False,
        "PowerLossDurabilityVerified": False,
        "Approved": False,
    }
