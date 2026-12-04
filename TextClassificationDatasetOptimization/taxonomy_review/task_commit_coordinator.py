"""Internal coordinated full-task commit and crash-recovery engine.

Coordinates paired taxonomy baseline updates and isolated same-filesystem
three-stage archive publication under one cooperative `PairWriterLease`, one
durable coordinator journal (`.atei-task-state.json`, Git ignored), one
read-only batch preview (`TaskCommitPreviewId`), and one explicit human batch
confirmation (`Decision == "CONFIRM_COMMIT_TASK"`).

Supports both:
- `TAXONOMY_AND_ARCHIVE`: additive paired CSV update + atomic archive publish.
- `ARCHIVE_ONLY`: no taxonomy additions (`NoChanges == True`), verifying
  `COMMITTED_PAIR_INTACT` under lock and publishing the three-stage archive.

No GUI/CLI apply, backup pruning, cross-repo sync, or production baseline /
`ChatGPT提供/` mutations here. Local APIs cannot authenticate an operator;
portable Windows directory fsync and real power-loss durability are not
verified.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from taxonomy_review import archive_publication as pub
from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_rollback_recovery as pair_rollback
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_review
from taxonomy_review import task_zip_plan as zp
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, _component, _date, _root, plan_archive_paths,
)
from taxonomy_review.paired_candidate_materialization import materialize_candidate_pair
from taxonomy_review.paired_version_store import (
    CLASS_NAME, TREE_NAME, _read_plain, load_pair_version, save_pair_version,
)
from taxonomy_review.paired_writer_lock import _regular

TASK_STATE_NAME = ".atei-task-state.json"
MAX_TASK_STATE_BYTES = 32768
MAX_TASK_REVISION = 10**12

CONFIRM_COMMIT_DECISION = "CONFIRM_COMMIT_TASK"
CONFIRM_ABORT_RECOVERY_DECISION = "CONFIRM_ABORT_AND_ROLLBACK_TASK"
CONFIRM_FINALIZE_RECOVERY_DECISION = "CONFIRM_FINALIZE_PUBLISHED_TASK"

MODES = ("TAXONOMY_AND_ARCHIVE", "ARCHIVE_ONLY")
PHASES = ("PREPARED", "PAIR_WRITTEN", "ARCHIVE_PUBLISHED")
NAMES = (TREE_NAME, CLASS_NAME)


class TaskCommitError(ValueError):
    pass


def _task_state_bytes(body):
    return journal._canonical({"TaskStateId": journal._digest(body), "State": body})


def _task_tx_id(baseline_dir, prepared_revision, active_fields):
    return journal._digest([
        "ATEI_TASK_TRANSACTION_V1",
        baseline_dir,
        prepared_revision,
        active_fields["Mode"],
        active_fields["TaskPreviewId"],
        active_fields["PathPreviewId"],
        active_fields["MaterializationId"],
        active_fields["TaskCommitPreviewId"],
        active_fields["PairStateId"],
        active_fields["BaseVersionId"],
        active_fields["CandidateVersionId"],
        active_fields["ArchiveRoot"],
        active_fields["TaskDirectory"],
        active_fields["StagingWorkDir"],
        active_fields["StagingWorkDev"],
        active_fields["StagingWorkIno"],
        active_fields["StagingToken"],
        active_fields["ManifestSha256"],
    ])


def _validate_active(active, baseline_dir, current_revision):
    keys = {
        "TaskTransactionId", "PreparedRevision", "Mode", "Phase",
        "TaskPreviewId", "PathPreviewId", "MaterializationId",
        "TaskCommitPreviewId", "PairStateId", "PairTransactionId",
        "BaseVersionId", "CandidateVersionId", "ArchiveRoot", "Domain",
        "Topic", "TaskDate", "TaskDirectory", "StagingRoot",
        "StagingWorkDir", "StagedPayloadDir", "StagingWorkDev",
        "StagingWorkIno", "StagingToken", "ManifestSha256",
        "FileCount", "TotalBytes",
    }
    if not isinstance(active, dict) or set(active) != keys:
        raise TaskCommitError("invalid active task transaction schema")
    if active["Mode"] not in MODES or active["Phase"] not in PHASES:
        raise TaskCommitError("invalid active task mode or phase")
    prep_rev = active["PreparedRevision"]
    if type(prep_rev) is not int or not 0 <= prep_rev <= current_revision:
        raise TaskCommitError("invalid prepared revision")
    for field in (
        "TaskTransactionId", "TaskPreviewId", "PathPreviewId",
        "MaterializationId", "TaskCommitPreviewId", "PairStateId",
        "BaseVersionId", "CandidateVersionId", "StagingToken", "ManifestSha256",
    ):
        journal._id(active[field])
    if active["Mode"] == "ARCHIVE_ONLY":
        if active["PairTransactionId"] is not None:
            raise TaskCommitError("archive-only task must not carry a pair transaction ID")
        if active["CandidateVersionId"] != active["BaseVersionId"]:
            raise TaskCommitError("archive-only task must keep base version ID")
    else:
        journal._id(active["PairTransactionId"])
        if active["CandidateVersionId"] == active["BaseVersionId"]:
            raise TaskCommitError("taxonomy task must advance version ID")
    for path_field in ("ArchiveRoot", "TaskDirectory", "StagingRoot",
                       "StagingWorkDir", "StagedPayloadDir"):
        if not isinstance(active[path_field], str) or not Path(active[path_field]).is_absolute():
            raise TaskCommitError(f"invalid active task path field: {path_field}")
    domain = _component(active["Domain"])
    topic = _component(active["Topic"])
    task_date = _date(active["TaskDate"])
    expected_task_dir = str(Path(active["ArchiveRoot"]) / domain / topic / task_date)
    if active["TaskDirectory"] != expected_task_dir:
        raise TaskCommitError("active task directory disagrees with destination components")
    if (type(active["StagingWorkDev"]) is not int or active["StagingWorkDev"] < 0
            or type(active["StagingWorkIno"]) is not int or active["StagingWorkIno"] < 0):
        raise TaskCommitError("invalid active staging directory identity")
    if (type(active["FileCount"]) is not int or active["FileCount"] < 0
            or type(active["TotalBytes"]) is not int or active["TotalBytes"] < 0):
        raise TaskCommitError("invalid active task manifest counts")
    if active["TaskTransactionId"] != _task_tx_id(baseline_dir, prep_rev, active):
        raise TaskCommitError("active task transaction identity mismatch")


def _validate_task_body(body, lease):
    keys = {"SchemaVersion", "BaselineDirectory", "Revision", "Active", "LastResolved"}
    if (not isinstance(body, dict) or set(body) != keys
            or type(body["SchemaVersion"]) is not int or body["SchemaVersion"] != 1):
        raise TaskCommitError("unsupported task coordinator state schema")
    if body["BaselineDirectory"] != str(lease.directory):
        raise TaskCommitError("task state belongs to another baseline directory")
    revision = body["Revision"]
    if type(revision) is not int or not 0 <= revision <= MAX_TASK_REVISION:
        raise TaskCommitError("invalid task coordinator revision")
    if body["Active"] is not None:
        _validate_active(body["Active"], body["BaselineDirectory"], revision)
    last = body["LastResolved"]
    if last is not None:
        last_keys = {"TaskTransactionId", "Mode", "Disposition", "TaskDirectory", "CommittedVersionId"}
        if (not isinstance(last, dict) or set(last) != last_keys
                or last["Mode"] not in MODES
                or last["Disposition"] not in ("COMMITTED", "ABORTED")
                or not isinstance(last["TaskDirectory"], str)
                or not Path(last["TaskDirectory"]).is_absolute()):
            raise TaskCommitError("invalid last resolved task entry")
        journal._id(last["TaskTransactionId"])
        journal._id(last["CommittedVersionId"])


def _read_task_state(lease, *, missing_ok=False):
    journal._lease(lease)
    path = lease.directory / TASK_STATE_NAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise TaskCommitError("task coordinator state not initialized") from None
    if not _regular(info):
        raise TaskCommitError("task coordinator state must be a plain single-link file")
    raw = _read_plain(path, MAX_TASK_STATE_BYTES)
    try:
        record = json.loads(raw.decode("ascii"))
        if not isinstance(record, dict) or set(record) != {"TaskStateId", "State"}:
            raise TaskCommitError("invalid task state envelope")
        body = record["State"]
        _validate_task_body(body, lease)
        if raw != _task_state_bytes(body):
            raise TaskCommitError("task state checksum or canonical format mismatch")
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise TaskCommitError("invalid task state encoding or syntax") from exc
    return record


def _write_task_state(lease, body, expected):
    next_rev = 0 if expected is None else expected["State"]["Revision"] + 1
    if body.get("Revision") != next_rev:
        raise TaskCommitError("task state revision must advance exactly once")
    if next_rev > MAX_TASK_REVISION:
        raise TaskCommitError("task state revision budget exhausted")
    _validate_task_body(body, lease)
    raw = _task_state_bytes(body)
    if len(raw) > MAX_TASK_STATE_BYTES:
        raise TaskCommitError("task state exceeds byte budget")
    fd, name = tempfile.mkstemp(prefix=".atei-task-state-", suffix=".tmp", dir=lease.directory)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if _read_task_state(lease, missing_ok=True) != expected:
            raise TaskCommitError("task state changed before update")
        journal._lease(lease)
        os.replace(temp, lease.directory / TASK_STATE_NAME)
        journal._sync_directory(lease.directory)
        record = _read_task_state(lease)
        if record["State"] != body:
            raise TaskCommitError("task state read-back mismatch")
        return record
    finally:
        temp.unlink(missing_ok=True)


def _expected_task_state(lease, expected_task_state_id):
    current = _read_task_state(lease, missing_ok=True)
    if expected_task_state_id is None:
        if current is not None:
            raise TaskCommitError("task coordinator state already exists; supply expected_task_state_id")
        return None
    expected_id = journal._id(expected_task_state_id)
    if current is None or current["TaskStateId"] != expected_id:
        raise TaskCommitError("stale task coordinator state")
    return current


def _build_task_commit_preview(lease, stage1, stage2, stage3, *,
                               expected_pair_state_id, expected_task_state_id=None,
                               domain, topic, task_date,
                               expected_task_preview_id, expected_path_preview_id,
                               expected_archive_hashes, staging_root,
                               training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT):
    hashes = pub._validate_hashes(expected_archive_hashes)
    task_preview_id = journal._id(expected_task_preview_id)
    path_preview_id = journal._id(expected_path_preview_id)

    pair_record = journal._expected(lease, expected_pair_state_id)
    pair_body = pair_record["State"]
    if pair_body["Pending"] is not None:
        raise TaskCommitError("unresolved pending pair transaction exists; recover first")
    pair_diag = journal._diagnose(lease, pair_body)
    if pair_diag["Status"] != "COMMITTED_PAIR_INTACT":
        raise TaskCommitError("committed pair diverged; refusing task commit")

    task_state = _expected_task_state(lease, expected_task_state_id)
    if task_state is not None and task_state["State"]["Active"] is not None:
        raise TaskCommitError("unresolved active task transaction exists; recover first")

    scratch = staging._isolated_root(staging_root, training_scan_roots, archive_root)
    dest_root = _root(archive_root)
    pub._require_same_filesystem(scratch, dest_root)
    staging._isolated_root(pair_body["BackupRoot"], training_scan_roots, archive_root)

    selected = tuple(Path(p).absolute() for p in (stage1, stage2, stage3))
    plan = plan_archive_paths(*selected, domain, topic, task_date, archive_root=dest_root)
    if plan["PathPreviewId"] != path_preview_id:
        raise TaskCommitError("destination preview changed")

    base, _ = journal._load_versions(pair_body)
    live = pair_commit._snapshot_base(lease, pair_record, base)

    report = task_review.preview_task(
        *selected,
        base_tree=lease.directory / TREE_NAME,
        base_class=lease.directory / CLASS_NAME,
    )
    if report["TaskPreviewId"] != task_preview_id:
        raise TaskCommitError("task preview changed; obtain a fresh preview")
    actual_hashes = {
        stage: stats["ArchiveSha256"]
        for stage, stats in report["Archive"]["ArchiveVerification"].items()
    }
    if actual_hashes != hashes:
        raise TaskCommitError("source archives changed since preview")
    delta_report = report["TaxonomyDelta"]
    if (delta_report["InputSha256"].get("base_tree") != base.tree_sha256
            or delta_report["InputSha256"].get("base_class") != base.class_sha256):
        raise TaskCommitError("baseline CSV hash disagrees with committed pair")
    if delta_report["Conflicts"] or delta_report["Status"] != "READY_FOR_HUMAN_REVIEW":
        raise TaskCommitError("unresolved taxonomy delta conflicts")

    verified_archive, candidate_bytes = zp.verify_three_stage(*selected)
    rechecked_hashes = {
        stage: stats["ArchiveSha256"]
        for stage, stats in verified_archive["ArchiveVerification"].items()
    }
    if rechecked_hashes != hashes:
        raise TaskCommitError("source archives changed during commit inspection")
    stage3_labels = list(report["Archive"]["Stage3"]["Labels"])
    mat_report, candidate = materialize_candidate_pair(
        base, candidate_bytes, delta_report, cleaned_labels=stage3_labels)
    if pair_commit._snapshot_base(lease, pair_record, base) != live:
        raise TaskCommitError("live compatibility pair changed during commit inspection")

    no_changes = bool(mat_report["NoChanges"] or candidate.version_id == base.version_id)
    mode = "ARCHIVE_ONLY" if no_changes else "TAXONOMY_AND_ARCHIVE"
    files_to_update = (
        [] if no_changes else [
            name for name, old, new in zip(
                NAMES, (base.tree_bytes, base.class_bytes),
                (candidate.tree_bytes, candidate.class_bytes))
            if old != new
        ]
    )
    proposal = {
        "SchemaVersion": 1,
        "Mode": mode,
        "PreviewKind": "READ_ONLY_COORDINATED_TASK_COMMIT_PREVIEW",
        "PairStateId": pair_record["StateId"],
        "TaskStateId": None if task_state is None else task_state["TaskStateId"],
        "BaselineDirectory": pair_body["BaselineDirectory"],
        "BackupRoot": pair_body["BackupRoot"],
        "CurrentGeneration": pair_body["Generation"],
        "BaseVersionId": base.version_id,
        "CandidateVersionId": candidate.version_id,
        "MaterializationId": mat_report["MaterializationId"],
        "TaskPreviewId": task_preview_id,
        "PathPreviewId": path_preview_id,
        "ArchiveSha256": hashes,
        "ArchiveRoot": plan["ArchiveRoot"],
        "StagingRoot": str(scratch),
        "Domain": plan["Domain"],
        "Topic": plan["Topic"],
        "TaskDate": plan["TaskDate"],
        "TaskDirectory": plan["TaskDirectory"],
        "Stages": plan["Stages"],
        "Stage3Labels": stage3_labels,
        "FilesToUpdate": files_to_update,
        "AddedRows": dict(mat_report["AddedRows"]),
        "TaskPairingStatus": report["TaskPairing"]["Status"],
        "TaskPairingIssues": list(report["TaskPairing"]["Issues"]),
        "CleaningCoverageStatus": report["CleaningCoverage"]["Status"],
        "CleaningCoverageIssues": list(report["CleaningCoverage"]["Issues"]),
        "SameFilesystemVerified": True,
        "Action": "COMMIT_COORDINATED_TASK",
        "Approved": False,
        "Published": False,
        "CommittedGeneration": False,
        "FilesModified": False,
        "TrainingManifestRequired": False,
    }
    proposal["TaskCommitPreviewId"] = journal._digest(
        ["ATEI_TASK_COMMIT_PREVIEW_V1", proposal]
    )
    return (pair_record, task_state, base, candidate, mat_report, live, plan, proposal)


def preview_task_commit(lease, stage1, stage2, stage3, *,
                        expected_pair_state_id, expected_task_state_id=None,
                        domain, topic, task_date,
                        expected_task_preview_id, expected_path_preview_id,
                        expected_archive_hashes, staging_root,
                        training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT):
    """Strictly read-only preview for a full coordinated task commit."""
    _, _, _, _, _, _, _, proposal = _build_task_commit_preview(
        lease, stage1, stage2, stage3,
        expected_pair_state_id=expected_pair_state_id,
        expected_task_state_id=expected_task_state_id,
        domain=domain, topic=topic, task_date=task_date,
        expected_task_preview_id=expected_task_preview_id,
        expected_path_preview_id=expected_path_preview_id,
        expected_archive_hashes=expected_archive_hashes,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    return proposal


def commit_task(lease, stage1, stage2, stage3, *,
                expected_pair_state_id, expected_task_state_id=None,
                domain, topic, task_date,
                expected_task_preview_id, expected_path_preview_id,
                expected_archive_hashes, staging_root,
                training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT,
                human_confirmation=None):
    """Execute a coordinated task commit after explicit human batch confirmation.

    Order of durable effects:
    1. Re-verify read-only preview and exact `human_confirmation` (zero writes).
    2. Back up candidate taxonomy pair (if `TAXONOMY_AND_ARCHIVE`).
    3. Stage verified three-stage archive in isolated same-FS `staging_root`.
    4. Persist `.atei-task-state.json` (`PREPARED`), then `prepare_transaction`
       on `.atei-pair-state.json` (if `TAXONOMY_AND_ARCHIVE`).
    5. Replace changed live compatibility CSVs -> update task state `PAIR_WRITTEN`.
    6. Atomically publish staged archive via kernel no-replace rename -> update
       task state `ARCHIVE_PUBLISHED`.
    7. Resolve `.atei-pair-state.json` `COMMITTED` (if `TAXONOMY_AND_ARCHIVE`).
    8. Finalize `.atei-task-state.json` (`Active=None`, `Disposition=COMMITTED`).
    """
    (pair_record, task_state, base, candidate, mat_report,
     live, plan, proposal) = _build_task_commit_preview(
        lease, stage1, stage2, stage3,
        expected_pair_state_id=expected_pair_state_id,
        expected_task_state_id=expected_task_state_id,
        domain=domain, topic=topic, task_date=task_date,
        expected_task_preview_id=expected_task_preview_id,
        expected_path_preview_id=expected_path_preview_id,
        expected_archive_hashes=expected_archive_hashes,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    required = {
        "TaskCommitPreviewId": proposal["TaskCommitPreviewId"],
        "PairStateId": proposal["PairStateId"],
        "TaskStateId": proposal["TaskStateId"],
        "Mode": proposal["Mode"],
        "BaseVersionId": proposal["BaseVersionId"],
        "CandidateVersionId": proposal["CandidateVersionId"],
        "MaterializationId": proposal["MaterializationId"],
        "TaskPreviewId": proposal["TaskPreviewId"],
        "PathPreviewId": proposal["PathPreviewId"],
        "TaskDirectory": proposal["TaskDirectory"],
        "Decision": CONFIRM_COMMIT_DECISION,
    }
    if not isinstance(human_confirmation, dict) or human_confirmation != required:
        raise TaskCommitError("explicit human confirmation for current task commit preview required")

    mode = proposal["Mode"]
    backup_root = pair_record["State"]["BackupRoot"]
    candidate_backup = None
    if mode == "TAXONOMY_AND_ARCHIVE":
        if load_pair_version(backup_root, base.version_id) != base:
            raise TaskCommitError("committed base backup verification failed")
        candidate_backup = save_pair_version(
            candidate, backup_root=backup_root,
            training_scan_roots=training_scan_roots, archive_root=archive_root)
        if load_pair_version(backup_root, candidate.version_id) != candidate:
            raise TaskCommitError("candidate backup verification failed")

    staged = pub.stage_publishable_archive(
        stage1, stage2, stage3,
        domain=domain, topic=topic, task_date=task_date,
        expected_archive_hashes=proposal["ArchiveSha256"],
        expected_path_preview_id=proposal["PathPreviewId"],
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )

    try:
        if pair_commit._snapshot_base(lease, pair_record, base) != live:
            raise TaskCommitError("live compatibility pair changed after staging")
        if os.path.lexists(Path(proposal["TaskDirectory"])):
            raise TaskCommitError("task directory appeared before transaction preparation")
        # Deterministically precompute PairTransactionId so .atei-task-state.json
        # can be persisted FIRST, eliminating untracked pair/staging orphans.
        if mode == "TAXONOMY_AND_ARCHIVE":
            next_pair_body = {
                **pair_record["State"],
                "Revision": pair_record["State"]["Revision"] + 1,
            }
            if next_pair_body["Revision"] >= journal.MAX_STATE_REVISION:
                raise TaskCommitError("pair journal revision budget exhausted")
            pair_tx_id = journal._transaction_id(
                next_pair_body, candidate.version_id,
                proposal["TaskPreviewId"], mat_report["MaterializationId"],
            )
        else:
            pair_tx_id = None

        next_task_rev = 0 if task_state is None else task_state["State"]["Revision"] + 1
        # Reserve revision headroom for phase transitions + completion/recovery.
        if next_task_rev + 4 > MAX_TASK_REVISION:
            raise TaskCommitError("task state revision budget exhausted")
        prev_last = None if task_state is None else task_state["State"]["LastResolved"]
        active_fields = {
            "PreparedRevision": next_task_rev,
            "Mode": mode,
            "Phase": "PREPARED",
            "TaskPreviewId": proposal["TaskPreviewId"],
            "PathPreviewId": proposal["PathPreviewId"],
            "MaterializationId": mat_report["MaterializationId"],
            "TaskCommitPreviewId": proposal["TaskCommitPreviewId"],
            "PairStateId": pair_record["StateId"],
            "PairTransactionId": pair_tx_id,
            "BaseVersionId": base.version_id,
            "CandidateVersionId": candidate.version_id,
            "ArchiveRoot": staged["ArchiveRoot"],
            "Domain": staged["Domain"],
            "Topic": staged["Topic"],
            "TaskDate": staged["TaskDate"],
            "TaskDirectory": staged["TaskDirectory"],
            "StagingRoot": staged["StagingRoot"],
            "StagingWorkDir": staged["StagingWorkDir"],
            "StagedPayloadDir": staged["StagedPayloadDir"],
            "StagingWorkDev": staged["StagingWorkDev"],
            "StagingWorkIno": staged["StagingWorkIno"],
            "StagingToken": staged["StagingToken"],
            "ManifestSha256": staged["ManifestSha256"],
            "FileCount": staged["Manifest"]["FileCount"],
            "TotalBytes": staged["Manifest"]["TotalBytes"],
        }
        task_tx_id = _task_tx_id(str(lease.directory), next_task_rev, active_fields)
        active = {"TaskTransactionId": task_tx_id, **active_fields}
        prepared_body = {
            "SchemaVersion": 1,
            "BaselineDirectory": str(lease.directory),
            "Revision": next_task_rev,
            "Active": active,
            "LastResolved": prev_last,
        }
        current_task_state = _write_task_state(lease, prepared_body, task_state)
    except BaseException:
        if Path(staged["StagedPayloadDir"]).exists():
            pub.cleanup_staged_archive(
                staged,
                staging_root=staging_root,
                training_scan_roots=training_scan_roots,
                archive_root=archive_root,
            )
        raise

    # From this point forward, `.atei-task-state.json` durably tracks the active
    # transaction; do NOT silently clean up on crash — recovery handles every phase.
    updated_files = []
    pair_pending = None
    if mode == "TAXONOMY_AND_ARCHIVE":
        pair_pending = journal.prepare_transaction(
            lease, pair_record["StateId"],
            candidate_version_id=candidate.version_id,
            task_preview_id=proposal["TaskPreviewId"],
            materialization_id=mat_report["MaterializationId"],
        )
        if pair_pending["State"]["Pending"]["TransactionId"] != pair_tx_id:
            raise TaskCommitError("prepared pair transaction ID mismatch")
        for index, desired in enumerate((candidate.tree_bytes, candidate.class_bytes)):
            if live[index] == desired:
                continue
            live = pair_commit._replace_committed_file(
                lease, index, desired, live, pair_pending, base, candidate)
            updated_files.append(NAMES[index])
        current_task_state = _write_task_state(
            lease,
            {
                **current_task_state["State"],
                "Revision": current_task_state["State"]["Revision"] + 1,
                "Active": {**active, "Phase": "PAIR_WRITTEN"},
            },
            current_task_state,
        )

    published = pub.publish_staged_directory(
        staged,
        expected_path_preview_id=proposal["PathPreviewId"],
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    current_task_state = _write_task_state(
        lease,
        {
            **current_task_state["State"],
            "Revision": current_task_state["State"]["Revision"] + 1,
            "Active": {**active, "Phase": "ARCHIVE_PUBLISHED"},
        },
        current_task_state,
    )

    if mode == "TAXONOMY_AND_ARCHIVE":
        final_pair_state = journal.resolve_transaction(
            lease, pair_pending["StateId"], disposition="COMMITTED")
    else:
        final_pair_state = journal.inspect_journal(lease)

    final_task_state = _write_task_state(
        lease,
        {
            **current_task_state["State"],
            "Revision": current_task_state["State"]["Revision"] + 1,
            "Active": None,
            "LastResolved": {
                "TaskTransactionId": task_tx_id,
                "Mode": mode,
                "Disposition": "COMMITTED",
                "TaskDirectory": published["TaskDirectory"],
                "CommittedVersionId": candidate.version_id,
            },
        },
        current_task_state,
    )
    retention_sync = _sync_retention_after_commit(lease, final_pair_state)
    return {
        "Status": "TASK_COMMIT_COMPLETE",
        "Mode": mode,
        "TaskTransactionId": task_tx_id,
        "PairTransactionId": pair_tx_id,
        "TaskState": final_task_state,
        "PairState": final_pair_state,
        "RetentionSync": retention_sync,
        "BaseVersionId": base.version_id,
        "CommittedVersionId": candidate.version_id,
        "Generation": final_pair_state["State"]["Generation"],
        "UpdatedBaselineFiles": updated_files,
        "AddedRows": dict(mat_report["AddedRows"]),
        "CandidateBackupPath": None if candidate_backup is None else candidate_backup["BackupPath"],
        "ArchivePublication": published,
        "TaskCommitPreviewId": proposal["TaskCommitPreviewId"],
        "ConfirmationMatched": True,
        "RetentionPruned": False,
        "PowerLossDurabilityVerified": False,
        "TrainingManifestRequired": False,
        "Approved": False,
    }


def _sync_retention_after_commit(lease, final_pair_state):
    """Best-effort retention-history sync after a durable task commit.

    Never fails or rolls back an already-committed task. If no retention ledger
    is initialized, performs no write. If initialized and valid, appends the
    committed `(Generation, VersionId)` under the active `PairWriterLease`.
    """
    from taxonomy_review import paired_backup_retention as retention

    if not os.path.lexists(lease.directory / retention.RETENTION_STATE_NAME):
        return {
            "Initialized": False,
            "Attempted": False,
            "Synchronized": False,
            "RetentionState": None,
            "Error": None,
        }
    try:
        current = retention.inspect_retention_policy(lease)
        updated = retention.record_committed_version(
            lease,
            expected_pair_state_id=final_pair_state["StateId"],
            expected_retention_state_id=current["RetentionStateId"],
        )
        return {
            "Initialized": True,
            "Attempted": True,
            "Synchronized": True,
            "RetentionState": updated,
            "Error": None,
        }
    except (ValueError, OSError) as exc:
        return {
            "Initialized": True,
            "Attempted": True,
            "Synchronized": False,
            "RetentionState": None,
            "Error": f"{type(exc).__name__}: {exc}",
        }


def _inspect_observed_archive(active):
    task_dir = Path(active["TaskDirectory"])
    try:
        dest_root = _root(active["ArchiveRoot"])
        domain_dir = dest_root / active["Domain"]
        topic_dir = domain_dir / active["Topic"]
        for ancestor in (domain_dir, topic_dir):
            if os.path.lexists(ancestor):
                pub._real_directory(ancestor)
    except (OSError, ValueError):
        return "CORRUPT_OR_UNSAFE", None
    if not os.path.lexists(task_dir):
        return "ABSENT", None
    try:
        manifest = pub.build_directory_manifest(task_dir, fsync_files=False)
    except (OSError, ValueError):
        return "CORRUPT_OR_UNSAFE", None
    if (manifest["ManifestSha256"] == active["ManifestSha256"]
            and manifest["FileCount"] == active["FileCount"]
            and manifest["TotalBytes"] == active["TotalBytes"]):
        return "PUBLISHED_VERIFIED", manifest["ManifestSha256"]
    return "MISMATCHED_EXISTING", manifest["ManifestSha256"]


def _classify_recovery(active, pair_info, archive_status):
    pair_diag = pair_info["Diagnosis"]
    pair_status = pair_diag["Status"]
    pair_state = pair_info["State"]
    pending = pair_state["Pending"]
    mode = active["Mode"]

    if archive_status == "ABSENT":
        if mode == "ARCHIVE_ONLY":
            if pending is None and pair_status == "COMMITTED_PAIR_INTACT":
                return "RECOVERY_ABORT_AND_ROLLBACK", "ABORT_AND_ROLLBACK"
            return "STOP_MANUAL_INTERVENTION_REQUIRED", None
        # TAXONOMY_AND_ARCHIVE with archive verified absent:
        if pending is None and pair_status == "COMMITTED_PAIR_INTACT":
            # Crashed after writing .atei-task-state.json PREPARED, before pair prepare_transaction,
            # or after rollback_pending_pair completed prior to task-state abort.
            if pair_state["CommittedVersionId"] == active["BaseVersionId"]:
                return "RECOVERY_ABORT_AND_ROLLBACK", "ABORT_AND_ROLLBACK"
            return "STOP_MANUAL_INTERVENTION_REQUIRED", None
        if (pending is not None
                and pending["TransactionId"] == active["PairTransactionId"]
                and pair_status in pair_rollback.KNOWN):
            return "RECOVERY_ABORT_AND_ROLLBACK", "ABORT_AND_ROLLBACK"
        return "STOP_MANUAL_INTERVENTION_REQUIRED", None

    if archive_status == "PUBLISHED_VERIFIED":
        if mode == "ARCHIVE_ONLY":
            if pending is None and pair_status == "COMMITTED_PAIR_INTACT":
                return "RECOVERY_FINALIZE_PUBLISHED_TASK", "FINALIZE_PUBLISHED_TASK"
            return "STOP_MANUAL_INTERVENTION_REQUIRED", None
        # TAXONOMY_AND_ARCHIVE with verified published archive (never delete archive!):
        if (pending is not None
                and pending["TransactionId"] == active["PairTransactionId"]
                and pair_status == "CANDIDATE_COMPLETE_UNCOMMITTED"):
            return "RECOVERY_FINALIZE_PUBLISHED_TASK", "FINALIZE_PUBLISHED_TASK"
        last = pair_state["LastResolved"]
        if (pending is None
                and pair_status == "COMMITTED_PAIR_INTACT"
                and pair_state["CommittedVersionId"] == active["CandidateVersionId"]
                and last is not None
                and last["TransactionId"] == active["PairTransactionId"]
                and last["Disposition"] == "COMMITTED"):
            return "RECOVERY_FINALIZE_PUBLISHED_TASK", "FINALIZE_PUBLISHED_TASK"
        return "STOP_MANUAL_INTERVENTION_REQUIRED", None

    return "STOP_ARCHIVE_MISMATCH", None


def inspect_task_state(lease):
    """Read-only combined diagnosis of task coordinator and pair journal state."""
    pair_info = journal.inspect_journal(lease)
    task_record = _read_task_state(lease, missing_ok=True)
    if task_record is None:
        return {
            "Status": ("UNINITIALIZED_PAIR_CLEAN"
                       if pair_info["Diagnosis"]["Status"] == "COMMITTED_PAIR_INTACT"
                       else "UNINITIALIZED_PAIR_ATTENTION_REQUIRED"),
            "TaskState": None,
            "PairState": pair_info,
            "RecoveryRequired": pair_info["Diagnosis"]["RecoveryRequired"],
            "RecommendedAction": None,
        }
    active = task_record["State"]["Active"]
    if active is None:
        clean = pair_info["Diagnosis"]["Status"] == "COMMITTED_PAIR_INTACT"
        return {
            "Status": "IDLE_CLEAN" if clean else "PAIR_JOURNAL_ATTENTION_REQUIRED",
            "TaskState": task_record,
            "PairState": pair_info,
            "RecoveryRequired": not clean,
            "RecommendedAction": None,
        }
    archive_status, observed_manifest_sha = _inspect_observed_archive(active)
    status, action = _classify_recovery(active, pair_info, archive_status)
    return {
        "Status": status,
        "TaskState": task_record,
        "PairState": pair_info,
        "ObservedArchiveStatus": archive_status,
        "ObservedArchiveManifestSha256": observed_manifest_sha,
        "StagingWorkDirExists": Path(active["StagingWorkDir"]).exists(),
        "RecoveryRequired": True,
        "RecommendedAction": action,
    }


def _build_recovery_preview(lease, expected_task_state_id, *, expected_task_transaction_id):
    task_record = _expected_task_state(lease, expected_task_state_id)
    active = task_record["State"]["Active"]
    if active is None:
        raise TaskCommitError("no active pending task transaction")
    if active["TaskTransactionId"] != journal._id(expected_task_transaction_id):
        raise TaskCommitError("stale task transaction identity")
    inspection = inspect_task_state(lease)
    action = inspection["RecommendedAction"]
    if action is None:
        raise TaskCommitError(
            f"cannot safely recover task automatically: {inspection['Status']}"
        )
    pair_info = inspection["PairState"]
    proposal = {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_TASK_RECOVERY_PREVIEW",
        "TaskStateId": task_record["TaskStateId"],
        "TaskTransactionId": active["TaskTransactionId"],
        "TaskMode": active["Mode"],
        "Phase": active["Phase"],
        "PairStateId": pair_info["StateId"],
        "ObservedPairStatus": pair_info["Diagnosis"]["Status"],
        "ObservedCompatibilityFiles": dict(pair_info["Diagnosis"]["CompatibilityFiles"]),
        "ObservedArchiveStatus": inspection["ObservedArchiveStatus"],
        "ObservedArchiveManifestSha256": inspection["ObservedArchiveManifestSha256"],
        "TaskDirectory": active["TaskDirectory"],
        "StagingWorkDirExists": inspection["StagingWorkDirExists"],
        "Action": action,
        "ArchiveWillBeDeleted": False,
        "Approved": False,
        "FilesModified": False,
    }
    proposal["TaskRecoveryPreviewId"] = journal._digest(
        ["ATEI_TASK_RECOVERY_PREVIEW_V1", proposal]
    )
    return task_record, active, pair_info, proposal


def preview_task_recovery(lease, expected_task_state_id, *, expected_task_transaction_id):
    """Strictly read-only recovery preview for an interrupted coordinated task."""
    _, _, _, proposal = _build_recovery_preview(
        lease, expected_task_state_id,
        expected_task_transaction_id=expected_task_transaction_id,
    )
    return proposal


def _descriptor_from_active(active):
    return {
        "StagingRoot": active["StagingRoot"],
        "StagingWorkDir": active["StagingWorkDir"],
        "StagedPayloadDir": active["StagedPayloadDir"],
        "StagingToken": active["StagingToken"],
        "ArchiveRoot": active["ArchiveRoot"],
        "Domain": active["Domain"],
        "Topic": active["Topic"],
        "TaskDate": active["TaskDate"],
        "TaskDirectory": active["TaskDirectory"],
        "PathPreviewId": active["PathPreviewId"],
        "ManifestSha256": active["ManifestSha256"],
    }


def _verify_empty_post_marker_workdir(active, *, staging_root, training_scan_roots,
                                      archive_root):
    """Verify an empty leftover staging wrapper after marker.unlink() interruption.

    Requires independent staging_root isolation, exact journal-recorded path,
    exact directory device/inode identity (so recreated/unrelated directories
    are rejected), and strictly empty contents (only `rmdir()` is ever used).
    """
    scratch = staging._isolated_root(staging_root, training_scan_roots, archive_root)
    work = Path(active["StagingWorkDir"])
    if (not work.is_absolute() or not work.name.startswith("atei-pub-stage-")
            or work.parent != scratch):
        raise pub.PublicationError("staged work directory is outside validated staging root")
    pub._real_directory(work)
    if work.resolve(strict=True).parent != scratch.resolve(strict=True):
        raise pub.PublicationError("resolved staged work directory escaped staging root")
    info = work.lstat()
    if (info.st_dev != active["StagingWorkDev"]
            or info.st_ino != active["StagingWorkIno"]):
        raise TaskCommitError("staging work directory identity changed")
    if list(work.iterdir()):
        raise pub.PublicationError("missing staging ownership marker")
    return work


def _verify_staging_before_recovery(active, *, staging_root, training_scan_roots,
                                    archive_root, require_payload):
    work = Path(active["StagingWorkDir"])
    if not work.exists():
        return None
    marker = work / pub.STAGE_MARKER_NAME
    if not os.path.lexists(marker):
        # Restartable boundary: marker was already unlinked before rmdir().
        _verify_empty_post_marker_workdir(
            active,
            staging_root=staging_root,
            training_scan_roots=training_scan_roots,
            archive_root=archive_root,
        )
        return "EMPTY_AFTER_MARKER_UNLINK"
    descriptor = _descriptor_from_active(active)
    _, verified_work, payload, _, _ = pub._verify_owned_staging_work(
        descriptor,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=False,
    )
    info = verified_work.lstat()
    if (info.st_dev != active["StagingWorkDev"]
            or info.st_ino != active["StagingWorkIno"]):
        raise TaskCommitError("staging work directory identity changed")
    if not require_payload and payload.exists():
        raise TaskCommitError("unexpected staged payload still present after archive publication")
    return "MARKER_PRESENT"


def _cleanup_staging_for_recovery(active, *, staging_root, training_scan_roots,
                                  archive_root, require_payload):
    import shutil
    work = Path(active["StagingWorkDir"])
    if not work.exists():
        return False
    state = _verify_staging_before_recovery(
        active,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=require_payload,
    )
    if state == "EMPTY_AFTER_MARKER_UNLINK":
        verified_work = _verify_empty_post_marker_workdir(
            active,
            staging_root=staging_root,
            training_scan_roots=training_scan_roots,
            archive_root=archive_root,
        )
        verified_work.rmdir()
        return True
    descriptor = _descriptor_from_active(active)
    _, verified_work, payload, marker, _ = pub._verify_owned_staging_work(
        descriptor,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=False,
    )
    if require_payload and payload.exists():
        # Delete payload BEFORE unlinking marker so interruption preserves ownership evidence.
        shutil.rmtree(payload)
    elif not require_payload and payload.exists():
        raise TaskCommitError("unexpected staged payload still present after archive publication")
    if marker.exists():
        marker.unlink()
    verified_work.rmdir()
    return True


def recover_pending_task(lease, expected_task_state_id, *, expected_task_transaction_id,
                         staging_root, training_scan_roots,
                         archive_root=DEFAULT_ARCHIVE_ROOT,
                         human_confirmation=None):
    """Recover an interrupted coordinated task after explicit human confirmation.

    - If archive publication did NOT occur (`ABSENT`), rolls back any pending
      pair transaction conservatively to `base`, removes the verified owned
      staging directory, and marks the task `ABORTED`.
    - If archive publication ALREADY completed and matches exact `ManifestSha256`,
      NEVER deletes the published archive; finalizes pair metadata (`COMMITTED`)
      if pending, removes any leftover empty staging wrapper, and marks the task
      `COMMITTED`.
    - Any unknown CSV content, unowned staging directory, or mismatched archive
      directory fails closed before mutating live files or journals.
    """
    task_record, active, pair_info, proposal = _build_recovery_preview(
        lease, expected_task_state_id,
        expected_task_transaction_id=expected_task_transaction_id,
    )
    action = proposal["Action"]
    expected_decision = (
        CONFIRM_ABORT_RECOVERY_DECISION if action == "ABORT_AND_ROLLBACK"
        else CONFIRM_FINALIZE_RECOVERY_DECISION
    )
    required = {
        "TaskRecoveryPreviewId": proposal["TaskRecoveryPreviewId"],
        "TaskStateId": proposal["TaskStateId"],
        "TaskTransactionId": proposal["TaskTransactionId"],
        "ObservedPairStatus": proposal["ObservedPairStatus"],
        "ObservedArchiveStatus": proposal["ObservedArchiveStatus"],
        "Action": action,
        "Decision": expected_decision,
    }
    if not isinstance(human_confirmation, dict) or human_confirmation != required:
        raise TaskCommitError(
            "explicit human confirmation for current task recovery preview required"
        )

    # Validate staging ownership (when present) before mutating any pair state.
    _verify_staging_before_recovery(
        active,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=(action == "ABORT_AND_ROLLBACK"),
    )

    if action == "ABORT_AND_ROLLBACK":
        if os.path.lexists(Path(active["TaskDirectory"])):
            raise TaskCommitError("archive directory appeared before rollback")
        restored_files = []
        if active["Mode"] == "TAXONOMY_AND_ARCHIVE" and pair_info["State"]["Pending"] is not None:
            pair_preview = pair_rollback.preview_pair_rollback(
                lease, pair_info["StateId"],
                expected_transaction_id=active["PairTransactionId"],
                pair_only_no_publication=True,
            )
            pair_consent = {
                "RecoveryPreviewId": pair_preview["RecoveryPreviewId"],
                "StateId": pair_preview["StateId"],
                "TransactionId": pair_preview["TransactionId"],
                "Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR",
            }
            rolled = pair_rollback.rollback_pending_pair(
                lease, pair_info["StateId"],
                expected_transaction_id=active["PairTransactionId"],
                pair_only_no_publication=True,
                human_confirmation=pair_consent,
            )
            restored_files = list(rolled["RestoredFiles"])
        staging_cleaned = _cleanup_staging_for_recovery(
            active,
            staging_root=staging_root,
            training_scan_roots=training_scan_roots,
            archive_root=archive_root,
            require_payload=True,
        )
        final_pair = journal.inspect_journal(lease)
        final_task = _write_task_state(
            lease,
            {
                **task_record["State"],
                "Revision": task_record["State"]["Revision"] + 1,
                "Active": None,
                "LastResolved": {
                    "TaskTransactionId": active["TaskTransactionId"],
                    "Mode": active["Mode"],
                    "Disposition": "ABORTED",
                    "TaskDirectory": active["TaskDirectory"],
                    "CommittedVersionId": active["BaseVersionId"],
                },
            },
            task_record,
        )
        return {
            "Status": "TASK_RECOVERY_ABORTED",
            "Action": action,
            "TaskTransactionId": active["TaskTransactionId"],
            "TaskState": final_task,
            "PairState": final_pair,
            "RestoredBaselineFiles": restored_files,
            "StagingCleaned": staging_cleaned,
            "ArchiveDeleted": False,
            "TaskRecoveryPreviewId": proposal["TaskRecoveryPreviewId"],
            "ConfirmationMatched": True,
            "PowerLossDurabilityVerified": False,
            "Approved": False,
        }

    # action == "FINALIZE_PUBLISHED_TASK"
    archive_status, _ = _inspect_observed_archive(active)
    if archive_status != "PUBLISHED_VERIFIED":
        raise TaskCommitError("published archive changed before finalization")
    if active["Mode"] == "TAXONOMY_AND_ARCHIVE" and pair_info["State"]["Pending"] is not None:
        final_pair = journal.resolve_transaction(
            lease, pair_info["StateId"], disposition="COMMITTED")
    else:
        final_pair = journal.inspect_journal(lease)
    staging_cleaned = _cleanup_staging_for_recovery(
        active,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=False,
    )
    final_task = _write_task_state(
        lease,
        {
            **task_record["State"],
            "Revision": task_record["State"]["Revision"] + 1,
            "Active": None,
            "LastResolved": {
                "TaskTransactionId": active["TaskTransactionId"],
                "Mode": active["Mode"],
                "Disposition": "COMMITTED",
                "TaskDirectory": active["TaskDirectory"],
                "CommittedVersionId": active["CandidateVersionId"],
            },
        },
        task_record,
    )
    retention_sync = _sync_retention_after_commit(lease, final_pair)
    return {
        "Status": "TASK_RECOVERY_FINALIZED",
        "Action": action,
        "TaskTransactionId": active["TaskTransactionId"],
        "TaskState": final_task,
        "PairState": final_pair,
        "RetentionSync": retention_sync,
        "RestoredBaselineFiles": [],
        "StagingCleaned": staging_cleaned,
        "ArchiveDeleted": False,
        "TaskRecoveryPreviewId": proposal["TaskRecoveryPreviewId"],
        "ConfirmationMatched": True,
        "PowerLossDurabilityVerified": False,
        "Approved": False,
    }
