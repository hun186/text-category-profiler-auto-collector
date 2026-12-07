"""Historical ADAE report statistics, not a replay of the Stage 1/2 byte audit."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import io
import os
from pathlib import Path
import stat
import zipfile
import zlib
import struct

from taxonomy_review.adae_provenance_audit import ADAE_FIELDS, REQUIRED, RECORD, SHA, _relative
from taxonomy_review.ai_service import STANDARD_SERVICES, validate_service
from taxonomy_review import adae_delivery_history as delivery
from taxonomy_review.adae_domain_observations import DomainObservations, aggregate_domain_observations
from taxonomy_review.adae_trial_history import FIELD, TrialObservations, aggregate_trials
from taxonomy_review.task_zip_plan import (
    ImportPlanError, MAX_ARCHIVE_BYTES, MAX_ENTRIES, _inventory_open, _label, _parts,
)

MAX_REPORT_BYTES = 16_000_000
MAX_HISTORY_REPORT_BYTES = 64_000_000
MAX_HISTORY_ARCHIVES = 1000
METHODS = ("Stage1Reuse", "Stage2Crawler", "NotFetched")
# Historical crawler accepts case variants; normalize for reporting only.
_SERVICE_DISPLAY = {name.casefold(): name for name in (*STANDARD_SERVICES, "Antigravity")}
SCOPE = "ARCHIVED_STAGE2_REPORT_ONLY_NO_SOURCE_OR_BODY_HASH_VERIFICATION"


def unavailable(reason):
    return {"Status": "UNAVAILABLE", "Reason": reason, "Scope": SCOPE,
            "SourceHashesVerified": False, "BodyHashesVerified": False,
            "IdentityVerified": False}


def parse_report(raw, *, trial_observer=None):
    if len(raw) > MAX_REPORT_BYTES:
        raise ImportPlanError("ADAE history report exceeds byte budget")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    if not set(header) & set(ADAE_FIELDS):
        return unavailable("LEGACY_NO_ADAE_FIELDS")
    if len(set(header)) != len(header) or not set(REQUIRED) <= set(header):
        raise ImportPlanError("incomplete or duplicate ADAE history fields")
    urls = {}
    observations = DomainObservations("擷取方法" in header)
    trials = TrialObservations(FIELD in header)
    output_paths = set()
    rows = 0
    for row in reader:
        rows += 1
        if rows > MAX_ENTRIES or None in row or any(v is None or "\x00" in v for v in row.values()):
            raise ImportPlanError("malformed or oversized ADAE history report")
        method, status, url = row["正文取得方式"], row["狀態"], row["原文連結"]
        if method not in METHODS or status not in ("成功", "失敗") or not url.strip():
            raise ImportPlanError("invalid acquisition method, status or URL")
        service = ""
        if method == "Stage1Reuse":
            if (status != "成功" or row["正文決策"] != "STAGE1_REUSE"
                    or _relative(row["重用來源元素據檔"]) is None
                    or not SHA.fullmatch(row["重用來源SHA256"])):
                raise ImportPlanError("invalid reported reuse record")
            recorded = row["正文來源AI"]
            service = (validate_service(_SERVICE_DISPLAY.get(recorded.casefold(), recorded))
                       if recorded else "Unrecorded")
        elif any(row[k] for k in ("重用來源元素據檔", "重用來源SHA256", "正文來源AI")):
            raise ImportPlanError("unexpected reuse metadata")
        if method == "NotFetched" and status != "失敗":
            raise ImportPlanError("not-fetched row claims success")
        if status == "成功":
            out = _relative(row["輸出檔"])
            if (out is None or not SHA.fullmatch(row["正文SHA256"]) or out.casefold() in output_paths
                    or _label(tuple(out.split("/"))) != row["類別"]):
                raise ImportPlanError("invalid or duplicate reported output path")
            output_paths.add(out.casefold())
        elif row["輸出檔"] or row["正文SHA256"]:
            raise ImportPlanError("failed row has output metadata")
        key = (method, status, service)
        if urls.setdefault(url, key) != key:
            raise ImportPlanError("conflicting acquisition claims for one URL")
        if method == "Stage2Crawler":
            observations.add(url, status, row.get("擷取方法", ""))
        trials.add(url, method, row.get(FIELD, ""))
    if trial_observer is not None:
        # Only after all required rows have been validated. No report changes.
        trial_observer(urls.keys(), trials.urls)
    counts = Counter(v[0] for v in urls.values())
    services = Counter(v[2] for v in urls.values() if v[0] == "Stage1Reuse")
    return {"Status": "REPORT_AVAILABLE", "Scope": SCOPE,
            "SourceHashesVerified": False, "BodyHashesVerified": False, "IdentityVerified": False,
            "ReportedUniqueUrls": len(urls), "ReportedReusedUrls": counts["Stage1Reuse"],
            "ReportedCrawlerUrls": counts["Stage2Crawler"],
            "ReportedNotFetchedUrls": counts["NotFetched"],
            "ReportedSuccessfulCrawlerUrls": sum(v[:2] == ("Stage2Crawler", "成功") for v in urls.values()),
            "ReportedOutputRows": len(output_paths),
            "ReportedReuseByAIService": dict(sorted(services.items())),
            "DomainObservations": observations.result(),
            "EngineTrialHistory": trials.result()}


def read_archived_report(path, budget, *, trial_observer=None):
    """Read only a bounded result CSV, never extract articles or assert hash validation."""
    if budget["archives"] >= MAX_HISTORY_ARCHIVES or budget["bytes"] >= MAX_HISTORY_REPORT_BYTES:
        return unavailable("HISTORY_SCAN_BUDGET_EXHAUSTED")
    budget["archives"] += 1
    try:
        path = Path(path)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            return unavailable("NOT_REGULAR_ARCHIVE")
        with path.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_ARCHIVE_BYTES:
                return unavailable("ARCHIVE_SIZE_OR_TYPE_UNSUPPORTED")
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                return unavailable("ARCHIVE_CHANGED")
            # Bound central-directory size and declared member count before ZipFile
            # allocates its member table. Reject multi-disk / unsupported directory.
            end = zipfile._EndRecData(handle)
            if end is None:
                return unavailable("INVALID_ZIP")
            if end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ENTRIES or end[zipfile._ECD_SIZE] > MAX_REPORT_BYTES:
                return unavailable("CENTRAL_DIRECTORY_BUDGET_EXCEEDED")
            with zipfile.ZipFile(handle) as zf:
                if not zf.infolist():
                    return unavailable("MISSING_RESULT_REPORT")
                _inventory_open(zf)
                reports = [item for item in zf.infolist()
                           if not item.is_dir() and _parts(item)[-1] == RECORD
                           and _label(_parts(item)) is None]
                if len(reports) != 1:
                    return unavailable("MISSING_RESULT_REPORT" if not reports else "AMBIGUOUS_RESULT_REPORT")
                item = reports[0]
                if item.file_size > MAX_REPORT_BYTES or budget["bytes"] + item.file_size > MAX_HISTORY_REPORT_BYTES:
                    return unavailable("REPORT_BYTE_BUDGET_EXCEEDED")
                budget["bytes"] += item.file_size
                with zf.open(item) as stream:
                    raw = stream.read(item.file_size + 1)
                if len(raw) != item.file_size:
                    return unavailable("REPORT_SIZE_MISMATCH")
                receipt = {"Status":"UNRECORDED"}
                optional = [i for i in zf.infolist() if not i.is_dir()
                            and _parts(i)[-1] == delivery.NAME and _label(_parts(i)) is None]
                if optional:
                    receipt = {"Status":"INVALID"}
                    if (len(optional)==1 and optional[0].file_size<=delivery.MAX_BYTES
                            and budget["bytes"]+optional[0].file_size<=MAX_HISTORY_REPORT_BYTES):
                        budget["bytes"]+=optional[0].file_size
                        try:
                            with zf.open(optional[0]) as stream:
                                data=stream.read(delivery.MAX_BYTES+1)
                            if len(data)==optional[0].file_size:
                                receipt=delivery.parse_delivery(data)
                        except (ValueError, TypeError, UnicodeError, OSError, RuntimeError,
                                EOFError, zipfile.BadZipFile, zlib.error, RecursionError):
                            pass
            after = os.fstat(handle.fileno())
            if (after.st_size, after.st_mtime_ns) != (opened.st_size, opened.st_mtime_ns):
                return unavailable("ARCHIVE_CHANGED")
        result = parse_report(raw, trial_observer=trial_observer)
        if result['Status'] == 'REPORT_AVAILABLE':
            result['DeliveryEvaluation'] = receipt
        return result
    except (OSError, ValueError, RuntimeError, EOFError, UnicodeError, zipfile.BadZipFile,
            csv.Error, NotImplementedError, zlib.error, struct.error) as exc:
        return {**unavailable("REPORT_INVALID"), "Detail": str(exc)}


def aggregate(tasks):
    """Sum per-task unique-URL counts; the same URL in two tasks counts twice."""
    keys = ("ReportedUniqueUrls", "ReportedReusedUrls", "ReportedCrawlerUrls",
            "ReportedNotFetchedUrls", "ReportedSuccessfulCrawlerUrls", "ReportedOutputRows")
    totals = dict.fromkeys(keys, 0)
    months = defaultdict(lambda: dict.fromkeys(keys, 0))
    services = Counter()
    statuses = Counter()
    domain_reports = []
    trial_reports = []
    delivery_items = []
    for task in tasks:
        item = task.get("ADAEHistory", unavailable("NO_ARCHIVED_STAGE2"))
        statuses[item["Status"] if item["Status"] == "REPORT_AVAILABLE" else item["Reason"]] += 1
        if item["Status"] != "REPORT_AVAILABLE":
            continue
        for key in keys:
            totals[key] += item[key]
            months[task["Month"]][key] += item[key]
        services.update(item["ReportedReuseByAIService"])
        domain_reports.append(item.get("DomainObservations"))
        trial_reports.append(item.get("EngineTrialHistory"))
        delivery_items.append(item.get("DeliveryEvaluation"))
    def rate(row):
        n = row["ReportedUniqueUrls"]
        return round(100 * row["ReportedReusedUrls"] / n, 2) if n else None
    return {"Scope": SCOPE, "SourceHashesVerified": False, "BodyHashesVerified": False,
            "IdentityVerified": False, "TasksWithReports": statuses["REPORT_AVAILABLE"],
            "TasksWithoutReports": len(tasks) - statuses["REPORT_AVAILABLE"],
            "TaskEvidenceStatusCounts": dict(sorted(statuses.items())),
            "Totals": {**totals, "ReuseRatePct": rate(totals)},
            "ByMonth": [{"Month": m, **v, "ReuseRatePct": rate(v)} for m, v in sorted(months.items())],
            "ByAIService": [{"AIService": name, "ReportedReusedUrls": count}
                            for name, count in sorted(services.items())],
            "DomainObservations": aggregate_domain_observations(domain_reports),
            "EngineTrialHistory": aggregate_trials(trial_reports),
            "DeliveryEvaluation": delivery.aggregate_delivery(delivery_items)}
