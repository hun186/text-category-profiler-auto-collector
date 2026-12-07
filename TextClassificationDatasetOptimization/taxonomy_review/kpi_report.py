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
import html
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

from taxonomy_review import adae_history
from taxonomy_review import archive_staging as staging
from taxonomy_review import paired_delta_plan as delta_plan
from taxonomy_review import paired_writer_lock as writer_lock
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT, _date
from taxonomy_review.class_table_metadata import (
    DEFAULT_CSV, DEFAULT_TREE, HEADERS, MetadataError,
)
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_readonly_copyable_text,
    get_dpi_scale,
    open_html_in_browser,
    scaled_px,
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


def _proposal_service_counts(rows, *, edge):
    """Count raw archived proposals, never infer an unrecorded service."""
    from taxonomy_review.ai_service import edge_service
    from taxonomy_review.class_table_ai_proposals import parse_provenance
    counts = defaultdict(int)
    for row in rows:
        try:
            service = edge_service(row[4]) if edge else parse_provenance(row[3], row[0])[1].get("AI服務")
        except MetadataError:
            service = None
        counts[service or "Unrecorded"] += 1
    return dict(sorted(counts.items()))


def _scan_task_directory(task_dir, archive_root, budget, warnings, history_budget=None):
    if history_budget is None:
        history_budget = {"archives": 0, "bytes": 0}
    rel = task_dir.relative_to(archive_root)
    domain = rel.parts[0]
    task_date = rel.parts[-1]
    month = f"{task_date[:4]}-{task_date[4:6]}"
    topic = "/".join(rel.parts[1:-1]) if len(rel.parts) >= 3 else domain

    edge_files, class_files = _find_stage1_csvs(task_dir, budget, warnings)
    added_edges = 0
    edge_child_labels = []
    edge_service_counts = {}
    metadata_service_counts = {}
    edges_parsed = False
    if edge_files:
        if len(edge_files) > 1:
            warnings.append(f"任務 {rel.as_posix()} 發現多個 {delta_plan.INPUT_NAMES['edges']}，僅採用第一個。")
        try:
            _, _, rows = delta_plan._read_csv(edge_files[0], delta_plan.TREE_HEADERS)
            added_edges = len(rows)
            edge_service_counts = _proposal_service_counts(rows, edge=True)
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
            metadata_service_counts = _proposal_service_counts(rows, edge=False)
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
    stage2_zips = []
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
            stage2_zips.append(path)
        elif kind == "DIR" and entry.name.startswith("3."):
            art_count, lbls = _count_labelled_txt_under(path, budget, warnings)
            cleaned_articles += art_count
            covered_labels.update(lbls)

    history = (adae_history.read_archived_report(stage2_zips[0], history_budget)
               if len(stage2_zips) == 1 else adae_history.unavailable(
                   "AMBIGUOUS_STAGE2_ARCHIVES" if stage2_zips else "NO_ARCHIVED_STAGE2"))
    return {
        "ADAEHistory": history,
        "TaskDate": task_date,
        "Month": month,
        "Domain": domain,
        "Topic": topic,
        "AddedEdges": added_edges,
        "AddedNewCategories": added_new_categories,
        "CategoryCountSource": cat_source,
        "ArchivedEdgeProposalsByAIService": edge_service_counts,
        "ArchivedNewMetadataProposalsByAIService": metadata_service_counts,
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
    history_budget = {"archives": 0, "bytes": 0}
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
                tasks.append(_scan_task_directory(subdir, root, budget, warnings, history_budget))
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
                    "ADAEHistory": scanned.get("ADAEHistory", adae_history.unavailable("NO_ARCHIVED_STAGE2")),
                    "ArchivedEdgeProposalsByAIService": scanned.get("ArchivedEdgeProposalsByAIService", {}),
                    "ArchivedNewMetadataProposalsByAIService": scanned.get("ArchivedNewMetadataProposalsByAIService", {}),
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

    by_ai = defaultdict(lambda: {"ArchivedEdgeProposals": 0, "ArchivedNewMetadataProposals": 0})
    for task in tasks:
        for name, count in task.get("ArchivedEdgeProposalsByAIService", {}).items():
            by_ai[name]["ArchivedEdgeProposals"] += count
        for name, count in task.get("ArchivedNewMetadataProposalsByAIService", {}).items():
            by_ai[name]["ArchivedNewMetadataProposals"] += count

    return {
        "SchemaVersion": 1,
        "FilesModified": False,
        "Approved": False,
        "ByAIService": [{"AIService": name, **counts} for name, counts in sorted(by_ai.items())],
        "AIServiceScope": "ARCHIVED_STAGE1_PROPOSAL_ROWS_SELF_REPORTED_NOT_APPROVED",
        "ADAEHistory": adae_history.aggregate(tasks),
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
        "ADAE紀錄狀態", "紀錄唯一網址", "紀錄正文重用網址", "紀錄爬蟲工作網址", "紀錄未抓取網址",
        "交付評估紀錄狀態", "來源TXT", "直接接受TXT", "相容接受TXT", "拒絕來源TXT", "原始解析接受率(%)", "相容後解析接受率(%)",
    ])
    for task in report.get("Tasks", []):
        history = task.get("ADAEHistory", adae_history.unavailable("NO_ARCHIVED_STAGE2"))
        delivery = _task_delivery(task)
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
            history.get("Reason", history["Status"]), history.get("ReportedUniqueUrls", ""),
            history.get("ReportedReusedUrls", ""), history.get("ReportedCrawlerUrls", ""),
            history.get("ReportedNotFetchedUrls", ""),
            *delivery,
        ])
    return buf.getvalue().encode("utf-8-sig")


