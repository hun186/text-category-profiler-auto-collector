"""Read-only provenance gate for AI-generated ClassTable candidate CSVs.

This module never writes the authoritative ClassTable or TopicTree. Passing
validation only means proposal metadata is well-formed, NOT that any taxonomy
change has been approved or that source evidence has been independently checked.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from datetime import date
from itertools import chain
import json
from pathlib import Path
import re

from taxonomy_review.article_semantic_review import (
    SemanticReviewer, SemanticReviewRequest, build_semantic_request, run_semantic_review,
    MAX_SEMANTIC_REQUESTS, MAX_SEMANTIC_TOTAL_CHARS,
)

from taxonomy_review.article_relevance_review import (
    validate_relevance_rules, evaluate_relevance, MAX_EVALUATED_CHARS,
    MAX_RELEVANCE_ARTICLE_CHARS,
)

from taxonomy_review.article_text_review import (
    normalize_article_text, normalized_duplicate_groups, character_shingles,
    near_duplicate_pairs, MAX_NEAR_ARTICLES, MAX_NEAR_TOTAL_CHARS,
)

from taxonomy_review.class_table_metadata import (
    DEFAULT_CSV, DEFAULT_TREE,
    MetadataError,
    load_class_table,
    topic_nodes,
)

from taxonomy_review.ai_service import validate_service

NOTE_KINDS = ("AI新增", "AI補充")
NOTE_FIELDS = ("日期", "來源", "理由", "狀態")
PENDING_REVIEW = "待人工審核"


def parse_provenance(note: str, label: str) -> tuple[str, dict[str, str]]:
    """Parse the documented Notes format without accepting fake approvals."""
    parts = note.split("｜")
    if not parts or parts[0] not in NOTE_KINDS:
        raise MetadataError(f"{label!r}: Notes must start with AI新增 or AI補充")
    # Preserve the mandatory legacy ordering; accept V12 topic before/after status,
    # and the optional V13 service immediately after the operation kind.
    keys = tuple(part.partition("=")[0] for part in parts[1:])
    allowed = (
        NOTE_FIELDS,
        ("日期", "來源", "理由", "目標類別", "狀態"),
        (*NOTE_FIELDS, "目標類別"),
    )
    if keys and keys[0] == "AI服務":
        valid = keys[1:] in allowed
    else:
        valid = keys in allowed
    if not valid:
        raise MetadataError(f"{label!r}: invalid Notes fields or order")
    fields: dict[str, str] = {}
    for expected, part in zip(keys, parts[1:]):
        key, separator, value = part.partition("=")
        if not separator or key != expected or not value.strip():
            raise MetadataError(f"{label!r}: invalid or missing Notes field {expected}")
        fields[key] = validate_service(value) if key == "AI服務" else value.strip()
    try:
        parsed = date.fromisoformat(fields["日期"])
    except ValueError as exc:
        raise MetadataError(f"{label!r}: 日期 must be YYYY-MM-DD") from exc
    if parsed.isoformat() != fields["日期"]:
        raise MetadataError(f"{label!r}: 日期 must be YYYY-MM-DD")
    if fields["狀態"] != PENDING_REVIEW:
        raise MetadataError(
            f"{label!r}: AI proposal must remain {PENDING_REVIEW}; "
            "a Notes value is not an approval"
        )
    return parts[0], fields


def audit_proposals(
    base: dict[str, dict[str, str]],
    candidates: dict[str, dict[str, str]],
) -> dict[str, object]:
    """Check provenance and prohibit overwriting the existing Chinese name.

    Proposed Explanation text for an existing label is permitted for human
    review, but is never merged or persisted by this read-only function.
    """
    additions: list[str] = []
    supplements: list[str] = []
    for label in sorted(candidates):
        proposed = candidates[label]
        kind, _ = parse_provenance(proposed.get("Notes", ""), label)
        existing = base.get(label)
        if kind == "AI新增":
            if existing is not None:
                raise MetadataError(
                    f"{label!r}: AI新增 conflicts with existing ClassTable metadata"
                )
            additions.append(label)
        else:
            if existing is None:
                raise MetadataError(
                    f"{label!r}: AI補充 requires an existing ClassLabel"
                )
            if proposed["CT"] != existing["CT"]:
                raise MetadataError(
                    f"{label!r}: AI補充 must preserve the human CT; "
                    "submit an explicit manual change instead"
                )
            supplements.append(label)
    return {
        "CandidateCount": len(candidates),
        "AI新增": additions,
        "AI補充": supplements,
        "Status": PENDING_REVIEW,
        "Approved": False,
        "AuthoritativeFilesModified": False,
    }



REVIEW_PACKET_FIELDS = ("CT", "Explanation", "Notes")
MAX_REVIEW_PACKET_CANDIDATES = 100
MAX_REVIEW_PACKET_CHARS = 500_000


def build_proposal_review_packet(
    base: dict[str, dict[str, str]],
    candidates: dict[str, dict[str, str]],
) -> dict[str, object]:
    """Create a deterministic human-review snapshot, never an approval token.

    Bind only the proposed metadata and the existing row for each label.
    This does not bind the entire taxonomy, graph, or article evidence.
    """
    audit_proposals(base, candidates)
    if len(candidates) > MAX_REVIEW_PACKET_CANDIDATES:
        raise MetadataError("review packet exceeds candidate count budget")
    items = []
    total_chars = 0
    for label in sorted(candidates):
        proposed = {field: candidates[label][field] for field in REVIEW_PACKET_FIELDS}
        existing = (
            {field: base[label][field] for field in REVIEW_PACKET_FIELDS}
            if label in base else None
        )
        total_chars += len(label) + sum(map(len, proposed.values()))
        if existing is not None:
            total_chars += sum(map(len, existing.values()))
        if total_chars > MAX_REVIEW_PACKET_CHARS:
            raise MetadataError("review packet exceeds metadata character budget")
        payload = ["BL002_METADATA_REVIEW_V1", label, existing, proposed]
        identity = hashlib.sha256(json.dumps(
            payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True
        ).encode("ascii")).hexdigest()
        kind, _ = parse_provenance(proposed["Notes"], label)
        items.append({
            "ClassLabel": label,
            "ProposalKind": kind,
            "MetadataSnapshotId": identity,
            "Existing": existing,
            "Proposed": proposed,
            "ChangedFields": [
                field for field in REVIEW_PACKET_FIELDS
                if existing is None or existing[field] != proposed[field]
            ],
            "HumanReviewRequired": True,
            "Approved": False,
        })
    return {
        "SchemaVersion": 1,
        "Scope": "CANDIDATE_AND_EXISTING_LABEL_METADATA_ONLY",
        "HumanReviewRequired": True,
        "Approved": False,
        "Candidates": items,
    }


def _read_edge_rows(path: str | Path) -> list[tuple[str, str, str]]:
    """Read edge identities (parent, child, relation); date/notes are not identity.

    This is a bounded structural preflight, not semantic validation. Relation
    types other than literal 'contains' may intentionally be non-hierarchical.
    """
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            first = next(reader, None)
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
            rows = reader if has_header else chain((first,), reader)
            result: list[tuple[str, str, str]] = []
            for row_number, row in enumerate(rows, 2 if has_header else 1):
                if len(row) < 2 or not row[0] or not row[1]:
                    raise MetadataError(
                        f"{path}: missing edge endpoint near row {row_number}"
                    )
                result.append((row[0], row[1], row[3] if len(row) > 3 else ""))
            return result
    except (csv.Error, UnicodeError) as exc:
        raise MetadataError(f"{path}: invalid graph CSV: {exc}") from exc


def _audit_new_edge_structure(
    base_tree: str | Path, proposed_edges: str | Path
) -> int:
    """Reject repeated/self relations and newly formed literal contains cycles.

    Existing graph anomalies are not retroactively rejected. This does NOT
    approve relationship semantics or assume non-'contains' relations are DAGs.
    """
    original = _read_edge_rows(base_tree)
    proposed = _read_edge_rows(proposed_edges)
    known = set(original)
    for edge in proposed:
        if edge[0] == edge[1]:
            raise MetadataError(f"proposed self-edge: {edge!r}")
        if edge in known:
            raise MetadataError(f"duplicate proposed graph relation: {edge!r}")
        known.add(edge)

    adjacency: dict[str, set[str]] = {}
    for parent, child, relation in [*original, *proposed]:
        if relation.strip().casefold() == "contains":
            adjacency.setdefault(parent, set()).add(child)
    for parent, child, relation in proposed:
        if relation.strip().casefold() != "contains":
            continue
        stack = [child]
        visited: set[str] = set()
        while stack:
            node = stack.pop()
            if node == parent:
                raise MetadataError(
                    f"proposed 'contains' cycle via {parent!r} -> {child!r}"
                )
            if node not in visited:
                visited.add(node)
                stack.extend(adjacency.get(node, ()))
    return len(proposed)


def audit_proposed_graph_nodes(
    additions: list[str],
    *,
    base_tree: str | Path,
    proposed_edges: str | Path,
) -> dict[str, object]:
    """Match proposed new graph node identities to AI新增 labels only.

    Graph relationship semantics, article evidence and authorization remain
    unchecked. Exact duplicate/self edges and cycles of literal 'contains'
    relations introduced by proposed edges are rejected. This never reads/writes official
    metadata output files; only the two supplied graph CSVs are read.
    """
    original = topic_nodes(base_tree)
    added = topic_nodes(proposed_edges) - original
    expected = set(additions)
    missing_in_edges = sorted(expected - added)
    missing_in_candidates = sorted(added - expected)
    if missing_in_edges or missing_in_candidates:
        raise MetadataError(
            "AI additions / proposed edge-node mismatch: "
            f"missing_in_edges={missing_in_edges}, "
            f"missing_in_candidates={missing_in_candidates}"
        )
    checked_edges = _audit_new_edge_structure(base_tree, proposed_edges)
    return {
        "GraphNodeAlignment": "matched",
        "NewGraphNodes": sorted(added),
        "ProposedEdgesStructurallyChecked": checked_edges,
        "GraphRelationshipsApproved": False,
    }



MAX_EVIDENCE_ARTICLES = 1000
MAX_ARTICLE_BYTES = 10_000_000
SHA256_PATTERN = re.compile("[0-9a-f]{64}")


def _unique_evidence_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys at every nesting level before auditing.

    json.loads normally keeps only the final value for repeated keys, which
    can hide a conflicting articles collection or article source binding.
    """
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


