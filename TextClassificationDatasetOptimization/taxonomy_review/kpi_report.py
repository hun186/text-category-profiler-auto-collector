"""Read-only KPI history scanner, append-only durable KPI ledger, and report exporters.

Provides two complementary, strictly separated capabilities requested for management
KPI reporting:

Part A (Strictly Read-Only Scanner & Reporter):
- `build_kpi_report`: Scans `ChatGPT提供/` (supporting arbitrary nested sub-domains
  such as `<domain>/<sub-domain>/<topic>/<YYYYMMDD>/`) plus `2-1.TopicTree_old.csv`
  and `2-2.ClassTable_old.csv` without modifying any file.
- Counts Stage 1 candidate CSV additions (`新增邊.csv`, `ClassTable_新增條目.csv`) and
  Stage 3 cleaned labelled articles (`3.*/#T#[label]/*.txt`), strictly excluding
  Stage 1 link subtrees (`文本元素據連結檔案`) and Stage 2 unextracted raw ZIPs.
- Aggregates per-task detail rows, monthly stats with cumulative totals, domain
  breakdowns with article shares, baseline totals, and transparent undated legacy
  folders (never fabricating dates).
- Exports Traditional Chinese Markdown (`render_kpi_markdown`) and Windows-Excel-ready
  UTF-8-SIG CSV (`render_kpi_csv`) with CSV formula-injection neutralization.

Part B (Append-Only Durable KPI Ledger):
- `append_kpi_ledger_entry` / `read_kpi_ledger`: Maintains a canonical, SHA-256
  checksummed, monotonic-sequence JSON ledger (`atei-kpi-history.json`) strictly inside
  an isolated directory outside all `training_scan_roots`, `archive_root`, and
  `REPO_ROOT`.
- `build_kpi_report(..., ledger_path=...)` merges ledger records with historical
  archive scans by normalized `(domain, topic, task_date)` without double counting.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import date
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_delta_plan as delta_plan
from taxonomy_review import paired_writer_lock as writer_lock
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _date
from taxonomy_review.class_table_metadata import (
    DEFAULT_CSV, DEFAULT_TREE, HEADERS, MetadataError,
)
from taxonomy_review.taxonomy_topology_view import (
    configure_readonly_copyable_text, get_dpi_scale, scaled_px,
)

LEDGER_FILENAME = "atei-kpi-history.json"
LEDGER_LOCK_FILENAME = ".atei-kpi-ledger.lock"
DEFAULT_LEDGER_LOCK_TIMEOUT = 10.0
MAX_SCAN_ENTRIES = 200_000
MAX_LEDGER_BYTES = 2_000_000
MAX_LEDGER_ENTRIES = 10_000
LINK_CONTAINER = "文本元素據連結檔案"
DATE_DIR_RE = re.compile(r"^[0-9]{8}$")
LABEL_DIR_RE = re.compile(r"^#T#\[(.+)\]$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class KpiReportError(ValueError):
    pass


class KpiLedgerError(ValueError):
    pass


class KpiLedgerBusyError(TimeoutError):
    pass


def _canonical_bytes(payload):
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _sha256_payload(payload):
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _is_valid_date_name(name):
    if not DATE_DIR_RE.fullmatch(name):
        return False
    try:
        date(int(name[:4]), int(name[4:6]), int(name[6:8]))
    except ValueError:
        return False
    return True


def _normalize_month_from_tree_date(raw_date):
    text = str(raw_date or "").strip()
    if _is_valid_date_name(text):
        return f"{text[:4]}-{text[4:6]}"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        compact = text.replace("-", "")
        if _is_valid_date_name(compact):
            return text[:7]
    return None


def _lstat_kind(path):
    """Classify path via lstat without following symlinks or Windows reparse points."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
        return "LINK"
    if stat.S_ISDIR(info.st_mode):
        return "DIR"
    if stat.S_ISREG(info.st_mode):
        return "REG"
    return "OTHER"


def _consume_budget(budget):
    budget[0] += 1
    if budget[0] > MAX_SCAN_ENTRIES:
        raise KpiReportError(f"archive scan exceeded entry budget ({MAX_SCAN_ENTRIES})")


def _count_labelled_txt_under(root_dir, budget, warnings, *, initial_label=None):
    """Count regular .txt files inside plain #T#[label] subtrees (no symlinks)."""
    articles = 0
    labels = set()
    stack = [(root_dir, initial_label)]
    while stack:
        current, active_label = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError as exc:
            warnings.append(f"無法讀取目錄 {current}: {exc}")
            continue
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                kind = _lstat_kind(path)
            except OSError as exc:
                warnings.append(f"無法檢視路徑 {path}: {exc}")
                continue
            if kind == "LINK":
                warnings.append(f"略過符號連結或重解析點：{path}")
                continue
            if kind == "DIR":
                if entry.name.casefold() == LINK_CONTAINER.casefold():
                    continue
                match = LABEL_DIR_RE.fullmatch(entry.name)
                next_label = match.group(1) if match else active_label
                stack.append((path, next_label))
            elif kind == "REG":
                if active_label is not None and entry.name.lower().endswith(".txt"):
                    articles += 1
                    labels.add(active_label)
    return articles, sorted(labels)


def _find_stage1_csvs(task_dir, budget, warnings):
    """Find Stage 1 candidate CSVs inside a task folder, skipping links and Stage 3."""
    edge_files = []
    class_files = []
    stack = [task_dir]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError as exc:
            warnings.append(f"無法讀取任務目錄 {current}: {exc}")
            continue
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                kind = _lstat_kind(path)
            except OSError:
                continue
            if kind == "LINK":
                warnings.append(f"略過符號連結或重解析點：{path}")
                continue
            if kind == "DIR":
                if entry.name.casefold() == LINK_CONTAINER.casefold():
                    continue
                if LABEL_DIR_RE.fullmatch(entry.name):
                    continue
                if current == task_dir and entry.name.startswith("3."):
                    continue
                stack.append(path)
            elif kind == "REG":
                if entry.name == delta_plan.INPUT_NAMES["edges"]:
                    edge_files.append(path)
                elif entry.name == delta_plan.INPUT_NAMES["new_metadata"]:
                    class_files.append(path)
    edge_files.sort()
    class_files.sort()
    return edge_files, class_files


