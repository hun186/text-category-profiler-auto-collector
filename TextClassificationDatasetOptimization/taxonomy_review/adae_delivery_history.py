"""Read optional Stage1 delivery receipts, not independently verified source evidence."""
from collections import Counter
import json

NAME = "Stage1交付評估.json"
MAX_BYTES = 8192
SCOPE = "SOURCE_TXT_PARSER_ACCEPTANCE_NOT_SEMANTIC_QUALITY"
COUNTS = ("TotalTxt","SourceTxt","NativeAccepted","CompatibilityAccepted","RejectedSourceTxt","AncillaryTxt")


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
    if (not isinstance(v,dict) or set(v)!=set(COUNTS)|{"SchemaVersion","Scope",
            "NativeAcceptancePct","PostCompatibilityAcceptancePct","BatchExecutable"}
            or type(v["SchemaVersion"]) is not int or v["SchemaVersion"]!=1 or v["Scope"]!=SCOPE
            or v["BatchExecutable"] is not True):
        raise ValueError("invalid delivery receipt")
    if any(type(v[k]) is not int or not 0<=v[k]<=20000 for k in COUNTS):
        raise ValueError("invalid delivery counts")
    t,s,n,c,r,a=(v[k] for k in COUNTS)
    if t!=s+a or s!=n+c+r or n+c==0:
        raise ValueError("inconsistent delivery counts")
    return {"Status":"REPORTED", **{k:v[k] for k in COUNTS}}


def aggregate_delivery(items):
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
            "NativeAcceptancePct":round(100*totals["NativeAccepted"]/s,2) if s else None,
            "PostCompatibilityAcceptancePct":round(100*(totals["NativeAccepted"]+totals["CompatibilityAccepted"])/s,2) if s else None}
