"""Narrow Stage1 compatibility; no archive mutation or guessed taxonomy labels."""
import csv
import io
import re
from dataclasses import replace

from adae_body_contract import parse_record

MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_ROWS = 20_000
LABEL = re.compile(r"#T#(?:\[([^\[\]\r\n]+)\]|([^\[\]\r\n]+))")
BOUNDARY = frozenset(("<<<BODY_START>>>", "<<<BODY_END>>>", "<<<SUMMARY_START>>>",
    "<<<SUMMARY_END>>>", "正文：", "正文:", "Body text:", "中文分類摘要：",
    "中文分類摘要:", "English classification summary:", "中文候選分類摘要：",
    "中文候選分類摘要:", "English candidate classification summary:"))
B1 = ("單篇直接來源候選", "direct single-source candidate")
PENDING = ("待正文核驗", "Pending body-level verification")
TITLE = ("原文標題", "來源標題（原文）", "來源標題(原文)", "Source title")
URL = ("原文連結", "原文／索引連結", "原文/索引連結", "原文或索引連結", "Original or index URL")


def one(lines, names):
    values = [m[2].strip() for line in lines
              if (m := re.fullmatch(r"([^：:]+)[：:][ \t]*(.*)", line)) and m[1] in names]
    if len(values) != 1 or not values[0]:
        raise ValueError("來源元素據缺少或重複：" + "/".join(names))
    return values[0]


def load_source_manifest(zf):
    matches = [i for i in zf.infolist() if not i.is_dir() and
               i.filename.rsplit("/", 1)[-1] == "來源清單.csv"]
    if len(matches) != 1 or matches[0].file_size > MAX_MANIFEST_BYTES:
        raise ValueError("格式相容需要唯一且大小合規的來源清單.csv")
    with zf.open(matches[0]) as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) != matches[0].file_size or len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("來源清單大小不符")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    required = {"實際標註類別", "對應底層類別", "正文取得", "正文狀態"}
    fields = reader.fieldnames or []
    if len(set(fields)) != len(fields) or not required.issubset(fields):
        raise ValueError("來源清單缺少必要欄位或欄位重複")
    aliases = {}
    for canonical, alternatives in {
        "檔案相對路徑": ("檔案相對路徑", "TXT相對路徑", "檔案路徑", "TXT路徑"),
        "資料類型": ("資料類型", "資料等級", "資料分級", "類型"),
        "原文或索引連結": ("原文或索引連結", "原文／索引連結", "原文/索引連結",
                      "原文連結", "直接URL", "URL"),
    }.items():
        present = [f for f in alternatives if f in fields]
        if len(present) != 1:
            raise ValueError("來源清單欄位缺少或有歧義：" + canonical)
        aliases[canonical] = present[0]

    # A report may name a path relative to the training-data container.
    # Match only the actual ZIP members; reject ambiguous suffixes, never
    # search the filesystem or guess a label. Bound path length and depth.
    path_index = {}
    for info in zf.infolist():
        name = info.filename
        if info.is_dir() or not name.lower().endswith(".txt"):
            continue
        parts = name.split("/")
        if len(name) > 4096 or len(parts) > 32:
            raise ValueError("來源 TXT 路徑超限")
        for i in range(len(parts)-1):
            suffix = "/".join(parts[i:])
            if suffix in path_index and path_index[suffix] != name:
                path_index[suffix] = None
            else:
                path_index[suffix] = name
    result = {}
    seen_paths = set()
    for row in reader:
        if len(seen_paths) >= MAX_MANIFEST_ROWS or None in row or any(v is None for v in row.values()):
            raise ValueError("來源清單超限或列格式錯誤")
        row.update({canonical: row[key] for canonical,key in aliases.items()})
        path = row["檔案相對路徑"]
        if (not path or len(path)>4096 or "\\" in path or
                any(p in ("", ".", "..") for p in path.split("/")) or path in seen_paths):
            raise ValueError("來源清單路徑不合法或重複")
        seen_paths.add(path)
        member = path_index.get(path)
        if member is None or member in result:
            raise ValueError("來源清單路徑無法唯一對應 ZIP TXT")
        result[member] = row
    return result