def _scan_task_directory(task_dir, archive_root, budget, warnings):
    rel = task_dir.relative_to(archive_root)
    domain = rel.parts[0]
    task_date = rel.parts[-1]
    month = f"{task_date[:4]}-{task_date[4:6]}"
    topic = "/".join(rel.parts[1:-1]) if len(rel.parts) >= 3 else domain

    edge_files, class_files = _find_stage1_csvs(task_dir, budget, warnings)
    added_edges = 0
    edge_child_labels = []
    edges_parsed = False
    if edge_files:
        if len(edge_files) > 1:
            warnings.append(f"任務 {rel.as_posix()} 發現多個 {delta_plan.INPUT_NAMES['edges']}，僅採用第一個。")
        try:
            _, _, rows = delta_plan._read_csv(edge_files[0], delta_plan.TREE_HEADERS)
            added_edges = len(rows)
            edge_child_labels = sorted({row[1].strip() for row in rows if row[1].strip()})
            edges_parsed = True
        except (OSError, MetadataError) as exc:
            warnings.append(f"無法解析 {edge_files[0]}: {exc}")

    class_labels = []
    class_parsed = False
    if class_files:
        if len(class_files) > 1:
            warnings.append(f"任務 {rel.as_posix()} 發現多個 {delta_plan.INPUT_NAMES['new_metadata']}，僅採用第一個。")
        try:
            _, _, rows = delta_plan._read_csv(class_files[0], HEADERS)
            class_labels = sorted({row[0].strip() for row in rows if row[0].strip()})
            class_parsed = True
        except (OSError, MetadataError) as exc:
            warnings.append(f"無法解析 {class_files[0]}: {exc}")

    if class_parsed:
        added_new_categories = len(class_labels)
        cat_source = "CLASS_TABLE_CSV"
    elif edges_parsed:
        added_new_categories = len(edge_child_labels)
        cat_source = "NEW_EDGES_CHILDREN"
    else:
        added_new_categories = 0
        cat_source = "NONE"

    has_stage2_zip = False
    cleaned_articles = 0
    covered_labels = set()
    try:
        children = sorted(os.scandir(task_dir), key=lambda e: e.name)
    except OSError as exc:
        warnings.append(f"無法讀取任務目錄 {task_dir}: {exc}")
        children = []

    for entry in children:
        _consume_budget(budget)
        path = Path(entry.path)
        try:
            kind = _lstat_kind(path)
        except OSError:
            continue
        if kind == "LINK":
            continue
        if kind == "REG" and entry.name.startswith("2.") and entry.name.lower().endswith(".zip"):
            has_stage2_zip = True
        elif kind == "DIR" and entry.name.startswith("3."):
            art_count, lbls = _count_labelled_txt_under(path, budget, warnings)
            cleaned_articles += art_count
            covered_labels.update(lbls)

    return {
        "TaskDate": task_date,
        "Month": month,
        "Domain": domain,
        "Topic": topic,
        "AddedEdges": added_edges,
        "AddedNewCategories": added_new_categories,
        "CategoryCountSource": cat_source,
        "CleanedArticles": cleaned_articles,
        "CoveredLabels": sorted(covered_labels),
        "CoveredLabelCount": len(covered_labels),
        "HasStage2Zip": has_stage2_zip,
        "Source": "ARCHIVE_SCAN",
        "TaskDirectory": rel.as_posix(),
    }


def _scan_archive_root(archive_root, warnings):
    root = Path(archive_root)
    if not os.path.lexists(root):
        warnings.append(f"歸檔根目錄不存在：{root}")
        return [], []
    if _lstat_kind(root) != "DIR":
        raise KpiReportError(f"archive_root must be a plain directory: {root}")

    budget = [0]
    tasks = []
    undated_legacy = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError as exc:
            warnings.append(f"無法讀取目錄 {current}: {exc}")
            continue
        plain_subdirs = []
        direct_label_dirs = []
        for entry in entries:
            _consume_budget(budget)
            path = Path(entry.path)
            try:
                kind = _lstat_kind(path)
            except OSError as exc:
                warnings.append(f"無法檢視路徑 {path}: {exc}")
                continue
            if kind == "LINK":
                warnings.append(f"略過符號連結或重解析點：{path}")
                continue
            if kind != "DIR":
                continue
            if entry.name.casefold() == LINK_CONTAINER.casefold():
                continue
            if LABEL_DIR_RE.fullmatch(entry.name):
                direct_label_dirs.append(path)
            else:
                plain_subdirs.append(path)

        if direct_label_dirs and current != root:
            rel = current.relative_to(root)
            art_count = 0
            lbl_set = set()
            for lbl_dir in direct_label_dirs:
                match = LABEL_DIR_RE.fullmatch(lbl_dir.name)
                if not match:
                    continue
                count, lbls = _count_labelled_txt_under(
                    lbl_dir, budget, warnings, initial_label=match.group(1)
                )
                art_count += count
                lbl_set.update(lbls)
            undated_legacy.append({
                "Domain": rel.parts[0],
                "Path": rel.as_posix(),
                "CleanedArticles": art_count,
                "CoveredLabels": sorted(lbl_set),
                "CoveredLabelCount": len(lbl_set),
            })

        for subdir in reversed(plain_subdirs):
            if _is_valid_date_name(subdir.name) and subdir != root:
                tasks.append(_scan_task_directory(subdir, root, budget, warnings))
            else:
                stack.append(subdir)

    tasks.sort(key=lambda item: (item["TaskDate"], item["Domain"], item["Topic"]))
    undated_legacy.sort(key=lambda item: item["Path"])
    return tasks, undated_legacy


