import csv
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from taxonomy_review import archive_publication as pub
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review import task_review
from taxonomy_review.archive_path_preview import plan_archive_paths
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import (
    CLASS_NAME, TREE_NAME, load_pair_version, make_pair_version, save_pair_version,
)
from taxonomy_review.paired_writer_lock import pair_writer_lock

WORKDIR = Path(__file__).resolve().parents[1]
NOTE = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


def csv_bytes(header, rows, *, trailing_newline=True):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    text = out.getvalue()
    if not trailing_newline and text.endswith("\r\n"):
        text = text[:-2]
    return text.encode("utf-8-sig")


def write_zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def confirm_commit(preview):
    return {
        "TaskCommitPreviewId": preview["TaskCommitPreviewId"],
        "PairStateId": preview["PairStateId"],
        "TaskStateId": preview["TaskStateId"],
        "Mode": preview["Mode"],
        "BaseVersionId": preview["BaseVersionId"],
        "CandidateVersionId": preview["CandidateVersionId"],
        "MaterializationId": preview["MaterializationId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskDirectory": preview["TaskDirectory"],
        "Decision": coord.CONFIRM_COMMIT_DECISION,
    }


def confirm_recovery(preview):
    decision = (
        coord.CONFIRM_ABORT_RECOVERY_DECISION
        if preview["Action"] == "ABORT_AND_ROLLBACK"
        else coord.CONFIRM_FINALIZE_RECOVERY_DECISION
    )
    return {
        "TaskRecoveryPreviewId": preview["TaskRecoveryPreviewId"],
        "TaskStateId": preview["TaskStateId"],
        "TaskTransactionId": preview["TaskTransactionId"],
        "ObservedPairStatus": preview["ObservedPairStatus"],
        "ObservedArchiveStatus": preview["ObservedArchiveStatus"],
        "Action": preview["Action"],
        "Decision": decision,
    }


class TaskCommitCoordinatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scratch, self.archive, self.scan, self.zips = [
            self.root / name for name in ("live", "backup", "scratch", "archive", "scan", "zips")
        ]
        for path in (self.live, self.backup, self.scratch, self.archive, self.scan, self.zips):
            path.mkdir()
        self.base = make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "A", "", "", "old")], trailing_newline=False),
            csv_bytes(HEADERS, [("Root", "根", "", "old")]),
        )
        self.tree = self.live / TREE_NAME
        self.meta = self.live / CLASS_NAME
        self.tree.write_bytes(self.base.tree_bytes)
        self.meta.write_bytes(self.base.class_bytes)
        save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan, self.archive], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            self.pair_initial = journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )

    def make_task_zips(self, prefix, *, edges, new_meta=None, cleaned_label="B"):
        s1 = self.zips / f"1. {prefix}_分類擴增成果.zip"
        s2 = self.zips / f"2. {prefix}_爬文結果.zip"
        s3 = self.zips / f"3. {prefix}_清整結果.zip"
        stage1_files = {
            INPUT_NAMES["edges"]: csv_bytes(TREE_HEADERS, edges),
            "report.md": b"task report",
            "文本元素據連結檔案/index.txt": b"excluded link index",
            f"文本元素據連結檔案/#T#[{cleaned_label}]/url.txt": b"excluded url",
        }
        if new_meta is not None:
            stage1_files[INPUT_NAMES["new_metadata"]] = csv_bytes(HEADERS, new_meta)
        write_zip(s1, stage1_files)
        write_zip(s2, {f"#T#[{cleaned_label}]/raw.txt": b"raw text"})
        write_zip(s3, {
            f"#T#[{cleaned_label}]/clean.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"legacy log",
        })
        sources = (s1, s2, s3)
        hashes = {
            f"Stage{i}": hashlib.sha256(p.read_bytes()).hexdigest()
            for i, p in enumerate(sources, 1)
        }
        return sources, hashes

    def prepare_inputs(self, sources, hashes, *, domain="金融", topic="主題", day="20261203"):
        task_rep = task_review.preview_task(*sources, base_tree=self.tree, base_class=self.meta)
        path_rep = plan_archive_paths(*sources, domain, topic, day, archive_root=self.archive)
        return dict(
            domain=domain, topic=topic, task_date=day,
            expected_task_preview_id=task_rep["TaskPreviewId"],
            expected_path_preview_id=path_rep["PathPreviewId"],
            expected_archive_hashes=hashes,
            staging_root=self.scratch,
            training_scan_roots=[self.scan, self.archive],
            archive_root=self.archive,
        )

    def test_preview_is_strictly_read_only(self):
        sources, hashes = self.make_task_zips(
            "TaskA",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = coord.preview_task_commit(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
            )
            self.assertEqual(preview["Mode"], "TAXONOMY_AND_ARCHIVE")
            self.assertEqual(preview["FilesToUpdate"], [TREE_NAME, CLASS_NAME])
            self.assertFalse(preview["Approved"])
            self.assertFalse(preview["Published"])
            self.assertFalse(preview["FilesModified"])
            self.assertFalse(preview["TrainingManifestRequired"])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "UNINITIALIZED_PAIR_CLEAN")
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])
        self.assertFalse((self.live / coord.TASK_STATE_NAME).exists())

    def test_commit_taxonomy_and_archive_end_to_end(self):
        sources, hashes = self.make_task_zips(
            "TaskA",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        raw_zip_bytes = sources[1].read_bytes()
        kwargs = self.prepare_inputs(sources, hashes)
        with pair_writer_lock(self.live) as lease:
            preview = coord.preview_task_commit(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
            )
            result = coord.commit_task(
                lease, *sources,
                expected_pair_state_id=self.pair_initial["StateId"],
                human_confirmation=confirm_commit(preview),
                **kwargs,
            )
            self.assertEqual(result["Status"], "TASK_COMMIT_COMPLETE")
            self.assertEqual(result["Mode"], "TAXONOMY_AND_ARCHIVE")
            self.assertEqual(result["Generation"], 1)
            self.assertEqual(result["UpdatedBaselineFiles"], [TREE_NAME, CLASS_NAME])
            self.assertTrue(result["ArchivePublication"]["Published"])
            self.assertTrue(result["ArchivePublication"]["Verified"])
            self.assertFalse(result["RetentionPruned"])
            self.assertFalse(result["Approved"])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")

        self.assertTrue(self.tree.read_bytes().startswith(self.base.tree_bytes))
        self.assertTrue(self.meta.read_bytes().startswith(self.base.class_bytes))
        self.assertEqual(load_pair_version(self.backup, self.base.version_id), self.base)
        committed_pair = load_pair_version(self.backup, result["CommittedVersionId"])
        self.assertEqual(self.tree.read_bytes(), committed_pair.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), committed_pair.class_bytes)
        self.assertEqual(list(self.scratch.iterdir()), [])

        task_dir = Path(result["ArchivePublication"]["TaskDirectory"])
        self.assertEqual(task_dir, self.archive / "金融" / "主題" / "20261203")
        stage1_dir = task_dir / "1. TaskA_分類擴增成果_解壓_除去文本元素據連結檔案"
        stage2_zip = task_dir / "2. TaskA_爬文結果.zip"
        stage3_dir = task_dir / "3. TaskA_清整結果"
        self.assertFalse((stage1_dir / "文本元素據連結檔案").exists())
        self.assertEqual(stage2_zip.read_bytes(), raw_zip_bytes)
        self.assertEqual((stage3_dir / "#T#[B]" / "clean.txt").read_bytes(), "清整正文".encode("utf-8"))

    def test_commit_archive_only_no_taxonomy_change_keeps_generation_and_publishes(self):
        sources, hashes = self.make_task_zips("TaskNoDelta", edges=[], cleaned_label="A")
        kwargs = self.prepare_inputs(sources, hashes, day="20261204")
        tree_mtime = self.tree.stat().st_mtime_ns
        meta_mtime = self.meta.stat().st_mtime_ns
        with pair_writer_lock(self.live) as lease:
            preview = coord.preview_task_commit(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
            )
            self.assertEqual(preview["Mode"], "ARCHIVE_ONLY")
            self.assertEqual(preview["FilesToUpdate"], [])
            result = coord.commit_task(
                lease, *sources,
                expected_pair_state_id=self.pair_initial["StateId"],
                human_confirmation=confirm_commit(preview),
                **kwargs,
            )
            self.assertEqual(result["Mode"], "ARCHIVE_ONLY")
            self.assertEqual(result["Generation"], 0)
            self.assertIsNone(result["PairTransactionId"])
            self.assertEqual(result["UpdatedBaselineFiles"], [])
            self.assertEqual(
                result["TaskState"]["State"]["LastResolved"]["Mode"], "ARCHIVE_ONLY"
            )
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")
        self.assertEqual(self.tree.stat().st_mtime_ns, tree_mtime)
        self.assertEqual(self.meta.stat().st_mtime_ns, meta_mtime)
        self.assertTrue((self.archive / "金融" / "主題" / "20261204").is_dir())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_unconfirmed_or_mismatched_confirmation_writes_nothing(self):
        sources, hashes = self.make_task_zips(
            "TaskA",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        before_backups = sorted(p.name for p in self.backup.iterdir())
        with pair_writer_lock(self.live) as lease:
            preview = coord.preview_task_commit(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
            )
            valid = confirm_commit(preview)
            for consent in (
                None, {}, {**valid, "Decision": "WRONG"},
                {**valid, "TaskCommitPreviewId": "0" * 64},
                {**valid, "Mode": "ARCHIVE_ONLY"},
                {**valid, "Extra": True},
            ):
                with self.subTest(consent=consent), self.assertRaisesRegex(
                        coord.TaskCommitError, "human confirmation"):
                    coord.commit_task(
                        lease, *sources,
                        expected_pair_state_id=self.pair_initial["StateId"],
                        human_confirmation=consent,
                        **kwargs,
                    )
        self.assertEqual(sorted(p.name for p in self.backup.iterdir()), before_backups)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])
        self.assertFalse((self.live / coord.TASK_STATE_NAME).exists())

    def test_taxonomy_conflict_blocks_before_any_write(self):
        sources, hashes = self.make_task_zips(
            "TaskConflict",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            cleaned_label="MissingLabel",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        with pair_writer_lock(self.live) as lease:
            with self.assertRaisesRegex(coord.TaskCommitError, "unresolved taxonomy delta conflicts"):
                coord.preview_task_commit(
                    lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
                )
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_sequential_tasks_require_current_task_state_id(self):
        s1, h1 = self.make_task_zips(
            "Task1",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kw1 = self.prepare_inputs(s1, h1, day="20261203")
        with pair_writer_lock(self.live) as lease:
            p1 = coord.preview_task_commit(
                lease, *s1, expected_pair_state_id=self.pair_initial["StateId"], **kw1
            )
            r1 = coord.commit_task(
                lease, *s1,
                expected_pair_state_id=self.pair_initial["StateId"],
                human_confirmation=confirm_commit(p1),
                **kw1,
            )
            s2, h2 = self.make_task_zips(
                "Task2",
                edges=[("B", "C", "20261204", "contains", "AI新增")],
                cleaned_label="C",
            )
            kw2 = self.prepare_inputs(s2, h2, day="20261204")
            with self.assertRaisesRegex(coord.TaskCommitError, "supply expected_task_state_id"):
                coord.preview_task_commit(
                    lease, *s2, expected_pair_state_id=r1["PairState"]["StateId"], **kw2
                )
            p2 = coord.preview_task_commit(
                lease, *s2,
                expected_pair_state_id=r1["PairState"]["StateId"],
                expected_task_state_id=r1["TaskState"]["TaskStateId"],
                **kw2,
            )
            r2 = coord.commit_task(
                lease, *s2,
                expected_pair_state_id=r1["PairState"]["StateId"],
                expected_task_state_id=r1["TaskState"]["TaskStateId"],
                human_confirmation=confirm_commit(p2),
                **kw2,
            )
            self.assertEqual(r2["Generation"], 2)
            self.assertEqual(r2["UpdatedBaselineFiles"], [TREE_NAME])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")

    def _run_crash_subprocess(self, sources, hashes, kwargs, pair_state_id, crash_point):
        code = """
import json, os, sys
from pathlib import Path
from taxonomy_review import archive_publication as pub
from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review.paired_writer_lock import pair_writer_lock

cfg = json.loads(sys.argv[1])
crash = cfg["crash"]

if crash == "after_task_prepared":
    def stop_prepare(*args, **kwargs):
        os._exit(81)
    journal.prepare_transaction = stop_prepare
elif crash == "after_first_csv":
    orig = pair_commit._replace_committed_file
    def stop_first(*args, **kwargs):
        orig(*args, **kwargs)
        os._exit(82)
    pair_commit._replace_committed_file = stop_first
elif crash == "before_archive_rename":
    def stop_pub(*args, **kwargs):
        os._exit(83)
    pub.publish_staged_directory = stop_pub
elif crash == "after_archive_rename_before_pair_resolve":
    orig_rename = pub._rename_noreplace
    def stop_after_rename(*args, **kwargs):
        orig_rename(*args, **kwargs)
        os._exit(84)
    pub._rename_noreplace = stop_after_rename
elif crash == "after_pair_resolve_before_task_finalize":
    orig_resolve = journal.resolve_transaction
    def stop_after_resolve(*args, **kwargs):
        orig_resolve(*args, **kwargs)
        os._exit(85)
    journal.resolve_transaction = stop_after_resolve

with pair_writer_lock(cfg["live"]) as lease:
    preview = coord.preview_task_commit(
        lease, *cfg["sources"],
        expected_pair_state_id=cfg["pair_state_id"],
        domain=cfg["domain"], topic=cfg["topic"], task_date=cfg["task_date"],
        expected_task_preview_id=cfg["expected_task_preview_id"],
        expected_path_preview_id=cfg["expected_path_preview_id"],
        expected_archive_hashes=cfg["expected_archive_hashes"],
        staging_root=cfg["staging_root"],
        training_scan_roots=cfg["training_scan_roots"],
        archive_root=cfg["archive_root"],
    )
    confirmation = {
        "TaskCommitPreviewId": preview["TaskCommitPreviewId"],
        "PairStateId": preview["PairStateId"],
        "TaskStateId": preview["TaskStateId"],
        "Mode": preview["Mode"],
        "BaseVersionId": preview["BaseVersionId"],
        "CandidateVersionId": preview["CandidateVersionId"],
        "MaterializationId": preview["MaterializationId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskDirectory": preview["TaskDirectory"],
        "Decision": coord.CONFIRM_COMMIT_DECISION,
    }
    coord.commit_task(
        lease, *cfg["sources"],
        expected_pair_state_id=cfg["pair_state_id"],
        domain=cfg["domain"], topic=cfg["topic"], task_date=cfg["task_date"],
        expected_task_preview_id=cfg["expected_task_preview_id"],
        expected_path_preview_id=cfg["expected_path_preview_id"],
        expected_archive_hashes=cfg["expected_archive_hashes"],
        staging_root=cfg["staging_root"],
        training_scan_roots=cfg["training_scan_roots"],
        archive_root=cfg["archive_root"],
        human_confirmation=confirmation,
    )
"""
        import json
        payload = json.dumps({
            "crash": crash_point,
            "live": str(self.live),
            "sources": [str(p) for p in sources],
            "pair_state_id": pair_state_id,
            "domain": kwargs["domain"],
            "topic": kwargs["topic"],
            "task_date": kwargs["task_date"],
            "expected_task_preview_id": kwargs["expected_task_preview_id"],
            "expected_path_preview_id": kwargs["expected_path_preview_id"],
            "expected_archive_hashes": hashes,
            "staging_root": str(self.scratch),
            "training_scan_roots": [str(self.scan), str(self.archive)],
            "archive_root": str(self.archive),
        })
        return subprocess.run(
            [sys.executable, "-c", code, payload],
            cwd=WORKDIR, capture_output=True, timeout=25,
        )

    def test_abrupt_exit_after_task_prepared_before_pair_prepare_recovers_abort(self):
        sources, hashes = self.make_task_zips(
            "Crash1",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"], "after_task_prepared")
        self.assertEqual(proc.returncode, 81, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "RECOVERY_ABORT_AND_ROLLBACK")
            self.assertEqual(info["ObservedArchiveStatus"], "ABSENT")
            self.assertTrue(info["StagingWorkDirExists"])
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
            self.assertEqual(rec["Status"], "TASK_RECOVERY_ABORTED")
            self.assertEqual(rec["RestoredBaselineFiles"], [])
            self.assertTrue(rec["StagingCleaned"])
            self.assertFalse(rec["ArchiveDeleted"])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_abrupt_exit_mid_csv_write_recovers_abort_and_fresh_retry_succeeds(self):
        sources, hashes = self.make_task_zips(
            "Crash2",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"], "after_first_csv")
        self.assertEqual(proc.returncode, 82, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "RECOVERY_ABORT_AND_ROLLBACK")
            self.assertEqual(info["ObservedArchiveStatus"], "ABSENT")
            self.assertEqual(info["PairState"]["Diagnosis"]["Status"], "RECOVERY_REQUIRED_KNOWN_FILES")
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            # Unconfirmed recovery must fail without touching anything.
            with self.assertRaisesRegex(coord.TaskCommitError, "human confirmation"):
                coord.recover_pending_task(
                    lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                    staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                    archive_root=self.archive, human_confirmation=None,
                )
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
            self.assertEqual(rec["Status"], "TASK_RECOVERY_ABORTED")
            self.assertEqual(rec["RestoredBaselineFiles"], [TREE_NAME])
            self.assertTrue(rec["StagingCleaned"])
            self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
            self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)
            self.assertEqual(list(self.scratch.iterdir()), [])
            # Fresh preview and commit after clean rollback succeeds.
            fresh = coord.preview_task_commit(
                lease, *sources,
                expected_pair_state_id=rec["PairState"]["StateId"],
                expected_task_state_id=rec["TaskState"]["TaskStateId"],
                **kwargs,
            )
            committed = coord.commit_task(
                lease, *sources,
                expected_pair_state_id=rec["PairState"]["StateId"],
                expected_task_state_id=rec["TaskState"]["TaskStateId"],
                human_confirmation=confirm_commit(fresh),
                **kwargs,
            )
            self.assertEqual(committed["Generation"], 1)
            self.assertTrue(committed["ArchivePublication"]["Published"])

    def test_abrupt_exit_after_both_csvs_before_archive_rename_recovers_abort(self):
        sources, hashes = self.make_task_zips(
            "Crash3",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"], "before_archive_rename")
        self.assertEqual(proc.returncode, 83, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "RECOVERY_ABORT_AND_ROLLBACK")
            self.assertEqual(info["PairState"]["Diagnosis"]["Status"], "CANDIDATE_COMPLETE_UNCOMMITTED")
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
            self.assertEqual(rec["Status"], "TASK_RECOVERY_ABORTED")
            self.assertEqual(rec["RestoredBaselineFiles"], [TREE_NAME, CLASS_NAME])
            self.assertEqual(rec["PairState"]["State"]["Generation"], 0)
        self.assertEqual(self.tree.read_bytes(), self.base.tree_bytes)
        self.assertEqual(self.meta.read_bytes(), self.base.class_bytes)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_abrupt_exit_after_archive_rename_recovers_finalize_without_deleting_archive(self):
        sources, hashes = self.make_task_zips(
            "Crash4",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"],
            "after_archive_rename_before_pair_resolve",
        )
        self.assertEqual(proc.returncode, 84, proc.stderr)
        task_dir = self.archive / "金融" / "主題" / "20261203"
        self.assertTrue(task_dir.is_dir())
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "RECOVERY_FINALIZE_PUBLISHED_TASK")
            self.assertEqual(info["ObservedArchiveStatus"], "PUBLISHED_VERIFIED")
            self.assertEqual(info["PairState"]["Diagnosis"]["Status"], "CANDIDATE_COMPLETE_UNCOMMITTED")
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            self.assertFalse(rec_prev["ArchiveWillBeDeleted"])
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
            self.assertEqual(rec["Status"], "TASK_RECOVERY_FINALIZED")
            self.assertEqual(rec["PairState"]["State"]["Generation"], 1)
            self.assertTrue(rec["StagingCleaned"])
            self.assertFalse(rec["ArchiveDeleted"])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")
        self.assertTrue((task_dir / "3. Crash4_清整結果" / "#T#[B]" / "clean.txt").is_file())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_abrupt_exit_after_pair_resolve_recovers_finalize(self):
        sources, hashes = self.make_task_zips(
            "Crash5",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"],
            "after_pair_resolve_before_task_finalize",
        )
        self.assertEqual(proc.returncode, 85, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "RECOVERY_FINALIZE_PUBLISHED_TASK")
            self.assertEqual(info["PairState"]["Diagnosis"]["Status"], "COMMITTED_PAIR_INTACT")
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
            self.assertEqual(rec["Status"], "TASK_RECOVERY_FINALIZED")
            self.assertEqual(rec["PairState"]["State"]["Generation"], 1)
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")

    def test_recovery_stops_on_mismatched_archive_unknown_csv_or_wrong_staging_root(self):
        sources, hashes = self.make_task_zips(
            "CrashGuard",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"], "after_first_csv")
        self.assertEqual(proc.returncode, 82, proc.stderr)

        # 1) Wrong staging_root fails closed BEFORE touching pair journal or live CSVs.
        wrong_staging = self.root / "other_scratch"
        wrong_staging.mkdir()
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            pair_before = journal.inspect_journal(lease)["StateId"]
            with self.assertRaises(pub.PublicationError):
                coord.recover_pending_task(
                    lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                    staging_root=wrong_staging,
                    training_scan_roots=[self.scan, self.archive],
                    archive_root=self.archive,
                    human_confirmation=confirm_recovery(rec_prev),
                )
            self.assertEqual(journal.inspect_journal(lease)["StateId"], pair_before)

        # 2) Unexpected mismatched directory at TaskDirectory stops automatic recovery.
        bogus = self.archive / "金融" / "主題" / "20261203"
        bogus.mkdir(parents=True)
        (bogus / "external.txt").write_bytes(b"do not touch")
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "STOP_ARCHIVE_MISMATCH")
            self.assertIsNone(info["RecommendedAction"])
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            with self.assertRaisesRegex(coord.TaskCommitError, "STOP_ARCHIVE_MISMATCH"):
                coord.preview_task_recovery(
                    lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
        self.assertEqual((bogus / "external.txt").read_bytes(), b"do not touch")

        # 3) Remove bogus dir and corrupt live CSV with unknown edit -> stops recovery.
        (bogus / "external.txt").unlink()
        bogus.rmdir()
        self.meta.write_bytes(b"unknown external edit")
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            self.assertEqual(info["Status"], "STOP_MANUAL_INTERVENTION_REQUIRED")
            self.assertIsNone(info["RecommendedAction"])

    def test_abrupt_exit_between_marker_unlink_and_rmdir_is_restartable(self):
        sources, hashes = self.make_task_zips(
            "CrashMarkerUnlink",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"],
            "after_archive_rename_before_pair_resolve",
        )
        self.assertEqual(proc.returncode, 84, proc.stderr)

        # Subprocess runs recovery, unlinks the ownership marker, and crashes
        # via os._exit BEFORE verified_work.rmdir() and final state write.
        import json
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            work_dir = Path(ts["State"]["Active"]["StagingWorkDir"])
        rec_code = """
import json, os, sys
from pathlib import Path
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review.paired_writer_lock import pair_writer_lock

cfg = json.loads(sys.argv[1])
orig_rmdir = Path.rmdir
def stop_before_rmdir(path_self):
    if path_self.name.startswith("atei-pub-stage-"):
        os._exit(86)
    return orig_rmdir(path_self)
Path.rmdir = stop_before_rmdir

with pair_writer_lock(cfg["live"]) as lease:
    prev = coord.preview_task_recovery(
        lease, cfg["task_state_id"], expected_task_transaction_id=cfg["tx_id"])
    consent = {
        "TaskRecoveryPreviewId": prev["TaskRecoveryPreviewId"],
        "TaskStateId": prev["TaskStateId"],
        "TaskTransactionId": prev["TaskTransactionId"],
        "ObservedPairStatus": prev["ObservedPairStatus"],
        "ObservedArchiveStatus": prev["ObservedArchiveStatus"],
        "Action": prev["Action"],
        "Decision": coord.CONFIRM_FINALIZE_RECOVERY_DECISION,
    }
    coord.recover_pending_task(
        lease, cfg["task_state_id"], expected_task_transaction_id=cfg["tx_id"],
        staging_root=cfg["staging_root"],
        training_scan_roots=cfg["training_scan_roots"],
        archive_root=cfg["archive_root"],
        human_confirmation=consent,
    )
"""
        rec_payload = json.dumps({
            "live": str(self.live),
            "task_state_id": ts["TaskStateId"],
            "tx_id": tx_id,
            "staging_root": str(self.scratch),
            "training_scan_roots": [str(self.scan), str(self.archive)],
            "archive_root": str(self.archive),
        })
        proc2 = subprocess.run(
            [sys.executable, "-c", rec_code, rec_payload],
            cwd=WORKDIR, capture_output=True, timeout=25,
        )
        self.assertEqual(proc2.returncode, 86, proc2.stderr)
        # Marker is gone, empty wrapper dir still exists, task state still Active.
        self.assertTrue(work_dir.is_dir())
        self.assertEqual(list(work_dir.iterdir()), [])

        # A fresh confirmed recovery must restart cleanly and finalize the task.
        with pair_writer_lock(self.live) as lease:
            info2 = coord.inspect_task_state(lease)
            self.assertEqual(info2["Status"], "RECOVERY_FINALIZE_PUBLISHED_TASK")
            ts2 = info2["TaskState"]
            prev2 = coord.preview_task_recovery(
                lease, ts2["TaskStateId"], expected_task_transaction_id=tx_id)
            rec2 = coord.recover_pending_task(
                lease, ts2["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(prev2),
            )
            self.assertEqual(rec2["Status"], "TASK_RECOVERY_FINALIZED")
            self.assertTrue(rec2["StagingCleaned"])
            self.assertFalse(rec2["ArchiveDeleted"])
            self.assertEqual(coord.inspect_task_state(lease)["Status"], "IDLE_CLEAN")
        self.assertFalse(work_dir.exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_markerless_nonempty_or_recreated_workdir_still_rejected(self):
        sources, hashes = self.make_task_zips(
            "CrashMarkerGuard",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"],
            "after_archive_rename_before_pair_resolve",
        )
        self.assertEqual(proc.returncode, 84, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            work_dir = Path(ts["State"]["Active"]["StagingWorkDir"])
            marker = work_dir / pub.STAGE_MARKER_NAME
            marker.unlink()

            # 1) Non-empty markerless directory must be rejected without deletion.
            sentinel = work_dir / "keep.txt"
            sentinel.write_bytes(b"do not delete")
            prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            with self.assertRaisesRegex(pub.PublicationError, "missing staging ownership marker"):
                coord.recover_pending_task(
                    lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                    staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                    archive_root=self.archive, human_confirmation=confirm_recovery(prev),
                )
            self.assertEqual(sentinel.read_bytes(), b"do not delete")
            sentinel.unlink()

            # 2) Recreated empty directory with a different inode must be rejected.
            orig_ino = work_dir.lstat().st_ino
            work_dir.rmdir()
            # Hold a temp file in scratch so filesystem allocates a distinct inode.
            holder = self.scratch / "inode-holder.tmp"
            holder.write_bytes(b"x")
            work_dir.mkdir()
            if work_dir.lstat().st_ino != orig_ino:
                with self.assertRaisesRegex(coord.TaskCommitError, "identity changed"):
                    coord.recover_pending_task(
                        lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                        staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                        archive_root=self.archive, human_confirmation=confirm_recovery(prev),
                    )
                self.assertTrue(work_dir.is_dir())
            holder.unlink()

    def test_commit_and_archive_only_auto_sync_initialized_retention_ledger(self):
        from taxonomy_review import paired_backup_retention as retention
        from taxonomy_review import transaction_diagnostics as diag

        with pair_writer_lock(self.live) as lease:
            retention.initialize_retention_policy(
                lease, expected_pair_state_id=self.pair_initial["StateId"], retain=2
            )

        # 1) TAXONOMY_AND_ARCHIVE (Gen 0 -> Gen 1) auto-syncs retention ledger.
        s1, h1 = self.make_task_zips(
            "Sync1",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明B", NOTE)],
            cleaned_label="B",
        )
        kw1 = self.prepare_inputs(s1, h1, day="20261201")
        with pair_writer_lock(self.live) as lease:
            p1 = coord.preview_task_commit(
                lease, *s1, expected_pair_state_id=self.pair_initial["StateId"], **kw1
            )
            r1 = coord.commit_task(
                lease, *s1, expected_pair_state_id=self.pair_initial["StateId"],
                human_confirmation=confirm_commit(p1), **kw1
            )
        self.assertTrue(r1["RetentionSync"]["Initialized"])
        self.assertTrue(r1["RetentionSync"]["Synchronized"])
        self.assertIsNone(r1["RetentionSync"]["Error"])
        rev_after_g1 = r1["RetentionSync"]["RetentionState"]["State"]["Revision"]
        d1 = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan, self.archive], archive_root=self.archive,
        )
        self.assertEqual(d1["OverallStatus"], "HEALTHY_IDLE")

        # 2) ARCHIVE_ONLY keeps generation and retention revision unchanged.
        s2, h2 = self.make_task_zips("SyncArchiveOnly", edges=[], new_meta=[], cleaned_label="B")
        kw2 = self.prepare_inputs(s2, h2, day="20261202")
        with pair_writer_lock(self.live) as lease:
            p2 = coord.preview_task_commit(
                lease, *s2,
                expected_pair_state_id=r1["PairState"]["StateId"],
                expected_task_state_id=r1["TaskState"]["TaskStateId"],
                **kw2,
            )
            r2 = coord.commit_task(
                lease, *s2,
                expected_pair_state_id=r1["PairState"]["StateId"],
                expected_task_state_id=r1["TaskState"]["TaskStateId"],
                human_confirmation=confirm_commit(p2),
                **kw2,
            )
        self.assertTrue(r2["RetentionSync"]["Synchronized"])
        self.assertEqual(r2["RetentionSync"]["RetentionState"]["State"]["Revision"], rev_after_g1)

        # 3) Second TAXONOMY_AND_ARCHIVE (Gen 1 -> Gen 2) brings 3 versions with retain=2.
        s3, h3 = self.make_task_zips(
            "Sync3",
            edges=[("B", "C", "20261203", "contains", "AI新增")],
            new_meta=[("C", "丙", "說明C", NOTE)],
            cleaned_label="C",
        )
        kw3 = self.prepare_inputs(s3, h3, day="20261203")
        with pair_writer_lock(self.live) as lease:
            p3 = coord.preview_task_commit(
                lease, *s3,
                expected_pair_state_id=r2["PairState"]["StateId"],
                expected_task_state_id=r2["TaskState"]["TaskStateId"],
                **kw3,
            )
            r3 = coord.commit_task(
                lease, *s3,
                expected_pair_state_id=r2["PairState"]["StateId"],
                expected_task_state_id=r2["TaskState"]["TaskStateId"],
                human_confirmation=confirm_commit(p3),
                **kw3,
            )
        self.assertTrue(r3["RetentionSync"]["Synchronized"])
        d3 = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan, self.archive], archive_root=self.archive,
        )
        self.assertEqual(d3["OverallStatus"], "HEALTHY_PRUNE_ADVISORY")
        self.assertEqual(d3["PruneAdvisory"]["VersionsToPrune"], [self.base.version_id])

    def test_finalize_recovery_auto_syncs_initialized_retention_ledger(self):
        from taxonomy_review import paired_backup_retention as retention
        from taxonomy_review import transaction_diagnostics as diag

        with pair_writer_lock(self.live) as lease:
            retention.initialize_retention_policy(
                lease, expected_pair_state_id=self.pair_initial["StateId"], retain=2
            )
        sources, hashes = self.make_task_zips(
            "CrashSync",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        proc = self._run_crash_subprocess(
            sources, hashes, kwargs, self.pair_initial["StateId"],
            "after_archive_rename_before_pair_resolve",
        )
        self.assertEqual(proc.returncode, 84, proc.stderr)
        with pair_writer_lock(self.live) as lease:
            info = coord.inspect_task_state(lease)
            ts = info["TaskState"]
            tx_id = ts["State"]["Active"]["TaskTransactionId"]
            rec_prev = coord.preview_task_recovery(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id)
            rec = coord.recover_pending_task(
                lease, ts["TaskStateId"], expected_task_transaction_id=tx_id,
                staging_root=self.scratch, training_scan_roots=[self.scan, self.archive],
                archive_root=self.archive, human_confirmation=confirm_recovery(rec_prev),
            )
        self.assertEqual(rec["Status"], "TASK_RECOVERY_FINALIZED")
        self.assertTrue(rec["RetentionSync"]["Initialized"])
        self.assertTrue(rec["RetentionSync"]["Synchronized"])
        d = diag.diagnose_baseline_state(
            self.live, training_scan_roots=[self.scan, self.archive], archive_root=self.archive,
        )
        self.assertEqual(d["OverallStatus"], "HEALTHY_IDLE")

    def test_corrupt_retention_ledger_does_not_fail_committed_task_and_surfaces_error(self):
        from taxonomy_review import paired_backup_retention as retention
        from taxonomy_review import transaction_diagnostics as diag

        with pair_writer_lock(self.live) as lease:
            retention.initialize_retention_policy(
                lease, expected_pair_state_id=self.pair_initial["StateId"], retain=2
            )
        (self.live / retention.RETENTION_STATE_NAME).write_bytes(b"{corrupt-retention")
        sources, hashes = self.make_task_zips(
            "CorruptRet",
            edges=[("A", "B", "20261203", "contains", "AI新增")],
            new_meta=[("B", "乙", "說明", NOTE)],
            cleaned_label="B",
        )
        kwargs = self.prepare_inputs(sources, hashes)
        with pair_writer_lock(self.live) as lease:
            prev = coord.preview_task_commit(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"], **kwargs
            )
            res = coord.commit_task(
                lease, *sources, expected_pair_state_id=self.pair_initial["StateId"],
                human_confirmation=confirm_commit(prev), **kwargs
            )
        self.assertEqual(res["Status"], "TASK_COMMIT_COMPLETE")
        self.assertEqual(res["Generation"], 1)
        self.assertTrue(res["RetentionSync"]["Initialized"])
        self.assertTrue(res["RetentionSync"]["Attempted"])
        self.assertFalse(res["RetentionSync"]["Synchronized"])
        self.assertIn("RetentionError", res["RetentionSync"]["Error"])
        d = diag.diagnose_baseline_state(self.live)
        self.assertEqual(d["OverallStatus"], "INTEGRITY_STOP")

