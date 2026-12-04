"""Read-only cleaning-log coverage checks; no archive extraction or approval.

The caller must supply payload-verified log bytes and the actual labelled TXT
member paths from the same verified Stage2/3 archives. This module does not
establish provenance, semantic correctness, or input integrity itself.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import hashlib
import io
import re

MAX_LOG_BYTES = 16_000_000
MAX_ROWS = 40_000
MAX_MEMBERS = 20_000
REQUIRED = ("原始類別目錄", "原始檔名", "處理動作", "輸出類別目錄",
            "輸出檔名", "是否切割", "切割片段編號", "是否移動類別")
LABEL = re.compile(r"#T#\[[^\[\]/\\]+\]")
KEEP = {"保留並清理", "保留原文", "移動類別"}
EXCLUDE = {"排除－重複文本", "排除－抓取失敗", "排除－不符任何類別"}
SPLIT = "切割並轉存"
SPLIT_SEGMENT = re.compile(r"(P?)([1-9][0-9]{0,5})")


class CleaningRecordError(ValueError):
    pass


def _key(category, filename):
    if (not LABEL.fullmatch(category) or not filename.lower().endswith(".txt")
            or any(c in filename for c in ("/", "\\", "\x00"))
            or filename in (".", "..") or not filename[:-4].strip()):
        raise CleaningRecordError("invalid labelled TXT reference")
    return category + "/" + filename


def _inventory(paths):
    keys = Counter()
    for i, path in enumerate(paths):
        if i >= MAX_MEMBERS:
            raise CleaningRecordError("too many article members")
        if not isinstance(path, str):
            raise CleaningRecordError("member path must be a string")
        parts = path.split("/")
        # Archive inventory already checks unsafe paths. Recheck the
        # unambiguous label/file identity, allowing an enclosing ZIP folder.
        if (any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts)
                or len(parts) < 2):
            raise CleaningRecordError("invalid article member path")
        labels = [p for p in parts[:-1] if LABEL.fullmatch(p)]
        if len(labels) != 1 or not LABEL.fullmatch(parts[-2]):
            raise CleaningRecordError("expected one immediate labelled article directory")
        keys[_key(labels[0], parts[-1])] += 1
    return keys


def _rows(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_LOG_BYTES:
        raise CleaningRecordError("invalid or oversized cleaning CSV")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if (len(header) != len(set(header)) or not set(REQUIRED) <= set(header)
                or any(not x or "\x00" in x for x in header)):
            raise CleaningRecordError("missing or duplicate cleaning CSV columns")
        for index, row in enumerate(reader, 1):
            if index > MAX_ROWS:
                raise CleaningRecordError("too many cleaning rows")
            if len(row) != len(header) or any("\x00" in value for value in row):
                raise CleaningRecordError(f"malformed cleaning CSV row {index}")
            yield index, dict(zip(header, row))
    except (UnicodeError, csv.Error) as exc:
        raise CleaningRecordError("invalid cleaning CSV encoding or syntax") from exc


def assess_cleaning_coverage(log_bytes, raw_member_paths, cleaned_member_paths):
    """Compare exact category+filename identities, not text semantics.

    A split can legitimately repeat an original; each cleaned output must
    have a single record. Exclusion consumes an original without an output.
    Unknown actions/ambiguous records are diagnostics, never guessed.
    """
    raw, cleaned = _inventory(raw_member_paths), _inventory(cleaned_member_paths)
    issues = []
    inputs, outputs = defaultdict(list), defaultdict(list)
    actions = Counter()
    row_count = 0

    def issue(kind, **data):
        issues.append({"Kind": kind, **data})

    for name, inventory in (("RAW", raw), ("CLEANED", cleaned)):
        for path, count in sorted(inventory.items()):
            if count > 1:
                issue("AMBIGUOUS_ARTICLE_IDENTITY", Stage=name, Path=path, Count=count)
    for index, row in _rows(log_bytes):
        row_count += 1
        action = row["處理動作"]
        actions[action] += 1
        original = _key(row["原始類別目錄"], row["原始檔名"])
        category, filename = row["輸出類別目錄"], row["輸出檔名"]
        if bool(category) != bool(filename):
            issue("PARTIAL_OUTPUT_REFERENCE", Row=index)
        output = _key(category, filename) if category and filename else None
        inputs[original].append((index, action, row["切割片段編號"]))
        if output:
            outputs[output].append(index)
        split = row["是否切割"]
        moved = row["是否移動類別"]
        segment = row["切割片段編號"]
        if action not in KEEP | EXCLUDE | {SPLIT}:
            issue("UNKNOWN_CLEANING_ACTION", Row=index, Action=action)
        elif action in EXCLUDE:
            if category or filename:
                issue("EXCLUDED_ROW_HAS_OUTPUT", Row=index)
        elif not output:
            issue("RETAINED_ROW_MISSING_OUTPUT", Row=index)
        if action == SPLIT:
            if split != "是" or not SPLIT_SEGMENT.fullmatch(segment):
                issue("INVALID_SPLIT_SEGMENT", Row=index)
        elif split != "否" or segment:
            issue("UNEXPECTED_SPLIT_FIELDS", Row=index)
        if output:
            expected = "是" if category != row["原始類別目錄"] else "否"
            if moved != expected or (action == "移動類別" and expected != "是"):
                issue("MOVE_FLAG_MISMATCH", Row=index)
        elif moved != "否":
            issue("MOVE_FLAG_MISMATCH", Row=index)

    for original, records in sorted(inputs.items()):
        if any(action == SPLIT for _, action, _ in records):
            segments = [SPLIT_SEGMENT.fullmatch(segment) for _, _, segment in records]
            # Accept the two observed conventions (1/2 or P1/P2), but not
            # mixed styles, malformed indices, duplicates or missing segments.
            if (len(records) < 2 or any(action != SPLIT for _, action, _ in records)
                    or any(segment is None for segment in segments)
                    or len({segment.group(1) for segment in segments}) != 1
                    or {segment.group(2) for segment in segments}
                    != {str(n) for n in range(1, len(records)+1)}):
                issue("AMBIGUOUS_SPLIT_GROUP", Path=original)
        elif len(records) != 1:
            issue("DUPLICATE_ORIGINAL_RECORD", Path=original)
    for output, indices in sorted(outputs.items()):
        if len(indices) > 1:
            issue("DUPLICATE_OUTPUT_RECORD", Path=output, Rows=indices)

    comparisons = (
        ("RAW_ARTICLE_WITHOUT_RECORD", set(raw) - inputs.keys()),
        ("RECORD_ORIGINAL_NOT_IN_RAW", inputs.keys() - set(raw)),
        ("CLEANED_ARTICLE_WITHOUT_RECORD", set(cleaned) - outputs.keys()),
        ("RECORD_OUTPUT_NOT_IN_CLEANED", outputs.keys() - set(cleaned)),
    )
    for kind, paths in comparisons:
        for path in sorted(paths):
            issue(kind, Path=path)
    if not row_count:
        issue("EMPTY_CLEANING_RECORD")
    return {
        "Status": "COVERAGE_REVIEW_REQUIRED" if issues else "COVERAGE_CONSISTENT",
        "LogSha256": hashlib.sha256(log_bytes).hexdigest(),
        "RecordRows": row_count, "RawArticles": sum(raw.values()),
        "CleanedArticles": sum(cleaned.values()),
        "DistinctRecordedOriginals": len(inputs), "DistinctRecordedOutputs": len(outputs),
        "ActionCounts": dict(sorted(actions.items())), "Issues": issues,
        "Scope": "EXACT_CATEGORY_FILENAME_COVERAGE_ONLY",
        "SameTaskVerified": False, "Approved": False, "FilesModified": False,
    }