def _read_baseline_metrics(base_tree, base_class, warnings):
    metrics = {
        "TotalBaselineTopicTreeEdges": 0,
        "TotalBaselineGraphNodes": 0,
        "TotalBaselineClassTableEntries": 0,
        "TopicTreeEdgesByMonth": {},
    }
    if base_tree is not None:
        tree_path = Path(base_tree)
        if os.path.lexists(tree_path) and _lstat_kind(tree_path) == "REG":
            try:
                _, _, rows = delta_plan._read_csv(tree_path, delta_plan.TREE_HEADERS)
                metrics["TotalBaselineTopicTreeEdges"] = len(rows)
                metrics["TotalBaselineGraphNodes"] = len(
                    {label for row in rows for label in row[:2] if label.strip()}
                )
                by_month = defaultdict(int)
                for row in rows:
                    month = _normalize_month_from_tree_date(row[2])
                    if month:
                        by_month[month] += 1
                metrics["TopicTreeEdgesByMonth"] = dict(sorted(by_month.items()))
            except (OSError, MetadataError) as exc:
                warnings.append(f"無法解析 TopicTree 基準表 {tree_path}: {exc}")
        else:
            warnings.append(f"找不到 TopicTree 基準表：{tree_path}")
    if base_class is not None:
        class_path = Path(base_class)
        if os.path.lexists(class_path) and _lstat_kind(class_path) == "REG":
            try:
                _, _, rows = delta_plan._read_csv(class_path, HEADERS)
                metrics["TotalBaselineClassTableEntries"] = len(rows)
            except (OSError, MetadataError) as exc:
                warnings.append(f"無法解析 ClassTable 基準表 {class_path}: {exc}")
        else:
            warnings.append(f"找不到 ClassTable 基準表：{class_path}")
    return metrics


def _validate_non_empty_label(value, field_name):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or CONTROL_RE.search(value)):
        raise KpiLedgerError(f"invalid {field_name}: {value!r}")
    return value


def _validate_non_neg_int(value, field_name):
    if type(value) is not int or value < 0:
        raise KpiLedgerError(f"{field_name} must be a non-negative integer")
    return value


def _validate_optional_sha256(value, field_name):
    if value is None:
        return None
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise KpiLedgerError(f"{field_name} must be a 64-char lowercase hex SHA-256 or None")
    return value


def _entry_core_fields(entry):
    return {
        "Domain": entry["Domain"],
        "Topic": entry["Topic"],
        "TaskDate": entry["TaskDate"],
        "Month": entry["Month"],
        "AddedEdges": entry["AddedEdges"],
        "AddedNewCategories": entry["AddedNewCategories"],
        "CleanedArticles": entry["CleanedArticles"],
        "CoveredLabels": entry["CoveredLabels"],
        "PairVersionId": entry["PairVersionId"],
        "TaskPreviewId": entry["TaskPreviewId"],
        "Notes": entry["Notes"],
    }


def _validate_ledger_entry(entry, expected_sequence):
    required = {
        "Sequence", "EntryId", "Domain", "Topic", "TaskDate", "Month",
        "AddedEdges", "AddedNewCategories", "CleanedArticles", "CoveredLabels",
        "PairVersionId", "TaskPreviewId", "Notes",
    }
    if not isinstance(entry, dict) or set(entry) != required:
        raise KpiLedgerError("invalid KPI ledger entry schema")
    if type(entry["Sequence"]) is not int or entry["Sequence"] != expected_sequence:
        raise KpiLedgerError("non-monotonic or invalid KPI ledger sequence")
    _validate_non_empty_label(entry["Domain"], "Domain")
    _validate_non_empty_label(entry["Topic"], "Topic")
    task_date = _date(entry["TaskDate"])
    if entry["Month"] != f"{task_date[:4]}-{task_date[4:6]}":
        raise KpiLedgerError("KPI ledger entry Month does not match TaskDate")
    _validate_non_neg_int(entry["AddedEdges"], "AddedEdges")
    _validate_non_neg_int(entry["AddedNewCategories"], "AddedNewCategories")
    _validate_non_neg_int(entry["CleanedArticles"], "CleanedArticles")
    labels = entry["CoveredLabels"]
    if (not isinstance(labels, list)
            or any(not isinstance(x, str) or not x.strip() or CONTROL_RE.search(x) for x in labels)
            or labels != sorted(set(labels))):
        raise KpiLedgerError("invalid CoveredLabels in KPI ledger entry")
    _validate_optional_sha256(entry["PairVersionId"], "PairVersionId")
    _validate_optional_sha256(entry["TaskPreviewId"], "TaskPreviewId")
    if not isinstance(entry["Notes"], str) or CONTROL_RE.search(entry["Notes"]):
        raise KpiLedgerError("invalid Notes in KPI ledger entry")
    expected_id = _sha256_payload({"Sequence": entry["Sequence"], **_entry_core_fields(entry)})
    if entry["EntryId"] != expected_id:
        raise KpiLedgerError("KPI ledger entry checksum mismatch")


