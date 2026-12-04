"""Internal durable paired-backup retention, pinning, and confirmed pruning engine.

Maintains a checksum-verified, monotonic-revision retention ledger
(`.atei-backup-retention.json`, Git ignored) in the canonical baseline directory
under the shared cooperative `PairWriterLease`.

Safety invariants:
- Never prunes while `.atei-pair-state.json` has a pending or diverged pair
  transaction OR `.atei-task-state.json` has an active task transaction.
- Never infers commit order from file timestamps; uses explicit recorded
  `(Generation, VersionId)` history synchronized with the current committed pair.
- Always protects the current committed version, the newest `RetainCompleteVersions`
  unpruned committed versions (default 10, configurable 1..512), and all explicitly
  pinned versions.
- Verifies EVERY protected backup via `paired_backup_inventory.inspect_backup_inventory`
  before allowing any deletion; missing or corrupted protected backups fail closed.
- Never deletes unrecognized files, unsafe/corrupted/hardlinked entries, or
  untracked `pair-<id>.zip` packages not recorded in this baseline's history.
- Separates strictly read-only `preview_backup_pruning` (`PrunePreviewId`) from
  mandatory explicit human confirmation (`Decision == "CONFIRM_PRUNE_OLD_BACKUPS"`).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_backup_inventory as inv
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _root
from taxonomy_review.paired_writer_lock import _regular

RETENTION_STATE_NAME = ".atei-backup-retention.json"
MAX_RETENTION_BYTES = 65536
MAX_RETENTION_REVISION = 10**12
MAX_HISTORY_ENTRIES = inv.MAX_ENTRIES
MAX_RETAIN_COUNT = 512
CONFIRM_PRUNE_DECISION = "CONFIRM_PRUNE_OLD_BACKUPS"


class RetentionError(ValueError):
    pass


def _state_bytes(body):
    return journal._canonical({"RetentionStateId": journal._digest(body), "State": body})


def _validate_retain(value):
    if type(value) is not int or not 1 <= value <= MAX_RETAIN_COUNT:
        raise RetentionError(f"retain must be an integer between 1 and {MAX_RETAIN_COUNT}")
    return value


def _validate_id_list(values, label):
    if isinstance(values, (str, bytes)):
        raise RetentionError(f"{label} must be a collection")
    result = []
    seen = set()
    for index, value in enumerate(values):
        if index >= MAX_HISTORY_ENTRIES:
            raise RetentionError(f"{label} exceeds maximum entry budget")
        vid = journal._id(value)
        if vid not in seen:
            seen.add(vid)
            result.append(vid)
    result.sort()
    return result


def _validate_body(body, lease):
    keys = {
        "SchemaVersion", "BaselineDirectory", "BackupRoot", "Revision",
        "RetainCompleteVersions", "CommittedHistory", "PinnedVersionIds",
        "PrunedVersionIds", "LastPrune",
    }
    if (not isinstance(body, dict) or set(body) != keys
            or type(body["SchemaVersion"]) is not int or body["SchemaVersion"] != 1):
        raise RetentionError("unsupported backup retention state schema")
    if body["BaselineDirectory"] != str(lease.directory):
        raise RetentionError("retention state belongs to another baseline directory")
    if not isinstance(body["BackupRoot"], str) or not Path(body["BackupRoot"]).is_absolute():
        raise RetentionError("invalid backup root in retention state")
    revision = body["Revision"]
    if type(revision) is not int or not 0 <= revision <= MAX_RETENTION_REVISION:
        raise RetentionError("invalid retention revision")
    _validate_retain(body["RetainCompleteVersions"])
    history = body["CommittedHistory"]
    if not isinstance(history, list) or not history or len(history) > MAX_HISTORY_ENTRIES:
        raise RetentionError("invalid committed history in retention state")
    prev_gen = -1
    for item in history:
        if not isinstance(item, dict) or set(item) != {"Generation", "VersionId"}:
            raise RetentionError("invalid committed history entry")
        gen = item["Generation"]
        if type(gen) is not int or gen <= prev_gen or gen > 10**12:
            raise RetentionError("committed history generations must strictly increase")
        journal._id(item["VersionId"])
        prev_gen = gen
    pinned = body["PinnedVersionIds"]
    pruned = body["PrunedVersionIds"]
    if not isinstance(pinned, list) or pinned != _validate_id_list(pinned, "PinnedVersionIds"):
        raise RetentionError("invalid pinned version IDs")
    if not isinstance(pruned, list) or pruned != _validate_id_list(pruned, "PrunedVersionIds"):
        raise RetentionError("invalid pruned version IDs")
    if set(pinned) & set(pruned):
        raise RetentionError("version cannot be both pinned and pruned")
    last = body["LastPrune"]
    if last is not None:
        if (not isinstance(last, dict)
                or set(last) != {"PrunePreviewId", "DeletedVersions", "RetainedProtectedCount"}):
            raise RetentionError("invalid LastPrune entry")
        journal._id(last["PrunePreviewId"])
        deleted = last["DeletedVersions"]
        if (not isinstance(deleted, list) or not deleted
                or deleted != _validate_id_list(deleted, "DeletedVersions")):
            raise RetentionError("invalid DeletedVersions in LastPrune")
        if type(last["RetainedProtectedCount"]) is not int or last["RetainedProtectedCount"] < 1:
            raise RetentionError("invalid RetainedProtectedCount in LastPrune")


def _read_state(lease, *, missing_ok=False):
    journal._lease(lease)
    path = lease.directory / RETENTION_STATE_NAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise RetentionError("backup retention policy not initialized") from None
    if not _regular(info):
        raise RetentionError("retention state must be a plain single-link file")
    raw = store._read_plain(path, MAX_RETENTION_BYTES)
    try:
        record = json.loads(raw.decode("ascii"))
        if not isinstance(record, dict) or set(record) != {"RetentionStateId", "State"}:
            raise RetentionError("invalid retention state envelope")
        body = record["State"]
        _validate_body(body, lease)
        if raw != _state_bytes(body):
            raise RetentionError("retention state checksum or canonical format mismatch")
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise RetentionError("invalid retention state encoding or syntax") from exc
    return record


def _write_state(lease, body, expected):
    next_rev = 0 if expected is None else expected["State"]["Revision"] + 1
    if body.get("Revision") != next_rev:
        raise RetentionError("retention revision must advance exactly once")
    if next_rev > MAX_RETENTION_REVISION:
        raise RetentionError("retention revision budget exhausted")
    _validate_body(body, lease)
    raw = _state_bytes(body)
    if len(raw) > MAX_RETENTION_BYTES:
        raise RetentionError("retention state exceeds byte budget")
    fd, name = tempfile.mkstemp(prefix=".atei-backup-retention-", suffix=".tmp",
                                dir=lease.directory)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if _read_state(lease, missing_ok=True) != expected:
            raise RetentionError("retention state changed before update")
        journal._lease(lease)
        os.replace(temp, lease.directory / RETENTION_STATE_NAME)
        journal._sync_directory(lease.directory)
        record = _read_state(lease)
        if record["State"] != body:
            raise RetentionError("retention state read-back mismatch")
        return record
    finally:
        temp.unlink(missing_ok=True)


def _expected_retention(lease, expected_retention_state_id):
    record = _read_state(lease)
    if record["RetentionStateId"] != journal._id(expected_retention_state_id):
        raise RetentionError("stale backup retention state")
    return record


def _require_idle_journals(lease, expected_pair_state_id):
    pair_record = journal._expected(lease, expected_pair_state_id)
    pair_body = pair_record["State"]
    if pair_body["Pending"] is not None:
        raise RetentionError("cannot run retention while pair transaction is pending")
    pair_diag = journal._diagnose(lease, pair_body)
    if pair_diag["Status"] != "COMMITTED_PAIR_INTACT":
        raise RetentionError("committed pair diverged; refusing retention operation")
    task_state = coord._read_task_state(lease, missing_ok=True)
    if task_state is not None and task_state["State"]["Active"] is not None:
        raise RetentionError("cannot run retention while task transaction is active")
    return pair_record


def _sha256_regular_file(path, *, limit):
    info = path.lstat()
    if not _regular(info):
        raise RetentionError(f"expected plain single-link backup file: {path}")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not _regular(opened) or not os.path.samestat(info, opened):
            raise RetentionError(f"backup file changed while hashing: {path}")
        while chunk := handle.read(65536):
            size += len(chunk)
            if size > limit:
                raise RetentionError("backup file exceeds byte budget")
            digest.update(chunk)
    return digest.hexdigest()


def _require_backup_owner(lease, backup_root):
    try:
        return journal.verify_backup_owner(lease, backup_root)
    except journal.JournalError as exc:
        raise RetentionError(str(exc)) from exc


def _build_pruned_body(ret_body, *, deleted_versions, prune_preview_id, protected_count):
    updated_pruned = _validate_id_list(
        [*ret_body["PrunedVersionIds"], *deleted_versions], "PrunedVersionIds"
    )
    return {
        **ret_body,
        "Revision": ret_body["Revision"] + 1,
        "PrunedVersionIds": updated_pruned,
        "LastPrune": {
            "PrunePreviewId": prune_preview_id,
            "DeletedVersions": sorted(deleted_versions),
            "RetainedProtectedCount": protected_count,
        },
    }


def _validate_planned_prune_state(lease, ret_body, *, deleted_versions,
                                  prune_preview_id, protected_count):
    planned = _build_pruned_body(
        ret_body,
        deleted_versions=deleted_versions,
        prune_preview_id=prune_preview_id,
        protected_count=protected_count,
    )
    if planned["Revision"] > MAX_RETENTION_REVISION:
        raise RetentionError("retention revision budget exhausted")
    _validate_body(planned, lease)
    if len(_state_bytes(planned)) > MAX_RETENTION_BYTES:
        raise RetentionError("retention state exceeds byte budget")
    return planned


def initialize_retention_policy(lease, *, expected_pair_state_id,
                                retain=store.DEFAULT_RETAIN_COMPLETE_VERSIONS,
                                pinned_version_ids=()):
    """Initialize durable backup retention ledger from an intact committed pair."""
    journal._lease(lease)
    if _read_state(lease, missing_ok=True) is not None:
        raise RetentionError("backup retention policy already initialized")
    pair_record = _require_idle_journals(lease, expected_pair_state_id)
    pair_body = pair_record["State"]
    retain_count = _validate_retain(retain)
    pinned = _validate_id_list(pinned_version_ids, "pinned_version_ids")
    backup_root = _root(pair_body["BackupRoot"]).resolve(strict=True)
    if str(backup_root) != pair_body["BackupRoot"]:
        raise RetentionError("backup root identity changed")
    _require_backup_owner(lease, backup_root)
    committed_vid = pair_body["CommittedVersionId"]
    store.load_pair_version(backup_root, committed_vid)
    for vid in pinned:
        store.load_pair_version(backup_root, vid)
    body = {
        "SchemaVersion": 1,
        "BaselineDirectory": str(lease.directory),
        "BackupRoot": str(backup_root),
        "Revision": 0,
        "RetainCompleteVersions": retain_count,
        "CommittedHistory": [{"Generation": pair_body["Generation"], "VersionId": committed_vid}],
        "PinnedVersionIds": pinned,
        "PrunedVersionIds": [],
        "LastPrune": None,
    }
    return _write_state(lease, body, None)


def inspect_retention_policy(lease):
    """Read and validate the durable backup retention ledger."""
    return _read_state(lease)


def record_committed_version(lease, *, expected_pair_state_id, expected_retention_state_id):
    """Append the current committed `(Generation, VersionId)` to retention history."""
    pair_record = _require_idle_journals(lease, expected_pair_state_id)
    retention = _expected_retention(lease, expected_retention_state_id)
    pair_body = pair_record["State"]
    ret_body = retention["State"]
    if pair_body["BackupRoot"] != ret_body["BackupRoot"]:
        raise RetentionError("backup root mismatch between pair journal and retention state")
    backup_root = _root(ret_body["BackupRoot"]).resolve(strict=True)
    if str(backup_root) != ret_body["BackupRoot"]:
        raise RetentionError("backup root identity changed")
    _require_backup_owner(lease, backup_root)
    gen = pair_body["Generation"]
    vid = pair_body["CommittedVersionId"]
    store.load_pair_version(backup_root, vid)
    history = list(ret_body["CommittedHistory"])
    last = history[-1]
    if gen == last["Generation"] and vid == last["VersionId"]:
        return retention
    if gen <= last["Generation"]:
        raise RetentionError("committed generation regressed or conflicted with retention history")
    if len(history) >= MAX_HISTORY_ENTRIES:
        raise RetentionError("committed history entry budget exceeded")
    history.append({"Generation": gen, "VersionId": vid})
    # If an old previously-pruned version ID was legitimately re-committed and
    # verified on disk, unmark it from PrunedVersionIds so it is protected again.
    pruned = [item for item in ret_body["PrunedVersionIds"] if item != vid]
    next_body = {
        **ret_body,
        "Revision": ret_body["Revision"] + 1,
        "CommittedHistory": history,
        "PrunedVersionIds": pruned,
    }
    return _write_state(lease, next_body, retention)


def set_retain_count(lease, *, expected_retention_state_id, retain):
    """Update configured `RetainCompleteVersions` without deleting any backups."""
    retention = _expected_retention(lease, expected_retention_state_id)
    retain_count = _validate_retain(retain)
    body = retention["State"]
    if body["RetainCompleteVersions"] == retain_count:
        return retention
    return _write_state(
        lease,
        {**body, "Revision": body["Revision"] + 1, "RetainCompleteVersions": retain_count},
        retention,
    )


def pin_backup_version(lease, *, expected_retention_state_id, version_id):
    """Pin an existing verified backup version so pruning never removes it."""
    retention = _expected_retention(lease, expected_retention_state_id)
    vid = journal._id(version_id)
    body = retention["State"]
    backup_root = _root(body["BackupRoot"]).resolve(strict=True)
    if str(backup_root) != body["BackupRoot"]:
        raise RetentionError("backup root identity changed")
    _require_backup_owner(lease, backup_root)
    store.load_pair_version(backup_root, vid)
    if vid in body["PinnedVersionIds"]:
        return retention
    pinned = _validate_id_list([*body["PinnedVersionIds"], vid], "PinnedVersionIds")
    pruned = [item for item in body["PrunedVersionIds"] if item != vid]
    return _write_state(
        lease,
        {
            **body,
            "Revision": body["Revision"] + 1,
            "PinnedVersionIds": pinned,
            "PrunedVersionIds": pruned,
        },
        retention,
    )


def unpin_backup_version(lease, *, expected_retention_state_id, version_id):
    """Remove a version pin without deleting any backups."""
    retention = _expected_retention(lease, expected_retention_state_id)
    vid = journal._id(version_id)
    body = retention["State"]
    if vid not in body["PinnedVersionIds"]:
        return retention
    pinned = [item for item in body["PinnedVersionIds"] if item != vid]
    return _write_state(
        lease,
        {**body, "Revision": body["Revision"] + 1, "PinnedVersionIds": pinned},
        retention,
    )


def _compute_protected_versions(ret_body, current_vid):
    pruned_set = set(ret_body["PrunedVersionIds"])
    retain_count = ret_body["RetainCompleteVersions"]
    protected = {current_vid}
    retained_recent = []
    seen = set()
    for entry in reversed(ret_body["CommittedHistory"]):
        vid = entry["VersionId"]
        if vid in pruned_set or vid in seen:
            continue
        seen.add(vid)
        retained_recent.append(vid)
        if len(retained_recent) >= retain_count:
            break
    protected.update(retained_recent)
    protected.update(ret_body["PinnedVersionIds"])
    return sorted(protected)


def _build_prune_preview(lease, *, expected_pair_state_id, expected_retention_state_id,
                         training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT):
    pair_record = _require_idle_journals(lease, expected_pair_state_id)
    retention = _expected_retention(lease, expected_retention_state_id)
    pair_body = pair_record["State"]
    ret_body = retention["State"]
    if pair_body["BackupRoot"] != ret_body["BackupRoot"]:
        raise RetentionError("backup root mismatch between pair journal and retention state")
    latest_history = ret_body["CommittedHistory"][-1]
    if (latest_history["Generation"] != pair_body["Generation"]
            or latest_history["VersionId"] != pair_body["CommittedVersionId"]):
        raise RetentionError(
            "retention history is not synchronized with current committed generation"
        )
    backup_root = staging._isolated_root(
        ret_body["BackupRoot"], training_scan_roots, archive_root
    ).resolve(strict=True)
    if str(backup_root) != ret_body["BackupRoot"]:
        raise RetentionError("backup root identity changed")
    owner = _require_backup_owner(lease, backup_root)

    protected = _compute_protected_versions(ret_body, pair_body["CommittedVersionId"])
    inventory = inv.inspect_backup_inventory(
        backup_root,
        protected_version_ids=protected,
        retain=ret_body["RetainCompleteVersions"],
    )
    if _require_backup_owner(lease, backup_root) != owner:
        raise RetentionError("backup owner marker changed during inventory inspection")
    if inventory["ProtectedVersionsNotVerified"]:
        raise RetentionError(
            "protected backup version missing or failed verification; refusing prune"
        )
    if any(issue["Kind"] == "CASE_COLLISION" for issue in inventory["Issues"]):
        raise RetentionError("backup directory case collision detected; refusing prune")

    verified_by_id = {item["VersionId"]: item for item in inventory["VerifiedVersions"]}
    history_ids = {entry["VersionId"] for entry in ret_body["CommittedHistory"]}
    protected_set = set(protected)

    # Prune ONLY verified backups recorded in THIS baseline's committed history
    # that are older than RetainCompleteVersions and not protected/pinned.
    prune_candidates = []
    seen_prune = set()
    for entry in ret_body["CommittedHistory"]:
        vid = entry["VersionId"]
        if vid in protected_set or vid in seen_prune or vid not in verified_by_id:
            continue
        seen_prune.add(vid)
        prune_candidates.append(vid)

    untracked_verified = sorted(set(verified_by_id) - history_ids - protected_set)
    file_limit = 2 * store.MAX_CSV_BYTES + store.MAX_MANIFEST_BYTES + 4096
    prune_file_hashes = {}
    for vid in prune_candidates:
        path = backup_root / f"pair-{vid}.zip"
        prune_file_hashes[vid] = _sha256_regular_file(path, limit=file_limit)

    unrecognized = [
        name for name in inventory["UnrecognizedEntries"] if name != journal.BACKUP_OWNER_NAME
    ]
    proposal = {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_BACKUP_PRUNE_PREVIEW",
        "BaselineDirectory": ret_body["BaselineDirectory"],
        "BackupRoot": str(backup_root),
        "BackupOwnerMarkerId": owner["OwnerMarkerId"],
        "PairStateId": pair_record["StateId"],
        "RetentionStateId": retention["RetentionStateId"],
        "CurrentGeneration": pair_body["Generation"],
        "CommittedVersionId": pair_body["CommittedVersionId"],
        "RetainCompleteVersions": ret_body["RetainCompleteVersions"],
        "ProtectedVersionIds": protected,
        "PinnedVersionIds": list(ret_body["PinnedVersionIds"]),
        "VersionsToPrune": prune_candidates,
        "PruneFileSha256": prune_file_hashes,
        "UntrackedVerifiedVersions": untracked_verified,
        "InventoryIssues": list(inventory["Issues"]),
        "UnrecognizedEntries": unrecognized,
        "Action": "PRUNE_OLD_COMMITTED_BACKUPS",
        "Approved": False,
        "FilesDeleted": False,
        "RetentionPruned": False,
    }
    proposal["PrunePreviewId"] = journal._digest(["ATEI_BACKUP_PRUNE_PREVIEW_V1", proposal])
    if prune_candidates:
        _validate_planned_prune_state(
            lease,
            ret_body,
            deleted_versions=prune_candidates,
            prune_preview_id=proposal["PrunePreviewId"],
            protected_count=len(protected),
        )
    return pair_record, retention, backup_root, owner, proposal


def preview_backup_pruning(lease, *, expected_pair_state_id, expected_retention_state_id,
                           training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT):
    """Strictly read-only pruning preview; writes or deletes nothing."""
    _, _, _, _, proposal = _build_prune_preview(
        lease,
        expected_pair_state_id=expected_pair_state_id,
        expected_retention_state_id=expected_retention_state_id,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    return proposal


def prune_old_backups(lease, *, expected_pair_state_id, expected_retention_state_id,
                      training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT,
                      human_confirmation=None):
    """Delete verified obsolete committed backups after explicit human confirmation.

    Only backups in `VersionsToPrune` (verified, recorded in this baseline's
    `CommittedHistory`, not current, not within `RetainCompleteVersions`, and
    not pinned) may be removed. Exclusive backup-root ownership and the
    resulting serialized retention ledger size are verified before any unlink.
    Every protected backup is verified before and after deletion. Unrecognized
    and untracked files are never touched.
    """
    pair_record, retention, backup_root, owner, proposal = _build_prune_preview(
        lease,
        expected_pair_state_id=expected_pair_state_id,
        expected_retention_state_id=expected_retention_state_id,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    required = {
        "PrunePreviewId": proposal["PrunePreviewId"],
        "PairStateId": proposal["PairStateId"],
        "RetentionStateId": proposal["RetentionStateId"],
        "CommittedVersionId": proposal["CommittedVersionId"],
        "VersionsToPrune": list(proposal["VersionsToPrune"]),
        "Decision": CONFIRM_PRUNE_DECISION,
    }
    if not isinstance(human_confirmation, dict) or human_confirmation != required:
        raise RetentionError(
            "explicit human confirmation for current backup prune preview required"
        )
    to_prune = list(proposal["VersionsToPrune"])
    if not to_prune:
        return {
            "Status": "BACKUP_PRUNE_NO_OP",
            "RetentionState": retention,
            "PrunePreviewId": proposal["PrunePreviewId"],
            "DeletedVersions": [],
            "ProtectedVersionIds": list(proposal["ProtectedVersionIds"]),
            "UntrackedVerifiedVersions": list(proposal["UntrackedVerifiedVersions"]),
            "ConfirmationMatched": True,
            "RetentionPruned": False,
            "PowerLossDurabilityVerified": False,
            "Approved": False,
        }

    ret_body = retention["State"]
    planned_body = _validate_planned_prune_state(
        lease,
        ret_body,
        deleted_versions=to_prune,
        prune_preview_id=proposal["PrunePreviewId"],
        protected_count=len(proposal["ProtectedVersionIds"]),
    )

    file_limit = 2 * store.MAX_CSV_BYTES + store.MAX_MANIFEST_BYTES + 4096
    root_stat = backup_root.lstat()
    if (not stat.S_ISDIR(root_stat.st_mode)
            or getattr(root_stat, "st_file_attributes", 0) & 0x400):
        raise RetentionError("backup root must be a plain directory")
    deleted = []
    try:
        for vid in to_prune:
            _require_idle_journals(lease, pair_record["StateId"])
            if _read_state(lease) != retention:
                raise RetentionError("retention state changed during backup pruning")
            cur_root_stat = backup_root.lstat()
            if (not stat.S_ISDIR(cur_root_stat.st_mode)
                    or getattr(cur_root_stat, "st_file_attributes", 0) & 0x400
                    or not os.path.samestat(root_stat, cur_root_stat)):
                raise RetentionError("backup root identity changed during pruning")
            if _require_backup_owner(lease, backup_root) != owner:
                raise RetentionError("backup owner marker changed during pruning")
            path = backup_root / f"pair-{vid}.zip"
            if path.parent != backup_root:
                raise RetentionError("invalid backup target path")
            actual_sha = _sha256_regular_file(path, limit=file_limit)
            if actual_sha != proposal["PruneFileSha256"][vid]:
                raise RetentionError("backup file changed before deletion")
            lease.check()
            path.unlink()
            deleted.append(vid)
    except BaseException:
        if deleted:
            try:
                journal._sync_directory(backup_root)
                partial_body = _build_pruned_body(
                    ret_body,
                    deleted_versions=deleted,
                    prune_preview_id=proposal["PrunePreviewId"],
                    protected_count=len(proposal["ProtectedVersionIds"]),
                )
                _write_state(lease, partial_body, retention)
            except Exception:
                pass
        raise

    journal._sync_directory(backup_root)
    updated_state = _write_state(lease, planned_body, retention)
    post_inv = inv.inspect_backup_inventory(
        backup_root,
        protected_version_ids=proposal["ProtectedVersionIds"],
        retain=updated_state["State"]["RetainCompleteVersions"],
    )
    if post_inv["ProtectedVersionsNotVerified"]:
        raise RetentionError("post-prune protected backup verification failed")

    return {
        "Status": "BACKUP_PRUNE_COMPLETE",
        "RetentionState": updated_state,
        "PrunePreviewId": proposal["PrunePreviewId"],
        "DeletedVersions": deleted,
        "ProtectedVersionIds": list(proposal["ProtectedVersionIds"]),
        "UntrackedVerifiedVersions": list(proposal["UntrackedVerifiedVersions"]),
        "ConfirmationMatched": True,
        "RetentionPruned": True,
        "PowerLossDurabilityVerified": False,
        "Approved": False,
    }
