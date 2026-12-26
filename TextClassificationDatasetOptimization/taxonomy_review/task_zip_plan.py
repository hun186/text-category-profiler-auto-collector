"""Read-only, explicit three-stage ZIP inventory; never extracts or publishes."""
from __future__ import annotations

import argparse
import codecs
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import zipfile
import zlib

from taxonomy_review.cleaning_record_coverage import (
    MAX_LOG_BYTES, CleaningRecordError, assess_cleaning_coverage,
)

MAX_ENTRIES = 20000
MAX_TOTAL_BYTES = 2_000_000_000
MAX_MEMBER_BYTES = 100_000_000
MAX_ARCHIVE_BYTES = 2_100_000_000
MAX_CANDIDATE_BYTES = 16_000_000
READ_CHUNK = 64 * 1024
LABEL = re.compile(r"#T#\[([^\[\]]+)\]")
BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]')
RESERVED = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)")
CANDIDATES = {"新增邊.csv", "ClassTable_新增條目.csv",
              "ClassTable_既有節點補充建議.csv", "ClassTable_既有條目修訂建議.csv"}
CLEANING_RECORD = "文本清校處理紀錄.csv"
CRAWLER_RECORDS = frozenset(("抓取摘要.txt", "抓取結果.csv", "索引展開結果.csv"))
MAX_SUMMARY_BYTES = 1_000_000


class ImportPlanError(ValueError):
    pass


def _parts(info: zipfile.ZipInfo) -> tuple[str, ...]:
    # orig_filename retains a NUL that ZipInfo.filename may truncate.
    raw = info.orig_filename
    parts = tuple(raw.rstrip("/").split("/"))
    if not raw or "\\" in raw or any(
        not p or p in (".", "..") or BAD_NAME.search(p)
        or p.endswith((" ", ".")) or RESERVED.match(p) for p in parts
    ):
        raise ImportPlanError(f"unsafe archive path: {raw!r}")
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ImportPlanError(f"special archive member: {raw!r}")
    if info.flag_bits & 1:
        raise ImportPlanError("encrypted ZIP members are unsupported")
    return parts


def _inventory_open(archive: zipfile.ZipFile) -> list[tuple[str, ...]]:
    rows = []
    # Case-folded namespace includes implicit parent directories.
    names: dict[tuple[str, ...], tuple[tuple[str, ...], bool]] = {}
    explicit = set()
    members = archive.infolist()
    if not members or len(members) > MAX_ENTRIES:
        raise ImportPlanError("empty archive or member count exceeds budget")
    total = 0
    for info in members:
        parts = _parts(info)
        total += info.file_size
        if info.file_size > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
            raise ImportPlanError("declared uncompressed size exceeds budget")
        key = tuple(p.casefold() for p in parts)
        if key in explicit:
            raise ImportPlanError(f"duplicate archive member: {info.filename!r}")
        explicit.add(key)
        for i in range(1, len(parts) + 1):
            original = parts[:i]
            folded = key[:i]
            directory = i < len(parts) or info.is_dir()
            previous = names.setdefault(folded, (original, directory))
            if previous != (original, directory):
                raise ImportPlanError(f"case or file/directory collision: {info.filename!r}")
        if not info.is_dir():
            rows.append(parts)
    if not rows:
        raise ImportPlanError("archive has no files")
    return sorted(rows)


def _inventory(path: Path) -> list[tuple[str, ...]]:
    with zipfile.ZipFile(path) as archive:
        return _inventory_open(archive)


def _label(parts: tuple[str, ...]) -> str | None:
    matches = [LABEL.fullmatch(p) for p in parts[:-1]]
    labels = [m.group(1) for m in matches if m]
    if len(labels) > 1 or any("#T#[" in p and not LABEL.fullmatch(p) for p in parts[:-1]):
        raise ImportPlanError(f"ambiguous label path: {'/'.join(parts)}")
    return labels[0] if labels else None