def read_kpi_ledger(ledger_path):
    """Strictly read-only loader and integrity verifier for `atei-kpi-history.json`."""
    path = Path(ledger_path)
    if not os.path.lexists(path):
        raise KpiLedgerError(f"KPI ledger does not exist: {path}")
    if _lstat_kind(path) != "REG":
        raise KpiLedgerError(f"KPI ledger must be a regular file (not link/dir): {path}")
    with path.open("rb") as handle:
        raw = handle.read(MAX_LEDGER_BYTES + 1)
    if len(raw) > MAX_LEDGER_BYTES:
        raise KpiLedgerError("KPI ledger exceeds maximum byte budget")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KpiLedgerError(f"invalid KPI ledger JSON: {exc}") from exc
    if not isinstance(doc, dict) or set(doc) != {"LedgerId", "State"}:
        raise KpiLedgerError("invalid KPI ledger top-level schema")
    state = doc["State"]
    if (not isinstance(state, dict)
            or set(state) != {"SchemaVersion", "Entries"}
            or type(state["SchemaVersion"]) is not int
            or state["SchemaVersion"] != 1
            or not isinstance(state["Entries"], list)
            or len(state["Entries"]) > MAX_LEDGER_ENTRIES):
        raise KpiLedgerError("invalid KPI ledger State schema")
    if doc["LedgerId"] != _sha256_payload(state):
        raise KpiLedgerError("KPI ledger top-level checksum mismatch")
    seen_keys = set()
    for idx, entry in enumerate(state["Entries"], start=1):
        _validate_ledger_entry(entry, idx)
        key = (entry["Domain"].casefold(), entry["Topic"].casefold(), entry["TaskDate"])
        if key in seen_keys:
            raise KpiLedgerError("duplicate task key in KPI ledger")
        seen_keys.add(key)
    return doc


def _sync_directory(directory):
    flags = getattr(os, "O_RDONLY", 0) | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(directory, flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


@contextmanager
def _ledger_writer_lock(isolated_dir, timeout_seconds=DEFAULT_LEDGER_LOCK_TIMEOUT):
    if (isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not 0.0 <= float(timeout_seconds) <= writer_lock.MAX_WAIT_SECONDS):
        raise KpiLedgerError(
            f"lock_timeout_seconds must be between 0 and {writer_lock.MAX_WAIT_SECONDS}"
        )
    lock_path = isolated_dir / LEDGER_LOCK_FILENAME
    try:
        fd = writer_lock._open_lock(lock_path)
    except writer_lock.PairLockError as exc:
        raise KpiLedgerError(str(exc)) from exc
    locked = False
    try:
        deadline = time.monotonic() + float(timeout_seconds)
        while True:
            if writer_lock._try_lock(fd):
                locked = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise KpiLedgerBusyError(f"KPI ledger writer lock is busy: {lock_path}")
            time.sleep(min(writer_lock.POLL_SECONDS, remaining))
        try:
            writer_lock._check_identity(lock_path, fd)
        except writer_lock.PairLockError as exc:
            raise KpiLedgerError(str(exc)) from exc
        yield lock_path
    finally:
        try:
            if locked:
                writer_lock._unlock(fd)
        finally:
            os.close(fd)


def append_kpi_ledger_entry(
    ledger_dir,
    *,
    training_scan_roots,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    domain,
    topic,
    task_date,
    added_edges,
    added_new_categories,
    cleaned_articles,
    covered_labels=(),
    pair_version_id=None,
    task_preview_id=None,
    notes="",
    lock_timeout_seconds=DEFAULT_LEDGER_LOCK_TIMEOUT,
):
    """Append a checksum-verified task record to an isolated append-only KPI ledger.

    Rejects any `ledger_dir` overlapping declared `training_scan_roots`,
    `archive_root`, or `REPO_ROOT`. Serializes read-modify-replace under a
    cross-process exclusive lock (`.atei-kpi-ledger.lock`). Exact replay of an
    already recorded `(domain, topic, task_date)` is idempotent; conflicting
    metrics fail closed.
    """
    isolated_dir = staging._isolated_root(ledger_dir, training_scan_roots, archive_root)
    if not isolated_dir.exists() or _lstat_kind(isolated_dir) != "DIR":
        raise KpiLedgerError(f"isolated ledger directory must exist as a plain directory: {isolated_dir}")

    norm_domain = _validate_non_empty_label(domain, "domain")
    norm_topic = _validate_non_empty_label(topic, "topic")
    norm_date = _date(task_date)
    norm_month = f"{norm_date[:4]}-{norm_date[4:6]}"
    edges_n = _validate_non_neg_int(added_edges, "added_edges")
    cats_n = _validate_non_neg_int(added_new_categories, "added_new_categories")
    articles_n = _validate_non_neg_int(cleaned_articles, "cleaned_articles")
    if isinstance(covered_labels, (str, bytes)):
        raise KpiLedgerError("covered_labels must be a collection of label strings")
    norm_labels = sorted({
        _validate_non_empty_label(lbl, "covered_labels item")
        for lbl in covered_labels
    })
    pvid = _validate_optional_sha256(pair_version_id, "pair_version_id")
    tpid = _validate_optional_sha256(task_preview_id, "task_preview_id")
    if not isinstance(notes, str) or CONTROL_RE.search(notes):
        raise KpiLedgerError("notes must be a string without control characters")

    core = {
        "Domain": norm_domain,
        "Topic": norm_topic,
        "TaskDate": norm_date,
        "Month": norm_month,
        "AddedEdges": edges_n,
        "AddedNewCategories": cats_n,
        "CleanedArticles": articles_n,
        "CoveredLabels": norm_labels,
        "PairVersionId": pvid,
        "TaskPreviewId": tpid,
        "Notes": notes,
    }
    target_key = (norm_domain.casefold(), norm_topic.casefold(), norm_date)
    ledger_file = isolated_dir / LEDGER_FILENAME

    with _ledger_writer_lock(isolated_dir, timeout_seconds=lock_timeout_seconds):
        if os.path.lexists(ledger_file):
            doc = read_kpi_ledger(ledger_file)
            entries = list(doc["State"]["Entries"])
        else:
            entries = []

        for existing in entries:
            existing_key = (existing["Domain"].casefold(), existing["Topic"].casefold(), existing["TaskDate"])
            if existing_key == target_key:
                if _entry_core_fields(existing) == core:
                    return {
                        "Status": "KPI_LEDGER_IDEMPOTENT_REPLAY",
                        "LedgerPath": str(ledger_file),
                        "LedgerId": doc["LedgerId"],
                        "Entry": existing,
                        "Appended": False,
                        "IdempotentReplay": True,
                    }
                raise KpiLedgerError(
                    f"conflicting KPI ledger entry already exists for {(norm_domain, norm_topic, norm_date)}"
                )

        if len(entries) >= MAX_LEDGER_ENTRIES:
            raise KpiLedgerError("KPI ledger reached maximum entry limit")

        seq = len(entries) + 1
        new_entry = {
            "Sequence": seq,
            "EntryId": _sha256_payload({"Sequence": seq, **core}),
            **core,
        }
        entries.append(new_entry)
        new_state = {"SchemaVersion": 1, "Entries": entries}
        new_doc = {"LedgerId": _sha256_payload(new_state), "State": new_state}
        encoded = _canonical_bytes(new_doc)
        if len(encoded) > MAX_LEDGER_BYTES:
            raise KpiLedgerError("KPI ledger would exceed maximum byte budget")

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=isolated_dir, prefix=".atei-kpi-ledger-", suffix=".tmp", delete=False
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, ledger_file)
            tmp_path = None
            _sync_directory(isolated_dir)
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        return {
            "Status": "KPI_LEDGER_APPENDED",
            "LedgerPath": str(ledger_file),
            "LedgerId": new_doc["LedgerId"],
            "Entry": new_entry,
            "Appended": True,
            "IdempotentReplay": False,
        }


