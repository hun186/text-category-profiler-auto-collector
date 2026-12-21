"""Independent V15 structural exchange-contract KPI; no crawler or data mutation."""
import argparse
from collections import Counter
import csv
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, parse_qs
import zipfile

from adae_body_contract import MAX_RECORD_BYTES, MARKERS, VERSION, parse_record
from adae_stage1_compat import BOUNDARY, LABEL, B1, PENDING, TITLE, URL, one

HEADER = ("語言","資料類型","對應底層類別","實際標註類別","來源標題","來源網站",
          "發布日期","原文／索引連結","TXT相對路徑","正文取得","正文狀態","正文總字數","核驗線索","備註")
MANIFEST = "來源清單.csv"
MAX_MEMBERS = 20_000
MAX_TOTAL = 256 * 1024 * 1024
MAX_TXT = 128 * 1024 * 1024
MAX_MANIFEST = 16 * 1024 * 1024
SCOPE = "V15_STRUCTURAL_CONTRACT_NOT_PARSER_ACCEPTANCE_OR_SEMANTIC_QUALITY"
NONBODY = ("NOT_RETRIEVED","VERIFIED_ONLY","ACCESS_RESTRICTED","RETRIEVAL_FAILED")
TYPES = {"單篇來源":"A","single source":"A",
         **{key:"B1" for key in B1},
         "搜尋結果集合":"B2","search-result collection":"B2"}
INTENDED = ("對應底層類別","Intended fine-grained label")
ACTUAL = ("實際標註類別","Actual assigned label")


def safe_path(name):
    return (bool(name) and len(name) <= 4096 and "\\" not in name
            and not re.match(r"^[A-Za-z]:",name)
            and all(part not in ("",".","..") for part in name.split("/"))
            and not any(ord(ch)<32 for ch in name))


def header_lines(text):
    lines = text.replace("\r\n","\n").replace("\r","\n").lstrip("\ufeff").split("\n")
    end = next((i for i,l in enumerate(lines) if l in BOUNDARY),len(lines))
    return lines,lines[:end]


def record_language(head, kind):
    names=("語言版本","Language version")
    index_names=("來源語言索引","Indexed source language")
    mapping={"中文":"ZH","英文":"EN","Chinese":"ZH","English":"EN"}
    def optional(keys):
        values=[m[2].strip() for line in head
                if (m:=re.fullmatch(r"([^：:]+)[：:][ \t]*(.*)",line)) and m[1] in keys]
        if not values:
            return None
        if len(values)!=1 or values[0] not in mapping:
            raise ValueError("ambiguous language metadata")
        return mapping[values[0]]
    primary=optional(names)
    if kind!="B2":
        if primary is None:
            raise ValueError("missing language metadata")
        return primary
    indexed=optional(index_names)
    if primary is None and indexed is None:
        raise ValueError("missing B2 language metadata")
    if primary is not None and indexed is not None and primary!=indexed:
        raise ValueError("conflicting B2 language metadata")
    return primary or indexed


def check_row(member, text, row):
    # This validates structural consistency only; URL authenticity, source
    # rights and actual semantic content verification remain downstream.
    lines, head = header_lines(text)
    if any(not row[key].strip() for key in HEADER[:-2]):
        raise ValueError("EMPTY_REQUIRED")
    if not head or not re.fullmatch(r"#T#\[[^\[\]\r\n]+\]",head[0]):
        raise ValueError("LABEL")
    label = LABEL.fullmatch(head[0])[1]
    folders = [LABEL.fullmatch(p) for p in member.split("/")[:-1] if p.startswith("#T#")]
    if (len(folders)!=1 or folders[0] is None or folders[0][1]!=label
            or sum(l.startswith("#T#") for l in head)!=1):
        raise ValueError("LABEL")
    try:
        kind = TYPES[one(head,("記錄類型","Record type"))]
        intended = one(head,INTENDED)
        actual = one(head,ACTUAL)
        language = record_language(head,kind)
        title = one(head,TITLE)
        domain = one(head,("來源網站","Source domain"))
        date = one(head,("發布時間","Publication date"))
        url = one(head,URL)
        state = one(head,("正文狀態","Body status"))
        retrieved = {"是":"是","yes":"是","否":"否","no":"否"}[
            one(head,("正文取得","Body retrieved"))]
    except (ValueError,KeyError):
        raise ValueError("TXT_METADATA") from None
    if kind=="B1":
        if actual not in PENDING or intended!=label:
            raise ValueError("LABEL")
        actual="待正文核驗"
    elif kind=="B2":
        if actual not in ("未完成逐篇核驗","Not individually verified") or intended!=label:
            raise ValueError("LABEL")
        actual="未完成逐篇核驗"
    elif actual!=label:
        raise ValueError("LABEL")
    if date.casefold()=="unconfirmed":
        date="未確認"
    try:
        parsed=urlsplit(url)
        if (parsed.scheme not in ("http","https") or not parsed.hostname or
                parsed.username or parsed.password or any(ch.isspace() for ch in url)):
            raise ValueError
        index=(parsed.hostname.lower() in ("bing.com","www.bing.com")
               and parsed.path.rstrip("/")=="/news/search" and bool(parse_qs(parsed.query).get("q")))
    except ValueError:
        raise ValueError("URL") from None
    if (kind=="B2")!=index:
        raise ValueError("URL_KIND")
    if kind=="A":
        try:
            body_record=parse_record(text)
        except ValueError:
            raise ValueError("A_BODY_CONTRACT") from None
        if body_record.version!=VERSION or body_record.state!=state:
            raise ValueError("A_BODY_CONTRACT")
        length=len(body_record.body)
    else:
        if (retrieved!="否" or state not in (NONBODY if kind=="B1" else ("NOT_RETRIEVED",))
                or any(l in MARKERS or l in ("正文：","正文:","Body text:") for l in lines)):
            raise ValueError("CANDIDATE_BODY_CONTRACT")
        length=0
    expected=(language,kind,intended,actual,title,domain,date,url,member,retrieved,state,str(length))
    if tuple(row[key] for key in HEADER[:12])!=expected:
        raise ValueError("CSV_TXT_MISMATCH")


