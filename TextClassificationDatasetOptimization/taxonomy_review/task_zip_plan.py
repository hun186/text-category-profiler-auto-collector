"""Read-only, explicit three-stage ZIP inventory; never extracts or publishes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import stat
import zipfile

MAX_ENTRIES = 20000
MAX_TOTAL_BYTES = 2_000_000_000
MAX_MEMBER_BYTES = 100_000_000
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


def _inventory(path: Path) -> list[tuple[str, ...]]:
    rows = []
    # Case-folded namespace includes implicit parent directories.
    names: dict[tuple[str, ...], tuple[tuple[str, ...], bool]] = {}
    explicit = set()
    with zipfile.ZipFile(path) as archive:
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


def plan_three_stage(stage1: Path, stage2: Path, stage3: Path) -> dict:
    """Plan from ZIP directory entries only; payload integrity is not verified."""
    paths = [Path(p).resolve(strict=True) for p in (stage1, stage2, stage3)]
    if len(set(paths)) != 3 or any(not p.is_file() for p in paths):
        raise ImportPlanError("three distinct regular ZIP inputs required")
    first, raw, clean = [_inventory(p) for p in paths]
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for stage in ("stage1", "stage2", "stage3"):
        parser.add_argument("--" + stage, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = plan_three_stage(args.stage1, args.stage2, args.stage3)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