def _merge_tasks_with_ledger(scanned_tasks, ledger_doc, warnings):
    by_key = {}
    for task in scanned_tasks:
        key = (task["Domain"].casefold(), task["Topic"].casefold(), task["TaskDate"])
        if key in by_key:
            warnings.append(f"歸檔掃描發現大小寫重疊任務鍵：{task['TaskDirectory']}")
            continue
        by_key[key] = dict(task)

    if ledger_doc is not None:
        for entry in ledger_doc["State"]["Entries"]:
            key = (entry["Domain"].casefold(), entry["Topic"].casefold(), entry["TaskDate"])
            scanned = by_key.get(key)
            if scanned is not None:
                if scanned["CleanedArticles"] != entry["CleanedArticles"]:
                    warnings.append(
                        f"帳本與歸檔篇數差異（{entry['Domain']}/{entry['Topic']}/{entry['TaskDate']}）："
                        f"帳本 {entry['CleanedArticles']} 篇 vs 歸檔掃描 {scanned['CleanedArticles']} 篇（採帳本紀錄不重複計數）。"
                    )
                merged = {
                    "TaskDate": entry["TaskDate"],
                    "Month": entry["Month"],
                    "Domain": entry["Domain"],
                    "Topic": entry["Topic"],
                    "AddedEdges": entry["AddedEdges"],
                    "AddedNewCategories": entry["AddedNewCategories"],
                    "CategoryCountSource": "DURABLE_LEDGER",
                    "CleanedArticles": entry["CleanedArticles"],
                    "CoveredLabels": list(entry["CoveredLabels"]),
                    "CoveredLabelCount": len(entry["CoveredLabels"]),
                    "HasStage2Zip": scanned["HasStage2Zip"],
                    "Source": "LEDGER+ARCHIVE",
                    "TaskDirectory": scanned["TaskDirectory"],
                    "ArchiveCleanedArticles": scanned["CleanedArticles"],
                    "LedgerSequence": entry["Sequence"],
                    "PairVersionId": entry["PairVersionId"],
                    "TaskPreviewId": entry["TaskPreviewId"],
                    "Notes": entry["Notes"],
                }
                by_key[key] = merged
            else:
                by_key[key] = {
                    "TaskDate": entry["TaskDate"],
                    "Month": entry["Month"],
                    "Domain": entry["Domain"],
                    "Topic": entry["Topic"],
                    "AddedEdges": entry["AddedEdges"],
                    "AddedNewCategories": entry["AddedNewCategories"],
                    "CategoryCountSource": "DURABLE_LEDGER",
                    "CleanedArticles": entry["CleanedArticles"],
                    "CoveredLabels": list(entry["CoveredLabels"]),
                    "CoveredLabelCount": len(entry["CoveredLabels"]),
                    "HasStage2Zip": False,
                    "Source": "LEDGER",
                    "TaskDirectory": "",
                    "LedgerSequence": entry["Sequence"],
                    "PairVersionId": entry["PairVersionId"],
                    "TaskPreviewId": entry["TaskPreviewId"],
                    "Notes": entry["Notes"],
                }

    merged_tasks = sorted(
        by_key.values(),
        key=lambda item: (item["TaskDate"], item["Domain"], item["Topic"]),
    )
    cum_tasks = 0
    cum_edges = 0
    cum_cats = 0
    cum_articles = 0
    for task in merged_tasks:
        cum_tasks += 1
        cum_edges += task["AddedEdges"]
        cum_cats += task["AddedNewCategories"]
        cum_articles += task["CleanedArticles"]
        task["CumulativeTasks"] = cum_tasks
        task["CumulativeAddedEdges"] = cum_edges
        task["CumulativeAddedCategories"] = cum_cats
        task["CumulativeCleanedArticles"] = cum_articles
    return merged_tasks