def _stage1_link_path(parts: tuple[str, ...]) -> bool:
    """Exclude Stage1 source paths; never treat compatibility as training labels."""
    standard = _label(parts)
    loose = [p for p in parts[:-1] if p.startswith("#T#") and not LABEL.fullmatch(p)]
    if loose and (standard is not None or len(loose) != 1 or
                  not re.fullmatch(r"#T#[^\[\]\r\n]+", loose[0]) or
                  loose[0][3:] != loose[0][3:].strip()):
        raise ImportPlanError("ambiguous Stage1 source label path")
    return standard is not None or bool(loose)


def _legacy_train_like(parts: tuple[str, ...]) -> bool:
    name = parts[-1].casefold()
    return (name.endswith((".ai2", ".sql3")) or
            (name.endswith(".txt") and any("#T#" in p for p in parts)))


def _input_paths(stage1, stage2, stage3):
    paths = [Path(p).resolve(strict=True) for p in (stage1, stage2, stage3)]
    if len(set(paths)) != 3 or any(not p.is_file() for p in paths):
        raise ImportPlanError("three distinct regular ZIP inputs required")
    return paths


def plan_three_stage(stage1: Path, stage2: Path, stage3: Path) -> dict:
    """Plan from ZIP directory entries only; payload integrity is not verified."""
    return _plan_inventory(*[_inventory(p) for p in _input_paths(stage1, stage2, stage3)])


def _plan_stage1(first):
    candidates = [p for p in first if p[-1] in CANDIDATES]
    if not any(p[-1] == "新增邊.csv" for p in candidates):
        raise ImportPlanError("stage 1 missing 新增邊.csv")
    if len({p[-1] for p in candidates}) != len(candidates):
        raise ImportPlanError("ambiguous stage 1 candidate files")
    kept, excluded = [], []
    for p in first:
        if _stage1_link_path(p):
            excluded.append(p)
        elif _legacy_train_like(p):
            raise ImportPlanError("unexpected train-like file outside stage 1 link subtrees")
        else:
            kept.append(p)
    if any(p in excluded for p in candidates):
        raise ImportPlanError("stage 1 candidate CSV inside excluded link directory")
    return {
        "Action": "EXTRACT_WITH_LINK_SUBTREES_EXCLUDED",
        "CandidateFiles": ["/".join(p) for p in candidates],
        "KeepFiles": ["/".join(p) for p in kept],
        "ExcludeFiles": ["/".join(p) for p in excluded],
    }


def _plan_stage2(raw):
    raw_texts = []
    for p in raw:
        label = _label(p)
        if _legacy_train_like(p) and label is None:
            raise ImportPlanError("unexpected train-like file in stage 2")
        if label and p[-1].lower().endswith(".txt"):
            raw_texts.append(label)
    if not raw_texts:
        raise ImportPlanError("stage 2 missing labelled article TXT")
    if any(p[-1] == CLEANING_RECORD for p in raw):
        raise ImportPlanError("stage 2 appears to be a cleaned package")
    return {
        "Action": "COPY_ZIP_UNEXTRACTED",
        "MemberFiles": len(raw),
        "LabelledTextFiles": len(raw_texts),
        "Labels": sorted(set(raw_texts)),
    }


def _plan_inventory(first, raw, clean):
    stage1_plan = _plan_stage1(first)
    stage2_plan = _plan_stage2(raw)
    if not any(p[-1] == CLEANING_RECORD for p in clean):
        raise ImportPlanError("stage 3 missing cleaning record")
    texts = []
    for p in clean:
        label = _label(p)
        if label and p[-1].lower().endswith(".txt"):
            texts.append({"path": "/".join(p), "label": label})
        elif _legacy_train_like(p):
            raise ImportPlanError("unexpected train-like file in stage 3")
    if not texts:
        raise ImportPlanError("stage 3 missing labelled article TXT")
    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_ZIP_INVENTORY",
        "Stage1": stage1_plan,
        "Stage2": {"Action": stage2_plan["Action"], "MemberFiles": stage2_plan["MemberFiles"]},
        "Stage3": {"Action": "EXTRACT_CLEANED_PACKAGE",
                   "LabelledTextFiles": len(texts),
                   "Labels": sorted({t["label"] for t in texts})},
        "SameTaskVerified": False,
        "PayloadIntegrityVerified": False,
        "TaxonomyCompatibilityVerified": False,
        "RequiresBatchConfirmation": True,
        "TrainingManifestRequired": False,
        "FilesModified": False,
    }


