"""Internal pair-only rollback for interrupted, uncommitted transactions.

No forward commit, archive manipulation or user-facing apply API. A caller
must establish that archive publication has not begun and explicitly request
rollback of the exact pending state. Future full-task recovery must coordinate
archive state separately. Assumes cooperating local writers; noncooperating
editors can race the final check and replacement, and actual power-loss
durability is not verified.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile

from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review.paired_version_store import TREE_NAME, CLASS_NAME
from taxonomy_review.paired_writer_lock import _regular


class RecoveryError(ValueError):
    pass


NAMES = (TREE_NAME, CLASS_NAME)
KNOWN = {"BASE_INTACT_PENDING", "CANDIDATE_COMPLETE_UNCOMMITTED",
         "RECOVERY_REQUIRED_KNOWN_FILES"}


def _snapshot(lease, record, base, candidate):
    """Reject stale intent and any unknown/mutating compatibility content."""
    if journal._expected(lease, record["StateId"]) != record:
        raise RecoveryError("journal changed during recovery")
    live = tuple(journal._live_bytes(lease, name) for name in NAMES)
    if live != tuple(journal._live_bytes(lease, name) for name in NAMES):
        raise RecoveryError("compatibility files changed during recovery inspection")
    for value, old, new in zip(live, (base.tree_bytes, base.class_bytes),
                               (candidate.tree_bytes, candidate.class_bytes)):
        if value is not None and value != old and value != new:
            raise RecoveryError("unknown compatibility content; refusing rollback")
    return live


def _replace_known_file(lease, index, desired, expected_live, record, base, candidate):
    """Stage and verify a same-directory replacement, then recheck both files."""
    name = NAMES[index]
    target = lease.directory / name
    fd, temporary = tempfile.mkstemp(prefix=".atei-pair-restore-", suffix=".tmp",
                                     dir=lease.directory)
    draft = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(desired)
            handle.flush()
            os.fsync(handle.fileno())
        if journal._read_plain(draft, journal.MAX_CSV_BYTES) != desired:
            raise RecoveryError("staged restore bytes differ")
        if _snapshot(lease, record, base, candidate) != expected_live:
            raise RecoveryError("compatibility files changed before replacement")
        # Preserve existing permission bits when possible on POSIX. Windows
        # ACL inheritance and other filesystem metadata are not restored.
        if expected_live[index] is not None:
            info = target.lstat()
            if not _regular(info):
                raise RecoveryError("unsafe restore target")
            if os.name == "posix":
                os.chmod(draft, stat.S_IMODE(info.st_mode))
        lease.check()
        os.replace(draft, target)
        journal._sync_directory(lease.directory)
        expected_after = list(expected_live)
        expected_after[index] = desired
        if _snapshot(lease, record, base, candidate) != tuple(expected_after):
            raise RecoveryError("restored compatibility pair changed")
        return tuple(expected_after)
    finally:
        draft.unlink(missing_ok=True)


def rollback_pending_pair(lease, expected_state_id, *, expected_transaction_id,
                          pair_only_no_publication=False):
    """Restore exact committed backup bytes and mark the pending pair aborted.

    Explicit pair-only assertion required; this is NOT evidence that a task
    was never published and NOT a substitute for future human confirmation.
    The journal remains pending throughout all compatibility writes. If
    interrupted, repeat with the same state/transaction ID after diagnosis.
    No auto-overwrite of unknown bytes, no forward commit, no backup pruning.
    """
    if pair_only_no_publication is not True:
        raise RecoveryError("pair-only rollback requires confirmed no archive publication")
    record = journal._expected(lease, expected_state_id)
    body, pending = record["State"], record["State"]["Pending"]
    if pending is None:
        raise RecoveryError("no pending pair transaction")
    if pending["TransactionId"] != journal._id(expected_transaction_id):
        raise RecoveryError("stale transaction identity")
    base, candidate = journal._load_versions(body)
    diagnosis = journal._diagnose(lease, body)
    if diagnosis["Status"] not in KNOWN:
        raise RecoveryError("unknown compatibility content; refusing rollback")
    live = _snapshot(lease, record, base, candidate)
    restored = []
    for index, desired in enumerate((base.tree_bytes, base.class_bytes)):
        if live[index] == desired:
            continue
        live = _replace_known_file(lease, index, desired, live, record, base, candidate)
        restored.append(NAMES[index])
    # Both files must match the previously committed version and its verified
    # backup before the journal can be cleared. No change to Generation.
    result = journal.resolve_transaction(lease, record["StateId"], disposition="ABORTED")
    return {"Status": "PAIR_ROLLBACK_COMPLETE", "State": result,
            "TransactionId": pending["TransactionId"],
            "RestoredFiles": restored, "CommittedVersionId": base.version_id,
            "ArchivePublicationCheckedByEngine": False, "ArchiveFilesModified": False,
            "PowerLossDurabilityVerified": False, "Approved": False}
