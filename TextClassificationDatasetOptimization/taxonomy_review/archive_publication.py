"""Internal isolated same-filesystem archive publication engine.

Stages verified three-stage task archives completely outside all declared
training scan roots, repository, and archive root, then publishes the complete
task directory into `<archive_root>/<domain>/<topic>/<YYYYMMDD>` via a single
same-filesystem kernel atomic no-replace directory rename (Linux `renameat2`
with `RENAME_NOREPLACE`, macOS `renamex_np` with `RENAME_EXCL`, Windows
`os.rename` / `MoveFileW`; unsupported platforms/filesystems fail closed).

No GUI/CLI apply, taxonomy CSV writes, backup pruning, or production archive
mutations here. Separate read-only preview and explicit human confirmation are
required for standalone archive-only publication. Cross-device staging fails
closed rather than copying partial `#T#[label]` trees into a scan root.
Portable Windows directory fsync and real power-loss durability are not
verified.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys
import tempfile

from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_zip_plan as zp
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, _child, _component, _date, _real_directory, _root,
    plan_archive_paths,
)
from taxonomy_review.paired_version_store import _read_plain
from taxonomy_review.paired_writer_lock import _regular

CONFIRM_DECISION = "CONFIRM_PUBLISH_THREE_STAGE_ARCHIVE"
STAGE_MARKER_NAME = ".atei-pub-stage.json"
MAX_MARKER_BYTES = 8192
HEX64 = re.compile(r"[0-9a-f]{64}")

_LINUX_AT_FDCWD = -100
_LINUX_RENAME_NOREPLACE = 1
_DARWIN_RENAME_EXCL = 0x00000004


class PublicationError(ValueError):
    pass


def _validate_hashes(expected_archive_hashes):
    if (not isinstance(expected_archive_hashes, dict)
            or set(expected_archive_hashes) != {"Stage1", "Stage2", "Stage3"}
            or any(not isinstance(v, str) or not HEX64.fullmatch(v)
                   for v in expected_archive_hashes.values())):
        raise PublicationError("all three reviewed archive SHA-256 hashes required")
    return dict(expected_archive_hashes)


def _require_same_filesystem(path_a, path_b):
    stat_a = Path(path_a).lstat()
    stat_b = Path(path_b).lstat()
    if stat_a.st_dev != stat_b.st_dev:
        raise PublicationError(
            "staging root and archive root must share one filesystem for atomic publication"
        )


def _rename_noreplace(src, dst):
    """Atomically rename directory `src` to nonexistent `dst`; never replace.

    Fails closed on unsupported operating systems or filesystems.
    """
    if os.name == "nt":
        # Windows os.rename maps to MoveFileW without MOVEFILE_REPLACE_EXISTING,
        # which fails atomically with FileExistsError if dst already exists.
        try:
            os.rename(src, dst)
        except FileExistsError as exc:
            raise PublicationError(f"task date already exists; no overwrite: {dst}") from exc
        except OSError as exc:
            if exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17:
                raise PublicationError(
                    "cross-device archive rename is not atomic; refusing non-atomic copy"
                ) from exc
            if exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                raise PublicationError(f"task date already exists; no overwrite: {dst}") from exc
            raise
        return

    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        func = getattr(libc, "renameat2", None)
        if func is None:
            raise PublicationError(
                "filesystem or OS does not support atomic no-replace directory rename"
            )
        func.argtypes = [
            ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
        ]
        func.restype = ctypes.c_int
        ctypes.set_errno(0)
        rc = func(
            _LINUX_AT_FDCWD, os.fsencode(src),
            _LINUX_AT_FDCWD, os.fsencode(dst),
            _LINUX_RENAME_NOREPLACE,
        )
        if rc == 0:
            return
        err = ctypes.get_errno()
    elif sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        func = getattr(libc, "renamex_np", None)
        if func is None:
            raise PublicationError(
                "filesystem or OS does not support atomic no-replace directory rename"
            )
        func.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        func.restype = ctypes.c_int
        ctypes.set_errno(0)
        rc = func(os.fsencode(src), os.fsencode(dst), _DARWIN_RENAME_EXCL)
        if rc == 0:
            return
        err = ctypes.get_errno()
    else:
        raise PublicationError(
            "atomic no-replace directory rename is unsupported on this platform"
        )

    if err in (errno.EEXIST, errno.ENOTEMPTY):
        raise PublicationError(f"task date already exists; no overwrite: {dst}")
    if err == errno.EXDEV:
        raise PublicationError(
            "cross-device archive rename is not atomic; refusing non-atomic copy"
        )
    if err in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)):
        raise PublicationError(
            "filesystem or OS does not support atomic no-replace directory rename"
        )
    raise OSError(err, os.strerror(err), str(src), None, str(dst))


def _fsync_regular_file(path):
    info = path.lstat()
    if not _regular(info):
        raise PublicationError(f"expected plain single-link file for fsync: {path}")
    with path.open("r+b") as handle:
        opened = os.fstat(handle.fileno())
        if not _regular(opened) or not os.path.samestat(info, opened):
            raise PublicationError(f"staged file changed during fsync: {path}")
        os.fsync(handle.fileno())


def _hash_regular_file(path, *, limit):
    info = path.lstat()
    if not _regular(info):
        raise PublicationError(f"expected plain single-link file: {path}")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not _regular(opened) or not os.path.samestat(info, opened):
            raise PublicationError(f"file changed while hashing: {path}")
        while chunk := handle.read(zp.READ_CHUNK):
            size += len(chunk)
            if size > limit:
                raise PublicationError("archive member exceeds byte budget")
            digest.update(chunk)
    return size, digest.hexdigest()


def build_directory_manifest(root_dir, *, fsync_files=False):
    """Build a deterministic SHA-256 manifest for a plain directory tree."""
    root = Path(root_dir)
    _real_directory(root)
    directories = []
    files = []
    total_bytes = 0
    stack = [root]
    visited_dirs = [root]
    while stack:
        current = stack.pop()
        entries = sorted(current.iterdir(), key=lambda p: p.name)
        for entry in entries:
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise PublicationError(f"symlink or reparse point rejected: {entry}")
            rel = entry.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode):
                directories.append(rel)
                stack.append(entry)
                visited_dirs.append(entry)
            elif _regular(info):
                if fsync_files:
                    _fsync_regular_file(entry)
                size, sha = _hash_regular_file(entry, limit=zp.MAX_ARCHIVE_BYTES)
                total_bytes += size
                if total_bytes > 2 * zp.MAX_TOTAL_BYTES + zp.MAX_ARCHIVE_BYTES:
                    raise PublicationError("staged archive total bytes exceed budget")
                files.append({"Path": rel, "Bytes": size, "Sha256": sha})
            else:
                raise PublicationError(f"unsupported non-regular archive entry: {entry}")
    if fsync_files:
        for directory in reversed(visited_dirs):
            journal._sync_directory(directory)
    directories.sort()
    files.sort(key=lambda item: item["Path"])
    digest = journal._digest(["ATEI_ARCHIVE_MANIFEST_V1", directories, files])
    return {
        "SchemaVersion": 1,
        "Directories": directories,
        "Files": files,
        "FileCount": len(files),
        "TotalBytes": total_bytes,
        "ManifestSha256": digest,
    }


def verify_published_archive(task_dir, expected_manifest):
    """Verify every directory, file path, byte length, and SHA-256 matches."""
    if not isinstance(expected_manifest, dict) or "ManifestSha256" not in expected_manifest:
        raise PublicationError("valid expected archive manifest required")
    actual = build_directory_manifest(task_dir, fsync_files=False)
    if (actual["ManifestSha256"] != expected_manifest["ManifestSha256"]
            or actual["Directories"] != expected_manifest.get("Directories")
            or actual["Files"] != expected_manifest.get("Files")):
        raise PublicationError("archive directory manifest mismatch")
    return {
        "Verified": True,
        "TaskDirectory": str(Path(task_dir)),
        "ManifestSha256": actual["ManifestSha256"],
        "FileCount": actual["FileCount"],
        "TotalBytes": actual["TotalBytes"],
    }


def _marker_body(token, scratch, work, *, archive_root, domain, topic, task_date,
                 task_directory, path_preview_id, manifest_sha256):
    return {
        "SchemaVersion": 1,
        "Kind": "ATEI_PUBLISHABLE_ARCHIVE_STAGE",
        "StagingToken": token,
        "StagingRoot": str(scratch),
        "StagingWorkDir": str(work),
        "ArchiveRoot": str(archive_root),
        "Domain": domain,
        "Topic": topic,
        "TaskDate": task_date,
        "TaskDirectory": str(task_directory),
        "PathPreviewId": path_preview_id,
        "ManifestSha256": manifest_sha256,
    }


def _write_stage_marker(work, body):
    raw = journal._canonical(body)
    if len(raw) > MAX_MARKER_BYTES:
        raise PublicationError("stage ownership marker exceeds byte budget")
    marker = work / STAGE_MARKER_NAME
    with marker.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    journal._sync_directory(work)
    return marker


def _verify_owned_staging_work(staged, *, staging_root, training_scan_roots,
                               archive_root=DEFAULT_ARCHIVE_ROOT,
                               require_payload=True):
    """Independently validate isolated staging root and engine ownership marker."""
    if not isinstance(staged, dict):
        raise PublicationError("staged archive descriptor required")
    scratch = staging._isolated_root(staging_root, training_scan_roots, archive_root)
    dest_root = _root(archive_root)
    token = staged.get("StagingToken")
    if not isinstance(token, str) or not HEX64.fullmatch(token):
        raise PublicationError("valid staging ownership token required")
    path_preview_id = journal._id(staged.get("PathPreviewId"))
    manifest_sha = journal._id(staged.get("ManifestSha256"))
    domain = _component(staged.get("Domain"))
    topic = _component(staged.get("Topic"))
    task_date = _date(staged.get("TaskDate"))
    task_directory = staged.get("TaskDirectory")
    if not isinstance(task_directory, str) or str(dest_root) != staged.get("ArchiveRoot"):
        raise PublicationError("staged destination root disagrees with archive root")
    work = Path(staged.get("StagingWorkDir", ""))
    payload = Path(staged.get("StagedPayloadDir", ""))
    if (not work.is_absolute() or not payload.is_absolute()
            or not work.name.startswith("atei-pub-stage-")
            or payload.name != "payload"
            or payload.parent != work
            or work.parent != scratch):
        raise PublicationError("staged work directory is outside validated staging root")
    _real_directory(work)
    if work.resolve(strict=True).parent != scratch.resolve(strict=True):
        raise PublicationError("resolved staged work directory escaped staging root")
    marker = work / STAGE_MARKER_NAME
    try:
        info = marker.lstat()
    except FileNotFoundError:
        raise PublicationError("missing staging ownership marker") from None
    if not _regular(info):
        raise PublicationError("unsafe staging ownership marker")
    raw = _read_plain(marker, MAX_MARKER_BYTES)
    expected_body = _marker_body(
        token, scratch, work,
        archive_root=dest_root, domain=domain, topic=topic, task_date=task_date,
        task_directory=task_directory, path_preview_id=path_preview_id,
        manifest_sha256=manifest_sha,
    )
    try:
        parsed = json.loads(raw.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise PublicationError("invalid staging ownership marker") from exc
    if parsed != expected_body or raw != journal._canonical(expected_body):
        raise PublicationError("staging ownership marker mismatch")
    entries = {entry.name for entry in work.iterdir()}
    if require_payload:
        _real_directory(payload)
        if entries != {STAGE_MARKER_NAME, "payload"}:
            raise PublicationError("unexpected entries in staging work directory")
    else:
        if not entries.issubset({STAGE_MARKER_NAME, "payload"}):
            raise PublicationError("unexpected entries in staging work directory")
    return scratch, work, payload, marker, parsed


def preview_archive_publication(stage1, stage2, stage3, *, domain, topic, task_date,
                                expected_archive_hashes, expected_path_preview_id,
                                expected_task_preview_id, staging_root,
                                training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT,
                                archive_only_no_taxonomy_change=False):
    """Strictly read-only preview for standalone archive-only publication."""
    if archive_only_no_taxonomy_change is not True:
        raise PublicationError(
            "archive-only publication requires confirmed no taxonomy change"
        )
    hashes = _validate_hashes(expected_archive_hashes)
    path_preview_id = journal._id(expected_path_preview_id)
    task_preview_id = journal._id(expected_task_preview_id)
    selected = tuple(Path(p).absolute() for p in (stage1, stage2, stage3))
    scratch = staging._isolated_root(staging_root, training_scan_roots, archive_root)
    dest_root = _root(archive_root)
    _require_same_filesystem(scratch, dest_root)
    plan = plan_archive_paths(*selected, domain, topic, task_date, archive_root=dest_root)
    if plan["PathPreviewId"] != path_preview_id:
        raise PublicationError("destination preview changed")
    verified_report, _ = zp.verify_three_stage(*selected)
    actual_hashes = {
        stage: stats["ArchiveSha256"]
        for stage, stats in verified_report["ArchiveVerification"].items()
    }
    if actual_hashes != hashes:
        raise PublicationError("source archive changed since preview")
    proposal = {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_ARCHIVE_PUBLICATION_PREVIEW",
        "ArchiveRoot": plan["ArchiveRoot"],
        "StagingRoot": str(scratch),
        "Domain": plan["Domain"],
        "Topic": plan["Topic"],
        "TaskDate": plan["TaskDate"],
        "TaskDirectory": plan["TaskDirectory"],
        "Stages": plan["Stages"],
        "PathPreviewId": plan["PathPreviewId"],
        "TaskPreviewId": task_preview_id,
        "ArchiveSha256": hashes,
        "Stage3Labels": list(verified_report["Stage3"]["Labels"]),
        "Action": "PUBLISH_THREE_STAGE_ARCHIVE",
        "ArchiveOnlyNoTaxonomyChange": True,
        "SameFilesystemVerified": True,
        "TaxonomyUpdateCheckedByEngine": False,
        "Approved": False,
        "Published": False,
        "FilesModified": False,
        "TrainingManifestRequired": False,
    }
    proposal["PublicationPreviewId"] = journal._digest(
        ["ATEI_ARCHIVE_PUBLICATION_PREVIEW_V1", proposal]
    )
    return proposal


def stage_publishable_archive(stage1, stage2, stage3, *, domain, topic, task_date,
                              expected_archive_hashes, expected_path_preview_id,
                              staging_root, training_scan_roots,
                              archive_root=DEFAULT_ARCHIVE_ROOT):
    """Materialize a verified, fsynced task tree inside isolated same-FS staging.

    Unlike `archive_staging.stage_task_archives`, the staged payload directory
    persists until published or explicitly cleaned up by the caller/coordinator.
    An ownership marker binds the work directory to the validated staging root
    and an engine-generated nonce. Any failure during staging removes the
    temporary work directory cleanly.
    """
    hashes = _validate_hashes(expected_archive_hashes)
    path_preview_id = journal._id(expected_path_preview_id)
    selected = tuple(Path(p).absolute() for p in (stage1, stage2, stage3))
    sources = zp._input_paths(*selected)
    scratch = staging._isolated_root(staging_root, training_scan_roots, archive_root)
    dest_root = _root(archive_root)
    _require_same_filesystem(scratch, dest_root)
    plan = plan_archive_paths(*selected, domain, topic, task_date, archive_root=dest_root)
    if plan["PathPreviewId"] != path_preview_id:
        raise PublicationError("destination preview changed")

    work = Path(tempfile.mkdtemp(prefix="atei-pub-stage-", dir=scratch))
    try:
        snapshots = []
        input_dirs = []
        for n, source in enumerate(sources, 1):
            folder = work / f"input-{n}"
            folder.mkdir()
            input_dirs.append(folder)
            snapshot = folder / selected[n - 1].name
            staging._validate_destination((snapshot.name,), folder)
            staging._copy_snapshot(source, snapshot, hashes[f"Stage{n}"])
            snapshots.append(snapshot)
        report, _ = zp.verify_three_stage(*snapshots)
        actual = {
            stage: stats["ArchiveSha256"]
            for stage, stats in report["ArchiveVerification"].items()
        }
        if actual != hashes:
            raise PublicationError("snapshot hash differs from preview")
        payload = work / "payload"
        payload.mkdir()
        stages = []
        for n, (snapshot, target) in enumerate(zip(snapshots, plan["Stages"]), 1):
            final = Path(target["Destination"])
            local = payload / final.name
            staging._validate_destination((final.name,), payload, final.parent)
            if n == 2:
                staging._copy_snapshot(snapshot, local, hashes["Stage2"])
                stats = {"CopiedZip": True, "ExtractedFiles": 0}
            else:
                stats = staging._extract(snapshot, local, final, n, hashes[f"Stage{n}"])
            stages.append({
                "Stage": n,
                "StagedPath": str(local),
                "Destination": str(final),
                **stats,
            })
        for folder in input_dirs:
            shutil.rmtree(folder)
        manifest = build_directory_manifest(payload, fsync_files=True)
        token = secrets.token_hex(32)
        _write_stage_marker(
            work,
            _marker_body(
                token, scratch, work,
                archive_root=plan["ArchiveRoot"],
                domain=plan["Domain"],
                topic=plan["Topic"],
                task_date=plan["TaskDate"],
                task_directory=plan["TaskDirectory"],
                path_preview_id=plan["PathPreviewId"],
                manifest_sha256=manifest["ManifestSha256"],
            ),
        )
        work_info = work.lstat()
        return {
            "SchemaVersion": 1,
            "Mode": "ISOLATED_SAME_FS_PUBLISHABLE_STAGING",
            "StagingRoot": str(scratch),
            "StagingWorkDir": str(work),
            "StagedPayloadDir": str(payload),
            "StagingWorkDev": work_info.st_dev,
            "StagingWorkIno": work_info.st_ino,
            "StagingToken": token,
            "ArchiveRoot": plan["ArchiveRoot"],
            "Domain": plan["Domain"],
            "Topic": plan["Topic"],
            "TaskDate": plan["TaskDate"],
            "TaskDirectory": plan["TaskDirectory"],
            "PathPreviewId": plan["PathPreviewId"],
            "ArchiveSha256": hashes,
            "Stages": stages,
            "Manifest": manifest,
            "ManifestSha256": manifest["ManifestSha256"],
            "SameFilesystemVerified": True,
            "Published": False,
            "Approved": False,
            "TrainingManifestRequired": False,
        }
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def cleanup_staged_archive(staged, *, staging_root, training_scan_roots,
                           archive_root=DEFAULT_ARCHIVE_ROOT):
    """Remove an unpublished isolated staging work directory after ownership check.

    Deletes `payload` before unlinking the ownership marker so any interruption
    during recursive payload removal preserves verifiable ownership evidence.
    """
    _, work, payload, marker, _ = _verify_owned_staging_work(
        staged,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=True,
    )
    shutil.rmtree(payload)
    marker.unlink()
    work.rmdir()


def _ensure_plain_child_dir(parent, name):
    child = _child(parent, name, final=False)
    if not os.path.lexists(child):
        try:
            child.mkdir(exist_ok=False)
        except FileExistsError:
            pass
        journal._sync_directory(parent)
    _child(parent, name, final=False)
    _real_directory(child)
    return child


def publish_staged_directory(staged, *, expected_path_preview_id, staging_root,
                             training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT):
    """Atomically rename a verified staged payload dir into its final task path.

    Refuses existing task directories (kernel atomic no-replace), casefold
    collisions, symlinks/reparse points, manifest drift, unowned staging dirs,
    destination tampering, and cross-device renames.
    """
    if not isinstance(staged, dict):
        raise PublicationError("staged archive descriptor required")
    if staged.get("PathPreviewId") != journal._id(expected_path_preview_id):
        raise PublicationError("staged archive path preview mismatch")
    _, work, payload, marker, marker_body = _verify_owned_staging_work(
        staged,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        require_payload=True,
    )
    manifest = staged.get("Manifest")
    if (not isinstance(manifest, dict)
            or manifest.get("ManifestSha256") != marker_body["ManifestSha256"]):
        raise PublicationError("staged manifest digest disagrees with ownership marker")
    dest_root = _root(archive_root)
    domain = _component(marker_body["Domain"])
    topic = _component(marker_body["Topic"])
    task_date = _date(marker_body["TaskDate"])

    _require_same_filesystem(payload, dest_root)
    pre_verified = verify_published_archive(payload, manifest)
    if pre_verified["ManifestSha256"] != marker_body["ManifestSha256"]:
        raise PublicationError("staged payload digest disagrees with ownership marker")

    # Re-validate destination hierarchy before creating any parent directory.
    expected_task_path = _child(_child(_child(dest_root, domain), topic), task_date, final=True)
    if str(expected_task_path) != marker_body["TaskDirectory"]:
        raise PublicationError("staged task directory disagrees with destination components")

    domain_dir = _ensure_plain_child_dir(dest_root, domain)
    topic_dir = _ensure_plain_child_dir(domain_dir, topic)
    _require_same_filesystem(payload, topic_dir)
    task_path = _child(topic_dir, task_date, final=True)
    if os.path.lexists(task_path):
        raise PublicationError(f"task date already exists; no overwrite: {task_path}")

    _rename_noreplace(payload, task_path)
    journal._sync_directory(topic_dir)
    verified = verify_published_archive(task_path, manifest)
    if verified["ManifestSha256"] != marker_body["ManifestSha256"]:
        raise PublicationError("published archive digest disagrees with ownership marker")
    if not payload.exists() and marker.exists():
        marker.unlink()
        work.rmdir()
    return {
        "Published": True,
        "Verified": verified["Verified"],
        "TaskDirectory": str(task_path),
        "ManifestSha256": verified["ManifestSha256"],
        "FileCount": verified["FileCount"],
        "TotalBytes": verified["TotalBytes"],
        "PathPreviewId": marker_body["PathPreviewId"],
        "SameFilesystemVerified": True,
        "AtomicNoReplaceRename": True,
        "PowerLossDurabilityVerified": False,
        "TrainingManifestRequired": False,
    }


def publish_task_archives(stage1, stage2, stage3, *, domain, topic, task_date,
                          expected_archive_hashes, expected_path_preview_id,
                          expected_task_preview_id, staging_root,
                          training_scan_roots, archive_root=DEFAULT_ARCHIVE_ROOT,
                          archive_only_no_taxonomy_change=False,
                          human_confirmation=None):
    """Stage and atomically publish a three-stage archive after human consent.

    Requires explicit `archive_only_no_taxonomy_change=True` and confirmation
    matching the current read-only publication preview before any scratch or
    archive writes. Never deletes an already published archive directory.
    """
    preview = preview_archive_publication(
        stage1, stage2, stage3,
        domain=domain, topic=topic, task_date=task_date,
        expected_archive_hashes=expected_archive_hashes,
        expected_path_preview_id=expected_path_preview_id,
        expected_task_preview_id=expected_task_preview_id,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
        archive_only_no_taxonomy_change=archive_only_no_taxonomy_change,
    )
    required = {
        "PublicationPreviewId": preview["PublicationPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "ArchiveSha256": preview["ArchiveSha256"],
        "TaskDirectory": preview["TaskDirectory"],
        "Decision": CONFIRM_DECISION,
    }
    if not isinstance(human_confirmation, dict) or human_confirmation != required:
        raise PublicationError(
            "explicit human confirmation for current archive publication preview required"
        )
    staged = stage_publishable_archive(
        stage1, stage2, stage3,
        domain=domain, topic=topic, task_date=task_date,
        expected_archive_hashes=expected_archive_hashes,
        expected_path_preview_id=expected_path_preview_id,
        staging_root=staging_root,
        training_scan_roots=training_scan_roots,
        archive_root=archive_root,
    )
    try:
        published = publish_staged_directory(
            staged,
            expected_path_preview_id=expected_path_preview_id,
            staging_root=staging_root,
            training_scan_roots=training_scan_roots,
            archive_root=archive_root,
        )
    except BaseException:
        # Only remove the unpublished staging directory; never touch archive_root.
        if Path(staged["StagedPayloadDir"]).exists():
            cleanup_staged_archive(
                staged,
                staging_root=staging_root,
                training_scan_roots=training_scan_roots,
                archive_root=archive_root,
            )
        raise
    return {
        "Status": "ARCHIVE_PUBLICATION_COMPLETE",
        "PublicationPreviewId": preview["PublicationPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "ArchiveSha256": preview["ArchiveSha256"],
        "Stages": staged["Stages"],
        "ConfirmationMatched": True,
        "TaxonomyUpdateCheckedByEngine": False,
        "BaselineFilesModified": False,
        "Approved": False,
        **published,
    }