def _archive_hash(handle):
    """Fingerprint an opened file, with a bound on compressed input bytes."""
    handle.seek(0)
    total = 0
    digest = hashlib.sha256()
    while chunk := handle.read(READ_CHUNK):
        total += len(chunk)
        if total > MAX_ARCHIVE_BYTES:
            raise ImportPlanError("compressed archive exceeds byte budget")
        digest.update(chunk)
    handle.seek(0)
    return digest.hexdigest()



def _read_exact(handle, length):
    data = handle.read(length)
    if len(data) != length:
        raise ImportPlanError("truncated ZIP member data")
    return data


def _member_chunks(handle, info, boundary):
    """Read raw member bytes, independently checking the DEFLATE end marker.

    Only STORED/DEFLATED and conventional 32-bit local size fields and
    descriptors are supported. Other formats fail closed.
    """
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ImportPlanError("unsupported ZIP compression method")
    if info.flag_bits & ~(0x0006 | 0x0008 | 0x0800):
        raise ImportPlanError("unsupported ZIP flags")
    offset = info.header_offset
    if offset < 0 or offset + 30 > boundary:
        raise ImportPlanError("overlapping ZIP local header")
    handle.seek(offset)
    signature, version, flags, method, _, _, crc, compressed, decoded, name_len, extra_len = (
        struct.unpack("<4s5H3I2H", _read_exact(handle, 30)))
    if signature != b"PK\x03\x04" or flags != info.flag_bits or method != info.compress_type:
        raise ImportPlanError("ZIP local header disagrees with central directory")
    data_start = offset + 30 + name_len + extra_len
    data_end = data_start + info.compress_size
    if data_end > boundary:
        raise ImportPlanError("overlapping ZIP compressed data")
    filename = _read_exact(handle, name_len).decode("utf-8" if flags & 0x800 else "cp437")
    if filename != info.orig_filename:
        raise ImportPlanError("ZIP local filename disagrees with central directory")
    if compressed == 0xffffffff or decoded == 0xffffffff:
        raise ImportPlanError("ZIP64 local size fields unsupported")
    descriptor = bool(flags & 8)
    if not descriptor and (crc, compressed, decoded) != (info.CRC, info.compress_size, info.file_size):
        raise ImportPlanError("ZIP local size or CRC disagrees with central directory")
    if descriptor and any(a not in (0, b) for a, b in
                          zip((crc, compressed, decoded), (info.CRC, info.compress_size, info.file_size))):
        raise ImportPlanError("ZIP local descriptor placeholders disagree")
    handle.seek(data_start)
    remaining = info.compress_size
    decoder = zlib.decompressobj(-15) if method == zipfile.ZIP_DEFLATED else None
    while remaining:
        data = _read_exact(handle, min(READ_CHUNK, remaining))
        remaining -= len(data)
        if decoder is None:
            yield data
            continue
        while data:
            if decoder.eof:
                raise ImportPlanError("trailing bytes after DEFLATE stream")
            output = decoder.decompress(data, READ_CHUNK)
            tail = decoder.unconsumed_tail
            if decoder.unused_data:
                raise ImportPlanError("trailing bytes after DEFLATE stream")
            if output:
                yield output
            if tail == data and not output:
                raise ImportPlanError("DEFLATE made no progress")
            data = tail
    if decoder is not None:
        # Drain output buffered by the decoder without unbounded flush().
        while not decoder.eof:
            output = decoder.decompress(b"", READ_CHUNK)
            if not output:
                break
            yield output
        if not decoder.eof:
            raise ImportPlanError("incomplete DEFLATE stream")
        if decoder.unused_data or decoder.unconsumed_tail:
            raise ImportPlanError("trailing bytes after DEFLATE stream")
    if descriptor:
        # Optional signature; CRC itself may equal the signature. Match both
        # possible layouts rather than treating a CRC collision as a marker.
        available = min(16, boundary - data_end)
        if available < 12:
            raise ImportPlanError("truncated ZIP data descriptor")
        handle.seek(data_end)
        data = _read_exact(handle, available)
        expected = struct.pack("<III", info.CRC, info.compress_size, info.file_size)
        if not (data[:12] == expected or data[:16] == b"PK\x07\x08" + expected):
            raise ImportPlanError("ZIP data descriptor disagrees with central directory")