def _md_cell(value):
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _task_delivery(task):
    item = task.get("ADAEHistory", {}).get("DeliveryEvaluation") or {"Status": "UNRECORDED"}
    if item["Status"] != "REPORTED":
        return (item["Status"], "", "", "", "", "", "")
    s = item["SourceTxt"]
    n, c = item["NativeAccepted"], item["CompatibilityAccepted"]
    return ("REPORTED", s, n, c, item["RejectedSourceTxt"],
            round(100*n/s, 2) if s else "", round(100*(n+c)/s, 2) if s else "")


def _delivery_summary(report):
    h = report.get("ADAEHistory", {})
    d = h.get("DeliveryEvaluation")
    if d is None:
        return "無交付評估紀錄。"
    def pct(value):
        return "無資料" if value is None else f"{value:.2f}%"
    return (f"有紀錄任務 {d['StatusCounts'].get('REPORTED', 0)}；"
            f"無紀錄 {d['StatusCounts'].get('UNRECORDED', 0)}；"
            f"無效 {d['StatusCounts'].get('INVALID', 0)}；"
            f"來源 TXT {d['SourceTxt']}；直接接受 {d['NativeAccepted']}；"
            f"相容接受 {d['CompatibilityAccepted']}；拒絕 {d['RejectedSourceTxt']}；"
            f"原始解析接受率 {pct(d['NativeAcceptancePct'])}；"
            f"相容後解析接受率 {pct(d['PostCompatibilityAcceptancePct'])}。"
            "僅統計有有效 Stage2 交付評估紀錄的來源 TXT，非全體 AI 任務成功率；"
            "含 B1 來源清單核對，非純格式錯誤數；未重新驗證原始資料或語意品質。")


def _history_summary(report):
    h = report.get("ADAEHistory", adae_history.aggregate([]))
    total = h["Totals"]
    rate = total["ReuseRatePct"]
    return (f"有 ADAE 紀錄的任務 {h['TasksWithReports']} 次；無可用紀錄 {h['TasksWithoutReports']} 次；"
            f"任務內唯一網址累計 {total['ReportedUniqueUrls']}；正文重用 {total['ReportedReusedUrls']}；"
            f"爬蟲工作 {total['ReportedCrawlerUrls']}；未抓取 {total['ReportedNotFetchedUrls']}；"
            f"重用率 {'無資料' if rate is None else f'{rate:.2f}%'}。"
            "僅依歸檔 Stage 2 抓取紀錄統計，未重新驗證來源或正文雜湊；同一網址跨任務可重複計入，"
            "不是 HTTP 次數或 AI 服務成功率。")


MODEL_NOTE = ("僅依有效歸檔紀錄與操作者自述的 Stage 1 模型、耗時、額度統計。"
              "直接接受為來源 TXT 解析成功，不代表正文品質或最終入庫。"
              "比率僅採同時有該資源紀錄的任務；總耗時或額度為零時不計比率。"
              "不同服務、帳戶及額度單位不可直接視為等價；不提供跨服務成本排名。")
MODEL_COLUMNS = (
    ("service", "AI 服務", 130, "w"), ("model", "模型", 155, "w"),
    ("reasoning", "推理", 85, "w"), ("tasks", "任務數", 75, "e"),
    ("sources", "來源 TXT", 90, "e"), ("native", "直接接受", 90, "e"),
    ("compat", "相容接受", 90, "e"), ("nativepct", "原始接受率", 105, "e"),
    ("compatpct", "相容後接受率", 120, "e"), ("timed", "耗時紀錄任務", 125, "e"),
    ("seconds", "總耗時（秒）", 110, "e"), ("paired", "有耗時直接接受", 130, "e"),
    ("rate", "直接接受／分鐘", 130, "e"),
)
RESOURCE_COLUMNS = MODEL_COLUMNS[:3] + (
    ("unit", "額度／費用單位", 145, "w"), ("tasks", "有紀錄／總任務", 135, "e"),
    ("total", "額度／費用合計", 135, "e"), ("paired", "有額度直接接受", 130, "e"),
    ("rate", "直接接受／單位", 130, "e"),
)

CONTRACT_COLUMNS = MODEL_COLUMNS[:3] + (
    ("tasks","總任務",85,"e"),("unrecorded","未評估",90,"e"),
    ("pass","整包合規",100,"e"),("rows","逐筆不合規",115,"e"),
    ("header","表頭／清單不合規",145,"e"),("invalid","無效／不可評估",135,"e"),
    ("measured","逐筆可評估任務",140,"e"),("sources","可評估來源 TXT",140,"e"),
    ("good","合規來源 TXT",125,"e"),("pct","逐筆契約合規率",145,"e"),
    ("knownpack","整包可判定任務",145,"e"),("packpct","整包契約合規率",145,"e"),
)


