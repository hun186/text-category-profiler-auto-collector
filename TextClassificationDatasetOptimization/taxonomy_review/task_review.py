"""One read-only entry point for three ZIPs and paired taxonomy delta review."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE, MetadataError
from taxonomy_review.paired_delta_plan import build_delta_plan_from_bytes, INPUT_NAMES
from taxonomy_review.task_zip_plan import verify_three_stage, ImportPlanError
from taxonomy_review.task_pairing import assess_pairing


def preview_task(stage1, stage2, stage3, base_tree=DEFAULT_TREE, base_class=DEFAULT_CSV):
    archive, candidates = verify_three_stage(stage1, stage2, stage3)
    delta = build_delta_plan_from_bytes(candidates, base_tree, base_class,
                                       cleaned_labels=archive["Stage3"]["Labels"])
    # Assert the same candidate payloads reached the shared parser.
    expected = {role: archive["CandidateSha256"][name]
                for role, name in INPUT_NAMES.items() if name in candidates}
    actual = {role: digest for role, digest in delta["InputSha256"].items()
              if role not in ("base_tree", "base_class")}
    if actual != expected:
        raise ImportPlanError("candidate verification / parser hash mismatch")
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for stage in ("stage1", "stage2", "stage3"):
        parser.add_argument("--" + stage, type=Path, required=True)
    parser.add_argument("--base-tree", type=Path)
    parser.add_argument("--base-class", type=Path)
    args = parser.parse_args(argv)
    if (args.base_tree is None) != (args.base_class is None):
        parser.error("custom baseline requires both --base-tree and --base-class")
    try:
        report = preview_task(args.stage1, args.stage2, args.stage3,
                              args.base_tree or DEFAULT_TREE, args.base_class or DEFAULT_CSV)
    except (OSError, ImportPlanError, MetadataError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
