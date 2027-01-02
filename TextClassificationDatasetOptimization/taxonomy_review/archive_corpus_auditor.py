"""Strictly read-only archived corpus health and baseline label alignment auditor.

Scans `ChatGPT提供/` (supporting arbitrary nested sub-domains terminating in
calendar-valid `YYYYMMDD` task directories plus transparent undated legacy
`#T#[label]` directories) and cross-checks Stage 1/2/3 structural invariants,
Stage 3 article readability/UTF-8/NUL/blank checks, and exact baseline label
alignment against `2-1.TopicTree_old.csv` / `2-2.ClassTable_old.csv`.

Safety invariants:
- Strictly read-only (`FilesModified: False`, `LockFileCreated: False`, `Approved: False`).
- Captures baseline CSV bytes exclusively via `backup_inspector._capture_live_pair_readonly`.
- Never follows symlinks or Windows reparse points (`lstat` + `O_NOFOLLOW` where available).
- Never logs or emits article prose (only relative paths, counts, labels, and issue codes).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import html
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import stat
import sys
import threading
import zipfile

from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, LINK_CONTAINER
from taxonomy_review.backup_inspector import BackupInspectorError, _capture_live_pair_readonly
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE, HEADERS, MetadataError
from taxonomy_review.paired_delta_plan import (
    TREE_HEADERS,
    _metadata,
    _parse_csv_bytes,
    _validate_edges,
)
from taxonomy_review.task_zip_plan import CLEANING_RECORD
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_hidpi_ui,
    configure_readonly_copyable_text,
    open_html_in_browser,
    scaled_px,
)

MAX_SCAN_ENTRIES = 200_000
MAX_ARTICLE_BYTES = 16_000_000
MAX_FINDINGS_DETAIL = 200

DATE_DIR_RE = re.compile(r"^[0-9]{8}$")
LABEL_DIR_RE = re.compile(r"^#T#\[([^\[\]]+)\]$")
STAGE1_PREFIX_RE = re.compile(r"^1\.\s+")
STAGE2_PREFIX_RE = re.compile(r"^2\.\s+")
STAGE3_PREFIX_RE = re.compile(r"^3\.\s+")

STAGE3_KNOWN_REPORT_TXTS = frozenset({"抓取摘要.txt", "文本清校摘要.txt"})

CRITICAL_FINDING_KINDS = frozenset({
    "STAGE1_LINK_SUBTREE_LEAK",
    "STAGE2_ZIP_INVALID",
    "STAGE3_NO_LABEL_DIRECTORIES",
    "STAGE3_UNLABELLED_TXT",
    "NESTED_LABEL_DIRECTORY",
    "MALFORMED_LABEL_DIRECTORY",
    "ARTICLE_UNREADABLE",
    "ARTICLE_EMPTY_OR_BLANK",
    "ARTICLE_NUL_BYTE",
    "ARTICLE_INVALID_UTF8",
    "ARTICLE_EXCEEDS_BUDGET",
    "LABEL_CASE_MISMATCH_IN_TOPICTREE",
    "LABEL_NOT_IN_TOPICTREE",
})

WARNING_FINDING_KINDS = frozenset({
    "STAGE1_MISSING",
    "STAGE1_MULTIPLE",
    "STAGE1_MISSING_NEW_EDGES",
    "STAGE2_ZIP_MISSING",
    "STAGE2_MULTIPLE_ZIPS",
    "STAGE2_EXTRACTED_DIR_UNEXPECTED",
    "STAGE3_MISSING",
    "STAGE3_MULTIPLE",
    "STAGE3_MISSING_CLEANING_RECORD",
    "EMPTY_LABEL_DIRECTORY",
    "SYMLINK_OR_REPARSE_SKIPPED",
    "UNREADABLE_PATH_SKIPPED",
})

ARTICLE_ISSUE_KINDS = frozenset({
    "ARTICLE_UNREADABLE",
    "ARTICLE_EMPTY_OR_BLANK",
    "ARTICLE_NUL_BYTE",
    "ARTICLE_INVALID_UTF8",
    "ARTICLE_EXCEEDS_BUDGET",
})


class ArchiveAuditError(ValueError):
    """Raised when the archive root or baseline pair cannot be safely audited."""


def _is_reparse_or_link(info: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(info.st_mode)
        or (getattr(info, "st_file_attributes", 0) & 0x400)
    )


def _validate_plain_dir(path: str | Path) -> Path:
    if not str(path).strip():
        raise ArchiveAuditError("archive root must not be empty")
    raw = Path(path)
    if ".." in raw.parts:
        raise ArchiveAuditError("archive root must not contain parent traversal")
    target = raw.absolute()
    if not target.exists():
        raise ArchiveAuditError(f"archive root does not exist: {target}")
    for item in reversed((target, *target.parents)):
        try:
            info = item.lstat()
        except OSError as exc:
            raise ArchiveAuditError(f"cannot inspect directory: {item}") from exc
        if _is_reparse_or_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ArchiveAuditError(f"not a plain directory (link/reparse point): {item}")
    return target


def _is_valid_date_name(name: str) -> bool:
    if not DATE_DIR_RE.fullmatch(name):
        return False
    try:
        date(int(name[:4]), int(name[4:6]), int(name[6:8]))
    except ValueError:
        return False
    return True


def _consume_budget(budget: list[int]) -> None:
    budget[0] += 1
    if budget[0] > MAX_SCAN_ENTRIES:
        raise ArchiveAuditError(f"archive scan exceeded entry budget ({MAX_SCAN_ENTRIES})")


def _open_plain_file(path: Path):
    info = path.lstat()
    if _is_reparse_or_link(info) or not stat.S_ISREG(info.st_mode):
        raise OSError(f"not a plain regular file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        finfo = os.fstat(fd)
        if not stat.S_ISREG(finfo.st_mode):
            raise OSError(f"not a regular file: {path}")
        return os.fdopen(fd, "rb"), finfo.st_size
    except Exception:
        os.close(fd)
        raise


def _check_article_file(path: Path) -> str | None:
    """Validate regular article .txt without ever returning prose."""
    try:
        handle, size = _open_plain_file(path)
    except OSError:
        return "ARTICLE_UNREADABLE"
    with handle:
        if size == 0:
            return "ARTICLE_EMPTY_OR_BLANK"
        if size > MAX_ARTICLE_BYTES:
            return "ARTICLE_EXCEEDS_BUDGET"
        try:
            raw = handle.read(MAX_ARTICLE_BYTES + 1)
        except OSError:
            return "ARTICLE_UNREADABLE"
    if len(raw) > MAX_ARTICLE_BYTES:
        return "ARTICLE_EXCEEDS_BUDGET"
    if b"\x00" in raw:
        return "ARTICLE_NUL_BYTE"
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeError:
        return "ARTICLE_INVALID_UTF8"
    if not text.strip():
        return "ARTICLE_EMPTY_OR_BLANK"
    return None


def _check_stage2_zip(path: Path) -> str | None:
    """Verify Stage 2 ZIP central directory is readable and non-empty without extracting."""
    try:
        handle, _ = _open_plain_file(path)
    except OSError:
        return "STAGE2_ZIP_INVALID"
    try:
        with handle, zipfile.ZipFile(handle, "r") as zf:
            if not zf.infolist():
                return "STAGE2_ZIP_INVALID"
    except (zipfile.BadZipFile, OSError, ValueError):
        return "STAGE2_ZIP_INVALID"
    return None


def _rel_str(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _severity(kind: str) -> str:
    if kind in CRITICAL_FINDING_KINDS:
        return "CRITICAL"
    if kind in WARNING_FINDING_KINDS:
        return "WARNING"
    return "INFO"


def _add_finding(findings: list[dict], kind: str, rel_path: str, detail: str = "") -> None:
    entry = {"Kind": kind, "Severity": _severity(kind), "Path": rel_path}
    if detail:
        entry["Detail"] = detail
    findings.append(entry)


def _scan_stage1_dir(stage1_dir: Path, root: Path, budget: list[int], findings: list[dict]) -> dict:
    has_new_edges = False
    link_leaks = 0
    stack = [stage1_dir]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            _add_finding(findings, "UNREADABLE_PATH_SKIPPED", _rel_str(current, root), f"scandir: {exc}")
            continue
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                _add_finding(findings, "UNREADABLE_PATH_SKIPPED", _rel_str(path, root), f"stat: {exc}")
                continue
            if _is_reparse_or_link(info):
                _add_finding(findings, "SYMLINK_OR_REPARSE_SKIPPED", _rel_str(path, root))
                continue
            if stat.S_ISDIR(info.st_mode):
                if entry.name.casefold() == LINK_CONTAINER.casefold() or "#t#" in entry.name.casefold():
                    link_leaks += 1
                    _add_finding(
                        findings,
                        "STAGE1_LINK_SUBTREE_LEAK",
                        _rel_str(path, root),
                        entry.name,
                    )
                    # Do not descend inside leaked link container to avoid noise explosion.
                    continue
                stack.append(path)
            elif stat.S_ISREG(info.st_mode):
                if entry.name == "新增邊.csv":
                    has_new_edges = True
    return {"HasNewEdges": has_new_edges, "LinkLeaks": link_leaks}


def _scan_label_subtree(
    start_dir: Path,
    root: Path,
    budget: list[int],
    findings: list[dict],
    *,
    check_article_encoding: bool,
    initial_label: str | None = None,
    require_cleaning_record: bool = False,
) -> dict:
    has_cleaning_record = False
    article_count = 0
    article_issues = 0
    label_article_counts: Counter[str] = Counter()
    dir_article_counts: Counter[str] = Counter()
    seen_labels: set[str] = set()
    label_dirs: list[tuple[str, str]] = []

    if initial_label is not None:
        init_rel = _rel_str(start_dir, root)
        stack: list[tuple[Path, str | None, str | None]] = [(start_dir, initial_label, init_rel)]
        seen_labels.add(initial_label)
        label_dirs.append((initial_label, init_rel))
    else:
        stack = [(start_dir, None, None)]

    while stack:
        current, active_label, active_label_dir_rel = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            _add_finding(findings, "UNREADABLE_PATH_SKIPPED", _rel_str(current, root), f"scandir: {exc}")
            continue
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                _add_finding(findings, "UNREADABLE_PATH_SKIPPED", _rel_str(path, root), f"stat: {exc}")
                continue
            if _is_reparse_or_link(info):
                _add_finding(findings, "SYMLINK_OR_REPARSE_SKIPPED", _rel_str(path, root))
                continue
            if stat.S_ISDIR(info.st_mode):
                if "#t#[" in entry.name.casefold():
                    match = LABEL_DIR_RE.fullmatch(entry.name)
                    if not match:
                        _add_finding(
                            findings,
                            "MALFORMED_LABEL_DIRECTORY",
                            _rel_str(path, root),
                            entry.name,
                        )
                        continue
                    label = match.group(1)
                    dir_rel = _rel_str(path, root)
                    if active_label is not None:
                        _add_finding(
                            findings,
                            "NESTED_LABEL_DIRECTORY",
                            dir_rel,
                            f"{active_label}/{label}",
                        )
                    seen_labels.add(label)
                    label_dirs.append((label, dir_rel))
                    stack.append((path, label, dir_rel))
                else:
                    stack.append((path, active_label, active_label_dir_rel))
            elif stat.S_ISREG(info.st_mode):
                if require_cleaning_record and entry.name == CLEANING_RECORD:
                    has_cleaning_record = True
                if entry.name.lower().endswith(".txt"):
                    if active_label is not None:
                        article_count += 1
                        label_article_counts[active_label] += 1
                        if active_label_dir_rel is not None:
                            dir_article_counts[active_label_dir_rel] += 1
                        if check_article_encoding:
                            issue = _check_article_file(path)
                            if issue is not None:
                                article_issues += 1
                                _add_finding(findings, issue, _rel_str(path, root))
                    elif entry.name not in STAGE3_KNOWN_REPORT_TXTS:
                        _add_finding(findings, "STAGE3_UNLABELLED_TXT", _rel_str(path, root), entry.name)
                        if check_article_encoding:
                            issue = _check_article_file(path)
                            if issue is not None:
                                article_issues += 1
                                _add_finding(findings, issue, _rel_str(path, root))

    for label, rel_path in label_dirs:
        if dir_article_counts.get(rel_path, 0) == 0:
            _add_finding(findings, "EMPTY_LABEL_DIRECTORY", rel_path, label)

    return {
        "HasCleaningRecord": has_cleaning_record,
        "ArticleCount": article_count,
        "ArticleIssues": article_issues,
        "LabelDirCount": len(label_dirs),
        "Labels": dict(sorted(label_article_counts.items())),
        "AllSeenLabels": sorted(seen_labels),
    }


def _check_labels_against_baseline(
    seen_labels: list[str],
    label_counts: dict[str, int],
    task_id: str,
    rel_base: str,
    graph_nodes: set[str],
    graph_casefold: dict[str, list[str]],
    class_labels: set[str],
    findings: list[dict],
    case_mismatches: dict[str, dict],
    not_in_tree: dict[str, dict],
    missing_ct: dict[str, dict],
) -> None:
    for label in seen_labels:
        count = label_counts.get(label, 0)
        if label in graph_nodes:
            if label not in class_labels:
                _add_finding(findings, "LABEL_MISSING_CLASSTABLE", rel_base, label)
                slot = missing_ct.setdefault(
                    label, {"ArchivedLabel": label, "ArticleCount": 0, "Tasks": []},
                )
                slot["ArticleCount"] += count
                if task_id not in slot["Tasks"]:
                    slot["Tasks"].append(task_id)
        else:
            matches = graph_casefold.get(label.casefold())
            if matches:
                _add_finding(
                    findings,
                    "LABEL_CASE_MISMATCH_IN_TOPICTREE",
                    rel_base,
                    f"{label} -> {', '.join(matches)}",
                )
                slot = case_mismatches.setdefault(
                    label,
                    {
                        "ArchivedLabel": label,
                        "BaselineMatches": matches,
                        "ArticleCount": 0,
                        "Tasks": [],
                    },
                )
                slot["ArticleCount"] += count
                if task_id not in slot["Tasks"]:
                    slot["Tasks"].append(task_id)
            else:
                _add_finding(findings, "LABEL_NOT_IN_TOPICTREE", rel_base, label)
                slot = not_in_tree.setdefault(
                    label, {"ArchivedLabel": label, "ArticleCount": 0, "Tasks": []},
                )
                slot["ArticleCount"] += count
                if task_id not in slot["Tasks"]:
                    slot["Tasks"].append(task_id)


def _audit_dated_task(
    task_dir: Path,
    root: Path,
    budget: list[int],
    *,
    check_article_encoding: bool,
    graph_nodes: set[str],
    graph_casefold: dict[str, list[str]],
    class_labels: set[str],
    case_mismatches: dict[str, dict],
    not_in_tree: dict[str, dict],
    missing_ct: dict[str, dict],
) -> dict:
    rel_parts = task_dir.relative_to(root).parts
    domain = "/".join(rel_parts[:-2]) if len(rel_parts) >= 3 else "(root)"
    topic = rel_parts[-2] if len(rel_parts) >= 2 else ""
    task_date = rel_parts[-1]
    rel_task = _rel_str(task_dir, root)
    findings: list[dict] = []

    stage1_dirs: list[Path] = []
    stage2_zips: list[Path] = []
    stage2_dirs: list[Path] = []
    stage3_dirs: list[Path] = []

    try:
        with os.scandir(task_dir) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError as exc:
        _add_finding(findings, "UNREADABLE_PATH_SKIPPED", rel_task, f"scandir: {exc}")
        entries = []

    for entry in entries:
        _consume_budget(budget)
        path = Path(entry.path)
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError as exc:
            _add_finding(findings, "UNREADABLE_PATH_SKIPPED", _rel_str(path, root), f"stat: {exc}")
            continue
        if _is_reparse_or_link(info):
            _add_finding(findings, "SYMLINK_OR_REPARSE_SKIPPED", _rel_str(path, root))
            continue
        if stat.S_ISDIR(info.st_mode):
            if STAGE1_PREFIX_RE.match(entry.name):
                stage1_dirs.append(path)
            elif STAGE2_PREFIX_RE.match(entry.name):
                stage2_dirs.append(path)
            elif STAGE3_PREFIX_RE.match(entry.name):
                stage3_dirs.append(path)
        elif stat.S_ISREG(info.st_mode):
            if STAGE2_PREFIX_RE.match(entry.name) and entry.name.lower().endswith(".zip"):
                stage2_zips.append(path)

    # Stage 1 checks
    has_new_edges = False
    stage1_link_leaks = 0
    if not stage1_dirs:
        _add_finding(findings, "STAGE1_MISSING", rel_task)
    else:
        if len(stage1_dirs) > 1:
            _add_finding(findings, "STAGE1_MULTIPLE", rel_task, str(len(stage1_dirs)))
        for s1 in stage1_dirs:
            res1 = _scan_stage1_dir(s1, root, budget, findings)
            has_new_edges = has_new_edges or res1["HasNewEdges"]
            stage1_link_leaks += res1["LinkLeaks"]
        if not has_new_edges:
            _add_finding(findings, "STAGE1_MISSING_NEW_EDGES", _rel_str(stage1_dirs[0], root))

    # Stage 2 checks
    for s2d in stage2_dirs:
        _add_finding(findings, "STAGE2_EXTRACTED_DIR_UNEXPECTED", _rel_str(s2d, root))
    if not stage2_zips:
        _add_finding(findings, "STAGE2_ZIP_MISSING", rel_task)
    else:
        if len(stage2_zips) > 1:
            _add_finding(findings, "STAGE2_MULTIPLE_ZIPS", rel_task, str(len(stage2_zips)))
        for zpath in stage2_zips:
            zip_issue = _check_stage2_zip(zpath)
            if zip_issue is not None:
                _add_finding(findings, zip_issue, _rel_str(zpath, root))

    # Stage 3 checks
    has_cleaning_record = False
    article_count = 0
    article_issues = 0
    stage3_label_dir_count = 0
    seen_labels: set[str] = set()
    label_counts: Counter[str] = Counter()
    if not stage3_dirs:
        _add_finding(findings, "STAGE3_MISSING", rel_task)
    else:
        if len(stage3_dirs) > 1:
            _add_finding(findings, "STAGE3_MULTIPLE", rel_task, str(len(stage3_dirs)))
        for s3 in stage3_dirs:
            res3 = _scan_label_subtree(
                s3,
                root,
                budget,
                findings,
                check_article_encoding=check_article_encoding,
                require_cleaning_record=True,
            )
            has_cleaning_record = has_cleaning_record or res3["HasCleaningRecord"]
            article_count += res3["ArticleCount"]
            article_issues += res3["ArticleIssues"]
            stage3_label_dir_count += res3["LabelDirCount"]
            seen_labels.update(res3["AllSeenLabels"])
            for lbl, cnt in res3["Labels"].items():
                label_counts[lbl] += cnt
        if not has_cleaning_record:
            _add_finding(findings, "STAGE3_MISSING_CLEANING_RECORD", _rel_str(stage3_dirs[0], root))
        if stage3_label_dir_count == 0:
            _add_finding(findings, "STAGE3_NO_LABEL_DIRECTORIES", _rel_str(stage3_dirs[0], root))

    _check_labels_against_baseline(
        sorted(seen_labels),
        dict(label_counts),
        rel_task,
        rel_task,
        graph_nodes,
        graph_casefold,
        class_labels,
        findings,
        case_mismatches,
        not_in_tree,
        missing_ct,
    )

    crit_count = sum(1 for f in findings if f["Severity"] == "CRITICAL")
    warn_count = sum(1 for f in findings if f["Severity"] == "WARNING")
    if crit_count:
        task_status = "CRITICAL"
    elif warn_count:
        task_status = "WARNING"
    else:
        task_status = "HEALTHY"

    return {
        "Domain": domain,
        "Topic": topic,
        "TaskDate": task_date,
        "RelativePath": rel_task,
        "Status": task_status,
        "Stage1DirCount": len(stage1_dirs),
        "Stage1LinkLeaks": stage1_link_leaks,
        "Stage2ZipCount": len(stage2_zips),
        "Stage2UnexpectedDirCount": len(stage2_dirs),
        "Stage3DirCount": len(stage3_dirs),
        "HasCleaningRecord": has_cleaning_record,
        "ArticleCount": article_count,
        "ArticleIssueCount": article_issues,
        "LabelCount": len(seen_labels),
        "CriticalCount": crit_count,
        "WarningCount": warn_count,
        "Findings": findings[:MAX_FINDINGS_DETAIL],
        "AllFindingKinds": [f["Kind"] for f in findings],
        "FindingsTruncated": len(findings) > MAX_FINDINGS_DETAIL,
    }


def audit_archived_corpus(
    archive_root: str | Path = DEFAULT_ARCHIVE_ROOT,
    *,
    base_tree: str | Path = DEFAULT_TREE,
    base_class: str | Path = DEFAULT_CSV,
    check_article_encoding: bool = True,
) -> dict:
    """Audit archived three-stage task directories against the paired baseline (read-only)."""
    root = _validate_plain_dir(archive_root)
    try:
        pair = _capture_live_pair_readonly(base_tree, base_class)
    except (BackupInspectorError, MetadataError, ValueError, OSError) as exc:
        raise ArchiveAuditError(f"無法唯讀擷取現行基準雙表：{exc}") from exc

    try:
        _, _, tree_rows = _parse_csv_bytes(pair.tree_bytes, TREE_HEADERS, "baseline TopicTree")
        _, _, class_rows = _parse_csv_bytes(pair.class_bytes, HEADERS, "baseline ClassTable")
        _validate_edges(tree_rows)
        metadata = _metadata(class_rows)
    except (MetadataError, ValueError) as exc:
        raise ArchiveAuditError(f"基準雙表解析失敗：{exc}") from exc

    graph_nodes = {label for row in tree_rows for label in row[:2]}
    graph_casefold: dict[str, list[str]] = defaultdict(list)
    for label in sorted(graph_nodes):
        graph_casefold[label.casefold()].append(label)
    class_labels = set(metadata)

    budget = [0]
    root_findings: list[dict] = []
    tasks: list[dict] = []
    undated_dirs: list[dict] = []
    case_mismatches: dict[str, dict] = {}
    not_in_tree: dict[str, dict] = {}
    missing_ct: dict[str, dict] = {}

    # Iterative traversal supports arbitrary nested sub-domains.
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            _add_finding(root_findings, "UNREADABLE_PATH_SKIPPED", _rel_str(current, root), f"scandir: {exc}")
            continue
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                _add_finding(root_findings, "UNREADABLE_PATH_SKIPPED", _rel_str(path, root), f"stat: {exc}")
                continue
            if _is_reparse_or_link(info):
                _add_finding(root_findings, "SYMLINK_OR_REPARSE_SKIPPED", _rel_str(path, root))
                continue
            if not stat.S_ISDIR(info.st_mode):
                continue
            if _is_valid_date_name(entry.name):
                tasks.append(
                    _audit_dated_task(
                        path,
                        root,
                        budget,
                        check_article_encoding=check_article_encoding,
                        graph_nodes=graph_nodes,
                        graph_casefold=dict(graph_casefold),
                        class_labels=class_labels,
                        case_mismatches=case_mismatches,
                        not_in_tree=not_in_tree,
                        missing_ct=missing_ct,
                    )
                )
            elif "#t#[" in entry.name.casefold():
                match = LABEL_DIR_RE.fullmatch(entry.name)
                rel_legacy = _rel_str(path, root)
                legacy_findings: list[dict] = []
                if not match:
                    _add_finding(legacy_findings, "MALFORMED_LABEL_DIRECTORY", rel_legacy, entry.name)
                    undated_dirs.append({
                        "RelativePath": rel_legacy,
                        "Label": entry.name,
                        "ArticleCount": 0,
                        "ArticleIssueCount": 0,
                        "CriticalCount": 1,
                        "WarningCount": 0,
                        "Findings": legacy_findings,
                        "AllFindingKinds": [f["Kind"] for f in legacy_findings],
                    })
                    continue
                label = match.group(1)
                res_leg = _scan_label_subtree(
                    path,
                    root,
                    budget,
                    legacy_findings,
                    check_article_encoding=check_article_encoding,
                    initial_label=label,
                )
                _check_labels_against_baseline(
                    res_leg["AllSeenLabels"],
                    res_leg["Labels"],
                    rel_legacy,
                    rel_legacy,
                    graph_nodes,
                    dict(graph_casefold),
                    class_labels,
                    legacy_findings,
                    case_mismatches,
                    not_in_tree,
                    missing_ct,
                )
                undated_dirs.append({
                    "RelativePath": rel_legacy,
                    "Label": label,
                    "ArticleCount": res_leg["ArticleCount"],
                    "ArticleIssueCount": res_leg["ArticleIssues"],
                    "CriticalCount": sum(1 for f in legacy_findings if f["Severity"] == "CRITICAL"),
                    "WarningCount": sum(1 for f in legacy_findings if f["Severity"] == "WARNING"),
                    "Findings": legacy_findings[:MAX_FINDINGS_DETAIL],
                    "AllFindingKinds": [f["Kind"] for f in legacy_findings],
                })
            else:
                stack.append(path)

    tasks.sort(key=lambda t: t["RelativePath"])
    undated_dirs.sort(key=lambda d: d["RelativePath"])

    finding_counts: Counter[str] = Counter()
    for f in root_findings:
        finding_counts[f["Kind"]] += 1
    for t in tasks:
        for k in t["AllFindingKinds"]:
            finding_counts[k] += 1
    for d in undated_dirs:
        for k in d["AllFindingKinds"]:
            finding_counts[k] += 1

    total_critical = (
        sum(1 for f in root_findings if f["Severity"] == "CRITICAL")
        + sum(t["CriticalCount"] for t in tasks)
        + sum(d["CriticalCount"] for d in undated_dirs)
    )
    total_warning = (
        sum(1 for f in root_findings if f["Severity"] == "WARNING")
        + sum(t["WarningCount"] for t in tasks)
        + sum(d["WarningCount"] for d in undated_dirs)
    )

    if not tasks and not undated_dirs and not root_findings:
        overall = "EMPTY_ARCHIVE"
    elif total_critical > 0:
        overall = "CRITICAL_ISSUES"
    elif total_warning > 0:
        overall = "WARNINGS_ONLY"
    else:
        overall = "HEALTHY"

    # Strip internal helper list `AllFindingKinds` before returning serialized JSON.
    clean_tasks = [{k: v for k, v in t.items() if k != "AllFindingKinds"} for t in tasks]
    clean_undated = [{k: v for k, v in d.items() if k != "AllFindingKinds"} for d in undated_dirs]

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_ARCHIVE_CORPUS_AUDIT",
        "ArchiveRoot": str(root),
        "BaselineVersionId": pair.version_id,
        "CheckArticleEncoding": bool(check_article_encoding),
        "OverallStatus": overall,
        "Summary": {
            "TaskCount": len(clean_tasks),
            "HealthyTaskCount": sum(1 for t in clean_tasks if t["Status"] == "HEALTHY"),
            "WarningTaskCount": sum(1 for t in clean_tasks if t["Status"] == "WARNING"),
            "CriticalTaskCount": sum(1 for t in clean_tasks if t["Status"] == "CRITICAL"),
            "UndatedLegacyDirCount": len(clean_undated),
            "TotalArticles": sum(t["ArticleCount"] for t in clean_tasks) + sum(d["ArticleCount"] for d in clean_undated),
            "CriticalFindingCount": total_critical,
            "WarningFindingCount": total_warning,
            "Stage1LinkLeakCount": finding_counts.get("STAGE1_LINK_SUBTREE_LEAK", 0),
            "ArticleContentIssueCount": sum(finding_counts.get(k, 0) for k in ARTICLE_ISSUE_KINDS),
            "SymlinkSkippedCount": finding_counts.get("SYMLINK_OR_REPARSE_SKIPPED", 0),
            "FindingCountsByKind": dict(sorted(finding_counts.items())),
        },
        "LabelAlignment": {
            "CaseMismatches": sorted(case_mismatches.values(), key=lambda x: x["ArchivedLabel"]),
            "NotInTopicTree": sorted(not_in_tree.values(), key=lambda x: x["ArchivedLabel"]),
            "MissingClassTable": sorted(missing_ct.values(), key=lambda x: x["ArchivedLabel"]),
        },
        "RootFindings": root_findings[:MAX_FINDINGS_DETAIL],
        "Tasks": clean_tasks,
        "UndatedLegacyDirs": clean_undated,
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def format_audit_text(report: dict) -> str:
    """Render a Traditional Chinese summary of the archived corpus health audit."""
    status_labels = {
        "HEALTHY": "健康（未檢出重大問題或警告）",
        "WARNINGS_ONLY": "有結構提醒（無重大異常）",
        "CRITICAL_ISSUES": "⚠ 檢出重大問題（請優先處理標籤／連結外洩／正文異常）",
        "EMPTY_ARCHIVE": "歸檔根目錄目前沒有任務或舊版語料目錄",
    }
    s = report["Summary"]
    la = report["LabelAlignment"]
    lines = [
        "【歸檔語料健檢與基準標籤對齊報告（唯讀）】",
        f"整體狀態：{status_labels.get(report['OverallStatus'], report['OverallStatus'])}",
        f"歸檔根目錄：{report['ArchiveRoot']}",
        f"基準 VersionId：{report['BaselineVersionId']}",
        f"檢查正文 UTF-8／空白／NUL：{'是' if report['CheckArticleEncoding'] else '否'}",
        "",
        "【統計摘要】",
        f"日期任務數：{s['TaskCount']}（健康 {s['HealthyTaskCount']}／警告 {s['WarningTaskCount']}／重大 {s['CriticalTaskCount']}）",
        f"未標日期舊版 #T#[label] 目錄：{s['UndatedLegacyDirCount']} 個",
        f"總清整正文數：{s['TotalArticles']} 篇",
        f"重大發現數：{s['CriticalFindingCount']}；警告數：{s['WarningFindingCount']}",
        f"Stage 1 連結子樹外洩：{s['Stage1LinkLeakCount']}；正文異常：{s['ArticleContentIssueCount']}；略過連結：{s['SymlinkSkippedCount']}",
    ]
    if s["FindingCountsByKind"]:
        lines.append("發現分類：" + json.dumps(s["FindingCountsByKind"], ensure_ascii=False))

    if la["CaseMismatches"]:
        lines.append(f"\n【大小寫與 TopicTree 不一致的標籤（{len(la['CaseMismatches'])}）】")
        for item in la["CaseMismatches"][:30]:
            lines.append(
                f"  - {item['ArchivedLabel']} → {', '.join(item['BaselineMatches'])}"
                f"（{item['ArticleCount']} 篇）"
            )
    if la["NotInTopicTree"]:
        lines.append(f"\n【未出現在 TopicTree 的歸檔標籤（{len(la['NotInTopicTree'])}）】")
        for item in la["NotInTopicTree"][:30]:
            lines.append(f"  - {item['ArchivedLabel']}（{item['ArticleCount']} 篇）")
    if la["MissingClassTable"]:
        lines.append(f"\n【在 TopicTree 但缺少 ClassTable 的標籤（資訊性，{len(la['MissingClassTable'])}）】")
        for item in la["MissingClassTable"][:30]:
            lines.append(f"  - {item['ArchivedLabel']}（{item['ArticleCount']} 篇）")

    problem_tasks = [t for t in report["Tasks"] if t["Status"] != "HEALTHY"]
    if problem_tasks:
        lines.append(f"\n【待檢視任務（{len(problem_tasks)}）】")
        for t in problem_tasks[:40]:
            kinds = Counter(f["Kind"] for f in t["Findings"] if f["Severity"] != "INFO")
            kind_str = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items()))
            lines.append(f"  - [{t['Status']}] {t['RelativePath']}（{t['ArticleCount']} 篇）：{kind_str}")

    problem_legacy = [
        d for d in report.get("UndatedLegacyDirs", [])
        if d["CriticalCount"] > 0 or d["WarningCount"] > 0
    ]
    if problem_legacy:
        lines.append(f"\n【待檢視未標日期舊版目錄（{len(problem_legacy)}）】")
        for d in problem_legacy[:40]:
            sev = "CRITICAL" if d["CriticalCount"] > 0 else "WARNING"
            kinds = Counter(f["Kind"] for f in d.get("Findings", []) if f["Severity"] != "INFO")
            kind_str = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items()))
            lines.append(f"  - [{sev}] {d['RelativePath']}（{d['ArticleCount']} 篇）：{kind_str}")

    root_findings = report.get("RootFindings", [])
    if root_findings:
        lines.append(f"\n【根目錄掃描異常（{len(root_findings)}）】")
        for f in root_findings[:40]:
            lines.append(f"  - [{f['Severity']}] {f['Kind']} — {f['Path']}")

    lines.append("\n本報告僅供唯讀健檢，未建立鎖檔、未讀取或輸出文章內文，亦未修改任何檔案。")
    return "\n".join(lines)


def render_audit_html(report: dict) -> str:
    """Render a self-contained offline XSS-safe HTML dashboard for the corpus audit."""
    s = report["Summary"]
    la = report["LabelAlignment"]
    status_color = {
        "HEALTHY": "#1E8E3E",
        "WARNINGS_ONLY": "#E37400",
        "CRITICAL_ISSUES": "#D93025",
        "EMPTY_ARCHIVE": "#5F6368",
    }.get(report["OverallStatus"], "#5F6368")

    label_rows = []
    for bucket, badge, color in (
        ("CaseMismatches", "大小寫不符", "#D93025"),
        ("NotInTopicTree", "未在 TopicTree", "#D93025"),
        ("MissingClassTable", "缺 ClassTable（資訊）", "#5F6368"),
    ):
        for item in la[bucket]:
            matches = ", ".join(item.get("BaselineMatches", []))
            tasks_str = ", ".join(item.get("Tasks", [])[:5])
            label_rows.append(
                "<tr>"
                f'<td><span class="badge" style="background:{color}">{html.escape(badge)}</span></td>'
                f"<td>{html.escape(item['ArchivedLabel'])}</td>"
                f"<td>{html.escape(matches or '—')}</td>"
                f"<td style='text-align:right'>{int(item['ArticleCount'])}</td>"
                f"<td>{html.escape(tasks_str)}</td>"
                "</tr>"
            )
    label_table_body = "".join(label_rows) or '<tr><td colspan="5">無標籤對齊差異</td></tr>'

    task_rows = []
    for t in report["Tasks"]:
        color = {"HEALTHY": "#1E8E3E", "WARNING": "#E37400", "CRITICAL": "#D93025"}.get(t["Status"], "#5F6368")
        kinds = Counter(f["Kind"] for f in t["Findings"] if f["Severity"] != "INFO")
        detail = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items())) or "—"
        task_rows.append(
            "<tr>"
            f'<td><span class="badge" style="background:{color}">{html.escape(t["Status"])}</span></td>'
            f"<td>{html.escape(t['RelativePath'])}</td>"
            f"<td style='text-align:right'>{int(t['ArticleCount'])}</td>"
            f"<td style='text-align:right'>{int(t['LabelCount'])}</td>"
            f"<td style='text-align:right'>{int(t['CriticalCount'])}</td>"
            f"<td style='text-align:right'>{int(t['WarningCount'])}</td>"
            f"<td>{html.escape(detail)}</td>"
            "</tr>"
        )
    task_table_body = "".join(task_rows) or '<tr><td colspan="7">尚無日期任務</td></tr>'

    root_findings = report.get("RootFindings", [])
    root_rows = []
    for f in root_findings:
        sev = f.get("Severity", "INFO")
        color = {"CRITICAL": "#D93025", "WARNING": "#E37400", "INFO": "#5F6368"}.get(sev, "#5F6368")
        root_rows.append(
            "<tr>"
            f'<td><span class="badge" style="background:{color}">{html.escape(str(sev))}</span></td>'
            f"<td>{html.escape(str(f.get('Kind', '')))}</td>"
            f"<td>{html.escape(str(f.get('Path', '')))}</td>"
            f"<td>{html.escape(str(f.get('Detail', '') or '—'))}</td>"
            "</tr>"
        )
    root_table_body = "".join(root_rows) or '<tr><td colspan="4">無根目錄掃描異常</td></tr>'

    legacy_dirs = report.get("UndatedLegacyDirs", [])
    legacy_rows = []
    for d in legacy_dirs:
        if d["CriticalCount"] > 0:
            st, color = "CRITICAL", "#D93025"
        elif d["WarningCount"] > 0:
            st, color = "WARNING", "#E37400"
        else:
            st, color = "HEALTHY", "#1E8E3E"
        non_info = [f for f in d.get("Findings", []) if f.get("Severity") != "INFO"]
        kinds = Counter(f["Kind"] for f in non_info)
        kind_summary = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items()))
        sample_paths = ", ".join(str(f.get("Path", "")) for f in non_info[:5] if f.get("Path"))
        detail = f"{kind_summary}（{sample_paths}）" if (kind_summary and sample_paths) else (kind_summary or "—")
        legacy_rows.append(
            "<tr>"
            f'<td><span class="badge" style="background:{color}">{html.escape(st)}</span></td>'
            f"<td>{html.escape(str(d.get('RelativePath', '')))}</td>"
            f"<td>{html.escape(str(d.get('Label', '')))}</td>"
            f"<td style='text-align:right'>{int(d['ArticleCount'])}</td>"
            f"<td style='text-align:right'>{int(d['CriticalCount'])}</td>"
            f"<td style='text-align:right'>{int(d['WarningCount'])}</td>"
            f"<td>{html.escape(detail)}</td>"
            "</tr>"
        )
    legacy_table_body = "".join(legacy_rows) or '<tr><td colspan="7">尚無未標日期舊版目錄</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>ATEI 歸檔語料健檢報告</title>
<style>
  body {{ font-family: "Microsoft JhengHei UI", "Segoe UI", sans-serif; margin: 20px; background: #f8f9fa; color: #202124; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; margin: 14px 0 20px; }}
  .card {{ background: #fff; border: 1px solid #dadce0; border-radius: 8px; padding: 12px 16px; min-width: 140px; }}
  .card .num {{ font-size: 24px; font-weight: 700; margin-top: 4px; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; margin-bottom: 24px; font-size: 13px; }}
  th, td {{ border: 1px solid #dadce0; padding: 7px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f3f4; }}
  .badge {{ color: #fff; border-radius: 4px; padding: 2px 7px; font-size: 12px; white-space: nowrap; }}
</style>
</head>
<body>
<h1>ATEI 歸檔語料健檢與基準標籤對齊報告（唯讀）</h1>
<p>狀態：<span class="badge" style="background:{status_color}">{html.escape(report['OverallStatus'])}</span>
｜歸檔根目錄：<code>{html.escape(report['ArchiveRoot'])}</code>
｜基準 VersionId：<code>{html.escape(str(report['BaselineVersionId'])[:16])}…</code></p>
<div class="cards">
  <div class="card"><div>日期任務數</div><div class="num">{int(s['TaskCount'])}</div></div>
  <div class="card"><div>總正文數</div><div class="num">{int(s['TotalArticles'])}</div></div>
  <div class="card"><div>重大發現</div><div class="num" style="color:#D93025">{int(s['CriticalFindingCount'])}</div></div>
  <div class="card"><div>警告</div><div class="num" style="color:#E37400">{int(s['WarningFindingCount'])}</div></div>
  <div class="card"><div>Stage 1 連結外洩</div><div class="num">{int(s['Stage1LinkLeakCount'])}</div></div>
</div>
<h2>標籤對齊差異</h2>
<table>
  <thead><tr><th>類型</th><th>歸檔標籤</th><th>TopicTree 相符項目</th><th>篇數</th><th>相關任務（前 5）</th></tr></thead>
  <tbody>{label_table_body}</tbody>
</table>
<h2>逐任務狀態（{int(s['TaskCount'])}）</h2>
<table>
  <thead><tr><th>狀態</th><th>任務路徑</th><th>篇數</th><th>標籤數</th><th>重大</th><th>警告</th><th>發現摘要</th></tr></thead>
  <tbody>{task_table_body}</tbody>
</table>
<h2>根目錄掃描異常（{len(root_findings)}）</h2>
<table>
  <thead><tr><th>嚴重度</th><th>類型</th><th>路徑</th><th>說明</th></tr></thead>
  <tbody>{root_table_body}</tbody>
</table>
<h2>未標日期舊版 #T#[label] 目錄（{len(legacy_dirs)}）</h2>
<table>
  <thead><tr><th>狀態</th><th>目錄路徑</th><th>標籤</th><th>篇數</th><th>重大</th><th>警告</th><th>發現與受影響路徑</th></tr></thead>
  <tbody>{legacy_table_body}</tbody>
</table>
<p style="font-size:12px;color:#5F6368">本報告由零落盤唯讀健檢產生，未修改任何檔案、未建立鎖檔，且不含文章內文。</p>
</body>
</html>
"""


