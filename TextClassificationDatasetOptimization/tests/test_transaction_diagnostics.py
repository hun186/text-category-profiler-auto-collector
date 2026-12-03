import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review import transaction_diagnostics as diag
from taxonomy_review.class_table_metadata import DEFAULT_TREE
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import LOCK_NAME, PairLockError, pair_writer_lock

NOTE = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class TransactionDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [
            self.root / x for x in ("live", "backup", "scan", "archive")
        ]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def init_all(self, *, retain=2):
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            self.pair_state = journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )
            self.ret_state = retention.initialize_retention_policy(
                lease, expected_pair_state_id=self.pair_state["StateId"], retain=retain,
            )

    def commit_gen(self, index, *, sync_retention=True):
        parent = f"N{index - 1}"
        child = f"N{index}"
        candidates = {
            INPUT_NAMES["edges"]: csv_bytes(
                TREE_HEADERS, [(parent, child, "20261203", "contains", "AI新增")]
            ),
            INPUT_NAMES["new_metadata"]: csv_bytes(
                HEADERS, [(child, f"類{index}", f"說明{index}", NOTE)]
            ),
        }
        with pair_writer_lock(self.live) as lease:
            cur_pair = store.load_pair_version(
                self.backup, self.pair_state["State"]["CommittedVersionId"]
            )
            review = delta.build_delta_plan_from_pair_bytes(
                candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=[child]
            )
            preview = pair_commit.preview_pair_commit(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}", cleaned_labels=[child],
                pair_only_no_publication=True,
            )
            res = pair_commit.commit_candidate_pair(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}",
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=[child], pair_only_no_publication=True,
                human_confirmation={
                    "CommitPreviewId": preview["CommitPreviewId"],
                    "StateId": preview["StateId"],
                    "BaseVersionId": preview["BaseVersionId"],
                    "CandidateVersionId": preview["CandidateVersionId"],
                    "MaterializationId": preview["MaterializationId"],
                    "TaskPreviewId": preview["TaskPreviewId"],
                    "Decision": pair_commit.CONFIRM_DECISION,
                },
            )
            self.pair_state = res["State"]
            if sync_retention:
                self.ret_state = retention.record_committed_version(
                    lease,
                    expected_pair_state_id=self.pair_state["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                )
            return res["CommittedVersionId"]

    def test_uninitialized_baseline_creates_zero_files_including_real_repo_templates(self):
        before = sorted(p.name for p in self.live.iterdir())
        report = diag.diagnose_baseline_state(self.live)
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), before)
        self.assertEqual(report["OverallStatus"], "UNINITIALIZED_READ_ONLY_BASELINE")
        self.assertFalse(report["FilesModified"])
        self.assertFalse(report["LockFileCreated"])
        self.assertFalse(report["Approved"])
        self.assertFalse(report["SidecarsPresent"][LOCK_NAME])
        self.assertEqual(report["LivePair"]["VersionId"], self.base.version_id)

        # Also verify strictly read-only inspection on the real tracked baseline directory.
        prod_dir = DEFAULT_TREE.parent
        prod_before = sorted(p.name for p in prod_dir.iterdir())
        prod_report = diag.diagnose_baseline_state(prod_dir)
        self.assertEqual(sorted(p.name for p in prod_dir.iterdir()), prod_before)
        self.assertEqual(prod_report["OverallStatus"], "UNINITIALIZED_READ_ONLY_BASELINE")
        self.assertFalse(prod_report["SidecarsPresent"][LOCK_NAME])
        self.assertIsNotNone(prod_report["LivePair"]["VersionId"])

    def test_healthy_idle_sync_required_and_prune_advisory_transitions(self):
        self.init_all(retain=2)
        r0 = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan], archive_root=self.archive,
        )
        self.assertEqual(r0["OverallStatus"], "HEALTHY_IDLE")
        self.assertTrue(r0["BackupOwner"]["Verified"])
        self.assertEqual(r0["BackupInventory"]["UnrecognizedEntries"], [])
        self.assertEqual(r0["PruneAdvisory"]["PruneCandidateCount"], 0)

        # Commit Gen 1 without updating retention ledger -> RETENTION_SYNC_REQUIRED.
        self.commit_gen(1, sync_retention=False)
        r1 = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan], archive_root=self.archive,
        )
        self.assertEqual(r1["OverallStatus"], "RETENTION_SYNC_REQUIRED")
        self.assertFalse(r1["BackupRetention"]["SynchronizedWithCommittedGeneration"])
        self.assertIsNone(r1["PruneAdvisory"])

        # Sync Gen 1 and commit Gen 2 -> 3 versions with retain=2 => HEALTHY_PRUNE_ADVISORY.
        with pair_writer_lock(self.live) as lease:
            self.ret_state = retention.record_committed_version(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
            )
        self.commit_gen(2, sync_retention=True)
        before_backup = sorted(p.name for p in self.backup.iterdir())
        r2 = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan], archive_root=self.archive,
        )
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backup)
        self.assertEqual(r2["OverallStatus"], "HEALTHY_PRUNE_ADVISORY")
        self.assertEqual(r2["PruneAdvisory"]["VersionsToPrune"], [self.base.version_id])
        self.assertFalse(r2["PruneAdvisory"]["FilesDeleted"])
        self.assertFalse(r2["RetentionPruned"])

    def test_pending_pair_and_busy_lock_reported_without_mutating_state(self):
        self.init_all(retain=2)
        cand = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old"),
                                     ("N0", "N1", "20261203", "contains", "AI新增")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old"), ("N1", "類1", "說明1", NOTE)]),
        )
        store.save_pair_version(
            cand, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            # While lease is held, diagnostics sees LOCK_BUSY without waiting/blocking.
            busy = diag.diagnose_baseline_state(self.live, timeout=0)
            self.assertEqual(busy["OverallStatus"], "LOCK_BUSY")
            journal.prepare_transaction(
                lease, self.pair_state["StateId"],
                candidate_version_id=cand.version_id,
                task_preview_id="a" * 64, materialization_id="b" * 64,
            )

        rec = diag.diagnose_baseline_state(self.live)
        self.assertEqual(rec["OverallStatus"], "RECOVERY_REQUIRED")
        self.assertTrue(rec["RecoveryRequired"])
        self.assertEqual(rec["PairJournal"]["Status"], "BASE_INTACT_PENDING")
        self.assertTrue(rec["PairJournal"]["HasPending"])

    def test_integrity_stops_on_missing_lock_missing_owner_corrupt_backup_or_overlap(self):
        self.init_all(retain=2)

        # Overlapping training scan root -> INTEGRITY_STOP.
        overlap = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.backup], archive_root=self.archive,
        )
        self.assertEqual(overlap["OverallStatus"], "INTEGRITY_STOP")
        self.assertTrue(any(e["Stage"] == "backup_isolation" for e in overlap["Errors"]))

        # Corrupt retention ledger -> INTEGRITY_STOP.
        ret_path = self.live / retention.RETENTION_STATE_NAME
        saved_ret = ret_path.read_bytes()
        ret_path.write_bytes(b"{corrupt")
        corrupt_ret = diag.diagnose_baseline_state(self.live)
        self.assertEqual(corrupt_ret["OverallStatus"], "INTEGRITY_STOP")
        self.assertTrue(any(e["Stage"] == "backup_retention" for e in corrupt_ret["Errors"]))
        ret_path.write_bytes(saved_ret)

        # Missing backup owner marker -> INTEGRITY_STOP.
        owner_path = self.backup / journal.BACKUP_OWNER_NAME
        saved_owner = owner_path.read_bytes()
        owner_path.unlink()
        no_owner = diag.diagnose_baseline_state(self.live)
        self.assertEqual(no_owner["OverallStatus"], "INTEGRITY_STOP")
        owner_path.write_bytes(saved_owner)

        # State sidecar without lock file -> INTEGRITY_STOP and NEVER recreates lock file.
        (self.live / LOCK_NAME).unlink()
        no_lock = diag.diagnose_baseline_state(self.live)
        self.assertEqual(no_lock["OverallStatus"], "INTEGRITY_STOP")
        self.assertFalse((self.live / LOCK_NAME).exists())

    def test_cli_exit_codes_and_invalid_timeout_rejected(self):
        with self.assertRaises(PairLockError):
            diag.diagnose_baseline_state(self.live, timeout=-1)

        out = io.StringIO()
        with patch("sys.stdout", out):
            code = diag.main(["--baseline-dir", str(self.live)])
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["OverallStatus"], "UNINITIALIZED_READ_ONLY_BASELINE")
        self.assertFalse((self.live / LOCK_NAME).exists())

        # Diverged live CSV after initialization -> exit code 2 (INTEGRITY_STOP).
        self.init_all(retain=2)
        (self.live / CLASS_NAME).write_bytes(b"externally-edited")
        out2 = io.StringIO()
        with patch("sys.stdout", out2):
            code2 = diag.main(["--baseline-dir", str(self.live)])
        self.assertEqual(code2, 2)
        parsed2 = json.loads(out2.getvalue())
        self.assertEqual(parsed2["OverallStatus"], "INTEGRITY_STOP")
        self.assertEqual(parsed2["PairJournal"]["Status"], "STOP_COMMITTED_PAIR_DIVERGED")

    def test_active_task_recovery_and_stop_classification(self):
        self.init_all(retain=2)
        with pair_writer_lock(self.live) as lease:
            pair_info = journal.inspect_journal(lease)
        fake_task_state = {"TaskStateId": "1" * 64, "State": {"Active": {"Mode": "ARCHIVE_ONLY"}}}
        recoverable = {
            "Status": "RECOVERY_ABORT_AND_ROLLBACK",
            "TaskState": fake_task_state,
            "PairState": pair_info,
            "ObservedArchiveStatus": "ABSENT",
            "StagingWorkDirExists": True,
            "RecoveryRequired": True,
            "RecommendedAction": "ABORT_AND_ROLLBACK",
        }
        with patch.object(coord, "inspect_task_state", return_value=recoverable):
            rep = diag.diagnose_baseline_state(self.live)
        self.assertEqual(rep["OverallStatus"], "RECOVERY_REQUIRED")
        self.assertEqual(rep["RecommendedAction"], "ABORT_AND_ROLLBACK")
        self.assertTrue(rep["TaskCoordinator"]["HasActive"])

        manual_stop = {
            **recoverable,
            "Status": "STOP_ARCHIVE_MISMATCH",
            "ObservedArchiveStatus": "MISMATCHED_EXISTING",
            "RecommendedAction": None,
        }
        with patch.object(coord, "inspect_task_state", return_value=manual_stop):
            rep_stop = diag.diagnose_baseline_state(self.live)
        self.assertEqual(rep_stop["OverallStatus"], "INTEGRITY_STOP")
        self.assertIsNone(rep_stop["RecommendedAction"])