def compatible_record(text, member, manifest):
    """Return BodyRecord or None for unchanged strict parser path."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n")
    first = lines[0]
    match = LABEL.fullmatch(first)
    end = next((i for i, line in enumerate(lines) if line in BOUNDARY), len(lines))
    head = lines[:end]
    types = [m[2].strip() for line in head
             if (m := re.fullmatch(r"(記錄類型|Record type)[：:][ \t]*(.*)", line))]
    b1 = any(t in B1 for t in types)
    unbracketed = match is not None and match[2] is not None
    if not b1 and not unbracketed:
        return None
    if match is None or len(types) != 1:
        raise ValueError("相容來源分類標籤或記錄類型不明確")
    label = match[1] or match[2]
    if label != label.strip() or re.search(r'[<>:"/\\|?*\x00-\x1f]', label):
        raise ValueError("相容來源分類標籤不合法")
    parts = member.split("/")
    folders = [LABEL.fullmatch(p) for p in parts[:-1] if p.startswith("#T#")]
    if (any(p in ("", ".", "..") or "\\" in p for p in parts)
            or len(folders) != 1 or folders[0] is None
            or (folders[0][1] or folders[0][2]) != label):
        raise ValueError("TXT 首行與分類目錄不一致")
    if any(line.startswith("#T#") for line in head[1:]):
        raise ValueError("重複分類標籤")
    row = manifest().get(member)
    if row is None or row["原文或索引連結"] != one(head, URL):
        raise ValueError("來源清單路徑或網址不一致")
    one(head, TITLE)
    actual = one(head, ("實際標註類別", "Actual assigned label"))
    if b1:
        intended = one(head, ("對應底層類別", "Intended fine-grained label"))
        if (actual not in PENDING or intended != label or row["資料類型"] != "B1"
                or row["實際標註類別"] not in PENDING or row["對應底層類別"] != label):
            raise ValueError("B1 候選類別或身分不一致")
        retrieved = one(head, ("正文取得", "Body retrieved"))
        if not (retrieved in ("否／尚未取得足夠正文", "no / insufficient substantive body retrieved")
                or re.fullmatch(r"(?:否(?:（原因：[^）\r\n]*）)?|no(?: \([^\r\n]*\))?)", retrieved)):
            raise ValueError("B1 正文取得狀態不明確")
        state = row["正文狀態"]
        if row["正文取得"] not in ("否", "no") or state not in ("ACCESS_RESTRICTED", "RETRIEVAL_FAILED", "NOT_RETRIEVED", "VERIFIED_ONLY"):
            raise ValueError("B1 來源清單正文狀態不一致")
        # Never reuse a candidate summary as body. Conflicting explicit
        # restrictions must not be downgraded into a retriable failure.
        if any(line in BOUNDARY for line in lines if line not in
               ("中文候選分類摘要：", "中文候選分類摘要:", "English candidate classification summary:")):
            raise ValueError("B1 含非候選正文區段")
        explicit = [m[2].strip() for line in head
                    if (m := re.fullmatch(r"(正文狀態|Body status)[：:][ \t]*(.*)", line))]
        if explicit and explicit != [state]:
            raise ValueError("B1 TXT 與來源清單正文狀態衝突")
        if re.search(r"HTTP\s*(?:401|402|403|429|451)\b|paywall|access denied|captcha|付費牆|存取受限", retrieved, re.I):
            state = "ACCESS_RESTRICTED"
        normalized = "#T#[" + label + "]\n" + "\n".join(lines[1:])
        record = parse_record(normalized)
        if record.version != "legacy" or record.body:
            raise ValueError("B1 不得宣稱已取得正文")
        return replace(record, state=state, issue="B1 candidate; source manifest corroborated")
    if (types[0] not in ("單篇來源", "single source") or actual != label
            or row["實際標註類別"] != label or not
            (row["資料類型"] in ("A", "A（上層補充樣本）", "A（上層補充）"))):
        raise ValueError("A 類來源的實際標註與目錄不一致")
    record = parse_record("#T#[" + label + "]\n" + "\n".join(lines[1:]))
    if (record.version != "ADAE-1.0" or record.state != row["正文狀態"]
            or row["正文取得"] not in (("是", "yes") if record.body else ("否", "no"))):
        raise ValueError("A 類正文契約與來源清單不一致")
    return record
