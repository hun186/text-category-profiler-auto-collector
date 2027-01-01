"""Strictly read-only baseline taxonomy explorer, health auditor, and subgraph viewer.

Captures the paired taxonomy baseline (`2-1.TopicTree_old.csv` / `2-2.ClassTable_old.csv`)
exclusively via `backup_inspector._capture_live_pair_readonly` (no-create writer lock,
symlink/reparse rejection, double-read stability check, canonical `VersionId`), then
provides pure in-memory health auditing (iterative Tarjan SCC cycle detection,
duplicates, case/whitespace collisions, missing/orphan metadata), ranked search,
node lineage inspection, and zero-disk-write interactive local subgraph DAG preview.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
import html
import json
from pathlib import Path
from queue import Empty, Queue
import sys
import threading

from taxonomy_review.backup_inspector import BackupInspectorError, _capture_live_pair_readonly
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE, HEADERS, MetadataError
from taxonomy_review.paired_delta_plan import (
    TREE_HEADERS,
    _hierarchy,
    _metadata,
    _parse_csv_bytes,
    _validate_edges,
)
from taxonomy_review.taxonomy_topology_view import (
    _wrap_card_title,
    apply_scaled_window_bounds,
    configure_hidpi_ui,
    configure_readonly_copyable_text,
    layout_topology_graph,
    open_html_in_browser,
    scaled_px,
)

DEFAULT_SEARCH_LIMIT = 200
MAX_SEARCH_LIMIT = 1000
DEFAULT_ANCESTOR_DEPTH = 3
DEFAULT_DESCENDANT_DEPTH = 2
DEFAULT_SUBGRAPH_MAX_NODES = 80
MAX_SUBGRAPH_NODES = 250
MAX_ANCESTOR_PATHS = 16
MAX_ANCESTOR_PATH_DEPTH = 32
MAX_SIBLINGS_LISTED = 100
MAX_ANOMALY_SAMPLE = 100
MAX_ROOT_SAMPLE = 50

FILTER_MODES = (
    "ALL",
    "MISSING_METADATA",
    "ORPHAN_METADATA",
    "MULTI_PARENT",
    "ROOTS",
    "LEAVES",
    "HAS_ANOMALY",
)

FILTER_LABELS = {
    "ALL": "全部標籤",
    "MISSING_METADATA": "缺少 ClassTable",
    "ORPHAN_METADATA": "孤立 ClassTable（未在圖中）",
    "MULTI_PARENT": "多母類別節點",
    "ROOTS": "根節點（無階層母類別）",
    "LEAVES": "葉節點（無階層子類別）",
    "HAS_ANOMALY": "含結構異常",
}

BASELINE_NODE_STYLES = {
    "CENTER": {"fill": "#E8F0FE", "outline": "#1A73E8", "badge": "焦點節點"},
    "BASELINE": {"fill": "#F1F3F4", "outline": "#5F6368", "badge": "基準節點"},
    "MISSING_METADATA": {"fill": "#FEF7E0", "outline": "#E37400", "badge": "缺少 ClassTable"},
    "ANOMALY": {"fill": "#FCE8E6", "outline": "#D93025", "badge": "循環／異常"},
}


class BaselineExplorerError(ValueError):
    """Raised when the baseline pair cannot be safely captured or a query is invalid."""


def _tarjan_sccs(nodes: list[str], outgoing: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan SCC so arbitrarily deep graphs never hit Python recursion limits."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    cycles: list[list[str]] = []

    for start in nodes:
        if start in indices:
            continue
        call_stack: list[tuple[str, int]] = [(start, 0)]
        indices[start] = lowlink[start] = index_counter
        index_counter += 1
        tarjan_stack.append(start)
        on_stack.add(start)

        while call_stack:
            v, edge_idx = call_stack[-1]
            neighbors = outgoing.get(v, ())
            if edge_idx < len(neighbors):
                call_stack[-1] = (v, edge_idx + 1)
                w = neighbors[edge_idx]
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    tarjan_stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack:
                    if indices[w] < lowlink[v]:
                        lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if lowlink[v] == indices[v]:
                    component: list[str] = []
                    while True:
                        w = tarjan_stack.pop()
                        on_stack.remove(w)
                        component.append(w)
                        if w == v:
                            break
                    if len(component) >= 2:
                        cycles.append(sorted(component))
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]

    cycles.sort()
    return cycles


def _compute_audit(
    edges: list[dict],
    graph_nodes: list[str],
    metadata: dict[str, dict[str, str]],
    all_labels: list[str],
    parents_of: dict[str, list[str]],
    h_parents_of: dict[str, list[str]],
    h_children_of: dict[str, list[str]],
) -> tuple[dict, dict[str, list[str]]]:
    """Compute baseline health diagnostics and per-label structural anomaly tags."""
    edge_counter = Counter((e["Parent"], e["Child"], e["Relation"]) for e in edges)
    duplicate_edges = [
        {"Parent": parent, "Child": child, "Relation": relation, "Count": count}
        for (parent, child, relation), count in sorted(edge_counter.items())
        if count > 1
    ]

    self_loops_set = sorted({
        (e["Parent"], e["Relation"])
        for e in edges
        if e["Parent"] == e["Child"]
    })
    self_loops = [{"Label": label, "Relation": relation} for label, relation in self_loops_set]

    hierarchy_cycles = _tarjan_sccs(graph_nodes, h_children_of)

    folded_groups: dict[str, list[str]] = defaultdict(list)
    for label in all_labels:
        folded_groups[label.casefold()].append(label)
    case_collisions = [
        sorted(labels)
        for _, labels in sorted(folded_groups.items())
        if len(labels) >= 2
    ]

    whitespace_anomalies = sorted(label for label in graph_nodes if label != label.strip())

    blank_rel_edges = [
        {"Parent": e["Parent"], "Child": e["Child"], "Date": e["Date"]}
        for e in edges
        if not e["Relation"].strip()
    ]

    graph_set = set(graph_nodes)
    meta_set = set(metadata)
    missing_metadata = sorted(graph_set - meta_set)
    orphan_metadata = sorted(meta_set - graph_set)

    rel_counter = Counter((e["Relation"].strip() or "(blank)") for e in edges)
    relation_counts = dict(sorted(rel_counter.items()))

    roots = sorted(label for label in graph_nodes if not h_parents_of.get(label))
    leaves = sorted(label for label in graph_nodes if not h_children_of.get(label))
    multi_parent_nodes = [label for label in graph_nodes if len(parents_of.get(label, ())) >= 2]
    max_parent_count = max((len(parents_of.get(label, ())) for label in graph_nodes), default=0)

    hierarchy_edge_count = sum(1 for e in edges if e["IsHierarchy"])
    coverage_rate = (
        round(len(graph_set & meta_set) / len(graph_set), 4)
        if graph_set else None
    )

    node_anomalies: dict[str, list[str]] = defaultdict(list)
    for label in orphan_metadata:
        node_anomalies[label].append("ORPHAN_CLASSTABLE_ROW")
    for label in whitespace_anomalies:
        node_anomalies[label].append("WHITESPACE_ANOMALY")
    for group in case_collisions:
        for label in group:
            node_anomalies[label].append("CASE_COLLISION")
    for component in hierarchy_cycles:
        for label in component:
            node_anomalies[label].append("IN_HIERARCHY_CYCLE")
    for item in self_loops:
        label = item["Label"]
        if "SELF_LOOP" not in node_anomalies[label]:
            node_anomalies[label].append("SELF_LOOP")
    for item in duplicate_edges:
        node_anomalies[item["Parent"]].append("DUPLICATE_EDGE")
        node_anomalies[item["Child"]].append("DUPLICATE_EDGE")

    normalized_anomalies = {label: sorted(set(tags)) for label, tags in node_anomalies.items()}

    has_structural_issue = bool(
        hierarchy_cycles
        or self_loops
        or duplicate_edges
        or case_collisions
        or whitespace_anomalies
        or orphan_metadata
    )
    audit = {
        "SchemaVersion": 1,
        "HealthStatus": "ANOMALIES_DETECTED" if has_structural_issue else "HEALTHY",
        "HierarchyCycles": hierarchy_cycles,
        "SelfLoops": self_loops,
        "DuplicateGraphEdges": duplicate_edges,
        "CaseInsensitiveCollisions": case_collisions,
        "WhitespaceAnomalies": whitespace_anomalies,
        "BlankRelationEdgeCount": len(blank_rel_edges),
        "BlankRelationEdgeSample": blank_rel_edges[:MAX_ANOMALY_SAMPLE],
        "GraphNodesMissingMetadata": missing_metadata,
        "OrphanClassTableRows": orphan_metadata,
        "RelationCounts": relation_counts,
        "GraphStats": {
            "EdgeCount": len(edges),
            "HierarchyEdgeCount": hierarchy_edge_count,
            "NonHierarchyEdgeCount": len(edges) - hierarchy_edge_count,
            "GraphNodeCount": len(graph_nodes),
            "ClassTableRowCount": len(metadata),
            "AllLabelCount": len(all_labels),
            "MetadataCoverageRate": coverage_rate,
            "RootNodeCount": len(roots),
            "RootNodesSample": roots[:MAX_ROOT_SAMPLE],
            "LeafNodeCount": len(leaves),
            "MultiParentNodeCount": len(multi_parent_nodes),
            "MaxParentCount": max_parent_count,
        },
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }
    return audit, normalized_anomalies


def load_baseline_index(base_tree: str | Path = DEFAULT_TREE, base_class: str | Path = DEFAULT_CSV) -> dict:
    """Capture and index the live paired baseline strictly read-only."""
    try:
        pair = _capture_live_pair_readonly(base_tree, base_class)
    except (BackupInspectorError, MetadataError, ValueError, OSError) as exc:
        raise BaselineExplorerError(f"無法唯讀擷取現行基準雙表：{exc}") from exc

    try:
        _, _, tree_rows = _parse_csv_bytes(pair.tree_bytes, TREE_HEADERS, "baseline TopicTree")
        _, _, class_rows = _parse_csv_bytes(pair.class_bytes, HEADERS, "baseline ClassTable")
        _validate_edges(tree_rows)
        metadata = _metadata(class_rows)
    except (MetadataError, ValueError) as exc:
        raise BaselineExplorerError(f"基準雙表解析失敗：{exc}") from exc

    edges: list[dict] = []
    graph_node_set: set[str] = set()
    parents_set: dict[str, set[str]] = defaultdict(set)
    children_set: dict[str, set[str]] = defaultdict(set)
    h_parents_set: dict[str, set[str]] = defaultdict(set)
    h_children_set: dict[str, set[str]] = defaultdict(set)
    parent_edges_of: dict[str, list[dict]] = defaultdict(list)
    child_edges_of: dict[str, list[dict]] = defaultdict(list)

    for row in tree_rows:
        parent, child, date_val, relation, note = row
        is_hier = _hierarchy(row)
        edge = {
            "Parent": parent,
            "Child": child,
            "Date": date_val,
            "Relation": relation,
            "Note": note,
            "IsHierarchy": is_hier,
        }
        edges.append(edge)
        graph_node_set.add(parent)
        graph_node_set.add(child)
        parents_set[child].add(parent)
        children_set[parent].add(child)
        if is_hier:
            h_parents_set[child].add(parent)
            h_children_set[parent].add(child)
        parent_edges_of[child].append(edge)
        child_edges_of[parent].append(edge)

    graph_nodes = sorted(graph_node_set)
    all_labels = sorted(graph_node_set | set(metadata))
    parents_of = {label: sorted(parents_set[label]) for label in all_labels}
    children_of = {label: sorted(children_set[label]) for label in all_labels}
    h_parents_of = {label: sorted(h_parents_set[label]) for label in all_labels}
    h_children_of = {label: sorted(h_children_set[label]) for label in all_labels}

    audit, node_anomalies = _compute_audit(
        edges, graph_nodes, metadata, all_labels, parents_of, h_parents_of, h_children_of,
    )

    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_BASELINE_TAXONOMY_EXPLORER",
        "VersionId": pair.version_id,
        "TopicTreeSha256": pair.tree_sha256,
        "ClassTableSha256": pair.class_sha256,
        "BaseTreePath": str(Path(base_tree).absolute()),
        "BaseClassPath": str(Path(base_class).absolute()),
        "Edges": edges,
        "GraphNodes": graph_nodes,
        "Metadata": metadata,
        "AllLabels": all_labels,
        "ParentsOf": parents_of,
        "ChildrenOf": children_of,
        "HierarchyParentsOf": h_parents_of,
        "HierarchyChildrenOf": h_children_of,
        "ParentEdgesOf": dict(parent_edges_of),
        "ChildEdgesOf": dict(child_edges_of),
        "NodeAnomalies": node_anomalies,
        "Audit": audit,
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def audit_baseline_health(index: dict) -> dict:
    """Return the read-only health audit report for an indexed baseline pair."""
    if not isinstance(index, dict) or "Edges" not in index or "Metadata" not in index:
        raise BaselineExplorerError("invalid baseline index")
    audit = index.get("Audit")
    if isinstance(audit, dict):
        return audit
    audit, _ = _compute_audit(
        index["Edges"],
        index["GraphNodes"],
        index["Metadata"],
        index["AllLabels"],
        index["ParentsOf"],
        index["HierarchyParentsOf"],
        index["HierarchyChildrenOf"],
    )
    return audit


def search_taxonomy(
    index: dict,
    query: str = "",
    *,
    filter_mode: str = "ALL",
    limit: int = DEFAULT_SEARCH_LIMIT,
) -> dict:
    """Search and filter indexed baseline taxonomy labels with deterministic relevance ranking."""
    if filter_mode not in FILTER_MODES:
        raise BaselineExplorerError(f"unsupported filter_mode: {filter_mode!r}")
    if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= MAX_SEARCH_LIMIT):
        raise BaselineExplorerError(f"limit must be an integer between 1 and {MAX_SEARCH_LIMIT}")

    needle = (query or "").strip().casefold()
    graph_set = set(index["GraphNodes"])
    metadata = index["Metadata"]
    parents_of = index["ParentsOf"]
    children_of = index["ChildrenOf"]
    h_parents_of = index["HierarchyParentsOf"]
    h_children_of = index["HierarchyChildrenOf"]
    node_anomalies = index.get("NodeAnomalies", {})

    scored: list[tuple[int, str, dict]] = []
    for label in index["AllLabels"]:
        in_tree = label in graph_set
        in_meta = label in metadata
        anomalies = node_anomalies.get(label, [])
        if filter_mode == "MISSING_METADATA" and not (in_tree and not in_meta):
            continue
        if filter_mode == "ORPHAN_METADATA" and not (in_meta and not in_tree):
            continue
        if filter_mode == "MULTI_PARENT" and len(parents_of.get(label, ())) < 2:
            continue
        if filter_mode == "ROOTS" and not (in_tree and not h_parents_of.get(label)):
            continue
        if filter_mode == "LEAVES" and not (in_tree and not h_children_of.get(label)):
            continue
        if filter_mode == "HAS_ANOMALY" and not anomalies:
            continue

        meta = metadata.get(label, {})
        ct = meta.get("CT", "")
        explanation = meta.get("Explanation", "")
        notes = meta.get("Notes", "")

        if not needle:
            rank, match_field = 0, "ALL"
        else:
            label_cf = label.casefold()
            ct_cf = ct.casefold()
            if label_cf == needle:
                rank, match_field = 0, "LABEL_EXACT"
            elif label_cf.startswith(needle):
                rank, match_field = 1, "LABEL_PREFIX"
            elif needle in label_cf:
                rank, match_field = 2, "LABEL"
            elif ct_cf == needle:
                rank, match_field = 3, "CT_EXACT"
            elif needle in ct_cf:
                rank, match_field = 4, "CT"
            elif needle in explanation.casefold():
                rank, match_field = 5, "EXPLANATION"
            elif needle in notes.casefold():
                rank, match_field = 5, "NOTES"
            else:
                continue

        scored.append((
            rank,
            label,
            {
                "Label": label,
                "CT": ct,
                "InTopicTree": in_tree,
                "InClassTable": in_meta,
                "ParentCount": len(parents_of.get(label, ())),
                "ChildCount": len(children_of.get(label, ())),
                "Anomalies": list(anomalies),
                "MatchField": match_field,
            },
        ))

    scored.sort(key=lambda item: (item[0], item[1]))
    total = len(scored)
    sliced = [item[2] for item in scored[:limit]]
    return {
        "Query": (query or "").strip(),
        "FilterMode": filter_mode,
        "TotalMatches": total,
        "ReturnedCount": len(sliced),
        "Truncated": total > limit,
        "Results": sliced,
        "FilesModified": False,
    }


def _collect_ancestor_paths(
    label: str,
    h_parents_of: dict[str, list[str]],
    *,
    max_paths: int,
    max_depth: int,
) -> tuple[list[list[str]], bool]:
    """Iterative cycle-safe DFS upward along hierarchy edges returning root->label paths."""
    paths: list[list[str]] = []
    truncated = False
    stack: list[tuple[str, list[str], set[str]]] = [(label, [label], {label})]
    while stack:
        current, path, seen = stack.pop()
        parents = h_parents_of.get(current, [])
        if not parents:
            paths.append(list(reversed(path)))
            if len(paths) >= max_paths:
                if stack:
                    truncated = True
                break
            continue
        if len(path) >= max_depth:
            paths.append(list(reversed(path)))
            truncated = True
            if len(paths) >= max_paths:
                break
            continue
        pushed_any = False
        for parent in reversed(parents):
            if parent in seen:
                # Cycle encountered; preserve truncated trace without looping.
                paths.append(list(reversed(path)))
                truncated = True
                if len(paths) >= max_paths:
                    return paths, True
                continue
            pushed_any = True
            stack.append((parent, [*path, parent], seen | {parent}))
        if not pushed_any and not stack and not paths:
            paths.append(list(reversed(path)))
    return paths, truncated


def _count_descendants(label: str, h_children_of: dict[str, list[str]]) -> int:
    visited = {label}
    queue = deque(h_children_of.get(label, ()))
    while queue:
        node = queue.popleft()
        if node in visited:
            continue
        visited.add(node)
        for child in h_children_of.get(node, ()):
            if child not in visited:
                queue.append(child)
    return len(visited) - 1


def inspect_node(
    index: dict,
    label: str,
    *,
    max_ancestor_paths: int = MAX_ANCESTOR_PATHS,
    max_depth: int = MAX_ANCESTOR_PATH_DEPTH,
) -> dict:
    """Return full lineage, metadata, siblings, and anomaly details for one label."""
    if label not in index["AllLabels"]:
        raise BaselineExplorerError(f"分類標籤不存在於現行基準雙表：{label!r}")
    metadata = index["Metadata"]
    meta = metadata.get(label, {})
    in_tree = label in set(index["GraphNodes"])
    in_meta = label in metadata

    parents = [
        {
            "Label": e["Parent"],
            "CT": metadata.get(e["Parent"], {}).get("CT", ""),
            "Relation": e["Relation"],
            "Date": e["Date"],
            "Note": e["Note"],
        }
        for e in sorted(
            index["ParentEdgesOf"].get(label, ()),
            key=lambda e: (e["Parent"], e["Relation"], e["Date"]),
        )
    ]
    children = [
        {
            "Label": e["Child"],
            "CT": metadata.get(e["Child"], {}).get("CT", ""),
            "Relation": e["Relation"],
            "Date": e["Date"],
            "Note": e["Note"],
        }
        for e in sorted(
            index["ChildEdgesOf"].get(label, ()),
            key=lambda e: (e["Child"], e["Relation"], e["Date"]),
        )
    ]

    sibling_set: set[str] = set()
    for parent in index["HierarchyParentsOf"].get(label, ()):
        for sibling in index["HierarchyChildrenOf"].get(parent, ()):
            if sibling != label:
                sibling_set.add(sibling)
    all_siblings = sorted(sibling_set)

    ancestor_paths, paths_truncated = (
        _collect_ancestor_paths(
            label,
            index["HierarchyParentsOf"],
            max_paths=max(1, min(int(max_ancestor_paths), 64)),
            max_depth=max(1, min(int(max_depth), 64)),
        )
        if in_tree else ([], False)
    )

    return {
        "SchemaVersion": 1,
        "VersionId": index["VersionId"],
        "Label": label,
        "CT": meta.get("CT", ""),
        "Explanation": meta.get("Explanation", ""),
        "Notes": meta.get("Notes", ""),
        "InTopicTree": in_tree,
        "InClassTable": in_meta,
        "Parents": parents,
        "Children": children,
        "Siblings": all_siblings[:MAX_SIBLINGS_LISTED],
        "TotalSiblings": len(all_siblings),
        "DescendantCount": _count_descendants(label, index["HierarchyChildrenOf"]) if in_tree else 0,
        "AncestorPaths": ancestor_paths,
        "PathsTruncated": paths_truncated,
        "Anomalies": list(index.get("NodeAnomalies", {}).get(label, ())),
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def build_node_subgraph(
    index: dict,
    center_label: str,
    *,
    ancestor_depth: int = DEFAULT_ANCESTOR_DEPTH,
    descendant_depth: int = DEFAULT_DESCENDANT_DEPTH,
    max_nodes: int = DEFAULT_SUBGRAPH_MAX_NODES,
) -> dict:
    """Extract a bounded local DAG subgraph around `center_label` and lay it out."""
    if center_label not in index["AllLabels"]:
        raise BaselineExplorerError(f"分類標籤不存在於現行基準雙表：{center_label!r}")
    anc_depth = max(0, min(int(ancestor_depth), 10))
    desc_depth = max(0, min(int(descendant_depth), 10))
    cap = max(1, min(int(max_nodes), MAX_SUBGRAPH_NODES))

    selected: set[str] = {center_label}
    truncated = False

    def bfs_expand(adj: dict[str, list[str]], depth_limit: int) -> None:
        nonlocal truncated
        if depth_limit <= 0:
            return
        queue = deque([(center_label, 0)])
        seen = {center_label}
        while queue:
            node, depth = queue.popleft()
            if depth >= depth_limit:
                continue
            for nxt in adj.get(node, ()):
                if nxt in seen:
                    continue
                seen.add(nxt)
                if nxt not in selected:
                    if len(selected) >= cap:
                        truncated = True
                        return
                    selected.add(nxt)
                queue.append((nxt, depth + 1))

    bfs_expand(index["ParentsOf"], anc_depth)
    if not truncated:
        bfs_expand(index["ChildrenOf"], desc_depth)
    elif desc_depth > 0 and any(c not in selected for c in index["ChildrenOf"].get(center_label, ())):
        truncated = True

    metadata = index["Metadata"]
    node_anomalies = index.get("NodeAnomalies", {})
    parents_of_sub: dict[str, list[str]] = defaultdict(list)
    children_of_sub: dict[str, list[str]] = defaultdict(list)
    edges_out: list[dict] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for e in index["Edges"]:
        u, v = e["Parent"], e["Child"]
        if u in selected and v in selected:
            key = (u, v, e["Relation"])
            if key in seen_edges:
                continue
            seen_edges.add(key)
            edges_out.append({
                "Parent": u,
                "Child": v,
                "Date": e["Date"],
                "Relation": e["Relation"],
                "Note": e["Note"],
                "Kind": "BASELINE",
            })
            if u not in parents_of_sub[v]:
                parents_of_sub[v].append(u)
            if v not in children_of_sub[u]:
                children_of_sub[u].append(v)

    nodes_out: list[dict] = []
    for label in sorted(selected):
        anomalies = node_anomalies.get(label, [])
        if label == center_label:
            kind = "CENTER"
        elif "IN_HIERARCHY_CYCLE" in anomalies or "SELF_LOOP" in anomalies:
            kind = "ANOMALY"
        elif label not in metadata:
            kind = "MISSING_METADATA"
        else:
            kind = "BASELINE"
        meta = metadata.get(label, {})
        nodes_out.append({
            "Label": label,
            "Kind": kind,
            "CT": str(meta.get("CT", "")),
            "Explanation": str(meta.get("Explanation", "")),
            "Notes": str(meta.get("Notes", "")),
            "Anomalies": list(anomalies),
            "Parents": sorted(parents_of_sub[label]),
            "Children": sorted(children_of_sub[label]),
        })

    graph = {
        "Nodes": nodes_out,
        "Edges": edges_out,
        "HasConflicts": any(n["Kind"] == "ANOMALY" for n in nodes_out),
        "Summary": {
            "NodeCount": len(nodes_out),
            "EdgeCount": len(edges_out),
            "MissingMetadataCount": sum(1 for n in nodes_out if n["Label"] not in metadata),
            "AnomalyNodeCount": sum(1 for n in nodes_out if n["Anomalies"]),
        },
    }
    laid_out = layout_topology_graph(graph)
    return {
        **laid_out,
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_BASELINE_SUBGRAPH",
        "VersionId": index["VersionId"],
        "CenterLabel": center_label,
        "AncestorDepth": anc_depth,
        "DescendantDepth": desc_depth,
        "SubgraphTruncated": truncated,
        "FilesModified": False,
        "LockFileCreated": False,
        "Approved": False,
    }


def _format_subgraph_node_detail(node: dict) -> str:
    badge = BASELINE_NODE_STYLES.get(node.get("Kind"), BASELINE_NODE_STYLES["BASELINE"])["badge"]
    anomalies = "、".join(node.get("Anomalies") or []) or "無"
    parents = "、".join(node.get("Parents") or []) or "（局部圖中無母類別）"
    children = "、".join(node.get("Children") or []) or "（局部圖中無子類別）"
    return "\n".join([
        f"分類標籤 (ClassLabel)：{node['Label']}",
        f"中文名稱 (CT)：{node.get('CT') or '（無 ClassTable 中文名稱）'}",
        f"節點角色：{badge}",
        f"結構異常：{anomalies}",
        f"局部母類別：{parents}",
        f"局部子類別：{children}",
        f"Explanation：{node.get('Explanation') or '（無）'}",
        f"Notes：{node.get('Notes') or '（無）'}",
    ])


def render_baseline_subgraph_html(layout_data: dict, *, title: str | None = None) -> str:
    """Render a self-contained offline SVG/HTML viewer for a baseline local subgraph."""
    center = layout_data.get("CenterLabel", "")
    page_title = title or f"ATEI 基準雙表局部拓撲：{center}"
    width = int(layout_data["Width"])
    height = int(layout_data["Height"])
    svg_edges = []
    for edge in layout_data["PositionedEdges"]:
        x1, y1, x2, y2 = edge["X1"], edge["Y1"], edge["X2"], edge["Y2"]
        dx = max(36.0, abs(x2 - x1) * 0.45)
        cx1 = x1 + dx if x2 >= x1 else x1 - dx
        cx2 = x2 - dx if x2 >= x1 else x2 + dx
        is_contains = edge["Relation"].strip().casefold() in ("", "contains")
        color = "#5F6368" if is_contains else "#9334E6"
        dash = "" if is_contains else ' stroke-dasharray="6,4"'
        marker = "arrow-gray" if is_contains else "arrow-purple"
        svg_edges.append(
            f'<path class="edge" data-parent="{html.escape(edge["Parent"])}" '
            f'data-child="{html.escape(edge["Child"])}" '
            f'd="M {x1} {y1} C {cx1} {y1}, {cx2} {y2}, {x2} {y2}" '
            f'fill="none" stroke="{color}" stroke-width="2"{dash} marker-end="url(#{marker})" />'
        )

    svg_nodes = []
    node_payload = {}
    for idx, node in enumerate(layout_data["PositionedNodes"]):
        style = BASELINE_NODE_STYLES.get(node.get("Kind"), BASELINE_NODE_STYLES["BASELINE"])
        x, y, w, h = node["X"], node["Y"], node["Width"], node["Height"]
        title_lines = _wrap_card_title(node["Label"], width=34, max_lines=2)
        ct_lines = _wrap_card_title(node.get("CT") or f"[{style['badge']}]", width=22, max_lines=1)
        tspans = "".join(
            f'<tspan x="{x + 12}" dy="{"0" if i == 0 else "15"}">{html.escape(line)}</tspan>'
            for i, line in enumerate(title_lines)
        )
        ct_y = y + (46 if len(title_lines) == 1 else 58)
        svg_nodes.append(
            f'<g class="node" data-idx="{idx}" tabindex="0">'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" ry="10" '
            f'fill="{style["fill"]}" stroke="{style["outline"]}" stroke-width="2" />'
            f'<text x="{x + 12}" y="{y + 22}" font-size="12" font-weight="600" fill="#202124">{tspans}</text>'
            f'<text x="{x + 12}" y="{ct_y}" font-size="12" fill="#3C4043">{html.escape(ct_lines[0])}</text>'
            f"</g>"
        )
        node_payload[str(idx)] = _format_subgraph_node_detail(node)

    # Escape HTML-sensitive chars and JS line separators so JSON can never break out of <script>.
    safe_json = (
        json.dumps(node_payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    summary = layout_data["Summary"]
    safe_title = html.escape(page_title)
    trunc_banner = (
        '<div style="padding:8px 18px;background:#FEF7E0;color:#B06000;border-bottom:1px solid #FDD663;font-size:13px;">'
        f"注意：局部圖已達節點上限（{summary['NodeCount']} 個），其餘鄰接節點未展開。"
        "</div>"
        if layout_data.get("SubgraphTruncated") else ""
    )
    ver_short = html.escape(str(layout_data.get("VersionId", ""))[:16])
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
  body {{ font-family: "Microsoft JhengHei UI", "Segoe UI", sans-serif; margin: 0; background: #f8f9fa; color: #202124; }}
  header {{ padding: 12px 18px; background: #fff; border-bottom: 1px solid #dadce0; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
  .legend span {{ display: inline-block; margin-right: 12px; font-size: 13px; }}
  .dot {{ display: inline-block; width: 12px; height: 12px; border-radius: 3px; vertical-align: -2px; margin-right: 4px; border: 2px solid; }}
  .canvas-wrap {{ overflow: auto; max-height: 68vh; background: #fff; border-bottom: 1px solid #dadce0; }}
  .node {{ cursor: pointer; }}
  .node:hover rect {{ stroke-width: 3; filter: drop-shadow(0 2px 4px rgba(0,0,0,0.12)); }}
  #detail {{ margin: 12px 18px; padding: 12px; background: #fff; border: 1px solid #dadce0; border-radius: 8px; white-space: pre-wrap; font-family: Consolas, "Microsoft JhengHei UI", monospace; font-size: 13px; user-select: text; }}
</style>
</head>
<body>
<header>
  <div><strong>{safe_title}</strong>（基準雙表局部拓撲（唯讀）｜VersionId: {ver_short}…｜節點 {summary['NodeCount']} 個，邊 {summary['EdgeCount']} 條）</div>
  <div class="legend">
    <span><i class="dot" style="background:#E8F0FE;border-color:#1A73E8"></i>焦點節點</span>
    <span><i class="dot" style="background:#F1F3F4;border-color:#5F6368"></i>基準節點</span>
    <span><i class="dot" style="background:#FEF7E0;border-color:#E37400"></i>缺少 ClassTable</span>
    <span><i class="dot" style="background:#FCE8E6;border-color:#D93025"></i>循環／異常</span>
  </div>
</header>
{trunc_banner}
<div class="canvas-wrap">
  <svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <marker id="arrow-gray" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#5F6368"/></marker>
      <marker id="arrow-purple" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#9334E6"/></marker>
    </defs>
    {"".join(svg_edges)}
    {"".join(svg_nodes)}
  </svg>
</div>
<div id="detail">點選上方任一分類節點，可在此檢視與複製完整的英文標籤、中文名稱、Explanation 與 Notes。</div>
<script>
const DETAILS = {safe_json};
const box = document.getElementById("detail");
for (const el of document.querySelectorAll(".node")) {{
  el.addEventListener("click", () => {{
    box.textContent = DETAILS[el.dataset.idx] || "";
  }});
}}
</script>
</body>
</html>
"""


