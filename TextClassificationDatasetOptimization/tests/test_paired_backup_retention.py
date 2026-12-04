import csv
import io
import os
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
from taxonomy_review.archive_staging import StagingError
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import pair_writer_lock

NOTE = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def confirm_prune(preview):
    return {
        "PrunePreviewId": preview["PrunePreviewId"],
        "PairStateId": preview["PairStateId"],
        "RetentionStateId": preview["RetentionStateId"],
        "CommittedVersionId": preview["CommittedVersionId"],
        "VersionsToPrune": list(preview["VersionsToPrune"]),
        "Decision": retention.CONFIRM_PRUNE_DECISION,
    }


class PairedBackupRetentionTests(unittest.TestCase):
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
                lease, expected_pair_state_id=self.pair_state["StateId"], retain=2
            )
        self.versions = [self.base.version_id]

    def commit_generation(self, index):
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
                self.backup, self.pair_state["State"]["CommittedVersionId"])
            review = delta.build_delta_plan_from_pair_bytes(
                candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=[child]
            )
            preview = pair_commit.preview_pair_commit(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}", cleaned_labels=[child],
                pair_only_no_publication=True,
            )
            consent = {
                "CommitPreviewId": preview["CommitPreviewId"],
                "StateId": preview["StateId"],
                "BaseVersionId": preview["BaseVersionId"],
                "CandidateVersionId": preview["CandidateVersionId"],
                "MaterializationId": preview["MaterializationId"],
                "TaskPreviewId": preview["TaskPreviewId"],
                "Decision": pair_commit.CONFIRM_DECISION,
            }
            res = pair_commit.commit_candidate_pair(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}",
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=[child], pair_only_no_publication=True,
                human_confirmation=consent,
            )
            self.pair_state = res["State"]
            self.ret_state = retention.record_committed_version(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
            )
            self.versions.append(res["CommittedVersionId"])
            return res["CommittedVersionId"]

    def test_preview_is_read_only_and_prune_respects_retain_pins_and_untracked(self):
        self.commit_generation(1)
        self.commit_generation(2)
        self.commit_generation(3)
        # Add an untracked valid backup (e.g. from another baseline or aborted run)
        # plus an unrecognized file; neither may ever be pruned.
        untracked = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "Foreign", "", "", "")]),
            csv_bytes(HEADERS, [("Root", "外", "", "")]),
        )
        store.save_pair_version(
            untracked, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        note_file = self.backup / "keep-notes.txt"
        note_file.write_bytes(b"operator notes")

        with pair_writer_lock(self.live) as lease:
            # Pin Gen 0 so only Gen 1 is eligible for pruning when retain=2 (Gen 2 & Gen 3 recent).
            self.ret_state = retention.pin_backup_version(
                lease, expected_retention_state_id=self.ret_state["RetentionStateId"],
                version_id=self.versions[0],
            )
            before_files = sorted(p.name for p in self.backup.iterdir())
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_files)
            self.assertFalse(preview["Approved"])
            self.assertFalse(preview["FilesDeleted"])
            self.assertFalse(preview["RetentionPruned"])
            self.assertEqual(preview["VersionsToPrune"], [self.versions[1]])
            self.assertEqual(
                set(preview["ProtectedVersionIds"]),
                {self.versions[0], self.versions[2], self.versions[3]},
            )
            self.assertEqual(preview["UntrackedVerifiedVersions"], [untracked.version_id])
            self.assertEqual(preview["UnrecognizedEntries"], ["keep-notes.txt"])

            result = retention.prune_old_backups(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
                human_confirmation=confirm_prune(preview),
            )
            self.assertEqual(result["Status"], "BACKUP_PRUNE_COMPLETE")
            self.assertTrue(result["RetentionPruned"])
            self.assertTrue(result["ConfirmationMatched"])
            self.assertEqual(result["DeletedVersions"], [self.versions[1]])
            self.ret_state = result["RetentionState"]

            # Immediate follow-up prune is a clean no-op.
            preview2 = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(preview2["VersionsToPrune"], [])
            noop = retention.prune_old_backups(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
                human_confirmation=confirm_prune(preview2),
            )
            self.assertEqual(noop["Status"], "BACKUP_PRUNE_NO_OP")
            self.assertFalse(noop["RetentionPruned"])

            # Increasing retain count after earlier prune does NOT falsely fail on
            # already-pruned Gen 1.
            self.ret_state = retention.set_retain_count(
                lease, expected_retention_state_id=self.ret_state["RetentionStateId"], retain=5
            )
            preview3 = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(preview3["VersionsToPrune"], [])

        # Protected, pinned, untracked, and unrecognized files all remain intact.
        for vid in (self.versions[0], self.versions[2], self.versions[3], untracked.version_id):
            store.load_pair_version(self.backup, vid)
        self.assertFalse((self.backup / f"pair-{self.versions[1]}.zip").exists())
        self.assertEqual(note_file.read_bytes(), b"operator notes")

    def test_unconfirmed_or_stale_confirmation_deletes_nothing(self):
        self.commit_generation(1)
        self.commit_generation(2)
        with pair_writer_lock(self.live) as lease:
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            valid = confirm_prune(preview)
            for consent in (
                None, {}, {**valid, "Decision": "WRONG"},
                {**valid, "PrunePreviewId": "0" * 64},
                {**valid, "VersionsToPrune": []},
                {**valid, "Extra": True},
            ):
                with self.subTest(consent=consent), self.assertRaisesRegex(
                        retention.RetentionError, "human confirmation"):
                    retention.prune_old_backups(
                        lease,
                        expected_pair_state_id=self.pair_state["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        human_confirmation=consent,
                    )
        self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())

    def test_pending_pair_or_active_task_blocks_all_pruning(self):
        self.commit_generation(1)
        self.commit_generation(2)
        cand = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old"), ("N0", "N1", "20261203", "contains", "AI新增"),
                                     ("N1", "N2", "20261203", "contains", "AI新增"),
                                     ("N2", "N9", "20261203", "contains", "AI新增")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        store.save_pair_version(
            cand, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            pending = journal.prepare_transaction(
                lease, self.pair_state["StateId"],
                candidate_version_id=cand.version_id,
                task_preview_id="a" * 64, materialization_id="b" * 64,
            )
            with self.assertRaisesRegex(retention.RetentionError, "pair transaction is pending"):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=pending["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )
            resolved = journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")
            # Simulate active task coordinator state -> must also block pruning.
            with patch.object(coord, "_read_task_state", return_value={"State": {"Active": {"Mode": "ARCHIVE_ONLY"}}}):
                with self.assertRaisesRegex(retention.RetentionError, "task transaction is active"):
                    retention.preview_backup_pruning(
                        lease,
                        expected_pair_state_id=resolved["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                    )
        self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())

    def test_corrupt_protected_backup_blocks_pruning_of_older_backups(self):
        self.commit_generation(1)
        self.commit_generation(2)
        # Corrupt protected Gen 1 backup; Gen 0 must NOT be pruned.
        (self.backup / f"pair-{self.versions[1]}.zip").write_bytes(b"corrupted")
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(retention.RetentionError, "protected backup version"):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=self.pair_state["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )
        self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())

    def test_unsynchronized_history_and_overlapping_scan_root_rejected(self):
        self.commit_generation(1)
        # Commit Gen 2 without recording in retention ledger -> must refuse prune.
        candidates = {
            INPUT_NAMES["edges"]: csv_bytes(
                TREE_HEADERS, [("N1", "N2", "20261203", "contains", "AI新增")]
            ),
        }
        with pair_writer_lock(self.live) as lease:
            cur_pair = store.load_pair_version(
                self.backup, self.pair_state["State"]["CommittedVersionId"])
            review = delta.build_delta_plan_from_pair_bytes(
                candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=["N2"]
            )
            p = pair_commit.preview_pair_commit(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id="c" * 64, cleaned_labels=["N2"],
                pair_only_no_publication=True,
            )
            res = pair_commit.commit_candidate_pair(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id="c" * 64,
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=["N2"], pair_only_no_publication=True,
                human_confirmation={
                    "CommitPreviewId": p["CommitPreviewId"], "StateId": p["StateId"],
                    "BaseVersionId": p["BaseVersionId"], "CandidateVersionId": p["CandidateVersionId"],
                    "MaterializationId": p["MaterializationId"], "TaskPreviewId": p["TaskPreviewId"],
                    "Decision": pair_commit.CONFIRM_DECISION,
                },
            )
            with self.assertRaisesRegex(retention.RetentionError, "not synchronized"):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=res["State"]["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )
            self.ret_state = retention.record_committed_version(
                lease,
                expected_pair_state_id=res["State"]["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
            )
            with self.assertRaises(StagingError):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=res["State"]["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                    training_scan_roots=[self.backup], archive_root=self.archive,
                )

    def test_partial_unlink_error_records_deleted_subset_and_requires_fresh_retry(self):
        self.commit_generation(1)
        self.commit_generation(2)
        self.commit_generation(3)
        # Retain=2 -> VersionsToPrune = [v0, v1]. Fail unlink on v1 after v0 unlinked.
        real_unlink = Path.unlink

        def fail_on_v1(path_self, *args, **kwargs):
            if path_self.name == f"pair-{self.versions[1]}.zip":
                raise OSError("permission denied")
            return real_unlink(path_self, *args, **kwargs)

        with pair_writer_lock(self.live) as lease:
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(preview["VersionsToPrune"], [self.versions[0], self.versions[1]])
            stale = confirm_prune(preview)
            with patch.object(Path, "unlink", fail_on_v1):
                with self.assertRaisesRegex(OSError, "permission denied"):
                    retention.prune_old_backups(
                        lease,
                        expected_pair_state_id=self.pair_state["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        human_confirmation=stale,
                    )
            after_err = retention.inspect_retention_policy(lease)
            self.assertEqual(after_err["State"]["PrunedVersionIds"], [self.versions[0]])
            self.assertNotEqual(after_err["RetentionStateId"], self.ret_state["RetentionStateId"])
            # Fresh preview only lists remaining v1 and succeeds.
            fresh = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=after_err["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(fresh["VersionsToPrune"], [self.versions[1]])
            done = retention.prune_old_backups(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=after_err["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
                human_confirmation=confirm_prune(fresh),
            )
            self.assertEqual(done["DeletedVersions"], [self.versions[1]])
        self.assertFalse((self.backup / f"pair-{self.versions[0]}.zip").exists())
        self.assertFalse((self.backup / f"pair-{self.versions[1]}.zip").exists())
        store.load_pair_version(self.backup, self.versions[2])
        store.load_pair_version(self.backup, self.versions[3])

    def test_unpin_allows_pruning_and_unpinned_does_not_delete_automatically(self):
        self.commit_generation(1)
        self.commit_generation(2)
        with pair_writer_lock(self.live) as lease:
            self.ret_state = retention.pin_backup_version(
                lease, expected_retention_state_id=self.ret_state["RetentionStateId"],
                version_id=self.versions[0],
            )
            p_pinned = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(p_pinned["VersionsToPrune"], [])
            self.ret_state = retention.unpin_backup_version(
                lease, expected_retention_state_id=self.ret_state["RetentionStateId"],
                version_id=self.versions[0],
            )
            # Unpinning itself deletes nothing.
            self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())
            p_unpinned = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            self.assertEqual(p_unpinned["VersionsToPrune"], [self.versions[0]])

    def test_mid_prune_tamper_or_hardlink_stops_before_unlink(self):
        self.commit_generation(1)
        self.commit_generation(2)
        target = self.backup / f"pair-{self.versions[0]}.zip"
        with pair_writer_lock(self.live) as lease:
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            real_hash = retention._sha256_regular_file
            calls = 0

            def tamper_second_hash(path, *, limit):
                nonlocal calls
                calls += 1
                if calls == 2 and Path(path).name == target.name:
                    target.write_bytes(b"replaced mid-prune")
                return real_hash(path, limit=limit)

            with patch.object(retention, "_sha256_regular_file", side_effect=tamper_second_hash):
                with self.assertRaisesRegex(retention.RetentionError, "changed before deletion"):
                    retention.prune_old_backups(
                        lease,
                        expected_pair_state_id=self.pair_state["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        human_confirmation=confirm_prune(preview),
                    )
        self.assertEqual(calls, 2)
        self.assertEqual(target.read_bytes(), b"replaced mid-prune")

    def test_mid_prune_hardlink_stops_before_unlink(self):
        self.commit_generation(1)
        self.commit_generation(2)
        target = self.backup / f"pair-{self.versions[0]}.zip"
        extra_link = self.root / "extra-hardlink.zip"
        with pair_writer_lock(self.live) as lease:
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            real_hash = retention._sha256_regular_file
            calls = 0

            def hardlink_second_hash(path, *, limit):
                nonlocal calls
                calls += 1
                if calls == 2 and Path(path).name == target.name:
                    os.link(target, extra_link)
                return real_hash(path, limit=limit)

            with patch.object(retention, "_sha256_regular_file", side_effect=hardlink_second_hash):
                with self.assertRaisesRegex(retention.RetentionError, "plain single-link backup file"):
                    retention.prune_old_backups(
                        lease,
                        expected_pair_state_id=self.pair_state["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        human_confirmation=confirm_prune(preview),
                    )
        self.assertEqual(calls, 2)
        self.assertTrue(target.exists())
        self.assertTrue(extra_link.exists())

    def test_shared_backup_root_and_missing_or_swapped_owner_marker_rejected(self):
        # A second baseline directory cannot share this baseline's backup root.
        second_live = self.root / "live2"
        second_live.mkdir()
        (second_live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (second_live / CLASS_NAME).write_bytes(self.base.class_bytes)
        with pair_writer_lock(second_live) as lease2:
            with self.assertRaisesRegex(journal.JournalError, "owned by another baseline"):
                journal.initialize_journal(
                    lease2,
                    self.backup,
                    {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
                )

        # Advance first baseline so v0 is obsolete, then verify missing/tampered owner
        # marker blocks preview and prune without deleting v0.
        self.commit_generation(1)
        self.commit_generation(2)
        owner_path = self.backup / journal.BACKUP_OWNER_NAME
        owner_bytes = owner_path.read_bytes()
        owner_path.unlink()
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(
                    (retention.RetentionError, journal.JournalError), "ownership marker"):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=self.pair_state["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )
        self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())

        # Restore owner marker, take a valid preview, then tamper owner marker mid-prune.
        owner_path.write_bytes(owner_bytes)
        with pair_writer_lock(self.live) as lease:
            preview = retention.preview_backup_pruning(
                lease,
                expected_pair_state_id=self.pair_state["StateId"],
                expected_retention_state_id=self.ret_state["RetentionStateId"],
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
            real_verify = journal.verify_backup_owner
            calls = 0

            def remove_owner_mid_prune(lease_arg, root_arg):
                nonlocal calls
                calls += 1
                if calls == 3:
                    owner_path.unlink()
                return real_verify(lease_arg, root_arg)

            with patch.object(journal, "verify_backup_owner", side_effect=remove_owner_mid_prune):
                with self.assertRaisesRegex(retention.RetentionError, "ownership marker"):
                    retention.prune_old_backups(
                        lease,
                        expected_pair_state_id=self.pair_state["StateId"],
                        expected_retention_state_id=self.ret_state["RetentionStateId"],
                        training_scan_roots=[self.scan], archive_root=self.archive,
                        human_confirmation=confirm_prune(preview),
                    )
        self.assertEqual(calls, 3)
        self.assertTrue((self.backup / f"pair-{self.versions[0]}.zip").exists())

    def test_ledger_byte_budget_exceeded_blocks_before_any_unlink(self):
        # Reproduce a valid ledger near MAX_RETENTION_BYTES (many previously pruned
        # versions + 5 active committed versions) where pruning 3 obsolete backups
        # would overflow MAX_RETENTION_BYTES; fail closed before unlinking anything.
        for index in range(1, 5):
            self.commit_generation(index)
        with pair_writer_lock(self.live) as lease:
            cur = retention.inspect_retention_policy(lease)
            body = dict(cur["State"])
            # Construct a valid ledger with 390 previously pruned IDs plus the 5
            # committed generations (~64 KB, within MAX_RETENTION_BYTES), so adding
            # 3 more IDs + LastPrune overflows MAX_RETENTION_BYTES (65536).
            synthetic_pruned = [f"{i:064x}" for i in range(1, 391)]
            synthetic_history = [
                {"Generation": i, "VersionId": vid}
                for i, vid in enumerate(synthetic_pruned)
            ] + [
                {"Generation": 391 + idx, "VersionId": entry["VersionId"]}
                for idx, entry in enumerate(body["CommittedHistory"])
            ]
            # Align pair journal generation to match the synthetic latest generation.
            pair_cur = journal._read_state(lease)
            pair_body = dict(pair_cur["State"])
            pair_body["Generation"] = synthetic_history[-1]["Generation"]
            pair_body["Revision"] = pair_body["Generation"] * 2
            (self.live / journal.STATE_NAME).write_bytes(journal._state_bytes(pair_body))
            new_pair_state = journal._read_state(lease)

            near_full_body = {
                **body,
                "Revision": body["Revision"] + 1,
                "CommittedHistory": synthetic_history,
                "PrunedVersionIds": sorted(synthetic_pruned),
                "LastPrune": None,
            }
            raw = retention._state_bytes(near_full_body)
            # Confirm the starting ledger itself is valid and fits under MAX_RETENTION_BYTES,
            # while adding 3 deleted versions + LastPrune overflows MAX_RETENTION_BYTES.
            self.assertLessEqual(len(raw), retention.MAX_RETENTION_BYTES)
            (self.live / retention.RETENTION_STATE_NAME).write_bytes(raw)
            near_full = retention.inspect_retention_policy(lease)

            with self.assertRaisesRegex(retention.RetentionError, "exceeds byte budget"):
                retention.preview_backup_pruning(
                    lease,
                    expected_pair_state_id=new_pair_state["StateId"],
                    expected_retention_state_id=near_full["RetentionStateId"],
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )
        # All 5 real backup files remain untouched on disk.
        for vid in self.versions:
            self.assertTrue((self.backup / f"pair-{vid}.zip").exists())


