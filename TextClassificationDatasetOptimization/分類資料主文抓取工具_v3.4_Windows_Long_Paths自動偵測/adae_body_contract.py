"""ADAE-1.0 strict, offline body extraction; no semantic or rights attestation."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import re
from adae_body_quality import assess_body

VERSION = "ADAE-1.0"
MARKERS = ("<<<BODY_START>>>", "<<<BODY_END>>>", "<<<SUMMARY_START>>>", "<<<SUMMARY_END>>>")
STATES = frozenset(("NOT_RETRIEVED", "VERIFIED_ONLY", "RETRIEVED_RAW",
                    "RETRIEVED_CLEAN", "RETRIEVED_PARTIAL", "ACCESS_RESTRICTED",
                    "RETRIEVAL_FAILED"))
BODY_STATES = frozenset(("RETRIEVED_RAW", "RETRIEVED_CLEAN", "RETRIEVED_PARTIAL"))
REUSABLE = frozenset(("RETRIEVED_RAW", "RETRIEVED_CLEAN"))
MAX_RECORD_BYTES = 8 * 1024 * 1024
LEGACY_ABSENT = frozenset(("本次未保存原始正文", "Original body text not stored in this record."))


@dataclass(frozen=True)
class BodyRecord:
    header: str
    body: str = ""
    state: str = "NOT_RETRIEVED"
    version: str = "legacy"
    service: str = ""
    issue: str = ""


def _fields(lines, keys):
    return [m.group(2).strip() for line in lines
            if (m := re.fullmatch(r"([^：:]+)[：:][ \t]*(.*)", line))
            and m.group(1) in keys]


def _one(lines, keys):
    values = _fields(lines, keys)
    if len(values) != 1 or not values[0]:
        raise ValueError("ADAE: missing or duplicated " + "/".join(keys))
    return values[0]


def parse_record(text: str) -> BodyRecord:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n")
    starts = [i for i, line in enumerate(lines) if line in ("正文：", "正文:", "Body text:")]
    summaries = [i for i, line in enumerate(lines)
                 if line in ("中文分類摘要：", "中文分類摘要:", "English classification summary:",
                             "中文候選分類摘要：", "中文候選分類摘要:", "English candidate classification summary:")]
    positions = [[i for i, line in enumerate(lines) if line == marker] for marker in MARKERS]
    header_end = min(starts + summaries + [i for group in positions for i in group], default=len(lines))
    head = lines[:header_end]
    header = "\n".join(head)
    versions = _fields(head, ("格式版本", "Format version"))
    if versions or any(positions):
        if versions != [VERSION] or any(len(group) != 1 for group in positions):
            raise ValueError("ADAE: unsupported version or missing/repeated marker")
        a, b, c, d = (group[0] for group in positions)
        if not a < b < c < d or header_end != a or any(line.strip() for line in lines[b+1:c] + lines[d+1:]):
            raise ValueError("ADAE: invalid section order or unframed content")
        if _one(head, ("記錄類型", "Record type")) not in ("單篇來源", "single source"):
            raise ValueError("ADAE: framed body requires single-source A record")
        if len([line for line in head if re.fullmatch(r"#T#\[[^\r\n]+\]", line)]) != 1:
            raise ValueError("ADAE: missing or repeated category label")
        _one(head, ("原文標題", "來源標題（原文）", "來源標題(原文)", "Source title"))
        _one(head, ("原文連結", "原文／索引連結", "原文/索引連結", "原文或索引連結", "Original or index URL"))
        service = _one(head, ("AI服務", "AI service"))
        if (not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9 .+_-]{0,78}[A-Za-z0-9+])?", service)
                or "  " in service or service.casefold() == "unrecorded") :
            raise ValueError("ADAE: invalid service")
        state = _one(head, ("正文狀態", "Body status"))
        retrieved = _one(head, ("正文取得", "Body retrieved"))
        body = "\n".join(lines[a+1:b]).strip()
        if state not in STATES or retrieved not in ("是", "否", "yes", "no"):
            raise ValueError("ADAE: invalid body state")
        if (state in BODY_STATES) != (retrieved in ("是", "yes")) or bool(body) != (state in BODY_STATES):
            raise ValueError("ADAE: body/status contradiction")
        if body in LEGACY_ABSENT or "\x00" in body:
            raise ValueError("ADAE: invalid body payload")
        return BodyRecord(header, body, state, VERSION, service)
    state_values = _fields(head, ("正文狀態", "Body status"))
    if any(re.search(r"存取受限|使用受限|付費牆|access restricted|paywall", v, re.I) for v in state_values):
        return BodyRecord(header, state="ACCESS_RESTRICTED")
    if len(starts) != 1 or len(summaries) != 1 or starts[0] >= summaries[0]:
        return BodyRecord(header, issue="legacy body boundaries absent or ambiguous")
    if _fields(head, ("正文取得", "Body retrieved")) not in (["是"], ["yes"]):
        return BodyRecord(header, issue="legacy body not explicitly retrieved")
    if any(re.search(r"部分|截斷|partial|truncated", v, re.I) for v in state_values):
        return BodyRecord(header, state="RETRIEVED_PARTIAL")
    if state_values not in (["已取得乾淨正文"], ["clean body retrieved"], ["已取得原始正文"], ["raw body retrieved"]):
        return BodyRecord(header, issue="legacy body status not recognized")
    body = "\n".join(lines[starts[0]+1:summaries[0]]).strip()
    if not body or body in LEGACY_ABSENT or "\x00" in body:
        return BodyRecord(header, issue="legacy body empty or invalid")
    return BodyRecord(header, body, "RETRIEVED_RAW")


def body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def choose_body(records, *, mode, min_chars, blocked):
    """Return (record or None, reason); no first-wins on conflicting bodies."""
    if mode not in ("adaptive", "recrawl", "reuse-only"):
        raise ValueError("unknown acquisition mode")
    if any(record.state == "ACCESS_RESTRICTED" for record in records):
        return None, "ACCESS_RESTRICTED"
    if mode == "recrawl":
        return None, "FORCE_RECRAWL"
    usable = [record for record in records if record.state in REUSABLE
              and not blocked(record.body) and assess_body(record.body, min_chars).usable]
    distinct = {body_sha256(record.body) for record in usable}
    if len(distinct) > 1:
        return None, "CONFLICTING_STAGE1_BODIES"
    if usable:
        return usable[0], "STAGE1_REUSE"
    return None, "NO_USABLE_STAGE1_BODY"
