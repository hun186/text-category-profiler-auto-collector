"""Strictly read-only task directory ZIP discovery, correlation, and archive catalog.

Discovers Stage 1/2/3 ZIP candidates inside a user-selected directory, correlates
same-task candidates using existing crawler report hashes, source archive names,
and package timestamps, and lists existing domain/topic directories under the
archive root without modifying any file, creating any lock file, guessing task
dates, or claiming verified task identity / approval.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import zipfile
import zlib

from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review import task_pairing
from taxonomy_review import task_zip_plan

MAX_SCAN_ENTRIES = 512
MAX_SCAN_ZIPS = 64
MAX_CANDIDATE_BUNDLES = 64
MAX_ARCHIVE_DIR_ENTRIES = 512
MAX_SUMMARY_READ_BYTES = task_zip_plan.MAX_SUMMARY_BYTES
MAX_CRAWLER_RECORD_READ_BYTES = 16_000_000

_DATE_DIR_RE = re.compile(r"^[0-9]{8}$")
_SCOPE_ORDER = {
    "FULL_THREE_STAGE": 0,
    "STAGE1_AND_STAGE2": 1,
    "STAGE1_ONLY": 2,
}
_CORRELATION_ORDER = {
    "CORROBORATED": 0,
    "PARTIAL_CORROBORATION": 1,
    "SOLE_UNCORROBORATED": 2,
    "MISMATCH_WARNING": 3,
}


class TaskDiscoveryError(ValueError):
    """Raised when a discovery input directory is missing or unsafe."""


def _is_reparse_or_link(info: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(info.st_mode)
        or (getattr(info, "st_file_attributes", 0) & 0x400)
    )


def _validate_plain_directory(path: str | Path) -> Path:
    raw = Path(path)
    if ".." in raw.parts:
        raise TaskDiscoveryError("directory path must not contain parent traversal")
    target = raw.absolute()
    if not target.exists():
        raise TaskDiscoveryError(f"directory does not exist: {target}")
    for item in reversed((target, *target.parents)):
        try:
            info = item.lstat()
        except OSError as exc:
            raise TaskDiscoveryError(f"cannot inspect directory: {item}") from exc
        if _is_reparse_or_link(info) or not stat.S_ISDIR(info.st_mode):
            raise TaskDiscoveryError(f"not a plain directory (link/reparse point): {item}")
    return target


def _is_plain_file(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and not _is_reparse_or_link(info)


def _open_plain_readonly(path: Path):
    if not _is_plain_file(path):
        raise TaskDiscoveryError(f"not a plain regular file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise TaskDiscoveryError(f"not a regular file: {path}")
        if info.st_size > task_zip_plan.MAX_ARCHIVE_BYTES:
            raise task_zip_plan.ImportPlanError("compressed archive exceeds byte budget")
        return os.fdopen(fd, "rb")
    except Exception:
        os.close(fd)
        raise


def _read_crawler_records(archive: zipfile.ZipFile, handle) -> tuple[dict, list[str]]:
    """Verify and hash only non-article crawler report members using bounded raw streams."""
    records: dict[str, list[dict]] = {}
    warnings: list[str] = []
    ordered = sorted(archive.infolist(), key=lambda info: info.header_offset)
    offsets = [info.header_offset for info in ordered] + [archive.start_dir]
    if any(a >= b for a, b in zip(offsets, offsets[1:])):
        raise task_zip_plan.ImportPlanError("overlapping ZIP member offsets")
    for info, boundary in zip(ordered, offsets[1:]):
        parts = task_zip_plan._parts(info)
        if info.is_dir():
            continue
        if parts[-1] not in task_zip_plan.CRAWLER_RECORDS:
            continue
        if task_zip_plan._label(parts) is not None:
            continue
        name = "/".join(parts)
        is_summary = parts[-1] == "抓取摘要.txt"
        limit = MAX_SUMMARY_READ_BYTES if is_summary else MAX_CRAWLER_RECORD_READ_BYTES
        if info.file_size > limit:
            warnings.append(f"CRAWLER_RECORD_EXCEEDS_BUDGET:{parts[-1]}")
            records.setdefault(parts[-1], []).append({"Path": name, "Oversized": True})
            continue
        digest = hashlib.sha256()
        summary_buf = bytearray() if is_summary else None
        size = 0
        crc = 0
        for chunk in task_zip_plan._member_chunks(handle, info, boundary):
            crc = zlib.crc32(chunk, crc)
            size += len(chunk)
            if size > info.file_size or size > limit:
                raise task_zip_plan.ImportPlanError(f"crawler record exceeds byte budget: {name}")
            digest.update(chunk)
            if summary_buf is not None:
                summary_buf.extend(chunk)
        if size != info.file_size:
            raise task_zip_plan.ImportPlanError(f"uncompressed size mismatch: {name}")
        if crc != info.CRC:
            raise task_zip_plan.ImportPlanError(f"CRC mismatch: {name}")
        evidence: dict = {"Path": name, "Sha256": digest.hexdigest()}
        if summary_buf is not None:
            try:
                text = summary_buf.decode("utf-8-sig")
                evidence["SourceArchiveReferences"] = [
                    line.partition("：")[2].strip()
                    for line in text.splitlines()
                    if line.startswith("來源元素據：")
                ]
            except UnicodeError:
                evidence["SourceArchiveReferences"] = []
                warnings.append("SUMMARY_ENCODING_UNSUPPORTED")
        records.setdefault(parts[-1], []).append(evidence)
    return records, warnings


def _is_valid_stage3(rows: list[tuple[str, ...]]) -> bool:
    has_cleaning_record = any(p[-1] == task_zip_plan.CLEANING_RECORD for p in rows)
    if not has_cleaning_record:
        return False
    has_labelled_txt = False
    for p in rows:
        label = task_zip_plan._label(p)
        if label and p[-1].lower().endswith(".txt"):
            has_labelled_txt = True
        elif task_zip_plan._legacy_train_like(p):
            return False
    return has_labelled_txt


def classify_zip_file(path: str | Path) -> dict:
    """Classify a single plain ZIP file as Stage1, Stage2, Stage3, AMBIGUOUS, UNKNOWN, or INVALID."""
    target = Path(path).absolute()
    base_info = {
        "Path": str(target),
        "Name": target.name,
        "NormalizedBasename": task_pairing._basename(target.name),
        "PackageTimestamp": task_pairing._stamp(target.name),
    }
    if target.suffix.lower() != ".zip":
        return {**base_info, "Role": "INVALID", "Error": "not a .zip file"}
    try:
        with ExitStack() as stack:
            handle = stack.enter_context(_open_plain_readonly(target))
            archive = stack.enter_context(zipfile.ZipFile(handle, "r"))
            rows = task_zip_plan._inventory_open(archive)

            has_new_edges = any(p[-1] == "新增邊.csv" for p in rows)
            has_cleaning_record = any(p[-1] == task_zip_plan.CLEANING_RECORD for p in rows)
            has_crawler_record = any(
                p[-1] in task_zip_plan.CRAWLER_RECORDS and task_zip_plan._label(p) is None
                for p in rows
            )

            # Check Stage 1 carefully: normal Stage 1 ZIPs contain #T#[label]/url.txt
            # link subtrees, so testing Stage 2 alone would falsely match Stage 1.
            stage1_plan = None
            stage1_error = None
            if has_new_edges:
                if has_cleaning_record or has_crawler_record:
                    markers = ["新增邊.csv"]
                    if has_cleaning_record:
                        markers.append(task_zip_plan.CLEANING_RECORD)
                    if has_crawler_record:
                        markers.append("crawler_records")
                    return {
                        **base_info,
                        "Role": "AMBIGUOUS",
                        "Reason": "mixed stage markers: " + ", ".join(markers),
                        "MemberFiles": len(rows),
                    }
                try:
                    stage1_plan = task_zip_plan._plan_stage1(rows)
                except task_zip_plan.ImportPlanError as exc:
                    stage1_error = str(exc)

            stage2_plan = None
            stage3_ok = False
            if not has_new_edges:
                if has_cleaning_record:
                    try:
                        stage3_ok = _is_valid_stage3(rows)
                    except task_zip_plan.ImportPlanError:
                        stage3_ok = False
                else:
                    try:
                        stage2_plan = task_zip_plan._plan_stage2(rows)
                    except task_zip_plan.ImportPlanError:
                        stage2_plan = None

            matched_roles = []
            if stage1_plan is not None:
                matched_roles.append("Stage1")
            if stage2_plan is not None:
                matched_roles.append("Stage2")
            if stage3_ok:
                matched_roles.append("Stage3")

            if len(matched_roles) > 1:
                return {
                    **base_info,
                    "Role": "AMBIGUOUS",
                    "Reason": "matches multiple stage roles: " + ", ".join(matched_roles),
                    "MemberFiles": len(rows),
                }

            if matched_roles == ["Stage1"]:
                return {
                    **base_info,
                    "Role": "Stage1",
                    "MemberFiles": len(rows),
                    "CandidateFiles": stage1_plan["CandidateFiles"],
                    "KeepCount": len(stage1_plan["KeepFiles"]),
                    "ExcludeCount": len(stage1_plan["ExcludeFiles"]),
                }

            if matched_roles == ["Stage2"]:
                records, warnings = _read_crawler_records(archive, handle)
                return {
                    **base_info,
                    "Role": "Stage2",
                    "MemberFiles": len(rows),
                    "LabelledTextFiles": stage2_plan["LabelledTextFiles"],
                    "CrawlerRecords": records,
                    "Warnings": warnings,
                }

            if matched_roles == ["Stage3"]:
                records, warnings = _read_crawler_records(archive, handle)
                return {
                    **base_info,
                    "Role": "Stage3",
                    "MemberFiles": len(rows),
                    "CrawlerRecords": records,
                    "Warnings": warnings,
                }

            if has_new_edges and stage1_error:
                return {
                    **base_info,
                    "Role": "INVALID",
                    "Error": f"invalid Stage 1 candidate structure: {stage1_error}",
                }
            if has_cleaning_record:
                reason = "contains cleaning record but missing valid labelled TXT or has unexpected train-like files"
            else:
                reason = "does not match Stage 1 (新增邊.csv), Stage 2 (#T#[label]/*.txt), or Stage 3 (cleaning record)"
            return {
                **base_info,
                "Role": "UNKNOWN",
                "Reason": reason,
                "MemberFiles": len(rows),
            }
    except (OSError, zipfile.BadZipFile, zlib.error, task_zip_plan.ImportPlanError, TaskDiscoveryError) as exc:
        return {**base_info, "Role": "INVALID", "Error": f"{type(exc).__name__}: {exc}"}


def _compare_s2_s3(stage2: dict, stage3: dict) -> dict:
    raw = stage2.get("CrawlerRecords", {})
    clean = stage3.get("CrawlerRecords", {})
    matching = []
    differing = []
    ambiguous = []
    unavailable = []
    for name in task_pairing.RECORDS:
        a = raw.get(name, [])
        b = clean.get(name, [])
        if len(a) > 1 or len(b) > 1:
            ambiguous.append(name)
        elif not a or not b:
            unavailable.append(name)
        elif a[0].get("Oversized") or b[0].get("Oversized"):
            unavailable.append(name)
        elif a[0].get("Sha256") != b[0].get("Sha256"):
            differing.append(name)
        else:
            matching.append(name)

    raw_stamp = stage2.get("PackageTimestamp")
    clean_stamp = stage3.get("PackageTimestamp")
    stamp_match = (raw_stamp == clean_stamp) if (raw_stamp and clean_stamp) else None

    signals = []
    warnings = []
    if matching:
        signals.append("CRAWLER_RECORDS_MATCH:" + ",".join(matching))
    if stamp_match is True:
        signals.append(f"PACKAGE_TIMESTAMP_MATCH:{raw_stamp}")
    if differing:
        warnings.append("CRAWLER_RECORD_CONTENT_DIFFERS:" + ",".join(differing))
    if ambiguous:
        warnings.append("AMBIGUOUS_CRAWLER_RECORD:" + ",".join(ambiguous))
    if stamp_match is False:
        warnings.append(f"PACKAGE_TIMESTAMP_DIFFERS:{raw_stamp}!={clean_stamp}")

    has_mismatch = bool(differing or ambiguous or stamp_match is False)
    corroborated = (not has_mismatch) and (
        bool(matching)
        or (not raw and not clean and stamp_match is True)
    )
    return {
        "Corroborated": corroborated,
        "HasMismatch": has_mismatch,
        "MatchingRecords": matching,
        "DifferingRecords": differing,
        "AmbiguousRecords": ambiguous,
        "UnavailableRecords": unavailable,
        "TimestampMatches": stamp_match,
        "Signals": signals,
        "Warnings": warnings,
    }


def _compare_s1_s2(stage1: dict, stage2: dict) -> dict:
    raw = stage2.get("CrawlerRecords", {})
    refs = raw.get("抓取摘要.txt", [])
    signals = []
    warnings = []
    source_match = None
    has_mismatch = False

    if len(refs) > 1:
        warnings.append("AMBIGUOUS_CRAWLER_RECORD:抓取摘要.txt")
        has_mismatch = True
    elif len(refs) == 1:
        if refs[0].get("Oversized"):
            warnings.append("CRAWLER_RECORD_EXCEEDS_BUDGET:抓取摘要.txt")
        else:
            values = refs[0].get("SourceArchiveReferences", [])
            if len(values) > 1:
                warnings.append("AMBIGUOUS_SOURCE_ARCHIVE_REFERENCE")
                has_mismatch = True
            elif len(values) == 1 and values[0]:
                expected = task_pairing._basename(values[0])
                actual = stage1["NormalizedBasename"]
                if expected.lower().endswith(".zip") and actual.lower().endswith(".zip"):
                    source_match = expected == actual
                    if source_match:
                        signals.append("SOURCE_ARCHIVE_NAME_MATCHES")
                    else:
                        warnings.append(f"SOURCE_ARCHIVE_NAME_MISMATCH:{expected}!={actual}")
                        has_mismatch = True
                else:
                    warnings.append("SOURCE_ARCHIVE_NAME_UNRECOGNIZED")
    return {
        "SourceNameMatches": source_match,
        "HasMismatch": has_mismatch,
        "Signals": signals,
        "Warnings": warnings,
    }


def _make_bundle(stage1: dict, stage2: dict | None, stage3: dict | None) -> dict:
    signals: list[str] = []
    warnings: list[str] = []
    if stage2 is not None:
        warnings.extend(stage2.get("Warnings", []))
    if stage3 is not None:
        warnings.extend(stage3.get("Warnings", []))

    if stage2 is not None and stage3 is not None:
        scope = "FULL_THREE_STAGE"
        c12 = _compare_s1_s2(stage1, stage2)
        c23 = _compare_s2_s3(stage2, stage3)
        signals.extend(c12["Signals"])
        signals.extend(c23["Signals"])
        warnings.extend(c12["Warnings"])
        warnings.extend(c23["Warnings"])
        if c12["HasMismatch"] or c23["HasMismatch"]:
            level = "MISMATCH_WARNING"
        elif c12["SourceNameMatches"] is True and c23["Corroborated"]:
            level = "CORROBORATED"
        elif c12["SourceNameMatches"] is True or c23["Corroborated"]:
            level = "PARTIAL_CORROBORATION"
        else:
            level = "SOLE_UNCORROBORATED"
    elif stage2 is not None:
        scope = "STAGE1_AND_STAGE2"
        c12 = _compare_s1_s2(stage1, stage2)
        signals.extend(c12["Signals"])
        warnings.extend(c12["Warnings"])
        if c12["HasMismatch"]:
            level = "MISMATCH_WARNING"
        elif c12["SourceNameMatches"] is True:
            level = "CORROBORATED"
        else:
            level = "SOLE_UNCORROBORATED"
    else:
        scope = "STAGE1_ONLY"
        level = "SOLE_UNCORROBORATED"

    return {
        "Scope": scope,
        "Stage1": stage1["Path"],
        "Stage2": stage2["Path"] if stage2 is not None else None,
        "Stage3": stage3["Path"] if stage3 is not None else None,
        "CorrelationLevel": level,
        "Signals": signals,
        "Warnings": warnings,
    }


def _build_candidate_bundles(
    stage1s: list[dict],
    stage2s: list[dict],
    stage3s: list[dict],
) -> tuple[list[dict], bool]:
    bundles: list[dict] = []
    if not stage1s:
        return bundles, False

    # Single-candidate-per-stage cases always produce the single exact bundle so
    # callers see either corroborated match or explicit mismatch review warning.
    if len(stage1s) == 1 and len(stage2s) == 1 and len(stage3s) == 1:
        return [_make_bundle(stage1s[0], stage2s[0], stage3s[0])], False
    if len(stage1s) == 1 and len(stage2s) == 1 and not stage3s:
        return [_make_bundle(stage1s[0], stage2s[0], None)], False
    if len(stage1s) == 1 and not stage2s:
        bundle = _make_bundle(stage1s[0], None, None)
        if stage3s:
            bundle["Warnings"].append("STAGE3_FOUND_WITHOUT_STAGE2")
        return [bundle], False

    seen_keys: set[tuple[str, str | None, str | None]] = set()
    corroborated_s1_s2: set[tuple[str, str]] = set()
    covered_s1: set[str] = set()
    covered_s2: set[str] = set()
    covered_s3: set[str] = set()
    c12_cache: dict[tuple[str, str], dict] = {}
    c23_cache: dict[tuple[str, str], dict] = {}

    def get_c12(s1: dict, s2: dict) -> dict:
        key = (s1["Path"], s2["Path"])
        if key not in c12_cache:
            c12_cache[key] = _compare_s1_s2(s1, s2)
        return c12_cache[key]

    def get_c23(s2: dict, s3: dict) -> dict:
        key = (s2["Path"], s3["Path"])
        if key not in c23_cache:
            c23_cache[key] = _compare_s2_s3(s2, s3)
        return c23_cache[key]

    def add_bundle(s1: dict, s2: dict | None, s3: dict | None) -> bool:
        key = (s1["Path"], s2["Path"] if s2 else None, s3["Path"] if s3 else None)
        if key in seen_keys:
            return False
        seen_keys.add(key)
        bundle = _make_bundle(s1, s2, s3)
        if s2 is None and not stage2s and stage3s:
            bundle["Warnings"].append("STAGE3_FOUND_WITHOUT_STAGE2")
        bundles.append(bundle)
        covered_s1.add(s1["Path"])
        if s2 is not None:
            covered_s2.add(s2["Path"])
        if s3 is not None:
            covered_s3.add(s3["Path"])
        return True

    # Pass 1: preserve ALL corroborated triples (do not greedily consume each ZIP once).
    for s1 in stage1s:
        for s2 in stage2s:
            c12 = get_c12(s1, s2)
            if c12["HasMismatch"]:
                continue
            for s3 in stage3s:
                c23 = get_c23(s2, s3)
                if c23["Corroborated"] and not c23["HasMismatch"]:
                    add_bundle(s1, s2, s3)
                    corroborated_s1_s2.add((s1["Path"], s2["Path"]))

    # Pass 2: preserve ALL corroborated Stage 1 + Stage 2 pairs not already in a corroborated triple.
    for s1 in stage1s:
        for s2 in stage2s:
            if (s1["Path"], s2["Path"]) in corroborated_s1_s2:
                continue
            c12 = get_c12(s1, s2)
            if c12["SourceNameMatches"] is True and not c12["HasMismatch"]:
                add_bundle(s1, s2, None)

    # Pass 3: ensure every detected Stage 2 ZIP remains selectable (including uncorroborated
    # or mismatched candidates when no corroborated bundle covers it).
    for s2 in stage2s:
        if s2["Path"] in covered_s2:
            continue
        added = False
        if stage3s:
            for s1 in stage1s:
                if get_c12(s1, s2)["HasMismatch"]:
                    continue
                for s3 in stage3s:
                    if not get_c23(s2, s3)["HasMismatch"]:
                        added |= add_bundle(s1, s2, s3)
        if not added:
            for s1 in stage1s:
                if not get_c12(s1, s2)["HasMismatch"]:
                    added |= add_bundle(s1, s2, None)
        if not added:
            for s1 in stage1s:
                if stage3s:
                    for s3 in stage3s:
                        added |= add_bundle(s1, s2, s3)
                else:
                    added |= add_bundle(s1, s2, None)

    # Pass 4: ensure every detected Stage 3 ZIP remains selectable when Stage 2 exists.
    if stage2s:
        for s3 in stage3s:
            if s3["Path"] in covered_s3:
                continue
            added = False
            for s1 in stage1s:
                for s2 in stage2s:
                    if not get_c12(s1, s2)["HasMismatch"] and not get_c23(s2, s3)["HasMismatch"]:
                        added |= add_bundle(s1, s2, s3)
            if not added:
                for s1 in stage1s:
                    for s2 in stage2s:
                        if not get_c12(s1, s2)["HasMismatch"]:
                            added |= add_bundle(s1, s2, s3)
            if not added:
                for s1 in stage1s:
                    for s2 in stage2s:
                        added |= add_bundle(s1, s2, s3)

    # Pass 5: ensure every detected Stage 1 ZIP remains selectable.
    for s1 in stage1s:
        if s1["Path"] not in covered_s1:
            add_bundle(s1, None, None)

    bundles.sort(
        key=lambda b: (
            _CORRELATION_ORDER.get(b["CorrelationLevel"], 9),
            _SCOPE_ORDER.get(b["Scope"], 9),
            b["Stage1"],
            b["Stage2"] or "",
            b["Stage3"] or "",
        )
    )
    truncated = len(bundles) > MAX_CANDIDATE_BUNDLES
    if truncated:
        bundles = bundles[:MAX_CANDIDATE_BUNDLES]
    return bundles, truncated


def discover_task_directory(directory: str | Path) -> dict:
    """Scan a plain directory for Stage 1/2/3 task ZIPs and correlate candidates (read-only)."""
    target = _validate_plain_directory(directory)
    stage1s: list[dict] = []
    stage2s: list[dict] = []
    stage3s: list[dict] = []
    ambiguous: list[dict] = []
    unknown: list[dict] = []
    invalid: list[dict] = []
    skipped: list[dict] = []
    scan_truncated = False
    zip_count = 0

    with os.scandir(target) as it:
        entries = []
        for entry in it:
            if len(entries) >= MAX_SCAN_ENTRIES:
                scan_truncated = True
                break
            entries.append(entry)
    entries.sort(key=lambda e: e.name)

    for entry in entries:
        entry_path = Path(entry.path)
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError as exc:
            skipped.append({"Name": entry.name, "Kind": "STAT_FAILED", "Detail": str(exc)})
            continue
        if _is_reparse_or_link(info):
            skipped.append({"Name": entry.name, "Kind": "SYMLINK_OR_REPARSE_SKIPPED"})
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        if entry_path.suffix.lower() != ".zip":
            continue
        if zip_count >= MAX_SCAN_ZIPS:
            scan_truncated = True
            skipped.append({"Name": entry.name, "Kind": "ZIP_SCAN_LIMIT_EXCEEDED"})
            continue
        zip_count += 1
        item = classify_zip_file(entry_path)
        role = item["Role"]
        if role == "Stage1":
            stage1s.append(item)
        elif role == "Stage2":
            stage2s.append(item)
        elif role == "Stage3":
            stage3s.append(item)
        elif role == "AMBIGUOUS":
            ambiguous.append(item)
        elif role == "UNKNOWN":
            unknown.append(item)
        else:
            invalid.append(item)

    bundles, bundles_truncated = _build_candidate_bundles(stage1s, stage2s, stage3s)
    recommended = None

    if not stage1s and not stage2s and not stage3s:
        status = "AMBIGUOUS_CANDIDATES" if (ambiguous or scan_truncated) else "NO_TASK_ZIPS_FOUND"
    elif not stage1s:
        status = "AMBIGUOUS_CANDIDATES" if (ambiguous or scan_truncated) else "STAGE1_MISSING"
    elif ambiguous or scan_truncated:
        status = "AMBIGUOUS_CANDIDATES"
    elif len(stage1s) == 1 and len(stage2s) == 1 and len(stage3s) == 1:
        if bundles[0]["CorrelationLevel"] == "MISMATCH_WARNING":
            status = "MISMATCH_REVIEW_REQUIRED"
        else:
            status = "UNIQUE_TRIPLE"
            recommended = bundles[0]
    elif len(stage1s) == 1 and len(stage2s) == 1 and not stage3s:
        if bundles[0]["CorrelationLevel"] == "MISMATCH_WARNING":
            status = "MISMATCH_REVIEW_REQUIRED"
        else:
            status = "UNIQUE_STAGE1_AND_STAGE2"
            recommended = bundles[0]
    elif len(stage1s) == 1 and not stage2s and not stage3s:
        status = "UNIQUE_STAGE1_ONLY"
        recommended = bundles[0]
    else:
        status = "MULTIPLE_CANDIDATES"

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_TASK_DIRECTORY_DISCOVERY",
        "Directory": str(target),
        "Status": status,
        "RecommendedBundle": recommended,
        "CandidateBundles": bundles,
        "CandidateBundlesTruncated": bundles_truncated,
        "Stage1": [item["Path"] for item in stage1s],
        "Stage2": [item["Path"] for item in stage2s],
        "Stage3": [item["Path"] for item in stage3s],
        "Ambiguous": ambiguous,
        "Unknown": unknown,
        "Invalid": invalid,
        "SkippedEntries": skipped,
        "ScanTruncated": scan_truncated,
        "ScannedZipCount": zip_count,
        "SameTaskVerified": False,
        "PayloadIntegrityVerified": False,
        "Approved": False,
        "FilesModified": False,
        "LockFileCreated": False,
    }


def _is_excluded_catalog_name(name: str) -> bool:
    return "#t#[" in name.casefold() or bool(_DATE_DIR_RE.fullmatch(name))


def list_archive_domains_and_topics(archive_root: str | Path = DEFAULT_ARCHIVE_ROOT) -> dict:
    """List existing plain domain and topic subdirectories without creating or modifying files."""
    raw_root = Path(archive_root)
    if not raw_root.exists():
        return {
            "ArchiveRoot": str(raw_root.absolute()) if ".." not in raw_root.parts else str(raw_root),
            "Domains": [],
            "TopicsByDomain": {},
            "Truncated": False,
            "Error": f"archive root does not exist: {raw_root}",
            "FilesModified": False,
        }
    try:
        root = _validate_plain_directory(raw_root)
    except TaskDiscoveryError as exc:
        return {
            "ArchiveRoot": str(raw_root),
            "Domains": [],
            "TopicsByDomain": {},
            "Truncated": False,
            "Error": str(exc),
            "FilesModified": False,
        }

    truncated = False
    domains: list[str] = []
    topics_by_domain: dict[str, list[str]] = {}

    try:
        with os.scandir(root) as it:
            domain_entries = []
            for entry in it:
                if len(domain_entries) >= MAX_ARCHIVE_DIR_ENTRIES:
                    truncated = True
                    break
                domain_entries.append(entry)
    except OSError as exc:
        return {
            "ArchiveRoot": str(root),
            "Domains": [],
            "TopicsByDomain": {},
            "Truncated": False,
            "Error": str(exc),
            "FilesModified": False,
        }

    domain_entries.sort(key=lambda e: e.name)
    for entry in domain_entries:
        if _is_excluded_catalog_name(entry.name):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if _is_reparse_or_link(info) or not stat.S_ISDIR(info.st_mode):
            continue
        domains.append(entry.name)
        topics: list[str] = []
        try:
            with os.scandir(entry.path) as sub_it:
                sub_entries = []
                for sub_entry in sub_it:
                    if len(sub_entries) >= MAX_ARCHIVE_DIR_ENTRIES:
                        truncated = True
                        break
                    sub_entries.append(sub_entry)
        except OSError:
            topics_by_domain[entry.name] = []
            continue
        sub_entries.sort(key=lambda e: e.name)
        for sub_entry in sub_entries:
            if _is_excluded_catalog_name(sub_entry.name):
                continue
            try:
                sub_info = sub_entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if _is_reparse_or_link(sub_info) or not stat.S_ISDIR(sub_info.st_mode):
                continue
            topics.append(sub_entry.name)
        topics_by_domain[entry.name] = topics

    return {
        "ArchiveRoot": str(root),
        "Domains": domains,
        "TopicsByDomain": topics_by_domain,
        "Truncated": truncated,
        "Error": None,
        "FilesModified": False,
    }


def _scope_label(scope: str) -> str:
    return {
        "FULL_THREE_STAGE": "完整三階段",
        "STAGE1_AND_STAGE2": "第 1＋2 階段（第 3 階段待補）",
        "STAGE1_ONLY": "僅第 1 階段",
    }.get(scope, scope)


def _correlation_label(level: str) -> str:
    return {
        "CORROBORATED": "既有紀錄吻合（仍須人工確認）",
        "PARTIAL_CORROBORATION": "部分紀錄吻合（仍須人工確認）",
        "SOLE_UNCORROBORATED": "單一候選（缺少跨檔配對佐證）",
        "MISMATCH_WARNING": "⚠ 偵測到配對差異警告",
    }.get(level, level)


def format_discovery_text(report: dict) -> str:
    """Render a Traditional Chinese summary of a read-only task directory discovery report."""
    status_labels = {
        "UNIQUE_TRIPLE": "找到唯一完整三階段組合",
        "UNIQUE_STAGE1_AND_STAGE2": "找到唯一第 1＋2 階段組合（第 3 階段待補）",
        "UNIQUE_STAGE1_ONLY": "找到唯一第 1 階段候選（第 2／3 階段待補）",
        "MULTIPLE_CANDIDATES": "找到多組候選 ZIP，請人工選擇欲載入的組合",
        "MISMATCH_REVIEW_REQUIRED": "⚠ 偵測到來源檔名、紀錄雜湊或時間戳記不一致，已停用自動填入",
        "AMBIGUOUS_CANDIDATES": "⚠ 偵測到歧義 ZIP 或掃描超出上限，請人工選取",
        "STAGE1_MISSING": "未找到第 1 階段 ZIP（需含 新增邊.csv）",
        "NO_TASK_ZIPS_FOUND": "未在資料夾中找到符合三階段格式的 ZIP 檔案",
    }
    status = report.get("Status", "UNKNOWN")
    lines = [
        "【資料夾自動偵測 ZIP 結果（唯讀）】",
        f"掃描資料夾：{report.get('Directory', '')}",
        f"偵測狀態：{status_labels.get(status, status)}",
        (
            f"分類統計：第 1 階段 {len(report.get('Stage1', []))} 檔、"
            f"第 2 階段 {len(report.get('Stage2', []))} 檔、"
            f"第 3 階段 {len(report.get('Stage3', []))} 檔"
        ),
    ]
    rec = report.get("RecommendedBundle")
    if rec:
        lines.extend([
            "",
            f"【建議載入組合】{_scope_label(rec['Scope'])} — {_correlation_label(rec['CorrelationLevel'])}",
            f"  1. {rec['Stage1']}",
            f"  2. {rec['Stage2'] or '（未提供）'}",
            f"  3. {rec['Stage3'] or '（未提供）'}",
        ])
        if rec.get("Signals"):
            lines.append("  配對佐證：" + "；".join(rec["Signals"]))
        if rec.get("Warnings"):
            lines.append("  提醒：" + "；".join(rec["Warnings"]))
    elif report.get("CandidateBundles"):
        lines.append("")
        lines.append(f"【候選組合（共 {len(report['CandidateBundles'])} 組）】")
        for idx, bundle in enumerate(report["CandidateBundles"], 1):
            lines.append(
                f"{idx}. [{_scope_label(bundle['Scope'])}] {_correlation_label(bundle['CorrelationLevel'])}"
            )
            lines.append(f"   1. {bundle['Stage1']}")
            lines.append(f"   2. {bundle['Stage2'] or '（未提供）'}")
            lines.append(f"   3. {bundle['Stage3'] or '（未提供）'}")
            if bundle.get("Signals"):
                lines.append("   佐證：" + "；".join(bundle["Signals"]))
            if bundle.get("Warnings"):
                lines.append("   警告：" + "；".join(bundle["Warnings"]))

    for heading, key in (
        ("歧義 ZIP", "Ambiguous"),
        ("無法辨識的 ZIP", "Unknown"),
        ("損毀或不安全的 ZIP", "Invalid"),
        ("已略過項目", "SkippedEntries"),
    ):
        items = report.get(key, [])
        if items:
            lines.append("")
            lines.append(f"【{heading}（{len(items)}）】")
            for item in items:
                detail = item.get("Reason") or item.get("Error") or item.get("Detail") or item.get("Kind") or ""
                name = item.get("Name", "")
                lines.append(f"- {name}" + (f"：{detail}" if detail else ""))

    if report.get("CandidateBundlesTruncated"):
        lines.append("")
        lines.append(f"⚠ 候選組合已達上限（{MAX_CANDIDATE_BUNDLES} 組），其餘組合未列出。")

    if report.get("ScanTruncated"):
        lines.append("")
        lines.append("⚠ 掃描已達上限（512 個項目或 64 個 ZIP），部分檔案未納入掃描。")

    lines.append("")
    lines.append("尚未驗證完整 payload 或任務身分，未修改任何檔案；請於載入後點選「執行唯讀審核預覽」。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only task directory ZIP discovery")
    parser.add_argument("--dir", required=True, dest="directory", help="Directory to scan for task ZIPs")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    args = parser.parse_args(argv)
    try:
        report = discover_task_directory(args.directory)
    except TaskDiscoveryError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_discovery_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
