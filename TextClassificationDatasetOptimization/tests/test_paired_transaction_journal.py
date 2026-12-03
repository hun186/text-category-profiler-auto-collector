import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review.paired_writer_lock import pair_writer_lock
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS
from taxonomy_review.paired_version_store import (
    TREE_NAME, CLASS_NAME, make_pair_version, save_pair_version,
)

WORKDIR = Path(__file__).resolve().parents[1]


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [self.root / x for x in ("live", "backup", "scan", "archive")]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        tree = [("Root", "A", "", "", "old")]
        meta = [("Root", "根", "", "old")]
        self.base = make_pair_version(csv_bytes(TREE_HEADERS, tree), csv_bytes(HEADERS, meta))
        self.candidate = make_pair_version(csv_bytes(TREE_HEADERS, tree + [("A", "B", "", "contains", "")]),
                                           csv_bytes(HEADERS, meta + [("B", "乙", "", "new")]))
        self.tree, self.meta = self.live / TREE_NAME, self.live / CLASS_NAME
        self.tree.write_bytes(self.base.tree_bytes)
        self.meta.write_bytes(self.base.class_bytes)
        self.hashes = {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256}
        for pair in (self.base, self.candidate):
            save_pair_version(pair, backup_root=self.backup, training_scan_roots=[self.scan],
                              archive_root=self.archive)

    def initialize(self, lease):
        return journal.initialize_journal(lease, self.backup, self.hashes)

    def prepare(self, lease, record):
        return journal.prepare_transaction(lease, record["StateId"],
                candidate_version_id=self.candidate.version_id, task_preview_id="a"*64,
                materialization_id="b"*64)

    def status(self, lease):
        return journal.inspect_journal(lease)["Diagnosis"]["Status"]

    def test_initialize_verified_pointer_and_no_csv_changes(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            self.assertEqual(record["State"]["CommittedVersionId"], self.base.version_id)
            self.assertEqual(self.status(lease), "COMMITTED_PAIR_INTACT")
            with self.assertRaisesRegex(journal.JournalError, "already initialized"):
                self.initialize(lease)
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)

    def test_pending_blocks_second_writer_and_stale_state(self):
        with pair_writer_lock(self.live) as lease:
            base = self.initialize(lease)
            pending = self.prepare(lease, base)
            self.assertEqual(self.status(lease), "BASE_INTACT_PENDING")
            with self.assertRaisesRegex(journal.JournalError, "stale"):
                self.prepare(lease, base)
            with self.assertRaisesRegex(journal.JournalError, "already exists"):
                self.prepare(lease, pending)

    def test_abort_only_intact_base(self):
        with pair_writer_lock(self.live) as lease:
            pending = self.prepare(lease, self.initialize(lease))
            with self.assertRaisesRegex(journal.JournalError, "not ready"):
                journal.resolve_transaction(lease, pending["StateId"], disposition="COMMITTED")
            aborted = journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
            self.assertEqual(aborted["State"]["Generation"], 0)
            self.assertEqual(self.status(lease), "COMMITTED_PAIR_INTACT")

    def test_pointer_advances_only_when_exact_candidate_complete(self):
        with pair_writer_lock(self.live) as lease:
            pending = self.prepare(lease, self.initialize(lease))
            self.tree.write_bytes(self.candidate.tree_bytes)
            self.assertEqual(self.status(lease), "RECOVERY_REQUIRED_KNOWN_FILES")
            for disposition in ("COMMITTED", "ABORTED"):
                with self.assertRaises(journal.JournalError):
                    journal.resolve_transaction(lease, pending["StateId"], disposition=disposition)
            self.meta.write_bytes(self.candidate.class_bytes)
            self.assertEqual(self.status(lease), "CANDIDATE_COMPLETE_UNCOMMITTED")
            committed = journal.resolve_transaction(lease, pending["StateId"], disposition="COMMITTED")
            self.assertEqual(committed["State"]["Generation"], 1)
            self.assertEqual(committed["State"]["CommittedVersionId"], self.candidate.version_id)
            self.assertEqual(self.status(lease), "COMMITTED_PAIR_INTACT")

    def test_missing_and_unknown_files_not_silently_overwritten(self):
        with pair_writer_lock(self.live) as lease:
            pending = self.prepare(lease, self.initialize(lease))
            self.tree.unlink()
            self.assertEqual(self.status(lease), "RECOVERY_REQUIRED_KNOWN_FILES")
            self.meta.write_bytes(b"external edit")
            self.assertEqual(self.status(lease), "STOP_UNKNOWN_COMPATIBILITY_CONTENT")
            with self.assertRaises(journal.JournalError):
                journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
        self.assertFalse(self.tree.exists())
        self.assertEqual(self.meta.read_bytes(), b"external edit")

    def test_external_edit_without_pending_blocks_prepare(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            self.meta.write_bytes(b"other")
            self.assertEqual(self.status(lease), "STOP_COMMITTED_PAIR_DIVERGED")
            with self.assertRaisesRegex(journal.JournalError, "diverged"):
                self.prepare(lease, record)

    def test_missing_or_corrupt_backup_blocks_state_operation(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            target = self.backup / ("pair-" + self.candidate.version_id + ".zip")
            target.unlink()
            with self.assertRaises((ValueError, OSError)):
                self.prepare(lease, record)
            self.assertIsNone(journal.inspect_journal(lease)["State"]["Pending"])

    def test_tampered_state_rejected(self):
        with pair_writer_lock(self.live) as lease:
            self.initialize(lease)
            path = self.live / journal.STATE_NAME
            record = json.loads(path.read_text("ascii"))
            record["State"]["BackupRoot"] += "-tampered"
            path.write_text(json.dumps(record), encoding="ascii")
            with self.assertRaisesRegex(journal.JournalError, "checksum"):
                journal.inspect_journal(lease)

    def test_failed_atomic_replace_leaves_prior_state(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            with patch.object(journal.os, "replace", side_effect=OSError("injected")):
                with self.assertRaisesRegex(OSError, "injected"):
                    self.prepare(lease, record)
            self.assertEqual(journal.inspect_journal(lease)["StateId"], record["StateId"])
            self.assertEqual(list(self.live.glob(".atei-pair-state-*.tmp")), [])

    def test_inactive_lease_rejected(self):
        with pair_writer_lock(self.live) as lease:
            self.initialize(lease)
        with self.assertRaises(ValueError):
            journal.inspect_journal(lease)

    def test_actual_process_exit_after_prepare_and_one_fixture_write(self):
        with pair_writer_lock(self.live) as lease:
            initial = self.initialize(lease)
        # Test fixture only: the child simulates a future writer being killed
        # after the first compatibility file replacement. No production API
        # in this module writes either CSV.
        code = """
import os, sys
from pathlib import Path
from taxonomy_review.paired_writer_lock import pair_writer_lock
from taxonomy_review.paired_transaction_journal import prepare_transaction
from taxonomy_review.paired_version_store import load_pair_version, TREE_NAME
with pair_writer_lock(sys.argv[1]) as lease:
    prepare_transaction(lease, sys.argv[3], candidate_version_id=sys.argv[4],
                        task_preview_id="a"*64, materialization_id="b"*64)
    pair = load_pair_version(sys.argv[2], sys.argv[4])
    (Path(sys.argv[1]) / TREE_NAME).write_bytes(pair.tree_bytes)
    os._exit(77)
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.live), str(self.backup),
                                 initial["StateId"], self.candidate.version_id],
                                cwd=WORKDIR, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 77, result.stderr)
        with pair_writer_lock(self.live, timeout=2) as lease:
            state = journal.inspect_journal(lease)
            self.assertEqual(state["State"]["CommittedVersionId"], self.base.version_id)
            self.assertEqual(state["Diagnosis"]["Status"], "RECOVERY_REQUIRED_KNOWN_FILES")
            self.assertEqual(state["Diagnosis"]["CompatibilityFiles"],
                             {TREE_NAME: "CANDIDATE", CLASS_NAME: "BASE"})

    def test_no_change_version_transition_rejected(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            with self.assertRaisesRegex(journal.JournalError, "no-change"):
                journal.prepare_transaction(lease, record["StateId"], candidate_version_id=self.base.version_id,
                                            task_preview_id="a"*64, materialization_id="b"*64)

    def test_aborted_identical_retries_never_reuse_state_or_transaction_id(self):
        with pair_writer_lock(self.live) as lease:
            initial = self.initialize(lease)
            record = initial
            seen_states = {initial["StateId"]}
            seen_transactions = set()
            previous_pending = []
            for attempt in range(1, 5):
                pending = self.prepare(lease, record)
                self.assertEqual(pending["State"]["Revision"], 2 * attempt - 1)
                self.assertEqual(pending["State"]["Generation"], 0)
                tx = pending["State"]["Pending"]["TransactionId"]
                self.assertNotIn(tx, seen_transactions)
                seen_transactions.add(tx)
                self.assertNotIn(pending["StateId"], seen_states)
                seen_states.add(pending["StateId"])
                for stale in previous_pending:
                    with self.assertRaisesRegex(journal.JournalError, "stale"):
                        journal.resolve_transaction(lease, stale, disposition="ABORTED")
                previous_pending.append(pending["StateId"])
                record = journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
                self.assertEqual(record["State"]["Revision"], 2 * attempt)
                self.assertEqual(record["State"]["Generation"], 0)
                self.assertNotIn(record["StateId"], seen_states)
                seen_states.add(record["StateId"])
            self.assertEqual(len(seen_states), 9)

    def test_retry_after_abort_then_commit_advances_both_counters(self):
        with pair_writer_lock(self.live) as lease:
            pending = self.prepare(lease, self.initialize(lease))
            aborted = journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
            retry = self.prepare(lease, aborted)
            self.tree.write_bytes(self.candidate.tree_bytes)
            self.meta.write_bytes(self.candidate.class_bytes)
            with self.assertRaisesRegex(journal.JournalError, "stale"):
                journal.resolve_transaction(lease, pending["StateId"], disposition="COMMITTED")
            final = journal.resolve_transaction(lease, retry["StateId"], disposition="COMMITTED")
            self.assertEqual(final["State"]["Revision"], 4)
            self.assertEqual(final["State"]["Generation"], 1)

    def test_revision_budget_leaves_room_for_resolution(self):
        with pair_writer_lock(self.live) as lease:
            record = self.initialize(lease)
            with patch.object(journal, "MAX_STATE_REVISION", 2):
                pending = self.prepare(lease, record)
                aborted = journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
                with self.assertRaisesRegex(journal.JournalError, "budget exhausted"):
                    self.prepare(lease, aborted)
                self.assertEqual(journal.inspect_journal(lease)["StateId"], aborted["StateId"])
