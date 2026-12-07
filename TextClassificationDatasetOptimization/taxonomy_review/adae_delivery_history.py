"""Read optional Stage1 delivery receipts, not independently verified source evidence."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import json
import re

NAME = "Stage1交付評估.json"
MAX_BYTES = 8192
SCOPE = "SOURCE_TXT_PARSER_ACCEPTANCE_NOT_SEMANTIC_QUALITY"
COUNTS = ("TotalTxt","SourceTxt","NativeAccepted","CompatibilityAccepted","RejectedSourceTxt","AncillaryTxt")

V15_SCOPE = "V15_STRUCTURAL_CONTRACT_NOT_PARSER_ACCEPTANCE_OR_SEMANTIC_QUALITY"
V15_STATUSES = ("PASS","NONCONFORMING_ROWS","NONCONFORMING_HEADER","NONCONFORMING_MANIFEST","UNAVAILABLE")
V15_FIELDS = {"Scope","Status","HeaderStatus","SourceTxt","ManifestRows","CompliantSourceTxt","ContractCompliancePct","Issues"}

def validate_v15(v, parser_sources):
    if not isinstance(v,dict) or set(v)!=V15_FIELDS or v["Scope"]!=V15_SCOPE or v["Status"] not in V15_STATUSES or v["HeaderStatus"] not in ("PASS","FAIL","UNAVAILABLE"):
        raise ValueError("invalid V15 receipt")
    issues=v["Issues"]
    if (not isinstance(issues,dict) or len(issues)>64 or any(
            not isinstance(k,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}",k)
            or type(n) is not int or not 1<=n<=40000 for k,n in issues.items())):
        raise ValueError("invalid V15 issues")
    s,m,g,p=(v[k] for k in ("SourceTxt","ManifestRows","CompliantSourceTxt","ContractCompliancePct"))
    if any(n is not None and (type(n) is not int or not 0<=n<=20000) for n in (s,m,g)):
        raise ValueError("invalid V15 counts")
    if s is not None and s!=parser_sources:
        raise ValueError("V15 source count disagrees with parser")
    status=v["Status"]
    if status in ("PASS","NONCONFORMING_ROWS"):
        if s is None or m is None or g is None or g>min(s,m) or v["HeaderStatus"]!="PASS":
            raise ValueError("invalid V15 measured counts")
        expected=round(100*g/s,2) if s else None
        if (p is not None and type(p) not in (float,int)) or p!=expected:
            raise ValueError("invalid V15 rate")
        if status=="PASS" and (not s or s!=m or s!=g or issues):
            raise ValueError("invalid V15 pass")
        if status=="NONCONFORMING_ROWS" and s and not issues:
            raise ValueError("missing V15 row issues")
    else:
        if any(n is not None for n in (m,g,p)) or not issues:
            raise ValueError("invalid unmeasured V15 counts")
        if status=="NONCONFORMING_HEADER" and v["HeaderStatus"]!="FAIL":
            raise ValueError("invalid V15 header")
        if status=="NONCONFORMING_MANIFEST" and v["HeaderStatus"]!="UNAVAILABLE":
            raise ValueError("invalid V15 manifest")
    return dict(v)

def aggregate_contract(items):
    status=Counter()
    sources=good=measured=0
    for item in items:
        item=item or {}
        v=item.get("V15Contract")
        state=item.get("V15ContractStatus","UNRECORDED")
        if state!="REPORTED" or v is None:
            status[state]+=1
            continue
        status[v["Status"]]+=1
        if v["Status"] in ("PASS","NONCONFORMING_ROWS"):
            measured+=1
            sources+=v["SourceTxt"]
            good+=v["CompliantSourceTxt"]
    known=sum(status[k] for k in ("PASS","NONCONFORMING_ROWS","NONCONFORMING_HEADER","NONCONFORMING_MANIFEST"))
    return {"Scope":"ARCHIVED_V15_STRUCTURAL_RECEIPTS_NOT_INDEPENDENTLY_VERIFIED",
            "StatusCounts":dict(sorted(status.items())), "MeasuredTasks":measured,
            "DeterminatePackageTasks":known, "CompliantPackageTasks":status["PASS"],
            "PackageCompliancePct":round(100*status["PASS"]/known,2) if known else None,
            "MeasuredSourceTxt":sources,"CompliantSourceTxt":good,
            "ContractCompliancePct":round(100*good/sources,2) if sources else None}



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
            or v["SchemaVersion"] not in (1,2,3)
            or set(v)!=(required|({1:set(),2:{"AIObservation"},3:{"AIObservation","V15Contract"}}[v["SchemaVersion"]]))
            or v["Scope"]!=SCOPE or v["BatchExecutable"] is not True):
        raise ValueError("invalid delivery receipt")
    if any(type(v[k]) is not int or not 0<=v[k]<=20000 for k in COUNTS):
        raise ValueError("invalid delivery counts")
    t,s,n,c,r,a=(v[k] for k in COUNTS)
    if t!=s+a or s!=n+c+r or n+c==0:
        raise ValueError("inconsistent delivery counts")
    result={"Status":"REPORTED", **{k:v[k] for k in COUNTS}}
    if v["SchemaVersion"] in (2,3) and (v["SchemaVersion"]==2 or v["AIObservation"] is not None):
        # Invalid optional attribution must not destroy valid delivery counts.
        try:
            result["AIObservation"]=validate_observation(v["AIObservation"])
            result["AIObservationStatus"]="REPORTED"
        except (ValueError, TypeError):
            result["AIObservationStatus"]="INVALID"
    if v["SchemaVersion"]==3:
        try:
            result["V15Contract"]=validate_v15(v["V15Contract"],s)
            result["V15ContractStatus"]="REPORTED"
        except (ValueError,TypeError):
            result["V15ContractStatus"]="INVALID"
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
        g.setdefault("ContractItems",[]).append(item)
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
            "V15Contract":aggregate_contract(g["ContractItems"]),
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
            "V15Contract":aggregate_contract(items),
            "NativeAcceptancePct":round(100*totals["NativeAccepted"]/s,2) if s else None,
            "PostCompatibilityAcceptancePct":round(100*(totals["NativeAccepted"]+totals["CompatibilityAccepted"])/s,2) if s else None}
