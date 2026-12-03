"""ATEI-006 strictly read-only multi-task three-way paired taxonomy merge preview.

Evaluates 2..N task deltas against one immutable common base `PairVersion`
purely in memory (zero disk writes, zero production CSV mutations).

Safety invariants:
- No silent union, no silent overwrite, no silent deletion:
  - Any per-task conflict blocks the entire merge.
  - Any cross-task edge attribute/relation mismatch, ClassTable metadata
    mismatch, case-insensitive node/label collision, or combined hierarchy
    cycle blocks the entire merge (`Status == "MERGE_CONFLICTS_BLOCKED"`,
    merged candidate is `None`).
  - Byte-for-byte identical additions proposed by multiple tasks are never
    silently collapsed; they are explicitly disclosed in
    `SharedIdenticalEdgeAdditions` and `SharedIdenticalMetadataAdditions`.
- When conflict-free, verifies BOTH:
  1. Every original task replays against the merged candidate as an exact
     conflict-free no-op (`ReplayNoOpVerified == True`).
  2. Applying the tasks sequentially one-by-one via `materialize_candidate_pair`
     in `SerializedTaskOrder` produces the exact byte-for-byte identical
     `PairVersion` (`SequentialCommitEquivalenceVerified == True`).
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json

from taxonomy_review import paired_candidate_materialization as mat
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review.paired_version_store import PairVersion, make_pair_version

MAX_MERGE_TASKS = 32


class ThreeWayMergeError(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _validate_task_spec(spec, index, seen_ids, base_version_id):
    if not isinstance(spec, dict):
        raise ThreeWayMergeError(f"task[{index}] must be a dict")
    allowed = {"TaskId", "CandidateBytes", "CleanedLabels", "ExpectedReview", "BaseVersionId"}
    required = {"TaskId", "CandidateBytes"}
    if not required.issubset(spec) or not set(spec).issubset(allowed):
        raise ThreeWayMergeError(f"task[{index}] has invalid schema keys")
    task_id = spec["TaskId"]
    if (not isinstance(task_id, str) or not task_id or task_id != task_id.strip()
            or any(ord(ch) < 32 for ch in task_id)):
        raise ThreeWayMergeError(f"task[{index}] has invalid TaskId")
    if task_id in seen_ids:
        raise ThreeWayMergeError(f"duplicate TaskId in merge batch: {task_id!r}")
    seen_ids.add(task_id)

    if "BaseVersionId" in spec and spec["BaseVersionId"] is not None:
        if spec["BaseVersionId"] != base_version_id:
            raise ThreeWayMergeError(
                f"task {task_id!r} base version differs from common base {base_version_id}"
            )
    proposals = spec["CandidateBytes"]
    if not isinstance(proposals, dict):
        raise ThreeWayMergeError(f"task {task_id!r} CandidateBytes must be a dict")
    proposals = dict(proposals)

    cleaned = spec.get("CleanedLabels")
    if cleaned is not None:
        if isinstance(cleaned, (str, bytes)):
            raise ThreeWayMergeError(f"task {task_id!r} CleanedLabels must be a collection")
        cleaned = tuple(cleaned)
        if any(not isinstance(label, str) or not label for label in cleaned):
            raise ThreeWayMergeError(f"task {task_id!r} contains invalid cleaned label")

    expected_review = spec.get("ExpectedReview")
    if expected_review is not None and not isinstance(expected_review, dict):
        raise ThreeWayMergeError(f"task {task_id!r} ExpectedReview must be a dict")

    return {
        "TaskId": task_id,
        "CandidateBytes": proposals,
        "CleanedLabels": cleaned,
        "ExpectedReview": expected_review,
    }


def _detect_combined_cycles(base_edges, merged_edges):
    adjacency = defaultdict(list)
    for row in (*base_edges, *merged_edges):
        if delta._hierarchy(row):
            adjacency[row[0]].append(row[1])
    cycles = []
    seen = set()
    for row in merged_edges:
        if not delta._hierarchy(row):
            continue
        parent, child = row[0], row[1]
        if parent in delta._reachable(adjacency, [child]):
            key = (parent, child, row[3])
            if key not in seen:
                seen.add(key)
                cycles.append({
                    "Kind": "CROSS_TASK_HIERARCHY_CYCLE",
                    "Parent": parent,
                    "Child": child,
                    "Relation": row[3],
                })
    return cycles


def preview_three_way_merge(base, tasks, *, max_tasks=MAX_MERGE_TASKS):
    """Strictly read-only three-way merge preview for 2..N tasks on a common base.

    Returns `(report, merged_pair_or_None)`. Never writes to disk.
    """
    if not isinstance(base, PairVersion) or base != make_pair_version(base.tree_bytes, base.class_bytes):
        raise ThreeWayMergeError("valid immutable common base PairVersion required")
    if type(max_tasks) is not int or not 2 <= max_tasks <= MAX_MERGE_TASKS:
        raise ThreeWayMergeError(f"max_tasks must be an integer between 2 and {MAX_MERGE_TASKS}")
    if isinstance(tasks, (str, bytes, dict)):
        raise ThreeWayMergeError("tasks must be a sequence of task specifications")
    task_list = list(tasks)
    if len(task_list) < 2:
        raise ThreeWayMergeError("three-way merge requires at least 2 tasks")
    if len(task_list) > max_tasks:
        raise ThreeWayMergeError(f"task count exceeds maximum merge budget ({max_tasks})")

    seen_ids = set()
    validated_tasks = [
        _validate_task_spec(spec, idx, seen_ids, base.version_id)
        for idx, spec in enumerate(task_list)
    ]

    _, _, base_tree_rows = delta._parse_csv_bytes(base.tree_bytes, delta.TREE_HEADERS, "base TopicTree")
    _, _, base_class_rows = delta._parse_csv_bytes(base.class_bytes, delta.HEADERS, "base ClassTable")
    base_nodes = delta._nodes(base_tree_rows)
    base_node_fold = {node.casefold(): node for node in base_nodes}
    base_meta_fold = {row[0].casefold(): row[0] for row in base_class_rows}

    conflicts = []
    per_task_summaries = []
    per_task_reviews = []

    for task in validated_tasks:
        tid = task["TaskId"]
        review = delta.build_delta_plan_from_pair_bytes(
            task["CandidateBytes"],
            base.tree_bytes,
            base.class_bytes,
            cleaned_labels=task["CleanedLabels"],
        )
        if task["ExpectedReview"] is not None and _canonical(review) != _canonical(task["ExpectedReview"]):
            raise ThreeWayMergeError(f"task {tid!r} delta review changed since preview")
        per_task_reviews.append((task, review))
        per_task_summaries.append({
            "TaskId": tid,
            "PlanId": review["PlanId"],
            "Status": review["Status"],
            "ProposedEdgeCount": len(review["ProposedEdgeAdditions"]),
            "ProposedMetadataCount": len(review["ProposedMetadataAdditions"]),
            "ConflictCount": len(review["Conflicts"]),
        })
        if review["Conflicts"] or review["Status"] != "READY_FOR_HUMAN_REVIEW":
            conflicts.append({
                "Kind": "PER_TASK_CONFLICT",
                "TaskId": tid,
                "TaskStatus": review["Status"],
                "TaskConflicts": list(review["Conflicts"]),
            })

    # Cross-task edge analysis (preserving serialized task order).
    edge_by_key = {}       # (parent, child, relation) -> (row, [task_ids])
    pair_task_relations = defaultdict(lambda: defaultdict(set))  # (parent, child) -> {tid: {rel}}
    node_fold_owner = dict(base_node_fold)
    node_source_task = {node: "<BASE>" for node in base_nodes}
    merged_edges = []
    shared_edges = []

    for task, review in per_task_reviews:
        tid = task["TaskId"]
        for raw_row in review["ProposedEdgeAdditions"]:
            row = tuple(raw_row)
            # Check casefold node collisions against base and earlier tasks.
            for label in row[:2]:
                folded = label.casefold()
                existing_label = node_fold_owner.get(folded)
                if existing_label is not None and existing_label != label:
                    conflicts.append({
                        "Kind": "CROSS_TASK_NODE_CASE_COLLISION",
                        "Label": label,
                        "ConflictingLabel": existing_label,
                        "TaskId": tid,
                        "OtherTaskId": node_source_task[existing_label],
                    })
                elif existing_label is None:
                    node_fold_owner[folded] = label
                    node_source_task[label] = tid

            pair_key = (row[0], row[1])
            pair_task_relations[pair_key][tid].add(row[3])
            key = delta._key(row)
            if key in edge_by_key:
                prev_row, owners = edge_by_key[key]
                if prev_row != row:
                    conflicts.append({
                        "Kind": "CROSS_TASK_EDGE_ATTRIBUTE_CONFLICT",
                        "Parent": row[0],
                        "Child": row[1],
                        "Relation": row[3],
                        "FirstRow": list(prev_row),
                        "ConflictingRow": list(row),
                        "FirstTaskId": owners[0],
                        "TaskId": tid,
                    })
                else:
                    owners.append(tid)
                continue
            edge_by_key[key] = (row, [tid])
            merged_edges.append(row)

    # Order-independent cross-task relation check: if multiple tasks touch the same
    # (parent, child) endpoints, every such task must propose the exact same relation set.
    for (parent, child), rels_by_task in sorted(pair_task_relations.items()):
        if len(rels_by_task) < 2:
            continue
        task_items = list(rels_by_task.items())
        first_tid, first_rels = task_items[0]
        for other_tid, other_rels in task_items[1:]:
            if other_rels != first_rels:
                conflicts.append({
                    "Kind": "CROSS_TASK_EDGE_RELATION_CONFLICT",
                    "Parent": parent,
                    "Child": child,
                    "TaskId": other_tid,
                    "Relations": sorted(other_rels),
                    "OtherTaskId": first_tid,
                    "ConflictingRelations": sorted(first_rels),
                })

    for (prev_row, owners) in edge_by_key.values():
        if len(owners) > 1:
            shared_edges.append({"Row": list(prev_row), "TaskIds": list(owners)})

    # Cross-task ClassTable metadata analysis (preserving serialized task order).
    meta_by_label = {}     # label -> (row_tuple, [task_ids])
    meta_fold_owner = dict(base_meta_fold)
    meta_source_task = {row[0]: "<BASE>" for row in base_class_rows}
    merged_meta = []
    shared_meta = []

    for task, review in per_task_reviews:
        tid = task["TaskId"]
        for label, value in sorted(review["ProposedMetadataAdditions"].items()):
            row = (label, value["CT"], value["Explanation"], value["Notes"])
            folded = label.casefold()
            existing_label = meta_fold_owner.get(folded)
            if existing_label is not None and existing_label != label:
                conflicts.append({
                    "Kind": "CROSS_TASK_METADATA_CASE_COLLISION",
                    "ClassLabel": label,
                    "ConflictingLabel": existing_label,
                    "TaskId": tid,
                    "OtherTaskId": meta_source_task[existing_label],
                })
                continue
            if label in meta_by_label:
                prev_row, owners = meta_by_label[label]
                if prev_row != row:
                    conflicts.append({
                        "Kind": "CROSS_TASK_METADATA_CONFLICT",
                        "ClassLabel": label,
                        "FirstEntry": {
                            "CT": prev_row[1],
                            "Explanation": prev_row[2],
                            "Notes": prev_row[3],
                        },
                        "ConflictingEntry": {
                            "CT": row[1],
                            "Explanation": row[2],
                            "Notes": row[3],
                        },
                        "FirstTaskId": owners[0],
                        "TaskId": tid,
                    })
                else:
                    owners.append(tid)
                continue
            meta_fold_owner[folded] = label
            meta_source_task[label] = tid
            meta_by_label[label] = (row, [tid])
            merged_meta.append(row)

    for (prev_row, owners) in meta_by_label.values():
        if len(owners) > 1:
            shared_meta.append({"ClassLabel": prev_row[0], "TaskIds": list(owners)})

    # Detect cross-task new-node metadata asymmetry (one task introduces a new node
    # without ClassTable metadata while another introduces the same node with metadata).
    new_node_tasks = defaultdict(list)
    for task, review in per_task_reviews:
        tid = task["TaskId"]
        proposed_meta_keys = set(review["ProposedMetadataAdditions"])
        for label in review["NewGraphNodes"]:
            new_node_tasks[label].append((tid, label in proposed_meta_keys))
    for label, entries in sorted(new_node_tasks.items()):
        if len(entries) > 1:
            with_meta = [tid for tid, has_m in entries if has_m]
            without_meta = [tid for tid, has_m in entries if not has_m]
            if with_meta and without_meta:
                conflicts.append({
                    "Kind": "CROSS_TASK_NEW_NODE_METADATA_ASYMMETRY",
                    "ClassLabel": label,
                    "TasksWithMetadata": with_meta,
                    "TasksWithoutMetadata": without_meta,
                })

    # Detect cross-task hierarchy cycles across the combined graph.
    if merged_edges:
        conflicts.extend(_detect_combined_cycles(base_tree_rows, merged_edges))

    serialized_order = [t["TaskId"] for t in validated_tasks]

    if conflicts:
        report = {
            "SchemaVersion": 1,
            "Mode": "READ_ONLY_THREE_WAY_MERGE_PREVIEW",
            "Status": "MERGE_CONFLICTS_BLOCKED",
            "CommonBaseVersionId": base.version_id,
            "SerializedTaskOrder": serialized_order,
            "Tasks": per_task_summaries,
            "SharedIdenticalEdgeAdditions": shared_edges,
            "SharedIdenticalMetadataAdditions": shared_meta,
            "Conflicts": conflicts,
            "MergedCandidateVersionId": None,
            "AddedRows": {"TopicTree": 0, "ClassTable": 0},
            "SequentialCommitSteps": [],
            "SequentialCommitEquivalenceVerified": False,
            "ReplayNoOpVerified": False,
            "SilentResolutionAllowed": False,
            "Approved": False,
            "CommittedGeneration": False,
            "FilesModified": False,
            "TrainingManifestRequired": False,
        }
        report["MergePreviewId"] = hashlib.sha256(
            _canonical(["ATEI_THREE_WAY_MERGE_PREVIEW_V1", report])
        ).hexdigest()
        return report, None

    # Conflict-free: materialize combined candidate purely in memory.
    tree_bytes = mat._append_rows(base.tree_bytes, delta.TREE_HEADERS, merged_edges, "merged TopicTree")
    class_bytes = mat._append_rows(base.class_bytes, delta.HEADERS, merged_meta, "merged ClassTable")
    merged_pair = make_pair_version(tree_bytes, class_bytes)

    # Verify every original task replays against the merged candidate as an exact no-op.
    for task, _ in per_task_reviews:
        replay = delta.build_delta_plan_from_pair_bytes(
            task["CandidateBytes"],
            merged_pair.tree_bytes,
            merged_pair.class_bytes,
            cleaned_labels=task["CleanedLabels"],
        )
        if replay["Conflicts"] or replay["ProposedEdgeAdditions"] or replay["ProposedMetadataAdditions"]:
            raise ThreeWayMergeError(
                f"merged candidate replay for task {task['TaskId']!r} is not an exact no-op"
            )

    # Verify step-by-step sequential materialization yields the exact byte-for-byte PairVersion.
    current_pair = base
    sequential_steps = []
    for task, _ in per_task_reviews:
        step_review = delta.build_delta_plan_from_pair_bytes(
            task["CandidateBytes"],
            current_pair.tree_bytes,
            current_pair.class_bytes,
            cleaned_labels=task["CleanedLabels"],
        )
        step_report, next_pair = mat.materialize_candidate_pair(
            current_pair,
            task["CandidateBytes"],
            step_review,
            cleaned_labels=task["CleanedLabels"],
        )
        sequential_steps.append({
            "TaskId": task["TaskId"],
            "BaseVersionId": current_pair.version_id,
            "ResultVersionId": next_pair.version_id,
            "MaterializationId": step_report["MaterializationId"],
            "AddedRows": dict(step_report["AddedRows"]),
            "NoChanges": step_report["NoChanges"],
        })
        current_pair = next_pair

    if current_pair != merged_pair:
        raise ThreeWayMergeError(
            "sequential task materialization diverged from three-way merged candidate"
        )

    report = {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_THREE_WAY_MERGE_PREVIEW",
        "Status": "MERGE_READY_FOR_HUMAN_REVIEW",
        "CommonBaseVersionId": base.version_id,
        "SerializedTaskOrder": serialized_order,
        "Tasks": per_task_summaries,
        "SharedIdenticalEdgeAdditions": shared_edges,
        "SharedIdenticalMetadataAdditions": shared_meta,
        "Conflicts": [],
        "MergedCandidateVersionId": merged_pair.version_id,
        "MergedCandidateManifest": merged_pair.manifest(),
        "AddedRows": {"TopicTree": len(merged_edges), "ClassTable": len(merged_meta)},
        "SequentialCommitSteps": sequential_steps,
        "SequentialCommitEquivalenceVerified": True,
        "ReplayNoOpVerified": True,
        "NoChanges": merged_pair.version_id == base.version_id,
        "SilentResolutionAllowed": False,
        "Approved": False,
        "CommittedGeneration": False,
        "FilesModified": False,
        "TrainingManifestRequired": False,
    }
    report["MergePreviewId"] = hashlib.sha256(
        _canonical(["ATEI_THREE_WAY_MERGE_PREVIEW_V1", report])
    ).hexdigest()
    return report, merged_pair
