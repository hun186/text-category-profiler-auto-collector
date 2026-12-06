import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_snapshot_exchange as exchange
from taxonomy_review import gui_execution_service as gui_service
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review.archive_staging import StagingError
from taxonomy_review.class_table_metadata import DEFAULT_TREE
from taxonomy_review.paired_delta_plan import HEADERS, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import LOCK_NAME, pair_writer_lock


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class PairedSnapshotExchangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive, self.exports = [
            self.root / x for x in ("live", "backup", "scan", "archive", "exports")
        ]
        for path in (self.live, self.backup, self.scan, self.archive, self.exports):
            path.mkdir()
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def init_journal(self):
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            return journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )

    def test_uninitialized_baseline_requires_explicit_fallback_and_writes_zero_files(self):
        before = sorted(p.name for p in self.live.iterdir())
        with self.assertRaisesRegex(exchange.SnapshotExchangeError, "allow_uninitialized_fallback"):
            exchange.resolve_effective_snapshot(self.live)
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), before)
        self.assertFalse((self.live / LOCK_NAME).exists())

        desc, pair = exchange.resolve_effective_snapshot(
            self.live, allow_uninitialized_fallback=True
        )
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), before)
        self.assertFalse((self.live / LOCK_NAME).exists())
        self.assertEqual(desc["Snapshot"]["Source"], "UNINITIALIZED_COMPATIBILITY_FALLBACK")
        self.assertIsNone(desc["Snapshot"]["Generation"])
        self.assertEqual(pair.version_id, self.base.version_id)
        self.assertTrue(desc["Snapshot"]["FrozenPerRun"])
        self.assertFalse(desc["FilesModified"])
        self.assertFalse(desc["LockFileCreated"])

        # Real tracked repository baseline also works read-only with explicit fallback.
        prod_dir = DEFAULT_TREE.parent
        prod_before = sorted(p.name for p in prod_dir.iterdir())
        prod_desc, _ = exchange.resolve_effective_snapshot(
            prod_dir, allow_uninitialized_fallback=True
        )
        self.assertEqual(sorted(p.name for p in prod_dir.iterdir()), prod_before)
        self.assertEqual(prod_desc["Snapshot"]["Source"], "UNINITIALIZED_COMPATIBILITY_FALLBACK")

    def test_committed_journal_export_and_consumer_verification_roundtrip(self):
        state = self.init_journal()
        exported = exchange.export_frozen_snapshot(
            self.live, self.exports,
            snapshot_name="run-20261203-01",
            expected_version_id=self.base.version_id,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        self.assertTrue(exported["Exported"])
        self.assertTrue(exported["Verified"])
        self.assertFalse(exported["BaselineFilesModified"])
        self.assertFalse(exported["Approved"])
        self.assertEqual(exported["Snapshot"]["Source"], "COMMITTED_JOURNAL_PAIR")
        self.assertEqual(exported["Snapshot"]["Generation"], 0)
        self.assertEqual(exported["Snapshot"]["CommittedStateId"], state["StateId"])

        snap_dir = Path(exported["SnapshotDirectory"])
        verified, pair = exchange.verify_frozen_snapshot(snap_dir)
        self.assertEqual(verified["SnapshotId"], exported["SnapshotId"])
        self.assertEqual(pair, self.base)

        # Re-exporting to same or case-colliding name fails closed (no overwrite).
        for duplicate in ("run-20261203-01", "RUN-20261203-01"):
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(
                    exchange.SnapshotExchangeError, "already exists|collides"):
                exchange.export_frozen_snapshot(
                    self.live, self.exports,
                    snapshot_name=duplicate,
                    training_scan_roots=[self.scan], archive_root=self.archive,
                )

        # Any tampering or extra file in exported snapshot fails consumer verification.
        extra = snap_dir / "stray.txt"
        extra.write_bytes(b"extra")
        with self.assertRaisesRegex(exchange.SnapshotExchangeError, "must contain exactly"):
            exchange.verify_frozen_snapshot(snap_dir)
        extra.unlink()

        (snap_dir / CLASS_NAME).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            exchange.verify_frozen_snapshot(snap_dir)

    def test_gui_export_requires_committed_version_confirmation_and_isolation(self):
        runtime = self.root / "runtime"
        runtime.mkdir()
        kwargs = dict(runtime_root=runtime, archive_root=self.archive,
                      training_scan_roots=[self.scan], baseline_dir=self.live)
        with self.assertRaises(ValueError):
            gui_service.prepare_gui_snapshot_export(self.exports, **kwargs)
        self.assertEqual(list(self.exports.iterdir()), [])
        self.init_journal()
        for target in (self.live, self.backup, self.scan, self.archive, runtime):
            with self.subTest(target=target), self.assertRaises(ValueError):
                gui_service.prepare_gui_snapshot_export(target, **kwargs)
        before = {p.name: p.read_bytes() for p in self.live.iterdir() if p.is_file()}
        plan = gui_service.prepare_gui_snapshot_export(self.exports, **kwargs)
        self.assertEqual(plan["VersionId"], self.base.version_id)
        self.assertEqual(list(self.exports.iterdir()), [])
        with self.assertRaises(gui_service.GuiExecutionError):
            gui_service.execute_gui_snapshot_export(plan)
        stale = dict(plan, VersionId="0" * 64)
        with self.assertRaises(gui_service.GuiExecutionError):
            gui_service.execute_gui_snapshot_export(stale, confirmed=True)
        self.assertEqual(list(self.exports.iterdir()), [])
        result = gui_service.execute_gui_snapshot_export(plan, confirmed=True)
        self.assertTrue(result["Verified"])
        verified, pair = exchange.verify_frozen_snapshot(result["SnapshotDirectory"])
        self.assertEqual(pair, self.base)
        self.assertEqual(verified["SnapshotId"], result["SnapshotId"])
        self.assertEqual({p.name: p.read_bytes() for p in self.live.iterdir() if p.is_file()}, before)
        with self.assertRaises(ValueError):
            gui_service.execute_gui_snapshot_export(plan, confirmed=True)

    def test_pending_diverged_or_unisolated_export_fails_closed(self):
        state = self.init_journal()
        cand = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old"), ("N0", "N1", "20261203", "contains", "AI新增")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        store.save_pair_version(
            cand, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )

        # Overlapping export root inside training scan root is rejected.
        with self.assertRaises(StagingError):
            exchange.export_frozen_snapshot(
                self.live, self.scan,
                training_scan_roots=[self.scan], archive_root=self.archive,
            )

        # Mismatched expected_version_id is rejected before writing anything.
        with self.assertRaisesRegex(exchange.SnapshotExchangeError, "expected_version_id"):
            exchange.export_frozen_snapshot(
                self.live, self.exports,
                expected_version_id="0" * 64,
                training_scan_roots=[self.scan], archive_root=self.archive,
            )
        self.assertEqual(list(self.exports.iterdir()), [])

        # Pending pair transaction refuses snapshot resolution (never serves candidate).
        with pair_writer_lock(self.live) as lease:
            pending = journal.prepare_transaction(
                lease, state["StateId"],
                candidate_version_id=cand.version_id,
                task_preview_id="a" * 64, materialization_id="b" * 64,
            )
        with self.assertRaisesRegex(exchange.SnapshotExchangeError, "pending, active, or diverged"):
            exchange.resolve_effective_snapshot(self.live)
        with pair_writer_lock(self.live) as lease:
            journal.resolve_transaction(lease, pending["StateId"], disposition="ABORTED")

        # Diverged live CSV also refuses snapshot resolution.
        (self.live / CLASS_NAME).write_bytes(b"edited")
        with self.assertRaisesRegex(exchange.SnapshotExchangeError, "pending, active, or diverged"):
            exchange.resolve_effective_snapshot(self.live)

    def test_readonly_cli_resolve_and_verify(self):
        self.init_journal()
        exported = exchange.export_frozen_snapshot(
            self.live, self.exports,
            snapshot_name="cli-snap",
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        out1 = io.StringIO()
        with patch("sys.stdout", out1):
            code1 = exchange.main(["--baseline-dir", str(self.live)])
        self.assertEqual(code1, 0)
        self.assertEqual(json.loads(out1.getvalue())["SnapshotId"], exported["SnapshotId"])

        out2 = io.StringIO()
        with patch("sys.stdout", out2):
            code2 = exchange.main(["--verify-snapshot", exported["SnapshotDirectory"]])
        self.assertEqual(code2, 0)
        self.assertTrue(json.loads(out2.getvalue())["Verified"])

    def test_concurrent_init_during_fallback_read_refuses_pending_candidate(self):
        cand = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "", "", "old"),
                                     ("N0", "N1", "20261203", "contains", "AI新增")]),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        store.save_pair_version(
            cand, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        real_read = exchange._read_uninitialized_pair
        injected = False

        def writer_initializes_and_writes_pending_before_read(directory):
            nonlocal injected
            injected = True
            with pair_writer_lock(directory) as lease:
                state = journal.initialize_journal(
                    lease, self.backup,
                    {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
                )
                journal.prepare_transaction(
                    lease, state["StateId"],
                    candidate_version_id=cand.version_id,
                    task_preview_id="a" * 64, materialization_id="b" * 64,
                )
                (directory / TREE_NAME).write_bytes(cand.tree_bytes)
                # Writer still holds its lease while fallback reads the pending candidate.
                return real_read(directory)

        with patch.object(
            exchange, "_read_uninitialized_pair",
            side_effect=writer_initializes_and_writes_pending_before_read,
        ):
            with self.assertRaisesRegex(exchange.SnapshotExchangeError, "appeared during fallback read"):
                exchange.resolve_effective_snapshot(self.live, allow_uninitialized_fallback=True)
        self.assertTrue(injected)

    def test_verify_frozen_snapshot_accepts_cross_os_provenance_paths_and_rejects_relative(self):
        for label, baseline_str, backup_str in (
            ("windows_drive", r"C:\ATEI\baseline", rf"C:\ATEI\backup\pair-{self.base.version_id}.zip"),
            ("windows_unc", r"\\fileserver\atei\baseline", rf"\\fileserver\atei\backup\pair-{self.base.version_id}.zip"),
            ("posix", "/srv/atei/baseline", f"/srv/atei/backup/pair-{self.base.version_id}.zip"),
        ):
            with self.subTest(label=label):
                snap_dir = self.exports / f"cross-os-{label}"
                snap_dir.mkdir()
                (snap_dir / TREE_NAME).write_bytes(self.base.tree_bytes)
                (snap_dir / CLASS_NAME).write_bytes(self.base.class_bytes)
                body = {
                    "SchemaVersion": 1,
                    "Kind": "ATEI_IMMUTABLE_PAIRED_SNAPSHOT",
                    "Source": "COMMITTED_JOURNAL_PAIR",
                    "BaselineDirectory": baseline_str,
                    "Generation": 1,
                    "CommittedStateId": "1" * 64,
                    "BackupOwnerMarkerId": "2" * 64,
                    "BackupPath": backup_str,
                    "VersionId": self.base.version_id,
                    "Files": {
                        TREE_NAME: {"Sha256": self.base.tree_sha256, "Bytes": len(self.base.tree_bytes)},
                        CLASS_NAME: {"Sha256": self.base.class_sha256, "Bytes": len(self.base.class_bytes)},
                    },
                    "FrozenPerRun": True,
                    "Approved": False,
                }
                (snap_dir / exchange.SNAPSHOT_MANIFEST_NAME).write_bytes(exchange._manifest_bytes(body))
                verified, pair = exchange.verify_frozen_snapshot(snap_dir)
                self.assertTrue(verified["Verified"])
                self.assertEqual(pair, self.base)

        for bad_path in ("relative/baseline", r"C:relative\baseline", r"\no-drive\baseline"):
            with self.subTest(bad_path=bad_path):
                self.assertFalse(exchange._is_provenance_absolute_path(bad_path))