def _model_comparison(report):
    """Single presentation source for desktop, Markdown and HTML."""
    data = report.get("ADAEHistory", {}).get("DeliveryEvaluation", {}).get("ModelObservations", {})
    def show(value):
        return "無資料" if value is None else str(value)
    def pct(value):
        return "無資料" if value is None else f"{value:.2f}%"
    models, resources, contracts = [], [], []
    for m in data.get("ByModel", []):
        identity = (m["AIService"], m["Model"], show(m["Reasoning"]))
        models.append(identity + (m["Tasks"], m["SourceTxt"], m["NativeAccepted"],
                      m["CompatibilityAccepted"], pct(m["NativeAcceptancePct"]),
                      pct(m["PostCompatibilityAcceptancePct"]), m["ElapsedReportedTasks"],
                      show(m["ElapsedSecondsTotal"]), m["TimedNativeAccepted"],
                      show(m["NativeAcceptedPerMinute"])))
        v=m.get("V15Contract", {})
        vc=v.get("StatusCounts",{})
        contracts.append(identity + (m["Tasks"],vc.get("UNRECORDED",0),vc.get("PASS",0),
                         vc.get("NONCONFORMING_ROWS",0),vc.get("NONCONFORMING_HEADER",0)+vc.get("NONCONFORMING_MANIFEST",0),
                         vc.get("INVALID",0)+vc.get("UNAVAILABLE",0),v.get("MeasuredTasks",0),
                         v.get("MeasuredSourceTxt",0),v.get("CompliantSourceTxt",0),
                         pct(v.get("ContractCompliancePct")),v.get("DeterminatePackageTasks",0),
                         pct(v.get("PackageCompliancePct"))))
        for q in m["QuotaByUnit"]:
            resources.append(identity + (q["Unit"], f"{q['ReportedTasks']}/{m['Tasks']}",
                              q["Total"], q["NativeAccepted"], show(q["NativeAcceptedPerUnit"])))
    counts = data.get("StatusCounts", {})
    note = (MODEL_NOTE + f" 模型紀錄：有效 {counts.get('REPORTED', 0)}、"
            f"未填 {counts.get('UNRECORDED', 0)}、無效 {counts.get('INVALID', 0)}"
            "（限有可用 Stage 2 報告的任務）。")
    note += (" V15 契約僅統計明確選填 V15 的歸檔紀錄；舊版未評估不算失敗。"
             "整包合規率包含表頭／清單不合格；逐筆合規率只採可逐筆評估任務。"
             "無效、不可評估、未評估不列入兩者分母；限已歸檔 Stage 2，未產生 ZIP 的預檢失敗保留於 launcher.log，不計入歷史報表。非正文語意品質。")
    return note, (("AI 模型交付效益", MODEL_COLUMNS, models),
                  ("AI 模型額度／費用", RESOURCE_COLUMNS, resources),
                  ("AI 模型 V15 契約", CONTRACT_COLUMNS, contracts))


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

    if report.get("ByAIService"):
        lines.extend(["", "## AI 服務來源（Stage 1 原始候選列，自述）",
                      "| AI 服務 | 候選邊 | 新增 metadata 候選 |",
                      "| --- | ---: | ---: |"])
        for item in report["ByAIService"]:
            lines.append(f"| {_md_cell(item['AIService'])} | {item['ArchivedEdgeProposals']} | {item['ArchivedNewMetadataProposals']} |")
        lines.append("Unrecorded 表示未記錄或不可解析；不代表核准、正式新增或正文產製者。")
    h = report.get("ADAEHistory")
    if h is not None:
        lines.extend(["", "## ADAE 歷史正文取得統計（歸檔紀錄）", _history_summary(report),
                      "", "| 月份 | 唯一網址 | 重用 | 爬蟲工作 | 未抓取 | 重用率 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: |"])
        for item in h["ByMonth"]:
            rate = item["ReuseRatePct"]
            rate_text = "無資料" if rate is None else f"{rate:.2f}%"
            lines.append(f"| {item['Month']} | {item['ReportedUniqueUrls']} | {item['ReportedReusedUrls']} | {item['ReportedCrawlerUrls']} | {item['ReportedNotFetchedUrls']} | {rate_text} |")
        lines.extend(["", "| 正文來源 AI（自述） | 重用網址數 |", "| --- | ---: |"])
        for item in h["ByAIService"]:
            lines.append(f"| {_md_cell(item['AIService'])} | {item['ReportedReusedUrls']} |")
        lines.append("紀錄狀態：" + "、".join(f"{k}={v}" for k, v in h["TaskEvidenceStatusCounts"].items()))
        lines.extend(["", "## Stage1 交付解析效益（歸檔紀錄）", _delivery_summary(report)])
        note, tables = _model_comparison(report)
        lines.extend(["", note])
        for title, columns, rows in tables:
            lines.extend(["", "## " + title, "| " + " | ".join(c[1] for c in columns) + " |",
                          "| " + " | ".join("---" for c in columns) + " |"])
            if not rows:
                lines.append("（無可用模型／資源紀錄）")
            for row in rows:
                lines.append("| " + " | ".join(_md_cell(v) for v in row) + " |")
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


