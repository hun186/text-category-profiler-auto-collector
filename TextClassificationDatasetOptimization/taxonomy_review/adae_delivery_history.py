"""Read optional Stage1 delivery receipts, not independently verified source evidence."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import json
import re

NAME = "Stage1交付評估.json"
MAX_BYTES = 8192
SCOPE = "SOURCE_TXT_PARSER_ACCEPTANCE_NOT_SEMANTIC_QUALITY"
COUNTS = ("TotalTxt","SourceTxt","NativeAccepted","CompatibilityAccepted","RejectedSourceTxt","AncillaryTxt")


def validate_observation(v):
    keys={"Scope","AIService","Model","Reasoning","ElapsedSeconds","QuotaConsumed","QuotaUnit"}
    if not isinstance(v,dict) or set(v)!=keys or v["Scope"]!="OPERATOR_REPORTED_STAGE1_NOT_VERIFIED":
        raise ValueError("invalid AI observation")
    def name(value,max_inner):
        return isinstance(value,str) and bool(re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9 .+_-]{0,"+str(max_inner)+r"}[A-Za-z0-9+])?",value))
    if not name(v["AIService"],78) or not name(v["Model"],78):
        raise ValueError("invalid AI identity")
    if v["Reasoning"] is not None and not name(v["Reasoning"],38):
        raise ValueError("invalid reasoning level")
    q,u=v["QuotaConsumed"],v["QuotaUnit"]
    if (q is None)!=(u is None) or (u is not None and
            (not isinstance(u,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./%-]{0,39}",u))):
        raise ValueError("invalid quota unit")
    for k in ("ElapsedSeconds","QuotaConsumed"):
        x=v[k]
        if x is None:
            continue
        if not isinstance(x,str) or len(x)>40:
            raise ValueError("invalid numeric observation")
        try:
            n=Decimal(x)
        except InvalidOperation as exc:
            raise ValueError("invalid numeric observation") from exc
        if not n.is_finite() or n<0 or n>Decimal("1e12") or n.as_tuple().exponent < -6:
            raise ValueError("numeric observation out of range")
    return dict(v)


def parse_delivery(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:
                raise ValueError("duplicate field")
            out[k]=v
        return out
    if len(raw)>MAX_BYTES:
        raise ValueError("delivery receipt too large")
    v=json.loads(raw,object_pairs_hook=unique)
    required=set(COUNTS)|{"SchemaVersion","Scope","NativeAcceptancePct",
                          "PostCompatibilityAcceptancePct","BatchExecutable"}
    if (not isinstance(v,dict) or type(v.get("SchemaVersion")) is not int
            or v["SchemaVersion"] not in (1,2)
            or set(v)!=(required|({"AIObservation"} if v["SchemaVersion"]==2 else set()))
            or v["Scope"]!=SCOPE or v["BatchExecutable"] is not True):
        raise ValueError("invalid delivery receipt")
    if any(type(v[k]) is not int or not 0<=v[k]<=20000 for k in COUNTS):
        raise ValueError("invalid delivery counts")
    t,s,n,c,r,a=(v[k] for k in COUNTS)
    if t!=s+a or s!=n+c+r or n+c==0:
        raise ValueError("inconsistent delivery counts")
    result={"Status":"REPORTED", **{k:v[k] for k in COUNTS}}
    if v["SchemaVersion"]==2:
        # Invalid optional attribution must not destroy valid delivery counts.
        try:
            result["AIObservation"]=validate_observation(v["AIObservation"])
            result["AIObservationStatus"]="REPORTED"
        except (ValueError, TypeError):
            result["AIObservationStatus"]="INVALID"
    return result


def aggregate_models(items):
    groups={}
    status=Counter()
    for item in items:
        item=item or {}
        o=item.get("AIObservation")
        state=item.get("AIObservationStatus","UNRECORDED")
        status[state]+=1
        if item.get("Status")!="REPORTED" or state!="REPORTED" or o is None:
            continue
        key=(o["AIService"],o["Model"],o["Reasoning"] or "")
        g=groups.setdefault(key,{"Tasks":0,"SourceTxt":0,"NativeAccepted":0,
            "CompatibilityAccepted":0,"ElapsedReportedTasks":0,"ElapsedSecondsTotal":Decimal(0),
            "TimedNativeAccepted":0,"QuotaByUnit":defaultdict(lambda:{"ReportedTasks":0,"Total":Decimal(0),"NativeAccepted":0})})
        g["Tasks"]+=1
        for k in ("SourceTxt","NativeAccepted","CompatibilityAccepted"):
            g[k]+=item[k]
        if o["ElapsedSeconds"] is not None:
            g["ElapsedReportedTasks"]+=1
            g["ElapsedSecondsTotal"]+=Decimal(o["ElapsedSeconds"])
            g["TimedNativeAccepted"]+=item["NativeAccepted"]
        if o["QuotaConsumed"] is not None:
            q=g["QuotaByUnit"][o["QuotaUnit"]]
            q["ReportedTasks"]+=1
            q["Total"]+=Decimal(o["QuotaConsumed"])
            q["NativeAccepted"]+=item["NativeAccepted"]
    def rate(count, denominator, factor=1):
        return str(round(Decimal(count)*factor/denominator, 2)) if denominator>0 else None
    rows=[]
    for (service,model,reasoning),g in sorted(groups.items()):
        n=g["SourceTxt"]
        rows.append({"AIService":service,"Model":model,"Reasoning":reasoning or None,
            **{k:g[k] for k in ("Tasks","SourceTxt","NativeAccepted","CompatibilityAccepted","ElapsedReportedTasks")},
            "NativeAcceptancePct":round(100*g["NativeAccepted"]/n,2) if n else None,
            "PostCompatibilityAcceptancePct":round(100*(g["NativeAccepted"]+g["CompatibilityAccepted"])/n,2) if n else None,
            "ElapsedSecondsTotal":str(g["ElapsedSecondsTotal"]) if g["ElapsedReportedTasks"] else None,
            "TimedNativeAccepted":g["TimedNativeAccepted"],
            "NativeAcceptedPerMinute":rate(g["TimedNativeAccepted"],g["ElapsedSecondsTotal"],60),
            "QuotaByUnit":[{"Unit":u,"ReportedTasks":q["ReportedTasks"],"Total":str(q["Total"]),
                            "NativeAccepted":q["NativeAccepted"],
                            "NativeAcceptedPerUnit":rate(q["NativeAccepted"],q["Total"])}
                           for u,q in sorted(g["QuotaByUnit"].items())]})
    return {"Scope":"OPERATOR_REPORTED_ARCHIVED_TASKS_NOT_BILLING_OR_QUALITY_VERIFIED",
            "StatusCounts":dict(sorted(status.items())),"ByModel":rows}


def aggregate_delivery(items):
    items=list(items)
    status=Counter()
    totals=dict.fromkeys(COUNTS,0)
    for item in items:
        item=item or {"Status":"UNRECORDED"}
        status[item["Status"]]+=1
        if item["Status"]=="REPORTED":
            for k in COUNTS:
                totals[k]+=item[k]
    s=totals["SourceTxt"]
    return {"Scope":"ARCHIVED_PARSER_RECEIPTS_NOT_INDEPENDENTLY_VERIFIED",
            "StatusCounts":dict(sorted(status.items())),**totals,
            "ModelObservations":aggregate_models(items),
            "NativeAcceptancePct":round(100*totals["NativeAccepted"]/s,2) if s else None,
            "PostCompatibilityAcceptancePct":round(100*(totals["NativeAccepted"]+totals["CompatibilityAccepted"])/s,2) if s else None}