def _verify_members(archive, handle, stage, candidate_names):
    """Stream raw members and verify actual decoded length, CRC and DEFLATE EOF.

    Only bounded candidate CSV, crawler summary and cleaning log bytes are retained.
    Cleaned labelled TXT must decode as UTF-8 and contain nonblank text.
    No content is published or extracted to disk.
    """
    total = 0
    count = 0
    candidates = {}
    crawler_records = {}
    cleaning_logs = []
    # ZipFile's adjusted central directory start is used only as an upper bound.
    # Python 3.11 is the tested runtime; fail closed on invalid offsets.
    ordered = sorted(archive.infolist(), key=lambda info: info.header_offset)
    offsets = [info.header_offset for info in ordered] + [archive.start_dir]
    if any(a >= b for a, b in zip(offsets, offsets[1:])):
        raise ImportPlanError("overlapping ZIP member offsets")
    for info, boundary in zip(ordered, offsets[1:]):
        parts = _parts(info)
        name = "/".join(parts)
        if info.is_dir() and info.file_size != 0:
            raise ImportPlanError(f"nonempty directory member: {name}")
        capture = stage == "Stage1" and name in candidate_names
        if capture and info.file_size > MAX_CANDIDATE_BYTES:
            raise ImportPlanError(f"candidate CSV exceeds byte budget: {name}")
        check_text = (stage == "Stage3" and not info.is_dir()
                      and parts[-1].lower().endswith(".txt") and _label(parts) is not None)
        decoder = codecs.getincrementaldecoder("utf-8-sig")("strict") if check_text else None
        nonblank = False
        collected = bytearray() if capture else None
        # Evidence comes only from verified non-article report members.
        record = (stage in ("Stage2", "Stage3") and not info.is_dir()
                  and parts[-1] in CRAWLER_RECORDS and _label(parts) is None)
        record_hash = hashlib.sha256() if record else None
        summary = (bytearray() if record and parts[-1] == "抓取摘要.txt"
                   and info.file_size <= MAX_SUMMARY_BYTES else None)
        is_cleaning_log = (stage == "Stage3" and not info.is_dir()
                           and parts[-1] == CLEANING_RECORD and _label(parts) is None)
        # Retain at most one bounded log. Duplicate logs are ambiguous.
        log_buffer = (bytearray() if is_cleaning_log and not cleaning_logs
                      and info.file_size <= MAX_LOG_BYTES else None)
        size = 0
        crc = 0
        for chunk in _member_chunks(handle, info, boundary):
            crc = zlib.crc32(chunk, crc)
            size += len(chunk)
            total += len(chunk)
            if (size > info.file_size or size > MAX_MEMBER_BYTES
                    or total > MAX_TOTAL_BYTES):
                raise ImportPlanError(f"actual uncompressed size exceeds budget: {name}")
            if collected is not None:
                if size > MAX_CANDIDATE_BYTES:
                    raise ImportPlanError(f"candidate CSV exceeds byte budget: {name}")
                collected.extend(chunk)
            if record_hash is not None:
                record_hash.update(chunk)
            if summary is not None:
                summary.extend(chunk)
            if log_buffer is not None:
                log_buffer.extend(chunk)
            if decoder is not None:
                text = decoder.decode(chunk)
                if "\x00" in text:
                    raise ImportPlanError(f"NUL in cleaned article: {name}")
                nonblank = nonblank or bool(text.strip())
        if size != info.file_size:
            raise ImportPlanError(f"uncompressed size mismatch: {name}")
        if crc != info.CRC:
            raise ImportPlanError(f"CRC mismatch: {name}")
        if decoder is not None:
            tail = decoder.decode(b"", final=True)
            if "\x00" in tail or not (nonblank or tail.strip()):
                raise ImportPlanError(f"empty or invalid cleaned article: {name}")
        if collected is not None:
            candidates[parts[-1]] = bytes(collected)
        if record_hash is not None:
            evidence = {"Path": name, "Sha256": record_hash.hexdigest()}
            if summary is not None:
                try:
                    text = summary.decode("utf-8-sig")
                    evidence["SourceArchiveReferences"] = [
                        line.partition("：")[2].strip() for line in text.splitlines()
                        if line.startswith("來源元素據：")
                    ]
                except UnicodeError:
                    evidence["SourceArchiveReferences"] = []
            crawler_records.setdefault(parts[-1], []).append(evidence)
        if is_cleaning_log:
            cleaning_logs.append((name, bytes(log_buffer) if log_buffer is not None else None))
        count += 1
    return {"VerifiedMembers": count, "VerifiedUncompressedBytes": total,
            "CrawlerRecords": crawler_records}, candidates, cleaning_logs


