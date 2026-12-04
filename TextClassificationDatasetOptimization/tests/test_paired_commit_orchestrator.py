import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_commit_orchestrator as orchestrator
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_rollback_recovery as recovery
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review.archive_staging import StagingError
from taxonomy_review.paired_candidate_materialization import (
    MaterializationError, materialize_candidate_pair,
)
from taxonomy_review.paired_delta_plan import HEADERS, TREE_HEADERS
from taxonomy_review.paired_version_store import (
    CLASS_NAME, TREE_NAME, load_pair_version, make_pair_version, save_pair_version,
)
from taxonomy_review.paired_writer_lock import pair_writer_lock

WORKDIR = Path(__file__).resolve().parents[1]


def csv_bytes(header, rows, *, trailing_newline=True):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    text = out.getvalue()
    if not trailing_newline and text.endswith("\r\n"):
        text = text[:-2]
    return text.encode("utf-8-sig")


NOTE = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


def make_candidates(edges, new_meta=None):
    data = {delta.INPUT_NAMES["edges"]: csv_bytes(TREE_HEADERS, edges)}
    if new_meta is not None:
        data[delta.INPUT_NAMES["new_metadata"]] = csv_bytes(HEADERS, new_meta)
    return data


def confirm_from(preview):
    return {
        "CommitPreviewId": preview["CommitPreviewId"],
        "StateId": preview["StateId"],
        "BaseVersionId": preview["BaseVersionId"],
        "CandidateVersionId": preview["CandidateVersionId"],
        "MaterializationId": preview["MaterializationId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "Decision": orchestrator.CONFIRM_DECISION,
    }


def rollback_pending(lease, state_record):
    tx_id = state_record["State"]["Pending"]["TransactionId"]
    proposal = recovery.preview_pair_rollback(
        lease, state_record["StateId"],
        expected_transaction_id=tx_id, pair_only_no_publication=True)
    confirmation = {
        "RecoveryPreviewId": proposal["RecoveryPreviewId"],
        "StateId": proposal["StateId"],
        "TransactionId": proposal["TransactionId"],
        "Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR",
    }
    return recovery.rollback_pending_pair(
        lease, state_record["StateId"],
        expected_transaction_id=tx_id, pair_only_no_publication=True,
        human_confirmation=confirmation)


class PairCommitOrchestratorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [
            self.root / x for x in ("live", "backup", "scan", "archive")
        ]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        self.base_edges = [("Root", "A", "", "", "old")]
        self.base_meta = [("Root", "根", "", "old")]
        self.base = make_pair_version(
            csv_bytes(TREE_HEADERS, self.base_edges, trailing_newline=False),
            csv_bytes(HEADERS, self.base_meta),
        )
        self.tree = self.live / TREE_NAME
        self.meta = self.live / CLASS_NAME
        self.tree.write_bytes(self.base.tree_bytes)
        self.meta.write_bytes(self.base.class_bytes)
        save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            self.initial = journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )
        self.task_id = "a" * 64
        self.candidates = make_candidates(
            [("A", "B", "20261203", "contains", "AI新增")],
            [("B", "乙", "說明", NOTE)],
        )
        self.review = delta.build_delta_plan_from_pair_bytes(
            self.candidates, self.base.tree_bytes, self.base.class_bytes,
            cleaned_labels=["B"],
        )

    def test_preview_is_strictly_read_only(self):
        before_backups = sorted(p.name for p in self.backup.iterdir())
        before_live = sorted(p.name for p in self.live.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            self.assertEqual(preview["Mode"], "READ_ONLY_PAIR_COMMIT_PREVIEW")
            self.assertEqual(preview["FilesToUpdate"], [TREE_NAME, CLASS_NAME])
            self.assertEqual(preview["AddedRows"], {"TopicTree": 1, "ClassTable": 1})
            self.assertFalse(preview["Approved"])
            self.assertFalse(preview["FilesModified"])
            self.assertFalse(preview["CommittedGeneration"])
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.initial["StateId"])
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), before_live)
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)

    def test_commit_both_files_updates_generation_preserves_prefix_and_backups(self):
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            result = orchestrator.commit_candidate_pair(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id,
                training_scan_roots=[self.scan], archive_root=self.archive,
                expected_materialization_id=preview["MaterializationId"],
                cleaned_labels=["B"], pair_only_no_publication=True,
                human_confirmation=confirm_from(preview),
            )
            self.assertEqual(result["Status"], "PAIR_COMMIT_COMPLETE")
            self.assertEqual(result["Generation"], 1)
            self.assertEqual(result["UpdatedFiles"], [TREE_NAME, CLASS_NAME])
            self.assertTrue(result["ConfirmationMatched"])
            self.assertTrue(result["CandidateBackupCreated"])
            self.assertFalse(result["RetentionPruned"])
            self.assertFalse(result["ArchiveFilesModified"])
            self.assertFalse(result["Approved"])
            state = journal.inspect_journal(lease)
            self.assertEqual(state["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")
            self.assertEqual(state["State"]["Generation"], 1)
            self.assertEqual(state["State"]["Revision"], 2)
            self.assertIsNone(state["State"]["Pending"])
            self.assertEqual(state["State"]["LastResolved"]["Disposition"], "COMMITTED")
            self.assertEqual(state["State"]["CommittedVersionId"], result["CommittedVersionId"])
        self.assertTrue(self.tree.read_bytes().startswith(self.base.tree_bytes))
        self.assertTrue(self.meta.read_bytes().startswith(self.base.class_bytes))
        self.assertEqual(load_pair_version(self.backup, self.base.version_id), self.base)
        committed_pair = load_pair_version(self.backup, result["CommittedVersionId"])
        self.assertEqual(self.tree.read_bytes(), committed_pair.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), committed_pair.class_bytes)
        self.assertEqual(list(self.live.glob(".atei-pair-commit-*.tmp")), [])

    def test_commit_tree_only_leaves_class_table_untouched(self):
        tree_only = make_candidates([("A", "B", "20261203", "contains", "AI新增")])
        review = delta.build_delta_plan_from_pair_bytes(
            tree_only, self.base.tree_bytes, self.base.class_bytes, cleaned_labels=["B"])
        before_mtime = self.meta.stat().st_mtime_ns
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], tree_only, review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            self.assertEqual(preview["FilesToUpdate"], [TREE_NAME])
            result = orchestrator.commit_candidate_pair(
                lease, self.initial["StateId"], tree_only, review,
                expected_task_preview_id=self.task_id,
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=["B"], pair_only_no_publication=True,
                human_confirmation=confirm_from(preview),
            )
            self.assertEqual(result["UpdatedFiles"], [TREE_NAME])
            self.assertEqual(self.meta.stat().st_mtime_ns, before_mtime)
            self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)
            self.assertEqual(journal.inspect_journal(lease)["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")

    def test_no_change_candidate_rejected_for_pair_commit(self):
        empty = make_candidates([])
        review = delta.build_delta_plan_from_pair_bytes(
            empty, self.base.tree_bytes, self.base.class_bytes, cleaned_labels=["A"])
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(orchestrator.CommitError, "no-change"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], empty, review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["A"],
                    pair_only_no_publication=True,
                )

    def test_conflicts_or_stale_review_blocked_before_any_write(self):
        bad_review = delta.build_delta_plan_from_pair_bytes(
            self.candidates, self.base.tree_bytes, self.base.class_bytes,
            cleaned_labels=["MissingLabel"],
        )
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(MaterializationError, "unresolved delta conflicts"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], self.candidates, bad_review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["MissingLabel"],
                    pair_only_no_publication=True,
                )
            with self.assertRaisesRegex(MaterializationError, "delta review changed"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["A"],
                    pair_only_no_publication=True,
                )
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)

    def test_unconfirmed_or_mismatched_confirmation_leaves_everything_unchanged(self):
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            valid = confirm_from(preview)
            cases = [
                None, True, {},
                {**valid, "Decision": "WRONG"},
                {**valid, "CommitPreviewId": "0" * 64},
                {**valid, "StateId": "0" * 64},
                {**valid, "TaskPreviewId": "0" * 64},
                {**valid, "Extra": "not-allowed"},
            ]
            for consent in cases:
                with self.subTest(consent=consent), self.assertRaisesRegex(
                        orchestrator.CommitError, "human confirmation"):
                    orchestrator.commit_candidate_pair(
                        lease, self.initial["StateId"], self.candidates, self.review,
                        expected_task_preview_id=self.task_id,
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        cleaned_labels=["B"], pair_only_no_publication=True,
                        human_confirmation=consent,
                    )
                self.assertEqual(journal.inspect_journal(lease)["StateId"], self.initial["StateId"])
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)

    def test_pair_only_assertion_and_materialization_mismatch_rejected(self):
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(orchestrator.CommitError, "no archive publication"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                    pair_only_no_publication=False,
                )
            with self.assertRaisesRegex(orchestrator.CommitError, "materialization identity"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id,
                    expected_materialization_id="f" * 64,
                    cleaned_labels=["B"], pair_only_no_publication=True,
                )

    def test_unresolved_pending_or_diverged_baseline_blocked(self):
        self.tree.write_bytes(b"external edit")
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(orchestrator.CommitError, "diverged"):
                orchestrator.preview_pair_commit(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                    pair_only_no_publication=True,
                )
        self.tree.write_bytes(self.base.tree_bytes)
        mat, candidate = materialize_candidate_pair(
            self.base, self.candidates, self.review, cleaned_labels=["B"])
        save_pair_version(
            candidate, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            pending = journal.prepare_transaction(
                lease, self.initial["StateId"],
                candidate_version_id=candidate.version_id,
                task_preview_id=self.task_id,
                materialization_id=mat["MaterializationId"],
            )
            with self.assertRaisesRegex(orchestrator.CommitError, "unresolved pending"):
                orchestrator.preview_pair_commit(
                    lease, pending["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                    pair_only_no_publication=True,
                )

    def test_backup_root_overlap_with_scan_roots_blocked_before_journal_write(self):
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            with self.assertRaises(StagingError):
                orchestrator.commit_candidate_pair(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id,
                    training_scan_roots=[self.backup], archive_root=self.archive,
                    cleaned_labels=["B"], pair_only_no_publication=True,
                    human_confirmation=confirm_from(preview),
                )
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.initial["StateId"])
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)

    def test_external_change_between_preview_and_commit_stops_before_any_write(self):
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            self.tree.write_bytes(b"external edit after preview")
            with self.assertRaisesRegex(orchestrator.CommitError, "diverged"):
                orchestrator.commit_candidate_pair(
                    lease, self.initial["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id,
                    training_scan_roots=[self.scan], archive_root=self.archive,
                    cleaned_labels=["B"], pair_only_no_publication=True,
                    human_confirmation=confirm_from(preview),
                )
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.initial["StateId"])
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)

    def test_replacement_error_leaves_pending_and_recoverable_then_fresh_retry_succeeds(self):
        real_replace = orchestrator.os.replace

        def fail_on_class_csv(src, dst):
            if Path(dst).name == CLASS_NAME:
                raise OSError("disk full")
            return real_replace(src, dst)

        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            stale_confirmation = confirm_from(preview)
            with patch.object(orchestrator.os, "replace", side_effect=fail_on_class_csv):
                with self.assertRaisesRegex(OSError, "disk full"):
                    orchestrator.commit_candidate_pair(
                        lease, self.initial["StateId"], self.candidates, self.review,
                        expected_task_preview_id=self.task_id,
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        cleaned_labels=["B"], pair_only_no_publication=True,
                        human_confirmation=stale_confirmation,
                    )
            self.assertEqual(list(self.live.glob(".atei-pair-commit-*.tmp")), [])
            pending = journal.inspect_journal(lease)
            self.assertIsNotNone(pending["State"]["Pending"])
            self.assertEqual(pending["Diagnosis"]["Status"], "RECOVERY_REQUIRED_KNOWN_FILES")
            self.assertEqual(
                pending["Diagnosis"]["CompatibilityFiles"],
                {TREE_NAME: "CANDIDATE", CLASS_NAME: "BASE"},
            )
            rolled = rollback_pending(lease, pending)
            self.assertEqual(rolled["RestoredFiles"], [TREE_NAME])
            after_abort = journal.inspect_journal(lease)
            self.assertEqual(after_abort["State"]["Revision"], 2)
            self.assertEqual(after_abort["State"]["Generation"], 0)
            # Stale confirmation from before rollback must fail.
            with self.assertRaisesRegex(orchestrator.CommitError, "human confirmation"):
                orchestrator.commit_candidate_pair(
                    lease, after_abort["StateId"], self.candidates, self.review,
                    expected_task_preview_id=self.task_id,
                    training_scan_roots=[self.scan], archive_root=self.archive,
                    cleaned_labels=["B"], pair_only_no_publication=True,
                    human_confirmation=stale_confirmation,
                )
            fresh_preview = orchestrator.preview_pair_commit(
                lease, after_abort["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            self.assertNotEqual(fresh_preview["CommitPreviewId"], preview["CommitPreviewId"])
            retried = orchestrator.commit_candidate_pair(
                lease, after_abort["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id,
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=["B"], pair_only_no_publication=True,
                human_confirmation=confirm_from(fresh_preview),
            )
            self.assertEqual(retried["Generation"], 1)
            self.assertEqual(retried["State"]["State"]["Revision"], 4)
            self.assertFalse(retried["CandidateBackupCreated"])

    def test_sequential_multi_generation_commits_preserve_all_backups(self):
        with pair_writer_lock(self.live) as lease:
            p1 = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            r1 = orchestrator.commit_candidate_pair(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id,
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=["B"], pair_only_no_publication=True,
                human_confirmation=confirm_from(p1),
            )
            gen1 = load_pair_version(self.backup, r1["CommittedVersionId"])
            candidates2 = make_candidates(
                [("B", "C", "20261203", "contains", "AI新增")],
                [("C", "丙", "說明二", NOTE)],
            )
            review2 = delta.build_delta_plan_from_pair_bytes(
                candidates2, gen1.tree_bytes, gen1.class_bytes, cleaned_labels=["C"])
            p2 = orchestrator.preview_pair_commit(
                lease, r1["State"]["StateId"], candidates2, review2,
                expected_task_preview_id="b" * 64, cleaned_labels=["C"],
                pair_only_no_publication=True,
            )
            r2 = orchestrator.commit_candidate_pair(
                lease, r1["State"]["StateId"], candidates2, review2,
                expected_task_preview_id="b" * 64,
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=["C"], pair_only_no_publication=True,
                human_confirmation=confirm_from(p2),
            )
            self.assertEqual(r2["Generation"], 2)
            self.assertEqual(r2["State"]["State"]["Revision"], 4)
        self.assertEqual(load_pair_version(self.backup, self.base.version_id), self.base)
        self.assertEqual(load_pair_version(self.backup, r1["CommittedVersionId"]), gen1)
        gen2 = load_pair_version(self.backup, r2["CommittedVersionId"])
        self.assertTrue(gen2.tree_bytes.startswith(gen1.tree_bytes))
        self.assertTrue(gen1.tree_bytes.startswith(self.base.tree_bytes))

    def test_external_change_between_draft_and_replace_stops(self):
        original_read = journal._read_plain

        def mutate_on_draft(path, limit):
            value = original_read(path, limit)
            if Path(path).name.startswith(".atei-pair-commit-"):
                self.meta.write_bytes(b"external edit")
            return value

        with pair_writer_lock(self.live) as lease:
            preview = orchestrator.preview_pair_commit(
                lease, self.initial["StateId"], self.candidates, self.review,
                expected_task_preview_id=self.task_id, cleaned_labels=["B"],
                pair_only_no_publication=True,
            )
            with patch.object(journal, "_read_plain", side_effect=mutate_on_draft):
                with self.assertRaisesRegex(orchestrator.CommitError, "unknown"):
                    orchestrator.commit_candidate_pair(
                        lease, self.initial["StateId"], self.candidates, self.review,
                        expected_task_preview_id=self.task_id,
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        cleaned_labels=["B"], pair_only_no_publication=True,
                        human_confirmation=confirm_from(preview),
                    )
            state = journal.inspect_journal(lease)
            self.assertIsNotNone(state["State"]["Pending"])
            self.assertEqual(state["Diagnosis"]["Status"], "STOP_UNKNOWN_COMPATIBILITY_CONTENT")
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), b"external edit")

    def _run_abrupt_commit_subprocess(self, mode):
        code = """
import csv, io, os, sys
from taxonomy_review import paired_commit_orchestrator as orchestrator
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review.paired_delta_plan import HEADERS, TREE_HEADERS
from taxonomy_review.paired_writer_lock import pair_writer_lock

live, scan, archive, state_id, mode = sys.argv[1:6]
note = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"
def csv_b(h, rows):
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\\r\\n")
    w.writerow(h)
    w.writerows(rows)
    return out.getvalue().encode("utf-8-sig")

candidates = {
    delta.INPUT_NAMES["edges"]: csv_b(TREE_HEADERS, [("A", "B", "20261203", "contains", "AI新增")]),
    delta.INPUT_NAMES["new_metadata"]: csv_b(HEADERS, [("B", "乙", "說明", note)]),
}
if mode == "after_first_csv":
    orig = orchestrator._replace_committed_file
    def stop_first(*args, **kwargs):
        res = orig(*args, **kwargs)
        os._exit(78)
    orchestrator._replace_committed_file = stop_first
elif mode == "before_resolve":
    def stop_resolve(*args, **kwargs):
        os._exit(77)
    journal.resolve_transaction = stop_resolve

with pair_writer_lock(live) as lease:
    base, _ = journal._load_versions(journal.inspect_journal(lease)["State"])
    review = delta.build_delta_plan_from_pair_bytes(
        candidates, base.tree_bytes, base.class_bytes, cleaned_labels=["B"])
    preview = orchestrator.preview_pair_commit(
        lease, state_id, candidates, review,
        expected_task_preview_id="a" * 64, cleaned_labels=["B"],
        pair_only_no_publication=True)
    confirmation = {
        "CommitPreviewId": preview["CommitPreviewId"],
        "StateId": preview["StateId"],
        "BaseVersionId": preview["BaseVersionId"],
        "CandidateVersionId": preview["CandidateVersionId"],
        "MaterializationId": preview["MaterializationId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "Decision": orchestrator.CONFIRM_DECISION,
    }
    orchestrator.commit_candidate_pair(
        lease, state_id, candidates, review,
        expected_task_preview_id="a" * 64,
        training_scan_roots=[scan], archive_root=archive,
        cleaned_labels=["B"], pair_only_no_publication=True,
        human_confirmation=confirmation)
"""
        return subprocess.run(
            [sys.executable, "-c", code, str(self.live), str(self.scan),
             str(self.archive), self.initial["StateId"], mode],
            cwd=WORKDIR, capture_output=True, timeout=20,
        )

    def test_actual_abrupt_exit_mid_commit_between_files_recovers_cleanly(self):
        proc = self._run_abrupt_commit_subprocess("after_first_csv")
        self.assertEqual(proc.returncode, 78, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            record = journal.inspect_journal(lease)
            self.assertEqual(record["Diagnosis"]["Status"], "RECOVERY_REQUIRED_KNOWN_FILES")
            self.assertEqual(
                record["Diagnosis"]["CompatibilityFiles"],
                {TREE_NAME: "CANDIDATE", CLASS_NAME: "BASE"},
            )
            result = rollback_pending(lease, record)
            self.assertEqual(result["RestoredFiles"], [TREE_NAME])
            after = journal.inspect_journal(lease)
            self.assertEqual(after["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")
            self.assertEqual(after["State"]["Generation"], 0)
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)

    def test_actual_abrupt_exit_after_both_files_before_resolve_recovers_conservatively(self):
        proc = self._run_abrupt_commit_subprocess("before_resolve")
        self.assertEqual(proc.returncode, 77, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            record = journal.inspect_journal(lease)
            self.assertEqual(record["Diagnosis"]["Status"], "CANDIDATE_COMPLETE_UNCOMMITTED")
            result = rollback_pending(lease, record)
            self.assertEqual(result["RestoredFiles"], [TREE_NAME, CLASS_NAME])
            after = journal.inspect_journal(lease)
            self.assertEqual(after["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")
            self.assertEqual(after["State"]["Generation"], 0)
            self.assertEqual(after["State"]["LastResolved"]["Disposition"], "ABORTED")
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)
