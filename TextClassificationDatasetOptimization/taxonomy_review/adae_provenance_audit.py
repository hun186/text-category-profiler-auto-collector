"""Advisory ADAE Stage 1/2 byte lineage audit; never authorizes publication."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import zipfile
import zlib

from taxonomy_review.task_zip_plan import (
    ImportPlanError, MAX_MEMBER_BYTES, MAX_TOTAL_BYTES, MAX_ENTRIES,
    _archive_hash, _inventory_open, _label, _member_chunks, _parts,
)

MAX_RECORD_BYTES = 16_000_000
SHA = re.compile(r"[0-9a-f]{64}")
RECORD = "抓取結果.csv"
ADAE_FIELDS = ("正文取得方式", "重用來源元素據檔", "重用來源SHA256",
               "正文來源AI", "正文SHA256", "正文決策")
REQUIRED = ("狀態", "原文連結", "類別", "輸出檔", *ADAE_FIELDS)


def _snapshot(path, *, stage):
    """Use existing bounded raw ZIP verification; retain only hashes and one report."""
    hashes, reports = {}, {}
    with Path(path).open("rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ImportPlanError("regular ZIP required")
        digest = _archive_hash(handle)
        with zipfile.ZipFile(handle) as archive:
            _inventory_open(archive)
            ordered = sorted(archive.infolist(), key=lambda info: info.header_offset)
            offsets = [info.header_offset for info in ordered] + [archive.start_dir]
            if any(a >= b for a, b in zip(offsets, offsets[1:])):
                raise ImportPlanError("overlapping ZIP member offsets")
            total = 0
            for info, boundary in zip(ordered, offsets[1:]):
                parts = _parts(info)
                name = "/".join(parts)
                if info.is_dir() and info.file_size:
                    raise ImportPlanError("nonempty directory member")
                article = not info.is_dir() and parts[-1].lower().endswith(".txt")
                wanted = article and (stage == 1 or _label(parts) is not None)
                is_report = (stage == 2 and not info.is_dir() and
                             parts[-1] == RECORD and _label(parts) is None)
                if is_report and (reports or info.file_size > MAX_RECORD_BYTES):
                    raise ImportPlanError("ambiguous or oversized ADAE result report")
                capture = bytearray() if is_report else None
                h = hashlib.sha256() if wanted else None
                size = crc = 0
                for chunk in _member_chunks(handle, info, boundary):
                    size += len(chunk)
                    total += len(chunk)
                    crc = zlib.crc32(chunk, crc)
                    if size > info.file_size or size > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                        raise ImportPlanError("actual uncompressed size exceeds budget")
                    if h is not None:
                        h.update(chunk)
                    if capture is not None:
                        capture.extend(chunk)
                if size != info.file_size or crc != info.CRC:
                    raise ImportPlanError("ZIP member size or CRC mismatch")
                if h is not None:
                    hashes[name] = h.hexdigest()
                if capture is not None:
                    reports[name] = bytes(capture)
        if _archive_hash(handle) != digest:
            raise ImportPlanError("ZIP changed during verification")
    return digest, hashes, reports


def _relative(value):
    """Windows CSV paths may contain backslashes; never resolve against a filesystem."""
    value = value.replace("\\", "/")
    parts = value.split("/")
    if not value or any(not p or p in (".", "..") or ":" in p or "\x00" in p
                        for p in parts):
        return None
    return "/".join(parts)


def audit_records(source_hashes, body_hashes, reports):
    """Audit exact reported bytes and coverage, not semantic derivation or AI identity."""
    base = {"FilesModified": False, "Approved": False, "IdentityVerified": False,
            "BodyDerivationVerified": False, "Scope": "REPORTED_MEMBER_BYTE_HASHES"}
    if not reports:
        return {**base, "Status": "UNAVAILABLE", "Issues": [], "Reason": "MISSING_RESULT_REPORT"}
    if len(reports) != 1:
        raise ImportPlanError("ambiguous ADAE result report")
    report_path, raw = next(iter(reports.items()))
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    if not set(header) & set(ADAE_FIELDS):
        return {**base, "Status": "UNAVAILABLE", "Issues": [], "Reason": "LEGACY_NO_ADAE_FIELDS"}
    if len(set(header)) != len(header) or not set(REQUIRED) <= set(header):
        raise ImportPlanError("incomplete or duplicate ADAE CSV fields")
    prefix = report_path.rpartition("/")[0]
    issues, seen, reused, crawler, skipped, urls = [], set(), set(), set(), set(), set()
    counts = {"Stage1Reuse": 0, "Stage2Crawler": 0, "NotFetched": 0}
    for i, row in enumerate(reader, 1):
        if i > MAX_ENTRIES or None in row or any(v is None for v in row.values()):
            raise ImportPlanError("malformed or oversized ADAE CSV")
        def issue(kind):
            issues.append({"Kind": kind, "Row": i})
        method, status, url = row["正文取得方式"], row["狀態"], row["原文連結"]
        if method not in counts or status not in ("成功", "失敗") or not url:
            issue("INVALID_METHOD_STATUS_OR_URL")
            continue
        counts[method] += 1
        urls.add(url)
        if method == "Stage1Reuse":
            reused.add(url)
            source = _relative(row["重用來源元素據檔"])
            sha = row["重用來源SHA256"]
            if status != "成功" or row["正文決策"] != "STAGE1_REUSE":
                issue("INVALID_REUSE_DECISION")
            if source is None or not SHA.fullmatch(sha) or source_hashes.get(source) != sha:
                issue("SOURCE_MEMBER_HASH_MISMATCH")
        else:
            (crawler if method == "Stage2Crawler" else skipped).add(url)
            if any(row[k] for k in ("重用來源元素據檔", "重用來源SHA256", "正文來源AI")):
                issue("UNEXPECTED_REUSE_METADATA")
            if method == "NotFetched" and status != "失敗":
                issue("INVALID_NOT_FETCHED_STATUS")
        if status == "成功":
            rel = _relative(row["輸出檔"])
            path = "/".join(filter(None, (prefix, rel))) if rel is not None else None
            sha = row["正文SHA256"]
            if not path or not SHA.fullmatch(sha) or body_hashes.get(path) != sha:
                issue("OUTPUT_BODY_HASH_MISMATCH")
            if path:
                if path in seen:
                    issue("DUPLICATE_OUTPUT_ROW")
                seen.add(path)
                parts = tuple(path.split("/"))
                if _label(parts) != row["類別"]:
                    issue("OUTPUT_LABEL_MISMATCH")
        elif row["輸出檔"] or row["正文SHA256"]:
            issue("FAILED_ROW_HAS_OUTPUT")
    for path in sorted(set(body_hashes) - seen):
        issues.append({"Kind": "UNACCOUNTED_BODY", "Path": path})
    if (reused & crawler) or (reused & skipped) or (crawler & skipped):
        issues.append({"Kind": "CONFLICTING_URL_METHODS"})
    return {**base, "Status": "MISMATCH_REVIEW_REQUIRED" if issues else "BYTE_HASHES_MATCH",
            "Issues": issues, "ReportedRowsByMethod": counts,
            "ReportedUniqueUrls": len(urls), "ReportedReusedUrls": len(reused),
            "ReportedCrawlerUrls": len(crawler), "ReportedNotFetchedUrls": len(skipped),
            "OutputBodyFiles": len(body_hashes), "ReportPath": report_path}


def audit_stage2(stage1, stage2):
    p1, p2 = (Path(p).resolve(strict=True) for p in (stage1, stage2))
    if p1 == p2 or not p1.is_file() or not p2.is_file():
        raise ImportPlanError("two distinct regular ZIP inputs required")
    try:
        first, sources, _ = _snapshot(p1, stage=1)
        second, bodies, records = _snapshot(p2, stage=2)
        result = audit_records(sources, bodies, records)
    except (zipfile.BadZipFile, RuntimeError, EOFError, UnicodeError, zlib.error,
            struct.error, csv.Error, NotImplementedError) as exc:
        raise ImportPlanError(f"ADAE evidence verification failed: {exc}") from exc
    return {**result, "Stage1ArchiveSha256": first, "Stage2ArchiveSha256": second}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage1", type=Path, required=True)
    parser.add_argument("--stage2", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = audit_stage2(args.stage1, args.stage2)
    except (OSError, ImportPlanError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 1 if result["Issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
