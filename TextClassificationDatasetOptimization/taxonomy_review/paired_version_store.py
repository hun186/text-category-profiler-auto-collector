"""Content-addressed backup of a taxonomy pair, not a committed generation.

Only a caller-supplied isolated backup root is written. Existing versions
are never replaced or deleted by this API. Future cooperative transaction
lock/journal must bind capture to the live baseline and committed pointer.
Atomic no-replace publication requires hard-link support on the backup
filesystem; unsupported filesystems fail closed. No power-loss guarantee.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile

from taxonomy_review.archive_staging import _isolated_root
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review.paired_delta_plan import (
    TREE_HEADERS, HEADERS, MAX_CSV_BYTES, _parse_csv_bytes,
    _validate_edges, _metadata,
)

TREE_NAME = "2-1.TopicTree_old.csv"
CLASS_NAME = "2-2.ClassTable_old.csv"
MANIFEST_NAME = "pair-version.json"
VERSION = re.compile(r"[0-9a-f]{64}")
MAX_MANIFEST_BYTES = 4096
DEFAULT_RETAIN_COMPLETE_VERSIONS = 10


class PairVersionError(ValueError):
    pass


@dataclass(frozen=True)
class PairVersion:
    version_id: str
    tree_bytes: bytes
    class_bytes: bytes
    tree_sha256: str
    class_sha256: str

    def manifest(self):
        return {"SchemaVersion": 1, "Kind": "ATEI_TAXONOMY_PAIR_BACKUP",
                "VersionId": self.version_id,
                "Files": {
                    TREE_NAME: {"Sha256": self.tree_sha256, "Bytes": len(self.tree_bytes)},
                    CLASS_NAME: {"Sha256": self.class_sha256, "Bytes": len(self.class_bytes)},
                }}


def make_pair_version(tree_bytes, class_bytes):
    """Validate and preserve original bytes, including legacy formatting."""
    th, _, tree = _parse_csv_bytes(tree_bytes, TREE_HEADERS, TREE_NAME)
    ch, _, meta = _parse_csv_bytes(class_bytes, HEADERS, CLASS_NAME)
    if not tree or not meta:
        raise PairVersionError("empty baseline pair")
    _validate_edges(tree)
    _metadata(meta)
    identity = hashlib.sha256(("ATEI_PAIR_BACKUP_V1\n" + th + "\n" + ch).encode("ascii")).hexdigest()
    return PairVersion(identity, tree_bytes, class_bytes, th, ch)


def _read_plain(path, limit):
    path = Path(path)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise PairVersionError("expected regular file, not symlink/reparse point")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
            raise PairVersionError("file changed while opening")
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise PairVersionError("file exceeds byte budget")
    return raw


def capture_pair(tree_path, class_path, expected_hashes):
    """Recheck both files against a reviewed hash pair; no live writes.

    Not an atomic read of two mutable filenames; the future lock is
    required for cooperating writers. Reject ordinary mid-read changes.
    """
    if (not isinstance(expected_hashes, dict)
            or set(expected_hashes) != {"base_tree", "base_class"}
            or any(not isinstance(v, str) or not VERSION.fullmatch(v)
                   for v in expected_hashes.values())):
        raise PairVersionError("both reviewed baseline hashes required")
    expected = dict(expected_hashes)
    tree, meta = Path(tree_path), Path(class_path)
    if tree.resolve(strict=True) == meta.resolve(strict=True) or os.path.samefile(tree, meta):
        raise PairVersionError("baseline files must be distinct")
    first = (_read_plain(tree, MAX_CSV_BYTES), _read_plain(meta, MAX_CSV_BYTES))
    pair = make_pair_version(*first)
    if expected != {"base_tree": pair.tree_sha256, "base_class": pair.class_sha256}:
        raise PairVersionError("baseline pair changed since preview")
    if first != (_read_plain(tree, MAX_CSV_BYTES), _read_plain(meta, MAX_CSV_BYTES)):
        raise PairVersionError("baseline pair changed during capture")
    return pair


def _canonical_manifest(pair):
    return json.dumps(pair.manifest(), sort_keys=True, ensure_ascii=True,
                      separators=(",", ":")).encode("ascii")


def _read_backup(path, version_id):
    # Bounded, STORED-only private format; exact names and no extra members.
    raw = _read_plain(path, 2 * MAX_CSV_BYTES + MAX_MANIFEST_BYTES + 4096)
    import io
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) != 3 or {i.filename for i in entries} != {TREE_NAME, CLASS_NAME, MANIFEST_NAME}:
                raise PairVersionError("invalid pair backup members")
            for info in entries:
                limit = MAX_MANIFEST_BYTES if info.filename == MANIFEST_NAME else MAX_CSV_BYTES
                if (info.orig_filename != info.filename or info.is_dir() or info.flag_bits & 1
                        or info.compress_type != zipfile.ZIP_STORED
                        or info.file_size > limit or info.compress_size != info.file_size):
                    raise PairVersionError("invalid pair backup member format")
            pair = make_pair_version(archive.read(TREE_NAME), archive.read(CLASS_NAME))
            if pair.version_id != version_id or archive.read(MANIFEST_NAME) != _canonical_manifest(pair):
                raise PairVersionError("pair backup identity or manifest mismatch")
            return pair
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise PairVersionError("invalid pair backup ZIP") from exc


def load_pair_version(backup_root, version_id):
    """Read verified backup, not the currently committed taxonomy."""
    if not isinstance(version_id, str) or not VERSION.fullmatch(version_id):
        raise PairVersionError("invalid version ID")
    from taxonomy_review.archive_path_preview import _root
    root = _root(backup_root)
    return _read_backup(root / ("pair-" + version_id + ".zip"), version_id)


def save_pair_version(pair, *, backup_root, training_scan_roots,
                      archive_root=DEFAULT_ARCHIVE_ROOT):
    """Save a complete pair without clobbering any existing version.

    No retention pruning, current pointer, approval, restore or live update.
    Read-back verification is performed before and after no-replace link.
    """
    if not isinstance(pair, PairVersion) or pair != make_pair_version(pair.tree_bytes, pair.class_bytes):
        raise PairVersionError("invalid pair version object")
    root = _isolated_root(backup_root, training_scan_roots, archive_root)
    dest = root / ("pair-" + pair.version_id + ".zip")
    # Avoid building a second copy for an already verified exact version.
    if os.path.lexists(dest):
        if _read_backup(dest, pair.version_id) != pair:
            raise PairVersionError("existing backup differs")
        return _result(pair, dest, False)
    with tempfile.TemporaryDirectory(prefix="atei-pair-", dir=root) as tmp:
        draft = Path(tmp) / "draft.zip"
        with draft.open("xb") as handle:
            with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr(TREE_NAME, pair.tree_bytes)
                archive.writestr(CLASS_NAME, pair.class_bytes)
                archive.writestr(MANIFEST_NAME, _canonical_manifest(pair))
            handle.flush()
            os.fsync(handle.fileno())
        if _read_backup(draft, pair.version_id) != pair:
            raise PairVersionError("staged backup verification failed")
        try:
            # Atomic no-clobber operation; do not fall back to replace/copy.
            os.link(draft, dest)
            created = True
        except FileExistsError:
            created = False
        if _read_backup(dest, pair.version_id) != pair:
            raise PairVersionError("published backup verification failed")
    return _result(pair, dest, created)


def _result(pair, dest, created):
    return {"VersionId": pair.version_id, "BackupPath": str(dest),
            "BackupCreated": created, "BackupVerified": True,
            "Manifest": pair.manifest(), "DefaultRetentionTarget": DEFAULT_RETAIN_COMPLETE_VERSIONS,
            "RetentionPruned": False, "CommittedGeneration": False,
            "LiveBaselineModified": False, "Approved": False,
            "PowerLossDurabilityVerified": False, "TrainingManifestRequired": False}