MAX_DECISION_BYTES = 1_000_000
METADATA_DECISIONS = ("ACCEPT_METADATA", "REJECT", "NEEDS_REVISION")


def audit_metadata_decisions(base: dict[str, dict[str, str]],
                             candidates: dict[str, dict[str, str]],
                             path: str | Path) -> dict[str, object]:
    """Read an external decision file and compare against live metadata.

    Decision claims are not authenticated. Even ACCEPT_METADATA is only a
    metadata-scope opinion, never authorization to apply a taxonomy change.
    """
    return _audit_snapshot_decisions(build_proposal_review_packet(base, candidates), path)


def _audit_snapshot_decisions(packet: dict[str, object], path: str | Path, *,
                              evidence_bound: bool = False) -> dict[str, object]:
    id_key = "EvidenceSnapshotId" if evidence_bound else "MetadataSnapshotId"
    file_id_key = "evidence_snapshot_id" if evidence_bound else "metadata_snapshot_id"
    allowed = ("ACCEPT_EVIDENCE", "REJECT", "NEEDS_REVISION") if evidence_bound else METADATA_DECISIONS
    expected = {item["ClassLabel"]: item[id_key] for item in packet["Candidates"]}
    with Path(path).open("rb") as handle:
        raw = handle.read(MAX_DECISION_BYTES + 1)
    if len(raw) > MAX_DECISION_BYTES:
        raise MetadataError("metadata decision file exceeds byte budget")
    try:
        data = json.loads(raw.decode("utf-8-sig"),
                          object_pairs_hook=_unique_evidence_json_object)
    except (ValueError, RecursionError) as exc:
        raise MetadataError("invalid metadata decision JSON") from exc
    if (not isinstance(data, dict) or set(data) != {"schema_version", "decisions"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or not isinstance(data["decisions"], list)
            or len(data["decisions"]) > MAX_REVIEW_PACKET_CANDIDATES):
        raise MetadataError("invalid metadata decision file schema")
    seen = set()
    matched, stale, unknown = [], [], []
    for entry in data["decisions"]:
        if not isinstance(entry, dict) or set(entry) != {
            "class_label", file_id_key, "decision", "reviewer", "date", "reason"
        }:
            raise MetadataError("invalid metadata decision fields")
        limits = {"class_label": 4096, file_id_key: 64,
                  "decision": 32, "reviewer": 120, "date": 10, "reason": 2000}
        if any(not isinstance(entry[key], str) or not entry[key].strip()
               or len(entry[key]) > limit for key, limit in limits.items()):
            raise MetadataError("invalid metadata decision field value")
        label = entry["class_label"]
        if label in seen:
            raise MetadataError("duplicate metadata decision label")
        seen.add(label)
        if (not SHA256_PATTERN.fullmatch(entry[file_id_key])
                or entry["decision"] not in allowed):
            raise MetadataError("invalid snapshot ID or decision")
        try:
            if date.fromisoformat(entry["date"]).isoformat() != entry["date"]:
                raise ValueError("noncanonical date")
        except ValueError as exc:
            raise MetadataError("invalid metadata decision date") from exc
        if label not in expected:
            unknown.append(label)
        elif entry[file_id_key] != expected[label]:
            stale.append(label)
        else:
            matched.append({"ClassLabel": label,
                            id_key: entry[file_id_key],
                            "ClaimedDecision": entry["decision"],
                            "ClaimedReviewer": entry["reviewer"],
                            "ClaimedDate": entry["date"],
                            "Reason": entry["reason"]})
    missing = sorted(set(expected) - seen)
    return {
        "SchemaVersion": 1,
        "Scope": packet["Scope"],
        "Status": "REVIEW_REQUIRED" if stale or unknown or missing else "SNAPSHOTS_MATCHED",
        "MatchedDecisions": sorted(matched, key=lambda item: item["ClassLabel"]),
        "StaleLabels": sorted(stale),
        "UnknownLabels": sorted(unknown),
        "MissingLabels": missing,
        "ReviewerIdentityVerified": False,
        "HumanReviewRequired": True,
        "Approved": False,
        "AuthoritativeFilesModified": False,
    }


def _build_evidence_review_packet(metadata_packet: dict[str, object],
                                  verified_bindings: list[dict[str, str]]) -> dict[str, object]:
    """Bind current metadata and exact verified local bytes, not article truth."""
    by_label = {item["ClassLabel"]: item for item in verified_bindings}
    items = []
    for item in metadata_packet["Candidates"]:
        binding = by_label[item["ClassLabel"]]
        payload = ["BL002_EVIDENCE_REVIEW_V1", item["MetadataSnapshotId"],
                   binding["Source"], binding["ArticleSha256"]]
        identity = hashlib.sha256(json.dumps(
            payload, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")).hexdigest()
        items.append({**item, "Source": binding["Source"],
                      "ArticleSha256": binding["ArticleSha256"],
                      "EvidenceSnapshotId": identity})
    return {
        "SchemaVersion": 1,
        "Scope": "CANDIDATE_METADATA_AND_BOUND_ARTICLE_BYTES_ONLY",
        "Candidates": items,
        "SourceAuthenticityVerified": False,
        "EvidenceSemanticRelevanceVerified": False,
        "HumanReviewRequired": True,
        "Approved": False,
    }


def audit_local_article_evidence(
    candidates: dict[str, dict[str, str]], manifest_path: str | Path, *,
    review_text: bool = False, review_near_duplicates: bool = False,
    relevance_rules_path: str | Path | None = None,
    semantic_reviewer: SemanticReviewer | None = None,
    semantic_review_mode: str = "all",
    include_candidate_bindings: bool = False,
) -> dict[str, object]:
    """Verify local file integrity and exact source bindings, without fetching.

    Source identity is an opaque exact Notes value: no URL authenticity or
    document semantic relevance is inferred. The manifest directory is the
    permitted file boundary, including after symlink resolution.
    """
    if review_near_duplicates and not review_text:
        raise MetadataError("near-duplicate review requires text review")
    if semantic_review_mode not in ("all", "lexical_review_required"):
        raise MetadataError("invalid semantic review mode")
    if semantic_reviewer is None and semantic_review_mode != "all":
        raise MetadataError("semantic review mode requires an explicit reviewer")
    if semantic_reviewer is not None:
        if not callable(semantic_reviewer) or not review_text:
            raise MetadataError("semantic review requires an explicit callable and text review")
        if semantic_review_mode == "lexical_review_required" and relevance_rules_path is None:
            raise MetadataError("targeted semantic review requires relevance rules")
    semantic_requests: list[SemanticReviewRequest] = []
    semantic_chars = 0
    relevance_rules = None
    labels_by_source: dict[str, list[str]] = {}
    relevance_rows: list[dict] = []
    evaluated_chars = 0
    if relevance_rules_path is not None:
        if not review_text:
            raise MetadataError("relevance review requires text review")
        try:
            # Read bounded UTF-8 JSON; reject duplicate keys at all levels.
            with Path(relevance_rules_path).open("rb") as handle:
                raw_rules = handle.read(1_000_001)
            if len(raw_rules) > 1_000_000:
                raise ValueError("relevance rules exceed 1 MB byte budget")
            relevance_rules = validate_relevance_rules(
                json.loads(raw_rules.decode("utf-8-sig"),
                           object_pairs_hook=_unique_evidence_json_object),
                set(candidates),
            )
        except (UnicodeError, ValueError) as exc:
            raise MetadataError(f"invalid relevance rules: {exc}") from exc
    if relevance_rules is not None or semantic_reviewer is not None:
        for label, row in candidates.items():
            source = parse_provenance(row.get("Notes", ""), label)[1]["來源"]
            labels_by_source.setdefault(source, []).append(label)
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=_unique_evidence_json_object,
        )
    except (UnicodeError, ValueError) as exc:
        raise MetadataError(f"invalid JSON evidence manifest: {exc}") from exc
    if not isinstance(manifest, dict) or set(manifest) != {"schema_version", "articles"}:
        raise MetadataError("evidence manifest requires schema_version and articles")
    records = manifest["articles"]
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1 or not isinstance(records, list) or not (
        1 <= len(records) <= MAX_EVIDENCE_ARTICLES
    ):
        raise MetadataError("invalid evidence schema version or article count")
    if review_near_duplicates and len(records) > MAX_NEAR_ARTICLES:
        raise MetadataError("near-duplicate review exceeds article count budget")
    root = manifest_path.parent.resolve()
    by_source: dict[str, str] = {}
    by_hash: dict[str, str] = {}
    text_fingerprints: dict[str, str] = {}
    reviewed_bytes = 0
    near_chars = 0
    shingles_by_source: dict[str, set[str]] = {}
    excluded_sources: list[str] = []
    for index, item in enumerate(records):
        if not isinstance(item, dict) or set(item) != {"source", "file", "sha256"}:
            raise MetadataError(f"evidence article {index}: expected source/file/sha256")
        source, rel, expected = item["source"], item["file"], item["sha256"]
        if not isinstance(source, str) or not source or source != source.strip():
            raise MetadataError(f"evidence article {index}: invalid source identifier")
        if not isinstance(rel, str) or (
            not rel or chr(92) in rel or
            any(part in ("", ".", "..") for part in rel.split("/"))
            or Path(rel).is_absolute()
        ):
            raise MetadataError(f"evidence article {index}: unsafe relative file path")
        if not isinstance(expected, str) or not SHA256_PATTERN.fullmatch(expected):
            raise MetadataError(f"evidence article {index}: invalid sha256")
        if source in by_source:
            raise MetadataError(f"duplicate evidence source identifier at article {index}")
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise MetadataError(f"evidence article {index}: path escapes manifest directory") from exc
        if not target.is_file():
            raise MetadataError(f"evidence article {index}: missing article text file")
        if target.stat().st_size > MAX_ARTICLE_BYTES:
            raise MetadataError(f"evidence article {index}: text exceeds size limit")
        digest = hashlib.sha256()
        size = 0
        body = bytearray() if review_text else None
        with target.open("rb") as handle:
            for block in iter(lambda: handle.read(65536), b""):
                size += len(block)
                if size > MAX_ARTICLE_BYTES:
                    raise MetadataError(f"evidence article {index}: text exceeds size limit")
                digest.update(block)
                if body is not None:
                    reviewed_bytes += len(block)
                    if reviewed_bytes > 100_000_000:
                        raise MetadataError("text review exceeds total 100 MB byte budget")
                    body.extend(block)
        if size == 0 or digest.hexdigest() != expected:
            raise MetadataError(f"evidence article {index}: empty or sha256 mismatch")
        if expected in by_hash:
            raise MetadataError(f"duplicate article content at article {index}")
        by_source[source] = rel
        by_hash[expected] = source
        if body is not None:
            try:
                normalized = normalize_article_text(body)
                text_fingerprints[source] = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
                for label in labels_by_source.get(source, ()):
                    lexical = None
                    if relevance_rules is not None:
                        if len(normalized) > MAX_RELEVANCE_ARTICLE_CHARS:
                            raise ValueError("relevance review exceeds article character budget")
                        evaluated_chars += len(normalized)
                        if evaluated_chars > MAX_EVALUATED_CHARS:
                            raise ValueError("relevance review exceeds total evaluated character budget")
                        lexical = evaluate_relevance(
                            label, source, normalized, relevance_rules[label])
                        relevance_rows.append(lexical)
                    if semantic_reviewer is not None and (
                        semantic_review_mode == "all" or (
                            lexical is not None and (
                                lexical["Status"] == "REVIEW_REQUIRED" or lexical["ShortArticle"]
                            )
                        )
                    ):
                        if len(semantic_requests) >= MAX_SEMANTIC_REQUESTS:
                            raise ValueError("semantic review exceeds request count budget")
                        semantic_chars += len(normalized)
                        if semantic_chars > MAX_SEMANTIC_TOTAL_CHARS:
                            raise ValueError("semantic review exceeds total character budget")
                        semantic_requests.append(build_semantic_request(
                            label, candidates[label], source, expected, normalized))
                if review_near_duplicates:
                    near_chars += len(normalized)
                    if near_chars > MAX_NEAR_TOTAL_CHARS:
                        raise ValueError("near-duplicate review exceeds total normalized character budget")
                    shingles = character_shingles(normalized)
                    if shingles:
                        shingles_by_source[source] = shingles
                    else:
                        excluded_sources.append(source)
            except ValueError as exc:
                raise MetadataError(f"evidence article {index}: {exc}") from exc
    used = {
        parse_provenance(row.get("Notes", ""), label)[1]["來源"]
        for label, row in candidates.items()
    }
    missing = sorted(used - by_source.keys())
    if missing:
        raise MetadataError(f"candidate sources not found in evidence manifest: {missing}")
    result = {
        "EvidenceArticlesChecked": len(records),
        "CandidateSourcesMatched": len(used),
        "UnusedEvidenceArticles": len(by_source.keys() - used),
        "EvidenceByteHashesVerified": True,
        "SourceAuthenticityVerified": False,
        "EvidenceSemanticRelevanceVerified": False,
        "Approved": False,
        "AuthoritativeFilesModified": False,
    }
    if include_candidate_bindings:
        hashes_by_source = {source: digest for digest, source in by_hash.items()}
        bindings = []
        for label, row in sorted(candidates.items()):
            source = parse_provenance(row.get("Notes", ""), label)[1]["來源"]
            bindings.append({"ClassLabel": label, "Source": source,
                             "ArticleSha256": hashes_by_source[source]})
        result["VerifiedCandidateArticleBindings"] = bindings
    if review_text:
        groups = normalized_duplicate_groups(text_fingerprints)
        result.update({
            "TextReviewStatus": "REVIEW_REQUIRED" if groups else "NO_NORMALIZED_DUPLICATES_FOUND",
            "TextReviewArticlesChecked": len(text_fingerprints),
            "NormalizedDuplicateSourceGroups": groups,
            "TextReviewNormalization": "UTF8_BOM_NFC_UNICODE_WHITESPACE_V1",
            "NearDuplicateSearchPerformed": False,
        })
    if review_near_duplicates:
        pairs = near_duplicate_pairs(text_fingerprints, shingles_by_source)
        status = ("REVIEW_REQUIRED" if pairs else
                  "INCOMPLETE_SHORT_OR_REPETITIVE" if excluded_sources else
                  "NO_CANDIDATE_PAIRS_FOUND")
        result.update({
            "NearDuplicateSearchPerformed": True,
            "NearDuplicateReviewStatus": status,
            "NearDuplicateMethod": "NORMALIZED_CHARACTER_5GRAM_JACCARD_V1",
            "NearDuplicateThreshold": 0.8,
            "NearDuplicateEligibleArticles": len(shingles_by_source),
            "NearDuplicateExcludedSources": sorted(excluded_sources),
            "NearDuplicateCoverageComplete": not excluded_sources,
            "NearDuplicatePairs": pairs,
            "SemanticSimilarityVerified": False,
        })
        if pairs:
            result["TextReviewStatus"] = "REVIEW_REQUIRED"
    if relevance_rules is not None:
        relevance_rows.sort(key=lambda row: row["ClassLabel"])
        needs_review = [row["ClassLabel"] for row in relevance_rows
                        if row["Status"] == "REVIEW_REQUIRED" or row["ShortArticle"]]
        result.update({
            "RelevanceReviewStatus": "REVIEW_REQUIRED" if needs_review else "LEXICAL_THRESHOLDS_MET",
            "RelevanceReviewMethod": "EXPLICIT_LITERAL_GROUPS_NFC_CASEFOLD_V1",
            "RelevanceCandidatesChecked": len(relevance_rows),
            "RelevanceCandidatesNeedingReview": needs_review,
            "RelevanceCandidateResults": relevance_rows,
            "EvidenceSemanticRelevanceVerified": False,
        })
    if semantic_reviewer is not None:
        # All manifest entries, hashes, source links and budgets have passed.
        # No provider sees text before the complete local evidence preflight.
        reviews = [run_semantic_review(request, semantic_reviewer)
                   for request in sorted(semantic_requests, key=lambda request: request.class_label)]
        selected = {row["ClassLabel"] for row in reviews}
        result.update({
            "SemanticReviewMode": semantic_review_mode,
            "SemanticReviewStatus": "HUMAN_REVIEW_REQUIRED" if reviews else "NO_CANDIDATES_SELECTED",
            "SemanticReviewAttempted": len(reviews),
            "SemanticReviewNotSelected": sorted(set(candidates) - selected),
            "SemanticReviewResults": reviews,
            "EvidenceSemanticRelevanceVerified": False,
            "SourceAuthenticityVerified": False,
            "Approved": False,
            "AuthoritativeFilesModified": False,
        })
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only validation of AI ClassTable proposals (not approval)"
    )
    parser.add_argument("--base", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--review-packet", action="store_true",
                        help="Include private metadata before/after snapshots; requires --json")
    parser.add_argument("--metadata-decisions", type=Path,
                        help="Read-only audit of external metadata decisions; requires --json")
    parser.add_argument("--evidence-review-packet", action="store_true",
                        help="Private metadata and local article-byte snapshot; offline JSON only")
    parser.add_argument("--evidence-decisions", type=Path,
                        help="Audit evidence-bound decision claims; offline JSON only")
    parser.add_argument("--base-tree", type=Path)
    # When edges are supplied, default to the paired local prompt baseline.
    parser.add_argument("--edges", type=Path)
    parser.add_argument("--evidence-manifest", type=Path)
    parser.add_argument("--review-text", action="store_true",
                        help="Review UTF-8 text and report formatting-normalized duplicates (not approval)")
    parser.add_argument("--review-near-duplicates", action="store_true",
                        help="Opt-in bounded lexical similarity review; requires --review-text")
    parser.add_argument("--relevance-rules", type=Path,
                        help="Optional explicit candidate-specific literal groups; requires --review-text")
    parser.add_argument("--ollama-model", help="Explicit installed Ollama model tag on 127.0.0.1")
    parser.add_argument("--allow-local-model-review", action="store_true",
                        help="Confirm trusted local Ollama with cloud features disabled; allow article transmission")
    parser.add_argument("--ollama-port", type=int)
    parser.add_argument("--ollama-timeout", type=int, help="Socket timeout seconds, not a total deadline")
    parser.add_argument("--ollama-num-ctx", type=int)
    parser.add_argument("--semantic-review-mode", choices=("all", "lexical_review_required"))
    args = parser.parse_args(argv)
    if args.review_packet and not args.json:
        parser.error("--review-packet requires --json")
    if args.metadata_decisions is not None and not args.json:
        parser.error("--metadata-decisions requires --json")
    evidence_snapshot = args.evidence_review_packet or args.evidence_decisions is not None
    if evidence_snapshot and (not args.json or args.evidence_manifest is None
                              or args.ollama_model is not None):
        parser.error("evidence snapshots require --json and --evidence-manifest, without Ollama")
    reviewer = None
    if args.ollama_model is None:
        if args.allow_local_model_review or any(value is not None for value in (
            args.ollama_port, args.ollama_timeout, args.ollama_num_ctx, args.semantic_review_mode
        )):
            parser.error("Ollama review options require --ollama-model")
    else:
        if not args.allow_local_model_review or not args.review_text or args.evidence_manifest is None:
            parser.error("--ollama-model requires --allow-local-model-review, --review-text and --evidence-manifest")
        if args.semantic_review_mode == "lexical_review_required" and args.relevance_rules is None:
            parser.error("targeted semantic review requires --relevance-rules")
        from taxonomy_review.article_ollama_review import OllamaLoopbackReviewer
        try:
            reviewer = OllamaLoopbackReviewer(
                args.ollama_model, authorized=args.allow_local_model_review,
                port=11434 if args.ollama_port is None else args.ollama_port,
                timeout=180 if args.ollama_timeout is None else args.ollama_timeout,
                num_ctx=32768 if args.ollama_num_ctx is None else args.ollama_num_ctx,
            )
        except ValueError as exc:
            parser.error(str(exc))
    if args.edges is not None and args.base_tree is None and args.base == DEFAULT_CSV:
        args.base_tree = DEFAULT_TREE
    if (args.base_tree is None) != (args.edges is None):
        parser.error("--base-tree and --edges must be provided together")
    if args.review_near_duplicates and not args.review_text:
        parser.error("--review-near-duplicates requires --review-text")
    if args.relevance_rules is not None and not args.review_text:
        parser.error("--relevance-rules requires --review-text")
    if args.review_text and args.evidence_manifest is None:
        parser.error("--review-text requires --evidence-manifest")
    try:
        candidates = load_class_table(args.candidates)
        base = load_class_table(args.base)
        report = audit_proposals(base, candidates)
        metadata_packet = None
        if args.review_packet or evidence_snapshot:
            metadata_packet = build_proposal_review_packet(base, candidates)
        if args.review_packet:
            report["MetadataReviewPacket"] = metadata_packet
        if args.metadata_decisions is not None:
            report["MetadataDecisionAudit"] = audit_metadata_decisions(
                base, candidates, args.metadata_decisions)
        # Optional graph validation must also precede any model transmission.
        if reviewer is not None and args.base_tree is not None:
            report.update(audit_proposed_graph_nodes(
                report["AI新增"], base_tree=args.base_tree, proposed_edges=args.edges
            ))
        if args.evidence_manifest is not None:
            report.update(audit_local_article_evidence(
                candidates, args.evidence_manifest, review_text=args.review_text,
                review_near_duplicates=args.review_near_duplicates,
                relevance_rules_path=args.relevance_rules,
                semantic_reviewer=reviewer,
                semantic_review_mode=args.semantic_review_mode or "all",
                include_candidate_bindings=evidence_snapshot,
            ))
        if evidence_snapshot:
            packet = _build_evidence_review_packet(
                metadata_packet, report.pop("VerifiedCandidateArticleBindings"))
            if args.evidence_review_packet:
                report["EvidenceReviewPacket"] = packet
            if args.evidence_decisions is not None:
                report["EvidenceDecisionAudit"] = _audit_snapshot_decisions(
                    packet, args.evidence_decisions, evidence_bound=True)
        if reviewer is None and args.base_tree is not None:
            report.update(audit_proposed_graph_nodes(
                report["AI新增"], base_tree=args.base_tree, proposed_edges=args.edges
            ))
    except (MetadataError, OSError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Validated {report['CandidateCount']} candidate(s): "
            f"{len(report['AI新增'])} proposed additions, "
            f"{len(report['AI補充'])} proposed supplements; "
            "all PENDING human review; no files modified."
        )
        if args.review_text:
            print(f"Text review: {report['TextReviewStatus']}; "
                  f"{len(report['NormalizedDuplicateSourceGroups'])} normalized duplicate group(s).")
        if args.review_near_duplicates:
            print(f"Near-duplicate review: {report['NearDuplicateReviewStatus']}; "
                  f"{len(report['NearDuplicatePairs'])} pair(s), "
                  f"{len(report['NearDuplicateExcludedSources'])} excluded source(s).")
        if args.relevance_rules is not None:
            print(f"Relevance review: {report['RelevanceReviewStatus']}; "
                  f"{len(report['RelevanceCandidatesNeedingReview'])} candidate(s) need review.")
        if reviewer is not None:
            print(f"Semantic review: {report['SemanticReviewStatus']}; "
                  f"{report['SemanticReviewAttempted']} attempted, all advisory.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