def format_health_report_text(index: dict, audit: dict | None = None) -> str:
    """Render a Traditional Chinese baseline taxonomy health audit summary."""
    a = audit if audit is not None else audit_baseline_health(index)
    stats = a["GraphStats"]
    cov = (
        f"{stats['MetadataCoverageRate'] * 100:.1f}%"
        if stats["MetadataCoverageRate"] is not None else "無資料"
    )
    status_label = "健康（未檢出結構異常）" if a["HealthStatus"] == "HEALTHY" else "檢出既有結構異常（唯讀診斷，未修改任何檔案）"
    lines = [
        "【現行基準雙表健康稽核（唯讀）】",
        f"健康狀態：{status_label}",
        f"VersionId：{index['VersionId']}",
        f"TopicTree SHA-256：{index['TopicTreeSha256']}",
        f"ClassTable SHA-256：{index['ClassTableSha256']}",
        "",
        "【規模與覆蓋率統計】",
        f"TopicTree 總邊數：{stats['EdgeCount']}（階層邊 {stats['HierarchyEdgeCount']}；非階層邊 {stats['NonHierarchyEdgeCount']}）",
        f"TopicTree 節點數：{stats['GraphNodeCount']}（根節點 {stats['RootNodeCount']}；葉節點 {stats['LeafNodeCount']}）",
        f"多母類別節點數：{stats['MultiParentNodeCount']}（單節點最多母類別：{stats['MaxParentCount']}）",
        f"ClassTable 條目數：{stats['ClassTableRowCount']}（圖節點覆蓋率：{cov}）",
        f"關係種類：{json.dumps(a['RelationCounts'], ensure_ascii=False)}",
        "",
        "【結構異常檢查】",
        f"階層循環（Tarjan SCC）：{len(a['HierarchyCycles'])} 組",
        f"自迴圈（Self-Loop）：{len(a['SelfLoops'])} 筆",
        f"重複邊（同母／子／關係）：{len(a['DuplicateGraphEdges'])} 組",
        f"大小寫碰撞：{len(a['CaseInsensitiveCollisions'])} 組",
        f"頭尾空白異常節點：{len(a['WhitespaceAnomalies'])} 個",
        f"空白關係邊：{a['BlankRelationEdgeCount']} 筆",
        f"孤立 ClassTable 列（未在圖中）：{len(a['OrphanClassTableRows'])} 筆",
        f"缺少 ClassTable 的圖節點：{len(a['GraphNodesMissingMetadata'])} 個（屬選填中繼資料）",
    ]
    if a["HierarchyCycles"]:
        lines.append("\n【階層循環明細】")
        lines.extend("  - " + " ↔ ".join(group) for group in a["HierarchyCycles"][:20])
    if a["SelfLoops"]:
        lines.append("\n【自迴圈明細】")
        lines.extend(f"  - {item['Label']} ({item['Relation'] or '(blank)'})" for item in a["SelfLoops"][:20])
    if a["DuplicateGraphEdges"]:
        lines.append("\n【重複邊明細（前 20 筆）】")
        lines.extend(
            f"  - {item['Parent']} → {item['Child']} ({item['Relation'] or '(blank)'}) ×{item['Count']}"
            for item in a["DuplicateGraphEdges"][:20]
        )
    if a["CaseInsensitiveCollisions"]:
        lines.append("\n【大小寫碰撞明細（前 20 組）】")
        lines.extend("  - " + " / ".join(group) for group in a["CaseInsensitiveCollisions"][:20])
    if a["WhitespaceAnomalies"]:
        lines.append("\n【頭尾空白異常明細】")
        lines.extend(f"  - {label!r}" for label in a["WhitespaceAnomalies"][:20])
    if a["OrphanClassTableRows"]:
        lines.append("\n【孤立 ClassTable 列（前 30 筆）】")
        lines.extend(f"  - {label}" for label in a["OrphanClassTableRows"][:30])
    lines.append("\n本報告僅供唯讀檢視與盤點，未建立鎖檔，亦未修改基準 CSV。")
    return "\n".join(lines)


