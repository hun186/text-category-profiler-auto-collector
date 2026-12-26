"""Advisory task lineage from existing, payload-verified crawler reports."""
from __future__ import annotations

from pathlib import PureWindowsPath
import re

RECORDS = ("抓取摘要.txt", "抓取結果.csv", "索引展開結果.csv")
PACKAGE = re.compile(r"^Article_Text_Package_(\d{8}_\d{6})(?:_Cleaned)?(?:_爬文結果|_清整結果)?\.zip$", re.I)


def _basename(value):
    # Handle Windows or POSIX source paths, and an optional archive stage prefix.
    return re.sub(r"^[123]\.\s+", "", PureWindowsPath(str(value)).name)


def _stamp(value):
    match = PACKAGE.fullmatch(_basename(value))
    return match.group(1) if match else None


def _check_stage1_source_ref(raw, stage1):
    refs = raw.get("抓取摘要.txt", [])
    issues, unavailable = [], []
    if len(refs) > 1:
        issues.append({"Kind": "AMBIGUOUS_CRAWLER_RECORD", "Record": "抓取摘要.txt"})
    values = refs[0].get("SourceArchiveReferences", []) if len(refs) == 1 else []
    source_match = None
    if len(values) == 1 and values[0]:
        expected, actual = _basename(values[0]), _basename(stage1)
        if expected.lower().endswith(".zip") and actual.lower().endswith(".zip"):
            source_match = expected == actual
            if not source_match:
                issues.append({"Kind": "SOURCE_ARCHIVE_NAME_DIFFERS",
                               "Recorded": expected, "Selected": actual})
        else:
            unavailable.append({"Kind": "SOURCE_ARCHIVE_NAME_UNRECOGNIZED"})
    elif len(values) > 1:
        issues.append({"Kind": "AMBIGUOUS_SOURCE_ARCHIVE_REFERENCE"})
    elif len(refs) <= 1:
        unavailable.append({"Kind": "SOURCE_ARCHIVE_REFERENCE_MISSING"})
    return source_match, issues, unavailable


def assess_pairing(archive, stage1, stage2, stage3):
    """Corroborate existing provenance, never claim authenticated task identity."""
    if archive.get("PayloadIntegrityVerified") is not True:
        raise ValueError("pairing requires payload-verified archive evidence")
    raw = archive["ArchiveVerification"]["Stage2"].get("CrawlerRecords", {})
    clean = archive["ArchiveVerification"]["Stage3"].get("CrawlerRecords", {})
    matches, issues, unavailable = [], [], []
    for name in RECORDS:
        a, b = raw.get(name, []), clean.get(name, [])
        if len(a) > 1 or len(b) > 1:
            issues.append({"Kind": "AMBIGUOUS_CRAWLER_RECORD", "Record": name})
        elif not a or not b:
            unavailable.append({"Kind": "CRAWLER_RECORD_MISSING", "Record": name})
        elif a[0]["Sha256"] != b[0]["Sha256"]:
            issues.append({"Kind": "CRAWLER_RECORD_CONTENT_DIFFERS", "Record": name})
        else:
            matches.append(name)

    source_match, src_issues, src_unavailable = _check_stage1_source_ref(raw, stage1)
    # Avoid duplicating AMBIGUOUS_CRAWLER_RECORD already added in the loop above.
    for item in src_issues:
        if item not in issues:
            issues.append(item)
    unavailable.extend(src_unavailable)

    raw_stamp, clean_stamp = _stamp(stage2), _stamp(stage3)
    stamp_match = None
    if raw_stamp and clean_stamp:
        stamp_match = raw_stamp == clean_stamp
        if not stamp_match:
            issues.append({"Kind": "PACKAGE_TIMESTAMP_DIFFERS",
                           "Raw": raw_stamp, "Cleaned": clean_stamp})
    else:
        unavailable.append({"Kind": "PACKAGE_TIMESTAMP_UNRECOGNIZED"})

    # Filename agreement alone is not enough. Even full report agreement is
    # only corroboration: existing reports do not bind the actual Stage1 bytes.
    if issues:
        status = "MISMATCH_REVIEW_REQUIRED"
    elif source_match and set(matches) == set(RECORDS):
        status = "CORROBORATED_NOT_VERIFIED"
    else:
        status = "INSUFFICIENT_EVIDENCE"
    return {"Status": status, "MatchingCrawlerRecords": matches,
            "SourceArchiveNameMatches": source_match,
            "PackageTimestampMatches": stamp_match,
            "Issues": issues, "UnavailableEvidence": unavailable,
            "SameTaskVerified": False, "RequiresBatchConfirmation": True}


def assess_stage1_stage2_pairing(archive, stage1, stage2):
    """Advisory Stage 1 <-> Stage 2 source archive name check before Stage 3 exists."""
    if archive.get("PayloadIntegrityVerified") is not True:
        raise ValueError("pairing requires payload-verified archive evidence")
    verification = archive.get("ArchiveVerification", {})
    if "Stage2" not in verification:
        raise ValueError("Stage 1+2 pairing requires verified Stage 2 archive evidence")
    raw = verification["Stage2"].get("CrawlerRecords", {})
    source_match, issues, unavailable = _check_stage1_source_ref(raw, stage1)
    if issues:
        status = "MISMATCH_REVIEW_REQUIRED"
    elif source_match:
        status = "STAGE1_STAGE2_SOURCE_NAME_MATCHES_STAGE3_PENDING"
    else:
        status = "INSUFFICIENT_EVIDENCE"
    return {"Status": status, "MatchingCrawlerRecords": [],
            "SourceArchiveNameMatches": source_match,
            "PackageTimestampMatches": None,
            "Issues": issues, "UnavailableEvidence": unavailable,
            "SameTaskVerified": False, "Stage3Pending": True,
            "RequiresBatchConfirmation": True}
