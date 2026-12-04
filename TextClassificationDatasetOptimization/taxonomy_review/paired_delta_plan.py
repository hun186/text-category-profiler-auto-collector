"""Read-only additive taxonomy delta preview for the v12/v13 prompt contract."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path

from taxonomy_review.class_table_metadata import (
    DEFAULT_CSV, DEFAULT_TREE, HEADERS, MetadataError, rows_to_table,
)
from taxonomy_review.class_table_ai_proposals import parse_provenance
from taxonomy_review.ai_service import edge_service

TREE_HEADERS = ("#母類別", "子類別", "日期", "關係", "備註")
MAX_CSV_BYTES = 16_000_000
MAX_ROWS = 100_000
MAX_PROPOSALS = 1000
INPUT_NAMES = {
    "edges": "新增邊.csv",
    "new_metadata": "ClassTable_新增條目.csv",
    "old_node_metadata": "ClassTable_既有節點補充建議.csv",
    "revisions": "ClassTable_既有條目修訂建議.csv",
}


def _read_csv(path, header):
    # Parse and fingerprint the same bytes, not an atomic pair read.
    with path.open("rb") as handle:
        raw = handle.read(MAX_CSV_BYTES + 1)
    return _parse_csv_bytes(raw, header, str(path))


def _parse_csv_bytes(raw, header, source):
    if not isinstance(raw, bytes):
        raise MetadataError("CSV payload must be immutable bytes")
    if len(raw) > MAX_CSV_BYTES:
        raise MetadataError("CSV exceeds byte budget")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        names = tuple(next(reader, []))
        if not names or any(not n.strip() for n in names) or len(set(names)) != len(names):
            raise MetadataError("missing or duplicate CSV header")
        if header is not None and names != header:
            raise MetadataError(f"unexpected CSV columns {names!r}")
        rows = []
        for row in reader:
            if len(row) != len(names) or any("\x00" in cell for cell in row):
                raise MetadataError(f"malformed row near line {reader.line_num}")
            rows.append(tuple(row))
            if len(rows) > MAX_ROWS:
                raise MetadataError("too many CSV rows")
    except (UnicodeError, csv.Error) as exc:
        raise MetadataError(f"{source}: invalid CSV") from exc
    return hashlib.sha256(raw).hexdigest(), names, rows


def _key(row):
    return row[0], row[1], row[3]


def _hierarchy(row):
    # Legacy blank relations count as hierarchy; never rewrite them.
    return row[3].strip().casefold() in ("", "contains")


def _nodes(rows):
    return {label for row in rows for label in row[:2]}


def _validate_edges(rows, candidate=False):
    for row in rows:
        if any(not label.strip() for label in row[:2]):
            raise MetadataError("blank graph endpoint")
        if candidate and (any(label != label.strip() for label in row[:2])
                          or not row[3].strip() or row[3] != row[3].strip()):
            raise MetadataError("new edge requires exact endpoints and explicit relation")


def _metadata(rows):
    for label, ct, explanation, notes in rows:
        if not label.strip() or label != label.strip() or not ct.strip():
            raise MetadataError("invalid metadata label or empty CT")
    return rows_to_table([dict(zip(HEADERS, row)) for row in rows])


def _candidate_note(note, label):
    kind, fields = parse_provenance(note, label)
    if kind != "AI新增":
        raise MetadataError("metadata addition requires AI新增")
    return fields.get("AI服務")


def _reachable(adjacency, starts):
    seen, stack = set(), list(starts)
    while stack:
        node = stack.pop()
        if node not in seen:
            seen.add(node)
            stack.extend(adjacency.get(node, ()))
    return seen


def build_delta_plan(candidate_dir, base_tree=DEFAULT_TREE, base_class=DEFAULT_CSV):
    candidate_dir = Path(candidate_dir)
    base_tree, base_class = Path(base_tree), Path(base_class)
    inputs = {k: candidate_dir / name for k, name in INPUT_NAMES.items()}
    if not inputs["edges"].is_file():
        raise MetadataError("missing 新增邊.csv")
    present = {k: p for k, p in inputs.items() if p.exists()}
    paths = [base_tree, base_class, *present.values()]
    if len({p.resolve() for p in paths}) != len(paths):
        raise MetadataError("baseline and candidate paths must be distinct")
    candidate_bytes = {}
    for role, path in present.items():
        with path.open("rb") as handle:
            candidate_bytes[INPUT_NAMES[role]] = handle.read(MAX_CSV_BYTES + 1)
    return build_delta_plan_from_bytes(candidate_bytes, base_tree, base_class)


def build_delta_plan_from_bytes(candidate_bytes, base_tree=DEFAULT_TREE,
                                base_class=DEFAULT_CSV, *, cleaned_labels=None):
    """Use exact candidate bytes (e.g. verified ZIP members), no temp files.

    Optional cleaned labels are checked against the preview graph, not
    ClassTable metadata; this is not semantic or final committed validation.
    """
    base_tree, base_class = Path(base_tree), Path(base_class)
    if base_tree.resolve() == base_class.resolve():
        raise MetadataError("baseline paths must be distinct")
    with base_tree.open("rb") as handle:
        tree_bytes = handle.read(MAX_CSV_BYTES + 1)
    with base_class.open("rb") as handle:
        class_bytes = handle.read(MAX_CSV_BYTES + 1)
    return build_delta_plan_from_pair_bytes(candidate_bytes, tree_bytes, class_bytes,
                                            cleaned_labels=cleaned_labels)


def build_delta_plan_from_pair_bytes(candidate_bytes, tree_bytes, class_bytes, *, cleaned_labels=None):
    """Shared pure preview on exact immutable baseline and candidate bytes."""
    if not isinstance(candidate_bytes, dict):
        raise MetadataError("candidate payloads must be a dictionary")
    if set(candidate_bytes) - set(INPUT_NAMES.values()):
        raise MetadataError("unknown candidate CSV name")
    if INPUT_NAMES["edges"] not in candidate_bytes:
        raise MetadataError("missing 新增邊.csv")
    bt, _, original = _parse_csv_bytes(tree_bytes, TREE_HEADERS, "baseline TopicTree")
    bc, _, original_meta = _parse_csv_bytes(class_bytes, HEADERS, "baseline ClassTable")
    if not original or not original_meta:
        raise MetadataError("empty baseline table")
    base = _metadata(original_meta)
    _validate_edges(original)
    hashes = {"base_tree": bt, "base_class": bc}
    loaded = {}
    for role, filename in INPUT_NAMES.items():
        if filename not in candidate_bytes:
            continue
        header = TREE_HEADERS if role == "edges" else None if role == "revisions" else HEADERS
        digest, columns, rows = _parse_csv_bytes(candidate_bytes[filename], header, filename)
        if len(rows) > MAX_PROPOSALS:
            raise MetadataError("too many proposals")
        hashes[role] = digest
        loaded[role] = (columns, rows)
    proposed = loaded["edges"][1]
    _validate_edges(proposed)
    old_nodes = _nodes(original)
    conflicts, additions, existing_edges = [], [], []
    by_key = defaultdict(list)
    hierarchy_keys = set()
    for row in original:
        by_key[_key(row)].append(row)
        if _hierarchy(row):
            hierarchy_keys.add(row[:2])
    seen = set()
    for row in proposed:
        key = _key(row)
        if key in seen:
            conflicts.append({"Kind": "DUPLICATE_CANDIDATE_EDGE", "Edge": row})
            continue
        seen.add(key)
        # Exact historical replay is a no-op, even for legacy blank relations.
        if key in by_key:
            if row in by_key[key]:
                existing_edges.append(row)
            else:
                conflicts.append({"Kind": "EXISTING_EDGE_METADATA_DIFFERS",
                                  "Proposed": row, "Existing": by_key[key]})
            continue
        _validate_edges([row], candidate=True)
        if row[0] == row[1]:
            conflicts.append({"Kind": "SELF_EDGE", "Edge": row})
        elif _hierarchy(row) and row[:2] in hierarchy_keys:
            conflicts.append({"Kind": "LEGACY_HIERARCHY_EDGE_EXISTS", "Edge": row})
        else:
            additions.append(row)
            if _hierarchy(row):
                hierarchy_keys.add(row[:2])
    final_nodes = old_nodes | _nodes(additions)
    new_nodes = final_nodes - old_nodes
    base_labels = old_nodes | base.keys()
    new_labels = _nodes(proposed) - base_labels
    groups = defaultdict(set)
    for label in base_labels | new_labels:
        groups[label.strip().casefold()].add(label)
    for group in sorted(groups.values(), key=lambda g: sorted(g)):
        if len(group) > 1 and group & new_labels:
            conflicts.append({"Kind": "CASE_OR_WHITESPACE_COLLISION", "Labels": sorted(group)})
    adjacency = defaultdict(set)
    for row in [*original, *additions]:
        if _hierarchy(row):
            adjacency[row[0]].add(row[1])
    for row in additions:
        if _hierarchy(row) and row[0] in _reachable(adjacency, [row[1]]):
            conflicts.append({"Kind": "NEW_HIERARCHY_CYCLE", "Edge": row})
    unanchored = new_nodes - _reachable(adjacency, old_nodes)
    if unanchored:
        conflicts.append({"Kind": "NEW_NODES_WITHOUT_BASE_HIERARCHY_PATH",
                          "Labels": sorted(unanchored)})
    new_meta, existing_meta = {}, {}
    metadata_services = {}
    seen_labels = set()
    for role in ("new_metadata", "old_node_metadata"):
        table = _metadata(loaded.get(role, ((), []))[1])
        for label, value in sorted(table.items()):
            if label in seen_labels:
                conflicts.append({"Kind": "DUPLICATE_METADATA_PROPOSAL", "Label": label})
                continue
            seen_labels.add(label)
            if label in base:
                # Historical Notes are not subject to new-row provenance rules.
                if value == base[label]:
                    existing_meta[label] = value
                else:
                    conflicts.append({"Kind": "EXISTING_METADATA_DIFFERS_OR_ORPHAN",
                                      "Label": label, "Existing": base[label], "Proposed": value})
                continue
            service = _candidate_note(value["Notes"], label)
            if label not in (new_nodes if role == "new_metadata" else old_nodes):
                conflicts.append({"Kind": "METADATA_SCOPE_MISMATCH", "Role": role, "Label": label})
            else:
                new_meta[label] = value
                metadata_services[label] = service
    # Only new proposals participate; exact historical replays are not reattributed.
    edge_services = [edge_service(row[4]) for row in additions]
    declared = {name for name in metadata_services.values() if name is not None}
    explicit = declared | {name for name in edge_services if name is not None}
    if len(explicit) > 1:
        conflicts.append({"Kind": "AI_SERVICE_MISMATCH", "Services": sorted(explicit)})
    if declared and (None in edge_services or None in metadata_services.values()):
        conflicts.append({"Kind": "AI_SERVICE_MISSING_IN_V13_PROPOSALS"})
    revisions = None
    if "revisions" in loaded:
        columns, rows = loaded["revisions"]
        if rows:
            revisions = {"Columns": columns, "Rows": rows}
            conflicts.append({"Kind": "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED",
                              "Count": len(rows)})
    label_check = None
    if cleaned_labels is not None:
        labels = set(cleaned_labels)
        missing = sorted(labels - final_nodes)
        label_check = {"Scope": "EXACT_TOPIC_TREE_ENDPOINTS_IN_ADDITIVE_PREVIEW",
                       "CheckedLabels": sorted(labels),
                       "MissingLabels": missing,
                       "AllLabelsPresent": not missing}
        if missing:
            conflicts.append({"Kind": "CLEANED_LABEL_NOT_IN_PREVIEW_GRAPH", "Labels": missing})
    identity = hashlib.sha256(json.dumps(
        ["ATEI_PAIRED_ADDITIVE_PREVIEW_V1", hashes], sort_keys=True,
        separators=(",", ":")).encode("ascii")).hexdigest()
    return {
        "SchemaVersion": 1, "PlanId": identity, "InputSha256": hashes,
        "Mode": "READ_ONLY_ADDITIVE_PREVIEW",
        "Status": "REVIEW_CONFLICTS" if conflicts else "READY_FOR_HUMAN_REVIEW",
        "BaselineRows": {"TopicTree": len(original), "ClassTable": len(base)},
        "ProposedEdgeAdditions": additions,
        "IdenticalExistingEdges": existing_edges,
        "NewGraphNodes": sorted(new_nodes),
        "ProposedMetadataAdditions": new_meta,
        "IdenticalExistingMetadata": existing_meta,
        "NewGraphNodesWithoutMetadata": sorted(new_nodes - base.keys() - new_meta.keys()),
        "ExplicitRevisionReviewOnly": revisions,
        "AIServiceAttribution": {
            "Services": sorted(explicit),
            "UnmarkedEdgeCount": edge_services.count(None),
            "UnmarkedMetadataCount": sum(v is None for v in metadata_services.values()),
            "IdentityVerified": False,
        },
        "CleanedLabelCheck": label_check,
        "Conflicts": conflicts,
        "BaselinePreservationPolicy": "APPEND_ONLY_NO_EXISTING_ROW_REPLACEMENT",
        "Approved": False, "FilesModified": False, "CommittedBaselineVerified": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--base-tree", type=Path)
    parser.add_argument("--base-class", type=Path)
    args = parser.parse_args(argv)
    if (args.base_tree is None) != (args.base_class is None):
        parser.error("custom baseline requires both --base-tree and --base-class")
    try:
        report = build_delta_plan(args.candidate_dir, args.base_tree or DEFAULT_TREE,
                                  args.base_class or DEFAULT_CSV)
    except (OSError, MetadataError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