def format_node_inspection_text(detail: dict) -> str:
    """Render Traditional Chinese inspection text for a single baseline taxonomy node."""
    anomalies = "、".join(detail.get("Anomalies") or []) or "無"
    lines = [
        f"分類標籤 (ClassLabel)：{detail['Label']}",
        f"中文名稱 (CT)：{detail['CT'] or '（無 ClassTable 中文名稱）'}",
        f"存在位置：TopicTree={'是' if detail['InTopicTree'] else '否'}｜ClassTable={'是' if detail['InClassTable'] else '否'}",
        f"結構異常：{anomalies}",
        f"Explanation：{detail['Explanation'] or '（無）'}",
        f"Notes：{detail['Notes'] or '（無）'}",
        f"下層階層後代總數：{detail['DescendantCount']}",
        "",
        f"【母類別（{len(detail['Parents'])}）】",
    ]
    if detail["Parents"]:
        for p in detail["Parents"]:
            ct_part = f"（{p['CT']}）" if p["CT"] else ""
            lines.append(f"  ↑ {p['Label']}{ct_part}  [{p['Relation'] or '(blank)'} | {p['Date']}]")
    else:
        lines.append("  （無）")
    lines.append(f"\n【子類別（{len(detail['Children'])}）】")
    if detail["Children"]:
        for c in detail["Children"]:
            ct_part = f"（{c['CT']}）" if c["CT"] else ""
            lines.append(f"  ↓ {c['Label']}{ct_part}  [{c['Relation'] or '(blank)'} | {c['Date']}]")
    else:
        lines.append("  （無）")
    lines.append(f"\n【祖先路徑（{len(detail['AncestorPaths'])}{'，已截斷' if detail['PathsTruncated'] else ''}）】")
    if detail["AncestorPaths"]:
        for path in detail["AncestorPaths"]:
            lines.append("  " + " → ".join(path))
    else:
        lines.append("  （無階層祖先路徑）")
    lines.append(f"\n【同層手足（顯示 {len(detail['Siblings'])} / {detail['TotalSiblings']}）】")
    if detail["Siblings"]:
        lines.append("  " + "、".join(detail["Siblings"]))
    else:
        lines.append("  （無）")
    return "\n".join(lines)