def _cleaning_coverage(logs, raw, clean):
    """Coverage diagnostics must not masquerade as ZIP integrity failures."""
    def members(rows):
        return ["/".join(p) for p in rows
                if p[-1].lower().endswith(".txt") and _label(p) is not None]

    if len(logs) != 1:
        kind = "CLEANING_LOG_MISSING" if not logs else "AMBIGUOUS_CLEANING_LOG"
    elif logs[0][1] is None:
        kind = "CLEANING_LOG_EXCEEDS_BUDGET"
    else:
        try:
            result = assess_cleaning_coverage(logs[0][1], members(raw), members(clean))
            return {**result, "LogPath": logs[0][0]}
        except CleaningRecordError as exc:
            return {"Status": "COVERAGE_UNAVAILABLE",
                    "Issues": [{"Kind": "CLEANING_LOG_OR_MEMBER_FORMAT_UNSUPPORTED",
                                "Detail": str(exc)}],
                    "SameTaskVerified": False, "Approved": False, "FilesModified": False}
    return {"Status": "COVERAGE_UNAVAILABLE", "Issues": [{"Kind": kind}],
            "SameTaskVerified": False, "Approved": False, "FilesModified": False}


def verify_three_stage(stage1, stage2, stage3):
    """Return (report, stage1 candidate bytes) from the same opened inputs.

    Checks CRC/size/UTF-8 and before/after archive fingerprints. This is not
    authentication, task identity, taxonomy compatibility or approval.
    Inputs must not be concurrently edited; later commit must revalidate.
    """
    paths = _input_paths(stage1, stage2, stage3)
    try:
        with ExitStack() as stack:
            handles = [stack.enter_context(p.open("rb")) for p in paths]
            if any(not stat.S_ISREG(os.fstat(h.fileno()).st_mode) for h in handles):
                raise ImportPlanError("regular ZIP inputs required")
            hashes = [_archive_hash(h) for h in handles]
            archives = [stack.enter_context(zipfile.ZipFile(h)) for h in handles]
            inventories = [_inventory_open(z) for z in archives]
            report = _plan_inventory(*inventories)
            stats = {}
            candidate_bytes = {}
            names = set(report["Stage1"]["CandidateFiles"])
            for stage, archive, handle, digest in zip(("Stage1", "Stage2", "Stage3"), archives, handles, hashes):
                verified, captured, logs = _verify_members(archive, handle, stage, names)
                stats[stage] = {"ArchiveSha256": digest, **verified}
                candidate_bytes.update(captured)
                if stage == "Stage3":
                    cleaning_logs = logs
            if set(candidate_bytes) != {name.rsplit("/", 1)[-1] for name in names}:
                raise ImportPlanError("candidate capture mismatch")
            if hashes != [_archive_hash(h) for h in handles]:
                raise ImportPlanError("ZIP changed during verification")
            coverage = _cleaning_coverage(cleaning_logs, inventories[1], inventories[2])
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError,
            UnicodeError, zlib.error, struct.error) as exc:
        raise ImportPlanError(f"ZIP payload verification failed: {exc}") from exc
    report.update({
        "Mode": "READ_ONLY_ZIP_PAYLOAD_VERIFICATION",
        "PayloadIntegrityVerified": True,
        "ArchiveVerification": stats,
        "CleaningCoverage": coverage,
        "CandidateSha256": {name: hashlib.sha256(data).hexdigest()
                            for name, data in sorted(candidate_bytes.items())},
    })
    return report, candidate_bytes


