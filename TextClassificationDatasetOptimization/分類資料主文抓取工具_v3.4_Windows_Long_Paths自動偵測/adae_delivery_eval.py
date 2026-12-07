"""Delivery KPI from the production Stage1 parser; no network or inferred AI billing."""
from decimal import Decimal, InvalidOperation
import argparse
import json
from pathlib import Path
import re
import sys
import zipfile

RECEIPT_NAME = "Stage1交付評估.json"
SCOPE = "SOURCE_TXT_PARSER_ACCEPTANCE_NOT_SEMANTIC_QUALITY"


def delivery_metrics(total, sources, native, compatible, *, executable):
    if not 0 <= native + compatible <= sources <= total:
        raise ValueError("inconsistent source acceptance counters")
    def rate(n):
        return round(100*n/sources, 2) if sources else None
    return {"SchemaVersion":1, "Scope":SCOPE, "TotalTxt":total,
            "SourceTxt":sources, "NativeAccepted":native, "CompatibilityAccepted":compatible,
            "RejectedSourceTxt":sources-native-compatible, "AncillaryTxt":total-sources,
            "NativeAcceptancePct":rate(native),
            "PostCompatibilityAcceptancePct":rate(native+compatible),
            "BatchExecutable":executable}


def evaluate_source(path, read_entries):
    """Use the real parser, even when the batch is blocked. Early fatal failures
    have no complete counters; never report a partial scan as 0% or 100%."""
    evidence = {}
    try:
        read_entries(path, delivery_observation=evidence)
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile):
        if not evidence:
            return {"Status":"UNAVAILABLE", "Reason":"SOURCE_PARSE_ABORTED",
                    "Scope":SCOPE}
        return {"Status":"BATCH_BLOCKED", **evidence}
    return {"Status":"MEASURED", **evidence}


def cost_metrics(quota, unit, qualified_count, elapsed_seconds=None):
    """Operator supplied cost and qualified-document count, never infer from ZIP."""
    if quota is None and unit is None and qualified_count is None and elapsed_seconds is None:
        return {"Status":"UNRECORDED"}
    if (quota is None) != (unit is None):
        raise ValueError("quota and unit must be supplied together")
    if unit is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./%-]{0,39}",unit):
        raise ValueError("invalid quota unit")
    def number(value):
        if value is None:
            return None
        if len(str(value))>40:
            raise ValueError("cost value too long")
        try:
            n=Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError("invalid numeric observation") from exc
        if not n.is_finite() or n<0 or n>Decimal("1e12") or n.as_tuple().exponent < -6:
            raise ValueError("numeric observation out of range")
        return n
    q,elapsed=number(quota),number(elapsed_seconds)
    if qualified_count is not None and (type(qualified_count) is not int or not 0<=qualified_count<=1_000_000):
        raise ValueError("invalid qualified count")
    def ratio(n):
        return str((n/qualified_count).quantize(Decimal("0.000001"))) if n is not None and qualified_count else None
    return {"Status":"OPERATOR_REPORTED_NOT_VERIFIED", "QuotaConsumed":str(q) if q is not None else None,
            "QuotaUnit":unit, "Stage3QualifiedDocuments":qualified_count,
            "ElapsedSeconds":str(elapsed) if elapsed is not None else None,
            "QuotaPerQualifiedDocument":ratio(q), "SecondsPerQualifiedDocument":ratio(elapsed)}


def run_observation(service=None, model=None, reasoning=None, elapsed=None, quota=None, unit=None):
    """Optional Stage1 task observation; never infer identity or billing."""
    values = (service, model, reasoning, elapsed, quota, unit)
    if all(v is None for v in values):
        return None
    for value in (service, model):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9 .+_-]{0,78}[A-Za-z0-9+])?", value):
            raise ValueError("AI 服務與模型須同時提供有效名稱")
    if reasoning is not None and (not isinstance(reasoning,str) or
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9 .+_-]{0,38}[A-Za-z0-9+])?",reasoning)):
        raise ValueError("無效推理等級")
    cost=cost_metrics(quota,unit,None,elapsed)
    return {"Scope":"OPERATOR_REPORTED_STAGE1_NOT_VERIFIED", "AIService":service,
            "Model":model, "Reasoning":reasoning,
            "ElapsedSeconds":cost.get("ElapsedSeconds"),
            "QuotaConsumed":cost.get("QuotaConsumed"), "QuotaUnit":unit}


def add_run_arguments(parser):
    parser.add_argument("--ai-service", help="Stage1 AI 服務（選填）")
    parser.add_argument("--ai-model", help="Stage1 AI 模型（選填）")
    parser.add_argument("--ai-reasoning", help="Stage1 推理等級（選填）")
    parser.add_argument("--ai-elapsed-seconds", help="Stage1 實際耗時秒數（選填）")
    parser.add_argument("--ai-quota", help="Stage1 實際額度消耗（選填）")
    parser.add_argument("--ai-quota-unit", help="實際額度單位（選填）")


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--service",required=True)
    parser.add_argument("--model",required=True)
    parser.add_argument("--quota")
    parser.add_argument("--unit")
    parser.add_argument("--qualified-count",type=int)
    parser.add_argument("--elapsed-seconds")
    args=parser.parse_args(argv)
    for label in (args.service,args.model):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .+_-]{0,78}",label):
            parser.error("service/model must be a bounded explicit English name")
    try:
        cost=cost_metrics(args.quota,args.unit,args.qualified_count,args.elapsed_seconds)
    except ValueError as exc:
        parser.error(str(exc))
    from scrape_articles import read_entries
    report=evaluate_source(args.source,read_entries)
    print(json.dumps({"AIService":args.service,"Model":args.model,
                      "IdentityScope":"OPERATOR_REPORTED", "Delivery":report,"Cost":cost},
                     ensure_ascii=False,indent=2))
    return 0 if report["Status"]=="MEASURED" else 2


if __name__=="__main__":
    raise SystemExit(main())
