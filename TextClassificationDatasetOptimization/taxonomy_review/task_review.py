"""One read-only entry point for three ZIPs and paired taxonomy delta review."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE, MetadataError
from taxonomy_review.paired_delta_plan import build_delta_plan_from_bytes, INPUT_NAMES
from taxonomy_review.task_zip_plan import (
    verify_partial_stages, verify_three_stage, ImportPlanError,
)
from taxonomy_review.task_pairing import assess_pairing, assess_stage1_stage2_pairing


def _assert_candidate_hashes_match(archive, candidates, delta):
    expected = {role: archive["CandidateSha256"][name]
                for role, name in INPUT_NAMES.items() if name in candidates}
    actual = {role: digest for role, digest in delta["InputSha256"].items()
              if role not in ("base_tree", "base_class")}
    if actual != expected:
        raise ImportPlanError("candidate verification / parser hash mismatch")


def preview_task(stage1, stage2, stage3, base_tree=DEFAULT_TREE, base_class=DEFAULT_CSV):
    archive, candidates = verify_three_stage(stage1, stage2, stage3)
    delta = build_delta_plan_from_bytes(candidates, base_tree, base_class,
                                       cleaned_labels=archive["Stage3"]["Labels"])
    _assert_candidate_hashes_match(archive, candidates, delta)
    pairing = assess_pairing(archive, stage1, stage2, stage3)
    coverage = archive["CleaningCoverage"]
    identity = hashlib.sha256(json.dumps(
        ["ATEI_TASK_PREVIEW_V3", delta["PlanId"], pairing, coverage,
         {stage: stats["ArchiveSha256"] for stage, stats in
          archive["ArchiveVerification"].items()}],
        sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {
        "SchemaVersion": 1, "TaskPreviewId": identity,
        "Mode": "READ_ONLY_THREE_STAGE_TAXONOMY_PREVIEW",
        "Status": ("REVIEW_CONFLICTS" if delta["Conflicts"]
                   else "REVIEW_TASK_PAIRING_MISMATCH" if pairing["Issues"]
                   else "REVIEW_CLEANING_COVERAGE_REQUIRED" if coverage["Issues"]
                   else "REVIEW_REQUIRED_TASK_PAIRING_UNVERIFIED"),
        "Archive": archive, "TaxonomyDelta": delta, "TaskPairing": pairing,
        "CleaningCoverage": coverage,
        "SameTaskVerified": False,
        "TaxonomyCompatibilityVerified": False,
        "RequiresBatchConfirmation": True,
        "Approved": False, "FilesModified": False,
        "TrainingManifestRequired": False,
    }


def preview_partial_task(stage1, stage2=None, base_tree=DEFAULT_TREE, base_class=DEFAULT_CSV):
    """Strictly read-only early preview for Stage 1 or Stage 1+2 before Stage 3 exists.

    Never emits a `TaskPreviewId` and always sets `CommitEligible: False` so a
    partial report cannot be passed to formal execution.
    """
    archive, candidates = verify_partial_stages(stage1, stage2)
    delta = build_delta_plan_from_bytes(candidates, base_tree, base_class,
                                        cleaned_labels=None)
    _assert_candidate_hashes_match(archive, candidates, delta)
    if stage2 is not None:
        scope = "STAGE1_AND_STAGE2"
        mode = "READ_ONLY_STAGE1_STAGE2_PREVIEW"
        pairing = assess_stage1_stage2_pairing(archive, stage1, stage2)
    else:
        scope = "STAGE1_ONLY"
        mode = "READ_ONLY_STAGE1_PREVIEW"
        pairing = {
            "Status": "STAGE1_ONLY_PAIRING_NOT_APPLICABLE",
            "MatchingCrawlerRecords": [],
            "SourceArchiveNameMatches": None,
            "PackageTimestampMatches": None,
            "Issues": [],
            "UnavailableEvidence": [],
            "SameTaskVerified": False,
            "Stage2Pending": True,
            "Stage3Pending": True,
            "RequiresBatchConfirmation": True,
        }
    coverage = {
        "Status": "STAGE3_NOT_PROVIDED",
        "Issues": [],
        "SameTaskVerified": False,
        "Approved": False,
        "FilesModified": False,
    }
    identity = hashlib.sha256(json.dumps(
        ["ATEI_PARTIAL_TASK_PREVIEW_V1", scope, delta["PlanId"], pairing,
         {stage: stats["ArchiveSha256"] for stage, stats in
          archive["ArchiveVerification"].items()}],
        sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {
        "SchemaVersion": 1,
        "PartialPreviewId": identity,
        "CommitEligible": False,
        "PreviewScope": scope,
        "IncludedStages": list(archive["IncludedStages"]),
        "Mode": mode,
        "Status": ("REVIEW_CONFLICTS" if delta["Conflicts"]
                   else "REVIEW_TASK_PAIRING_MISMATCH" if pairing["Issues"]
                   else "EARLY_PREVIEW_READY_STAGE3_PENDING"),
        "Archive": archive,
        "TaxonomyDelta": delta,
        "TaskPairing": pairing,
        "CleaningCoverage": coverage,
        "SameTaskVerified": False,
        "TaxonomyCompatibilityVerified": False,
        "RequiresBatchConfirmation": True,
        "Approved": False,
        "FilesModified": False,
        "TrainingManifestRequired": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage1", type=Path, required=True)
    parser.add_argument("--stage2", type=Path)
    parser.add_argument("--stage3", type=Path)
    parser.add_argument("--base-tree", type=Path)
    parser.add_argument("--base-class", type=Path)
    args = parser.parse_args(argv)
    if args.stage3 is not None and args.stage2 is None:
        parser.error("--stage3 requires --stage2")
    if (args.base_tree is None) != (args.base_class is None):
        parser.error("custom baseline requires both --base-tree and --base-class")
    try:
        base_tree = args.base_tree or DEFAULT_TREE
        base_class = args.base_class or DEFAULT_CSV
        if args.stage3 is not None:
            report = preview_task(args.stage1, args.stage2, args.stage3, base_tree, base_class)
        else:
            report = preview_partial_task(args.stage1, args.stage2, base_tree, base_class)
    except (OSError, ImportPlanError, MetadataError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