def verify_partial_stages(stage1, stage2=None):
    """Verify Stage 1 (and optional Stage 2) payloads without requiring Stage 3.

    Strictly read-only; returns (report, candidate_bytes) from the same opened handles.
    """
    raw_inputs = (stage1,) if stage2 is None else (stage1, stage2)
    paths = [Path(p).resolve(strict=True) for p in raw_inputs]
    if len(set(paths)) != len(paths) or any(not p.is_file() for p in paths):
        raise ImportPlanError("distinct regular ZIP inputs required")
    stage_names = ("Stage1",) if stage2 is None else ("Stage1", "Stage2")
    try:
        with ExitStack() as stack:
            handles = [stack.enter_context(p.open("rb")) for p in paths]
            if any(not stat.S_ISREG(os.fstat(h.fileno()).st_mode) for h in handles):
                raise ImportPlanError("regular ZIP inputs required")
            hashes = [_archive_hash(h) for h in handles]
            archives = [stack.enter_context(zipfile.ZipFile(h)) for h in handles]
            inventories = [_inventory_open(z) for z in archives]
            stage1_plan = _plan_stage1(inventories[0])
            stage2_plan = _plan_stage2(inventories[1]) if stage2 is not None else None
            stats = {}
            candidate_bytes = {}
            names = set(stage1_plan["CandidateFiles"])
            for stage, archive, handle, digest in zip(stage_names, archives, handles, hashes):
                verified, captured, _ = _verify_members(archive, handle, stage, names)
                stats[stage] = {"ArchiveSha256": digest, **verified}
                candidate_bytes.update(captured)
            if set(candidate_bytes) != {name.rsplit("/", 1)[-1] for name in names}:
                raise ImportPlanError("candidate capture mismatch")
            if hashes != [_archive_hash(h) for h in handles]:
                raise ImportPlanError("ZIP changed during verification")
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError,
            UnicodeError, zlib.error, struct.error) as exc:
        raise ImportPlanError(f"ZIP payload verification failed: {exc}") from exc
    mode = ("READ_ONLY_STAGE1_STAGE2_ZIP_PAYLOAD_VERIFICATION"
            if stage2 is not None else "READ_ONLY_STAGE1_ZIP_PAYLOAD_VERIFICATION")
    report = {
        "SchemaVersion": 1,
        "Mode": mode,
        "IncludedStages": list(stage_names),
        "Stage1": stage1_plan,
        "Stage2": stage2_plan,
        "Stage3": None,
        "PayloadIntegrityVerified": True,
        "ArchiveVerification": stats,
        "CandidateSha256": {name: hashlib.sha256(data).hexdigest()
                            for name, data in sorted(candidate_bytes.items())},
        "SameTaskVerified": False,
        "TaxonomyCompatibilityVerified": False,
        "RequiresBatchConfirmation": True,
        "TrainingManifestRequired": False,
        "FilesModified": False,
    }
    return report, candidate_bytes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for stage in ("stage1", "stage2", "stage3"):
        parser.add_argument("--" + stage, type=Path, required=True)
    parser.add_argument("--verify-payload", action="store_true",
                        help="stream and verify archive payloads without extracting")
    args = parser.parse_args(argv)
    try:
        if args.verify_payload:
            result, _ = verify_three_stage(args.stage1, args.stage2, args.stage3)
        else:
            result = plan_three_stage(args.stage1, args.stage2, args.stage3)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