def build_kpi_report(
    archive_root=DEFAULT_ARCHIVE_ROOT,
    *,
    base_tree=DEFAULT_TREE,
    base_class=DEFAULT_CSV,
    ledger_path=None,
):
    """Build a strictly read-only KPI report combining archive scan, baselines, and optional ledger."""
    warnings = []
    if archive_root is not None:
        scanned_tasks, undated_legacy = _scan_archive_root(archive_root, warnings)
    else:
        scanned_tasks, undated_legacy = [], []

    ledger_doc = None
    if ledger_path is not None:
        ledger_doc = read_kpi_ledger(ledger_path)

    tasks = _merge_tasks_with_ledger(scanned_tasks, ledger_doc, warnings)
    baseline = _read_baseline_metrics(base_tree, base_class, warnings)

    # Monthly stats with cumulative totals.
    month_buckets = defaultdict(lambda: {"TaskCount": 0, "AddedEdges": 0, "AddedNewCategories": 0, "CleanedArticles": 0})
    for task in tasks:
        bucket = month_buckets[task["Month"]]
        bucket["TaskCount"] += 1
        bucket["AddedEdges"] += task["AddedEdges"]
        bucket["AddedNewCategories"] += task["AddedNewCategories"]
        bucket["CleanedArticles"] += task["CleanedArticles"]

    by_month = []
    cum_t = cum_e = cum_c = cum_a = 0
    empty_month = {"TaskCount": 0, "AddedEdges": 0, "AddedNewCategories": 0, "CleanedArticles": 0}
    for month in sorted(set(month_buckets) | set(baseline["TopicTreeEdgesByMonth"])):
        b = month_buckets.get(month, empty_month)
        cum_t += b["TaskCount"]
        cum_e += b["AddedEdges"]
        cum_c += b["AddedNewCategories"]
        cum_a += b["CleanedArticles"]
        by_month.append({
            "Month": month,
            "TaskCount": b["TaskCount"],
            "AddedEdges": b["AddedEdges"],
            "AddedNewCategories": b["AddedNewCategories"],
            "CleanedArticles": b["CleanedArticles"],
            "CumulativeTasks": cum_t,
            "CumulativeAddedEdges": cum_e,
            "CumulativeAddedCategories": cum_c,
            "CumulativeCleanedArticles": cum_a,
            "BaselineTopicTreeEdgesInMonth": baseline["TopicTreeEdgesByMonth"].get(month, 0),
        })

    # Domain stats.
    domain_buckets = defaultdict(
        lambda: {"TaskCount": 0, "Topics": set(), "AddedEdges": 0, "AddedNewCategories": 0, "CleanedArticles": 0}
    )
    for task in tasks:
        bucket = domain_buckets[task["Domain"]]
        bucket["TaskCount"] += 1
        bucket["Topics"].add(task["Topic"])
        bucket["AddedEdges"] += task["AddedEdges"]
        bucket["AddedNewCategories"] += task["AddedNewCategories"]
        bucket["CleanedArticles"] += task["CleanedArticles"]

    total_articles = sum(t["CleanedArticles"] for t in tasks)
    by_domain = []
    for domain, b in domain_buckets.items():
        share = round((b["CleanedArticles"] / total_articles) * 100.0, 2) if total_articles else 0.0
        by_domain.append({
            "Domain": domain,
            "TaskCount": b["TaskCount"],
            "TopicCount": len(b["Topics"]),
            "AddedEdges": b["AddedEdges"],
            "AddedNewCategories": b["AddedNewCategories"],
            "CleanedArticles": b["CleanedArticles"],
            "ArticleSharePct": share,
        })
    by_domain.sort(key=lambda item: (-item["CleanedArticles"], -item["TaskCount"], item["Domain"]))

    totals = {
        "TotalTasks": len(tasks),
        "TotalDomains": len(by_domain),
        "TotalTopics": len({(t["Domain"], t["Topic"]) for t in tasks}),
        "TotalAddedEdges": sum(t["AddedEdges"] for t in tasks),
        "TotalAddedNewCategories": sum(t["AddedNewCategories"] for t in tasks),
        "TotalCleanedArticles": total_articles,
        "UndatedLegacyFolders": len(undated_legacy),
        "UndatedLegacyArticles": sum(item["CleanedArticles"] for item in undated_legacy),
        "TotalBaselineGraphNodes": baseline["TotalBaselineGraphNodes"],
        "TotalBaselineTopicTreeEdges": baseline["TotalBaselineTopicTreeEdges"],
        "TotalBaselineClassTableEntries": baseline["TotalBaselineClassTableEntries"],
    }

    return {
        "SchemaVersion": 1,
        "FilesModified": False,
        "Approved": False,
        "ArchiveRoot": str(archive_root) if archive_root is not None else None,
        "LedgerPath": str(ledger_path) if ledger_path is not None else None,
        "Totals": totals,
        "ByMonth": by_month,
        "ByDomain": by_domain,
        "Tasks": tasks,
        "UndatedLegacyFolders": undated_legacy,
        "Warnings": warnings,
    }


def _safe_csv_cell(value):
    if isinstance(value, str) and value and value[0] in FORMULA_PREFIXES:
        return "'" + value
    return value


