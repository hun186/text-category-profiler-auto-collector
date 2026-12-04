"""Bounded read-only inventory of complete pair backup packages.

Backup filenames are content addresses, not an authoritative commit history.
Explicit protection IDs are advisory. Never infer deletion eligibility.
"""
from __future__ import annotations

import os
import re
import stat

from taxonomy_review import paired_version_store as store
from taxonomy_review.archive_path_preview import _root

BACKUP_NAME = re.compile(r"pair-([0-9a-f]{64})\.zip")
MAX_ENTRIES = 512
MAX_VERIFY_BYTES = 512 * 1024 * 1024


class BackupInventoryError(ValueError):
    pass


def _names(root):
    names = []
    with os.scandir(root) as entries:
        for entry in entries:
            if len(names) >= MAX_ENTRIES:
                raise BackupInventoryError("backup inventory entry budget exceeded")
            names.append(entry.name)
    return sorted(names)


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            getattr(info, "st_file_attributes", 0))


def _protected_ids(values):
    if isinstance(values, (str, bytes)):
        raise BackupInventoryError("protected IDs must be a collection")
    result = set()
    for index, value in enumerate(values):
        if index >= MAX_ENTRIES or not isinstance(value, str) or not store.VERSION.fullmatch(value):
            raise BackupInventoryError("invalid or excessive protected IDs")
        result.add(value)
    return result


def inspect_backup_inventory(backup_root, *, protected_version_ids=(),
                             retain=store.DEFAULT_RETAIN_COMPLETE_VERSIONS):
    """Count verified packages, not committed generations. No writes.

    Ordinary stat-change detection is not an atomic snapshot; any future
    retention operation needs authoritative history/references and locking.
    """
    if type(retain) is not int or not 1 <= retain <= 512:
        raise BackupInventoryError("retain must be an integer between 1 and 512")
    protected = _protected_ids(protected_version_ids)
    root = _root(backup_root)
    names = _names(root)
    signatures = {name: _signature((root / name).lstat()) for name in names}
    folded = {}
    for name in names:
        folded.setdefault(name.casefold(), []).append(name)
    verified, issues, unrecognized = [], [], []
    bytes_checked = 0
    for name in names:
        match = BACKUP_NAME.fullmatch(name)
        if match is None:
            unrecognized.append(name)
            continue
        version = match.group(1)
        path = root / name
        info = path.lstat()
        if _signature(info) != signatures[name]:
            raise BackupInventoryError("backup directory changed during inspection")
        issue = {"Name": name, "VersionId": version}
        if len(folded[name.casefold()]) != 1:
            issues.append({**issue, "Kind": "CASE_COLLISION"})
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            issues.append({**issue, "Kind": "UNSAFE_BACKUP_ENTRY"})
            continue
        maximum = 2 * store.MAX_CSV_BYTES + store.MAX_MANIFEST_BYTES + 4096
        if info.st_size > maximum:
            issues.append({**issue, "Kind": "BACKUP_EXCEEDS_FILE_BUDGET"})
            continue
        bytes_checked += info.st_size
        if bytes_checked > MAX_VERIFY_BYTES:
            raise BackupInventoryError("backup inventory verification byte budget exceeded")
        try:
            pair = store.load_pair_version(root, version)
        except (ValueError, OSError, RuntimeError, EOFError) as exc:
            issues.append({**issue, "Kind": "BACKUP_VERIFICATION_FAILED", "ErrorType": type(exc).__name__})
        else:
            verified.append({**issue, "Bytes": info.st_size, "Manifest": pair.manifest(),
                             "ExplicitlyProtected": version in protected})
        if _signature(path.lstat()) != signatures[name]:
            raise BackupInventoryError("backup changed during verification")
    if names != _names(root) or any(
            _signature((root / name).lstat()) != signatures[name] for name in names):
        raise BackupInventoryError("backup directory changed during inspection")
    present = {item["VersionId"] for item in verified}
    return {
        "Mode": "READ_ONLY_PAIR_BACKUP_INVENTORY",
        "BackupRoot": str(root), "VerifiedVersions": verified,
        "VerifiedCount": len(verified), "Issues": issues, "UnrecognizedEntries": unrecognized,
        "ProtectedVersionIds": sorted(protected), "ProtectedVersionsNotVerified": sorted(protected - present),
        "RetentionTarget": retain, "CountAboveTarget": max(0, len(verified) - retain),
        "ReferenceDiscoveryComplete": False, "CommitHistoryVerified": False,
        "AtomicInventorySnapshot": False, "DeletionEligibleVersions": [],
        "PruningAllowed": False, "RetentionPruned": False, "FilesModified": False, "Approved": False,
    }