def open_baseline_explorer_window(
    parent,
    *,
    base_tree: str | Path = DEFAULT_TREE,
    base_class: str | Path = DEFAULT_CSV,
):
    """Open a strictly read-only Tkinter window for browsing and auditing the baseline pair."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    dpi_scale = configure_hidpi_ui(parent)
    win = tk.Toplevel(parent)
    win.title("ATEI 現行基準分類表瀏覽與健康稽核（唯讀）")
    apply_scaled_window_bounds(win, 1140, 760, 820, 560, dpi_scale)
    win.transient(parent)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(2, weight=1)

    state: dict = {"index": None, "results": Queue(), "selected_label": None}
    status_var = tk.StringVar(master=win, value="正在唯讀載入現行基準雙表…")
    query_var = tk.StringVar(master=win)
    filter_label_to_mode = {label: mode for mode, label in FILTER_LABELS.items()}
    filter_var = tk.StringVar(master=win, value=FILTER_LABELS["ALL"])

    top = ttk.Frame(win, padding=(12, 10, 12, 6))
    top.grid(row=0, column=0, sticky="ew")
    top.columnconfigure(1, weight=1)
    ttk.Label(top, text="關鍵字").grid(row=0, column=0, sticky="w", padx=(0, 6))
    query_entry = ttk.Entry(top, textvariable=query_var)
    query_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
    ttk.Label(top, text="篩選").grid(row=0, column=2, sticky="w", padx=(0, 6))
    filter_combo = ttk.Combobox(
        top,
        textvariable=filter_var,
        values=tuple(FILTER_LABELS[m] for m in FILTER_MODES),
        state="readonly",
        width=22,
    )
    filter_combo.grid(row=0, column=3, padx=(0, 8))
    search_btn = ttk.Button(top, text="搜尋", state="disabled")
    search_btn.grid(row=0, column=4, padx=(0, 6))
    reload_btn = ttk.Button(top, text="重新載入")
    reload_btn.grid(row=0, column=5, padx=(0, 6))
    subgraph_btn = ttk.Button(top, text="於瀏覽器檢視所選節點局部拓撲（零落盤）", state="disabled")
    subgraph_btn.grid(row=0, column=6)

    ttk.Label(win, textvariable=status_var, padding=(12, 0, 12, 6)).grid(
        row=1, column=0, sticky="w",
    )

    notebook = ttk.Notebook(win)
    notebook.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 12))

    # Tab 1: Search & Node Inspector
    browse_pane = ttk.Frame(notebook, padding=6)
    browse_pane.columnconfigure(0, weight=1)
    browse_pane.rowconfigure(0, weight=3)
    browse_pane.rowconfigure(1, weight=2)
    notebook.add(browse_pane, text="分類檢索與節點明細")

    tree_frame = ttk.Frame(browse_pane)
    tree_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
    tree_frame.columnconfigure(0, weight=1)
    tree_frame.rowconfigure(0, weight=1)
    cols = ("Label", "CT", "Tree", "Meta", "Parents", "Children", "Anomalies")
    result_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
    for col, heading, width in (
        ("Label", "ClassLabel", 280),
        ("CT", "中文名稱 (CT)", 200),
        ("Tree", "圖", 45),
        ("Meta", "表", 45),
        ("Parents", "母", 45),
        ("Children", "子", 45),
        ("Anomalies", "異常", 200),
    ):
        result_tree.heading(col, text=heading)
        result_tree.column(col, width=scaled_px(width, dpi_scale), anchor="w")
    t_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=result_tree.yview)
    result_tree.configure(yscrollcommand=t_scroll.set)
    result_tree.grid(row=0, column=0, sticky="nsew")
    t_scroll.grid(row=0, column=1, sticky="ns")

    detail_frame = ttk.Frame(browse_pane)
    detail_frame.grid(row=1, column=0, sticky="nsew")
    detail_frame.columnconfigure(0, weight=1)
    detail_frame.rowconfigure(0, weight=1)
    detail_text = tk.Text(detail_frame, wrap="word", font=("Microsoft JhengHei UI", 10), padx=8, pady=8)
    d_scroll = ttk.Scrollbar(detail_frame, orient="vertical", command=detail_text.yview)
    detail_text.configure(yscrollcommand=d_scroll.set)
    detail_text.grid(row=0, column=0, sticky="nsew")
    d_scroll.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(detail_text, win)

    # Tab 2: Health Audit
    audit_pane = ttk.Frame(notebook, padding=6)
    audit_pane.columnconfigure(0, weight=1)
    audit_pane.rowconfigure(0, weight=1)
    notebook.add(audit_pane, text="基準雙表健康稽核")
    audit_text = tk.Text(audit_pane, wrap="word", font=("Microsoft JhengHei UI", 10), padx=8, pady=8)
    a_scroll = ttk.Scrollbar(audit_pane, orient="vertical", command=audit_text.yview)
    audit_text.configure(yscrollcommand=a_scroll.set)
    audit_text.grid(row=0, column=0, sticky="nsew")
    a_scroll.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(audit_text, win)

    # Tab 3: Raw Audit JSON
    json_pane = ttk.Frame(notebook, padding=6)
    json_pane.columnconfigure(0, weight=1)
    json_pane.rowconfigure(0, weight=1)
    notebook.add(json_pane, text="原始稽核 JSON")
    json_text = tk.Text(json_pane, wrap="word", font=("Consolas", 10), padx=8, pady=8)
    j_scroll = ttk.Scrollbar(json_pane, orient="vertical", command=json_text.yview)
    json_text.configure(yscrollcommand=j_scroll.set)
    json_text.grid(row=0, column=0, sticky="nsew")
    j_scroll.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(json_text, win)

    def set_text(widget, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def run_search(_event=None) -> None:
        idx = state["index"]
        if idx is None:
            return
        mode = filter_label_to_mode.get(filter_var.get(), "ALL")
        res = search_taxonomy(idx, query_var.get(), filter_mode=mode, limit=DEFAULT_SEARCH_LIMIT)
        for item_id in result_tree.get_children():
            result_tree.delete(item_id)
        for row in res["Results"]:
            result_tree.insert(
                "",
                "end",
                values=(
                    row["Label"],
                    row["CT"],
                    "✓" if row["InTopicTree"] else "—",
                    "✓" if row["InClassTable"] else "—",
                    row["ParentCount"],
                    row["ChildCount"],
                    ",".join(row["Anomalies"]),
                ),
            )
        state["selected_label"] = None
        subgraph_btn.configure(state="disabled")
        set_text(detail_text, "請在上方列表選取任一分類標籤以檢視完整譜系與中繼資料。")
        trunc_note = "（已截斷至 200 筆，請縮小關鍵字）" if res["Truncated"] else ""
        status_var.set(
            f"VersionId {idx['VersionId'][:16]}…｜符合 {res['TotalMatches']} 筆，顯示 {res['ReturnedCount']} 筆{trunc_note}（唯讀）"
        )

    def on_select(_event=None) -> None:
        idx = state["index"]
        if idx is None:
            return
        sel = result_tree.selection()
        if not sel:
            state["selected_label"] = None
            subgraph_btn.configure(state="disabled")
            return
        label = result_tree.item(sel[0], "values")[0]
        state["selected_label"] = label
        subgraph_btn.configure(state="normal")
        try:
            detail = inspect_node(idx, label)
            set_text(detail_text, format_node_inspection_text(detail))
        except Exception as exc:
            set_text(detail_text, f"無法檢視節點明細：{exc}")

    def open_selected_subgraph() -> None:
        idx = state["index"]
        label = state["selected_label"]
        if idx is None or not label:
            return
        try:
            layout_data = build_node_subgraph(idx, label)
            html_doc = render_baseline_subgraph_html(layout_data)
            open_html_in_browser(html_doc)
        except Exception as exc:
            messagebox.showerror("局部拓撲開啟失敗", f"無法開啟瀏覽器檢視：{exc}", parent=win)

    def start_load() -> None:
        search_btn.configure(state="disabled")
        reload_btn.configure(state="disabled")
        subgraph_btn.configure(state="disabled")
        status_var.set("正在唯讀擷取並索引現行基準雙表…")

        def worker():
            try:
                loaded = load_baseline_index(base_tree, base_class)
                state["results"].put(("loaded", loaded))
            except Exception as exc:
                state["results"].put(("error", f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=worker, daemon=True).start()
        win.after(80, poll)

    def poll() -> None:
        if not win.winfo_exists():
            return
        try:
            kind, value = state["results"].get_nowait()
        except Empty:
            win.after(80, poll)
            return
        reload_btn.configure(state="normal")
        if kind == "loaded":
            state["index"] = value
            search_btn.configure(state="normal")
            audit = audit_baseline_health(value)
            set_text(audit_text, format_health_report_text(value, audit))
            set_text(json_text, json.dumps(audit, ensure_ascii=False, indent=2))
            run_search()
        else:
            state["index"] = None
            status_var.set(f"載入基準雙表失敗：{value}")
            set_text(audit_text, f"無法完成基準雙表健康稽核：\n{value}")

    search_btn.configure(command=run_search)
    reload_btn.configure(command=start_load)
    subgraph_btn.configure(command=open_selected_subgraph)
    query_entry.bind("<Return>", run_search)
    filter_combo.bind("<<ComboboxSelected>>", run_search)
    result_tree.bind("<<TreeviewSelect>>", on_select)

    start_load()
    return win


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Strictly read-only baseline taxonomy explorer and health auditor")
    parser.add_argument("--base-tree", type=Path, default=None)
    parser.add_argument("--base-class", type=Path, default=None)
    parser.add_argument("--audit", action="store_true", help="Print baseline health audit summary")
    parser.add_argument("--search", default=None, help="Search query across Label, CT, Explanation, Notes")
    parser.add_argument("--filter", dest="filter_mode", default="ALL", choices=FILTER_MODES)
    parser.add_argument("--limit", type=int, default=DEFAULT_SEARCH_LIMIT)
    parser.add_argument("--node", default=None, help="Inspect lineage and metadata for one exact ClassLabel")
    parser.add_argument("--subgraph", default=None, help="Build local DAG subgraph layout for one exact ClassLabel")
    parser.add_argument("--ancestor-depth", type=int, default=DEFAULT_ANCESTOR_DEPTH)
    parser.add_argument("--descendant-depth", type=int, default=DEFAULT_DESCENDANT_DEPTH)
    parser.add_argument("--max-nodes", type=int, default=DEFAULT_SUBGRAPH_MAX_NODES)
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    args = parser.parse_args(argv)

    if (args.base_tree is None) != (args.base_class is None):
        print("ERROR: --base-tree and --base-class must be supplied together", file=sys.stderr)
        return 2
    base_tree = args.base_tree if args.base_tree is not None else DEFAULT_TREE
    base_class = args.base_class if args.base_class is not None else DEFAULT_CSV

    try:
        index = load_baseline_index(base_tree, base_class)
        if args.subgraph is not None:
            payload = build_node_subgraph(
                index,
                args.subgraph,
                ancestor_depth=args.ancestor_depth,
                descendant_depth=args.descendant_depth,
                max_nodes=args.max_nodes,
            )
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                s = payload["Summary"]
                print(
                    f"局部拓撲：{payload['CenterLabel']}（節點 {s['NodeCount']} 個，邊 {s['EdgeCount']} 條"
                    f"{'，已截斷' if payload['SubgraphTruncated'] else ''}）"
                )
            return 0
        if args.node is not None:
            detail = inspect_node(index, args.node)
            if args.json:
                print(json.dumps(detail, ensure_ascii=False, indent=2))
            else:
                print(format_node_inspection_text(detail))
            return 0
        if args.search is not None or args.filter_mode != "ALL":
            result = search_taxonomy(index, args.search or "", filter_mode=args.filter_mode, limit=args.limit)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"符合 {result['TotalMatches']} 筆，顯示 {result['ReturnedCount']} 筆：")
                for row in result["Results"]:
                    ct_part = f" — {row['CT']}" if row["CT"] else ""
                    anom_part = f" [異常: {','.join(row['Anomalies'])}]" if row["Anomalies"] else ""
                    print(f"- {row['Label']}{ct_part}{anom_part}")
            return 0
        audit = audit_baseline_health(index)
        if args.json:
            print(json.dumps({**audit, "VersionId": index["VersionId"]}, ensure_ascii=False, indent=2))
        else:
            print(format_health_report_text(index, audit))
        return 0
    except BaselineExplorerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