def render_kpi_csv(report):
    """Render UTF-8-SIG CSV bytes ready for Windows Excel with formula-injection protection."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([
        "更新日期", "月份", "領域", "主題",
        "每次新增類別數", "每次新增邊數", "每次清整正文篇數", "清整涵蓋分類數",
        "累積任務數", "累積新增類別數", "累積清整正文篇數",
        "資料來源", "類別數來源", "歸檔目錄",
    ])
    for task in report.get("Tasks", []):
        writer.writerow([
            _safe_csv_cell(task["TaskDate"]),
            _safe_csv_cell(task["Month"]),
            _safe_csv_cell(task["Domain"]),
            _safe_csv_cell(task["Topic"]),
            task["AddedNewCategories"],
            task["AddedEdges"],
            task["CleanedArticles"],
            task["CoveredLabelCount"],
            task["CumulativeTasks"],
            task["CumulativeAddedCategories"],
            task["CumulativeCleanedArticles"],
            _safe_csv_cell(task["Source"]),
            _safe_csv_cell(task["CategoryCountSource"]),
            _safe_csv_cell(task["TaskDirectory"]),
        ])
    return buf.getvalue().encode("utf-8-sig")


def _md_cell(value):
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_kpi_markdown(report):
    """Render a Traditional Chinese Markdown KPI report suitable for management review."""
    totals = report["Totals"]
    lines = [
        "# ATEI 資料擴增與分類演進 KPI 統計報表（唯讀）",
        "",
        "## 一、累積總覽",
        f"- 歸檔掃描根目錄：`{report.get('ArchiveRoot') or '（未指定）'}`",
        f"- 累計完成任務數：**{totals['TotalTasks']}** 次（涵蓋 **{totals['TotalDomains']}** 個領域、**{totals['TotalTopics']}** 個主題）",
        f"- 累計新增分類數：**{totals['TotalAddedNewCategories']}** 個（新增邊 **{totals['TotalAddedEdges']}** 條）",
        f"- 累計清整正文篇數：**{totals['TotalCleanedArticles']}** 篇",
        (
            f"- 目前正式基準雙表規模：`TopicTree` **{totals['TotalBaselineGraphNodes']}** 節點 / "
            f"**{totals['TotalBaselineTopicTreeEdges']}** 條邊；`ClassTable` **{totals['TotalBaselineClassTableEntries']}** 條目"
        ),
    ]
    if totals["UndatedLegacyFolders"]:
        lines.append(
            f"- 未標記日期之既有遺留資料夾：**{totals['UndatedLegacyFolders']}** 個"
            f"（共 **{totals['UndatedLegacyArticles']}** 篇，另列於文末且未偽造日期）"
        )

    lines.extend([
        "",
        "## 二、月份統計與累積趨勢",
        "| 月份 | 任務數 | 新增類別數 | 新增邊數 | 清整正文篇數 | 累積任務數 | 累積新增類別 | 累積清整正文 | 基準表該月新增邊 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    if report["ByMonth"]:
        for m in report["ByMonth"]:
            lines.append(
                f"| {m['Month']} | {m['TaskCount']} | {m['AddedNewCategories']} | {m['AddedEdges']} | "
                f"{m['CleanedArticles']} | {m['CumulativeTasks']} | {m['CumulativeAddedCategories']} | "
                f"{m['CumulativeCleanedArticles']} | {m['BaselineTopicTreeEdgesInMonth']} |"
            )
    else:
        lines.append("| （尚無已標記日期之任務） | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |")

    lines.extend([
        "",
        "## 三、領域別統計",
        "| 領域 | 任務數 | 主題數 | 新增類別數 | 新增邊數 | 清整正文篇數 | 正文佔比 (%) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    if report["ByDomain"]:
        for d in report["ByDomain"]:
            lines.append(
                f"| {_md_cell(d['Domain'])} | {d['TaskCount']} | {d['TopicCount']} | "
                f"{d['AddedNewCategories']} | {d['AddedEdges']} | {d['CleanedArticles']} | "
                f"{d['ArticleSharePct']:.2f}% |"
            )
    else:
        lines.append("| （無資料） | 0 | 0 | 0 | 0 | 0 | 0.00% |")

    lines.extend([
        "",
        "## 四、逐次任務持久化清單",
        "| 更新日期 | 領域 | 主題 | 新增類別 | 新增邊 | 清整正文 | 累積類別 | 累積正文 | 來源 |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    if report["Tasks"]:
        for t in report["Tasks"]:
            lines.append(
                f"| {t['TaskDate']} | {_md_cell(t['Domain'])} | {_md_cell(t['Topic'])} | "
                f"{t['AddedNewCategories']} | {t['AddedEdges']} | {t['CleanedArticles']} | "
                f"{t['CumulativeAddedCategories']} | {t['CumulativeCleanedArticles']} | {t['Source']} |"
            )
    else:
        lines.append("| （無資料） | - | - | 0 | 0 | 0 | 0 | 0 | - |")

    if report["UndatedLegacyFolders"]:
        lines.extend([
            "",
            "## 五、未標記日期之既有遺留資料夾（不偽造日期）",
            "| 領域 | 路徑 | 清整正文篇數 | 涵蓋分類數 |",
            "| --- | --- | ---: | ---: |",
        ])
        for item in report["UndatedLegacyFolders"]:
            lines.append(
                f"| {_md_cell(item['Domain'])} | {_md_cell(item['Path'])} | "
                f"{item['CleanedArticles']} | {item['CoveredLabelCount']} |"
            )

    if report["Warnings"]:
        lines.extend(["", "## 備註與掃描警示"])
        lines.extend(f"- {w}" for w in report["Warnings"])

    lines.append("\n> 本報表為唯讀掃描／統計結果，未修改任何正式基準表或歸檔資料。")
    return "\n".join(lines) + "\n"


def _is_within_directory(candidate, directory):
    c_parts = tuple(p.casefold() for p in candidate.parts)
    d_parts = tuple(p.casefold() for p in directory.parts)
    return len(c_parts) >= len(d_parts) and c_parts[:len(d_parts)] == d_parts


def validate_export_destination(
    target,
    *,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    base_tree=DEFAULT_TREE,
    base_class=DEFAULT_CSV,
):
    """Validate that a user-chosen report export path cannot mutate protected archives or baselines."""
    raw = Path(target)
    if os.path.lexists(raw):
        kind = _lstat_kind(raw)
        if kind == "LINK":
            raise KpiReportError("禁止將報表匯出至符號連結或重解析點。")
        if kind != "REG":
            raise KpiReportError("匯出目標必須為一般檔案路徑。")
    lexical = raw.absolute()
    resolved = raw.resolve()

    protected_dirs = [DEFAULT_ARCHIVE_ROOT, DEFAULT_TREE.parent, DEFAULT_CSV.parent]
    if archive_root is not None:
        protected_dirs.append(Path(archive_root))
    if base_tree is not None:
        protected_dirs.append(Path(base_tree).parent)
    if base_class is not None:
        protected_dirs.append(Path(base_class).parent)

    for protected in protected_dirs:
        for cand in (lexical, resolved):
            for prot in (protected.absolute(), protected.resolve()):
                if _is_within_directory(cand, prot):
                    raise KpiReportError(
                        f"禁止將報表匯出至受保護的歸檔或基準表目錄內：{protected}"
                    )
    return resolved


def open_kpi_window(parent, *, archive_root=DEFAULT_ARCHIVE_ROOT, base_tree=DEFAULT_TREE, base_class=DEFAULT_CSV):
    """Open a strictly read-only Tkinter KPI report dialog with copy and Excel CSV/Markdown export."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    effective_root = archive_root if archive_root else DEFAULT_ARCHIVE_ROOT
    try:
        report = build_kpi_report(effective_root, base_tree=base_tree, base_class=base_class)
    except (OSError, ValueError) as exc:
        messagebox.showerror("KPI 報表掃描失敗", f"無法產生 KPI 統計報表：{exc}", parent=parent)
        return None

    markdown_text = render_kpi_markdown(report)
    totals = report["Totals"]

    win = tk.Toplevel(parent)
    dpi_scale = get_dpi_scale(win)
    win.title("ATEI KPI 歷史統計報表 — 唯讀")
    win.geometry(f"{scaled_px(1040, dpi_scale)}x{scaled_px(720, dpi_scale)}")
    win.minsize(scaled_px(780, dpi_scale), scaled_px(520, dpi_scale))
    win.columnconfigure(0, weight=1)
    win.rowconfigure(1, weight=1)

    toolbar = ttk.Frame(win, padding=(10, 8))
    toolbar.grid(row=0, column=0, sticky="ew")
    ttk.Label(
        toolbar,
        text=(
            f"任務 {totals['TotalTasks']} 次 ｜ 領域 {totals['TotalDomains']} 個 ｜ "
            f"新增分類 {totals['TotalAddedNewCategories']} 個 ｜ 清整正文 {totals['TotalCleanedArticles']} 篇"
        ),
        font=("Microsoft JhengHei UI", 10, "bold"),
    ).pack(side="left")

    body = ttk.Frame(win, padding=(10, 0, 10, 10))
    body.grid(row=1, column=0, sticky="nsew")
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)

    text = tk.Text(body, wrap="none", font=("Consolas", 10), padx=6, pady=6, spacing1=1, spacing3=2)
    vbar = ttk.Scrollbar(body, orient="vertical", command=text.yview)
    hbar = ttk.Scrollbar(body, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
    text.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")
    copy_all = configure_readonly_copyable_text(text, win)
    text.insert("1.0", markdown_text)

    status = tk.StringVar(master=win, value="唯讀統計完成；可滑鼠選取並 Ctrl+C／右鍵複製，或匯出 Excel CSV／Markdown。")
    ttk.Label(win, textvariable=status, padding=(10, 0, 10, 8)).grid(row=2, column=0, sticky="w")

    def copy_report():
        copy_all()
        status.set("已複製整份 KPI 報表至剪貼簿。")

    def export_csv():
        target = filedialog.asksaveasfilename(
            parent=win,
            title="匯出 Excel KPI 統計表 (CSV)",
            defaultextension=".csv",
            initialfile="ATEI_KPI歷史統計清單.csv",
            filetypes=[("CSV 試算表 (Excel UTF-8)", "*.csv")],
        )
        if not target:
            return
        try:
            resolved = validate_export_destination(
                target, archive_root=effective_root, base_tree=base_tree, base_class=base_class
            )
            resolved.write_bytes(render_kpi_csv(report))
        except (OSError, ValueError) as exc:
            messagebox.showerror("匯出失敗", f"無法寫入檔案：{exc}", parent=win)
            return
        status.set(f"已匯出 Excel CSV：{resolved}")
        messagebox.showinfo("匯出完成", f"已匯出 Excel CSV（UTF-8-SIG，可直接以 Excel 開啟）：\n{resolved}", parent=win)

    def export_md():
        target = filedialog.asksaveasfilename(
            parent=win,
            title="匯出 KPI 統計報表 (Markdown)",
            defaultextension=".md",
            initialfile="ATEI_KPI歷史統計報表.md",
            filetypes=[("Markdown 報表", "*.md")],
        )
        if not target:
            return
        try:
            resolved = validate_export_destination(
                target, archive_root=effective_root, base_tree=base_tree, base_class=base_class
            )
            resolved.write_text(markdown_text, encoding="utf-8")
        except (OSError, ValueError) as exc:
            messagebox.showerror("匯出失敗", f"無法寫入檔案：{exc}", parent=win)
            return
        status.set(f"已匯出 Markdown 報表：{resolved}")
        messagebox.showinfo("匯出完成", f"已匯出 Markdown 報表：\n{resolved}", parent=win)

    ttk.Button(toolbar, text="匯出 Markdown…", command=export_md).pack(side="right", padx=4)
    ttk.Button(toolbar, text="匯出 Excel CSV…", command=export_csv).pack(side="right", padx=4)
    ttk.Button(toolbar, text="複製報表全文", command=copy_report).pack(side="right", padx=4)
    return win


def main(argv=None):
    parser = argparse.ArgumentParser(description="Strictly read-only ATEI KPI history report CLI.")
    parser.add_argument("--archive-root", default=str(DEFAULT_ARCHIVE_ROOT))
    parser.add_argument("--base-tree", default=str(DEFAULT_TREE))
    parser.add_argument("--base-class", default=str(DEFAULT_CSV))
    parser.add_argument("--ledger", default=None)
    parser.add_argument("--format", choices=("markdown", "json", "csv"), default="markdown")
    args = parser.parse_args(argv)

    report = build_kpi_report(
        args.archive_root,
        base_tree=args.base_tree,
        base_class=args.base_class,
        ledger_path=args.ledger,
    )
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.format == "csv":
        sys.stdout.buffer.write(render_kpi_csv(report))
    else:
        print(render_kpi_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
