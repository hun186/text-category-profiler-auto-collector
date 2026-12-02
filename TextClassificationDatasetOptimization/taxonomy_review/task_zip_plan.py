"""Read-only, explicit three-stage ZIP inventory; never extracts or publishes."""
from __future__ import annotations

import argparse
import codecs
from contextlib import ExitStack
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import stat
import zipfile
import zlib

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


def _legacy_train_like(parts: tuple[str, ...]) -> bool:
    name = parts[-1].casefold()
    return (name.endswith((".ai2", ".sql3")) or
            (name.endswith(".txt") and any("#T#[" in p for p in parts)))


def _input_paths(stage1, stage2, stage3):
    paths = [Path(p).resolve(strict=True) for p in (stage1, stage2, stage3)]
    if len(set(paths)) != 3 or any(not p.is_file() for p in paths):
        raise ImportPlanError("three distinct regular ZIP inputs required")
    return paths


def plan_three_stage(stage1: Path, stage2: Path, stage3: Path) -> dict:
    """Plan from ZIP directory entries only; payload integrity is not verified."""
    return _plan_inventory(*[_inventory(p) for p in _input_paths(stage1, stage2, stage3)])


def _plan_inventory(first, raw, clean):
    candidates = [p for p in first if p[-1] in CANDIDATES]
    if not any(p[-1] == "新增邊.csv" for p in candidates):
        raise ImportPlanError("stage 1 missing 新增邊.csv")
    if len({p[-1] for p in candidates}) != len(candidates):
        raise ImportPlanError("ambiguous stage 1 candidate files")
    kept, excluded = [], []
    for p in first:
        if _label(p) is not None:
            excluded.append(p)
        elif _legacy_train_like(p):
            raise ImportPlanError("unexpected train-like file outside stage 1 link subtrees")
        else:
            kept.append(p)
    if any(p in excluded for p in candidates):
        raise ImportPlanError("stage 1 candidate CSV inside excluded link directory")
    if not any(_label(p) and p[-1].lower().endswith(".txt") for p in raw):
        raise ImportPlanError("stage 2 missing labelled article TXT")
    if any(p[-1] == CLEANING_RECORD for p in raw):
        raise ImportPlanError("stage 2 appears to be a cleaned package")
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
        "Stage1": {"Action": "EXTRACT_WITH_LINK_SUBTREES_EXCLUDED",
                   "CandidateFiles": ["/".join(p) for p in candidates],
                   "KeepFiles": ["/".join(p) for p in kept],
                   "ExcludeFiles": ["/".join(p) for p in excluded]},
        "Stage2": {"Action": "COPY_ZIP_UNEXTRACTED", "MemberFiles": len(raw)},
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


def _verify_members(archive, stage, candidate_names):
    """Stream every member to EOF for zipfile CRC and returned-size checks.

    Only explicitly identified candidate CSV bytes are retained in memory.
    Cleaned labelled TXT must decode as UTF-8 and contain nonblank text.
    No content is published or extracted to disk.
    """
    total = 0
    count = 0
    candidates = {}
    for info in archive.infolist():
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
        size = 0
        with archive.open(info) as member:
            while chunk := member.read(READ_CHUNK):
                size += len(chunk)
                total += len(chunk)
                if (size > info.file_size or size > MAX_MEMBER_BYTES
                        or total > MAX_TOTAL_BYTES):
                    raise ImportPlanError(f"actual uncompressed size exceeds budget: {name}")
                if collected is not None:
                    if size > MAX_CANDIDATE_BYTES:
                        raise ImportPlanError(f"candidate CSV exceeds byte budget: {name}")
                    collected.extend(chunk)
                if decoder is not None:
                    text = decoder.decode(chunk)
                    if "\x00" in text:
                        raise ImportPlanError(f"NUL in cleaned article: {name}")
                    nonblank = nonblank or bool(text.strip())
        if size != info.file_size:
            raise ImportPlanError(f"uncompressed size mismatch: {name}")
        if decoder is not None:
            tail = decoder.decode(b"", final=True)
            if "\x00" in tail or not (nonblank or tail.strip()):
                raise ImportPlanError(f"empty or invalid cleaned article: {name}")
        if collected is not None:
            candidates[parts[-1]] = bytes(collected)
        count += 1
    return {"VerifiedMembers": count, "VerifiedUncompressedBytes": total}, candidates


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
            report = _plan_inventory(*[_inventory_open(z) for z in archives])
            stats = {}
            candidate_bytes = {}
            names = set(report["Stage1"]["CandidateFiles"])
            for stage, archive, digest in zip(("Stage1", "Stage2", "Stage3"), archives, hashes):
                verified, captured = _verify_members(archive, stage, names)
                stats[stage] = {"ArchiveSha256": digest, **verified}
                candidate_bytes.update(captured)
            if set(candidate_bytes) != {name.rsplit("/", 1)[-1] for name in names}:
                raise ImportPlanError("candidate capture mismatch")
            if hashes != [_archive_hash(h) for h in handles]:
                raise ImportPlanError("ZIP changed during verification")
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError,
            UnicodeError, zlib.error, lzma.LZMAError) as exc:
        raise ImportPlanError(f"ZIP payload verification failed: {exc}") from exc
    report.update({
        "Mode": "READ_ONLY_ZIP_PAYLOAD_VERIFICATION",
        "PayloadIntegrityVerified": True,
        "ArchiveVerification": stats,
        "CandidateSha256": {name: hashlib.sha256(data).hexdigest()
                            for name, data in sorted(candidate_bytes.items())},
    })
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
