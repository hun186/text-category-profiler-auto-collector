import csv
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from taxonomy_review import backup_retention_service as svc
from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import pair_writer_lock

NOTE = "AI新增｜日期=2026-12-26｜來源=類別結構分析｜理由=保留測試｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class BackupRetentionServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [
            self.root / name for name in ("live", "backup", "scan", "archive")
        ]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "20200101", "contains", "old")]),
            csv_bytes(HEADERS, [("Root", "根", "原說明", "old")]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def _init_runtime(self, *, retain=2):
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
        self.versions = [self.base.version_id]

    def _commit_generation(self, index, *, sync_retention=True):
        parent = f"N{index - 1}"
        child = f"N{index}"
        candidates = {
            INPUT_NAMES["edges"]: csv_bytes(
                TREE_HEADERS, [(parent, child, "20261226", "contains", "AI新增")],
            ),
            INPUT_NAMES["new_metadata"]: csv_bytes(
                HEADERS, [(child, f"類{index}", f"說明{index}", NOTE)],
            ),
        }
        with pair_writer_lock(self.live) as lease:
            cur_pair = store.load_pair_version(
                self.backup, self.pair_state["State"]["CommittedVersionId"],
            )
            review = delta.build_delta_plan_from_pair_bytes(
                candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=[child],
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
            if sync_retention:
                self.ret_state = retention.record_committed_version(
                    lease,
                    expected_pair_state_id=self.pair_state["StateId"],
                    expected_retention_state_id=self.ret_state["RetentionStateId"],
                )
            self.versions.append(res["CommittedVersionId"])
            return res["CommittedVersionId"]

    def test_uninitialized_baseline_creates_zero_lock_files(self):
        before = sorted(p.name for p in self.live.iterdir())
        calls = (
            lambda: svc.prepare_pin_backup_plan(self.base.version_id, baseline_dir=self.live),
            lambda: svc.prepare_unpin_backup_plan(self.base.version_id, baseline_dir=self.live),
            lambda: svc.prepare_set_retain_count_plan(5, baseline_dir=self.live),
            lambda: svc.prepare_sync_retention_plan(baseline_dir=self.live),
            lambda: svc.prepare_prune_backups_plan(
                baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
            ),
        )
        for fn in calls:
            with self.assertRaises(svc.BackupRetentionServiceError):
                fn()
        self.assertEqual(before, sorted(p.name for p in self.live.iterdir()))

    def test_strict_confirmed_true_required_for_all_executors(self):
        dummy = {"Status": "READY_FOR_CONFIRMATION", "Action": "PIN"}
        executors = (
            svc.execute_pin_backup_plan,
            svc.execute_unpin_backup_plan,
            svc.execute_set_retain_count_plan,
            svc.execute_sync_retention_plan,
            svc.execute_prune_backups_plan,
        )
        for fn in executors:
            for bad in (False, 1, "yes", None):
                with self.assertRaises(svc.BackupRetentionServiceError):
                    fn(dummy, confirmed=bad)

    def test_pin_and_unpin_lifecycle_and_drift_rejection(self):
        self._init_runtime()
        self._commit_generation(1)
        target_vid = self.versions[0]

        # Missing / invalid version rejected
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.prepare_pin_backup_plan("BAD", baseline_dir=self.live)
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.prepare_pin_backup_plan("f" * 64, baseline_dir=self.live)

        # Not pinned -> NOT_PINNED
        np = svc.prepare_unpin_backup_plan(target_vid, baseline_dir=self.live)
        self.assertEqual(np["Status"], "NOT_PINNED")

        # Pin -> execute -> ALREADY_PINNED
        plan_pin = svc.prepare_pin_backup_plan(target_vid, baseline_dir=self.live)
        self.assertEqual(plan_pin["Status"], "READY_FOR_CONFIRMATION")
        self.assertIn(target_vid, plan_pin["ConfirmationText"])
        res_pin = svc.execute_pin_backup_plan(plan_pin, confirmed=True)
        self.assertEqual(res_pin["Status"], "PINNED")
        self.assertIn(target_vid, res_pin["RetentionState"]["State"]["PinnedVersionIds"])
        self.assertEqual(
            svc.prepare_pin_backup_plan(target_vid, baseline_dir=self.live)["Status"],
            "ALREADY_PINNED",
        )

        # Prepare unpin, then mutate retention state -> stale plan rejected
        plan_unpin = svc.prepare_unpin_backup_plan(target_vid, baseline_dir=self.live)
        self.assertEqual(plan_unpin["Status"], "READY_FOR_CONFIRMATION")
        self.assertIn("不會", plan_unpin["ConfirmationText"])
        plan_retain = svc.prepare_set_retain_count_plan(4, baseline_dir=self.live)
        svc.execute_set_retain_count_plan(plan_retain, confirmed=True)
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.execute_unpin_backup_plan(plan_unpin, confirmed=True)

        # Fresh unpin succeeds and keeps backup file intact
        plan_unpin2 = svc.prepare_unpin_backup_plan(target_vid, baseline_dir=self.live)
        res_unpin = svc.execute_unpin_backup_plan(plan_unpin2, confirmed=True)
        self.assertEqual(res_unpin["Status"], "UNPINNED")
        self.assertNotIn(target_vid, res_unpin["RetentionState"]["State"]["PinnedVersionIds"])
        self.assertTrue((self.backup / f"pair-{target_vid}.zip").is_file())

    def test_set_retain_count_and_sync_lifecycle(self):
        self._init_runtime(retain=2)
        for bad in (0, 513, True, "3"):
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_set_retain_count_plan(bad, baseline_dir=self.live)
        self.assertEqual(
            svc.prepare_set_retain_count_plan(2, baseline_dir=self.live)["Status"],
            "NO_CHANGE",
        )
        r_plan = svc.prepare_set_retain_count_plan(3, baseline_dir=self.live)
        self.assertEqual(r_plan["Status"], "READY_FOR_CONFIRMATION")
        self.assertIn("不會", r_plan["ConfirmationText"])
        r_res = svc.execute_set_retain_count_plan(r_plan, confirmed=True)
        self.assertEqual(r_res["Status"], "RETAIN_COUNT_UPDATED")
        self.assertEqual(r_res["NewRetain"], 3)

        # Already synchronized
        self.assertEqual(
            svc.prepare_sync_retention_plan(baseline_dir=self.live)["Status"],
            "ALREADY_SYNCHRONIZED",
        )

        # Commit generation without syncing retention ledger -> SYNC_RETENTION
        self._commit_generation(1, sync_retention=False)
        s_plan = svc.prepare_sync_retention_plan(baseline_dir=self.live)
        self.assertEqual(s_plan["Status"], "READY_FOR_CONFIRMATION")
        self.assertEqual(s_plan["CommittedGeneration"], 1)
        s_res = svc.execute_sync_retention_plan(s_plan, confirmed=True)
        self.assertEqual(s_res["Status"], "RETENTION_SYNCHRONIZED")
        self.assertEqual(
            svc.prepare_sync_retention_plan(baseline_dir=self.live)["Status"],
            "ALREADY_SYNCHRONIZED",
        )

    def test_confirmed_prune_preserves_protected_pinned_untracked_and_rejects_bad_inputs(self):
        self._init_runtime(retain=2)
        self._commit_generation(1)
        # Under retain=2 with 2 versions (0, 1) -> NO_PRUNE_CANDIDATES
        no_plan = svc.prepare_prune_backups_plan(
            baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
        )
        self.assertEqual(no_plan["Status"], "NO_PRUNE_CANDIDATES")

        # Reject invalid training_scan_roots
        for bad_roots in (None, str(self.scan), ["relative/path"], [""]):
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_prune_backups_plan(
                    baseline_dir=self.live, archive_root=self.archive, training_scan_roots=bad_roots,
                )

        # Commit gens 2 and 3; pin gen 0 so only gen 1 is prune-eligible
        self._commit_generation(2)
        self._commit_generation(3)
        pin_p = svc.prepare_pin_backup_plan(self.versions[0], baseline_dir=self.live)
        svc.execute_pin_backup_plan(pin_p, confirmed=True)

        # Add untracked valid backup & unrecognized file
        untracked = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "Foreign", "", "contains", "")]),
            csv_bytes(HEADERS, [("Root", "外", "", "")]),
        )
        store.save_pair_version(
            untracked, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        note_file = self.backup / "keep-me.txt"
        note_file.write_text("keep", encoding="utf-8")

        prune_plan = svc.prepare_prune_backups_plan(
            baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
        )
        self.assertEqual(prune_plan["Status"], "READY_FOR_CONFIRMATION")
        self.assertEqual(prune_plan["VersionsToPrune"], [self.versions[1]])
        self.assertIn(f"pair-{self.versions[1]}.zip", prune_plan["ConfirmationText"])
        self.assertIn(prune_plan["Proposal"]["PruneFileSha256"][self.versions[1]], prune_plan["ConfirmationText"])
        self.assertIn(f"pair-{untracked.version_id}.zip", prune_plan["ConfirmationText"])

        # Busy lock must block execution
        with pair_writer_lock(self.live):
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.execute_prune_backups_plan(prune_plan, confirmed=True)

        # Execute confirmed prune
        res = svc.execute_prune_backups_plan(prune_plan, confirmed=True)
        self.assertEqual(res["Status"], "BACKUP_PRUNE_COMPLETE")
        self.assertEqual(res["DeletedVersions"], [self.versions[1]])
        self.assertFalse((self.backup / f"pair-{self.versions[1]}.zip").exists())
        for keep_vid in (self.versions[0], self.versions[2], self.versions[3], untracked.version_id):
            self.assertTrue((self.backup / f"pair-{keep_vid}.zip").is_file())
        self.assertTrue(note_file.is_file())

    def test_unverified_backup_owner_and_pending_rejected(self):
        self._init_runtime()
        with mock.patch.object(
            journal, "verify_backup_owner",
            side_effect=journal.JournalError("owner mismatch"),
        ):
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_set_retain_count_plan(5, baseline_dir=self.live)
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_prune_backups_plan(
                    baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
                )

        # Pending pair transaction rejected fail-closed
        orig_inspect = svc.coord.inspect_task_state

        def pending_state(lease):
            info = orig_inspect(lease)
            info["PairState"]["State"]["Pending"] = {"TxId": "pending"}
            return info

        with mock.patch.object(svc.coord, "inspect_task_state", side_effect=pending_state):
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_set_retain_count_plan(5, baseline_dir=self.live)
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.prepare_prune_backups_plan(
                    baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
                )

    def test_tampered_plans_and_current_retain_mismatch_do_not_mutate_disk(self):
        self._init_runtime(retain=2)
        self._commit_generation(1)
        vid = self.versions[0]
        retention_file = self.live / retention.RETENTION_STATE_NAME
        before_bytes = retention_file.read_bytes()

        pin_plan = svc.prepare_pin_backup_plan(vid, baseline_dir=self.live)
        for bad_patch in (
            {"PairStateId": None},
            {"RetentionStateId": None},
            {"PairStateId": "BAD"},
            {"RetentionStateId": "BAD"},
        ):
            bad = {**pin_plan, **bad_patch}
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.execute_pin_backup_plan(bad, confirmed=True)
        for missing_key in ("VersionId", "BaselineDirectory", "PairStateId", "RetentionStateId"):
            bad = {k: v for k, v in pin_plan.items() if k != missing_key}
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.execute_pin_backup_plan(bad, confirmed=True)

        # CurrentRetain mismatch must reject before writing retention ledger
        retain_plan = svc.prepare_set_retain_count_plan(5, baseline_dir=self.live)
        tampered_retain = {**retain_plan, "CurrentRetain": 9}
        with self.assertRaises(svc.BackupRetentionServiceError) as ctx:
            svc.execute_set_retain_count_plan(tampered_retain, confirmed=True)
        self.assertIn("保留上限已變更", str(ctx.exception))
        self.assertEqual(retention_file.read_bytes(), before_bytes)

        missing_curr = {k: v for k, v in retain_plan.items() if k != "CurrentRetain"}
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.execute_set_retain_count_plan(missing_curr, confirmed=True)
        self.assertEqual(retention_file.read_bytes(), before_bytes)

        # Tampered PRUNE plans
        self._commit_generation(2)
        self._commit_generation(3)
        pin_p = svc.prepare_pin_backup_plan(self.versions[0], baseline_dir=self.live)
        svc.execute_pin_backup_plan(pin_p, confirmed=True)
        prune_plan = svc.prepare_prune_backups_plan(
            baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
        )
        for missing_key in ("CommittedVersionId", "PrunePreviewId", "VersionsToPrune", "ArchiveRoot", "TrainingScanRoots"):
            bad = {k: v for k, v in prune_plan.items() if k != missing_key}
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.execute_prune_backups_plan(bad, confirmed=True)
        for bad_list in ([], "not-a-list", [self.versions[1], self.versions[1]], ["BAD"]):
            bad = {**prune_plan, "VersionsToPrune": bad_list}
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc.execute_prune_backups_plan(bad, confirmed=True)
        bad_committed = {**prune_plan, "CommittedVersionId": "0" * 64}
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.execute_prune_backups_plan(bad_committed, confirmed=True)
        self.assertTrue((self.backup / f"pair-{self.versions[1]}.zip").is_file())

        # Direct helper check: _require_healthy_retention_context requires IDs when requested
        with pair_writer_lock(self.live) as lease:
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc._require_healthy_retention_context(
                    lease, expected_pair_state_id=None, expected_retention_state_id="a" * 64,
                    require_expected_ids=True,
                )

    def test_prune_drift_rejected_after_pin(self):
        self._init_runtime(retain=2)
        self._commit_generation(1)
        self._commit_generation(2)
        self._commit_generation(3)
        prune_plan = svc.prepare_prune_backups_plan(
            baseline_dir=self.live, archive_root=self.archive, training_scan_roots=[self.scan],
        )
        self.assertEqual(prune_plan["Status"], "READY_FOR_CONFIRMATION")
        pin_p = svc.prepare_pin_backup_plan(prune_plan["VersionsToPrune"][0], baseline_dir=self.live)
        svc.execute_pin_backup_plan(pin_p, confirmed=True)
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc.execute_prune_backups_plan(prune_plan, confirmed=True)
        for vid in prune_plan["VersionsToPrune"]:
            self.assertTrue((self.backup / f"pair-{vid}.zip").is_file())

    def test_orphan_sidecar_and_scan_root_normalization(self):
        orphan = self.root / "orphan"
        orphan.mkdir()
        (orphan / journal.STATE_NAME).write_text("{}", encoding="utf-8")
        with self.assertRaises(svc.BackupRetentionServiceError) as ctx:
            svc.prepare_sync_retention_plan(baseline_dir=orphan)
        self.assertIn("缺少寫入鎖檔", str(ctx.exception))
        self.assertNotIn("尚未初始化", str(ctx.exception))

        # Empty tuple allowed
        arch, roots = svc._normalize_prune_scan_roots(self.archive, ())
        self.assertEqual(arch, self.archive.resolve())
        self.assertEqual(roots, (self.archive.resolve(),))

        # Parent traversal rejected
        with self.assertRaises(svc.BackupRetentionServiceError):
            svc._normalize_prune_scan_roots(self.archive, [str(self.scan / ".." / "scan")])

        # Symlink rejected when supported by OS
        sym_scan = self.root / "sym_scan"
        try:
            sym_scan.symlink_to(self.scan, target_is_directory=True)
        except OSError:
            pass
        else:
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc._normalize_prune_scan_roots(self.archive, [sym_scan])
            with self.assertRaises(svc.BackupRetentionServiceError):
                svc._validate_baseline_dir(sym_scan)