def evaluate_v15(path):
    result={"Scope":SCOPE,"Status":"UNAVAILABLE","HeaderStatus":"UNAVAILABLE",
            "SourceTxt":None,"ManifestRows":None,"CompliantSourceTxt":None,
            "ContractCompliancePct":None,"Issues":{}}
    issues=Counter()
    try:
        with zipfile.ZipFile(path) as z:
            infos=z.infolist()
            if (len(infos)>MAX_MEMBERS or sum(i.file_size for i in infos)>MAX_TOTAL
                    or len({i.filename for i in infos})!=len(infos)
                    or any(not safe_path(i.filename.rstrip("/") if i.is_dir() else i.filename) for i in infos)):
                raise ValueError("ZIP_LIMIT_OR_PATH")
            txt=[i for i in infos if not i.is_dir() and i.filename.lower().endswith(".txt")]
            if sum(i.file_size for i in txt)>MAX_TXT or any(i.file_size>MAX_RECORD_BYTES for i in txt):
                raise ValueError("TXT_LIMIT")
            if z.testzip() is not None:
                raise ValueError("ZIP_CRC")
            sources={}
            for i in txt:
                try:
                    text=z.read(i).decode("utf-8-sig")
                except UnicodeError:
                    # Cannot determine whether an unreadable TXT is a source.
                    raise ValueError("TXT_ENCODING") from None
                lines,head=header_lines(text)
                if (any(l.startswith("#T#") for l in head)
                        or any(p.startswith("#T#") for p in i.filename.split("/")[:-1])):
                    sources[i.filename]=text
            result["SourceTxt"]=len(sources)
            matches=[i for i in infos if not i.is_dir() and i.filename.rsplit("/",1)[-1]==MANIFEST]
            if len(matches)!=1 or matches[0].filename!=MANIFEST or matches[0].file_size>MAX_MANIFEST:
                result["Status"]="NONCONFORMING_MANIFEST"
                issues["MANIFEST_LOCATION_OR_SIZE"]+=1
            else:
                raw=z.read(matches[0]).decode("utf-8-sig")
                reader=csv.DictReader(io.StringIO(raw,newline=""),strict=True)
                if tuple(reader.fieldnames or ())!=HEADER:
                    result.update(Status="NONCONFORMING_HEADER",HeaderStatus="FAIL")
                    issues["HEADER"]+=1
                else:
                    result["HeaderStatus"]="PASS"
                    rows={}
                    duplicate=set()
                    count=0
                    for row in reader:
                        count+=1
                        if count>MAX_MEMBERS:
                            raise ValueError("MANIFEST_LIMIT")
                        if None in row or any(v is None for v in row.values()):
                            issues["ROW_WIDTH"]+=1
                            continue
                        member=row["TXT相對路徑"]
                        if not safe_path(member) or member not in sources:
                            issues["EXTRA_OR_INVALID_PATH"]+=1
                            continue
                        if member in rows:
                            duplicate.add(member)
                            issues["DUPLICATE_ROW"]+=1
                        rows[member]=row
                    good=0
                    for member,text in sources.items():
                        if member not in rows:
                            issues["MISSING_ROW"]+=1
                            continue
                        if member in duplicate:
                            continue
                        try:
                            check_row(member,text,rows[member])
                        except ValueError as exc:
                            issues[str(exc)]+=1
                        else:
                            good+=1
                    result.update(ManifestRows=count,CompliantSourceTxt=good,
                                  ContractCompliancePct=round(100*good/len(sources),2) if sources else None,
                                  Status="PASS" if sources and not issues else "NONCONFORMING_ROWS")
    except (OSError,RuntimeError,zipfile.BadZipFile,UnicodeError,csv.Error,ValueError,NotImplementedError) as exc:
        # No partial rate and no untrusted source names or article content in receipts.
        result.update(Status="UNAVAILABLE",ManifestRows=None,
                      CompliantSourceTxt=None,ContractCompliancePct=None)
        known={"ZIP_LIMIT_OR_PATH","TXT_LIMIT","ZIP_CRC","TXT_ENCODING","MANIFEST_LIMIT"}
        reason=str(exc) if isinstance(exc,ValueError) and str(exc) in known else type(exc).__name__
        issues[reason]+=1
    result["Issues"]=dict(sorted(issues.items()))
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    a=p.parse_args(argv)
    report=evaluate_v15(a.source)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report["Status"]=="PASS" else 2


if __name__=="__main__":
    raise SystemExit(main())
