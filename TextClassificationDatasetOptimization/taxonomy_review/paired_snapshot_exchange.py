"""ATEI-004 producer-side opt-in immutable paired snapshot exchange contract.

Provides a strictly verified, frozen-per-run paired taxonomy snapshot
(`2-1.TopicTree_old.csv`, `2-2.ClassTable_old.csv`, and canonical
`snapshot-manifest.json`) for future opt-in consumption by
`hun186/text-category-profiler` without runtime cross-repo imports.

Safety invariants:
- `resolve_effective_snapshot` and `verify_frozen_snapshot` are strictly
  read-only and NEVER create `.atei-pair-writer.lock` or write any bytes.
- Never serves pending, active-task, diverged, or unowned baselines; only an
  intact committed pair (or an explicit opt-in uninitialized compatibility
  fallback) may be resolved.
- `export_frozen_snapshot` writes ONLY inside an isolated `export_root`
  outside all declared `training_scan_roots`, `archive_root`, and `REPO_ROOT`,
  using kernel atomic no-replace directory rename (`_rename_noreplace`) so
  consumers never observe partial snapshots and existing snapshots are never
  overwritten.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import tempfile

from taxonomy_review import archive_publication as pub
from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review import transaction_diagnostics as diag
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, _component, _real_directory, _root,
)
from taxonomy_review.class_table_metadata import DEFAULT_TREE
from taxonomy_review.paired_writer_lock import (
    LOCK_NAME, MAX_WAIT_SECONDS, PairLockBusy, PairLockError,
    _directory, _regular,
)

SNAPSHOT_MANIFEST_NAME = "snapshot-manifest.json"
MAX_SNAPSHOT_MANIFEST_BYTES = 16384
SOURCES = ("COMMITTED_JOURNAL_PAIR", "UNINITIALIZED_COMPATIBILITY_FALLBACK")


class SnapshotExchangeError(ValueError):
    pass


def _manifest_bytes(body):
    return journal._canonical({"SnapshotId": journal._digest(body), "Snapshot": body})


def _is_provenance_absolute_path(value):
    if not isinstance(value, str) or not value or any(ord(ch) < 32 for ch in value):
        return False
    return PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()


def _validate_manifest_body(body):
    keys = {
        "SchemaVersion", "Kind", "Source", "BaselineDirectory",
        "Generation", "CommittedStateId", "BackupOwnerMarkerId", "BackupPath",
        "VersionId", "Files", "FrozenPerRun", "Approved",
    }
    if (not isinstance(body, dict) or set(body) != keys
            or type(body["SchemaVersion"]) is not int or body["SchemaVersion"] != 1
            or body["Kind"] != "ATEI_IMMUTABLE_PAIRED_SNAPSHOT"
            or body["Source"] not in SOURCES
            or not _is_provenance_absolute_path(body["BaselineDirectory"])
            or body["FrozenPerRun"] is not True
            or body["Approved"] is not False):
        raise SnapshotExchangeError("unsupported paired snapshot manifest schema")
    journal._id(body["VersionId"])
    if body["Source"] == "COMMITTED_JOURNAL_PAIR":
        if type(body["Generation"]) is not int or not 0 <= body["Generation"] <= 10**12:
            raise SnapshotExchangeError("invalid committed generation in snapshot manifest")
        journal._id(body["CommittedStateId"])
        journal._id(body["BackupOwnerMarkerId"])
        if not _is_provenance_absolute_path(body["BackupPath"]):
            raise SnapshotExchangeError("invalid backup path in snapshot manifest")
    else:
        if any(body[k] is not None for k in (
            "Generation", "CommittedStateId", "BackupOwnerMarkerId", "BackupPath"
        )):
            raise SnapshotExchangeError("fallback snapshot must not claim committed journal metadata")

    files = body["Files"]
    if not isinstance(files, dict) or set(files) != {store.TREE_NAME, store.CLASS_NAME}:
        raise SnapshotExchangeError("invalid Files table in snapshot manifest")
    for name in (store.TREE_NAME, store.CLASS_NAME):
        entry = files[name]
        if (not isinstance(entry, dict) or set(entry) != {"Sha256", "Bytes"}
                or type(entry["Bytes"]) is not int or not 1 <= entry["Bytes"] <= store.MAX_CSV_BYTES):
            raise SnapshotExchangeError(f"invalid file metadata for {name}")
        journal._id(entry["Sha256"])


def _build_descriptor(*, source, baseline_dir, pair, generation=None,
                      committed_state_id=None, backup_owner_marker_id=None,
                      backup_path=None):
    body = {
        "SchemaVersion": 1,
        "Kind": "ATEI_IMMUTABLE_PAIRED_SNAPSHOT",
        "Source": source,
        "BaselineDirectory": str(baseline_dir),
        "Generation": generation,
        "CommittedStateId": committed_state_id,
        "BackupOwnerMarkerId": backup_owner_marker_id,
        "BackupPath": backup_path,
        "VersionId": pair.version_id,
        "Files": {
            store.TREE_NAME: {"Sha256": pair.tree_sha256, "Bytes": len(pair.tree_bytes)},
            store.CLASS_NAME: {"Sha256": pair.class_sha256, "Bytes": len(pair.class_bytes)},
        },
        "FrozenPerRun": True,
        "Approved": False,
    }
    _validate_manifest_body(body)
    return {
        "SnapshotId": journal._digest(body),
        "Snapshot": body,
        "FilesModified": False,
        "LockFileCreated": False,
    }


def _read_uninitialized_pair(directory):
    tree_path = directory / store.TREE_NAME
    class_path = directory / store.CLASS_NAME
    for path in (tree_path, class_path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            raise SnapshotExchangeError(f"missing baseline CSV: {path.name}") from None
        if not _regular(info):
            raise SnapshotExchangeError(f"baseline must be a plain single-link file: {path.name}")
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
        raise SnapshotExchangeError("baseline pair changed during read-only snapshot resolution")
    return pair


def resolve_effective_snapshot(baseline_dir=DEFAULT_TREE.parent, *,
                               allow_uninitialized_fallback=False,
                               timeout=0.0):
    """Resolve the current immutable paired snapshot strictly read-only.

    Returns `(descriptor, PairVersion)`. Never creates `.atei-pair-writer.lock`
    or writes to disk. Refuses pending, active-task, diverged, or unowned
    baselines.
    """
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or not 0 <= timeout <= MAX_WAIT_SECONDS):
        raise PairLockError("timeout must be finite and between 0 and 60 seconds")
    directory = _directory(baseline_dir)
    present = {name: os.path.lexists(directory / name) for name in diag.SIDECARS}

    if not present[LOCK_NAME]:
        if any(present[name] for name in diag.SIDECARS if name != LOCK_NAME):
            raise SnapshotExchangeError(
                "ATEI state sidecars present without persistent writer lock; refusing snapshot"
            )
        if not allow_uninitialized_fallback:
            raise SnapshotExchangeError(
                "baseline journal not initialized; explicit allow_uninitialized_fallback=True required"
            )
        pair = _read_uninitialized_pair(directory)
        if any(os.path.lexists(directory / name) for name in diag.SIDECARS):
            raise SnapshotExchangeError(
                "writer lock or journal sidecar appeared during fallback read; retry"
            )
        return _build_descriptor(
            source="UNINITIALIZED_COMPATIBILITY_FALLBACK",
            baseline_dir=directory,
            pair=pair,
        ), pair

    try:
        with diag._existing_writer_lock(directory, timeout=timeout) as lease:
            has_pair = os.path.lexists(directory / journal.STATE_NAME)
            has_task = os.path.lexists(directory / coord.TASK_STATE_NAME)
            has_ret = any(
                os.path.lexists(directory / name)
                for name in diag.SIDECARS
                if name not in (LOCK_NAME, journal.STATE_NAME, coord.TASK_STATE_NAME)
            )
            if not has_pair:
                if has_task or has_ret:
                    raise SnapshotExchangeError(
                        "task or retention sidecar present without pair journal"
                    )
                if not allow_uninitialized_fallback:
                    raise SnapshotExchangeError(
                        "baseline journal not initialized; explicit allow_uninitialized_fallback=True required"
                    )
                pair = _read_uninitialized_pair(directory)
                lease.check()
                if any(
                    os.path.lexists(directory / name)
                    for name in diag.SIDECARS
                    if name != LOCK_NAME
                ):
                    raise SnapshotExchangeError(
                        "journal sidecar appeared during fallback read; retry"
                    )
                return _build_descriptor(
                    source="UNINITIALIZED_COMPATIBILITY_FALLBACK",
                    baseline_dir=directory,
                    pair=pair,
                ), pair

            task_info = coord.inspect_task_state(lease)
            pair_info = task_info["PairState"]
            pair_body = pair_info["State"]
            pair_diag = pair_info["Diagnosis"]
            task_state = task_info["TaskState"]
            if (pair_body["Pending"] is not None
                    or pair_diag["Status"] != "COMMITTED_PAIR_INTACT"
                    or (task_state is not None and task_state["State"]["Active"] is not None)):
                raise SnapshotExchangeError(
                    "baseline has pending, active, or diverged transaction; refusing snapshot"
                )
            backup_root = _root(pair_body["BackupRoot"]).resolve(strict=True)
            if str(backup_root) != pair_body["BackupRoot"]:
                raise SnapshotExchangeError("backup root identity changed")
            owner = journal.verify_backup_owner(lease, backup_root)
            pair = store.load_pair_version(backup_root, pair_body["CommittedVersionId"])
            live_tree = store._read_plain(directory / store.TREE_NAME, store.MAX_CSV_BYTES)
            live_class = store._read_plain(directory / store.CLASS_NAME, store.MAX_CSV_BYTES)
            if (live_tree, live_class) != (pair.tree_bytes, pair.class_bytes):
                raise SnapshotExchangeError("live baseline diverged from committed backup")
            descriptor = _build_descriptor(
                source="COMMITTED_JOURNAL_PAIR",
                baseline_dir=directory,
                pair=pair,
                generation=pair_body["Generation"],
                committed_state_id=pair_info["StateId"],
                backup_owner_marker_id=owner["OwnerMarkerId"],
                backup_path=str(backup_root / f"pair-{pair.version_id}.zip"),
            )
            return descriptor, pair
    except (PairLockBusy, PairLockError, journal.JournalError, coord.TaskCommitError,
            store.PairVersionError, FileNotFoundError) as exc:
        raise SnapshotExchangeError(str(exc)) from exc


def verify_frozen_snapshot(snapshot_dir):
    """Strictly read-only consumer verifier for an exported frozen snapshot directory."""
    root = _root(snapshot_dir).resolve(strict=True)
    _real_directory(root)
    names = sorted(p.name for p in root.iterdir())
    expected_names = sorted((store.TREE_NAME, store.CLASS_NAME, SNAPSHOT_MANIFEST_NAME))
    if names != expected_names:
        raise SnapshotExchangeError(
            f"frozen snapshot directory must contain exactly {expected_names}, got {names}"
        )
    paths = [root / name for name in (store.TREE_NAME, store.CLASS_NAME, SNAPSHOT_MANIFEST_NAME)]
    for path in paths:
        if not _regular(path.lstat()):
            raise SnapshotExchangeError(f"snapshot entry must be a plain single-link file: {path.name}")

    limits = (store.MAX_CSV_BYTES, store.MAX_CSV_BYTES, MAX_SNAPSHOT_MANIFEST_BYTES)
    first = tuple(store._read_plain(p, limit) for p, limit in zip(paths, limits))
    tree_raw, class_raw, manifest_raw = first
    try:
        record = json.loads(manifest_raw.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SnapshotExchangeError("invalid snapshot manifest encoding or syntax") from exc
    if not isinstance(record, dict) or set(record) != {"SnapshotId", "Snapshot"}:
        raise SnapshotExchangeError("invalid snapshot manifest envelope")
    body = record["Snapshot"]
    _validate_manifest_body(body)
    if manifest_raw != _manifest_bytes(body):
        raise SnapshotExchangeError("snapshot manifest checksum or canonical format mismatch")

    pair = store.make_pair_version(tree_raw, class_raw)
    if pair.version_id != body["VersionId"]:
        raise SnapshotExchangeError("snapshot CSV pair version ID disagrees with manifest")
    expected_files = {
        store.TREE_NAME: {"Sha256": pair.tree_sha256, "Bytes": len(pair.tree_bytes)},
        store.CLASS_NAME: {"Sha256": pair.class_sha256, "Bytes": len(pair.class_bytes)},
    }
    if body["Files"] != expected_files:
        raise SnapshotExchangeError("snapshot file hashes or byte lengths disagree with manifest")

    second = tuple(store._read_plain(p, limit) for p, limit in zip(paths, limits))
    if first != second:
        raise SnapshotExchangeError("snapshot files changed during verification")
    return {
        "SnapshotId": record["SnapshotId"],
        "Snapshot": body,
        "SnapshotDirectory": str(root),
        "Verified": True,
        "FilesModified": False,
        "Approved": False,
    }, pair


def export_frozen_snapshot(baseline_dir, export_root, *,
                           snapshot_name=None,
                           allow_uninitialized_fallback=False,
                           expected_version_id=None,
                           training_scan_roots,
                           archive_root=DEFAULT_ARCHIVE_ROOT,
                           timeout=0.0):
    """Atomically export a frozen per-run paired snapshot into an isolated root.

    Writes ONLY inside `export_root` (verified outside all declared
    `training_scan_roots`, `archive_root`, and `REPO_ROOT`), never overwrites
    an existing snapshot directory (uses kernel atomic no-replace rename), and
    verifies the exported snapshot before and after publication.
    """
    isolated_export = staging._isolated_root(
        export_root, training_scan_roots, archive_root
    ).resolve(strict=True)
    descriptor, pair = resolve_effective_snapshot(
        baseline_dir,
        allow_uninitialized_fallback=allow_uninitialized_fallback,
        timeout=timeout,
    )
    if expected_version_id is not None:
        try:
            expected_vid = journal._id(expected_version_id)
        except journal.JournalError as exc:
            raise SnapshotExchangeError(str(exc)) from exc
        if pair.version_id != expected_vid:
            raise SnapshotExchangeError("resolved version ID differs from expected_version_id")

    target_name = (
        f"snapshot-{descriptor['SnapshotId'][:16]}"
        if snapshot_name is None else _component(snapshot_name)
    )
    if any(p.name.casefold() == target_name.casefold() for p in isolated_export.iterdir()):
        raise SnapshotExchangeError(f"snapshot destination already exists or collides: {target_name}")
    dest_dir = isolated_export / target_name
    manifest_raw = _manifest_bytes(descriptor["Snapshot"])
    if len(manifest_raw) > MAX_SNAPSHOT_MANIFEST_BYTES:
        raise SnapshotExchangeError("snapshot manifest exceeds byte budget")

    with tempfile.TemporaryDirectory(prefix=".atei-snap-stage-", dir=isolated_export) as tmp:
        staged = Path(tmp) / "payload"
        staged.mkdir()
        for name, data in (
            (store.TREE_NAME, pair.tree_bytes),
            (store.CLASS_NAME, pair.class_bytes),
            (SNAPSHOT_MANIFEST_NAME, manifest_raw),
        ):
            file_path = staged / name
            with file_path.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        journal._sync_directory(staged)
        pre_verified, pre_pair = verify_frozen_snapshot(staged)
        if pre_pair != pair or pre_verified["SnapshotId"] != descriptor["SnapshotId"]:
            raise SnapshotExchangeError("staged snapshot verification mismatch")
        try:
            pub._rename_noreplace(staged, dest_dir)
        except FileExistsError as exc:
            raise SnapshotExchangeError(f"snapshot destination already exists: {dest_dir}") from exc
        except (pub.PublicationError, OSError) as exc:
            raise SnapshotExchangeError(f"atomic snapshot publication failed: {exc}") from exc
    journal._sync_directory(isolated_export)

    verified, post_pair = verify_frozen_snapshot(dest_dir)
    if post_pair != pair or verified["SnapshotId"] != descriptor["SnapshotId"]:
        raise SnapshotExchangeError("published snapshot verification mismatch")
    return {
        "SnapshotId": verified["SnapshotId"],
        "Snapshot": verified["Snapshot"],
        "SnapshotDirectory": verified["SnapshotDirectory"],
        "Verified": True,
        "Exported": True,
        "BaselineFilesModified": False,
        "PowerLossDurabilityVerified": False,
        "Approved": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only ATEI-004 paired taxonomy snapshot resolution and verification."
    )
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_TREE.parent)
    parser.add_argument("--allow-uninitialized-fallback", action="store_true")
    parser.add_argument("--verify-snapshot", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=0.0)
    args = parser.parse_args(argv)
    try:
        if args.verify_snapshot is not None:
            result, _ = verify_frozen_snapshot(args.verify_snapshot)
        else:
            result, _ = resolve_effective_snapshot(
                args.baseline_dir,
                allow_uninitialized_fallback=args.allow_uninitialized_fallback,
                timeout=args.timeout,
            )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