def render_kpi_html(report, *, title="ATEI 資料擴增與分類演進 KPI 統計報表"):
    """Render a self-contained, print-ready executive HTML KPI report (XSS-safe)."""
    totals = report["Totals"]
    safe_title = html.escape(title)
    safe_root = html.escape(str(report.get("ArchiveRoot") or "（未指定）"))

    month_rows = []
    for m in report.get("ByMonth", []):
        month_rows.append(
            "<tr>"
            f"<td>{html.escape(str(m['Month']))}</td>"
            f"<td class='num'>{m['TaskCount']}</td>"
            f"<td class='num'>{m['AddedNewCategories']}</td>"
            f"<td class='num'>{m['AddedEdges']}</td>"
            f"<td class='num'>{m['CleanedArticles']}</td>"
            f"<td class='num strong'>{m['CumulativeTasks']}</td>"
            f"<td class='num strong'>{m['CumulativeAddedCategories']}</td>"
            f"<td class='num strong'>{m['CumulativeCleanedArticles']}</td>"
            f"<td class='num muted'>{m['BaselineTopicTreeEdgesInMonth']}</td>"
            "</tr>"
        )
    if not month_rows:
        month_rows.append("<tr><td colspan='9' class='empty'>尚無月份統計資料</td></tr>")

    domain_rows = []
    for d in report.get("ByDomain", []):
        pct = max(0.0, min(100.0, float(d["ArticleSharePct"])))
        domain_rows.append(
            "<tr>"
            f"<td><strong>{html.escape(str(d['Domain']))}</strong></td>"
            f"<td class='num'>{d['TaskCount']}</td>"
            f"<td class='num'>{d['TopicCount']}</td>"
            f"<td class='num'>{d['AddedNewCategories']}</td>"
            f"<td class='num'>{d['AddedEdges']}</td>"
            f"<td class='num strong'>{d['CleanedArticles']}</td>"
            f"<td class='bar-cell'>"
            f"<div class='bar-wrap'><div class='bar-fill' style='width:{pct:.1f}%'></div></div>"
            f"<span class='pct'>{pct:.2f}%</span>"
            "</td>"
            "</tr>"
        )
    if not domain_rows:
        domain_rows.append("<tr><td colspan='7' class='empty'>尚無領域統計資料</td></tr>")

    task_rows = []
    for t in report.get("Tasks", []):
        task_rows.append(
            "<tr>"
            f"<td class='mono'>{html.escape(str(t['TaskDate']))}</td>"
            f"<td>{html.escape(str(t['Domain']))}</td>"
            f"<td>{html.escape(str(t['Topic']))}</td>"
            f"<td class='num'>{t['AddedNewCategories']}</td>"
            f"<td class='num'>{t['AddedEdges']}</td>"
            f"<td class='num'>{t['CleanedArticles']}</td>"
            f"<td class='num strong'>{t['CumulativeAddedCategories']}</td>"
            f"<td class='num strong'>{t['CumulativeCleanedArticles']}</td>"
            f"<td class='badge-cell'><span class='badge'>{html.escape(str(t['Source']))}</span></td>"
            "</tr>"
        )
    if not task_rows:
        task_rows.append("<tr><td colspan='9' class='empty'>尚無逐次任務紀錄</td></tr>")

    legacy_section = ""
    if report.get("UndatedLegacyFolders"):
        legacy_rows = "".join(
            "<tr>"
            f"<td>{html.escape(str(item['Domain']))}</td>"
            f"<td class='mono'>{html.escape(str(item['Path']))}</td>"
            f"<td class='num'>{item['CleanedArticles']}</td>"
            f"<td class='num'>{item['CoveredLabelCount']}</td>"
            "</tr>"
            for item in report["UndatedLegacyFolders"]
        )
        legacy_section = (
            "<section>"
            "<h2>五、未標記日期之既有遺留資料夾（不偽造日期）</h2>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>領域</th><th>路徑</th><th class='num'>清整正文篇數</th><th class='num'>涵蓋分類數</th>"
            f"</tr></thead><tbody>{legacy_rows}</tbody></table></div>"
            "</section>"
        )

    ai_section = ""
    if report.get("ByAIService"):
        ai_rows = "".join(
            "<tr>"
            f"<td>{html.escape(str(item['AIService']))}</td>"
            f"<td class='num'>{int(item['ArchivedEdgeProposals'])}</td>"
            f"<td class='num'>{int(item['ArchivedNewMetadataProposals'])}</td></tr>"
            for item in report["ByAIService"]
        )
        ai_section = (
            "<section><h2>AI 服務來源（Stage 1 原始候選列，自述）</h2>"
            "<p>Unrecorded 表示未記錄或不可解析；不代表核准、正式新增或正文產製者。</p>"
            "<div class='table-wrap'><table><thead><tr><th>AI 服務</th>"
            "<th>候選邊</th><th>新增 metadata 候選</th></tr></thead>"
            f"<tbody>{ai_rows}</tbody></table></div></section>"
        )

    history_section = ""
    if report.get("ADAEHistory") is not None:
        h = report["ADAEHistory"]
        month_rows_history = "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
                m["Month"], m["ReportedUniqueUrls"], m["ReportedReusedUrls"],
                m["ReportedCrawlerUrls"], m["ReportedNotFetchedUrls"],
                "無資料" if m["ReuseRatePct"] is None else f"{m['ReuseRatePct']:.2f}%")) + "</tr>"
            for m in h["ByMonth"])
        service_rows = "".join(
            f"<tr><td>{html.escape(item['AIService'])}</td><td>{item['ReportedReusedUrls']}</td></tr>"
            for item in h["ByAIService"])
        history_section = (
            "<section><h2>ADAE 歷史正文取得統計（歸檔紀錄）</h2>"
            f"<p>{html.escape(_history_summary(report))}</p>"
            "<table><thead><tr><th>月份</th><th>唯一網址</th><th>重用</th><th>爬蟲工作</th><th>未抓取</th><th>重用率</th></tr></thead>"
            f"<tbody>{month_rows_history}</tbody></table>"
            "<table><thead><tr><th>正文來源 AI（自述）</th><th>重用網址數</th></tr></thead>"
            f"<tbody>{service_rows}</tbody></table>"
            f"<p>紀錄狀態：{html.escape(str(h['TaskEvidenceStatusCounts']))}</p></section>"
            "<section><h2>Stage1 交付解析效益（歸檔紀錄）</h2>"
            f"<p>{html.escape(_delivery_summary(report))}</p></section>")
        note, tables = _model_comparison(report)
        history_section += f"<p>{html.escape(note)}</p>"
        for heading, columns, rows in tables:
            headers = "".join(f"<th>{html.escape(c[1])}</th>" for c in columns)
            body = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>"
                           for row in rows)
            if not rows:
                body = f"<tr><td colspan='{len(columns)}'>無可用模型／資源紀錄</td></tr>"
            history_section += (f"<section><h2>{html.escape(heading)}</h2><div class='table-wrap'>"
                                f"<table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div></section>")
    warnings_section = ""
    if report.get("Warnings"):
        warn_items = "".join(f"<li>{html.escape(str(w))}</li>" for w in report["Warnings"])
        warnings_section = f"<section class='warnings'><h2>掃描備註與警示</h2><ul>{warn_items}</ul></section>"

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
  :root {{ --bg:#f5f7fb; --card:#ffffff; --border:#dde3ee; --text:#1f2937; --muted:#5f6b7a; --accent:#1a73e8; --green:#1e8e3e; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); font-family:"Microsoft JhengHei UI","Segoe UI",sans-serif; line-height:1.5; }}
  .container {{ max-width:1280px; margin:0 auto; }}
  header {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px 24px; margin-bottom:20px; }}
  header h1 {{ margin:0 0 6px; font-size:22px; color:#111827; }}
  .sub {{ color:var(--muted); font-size:13px; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:14px; margin-bottom:22px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; }}
  .card .label {{ font-size:13px; color:var(--muted); margin-bottom:4px; }}
  .card .value {{ font-size:26px; font-weight:700; color:var(--accent); }}
  .card .hint {{ font-size:12px; color:var(--muted); margin-top:4px; }}
  section {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px 20px; margin-bottom:20px; }}
  h2 {{ margin:0 0 12px; font-size:16px; color:#111827; border-left:4px solid var(--accent); padding-left:10px; }}
  .table-wrap {{ overflow-x:auto; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th, td {{ padding:9px 11px; border-bottom:1px solid #edf0f6; text-align:left; vertical-align:middle; }}
  thead th {{ background:#f0f4fa; color:#1e293b; font-weight:600; position:sticky; top:0; white-space:nowrap; }}
  tbody tr:nth-child(even) {{ background:#fafcff; }}
  tbody tr:hover {{ background:#eef5ff; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
  .mono {{ font-family:Consolas,"Courier New",monospace; }}
  .strong {{ font-weight:600; color:#111827; }}
  .muted {{ color:var(--muted); }}
  .empty {{ text-align:center; color:var(--muted); padding:18px; }}
  .bar-cell {{ white-space:nowrap; min-width:150px; }}
  .bar-wrap {{ display:inline-block; width:90px; height:8px; background:#e5ebf5; border-radius:4px; overflow:hidden; vertical-align:middle; margin-right:8px; }}
  .bar-fill {{ height:100%; background:var(--green); }}
  .pct {{ font-variant-numeric:tabular-nums; font-size:12.5px; color:#374151; }}
  .badge {{ display:inline-block; padding:2px 7px; border-radius:999px; font-size:11.5px; background:#e8f0fe; color:#174ea6; font-family:Consolas,monospace; }}
  .warnings ul {{ margin:0; padding-left:20px; color:#8a4b00; font-size:13px; }}
  footer {{ text-align:center; color:var(--muted); font-size:12.5px; margin-top:12px; }}
  @media print {{
    body {{ background:#fff; padding:0; }}
    .card, section, header {{ break-inside:avoid; box-shadow:none; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>{safe_title}</h1>
    <div class="sub">唯讀掃描報表（未修改正式基準表與歸檔資料）｜ 歸檔根目錄：<span class="mono">{safe_root}</span></div>
  </header>

  <div class="cards">
    <div class="card">
      <div class="label">累計完成任務</div>
      <div class="value">{totals['TotalTasks']}</div>
      <div class="hint">涵蓋 {totals['TotalDomains']} 個領域 ／ {totals['TotalTopics']} 個主題</div>
    </div>
    <div class="card">
      <div class="label">累計新增分類數</div>
      <div class="value" style="color:#1e8e3e">{totals['TotalAddedNewCategories']}</div>
      <div class="hint">累計新增邊 {totals['TotalAddedEdges']} 條</div>
    </div>
    <div class="card">
      <div class="label">累計清整正文篇數</div>
      <div class="value" style="color:#b06000">{totals['TotalCleanedArticles']}</div>
      <div class="hint">未標記日期遺留資料夾另計 {totals['UndatedLegacyArticles']} 篇</div>
    </div>
    <div class="card">
      <div class="label">正式基準雙表規模</div>
      <div class="value" style="font-size:21px;color:#374151">{totals['TotalBaselineGraphNodes']} 節點</div>
      <div class="hint">TopicTree {totals['TotalBaselineTopicTreeEdges']} 邊 ／ ClassTable {totals['TotalBaselineClassTableEntries']} 條目</div>
    </div>
  </div>

  <section>
    <h2>一、月份統計與累積趨勢</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>月份</th>
            <th class="num">任務數</th>
            <th class="num">新增類別數</th>
            <th class="num">新增邊數</th>
            <th class="num">清整正文篇數</th>
            <th class="num">累積任務數</th>
            <th class="num">累積新增類別</th>
            <th class="num">累積清整正文</th>
            <th class="num">基準表該月新增邊</th>
          </tr>
        </thead>
        <tbody>{"".join(month_rows)}</tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>二、領域別統計</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>領域</th>
            <th class="num">任務數</th>
            <th class="num">主題數</th>
            <th class="num">新增類別數</th>
            <th class="num">新增邊數</th>
            <th class="num">清整正文篇數</th>
            <th>正文佔比</th>
          </tr>
        </thead>
        <tbody>{"".join(domain_rows)}</tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>三、逐次任務持久化清單</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>更新日期</th>
            <th>領域</th>
            <th>主題</th>
            <th class="num">新增類別</th>
            <th class="num">新增邊</th>
            <th class="num">清整正文</th>
            <th class="num">累積類別</th>
            <th class="num">累積正文</th>
            <th>資料來源</th>
          </tr>
        </thead>
        <tbody>{"".join(task_rows)}</tbody>
      </table>
    </div>
  </section>

  {legacy_section}
  {ai_section}
  {history_section}
  {warnings_section}
  <footer>ATEI 唯讀 KPI 統計報表 — 可直接使用瀏覽器列印 (Ctrl+P) 另存 PDF 供簡報使用。</footer>
</div>
</body>
</html>
"""


def _build_treeview_tab(notebook, title, columns, rows, dpi_scale, *, note=None):
    """Add a pixel-aligned, scrollable ttk.Treeview tab to the KPI window."""
    from tkinter import ttk

    pane = ttk.Frame(notebook, padding=6)
    pane.columnconfigure(0, weight=1)
    pane.rowconfigure(0, weight=1)

    col_ids = [c[0] for c in columns]
    tree = ttk.Treeview(pane, columns=col_ids, show="headings", selectmode="browse")
    for col_id, heading, width, anchor in columns:
        tree.heading(col_id, text=heading, anchor=anchor)
        tree.column(col_id, width=scaled_px(width, dpi_scale), minwidth=scaled_px(55, dpi_scale), anchor=anchor)

    tree.tag_configure("odd", background="#FFFFFF")
    tree.tag_configure("even", background="#F5F8FC")
    for idx, row_values in enumerate(rows):
        tree.insert("", "end", values=row_values, tags=("even" if idx % 2 else "odd",))

    vbar = ttk.Scrollbar(pane, orient="vertical", command=tree.yview)
    hbar = ttk.Scrollbar(pane, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")
    if note:
        ttk.Label(pane, text=note, wraplength=scaled_px(740, dpi_scale), justify="left").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
    notebook.add(pane, text=title)
    return tree


def open_kpi_window(
    parent,
    *,
    archive_root=DEFAULT_ARCHIVE_ROOT,
    base_tree=DEFAULT_TREE,
    base_class=DEFAULT_CSV,
    ledger_path=None,
):
    """Open a strictly read-only Tkinter KPI report dialog with aligned tables, browser view, and exports."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    effective_root = archive_root if archive_root else DEFAULT_ARCHIVE_ROOT
    effective_ledger = ledger_path if (ledger_path and os.path.lexists(ledger_path)) else None
    try:
        report = build_kpi_report(
            effective_root,
            base_tree=base_tree,
            base_class=base_class,
            ledger_path=effective_ledger,
        )
    except (OSError, ValueError) as exc:
        messagebox.showerror("KPI 報表掃描失敗", f"無法產生 KPI 統計報表：{exc}", parent=parent)
        return None

    markdown_text = render_kpi_markdown(report)
    html_text = render_kpi_html(report)
    totals = report["Totals"]

    win = tk.Toplevel(parent)
    dpi_scale = get_dpi_scale(win)
    win.title("ATEI KPI 歷史統計報表 — 唯讀")
    apply_scaled_window_bounds(win, 1140, 760, 820, 540, dpi_scale)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(2, weight=1)

    try:
        style = ttk.Style(win)
        style.configure("Treeview", rowheight=scaled_px(26, dpi_scale), font=("Microsoft JhengHei UI", 10))
        style.configure("Treeview.Heading", font=("Microsoft JhengHei UI", 10, "bold"))
    except Exception:
        pass

    toolbar = ttk.Frame(win, padding=(10, 8))
    toolbar.grid(row=0, column=0, sticky="ew")
    ttk.Label(
        toolbar,
        text=(
            f"任務 {totals['TotalTasks']} 次 ｜ 領域 {totals['TotalDomains']} 個 ｜ "
            f"新增分類 {totals['TotalAddedNewCategories']} 個（邊 {totals['TotalAddedEdges']} 條） ｜ "
            f"清整正文 {totals['TotalCleanedArticles']} 篇"
        ),
        font=("Microsoft JhengHei UI", 10, "bold"),
    ).pack(side="left")

    baseline_bar = ttk.Frame(win, padding=(10, 0, 10, 6))
    baseline_bar.grid(row=1, column=0, sticky="ew")
    legacy_note = (
        f" ｜ 另有未標記日期遺留資料夾 {totals['UndatedLegacyFolders']} 個（{totals['UndatedLegacyArticles']} 篇）"
        if totals["UndatedLegacyFolders"] else ""
    )
    ttk.Label(
        baseline_bar,
        text=(
            f"正式基準雙表：TopicTree {totals['TotalBaselineGraphNodes']} 節點 / "
            f"{totals['TotalBaselineTopicTreeEdges']} 條邊、ClassTable {totals['TotalBaselineClassTableEntries']} 條目"
            f"{legacy_note}"
        ),
    ).pack(side="left")

    notebook = ttk.Notebook(win)
    notebook.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 6))

    # Tab 1: Monthly trend table (pixel-aligned Treeview).
    _build_treeview_tab(
        notebook,
        "月份統計與累積趨勢",
        (
            ("month", "月份", 95, "center"),
            ("tasks", "任務數", 75, "e"),
            ("cats", "新增類別數", 95, "e"),
            ("edges", "新增邊數", 85, "e"),
            ("articles", "清整正文篇數", 110, "e"),
            ("cum_tasks", "累積任務數", 95, "e"),
            ("cum_cats", "累積新增類別", 110, "e"),
            ("cum_articles", "累積清整正文", 110, "e"),
            ("base_edges", "基準表該月新增邊", 130, "e"),
        ),
        [
            (
                m["Month"], m["TaskCount"], m["AddedNewCategories"], m["AddedEdges"],
                m["CleanedArticles"], m["CumulativeTasks"], m["CumulativeAddedCategories"],
                m["CumulativeCleanedArticles"], m["BaselineTopicTreeEdgesInMonth"],
            )
            for m in report["ByMonth"]
        ],
        dpi_scale,
    )

    # Tab 2: Domain breakdown table (pixel-aligned Treeview).
    _build_treeview_tab(
        notebook,
        "領域別統計",
        (
            ("domain", "領域", 170, "w"),
            ("tasks", "任務數", 80, "e"),
            ("topics", "主題數", 80, "e"),
            ("cats", "新增類別數", 105, "e"),
            ("edges", "新增邊數", 95, "e"),
            ("articles", "清整正文篇數", 120, "e"),
            ("share", "正文佔比 (%)", 110, "e"),
        ),
        [
            (
                d["Domain"], d["TaskCount"], d["TopicCount"], d["AddedNewCategories"],
                d["AddedEdges"], d["CleanedArticles"], f"{d['ArticleSharePct']:.2f}%",
            )
            for d in report["ByDomain"]
        ],
        dpi_scale,
    )

    # Tab 3: Per-task persistent list (pixel-aligned Treeview).
    _build_treeview_tab(
        notebook,
        "逐次任務持久化清單",
        (
            ("date", "更新日期", 95, "center"),
            ("domain", "領域", 120, "w"),
            ("topic", "主題", 300, "w"),
            ("cats", "新增類別", 85, "e"),
            ("edges", "新增邊", 75, "e"),
            ("articles", "清整正文", 85, "e"),
            ("cum_cats", "累積類別", 85, "e"),
            ("cum_articles", "累積正文", 85, "e"),
            ("source", "來源", 115, "center"),
        ),
        [
            (
                t["TaskDate"], t["Domain"], t["Topic"], t["AddedNewCategories"],
                t["AddedEdges"], t["CleanedArticles"], t["CumulativeAddedCategories"],
                t["CumulativeCleanedArticles"], t["Source"],
            )
            for t in report["Tasks"]
        ],
        dpi_scale,
    )

    # Optional Tab: Undated legacy folders.
    if report["UndatedLegacyFolders"]:
        _build_treeview_tab(
            notebook,
            "未標記日期遺留資料夾",
            (
                ("domain", "領域", 140, "w"),
                ("path", "歸檔路徑", 440, "w"),
                ("articles", "清整正文篇數", 120, "e"),
                ("labels", "涵蓋分類數", 110, "e"),
            ),
            [
                (item["Domain"], item["Path"], item["CleanedArticles"], item["CoveredLabelCount"])
                for item in report["UndatedLegacyFolders"]
            ],
            dpi_scale,
        )

    h = report.get("ADAEHistory")
    if h is not None:
        _build_treeview_tab(
            notebook, "ADAE 歷史（紀錄統計）",
            (("month", "月份", 100, "center"), ("urls", "唯一網址", 100, "e"),
             ("reuse", "重用", 90, "e"), ("crawl", "爬蟲工作", 100, "e"),
             ("skip", "未抓取", 90, "e"), ("rate", "重用率", 100, "e")),
            [(m["Month"], m["ReportedUniqueUrls"], m["ReportedReusedUrls"],
              m["ReportedCrawlerUrls"], m["ReportedNotFetchedUrls"],
              "無資料" if m["ReuseRatePct"] is None else f"{m['ReuseRatePct']:.2f}%")
             for m in h["ByMonth"]], dpi_scale)
        _build_treeview_tab(
            notebook, "ADAE 正文來源 AI（自述）",
            (("service", "AI 服務", 240, "w"), ("reuse", "重用網址數", 150, "e")),
            [(m["AIService"], m["ReportedReusedUrls"]) for m in h["ByAIService"]], dpi_scale)
        _build_treeview_tab(
            notebook, "ADAE 紀錄可用性（未驗證雜湊）",
            (("status", "紀錄狀態", 400, "w"), ("tasks", "任務數", 100, "e")),
            list(h["TaskEvidenceStatusCounts"].items()), dpi_scale)
        _build_treeview_tab(
            notebook, "Stage1 交付解析（歸檔）",
            (("date", "日期", 100, "center"), ("topic", "主題", 200, "w"),
             ("status", "紀錄狀態", 120, "w"), ("source", "來源 TXT", 90, "e"),
             ("native", "直接接受", 90, "e"), ("compat", "相容接受", 90, "e"),
             ("reject", "拒絕", 80, "e"), ("nativepct", "原始接受率 %", 120, "e"),
             ("compatpct", "相容後接受率 %", 130, "e")),
            [(task["TaskDate"], task["Topic"], *_task_delivery(task))
             for task in report.get("Tasks", [])], dpi_scale)

        note, tables = _model_comparison(report)
        for heading, columns, rows in tables:
            _build_treeview_tab(notebook, heading, columns, rows, dpi_scale, note=note)

    # Raw Markdown Tab (selectable & copyable).
    md_pane = ttk.Frame(notebook, padding=6)
    md_pane.columnconfigure(0, weight=1)
    md_pane.rowconfigure(0, weight=1)
    text = tk.Text(md_pane, wrap="none", font=("Consolas", 10), padx=6, pady=6, spacing1=1, spacing3=2)
    vbar = ttk.Scrollbar(md_pane, orient="vertical", command=text.yview)
    hbar = ttk.Scrollbar(md_pane, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
    text.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")
    copy_all = configure_readonly_copyable_text(text, win)
    text.insert("1.0", markdown_text)
    notebook.add(md_pane, text="Markdown 原文（可複製）")

    status = tk.StringVar(
        master=win,
        value="唯讀統計完成；可切換對齊表格分頁、點「瀏覽器美觀檢閱」（記憶體快取），或匯出 Excel CSV／Markdown／HTML。",
    )
    ttk.Label(win, textvariable=status, padding=(10, 0, 10, 8)).grid(row=3, column=0, sticky="w")

    def copy_report():
        copy_all()
        status.set("已複製整份 KPI Markdown 報表至剪貼簿。")

    def preview_in_browser():
        try:
            url = open_html_in_browser(html_text)
        except (OSError, ValueError) as exc:
            messagebox.showerror("瀏覽器檢閱失敗", f"無法啟動記憶體檢閱預覽：{exc}", parent=win)
            return
        status.set(f"已於記憶體快取產製美觀 HTML 報表並呼叫瀏覽器開啟：{url}")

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

    def export_html():
        target = filedialog.asksaveasfilename(
            parent=win,
            title="匯出 KPI 美觀報表 (HTML)",
            defaultextension=".html",
            initialfile="ATEI_KPI歷史統計報表.html",
            filetypes=[("HTML 網頁報表", "*.html")],
        )
        if not target:
            return
        try:
            resolved = validate_export_destination(
                target, archive_root=effective_root, base_tree=base_tree, base_class=base_class
            )
            resolved.write_text(html_text, encoding="utf-8")
        except (OSError, ValueError) as exc:
            messagebox.showerror("匯出失敗", f"無法寫入檔案：{exc}", parent=win)
            return
        status.set(f"已匯出 HTML 美觀報表：{resolved}")
        messagebox.showinfo("匯出完成", f"已匯出 HTML 美觀報表（可用瀏覽器開啟或列印成 PDF）：\n{resolved}", parent=win)

    ttk.Button(toolbar, text="瀏覽器美觀檢閱", command=preview_in_browser).pack(side="right", padx=4)
    ttk.Button(toolbar, text="匯出 HTML…", command=export_html).pack(side="right", padx=4)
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
    parser.add_argument("--format", choices=("markdown", "json", "csv", "html"), default="markdown")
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
    elif args.format == "html":
        print(render_kpi_html(report), end="")
    else:
        print(render_kpi_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
