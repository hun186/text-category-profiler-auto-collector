"""Read-only destination planning for the existing three-stage archive layout.

This is a path preview, not a ZIP verifier, staging writer or authorization.
A future publisher must repeat checks under its transaction/lock, validate
all extracted member paths and input hashes, and never overwrite a task.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import zipfile

DEFAULT_ARCHIVE_ROOT = Path(__file__).resolve().parents[2] / "ChatGPT提供"
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(?:\.|$)")
PREFIX = re.compile(r"^([123])\.\s+")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
LINK_CONTAINER = "文本元素據連結檔案"
STAGE1_SUFFIX = "_解壓_除去文本元素據連結檔案"
STAGE2_SUFFIX = "_爬文結果"
STAGE3_SUFFIX = "_清整結果"


class ArchivePathError(ValueError):
    pass


def _units(value):
    try:
        return len(value.encode("utf-16-le")) // 2
    except UnicodeError as exc:
        raise ArchivePathError("invalid Unicode path component") from exc


def _component(value):
    if (not isinstance(value, str) or not value or value in (".", "..")
            or value != value.strip() or value.endswith(".")
            or BAD_NAME.search(value) or RESERVED.match(value)
            or "#t#[" in value.casefold() or _units(value) > 255):
        raise ArchivePathError(f"unsafe Windows archive component: {value!r}")
    return value


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{8}", value):
        raise ArchivePathError("task date must be YYYYMMDD")
    try:
        date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError as exc:
        raise ArchivePathError("invalid task date") from exc
    return value


def _real_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode)
            or stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ArchivePathError(f"not a plain directory (link/reparse point): {path}")


def _root(value):
    path = Path(value).absolute()
    if ".." in path.parts:
        raise ArchivePathError("archive root must not contain parent traversal")
    # Inspect every existing ancestor rather than resolving links silently.
    # The drive/UNC anchor is not a normal Windows component.
    for item in reversed((path, *path.parents)):
        _real_directory(item)
        if item.name and item != Path(item.anchor):
            _component(item.name)
    return path


def _child(parent, name, *, final=False):
    """Preserve exact existing domain/topic spelling; never reuse a date."""
    child = parent / name
    if parent.exists():
        _real_directory(parent)
        matches = [p for p in parent.iterdir() if p.name.casefold() == name.casefold()]
        if matches:
            if len(matches) != 1 or matches[0].name != name:
                raise ArchivePathError(f"case-insensitive destination collision: {child}")
            if final:
                raise ArchivePathError(f"task date already exists; no overwrite: {child}")
            _real_directory(matches[0])
    return child


def _stage_name(source, stage):
    path = Path(source)
    if path.suffix.lower() != ".zip" or not path.is_file():
        raise ArchivePathError(f"select an existing ZIP for stage {stage}")
    stem = path.stem
    prefix = PREFIX.match(stem)
    if prefix:
        if prefix.group(1) != str(stage):
            raise ArchivePathError(f"source stage prefix disagrees with stage {stage}")
        stem = stem[prefix.end():]
    _component(stem)
    suffix = (STAGE1_SUFFIX, STAGE2_SUFFIX, STAGE3_SUFFIX)[stage - 1]
    if not stem.endswith(suffix):
        stem += suffix
    result = f"{stage}. {stem}" + (".zip" if stage == 2 else "")
    return _component(result)


def plan_archive_paths(stage1, stage2, stage3, domain, topic, task_date,
                       archive_root=DEFAULT_ARCHIVE_ROOT):
    """Preview destination paths; no files or directories are created."""
    root = _root(archive_root)
    domain, topic, task_date = _component(domain), _component(topic), _date(task_date)
    sources = [Path(p).absolute() for p in (stage1, stage2, stage3)]
    if len({p.resolve(strict=True) for p in sources}) != 3:
        raise ArchivePathError("three distinct source ZIPs required")
    names = [_stage_name(source, n) for n, source in enumerate(sources, 1)]
    domain_path = _child(root, domain)
    topic_path = _child(domain_path, topic)
    task_path = _child(topic_path, task_date, final=True)
    targets = [task_path / name for name in names]
    if any(_units(str(p)) >= 32767 for p in [task_path, *targets]):
        raise ArchivePathError("destination exceeds Windows extended-path ceiling")
    warnings = []
    if any(_units(str(p)) > 240 for p in targets):
        warnings.append("LONG_PATH_SUPPORT_REQUIRED_FOR_DESTINATION")
    stages = [
        {"Stage": n, "Source": str(source), "Destination": str(target), "Action": action}
        for n, source, target, action in zip(
            (1, 2, 3), sources, targets,
            ("EXTRACT_REPORTS_EXCLUDE_LABELLED_LINK_SUBTREES",
             "COPY_ORIGINAL_ZIP_UNEXTRACTED", "EXTRACT_CLEANED_PACKAGE"))
    ]
    identity = hashlib.sha256(json.dumps(
        ["ATEI_ARCHIVE_PATH_PREVIEW_V1", str(task_path), stages],
        sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {
        "SchemaVersion": 1, "Mode": "READ_ONLY_ARCHIVE_PATH_PREVIEW",
        "PathPreviewId": identity, "ArchiveRoot": str(root),
        "Domain": domain, "Topic": topic, "TaskDate": task_date,
        "TaskDirectory": str(task_path), "Stages": stages, "Warnings": warnings,
        "ExistingTaskOverwriteAllowed": False,
        "ZipPayloadVerified": False, "MemberDestinationPathsVerified": False,
        "SourceHashesBound": False, "SafePublicationVerified": False,
        "RequiresBatchConfirmation": True, "Approved": False,
        "TrainingManifestRequired": False, "FilesModified": False,
    }


def _validate_member_segment(value, *, allow_label):
    if (not isinstance(value, str) or not value or value in (".", "..")
            or value != value.strip() or value.endswith(".")
            or BAD_NAME.search(value) or RESERVED.match(value)
            or RESERVED.match(value.split(".", 1)[0].rstrip(" "))
            or _units(value) > 255):
        raise ArchivePathError(f"unsafe Windows member destination component: {value!r}")
    if not allow_label and "#t#[" in value.casefold():
        raise ArchivePathError(f"stage 1 destination must not contain label marker: {value!r}")


def _check_expected_hashes(expected_archive_hashes, *, zip_payload_verified):
    if zip_payload_verified and expected_archive_hashes is None:
        raise ArchivePathError("zip_payload_verified requires matching expected_archive_hashes")
    if expected_archive_hashes is None:
        return None
    if (not isinstance(expected_archive_hashes, dict)
            or set(expected_archive_hashes) != {"Stage1", "Stage2", "Stage3"}
            or any(not isinstance(v, str) or not SHA256_RE.fullmatch(v)
                   for v in expected_archive_hashes.values())):
        raise ArchivePathError("expected_archive_hashes must map Stage1/Stage2/Stage3 to SHA-256")
    return dict(expected_archive_hashes)


def _single_wrapper_prefix(all_file_parts):
    """Return the redundant single top-level wrapper directory name, or None.

    Strips only when EVERY file member in the archive lives under the exact
    same top-level folder that is neither the Stage 1 link container nor a
    `#T#[...]` label directory.
    """
    if not all_file_parts or any(len(parts) < 2 for parts in all_file_parts):
        return None
    top_names = {parts[0] for parts in all_file_parts}
    if len(top_names) != 1:
        return None
    wrapper = next(iter(top_names))
    cf = wrapper.casefold()
    if cf == LINK_CONTAINER.casefold() or "#t#" in cf:
        return None
    return wrapper


def _verify_stage_members(archive, dest_root, *, stage, zp):
    kept_rel = []
    excluded_count = 0
    seen_files_fold = set()
    seen_dirs_fold = set()
    max_units = _units(str(dest_root))
    long_path_count = 0

    file_entries = [
        (info, zp._parts(info)) for info in archive.infolist() if not info.is_dir()
    ]
    wrapper = _single_wrapper_prefix([parts for _, parts in file_entries])

    for info, parts in file_entries:
        if stage == 1:
            if any(p.casefold() == LINK_CONTAINER.casefold() for p in parts[:-1]):
                if parts[-1] in zp.CANDIDATES:
                    raise ArchivePathError("candidate CSV inside excluded link container")
                excluded_count += 1
                continue
            if zp._stage1_link_path(parts):
                excluded_count += 1
                continue
            if zp._legacy_train_like(parts):
                raise ArchivePathError("unexpected train-like file in stage 1")
        elif stage == 3 and zp._legacy_train_like(parts):
            if zp._label(parts) is None or not parts[-1].lower().endswith(".txt"):
                raise ArchivePathError("unexpected train-like file in stage 3")

        dest_parts = parts[1:] if wrapper is not None else parts
        allow_label = (stage == 3)
        for seg in dest_parts:
            _validate_member_segment(seg, allow_label=allow_label)

        full_dest = dest_root.joinpath(*dest_parts)
        units = _units(str(full_dest))
        if units >= 32767:
            raise ArchivePathError("member destination exceeds Windows extended-path ceiling")
        if units > max_units:
            max_units = units
        if units > 240:
            long_path_count += 1

        fold_parts = tuple(seg.casefold() for seg in dest_parts)
        if fold_parts in seen_files_fold or fold_parts in seen_dirs_fold:
            raise ArchivePathError(f"case-insensitive member destination collision: {'/'.join(dest_parts)}")
        for prefix_len in range(1, len(fold_parts)):
            prefix = fold_parts[:prefix_len]
            if prefix in seen_files_fold:
                raise ArchivePathError(f"file/directory destination collision: {'/'.join(dest_parts)}")
            seen_dirs_fold.add(prefix)
        seen_files_fold.add(fold_parts)
        kept_rel.append("/".join(dest_parts))

    kept_rel.sort()
    return kept_rel, excluded_count, max_units, long_path_count, wrapper


def verify_member_destinations(stage1, stage2, stage3, domain, topic, task_date,
                               archive_root=DEFAULT_ARCHIVE_ROOT, *,
                               expected_archive_hashes=None,
                               zip_payload_verified=False):
    """Read-only verification of every extracted member's full destination path.

    Creates no files or directories. Validates Stage 1 link-subtree exclusion,
    Stage 2 unextracted ZIP target, Stage 3 extracted member paths, Windows
    segment/ceiling limits, casefold collisions, and source archive SHA-256
    stability before/after scanning.
    """
    from taxonomy_review import task_zip_plan as zp

    expected = _check_expected_hashes(
        expected_archive_hashes, zip_payload_verified=zip_payload_verified
    )
    plan = plan_archive_paths(
        stage1, stage2, stage3, domain, topic, task_date, archive_root=archive_root
    )
    paths = [Path(s["Source"]).resolve(strict=True) for s in plan["Stages"]]

    try:
        with ExitStack() as stack:
            handles = [stack.enter_context(p.open("rb")) for p in paths]
            if any(not stat.S_ISREG(os.fstat(h.fileno()).st_mode) for h in handles):
                raise ArchivePathError("regular ZIP inputs required")
            hashes = [zp._archive_hash(h) for h in handles]
            source_hashes = {f"Stage{i}": digest for i, digest in enumerate(hashes, 1)}
            if expected is not None and source_hashes != expected:
                raise ArchivePathError("source archive hash mismatch during destination verification")
            archives = [stack.enter_context(zipfile.ZipFile(h)) for h in handles]
            inventories = [zp._inventory_open(z) for z in archives]
            zp._plan_inventory(*inventories)

            stage1_dest = Path(plan["Stages"][0]["Destination"])
            stage2_dest = Path(plan["Stages"][1]["Destination"])
            stage3_dest = Path(plan["Stages"][2]["Destination"])

            s1_rel, s1_excl, s1_max, s1_long, s1_wrapper = _verify_stage_members(
                archives[0], stage1_dest, stage=1, zp=zp
            )
            s2_units = _units(str(stage2_dest))
            s2_long = int(s2_units > 240)
            s3_rel, _, s3_max, s3_long, s3_wrapper = _verify_stage_members(
                archives[2], stage3_dest, stage=3, zp=zp
            )
            if hashes != [zp._archive_hash(h) for h in handles]:
                raise ArchivePathError("source archive changed during destination verification")
    except (zipfile.BadZipFile, zp.ImportPlanError, RuntimeError, EOFError, OSError) as exc:
        raise ArchivePathError(f"member destination verification failed: {exc}") from exc

    max_units = max(s1_max, s2_units, s3_max)
    long_path_count = s1_long + s2_long + s3_long
    warnings = list(plan["Warnings"])
    if (long_path_count > 0
            and "LONG_PATH_SUPPORT_REQUIRED_FOR_MEMBER_DESTINATIONS" not in warnings):
        warnings.append("LONG_PATH_SUPPORT_REQUIRED_FOR_MEMBER_DESTINATIONS")

    member_preview_id = hashlib.sha256(json.dumps(
        [
            "ATEI_MEMBER_DESTINATION_PREVIEW_V1",
            plan["PathPreviewId"],
            source_hashes,
            s1_rel,
            s3_rel,
        ],
        sort_keys=True, ensure_ascii=True, separators=(",", ":"),
    ).encode("ascii")).hexdigest()

    return {
        **plan,
        "Mode": "READ_ONLY_MEMBER_DESTINATION_VERIFICATION",
        "MemberDestinationPreviewId": member_preview_id,
        "Warnings": warnings,
        "SourceArchiveSha256": source_hashes,
        "MemberSummary": {
            "Stage1KeptFiles": len(s1_rel),
            "Stage1ExcludedFiles": s1_excl,
            "Stage1StrippedWrapperDir": s1_wrapper,
            "Stage2Action": "COPY_ORIGINAL_ZIP_UNEXTRACTED",
            "Stage3ExtractedFiles": len(s3_rel),
            "Stage3StrippedWrapperDir": s3_wrapper,
            "MaxDestinationUtf16Units": max_units,
            "LongPathMemberCount": long_path_count,
        },
        "ZipPayloadVerified": bool(zip_payload_verified),
        "MemberDestinationPathsVerified": True,
        "SourceHashesBound": True,
        "SafePublicationVerified": False,
        "Approved": False,
        "FilesModified": False,
    }

