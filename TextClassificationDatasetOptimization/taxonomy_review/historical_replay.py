"""Compact, read-only acceptance receipt for explicitly selected historical inputs.

Uses the production preview engine; never initializes, stages, commits, publishes
or recovers a transaction. A completed replay is not human approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from taxonomy_review.class_table_metadata import MetadataError
from taxonomy_review.paired_delta_plan import MAX_CSV_BYTES
from taxonomy_review.task_review import preview_task
from taxonomy_review.task_zip_plan import ImportPlanError, MAX_ARCHIVE_BYTES, READ_CHUNK


class ReplayError(ValueError):
    """No valid replay receipt can be issued."""


def _digest(path, limit):
    # Explicit, stable local regular files only; do not follow a growing file
    # beyond the same byte budgets used by the production preview.
    if not path.is_file():
        raise ReplayError("input must be a regular file")
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        total = 0
        while chunk := handle.read(READ_CHUNK):
            total += len(chunk)
            if total > limit:
                raise ReplayError("input exceeds preview byte budget")
            digest.update(chunk)
    return digest.hexdigest()


def replay_task(stage1, stage2, stage3, base_tree, base_class):
    """Return a content-free receipt; caller must supply the intended baseline pair.

    Before/after fingerprints and engine fingerprints detect ordinary input
    changes, not adversarial races or changes elsewhere on disk.
    """
    paths = dict(zip(("Stage1", "Stage2", "Stage3", "base_tree", "base_class"),
                     map(Path, (stage1, stage2, stage3, base_tree, base_class))))
    def fingerprint():
        return {role: _digest(path, MAX_ARCHIVE_BYTES if role.startswith("Stage")
                              else MAX_CSV_BYTES)
                for role, path in paths.items()}

    before = fingerprint()
    report = preview_task(*paths.values())
    after = fingerprint()
    archive = report["Archive"]
    delta = report["TaxonomyDelta"]
    verified = archive["ArchiveVerification"]
    engine_hashes = {role: verified[role]["ArchiveSha256"]
                     for role in ("Stage1", "Stage2", "Stage3")}
    engine_hashes.update({role: delta["InputSha256"][role]
                          for role in ("base_tree", "base_class")})
    if before != after or before != engine_hashes:
        raise ReplayError("input fingerprints changed or differ from preview")
    if (archive["PayloadIntegrityVerified"] is not True
            or report["Approved"] is not False
            or report["FilesModified"] is not False
            or report["SameTaskVerified"] is not False
            or report["TaxonomyCompatibilityVerified"] is not False
            or report["RequiresBatchConfirmation"] is not True):
        raise ReplayError("unexpected preview safety contract")

    pairing = report["TaskPairing"]
    coverage = report["CleaningCoverage"]
    return {
        "SchemaVersion": 1,
        "Mode": "READ_ONLY_HISTORICAL_REPLAY_RECEIPT",
        "Status": "REPLAY_COMPLETED_REVIEW_REQUIRED",
        "EngineStatus": report["Status"],
        "TaskPreviewId": report["TaskPreviewId"],
        "InputSha256": before,
        "InputFingerprintsUnchanged": True,
        "PayloadIntegrityVerified": True,
        "VerifiedMembers": {role: verified[role]["VerifiedMembers"]
                            for role in ("Stage1", "Stage2", "Stage3")},
        "TaxonomyConflictCount": len(delta["Conflicts"]),
        "MissingCleanedLabelCount": len(delta["CleanedLabelCheck"]["MissingLabels"]),
        "PairingStatus": pairing["Status"],
        "PairingIssueCount": len(pairing["Issues"]),
        "MatchingCrawlerRecordCount": len(pairing["MatchingCrawlerRecords"]),
        "CleaningCoverageStatus": coverage["Status"],
        "CleaningCoverageIssueCount": len(coverage["Issues"]),
        "RawArticleCount": coverage.get("RawArticles"),
        "CleanedArticleCount": coverage.get("CleanedArticles"),
        "Approved": False,
        "SameTaskVerified": False,
        "TaxonomyCompatibilityVerified": False,
        "RequiresBatchConfirmation": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("stage1", "stage2", "stage3", "base-tree", "base-class"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        receipt = replay_task(args.stage1, args.stage2, args.stage3,
                              args.base_tree, args.base_class)
    except (OSError, ImportPlanError, MetadataError, ReplayError) as exc:
        # Do not place archive member names, baseline rows or local paths in
        # a receipt intended for sharing. Full diagnostics remain available
        # via the existing task_review command on the user's machine.
        parser.exit(2, f"Replay incomplete ({type(exc).__name__}); "
                       "run task_review locally for detailed diagnostics.\n")
    print(json.dumps(receipt, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
