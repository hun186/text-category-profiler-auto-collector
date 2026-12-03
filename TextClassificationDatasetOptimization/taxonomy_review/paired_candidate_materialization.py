"""Pure additive candidate pair materialization; no live or backup writes.

Recompute the complete review report from exact baseline and proposal bytes.
Do not trust an editable list of proposed additions or a bare PlanId (the
legacy PlanId does not include cleaned labels). This API previews a candidate
version, not approval, publication, or a committed generation.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review.paired_version_store import PairVersion, make_pair_version


class MaterializationError(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _append_rows(raw, header, additions, source):
    _, _, original = delta._parse_csv_bytes(raw, header, source)
    if not additions:
        return raw
    # Retain every original byte, including BOM, quoting and existing line
    # endings. Add only the separator needed for a final unterminated row.
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerows(additions)
    separator = b"" if raw.endswith((b"\r", b"\n")) else b"\r\n"
    result = raw + separator + stream.getvalue().encode("utf-8")
    _, _, reparsed = delta._parse_csv_bytes(result, header, source)
    if reparsed != original + additions or not result.startswith(raw):
        raise MaterializationError("candidate roundtrip changed historical rows")
    return result


def materialize_candidate_pair(base, candidate_bytes, expected_review, *, cleaned_labels=None):
    """Return (diagnostic report, immutable candidate PairVersion).

    Recompute from all original inputs. Any conflict stops the whole preview.
    No selective approval, implicit metadata edit, label rename, or deletion.
    Callers must later obtain explicit batch confirmation bound to the full
    task, destination and candidate identity, and revalidate under a lock.
    """
    if not isinstance(base, PairVersion) or base != make_pair_version(base.tree_bytes, base.class_bytes):
        raise MaterializationError("invalid baseline pair")
    if not isinstance(expected_review, dict):
        raise MaterializationError("complete reviewed delta report required")
    # Snapshot immutable inputs; reject nonbytes in the shared parser.
    if not isinstance(candidate_bytes, dict):
        raise MaterializationError("candidate bytes dictionary required")
    proposals = dict(candidate_bytes)
    if cleaned_labels is not None:
        if isinstance(cleaned_labels, (str, bytes)):
            raise MaterializationError("cleaned labels must be a collection")
        cleaned_labels = tuple(cleaned_labels)
        if any(not isinstance(label, str) or not label for label in cleaned_labels):
            raise MaterializationError("invalid cleaned label")
    reviewed = delta.build_delta_plan_from_pair_bytes(
        proposals, base.tree_bytes, base.class_bytes, cleaned_labels=cleaned_labels)
    if _canonical(reviewed) != _canonical(expected_review):
        raise MaterializationError("delta review changed; obtain a fresh preview")
    if reviewed["Conflicts"] or reviewed["Status"] != "READY_FOR_HUMAN_REVIEW":
        raise MaterializationError("unresolved delta conflicts")
    edges = list(reviewed["ProposedEdgeAdditions"])
    meta = [(label, value["CT"], value["Explanation"], value["Notes"])
            for label, value in sorted(reviewed["ProposedMetadataAdditions"].items())]
    tree_bytes = _append_rows(base.tree_bytes, delta.TREE_HEADERS, edges, "candidate TopicTree")
    class_bytes = _append_rows(base.class_bytes, delta.HEADERS, meta, "candidate ClassTable")
    candidate = make_pair_version(tree_bytes, class_bytes)
    # Replaying the exact original proposals on the candidate must be a
    # conflict-free no-op. This verifies the shared graph/metadata contract
    # again on the actual serialized output, not on intended row counts.
    replay = delta.build_delta_plan_from_pair_bytes(
        proposals, candidate.tree_bytes, candidate.class_bytes, cleaned_labels=cleaned_labels)
    if replay["Conflicts"] or replay["ProposedEdgeAdditions"] or replay["ProposedMetadataAdditions"]:
        raise MaterializationError("candidate replay is not an exact no-op")
    identity = hashlib.sha256(_canonical([
        "ATEI_CANDIDATE_PAIR_V1", base.version_id, candidate.version_id, reviewed
    ])).hexdigest()
    return {
        "Mode": "READ_ONLY_CANDIDATE_PAIR_MATERIALIZATION",
        "MaterializationId": identity, "PlanId": reviewed["PlanId"],
        "BaseVersionId": base.version_id, "CandidateVersionId": candidate.version_id,
        "CandidateManifest": candidate.manifest(),
        "AddedRows": {"TopicTree": len(edges), "ClassTable": len(meta)},
        "BaselineRows": reviewed["BaselineRows"],
        "CandidateRows": {"TopicTree": reviewed["BaselineRows"]["TopicTree"] + len(edges),
                          "ClassTable": reviewed["BaselineRows"]["ClassTable"] + len(meta)},
        "ExistingBytesPreserved": True, "ExistingRowsPreserved": True,
        "RoundTripVerified": True, "ReplayNoOpVerified": True,
        "CleanedLabelCheck": reviewed["CleanedLabelCheck"],
        "NoChanges": candidate.version_id == base.version_id,
        "Approved": False, "CommittedGeneration": False,
        "FilesModified": False, "TrainingManifestRequired": False,
    }, candidate
