"""Internal pair transaction journal and committed-version pointer.

All state operations require the canonical directory's cooperative writer
lease. Only sidecar metadata is written here, never compatibility CSVs or
training data. No GUI/CLI apply, approval, restore, or archive publication.
The pointer is pair-only, not proof of a completed task. Future transaction
orchestration must bind actual human decisions and coordinate publication.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from taxonomy_review.paired_writer_lock import PairWriterLease, _regular
from taxonomy_review.paired_version_store import (
    TREE_NAME, CLASS_NAME, VERSION, MAX_CSV_BYTES, _read_plain, load_pair_version,
)
from taxonomy_review.archive_path_preview import _root

STATE_NAME = ".atei-pair-state.json"
BACKUP_OWNER_NAME = ".atei-backup-owner.json"
MAX_STATE_BYTES = 32768
MAX_OWNER_BYTES = 4096
MAX_STATE_REVISION = 10**12


class JournalError(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _id(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise JournalError("expected SHA-256 identity")
    return value


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _lease(lease):
    if not isinstance(lease, PairWriterLease):
        raise JournalError("active writer lease required")
    lease.check()


def _state_bytes(body):
    return _canonical({"StateId": _digest(body), "State": body})


def _transaction_id(state, candidate, task, materialization):
    return _digest(["ATEI_PAIR_TRANSACTION_V1", state["BaselineDirectory"],
                    state["BackupRoot"], state["Generation"], state["Revision"],
                    state["CommittedVersionId"], candidate, task, materialization])


def _validate(body, lease):
    keys = {"SchemaVersion", "BaselineDirectory", "BackupRoot", "Generation",
            "CommittedVersionId", "Revision", "Pending", "LastResolved"}
    if not isinstance(body, dict) or set(body) != keys or type(body["SchemaVersion"]) is not int or body["SchemaVersion"] != 1:
        raise JournalError("unsupported journal state schema")
    if body["BaselineDirectory"] != str(lease.directory):
        raise JournalError("journal belongs to another baseline directory")
    if not isinstance(body["BackupRoot"], str) or not Path(body["BackupRoot"]).is_absolute():
        raise JournalError("invalid backup root")
    if type(body["Generation"]) is not int or not 0 <= body["Generation"] <= 10**12:
        raise JournalError("invalid committed generation")
    revision = body["Revision"]
    if type(revision) is not int or not 0 <= revision <= MAX_STATE_REVISION:
        raise JournalError("invalid journal revision")
    # Each attempt consumes one prepare and one resolve transition.
    # Generation advances only on commit; aborts also advance Revision.
    if revision % 2 != int(body["Pending"] is not None) or body["Generation"] > revision // 2:
        raise JournalError("inconsistent journal revision")
    _id(body["CommittedVersionId"])
    pending = body["Pending"]
    if pending is not None:
        keys = {"TransactionId", "BaseVersionId", "CandidateVersionId",
                "TaskPreviewId", "MaterializationId"}
        if not isinstance(pending, dict) or set(pending) != keys:
            raise JournalError("invalid pending transaction")
        for value in pending.values():
            _id(value)
        if (pending["BaseVersionId"] != body["CommittedVersionId"]
                or pending["CandidateVersionId"] == pending["BaseVersionId"]
                or pending["TransactionId"] != _transaction_id(
                    body, pending["CandidateVersionId"], pending["TaskPreviewId"],
                    pending["MaterializationId"])):
            raise JournalError("pending transaction identity mismatch")
    last = body["LastResolved"]
    if last is not None:
        if not isinstance(last, dict) or set(last) != {"TransactionId", "Disposition"} or last["Disposition"] not in ("COMMITTED", "ABORTED"):
            raise JournalError("invalid last transaction resolution")
        _id(last["TransactionId"])


def _read_state(lease, *, missing_ok=False):
    _lease(lease)
    path = lease.directory / STATE_NAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise JournalError("journal not initialized") from None
    if not _regular(info):
        raise JournalError("journal must be a plain single-link file")
    raw = _read_plain(path, MAX_STATE_BYTES)
    try:
        record = json.loads(raw.decode("ascii"))
        if not isinstance(record, dict) or set(record) != {"StateId", "State"}:
            raise JournalError("invalid journal envelope")
        body = record["State"]
        _validate(body, lease)
        if raw != _state_bytes(body):
            raise JournalError("journal checksum or canonical format mismatch")
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise JournalError("invalid journal encoding or syntax") from exc
    return record


def _sync_directory(directory):
    # POSIX directory fsync supports metadata ordering on appropriate local
    # filesystems. Windows has no equivalent portable stdlib operation.
    if os.name == "posix":
        fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write_state(lease, body, expected):
    next_revision = 0 if expected is None else expected["State"]["Revision"] + 1
    if body.get("Revision") != next_revision:
        raise JournalError("journal revision must advance exactly once")
    _validate(body, lease)
    raw = _state_bytes(body)
    if len(raw) > MAX_STATE_BYTES:
        raise JournalError("journal exceeds byte budget")
    # Atomic replacement of one sidecar, not atomic replacement of two CSVs.
    # Cooperating writers serialize through the persistent OS lock.
    fd, name = tempfile.mkstemp(prefix=".atei-pair-state-", suffix=".tmp", dir=lease.directory)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if _read_state(lease, missing_ok=True) != expected:
            raise JournalError("journal changed before update")
        _lease(lease)
        os.replace(temp, lease.directory / STATE_NAME)
        _sync_directory(lease.directory)
        record = _read_state(lease)
        if record["State"] != body:
            raise JournalError("journal read-back mismatch")
        return record
    finally:
        temp.unlink(missing_ok=True)


def _owner_bytes(owner):
    return _canonical({"OwnerMarkerId": _digest(owner), "Owner": owner})


def _verify_backup_owner_path(baseline_directory, root):
    resolved = _root(root).resolve(strict=True)
    path = resolved / BACKUP_OWNER_NAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise JournalError("backup root lacks exclusive ownership marker") from None
    if not _regular(info):
        raise JournalError("backup owner marker must be a plain single-link file")
    raw = _read_plain(path, MAX_OWNER_BYTES)
    try:
        record = json.loads(raw.decode("ascii"))
        if not isinstance(record, dict) or set(record) != {"OwnerMarkerId", "Owner"}:
            raise JournalError("invalid backup owner marker envelope")
        owner = record["Owner"]
        keys = {"SchemaVersion", "Kind", "BaselineDirectory", "BackupRoot"}
        if (not isinstance(owner, dict) or set(owner) != keys
                or type(owner["SchemaVersion"]) is not int or owner["SchemaVersion"] != 1
                or owner["Kind"] != "ATEI_BACKUP_ROOT_OWNER"
                or not isinstance(owner["BaselineDirectory"], str)
                or not isinstance(owner["BackupRoot"], str)):
            raise JournalError("unsupported backup owner marker schema")
        if raw != _owner_bytes(owner):
            raise JournalError("backup owner marker checksum or canonical format mismatch")
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise JournalError("invalid backup owner marker encoding or syntax") from exc
    if owner["BackupRoot"] != str(resolved):
        raise JournalError("backup owner marker belongs to another backup root")
    if owner["BaselineDirectory"] != baseline_directory:
        raise JournalError("backup root is owned by another baseline directory")
    return record


def verify_backup_owner(lease, backup_root):
    """Verify backup_root has an intact exclusive ownership marker for lease.directory."""
    _lease(lease)
    resolved = _root(backup_root).resolve(strict=True)
    if str(resolved) != str(backup_root):
        raise JournalError("backup root identity changed")
    return _verify_backup_owner_path(str(lease.directory), resolved)


def _claim_backup_owner(lease, root):
    _lease(lease)
    resolved = _root(root).resolve(strict=True)
    dest = resolved / BACKUP_OWNER_NAME
    if os.path.lexists(dest):
        return _verify_backup_owner_path(str(lease.directory), resolved)
    owner = {
        "SchemaVersion": 1,
        "Kind": "ATEI_BACKUP_ROOT_OWNER",
        "BaselineDirectory": str(lease.directory),
        "BackupRoot": str(resolved),
    }
    raw = _owner_bytes(owner)
    if len(raw) > MAX_OWNER_BYTES:
        raise JournalError("backup owner marker exceeds byte budget")
    with tempfile.TemporaryDirectory(prefix=".atei-owner-", dir=resolved) as tmp:
        draft = Path(tmp) / "owner.json"
        with draft.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            # Atomic no-clobber claim; concurrent baselines fail closed on read-back.
            os.link(draft, dest)
        except FileExistsError:
            pass
    _sync_directory(resolved)
    return _verify_backup_owner_path(str(lease.directory), resolved)


def _load_versions(body):
    root = _root(body["BackupRoot"])
    resolved = root.resolve(strict=True)
    if str(resolved) != body["BackupRoot"]:
        raise JournalError("backup root identity changed")
    _verify_backup_owner_path(body["BaselineDirectory"], resolved)
    base = load_pair_version(resolved, body["CommittedVersionId"])
    pending = body["Pending"]
    candidate = load_pair_version(resolved, pending["CandidateVersionId"]) if pending else None
    return base, candidate


def _live_bytes(lease, name):
    path = lease.directory / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not _regular(info):
        raise JournalError("unsafe compatibility CSV")
    return _read_plain(path, MAX_CSV_BYTES)


def _diagnose(lease, body):
    base, candidate = _load_versions(body)
    names = (TREE_NAME, CLASS_NAME)
    live = tuple(_live_bytes(lease, name) for name in names)
    if live != tuple(_live_bytes(lease, name) for name in names):
        raise JournalError("compatibility CSV changed during inspection")
    base_bytes = (base.tree_bytes, base.class_bytes)
    new_bytes = (candidate.tree_bytes, candidate.class_bytes) if candidate else (None, None)
    files = {}
    for name, value, old, new in zip(names, live, base_bytes, new_bytes):
        files[name] = ("MISSING" if value is None else
                       "BOTH" if candidate and value == old == new else
                       "BASE" if value == old else
                       "CANDIDATE" if candidate and value == new else "UNKNOWN")
    if not candidate:
        status = "COMMITTED_PAIR_INTACT" if live == base_bytes else "STOP_COMMITTED_PAIR_DIVERGED"
    elif live == base_bytes:
        status = "BASE_INTACT_PENDING"
    elif live == new_bytes:
        status = "CANDIDATE_COMPLETE_UNCOMMITTED"
    elif "UNKNOWN" in files.values():
        status = "STOP_UNKNOWN_COMPATIBILITY_CONTENT"
    else:
        status = "RECOVERY_REQUIRED_KNOWN_FILES"
    _lease(lease)
    return {"Status": status, "CompatibilityFiles": files,
            "CommittedVersionId": base.version_id,
            "CandidateVersionId": candidate.version_id if candidate else None,
            "RecoveryRequired": status not in ("COMMITTED_PAIR_INTACT",),
            "PowerLossDurabilityVerified": False, "FormalFilesModified": False,
            "Approved": False}


def initialize_journal(lease, backup_root, expected_hashes):
    """Initialize pointer only from an exact reviewed, verified backed-up pair."""
    _lease(lease)
    if _read_state(lease, missing_ok=True) is not None:
        raise JournalError("journal already initialized")
    root = _root(backup_root).resolve(strict=True)
    pair = lease.capture_reviewed_pair(lease.directory / TREE_NAME,
                                       lease.directory / CLASS_NAME, expected_hashes)
    if load_pair_version(root, pair.version_id) != pair:
        raise JournalError("initial backup differs from live baseline")
    _claim_backup_owner(lease, root)
    body = {"SchemaVersion": 1, "BaselineDirectory": str(lease.directory),
            "BackupRoot": str(root), "Generation": 0, "Revision": 0,
            "CommittedVersionId": pair.version_id, "Pending": None, "LastResolved": None}
    return _write_state(lease, body, None)


def inspect_journal(lease):
    """Verify pointer, backup pair(s), and exact compatibility-file content."""
    record = _read_state(lease)
    return {**record, "Diagnosis": _diagnose(lease, record["State"])}


def _expected(lease, expected_state_id):
    record = _read_state(lease)
    if record["StateId"] != _id(expected_state_id):
        raise JournalError("stale journal state")
    return record


def prepare_transaction(lease, expected_state_id, *, candidate_version_id,
                        task_preview_id, materialization_id):
    """Persist intent only. Caller must separately verify task and approval."""
    candidate, task, materialization = map(_id, (candidate_version_id,
                                                task_preview_id, materialization_id))
    record = _expected(lease, expected_state_id)
    body = record["State"]
    if body["Pending"] is not None:
        raise JournalError("unresolved transaction already exists")
    if _diagnose(lease, body)["Status"] != "COMMITTED_PAIR_INTACT":
        raise JournalError("committed pair diverged")
    if candidate == body["CommittedVersionId"]:
        raise JournalError("no-change pair is not a version transition")
    load_pair_version(body["BackupRoot"], candidate)
    next_body = {**body, "Revision": body["Revision"] + 1}
    # Leave room for the corresponding resolution even at the revision limit.
    if next_body["Revision"] >= MAX_STATE_REVISION:
        raise JournalError("journal revision budget exhausted")
    pending = {"TransactionId": _transaction_id(next_body, candidate, task, materialization),
               "BaseVersionId": body["CommittedVersionId"], "CandidateVersionId": candidate,
               "TaskPreviewId": task, "MaterializationId": materialization}
    return _write_state(lease, {**next_body, "Pending": pending}, record)


def resolve_transaction(lease, expected_state_id, *, disposition):
    """Record resolution only after exact old/new compatibility pair exists.

    This does not restore files, authorize a write, or publish the task.
    A future transaction orchestrator must invoke this only after its
    corresponding durable work and explicit human confirmation.
    """
    if disposition not in ("COMMITTED", "ABORTED"):
        raise JournalError("invalid disposition")
    record = _expected(lease, expected_state_id)
    body, pending = record["State"], record["State"]["Pending"]
    if pending is None:
        raise JournalError("no pending transaction")
    required = ("CANDIDATE_COMPLETE_UNCOMMITTED" if disposition == "COMMITTED"
                else "BASE_INTACT_PENDING")
    if _diagnose(lease, body)["Status"] != required:
        raise JournalError("compatibility pair not ready for requested resolution")
    resolved = {**body, "Revision": body["Revision"] + 1, "Pending": None,
                "LastResolved": {"TransactionId": pending["TransactionId"],
                                 "Disposition": disposition}}
    if disposition == "COMMITTED":
        resolved["CommittedVersionId"] = pending["CandidateVersionId"]
        resolved["Generation"] += 1
    return _write_state(lease, resolved, record)
