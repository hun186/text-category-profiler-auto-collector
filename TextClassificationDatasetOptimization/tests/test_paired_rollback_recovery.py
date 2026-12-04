import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_rollback_recovery as recovery
from taxonomy_review.paired_writer_lock import pair_writer_lock
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS
from taxonomy_review.paired_version_store import TREE_NAME, CLASS_NAME, make_pair_version, save_pair_version

WORKDIR = Path(__file__).resolve().parents[1]


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class RollbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [self.root / x for x in ("live", "backup", "scan", "archive")]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        edges = [("Root", "A", "", "", "old")]
        meta = [("Root", "根", "", "old")]
        self.base = make_pair_version(csv_bytes(TREE_HEADERS, edges), csv_bytes(HEADERS, meta))
        self.new = make_pair_version(csv_bytes(TREE_HEADERS, edges + [("A", "B", "", "contains", "")]),
                                     csv_bytes(HEADERS, meta + [("B", "乙", "", "new")]))
        self.tree, self.meta = self.live / TREE_NAME, self.live / CLASS_NAME
        self.tree.write_bytes(self.base.tree_bytes)
        self.meta.write_bytes(self.base.class_bytes)
        for pair in (self.base, self.new):
            save_pair_version(pair, backup_root=self.backup, training_scan_roots=[self.scan], archive_root=self.archive)
        with pair_writer_lock(self.live) as lease:
            initial = journal.initialize_journal(lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256})
            self.pending = journal.prepare_transaction(lease, initial["StateId"],
                candidate_version_id=self.new.version_id, task_preview_id="a"*64, materialization_id="b"*64)
        self.tx = self.pending["State"]["Pending"]["TransactionId"]

    def rollback(self, lease, **overrides):
        opts = dict(expected_transaction_id=self.tx, pair_only_no_publication=True)
        opts.update(overrides)
        if "human_confirmation" not in opts:
            proposal = recovery.preview_pair_rollback(lease, self.pending["StateId"], **opts)
            opts["human_confirmation"] = {
                "RecoveryPreviewId": proposal["RecoveryPreviewId"],
                "StateId": proposal["StateId"], "TransactionId": proposal["TransactionId"],
                "Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR",
            }
        return recovery.rollback_pending_pair(lease, self.pending["StateId"], **opts)

    def assert_restored(self, lease):
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)
        record = journal.inspect_journal(lease)
        self.assertEqual(record["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")
        self.assertEqual(record["State"]["Generation"], 0)
        self.assertEqual(record["State"]["Revision"], 2)
        self.assertIsNone(record["State"]["Pending"])
        self.assertEqual(record["State"]["LastResolved"]["Disposition"], "ABORTED")

    def test_mixed_pair_restore_only_changed_file(self):
        self.tree.write_bytes(self.new.tree_bytes)
        before = self.meta.stat().st_mtime_ns
        with pair_writer_lock(self.live) as lease:
            result = self.rollback(lease)
            self.assertEqual(result["RestoredFiles"], [TREE_NAME])
            self.assertEqual(before, self.meta.stat().st_mtime_ns)
            self.assert_restored(lease)

    def test_complete_candidate_is_rolled_back_not_promoted(self):
        self.tree.write_bytes(self.new.tree_bytes)
        self.meta.write_bytes(self.new.class_bytes)
        with pair_writer_lock(self.live) as lease:
            result = self.rollback(lease)
            self.assertEqual(result["RestoredFiles"], [TREE_NAME, CLASS_NAME])
            self.assert_restored(lease)

    def test_missing_files_recovered(self):
        self.tree.unlink()
        self.meta.unlink()
        with pair_writer_lock(self.live) as lease:
            self.rollback(lease)
            self.assert_restored(lease)

    def test_intact_base_resolves_without_csv_writes(self):
        with pair_writer_lock(self.live) as lease:
            with patch.object(recovery, "_replace_known_file") as replace:
                self.assertEqual(self.rollback(lease)["RestoredFiles"], [])
                replace.assert_not_called()
            self.assert_restored(lease)

    def test_unknown_content_blocks_all_restore(self):
        self.tree.write_bytes(self.new.tree_bytes)
        self.meta.write_bytes(b"external edit")
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(recovery.RecoveryError, "unknown"):
                self.rollback(lease)
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.pending["StateId"])
        self.assertEqual(self.tree.read_bytes(), self.new.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), b"external edit")

    def test_no_publication_assertion_and_stale_identity(self):
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(recovery.RecoveryError, "no archive publication"):
                self.rollback(lease, pair_only_no_publication=False)
            with self.assertRaisesRegex(recovery.RecoveryError, "stale transaction"):
                self.rollback(lease, expected_transaction_id="c"*64)
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.pending["StateId"])

    def test_corrupt_backup_stops_without_writes(self):
        self.tree.write_bytes(self.new.tree_bytes)
        (self.backup / ("pair-" + self.base.version_id + ".zip")).write_bytes(b"corrupted")
        with pair_writer_lock(self.live) as lease:
            with self.assertRaises(ValueError):
                self.rollback(lease)
        self.assertEqual(self.tree.read_bytes(), self.new.tree_bytes)

    def test_replacement_error_leaves_pending_and_retryable(self):
        self.tree.write_bytes(self.new.tree_bytes)
        with pair_writer_lock(self.live) as lease:
            with patch.object(recovery.os, "replace", side_effect=OSError("disk error")):
                with self.assertRaisesRegex(OSError, "disk error"):
                    self.rollback(lease)
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.pending["StateId"])
            self.assertEqual(list(self.live.glob(".atei-pair-restore-*.tmp")), [])
            self.rollback(lease)
            self.assert_restored(lease)

    def test_actual_abrupt_exit_during_recovery_then_retry(self):
        self.tree.write_bytes(self.new.tree_bytes)
        self.meta.write_bytes(self.new.class_bytes)
        code = """
import os, sys
from taxonomy_review import paired_rollback_recovery as recovery
from taxonomy_review.paired_writer_lock import pair_writer_lock
original = recovery._replace_known_file
def stop_after_first(*args, **kwargs):
    original(*args, **kwargs)
    os._exit(79)
recovery._replace_known_file = stop_after_first
with pair_writer_lock(sys.argv[1]) as lease:
    proposal = recovery.preview_pair_rollback(lease, sys.argv[2], expected_transaction_id=sys.argv[3],
                                              pair_only_no_publication=True)
    confirmation = {"RecoveryPreviewId": proposal["RecoveryPreviewId"],
                    "StateId": proposal["StateId"], "TransactionId": proposal["TransactionId"],
                    "Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR"}
    recovery.rollback_pending_pair(lease, sys.argv[2], expected_transaction_id=sys.argv[3],
                                   pair_only_no_publication=True, human_confirmation=confirmation)
"""
        proc = subprocess.run([sys.executable, "-c", code, str(self.live), self.pending["StateId"], self.tx],
                              cwd=WORKDIR, capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 79, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            record = journal.inspect_journal(lease)
            self.assertEqual(record["StateId"], self.pending["StateId"])
            self.assertEqual(record["Diagnosis"]["Status"], "RECOVERY_REQUIRED_KNOWN_FILES")
            self.assertEqual(record["Diagnosis"]["CompatibilityFiles"], {TREE_NAME: "BASE", CLASS_NAME: "CANDIDATE"})
            result = self.rollback(lease)
            self.assertEqual(result["RestoredFiles"], [CLASS_NAME])
            self.assert_restored(lease)

    def test_external_change_between_draft_and_replace_stops(self):
        self.tree.write_bytes(self.new.tree_bytes)
        original = journal._read_plain
        def read(path, limit):
            value = original(path, limit)
            if Path(path).name.startswith(".atei-pair-restore-"):
                self.meta.write_bytes(b"external edit")
            return value
        with pair_writer_lock(self.live) as lease:
            with patch.object(journal, "_read_plain", side_effect=read):
                with self.assertRaisesRegex(recovery.RecoveryError, "unknown"):
                    self.rollback(lease)
        self.assertEqual(self.tree.read_bytes(), self.new.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), b"external edit")

    def test_old_request_after_success_cannot_reopen_transaction(self):
        with pair_writer_lock(self.live) as lease:
            self.rollback(lease)
            with self.assertRaisesRegex(journal.JournalError, "stale"):
                self.rollback(lease)
            self.assert_restored(lease)

    def test_unconfirmed_requests_leave_both_files_and_journal_unchanged(self):
        self.tree.write_bytes(self.new.tree_bytes)
        self.meta.unlink()
        with pair_writer_lock(self.live) as lease:
            before = journal.inspect_journal(lease)
            for consent in (None, True, {}, {"Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR"}):
                with self.subTest(consent=consent), self.assertRaisesRegex(recovery.RecoveryError, "human confirmation"):
                    self.rollback(lease, human_confirmation=consent)
                self.assertEqual(self.tree.read_bytes(), self.new.tree_bytes)
                self.assertFalse(self.meta.exists())
                self.assertEqual(journal.inspect_journal(lease), before)

    def test_confirmation_bound_to_observed_file_state(self):
        self.tree.write_bytes(self.new.tree_bytes)
        with pair_writer_lock(self.live) as lease:
            proposal = recovery.preview_pair_rollback(lease, self.pending["StateId"],
                        expected_transaction_id=self.tx, pair_only_no_publication=True)
            consent = {"RecoveryPreviewId": proposal["RecoveryPreviewId"],
                       "StateId": proposal["StateId"], "TransactionId": self.tx,
                       "Decision": "CONFIRM_ROLLBACK_TO_COMMITTED_PAIR"}
            self.meta.write_bytes(self.new.class_bytes)
            with self.assertRaisesRegex(recovery.RecoveryError, "human confirmation"):
                self.rollback(lease, human_confirmation=consent)
            self.assertEqual(self.tree.read_bytes(), self.new.tree_bytes)
            self.assertEqual(self.meta.read_bytes(), self.new.class_bytes)
            self.assertEqual(journal.inspect_journal(lease)["StateId"], self.pending["StateId"])
            self.rollback(lease)
            self.assert_restored(lease)
