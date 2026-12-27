"""Isolated temporary archive materialization, not publication.

Caller must declare ALL training scan roots and provide reviewed archive
hashes/path-preview ID. Only private scratch files are written. There is no
GUI/apply entry point. Assumes cooperative local filesystem users; not a
sandbox against malicious same-account writers or a crash recovery journal.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile
import zlib

from taxonomy_review import task_zip_plan as zp
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, _root, _real_directory, _single_wrapper_prefix, _units,
    plan_archive_paths,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LINK_CONTAINER = "文本元素據連結檔案"
DEVICES = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)$")


class StagingError(ValueError):
    pass


def _overlaps(a, b):
    # Conservatively casefold even on POSIX for cross-platform plans.
    aa, bb = tuple(x.casefold() for x in a.parts), tuple(x.casefold() for x in b.parts)
    common = min(len(aa), len(bb))
    return aa[:common] == bb[:common]


def _isolated_root(staging_root, scan_roots, archive_root):
    if isinstance(scan_roots, (str, bytes, os.PathLike)):
        raise StagingError("explicit nonempty training scan root collection required")
    roots = tuple(scan_roots)
    if not roots:
        raise StagingError("explicit nonempty training scan root collection required")
    scratch = _root(staging_root)
    protected = [_root(p) for p in (*roots, archive_root, REPO_ROOT)]
    # Also check resolved paths, conservatively rejecting aliases.
    if any(_overlaps(scratch, p) or _overlaps(scratch.resolve(), p.resolve()) for p in protected):
        raise StagingError("staging root overlaps archive/repository/training scan root")
    return scratch


def _copy_snapshot(source, destination, expected):
    if not source.is_file():
        raise StagingError("source must be a regular file")
    digest = hashlib.sha256()
    count = 0
    with source.open("rb") as reader, destination.open("xb") as writer:
        if not stat.S_ISREG(os.fstat(reader.fileno()).st_mode):
            raise StagingError("source must be a regular file")
        while chunk := reader.read(zp.READ_CHUNK):
            count += len(chunk)
            if count > zp.MAX_ARCHIVE_BYTES:
                raise StagingError("compressed archive exceeds budget")
            digest.update(chunk)
            writer.write(chunk)
    if digest.hexdigest() != expected:
        raise StagingError("source archive changed since preview")


def _validate_destination(parts, *parents):
    for name in parts:
        if (_units(name) > 255 or DEVICES.fullmatch(name.split(".", 1)[0].rstrip(" "))
                or name != name.strip()):
            raise StagingError(f"unsafe Windows destination component: {name!r}")
    for parent in parents:
        if _units(str(parent.joinpath(*parts))) >= 32767:
            raise StagingError("member destination exceeds Windows path ceiling")


def _stage1_keep(parts):
    if any(p.casefold() == LINK_CONTAINER.casefold() for p in parts[:-1]):
        if parts[-1] in zp.CANDIDATES:
            raise StagingError("candidate CSV inside excluded link container")
        return False
    if zp._stage1_link_path(parts):
        return False
    if zp._legacy_train_like(parts):
        raise StagingError("unexpected train-like file in stage 1")
    return True


def _extract(snapshot, local, final, stage, expected):
    """Extract verified regular files only, rechecking actual stream and CRC."""
    local.mkdir()
    count = 0
    excluded = 0
    total = 0
    with snapshot.open("rb") as handle, zipfile.ZipFile(handle) as archive:
        zp._inventory_open(archive)
        ordered = sorted(archive.infolist(), key=lambda info: info.header_offset)
        offsets = [i.header_offset for i in ordered] + [archive.start_dir]
        if any(a >= b for a, b in zip(offsets, offsets[1:])):
            raise StagingError("overlapping ZIP member offsets")
        # Validate destinations before creating any member. Empty dirs are
        # deliberately omitted, including empty excluded link containers.
        file_entries = [
            (info, boundary, zp._parts(info))
            for info, boundary in zip(ordered, offsets[1:])
            if not info.is_dir()
        ]
        wrapper = _single_wrapper_prefix([parts for _, _, parts in file_entries])
        selected = []
        for info, boundary, parts in file_entries:
            if stage == 1 and not _stage1_keep(parts):
                excluded += 1
                continue
            dest_parts = parts[1:] if wrapper is not None else parts
            _validate_destination(dest_parts, local, final)
            if stage == 3 and zp._legacy_train_like(parts):
                if zp._label(parts) is None or not parts[-1].lower().endswith(".txt"):
                    raise StagingError("unexpected train-like file in stage 3")
            selected.append((info, boundary, dest_parts))
        for info, boundary, dest_parts in selected:
            target = local.joinpath(*dest_parts)
            # Fresh private root; create only regular files, never restore
            # ZIP permission bits or follow archive-supplied link metadata.
            target.parent.mkdir(parents=True, exist_ok=True)
            for parent in (target.parent, *target.parent.parents):
                _real_directory(parent)
                if parent == local:
                    break
            size, crc = 0, 0
            with target.open("xb") as output:
                for chunk in zp._member_chunks(handle, info, boundary):
                    size += len(chunk)
                    total += len(chunk)
                    if (size > info.file_size or size > zp.MAX_MEMBER_BYTES
                            or total > zp.MAX_TOTAL_BYTES):
                        raise StagingError("actual extraction size exceeds budget")
                    crc = zlib.crc32(chunk, crc)
                    output.write(chunk)
            if size != info.file_size or crc != info.CRC:
                raise StagingError("extraction size/CRC mismatch")
            count += 1
        if zp._archive_hash(handle) != expected:
            raise StagingError("private snapshot changed during extraction")
    return {
        "ExtractedFiles": count,
        "ExcludedFiles": excluded,
        "ExtractedBytes": total,
        "StrippedWrapperDir": wrapper,
    }


@contextmanager
def stage_task_archives(stage1, stage2, stage3, *, domain, topic, task_date,
                        expected_archive_hashes, expected_path_preview_id,
                        staging_root, training_scan_roots,
                        archive_root=DEFAULT_ARCHIVE_ROOT):
    """Yield a temporary materialized task, automatically remove on exit.

    No publication, baseline writes, input ZIP mutation, or task approval.
    The root list is an explicit caller contract, not scanner discovery.
    Power loss/process termination can leave scratch; recovery is future work.
    """
    if (not isinstance(expected_archive_hashes, dict)
            or set(expected_archive_hashes) != {"Stage1", "Stage2", "Stage3"}
            or any(not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v)
                   for v in expected_archive_hashes.values())):
        raise StagingError("all three reviewed archive SHA-256 hashes required")
    hashes = dict(expected_archive_hashes)
    # The destination preview intentionally preserves selected source spelling
    # and basenames. Windows resolve() can expand short path aliases/change
    # spelling; validate distinct real sources separately from naming.
    selected = tuple(Path(p).absolute() for p in (stage1, stage2, stage3))
    sources = zp._input_paths(*selected)
    root = _isolated_root(staging_root, training_scan_roots, archive_root)
    plan = plan_archive_paths(*selected, domain, topic, task_date, archive_root=archive_root)
    if plan["PathPreviewId"] != expected_path_preview_id:
        raise StagingError("destination preview changed")
    with tempfile.TemporaryDirectory(prefix="atei-stage-", dir=root) as temporary:
        work = Path(temporary)
        snapshots = []
        for n, source in enumerate(sources, 1):
            folder = work / f"input-{n}"
            folder.mkdir()
            snapshot = folder / selected[n - 1].name
            _validate_destination((snapshot.name,), folder)
            _copy_snapshot(source, snapshot, hashes[f"Stage{n}"])
            snapshots.append(snapshot)
        report, _ = zp.verify_three_stage(*snapshots)
        actual = {stage: stats["ArchiveSha256"]
                  for stage, stats in report["ArchiveVerification"].items()}
        if actual != hashes:
            raise StagingError("snapshot hash differs from preview")
        payload = work / "payload"
        payload.mkdir()
        stages = []
        for n, (snapshot, target) in enumerate(zip(snapshots, plan["Stages"]), 1):
            final = Path(target["Destination"])
            local = payload / final.name
            _validate_destination((final.name,), payload, final.parent)
            if n == 2:
                _copy_snapshot(snapshot, local, hashes["Stage2"])
                stats = {"CopiedZip": True, "ExtractedFiles": 0}
            else:
                stats = _extract(snapshot, local, final, n, hashes[f"Stage{n}"])
            stages.append({"Stage": n, "StagedPath": str(local), **stats})
        yield {
            "Mode": "ISOLATED_TEMPORARY_STAGING",
            "StagedTaskDirectory": str(payload), "Stages": stages,
            "ArchiveSha256": hashes, "PathPreviewId": plan["PathPreviewId"],
            "DeclaredRootsChecked": True, "AllScanRootsDiscovered": False,
            "SourceHashesBound": True, "PayloadIntegrityVerified": True,
            "SafePublicationVerified": False, "Published": False,
            "SameTaskVerified": False, "Approved": False,
            "ScratchFilesCreated": True, "FormalFilesModified": False,
            "TrainingManifestRequired": False,
        }