def open_archive_auditor_window(
    parent,
    *,
    archive_root: str | Path = DEFAULT_ARCHIVE_ROOT,
    base_tree: str | Path = DEFAULT_TREE,
    base_class: str | Path = DEFAULT_CSV,
):
    """Open a strictly read-only Tkinter window for archived corpus health auditing."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    dpi_scale = configure_hidpi_ui(parent)
    win = tk.Toplevel(parent)
    win.title("ATEI 歸檔語料健檢與標籤對齊（唯讀）")
    apply_scaled_window_bounds(win, 1120, 740, 820, 560, dpi_scale)
    win.transient(parent)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(2, weight=1)

    state: dict = {"report": None, "results": Queue()}
    status_var = tk.StringVar(master=win, value="準備執行唯讀健檢…")
    check_enc_var = tk.BooleanVar(master=win, value=True)

    top = ttk.Frame(win, padding=(12, 10, 12, 6))
    top.grid(row=0, column=0, sticky="ew")
    ttk.Checkbutton(top, text="檢查正文 UTF-8、NUL 與空白", variable=check_enc_var).pack(side="left")
    rescan_btn = ttk.Button(top, text="重新掃描")
    rescan_btn.pack(side="left", padx=(10, 0))
    browser_btn = ttk.Button(top, text="於瀏覽器檢視報表（零落盤）", state="disabled")
    browser_btn.pack(side="left", padx=(8, 0))

    ttk.Label(win, textvariable=status_var, padding=(12, 0, 12, 6)).grid(
        row=1, column=0, sticky="w",
    )

    notebook = ttk.Notebook(win)
    notebook.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 12))

    def make_tab(title: str, *, monospace: bool = False):
        pane = ttk.Frame(notebook, padding=6)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(0, weight=1)
        widget = tk.Text(
            pane,
            wrap="word",
            font=("Consolas", 10) if monospace else ("Microsoft JhengHei UI", 10),
            padx=8,
            pady=8,
        )
        bar = ttk.Scrollbar(pane, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=bar.set)
        widget.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        configure_readonly_copyable_text(widget, win)
        notebook.add(pane, text=title)
        return widget

    summary_text = make_tab("健檢摘要")
    tasks_text = make_tab("逐任務狀態", monospace=True)
    labels_text = make_tab("標籤對齊差異")
    json_text = make_tab("原始稽核 JSON", monospace=True)

    def set_text(widget, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def open_browser() -> None:
        report = state["report"]
        if report is None:
            return
        try:
            open_html_in_browser(render_audit_html(report))
        except Exception as exc:
            messagebox.showerror("報表開啟失敗", f"無法於瀏覽器開啟：{exc}", parent=win)

    def start_scan() -> None:
        rescan_btn.configure(state="disabled")
        browser_btn.configure(state="disabled")
        check_enc = bool(check_enc_var.get())
        status_var.set("正在唯讀掃描歸檔語料與比對基準雙表…")

        def worker():
            try:
                report = audit_archived_corpus(
                    archive_root,
                    base_tree=base_tree,
                    base_class=base_class,
                    check_article_encoding=check_enc,
                )
                state["results"].put(("ok", report))
            except Exception as exc:
                state["results"].put(("error", f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=worker, daemon=True).start()
        win.after(80, poll)

    def poll() -> None:
        if not win.winfo_exists():
            return
        try:
            kind, value = state["results"].get_nowait()
        except Empty:
            win.after(80, poll)
            return
        rescan_btn.configure(state="normal")
        if kind == "ok":
            state["report"] = value
            browser_btn.configure(state="normal")
            set_text(summary_text, format_audit_text(value))
            task_lines = []
            for t in value["Tasks"]:
                kinds = Counter(f["Kind"] for f in t["Findings"] if f["Severity"] != "INFO")
                detail = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items())) or "OK"
                task_lines.append(
                    f"[{t['Status']:8s}] {t['RelativePath']} | 正文 {t['ArticleCount']} | 標籤 {t['LabelCount']} | {detail}"
                )
            for d in value.get("UndatedLegacyDirs", []):
                if d["CriticalCount"] > 0 or d["WarningCount"] > 0:
                    st = "CRITICAL" if d["CriticalCount"] > 0 else "WARNING"
                    kinds = Counter(f["Kind"] for f in d.get("Findings", []) if f["Severity"] != "INFO")
                    detail = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items()))
                    task_lines.append(
                        f"[{st:8s}] [舊版] {d['RelativePath']} | 正文 {d['ArticleCount']} | {detail}"
                    )
            for f in value.get("RootFindings", []):
                task_lines.append(f"[{f['Severity']:8s}] [根目錄] {f['Kind']} | {f['Path']}")
            set_text(tasks_text, "\n".join(task_lines) or "尚無日期任務。")

            la = value["LabelAlignment"]
            label_lines = [
                f"大小寫不符：{len(la['CaseMismatches'])} 項",
                *[f"  - {x['ArchivedLabel']} → {', '.join(x['BaselineMatches'])}（{x['ArticleCount']} 篇）" for x in la["CaseMismatches"]],
                f"\n未出現在 TopicTree：{len(la['NotInTopicTree'])} 項",
                *[f"  - {x['ArchivedLabel']}（{x['ArticleCount']} 篇）" for x in la["NotInTopicTree"]],
                f"\n缺 ClassTable（資訊性）：{len(la['MissingClassTable'])} 項",
                *[f"  - {x['ArchivedLabel']}（{x['ArticleCount']} 篇）" for x in la["MissingClassTable"]],
            ]
            set_text(labels_text, "\n".join(label_lines))
            set_text(json_text, json.dumps(value, ensure_ascii=False, indent=2))
            s = value["Summary"]
            status_var.set(
                f"健檢完成：{value['OverallStatus']}｜任務 {s['TaskCount']}、正文 {s['TotalArticles']} 篇、"
                f"重大 {s['CriticalFindingCount']}、警告 {s['WarningFindingCount']}（唯讀）"
            )
        else:
            state["report"] = None
            status_var.set(f"健檢失敗：{value}")
            set_text(summary_text, f"無法執行歸檔語料健檢：\n{value}")
            set_text(tasks_text, "")
            set_text(labels_text, "")
            set_text(json_text, "")

    rescan_btn.configure(command=start_scan)
    browser_btn.configure(command=open_browser)
    start_scan()
    return win


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Strictly read-only archived corpus health auditor")
    parser.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    parser.add_argument("--base-tree", type=Path, default=None)
    parser.add_argument("--base-class", type=Path, default=None)
    parser.add_argument("--skip-encoding-check", action="store_true", help="Skip article UTF-8/NUL/blank file reads")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    args = parser.parse_args(argv)

    if (args.base_tree is None) != (args.base_class is None):
        print("ERROR: --base-tree and --base-class must be supplied together", file=sys.stderr)
        return 2
    base_tree = args.base_tree if args.base_tree is not None else DEFAULT_TREE
    base_class = args.base_class if args.base_class is not None else DEFAULT_CSV

    try:
        report = audit_archived_corpus(
            args.archive_root,
            base_tree=base_tree,
            base_class=base_class,
            check_article_encoding=not args.skip_encoding_check,
        )
    except ArchiveAuditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_audit_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
