"""Read-only destination planning for the existing three-stage archive layout.

This is a path preview, not a ZIP verifier, staging writer or authorization.
A future publisher must repeat checks under its transaction/lock, validate
all extracted member paths and input hashes, and never overwrite a task.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat

DEFAULT_ARCHIVE_ROOT = Path(__file__).resolve().parents[2] / "ChatGPT提供"
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(?:\.|$)")
PREFIX = re.compile(r"^([123])\.\s+")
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
