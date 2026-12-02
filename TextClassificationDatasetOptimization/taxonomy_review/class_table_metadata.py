"""Read-only local subset of the upstream ClassTable/TopicTree CSV contract.

This module is stdlib-only. TopicTree owns graph edges; ClassTable owns display metadata.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

HEADERS = ("ClassLabel", "CT", "Explanation", "Notes")
TAXONOMY_DATA_DIR = Path(__file__).resolve().parents[1] / "ChatGPT提問模板"
DEFAULT_CSV = TAXONOMY_DATA_DIR / "2-2.ClassTable_old.csv"
DEFAULT_TREE = TAXONOMY_DATA_DIR / "2-1.TopicTree_old.csv"


class MetadataError(ValueError):
    """Invalid metadata or candidate/graph contract."""


def read_rows(path: str | Path) -> list[dict[str, str]]:
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if tuple(reader.fieldnames or ()) != HEADERS:
                raise MetadataError(f"{path}: expected CSV columns {HEADERS}, got {reader.fieldnames}")
            rows = []
            for line_no, row in enumerate(reader, 2):
                if None in row or any(value is None for value in row.values()):
                    raise MetadataError(f"{path}: malformed CSV row near line {line_no}")
                if not row["ClassLabel"] or not row["ClassLabel"].strip():
                    raise MetadataError(f"{path}: blank ClassLabel near line {line_no}")
                if row["ClassLabel"] != row["ClassLabel"].strip():
                    raise MetadataError(f"{path}: surrounding whitespace in ClassLabel {row['ClassLabel']!r}")
                if not row["CT"] or not row["CT"].strip():
                    raise MetadataError(f"{path}: blank CT for {row['ClassLabel']!r}")
                rows.append(row)
    except (csv.Error, UnicodeError) as exc:
        raise MetadataError(f"{path}: invalid CSV: {exc}") from exc
    return rows


def rows_to_table(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    table = {}
    for row in rows:
        label = row["ClassLabel"]
        if label in table:
            raise MetadataError(f"duplicate ClassLabel: {label!r}")
        table[label] = {"CT": row["CT"], "Explanation": row["Explanation"],
                        "Notes": row["Notes"]}
    return table


def load_class_table(path: str | Path = DEFAULT_CSV) -> dict[str, dict[str, str]]:
    """Return the dict-of-dicts API including optional Notes for provenance."""
    return rows_to_table(read_rows(path))


def table_to_csv(table: dict[str, dict[str, str]]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(HEADERS)
    for label in sorted(table):
        record = table[label]
        writer.writerow((label, record["CT"], record.get("Explanation", ""),
                         record.get("Notes", "")))
    return stream.getvalue()


def check_append_candidates(
    base_table: dict[str, dict[str, str]],
    candidates: dict[str, dict[str, str]],
) -> dict[str, object]:
    """Read-only preflight for new metadata rows before any manual append.

    This checks literal ClassLabel uniqueness, NOT whether an AI proposal
    has received human approval. The caller must still review CT and Notes.
    """
    conflicts = sorted(base_table.keys() & candidates.keys())
    if conflicts:
        raise MetadataError(
            f"cannot append existing ClassLabel(s): {conflicts}; "
            "submit a separate human-reviewed translation revision"
        )
    check_round_trip({**base_table, **candidates})
    return {
        "ExistingRows": len(base_table),
        "NewRows": len(candidates),
        "DuplicateClassLabels": [],
        "AppendHasNoIdConflict": True,
        "HumanApprovalGranted": False,
        "FilesModified": False,
    }


def check_round_trip(table: dict[str, dict[str, str]]) -> None:
    content = table_to_csv(table)
    stream = io.StringIO(content, newline="")
    reader = csv.DictReader(stream, strict=True)
    if tuple(reader.fieldnames or ()) != HEADERS:
        raise MetadataError("CSV serialization lost its column schema")
    recovered = rows_to_table(list(reader))
    normalized = {
        key: {"CT": value["CT"], "Explanation": value.get("Explanation", ""),
              "Notes": value.get("Notes", "")}
        for key, value in table.items()
    }
    if recovered != normalized:
        raise MetadataError("CSV round-trip lost metadata")


def topic_nodes(path: str | Path) -> set[str]:
    """Read union of graph endpoints; note and relation columns are not nodes."""
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = csv.reader(handle, strict=True)
            first = next(rows, None)
            if first is None:
                raise MetadataError(f"{path}: empty TopicTree")
            names = [cell.strip().lstrip("#").casefold() for cell in first[:2]]
            has_header = (
                len(names) >= 2
                and (
                    ("母類別" in names[0] and "子類別" in names[1])
                    or names in (["parent", "child"], ["source", "target"])
                )
            )
            nodes = set()
            iterator = rows if has_header else iter([first, *rows])
            for i, row in enumerate(iterator, 2 if has_header else 1):
                if len(row) < 2:
                    raise MetadataError(f"{path}: graph row {i} has fewer than two columns")
                parent, child = row[0], row[1]
                if not parent or not child:
                    raise MetadataError(f"{path}: empty graph endpoint near row {i}")
                # Preserve raw labels; one current graph endpoint has trailing whitespace.
                # Such anomalies are surfaced as set differences, not fatal graph errors.
                nodes.update((parent, child))
    except (csv.Error, UnicodeError) as exc:
        raise MetadataError(f"{path}: invalid graph CSV: {exc}") from exc
    return nodes

