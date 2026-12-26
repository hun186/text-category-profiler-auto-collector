import csv
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from taxonomy_review import archive_staging as staging
from taxonomy_review import gui_execution_service as exec_svc
from taxonomy_review import kpi_report
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import task_commit_coordinator as coord
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME, make_pair_version
from taxonomy_review.paired_writer_lock import pair_writer_lock

NOTE = "AI新增｜日期=2026-12-04｜來源=類別結構分析｜理由=正式執行測試｜狀態=待人工審核"


def _csv_bytes(header, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _write_zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)


class GuiExecutionServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = self.root / "baseline"
        self.archive = self.root / "archive"
        self.zips = self.root / "zips"
        self.runtime = self.root / "ATEI_Runtime"
        for d in (self.live, self.archive, self.zips):
            d.mkdir()
        self.base = make_pair_version(
            _csv_bytes(TREE_HEADERS, [("Root", "Energy", "20260101", "contains", "seed")]),
            _csv_bytes(HEADERS, [
                ("Root", "根", "根節點", "seed"),
                ("Energy", "能源", "能源領域", "seed"),
            ]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def _make_task_zips(self, prefix, *, edges, new_meta=None, cleaned_label="Grid"):
        s1 = self.zips / f"1. {prefix}_分類擴增成果.zip"
        s2 = self.zips / f"2. {prefix}_爬文結果.zip"
        s3 = self.zips / f"3. {prefix}_清整結果.zip"
        stage1_files = {
            INPUT_NAMES["edges"]: _csv_bytes(TREE_HEADERS, edges),
            "report.md": b"# stage 1 report",
            f"文本元素據連結檔案/#T#[{cleaned_label}]/link.txt": b"https://example.com",
        }
        if new_meta is not None:
            stage1_files[INPUT_NAMES["new_metadata"]] = _csv_bytes(HEADERS, new_meta)
        _write_zip(s1, stage1_files)
        _write_zip(s2, {f"#T#[{cleaned_label}]/raw.txt": b"raw text"})
        _write_zip(s3, {
            f"#T#[{cleaned_label}]/clean1.txt": "清整正文一".encode("utf-8"),
            f"#T#[{cleaned_label}]/clean2.txt": "清整正文二".encode("utf-8"),
            "文本清校處理紀錄.csv": b"legacy log",
        })
        return s1, s2, s3

    def test_runtime_root_isolation_rejects_overlap_with_archive_baseline_and_repo(self):
        for forbidden in (self.archive, self.archive / "sub", self.live, staging.REPO_ROOT, staging.REPO_ROOT / "tmp"):
            with self.assertRaises(exec_svc.GuiExecutionError):
                exec_svc.validate_runtime_root_isolated(
                    forbidden,
                    archive_root=self.archive,
                    baseline_dir=self.live,
                )

    def test_uninitialized_preflight_is_readonly_and_confirmed_init_and_full_commit_succeed(self):
        s1, s2, s3 = self._make_task_zips(
            "Task1",
            edges=[("Energy", "Grid", "20261204", "contains", NOTE)],
            new_meta=[("Grid", "電網韌性", "電網擴建與韌性", NOTE)],
            cleaned_label="Grid",
        )
        orig_tree = (self.live / TREE_NAME).read_bytes()
        orig_class = (self.live / CLASS_NAME).read_bytes()

        # Step 1: Uninitialized baseline preflight returns INITIALIZATION_REQUIRED with ZERO writes.
        preflight = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="電網韌性", task_date="20261204",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )
        self.assertEqual(preflight["Status"], "INITIALIZATION_REQUIRED")
        self.assertFalse(self.runtime.exists())
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), sorted([TREE_NAME, CLASS_NAME]))

        # Step 2: Unconfirmed initialization fails closed with zero writes.
        with self.assertRaises(exec_svc.GuiExecutionError):
            exec_svc.initialize_baseline_runtime(
                self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=False
            )
        self.assertFalse(self.runtime.exists())

        # Step 3: Confirmed initialization backs up original pair without modifying CSV bytes.
        init_res = exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        self.assertEqual(init_res["Status"], "BASELINE_INITIALIZED")
        self.assertFalse(init_res["CsvFilesModified"])
        self.assertEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual((self.live / CLASS_NAME).read_bytes(), orig_class)

        # Step 4: Preflight now returns READY_FOR_CONFIRMATION, still zero CSV/archive writes!
        plan = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="電網韌性", task_date="20261204",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )
        self.assertEqual(plan["Status"], "READY_FOR_CONFIRMATION")
        self.assertEqual(plan["TaskCommitPreview"]["Mode"], "TAXONOMY_AND_ARCHIVE")
        self.assertIn("正式執行入庫", plan["ConfirmationText"])
        self.assertIn(TREE_NAME, plan["ConfirmationText"])
        self.assertIn(CLASS_NAME, plan["ConfirmationText"])
        self.assertEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual(list(self.archive.iterdir()), [])

        # Unconfirmed execute fails closed with zero writes.
        with self.assertRaises(exec_svc.GuiExecutionError):
            exec_svc.execute_gui_commit_plan(plan, confirmed=False)
        self.assertEqual(list(self.archive.iterdir()), [])

        # Step 5: Confirmed execute updates both CSVs, publishes 3-stage archive, and syncs KPI ledger!
        committed = exec_svc.execute_gui_commit_plan(plan, confirmed=True)
        self.assertEqual(committed["Status"], "COMMITTED")
        self.assertEqual(committed["CommitResult"]["Mode"], "TAXONOMY_AND_ARCHIVE")
        self.assertTrue(committed["CommitResult"]["RetentionSync"]["Synchronized"])
        self.assertEqual(committed["KpiLedgerSync"]["Status"], "KPI_LEDGER_APPENDED")
        self.assertIn("雙表世代 (Generation)：1", committed["SummaryText"])
        self.assertIn("備份保留帳本同步：已同步", committed["SummaryText"])

        # Verify both baseline CSVs updated additively.
        self.assertIn("Grid", (self.live / TREE_NAME).read_text(encoding="utf-8-sig"))
        self.assertIn("電網韌性", (self.live / CLASS_NAME).read_text(encoding="utf-8-sig"))

        # Verify published archive obeys three-stage policy (no Stage 1 links, Stage 2 ZIP kept, Stage 3 TXT extracted).
        task_dir = Path(committed["CommitResult"]["ArchivePublication"]["TaskDirectory"])
        self.assertTrue(task_dir.is_dir())
        self.assertFalse(any("文本元素據連結檔案" in p.parts for p in task_dir.rglob("*")))
        self.assertTrue(any(p.name.startswith("2.") and p.suffix == ".zip" for p in task_dir.iterdir()))
        stage3_txts = [p for p in task_dir.rglob("*.txt") if "#T#[Grid]" in p.parts]
        self.assertEqual(len(stage3_txts), 2)

        # Verify KPI report merges durable ledger + archive scan without double counting!
        ledger_file = Path(committed["KpiLedgerSync"]["LedgerPath"])
        kpi = kpi_report.build_kpi_report(
            self.archive,
            base_tree=self.live / TREE_NAME,
            base_class=self.live / CLASS_NAME,
            ledger_path=ledger_file,
        )
        self.assertEqual(kpi["Totals"]["TotalTasks"], 1)
        self.assertEqual(kpi["Totals"]["TotalCleanedArticles"], 2)
        self.assertEqual(kpi["Tasks"][0]["Source"], "LEDGER+ARCHIVE")

        # Step 6: Second task with identical edge commits cleanly in ARCHIVE_ONLY mode (zero CSV writes).
        tree_after_t1 = (self.live / TREE_NAME).read_bytes()
        class_after_t1 = (self.live / CLASS_NAME).read_bytes()
        s1b, s2b, s3b = self._make_task_zips(
            "Task2",
            edges=[("Energy", "Grid", "20261204", "contains", NOTE)],
            new_meta=[("Grid", "電網韌性", "電網擴建與韌性", NOTE)],
            cleaned_label="Grid",
        )
        plan2 = exec_svc.prepare_gui_commit_plan(
            s1b, s2b, s3b,
            domain="能源安全", topic="電網韌性補強", task_date="20261205",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )
        self.assertEqual(plan2["TaskCommitPreview"]["Mode"], "ARCHIVE_ONLY")
        self.assertIn("（無，零改寫）", plan2["ConfirmationText"])
        committed2 = exec_svc.execute_gui_commit_plan(plan2, confirmed=True)
        self.assertEqual(committed2["CommitResult"]["Mode"], "ARCHIVE_ONLY")
        self.assertEqual((self.live / TREE_NAME).read_bytes(), tree_after_t1)
        self.assertEqual((self.live / CLASS_NAME).read_bytes(), class_after_t1)

    def test_tampered_zip_between_preflight_and_execute_fails_closed(self):
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        s1, s2, s3 = self._make_task_zips(
            "Tamper",
            edges=[("Energy", "Solar", "20261204", "contains", NOTE)],
            new_meta=[("Solar", "太陽能", "太陽能發電", NOTE)],
            cleaned_label="Solar",
        )
        plan = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="太陽能", task_date="20261204",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )
        # Mutate stage3 ZIP after preflight!
        _write_zip(s3, {"#T#[Solar]/clean1.txt": b"mutated after preview"})
        with self.assertRaises(ValueError):
            exec_svc.execute_gui_commit_plan(plan, confirmed=True)
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_taxonomy_conflict_fails_closed_before_any_write(self):
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        orig_tree = (self.live / TREE_NAME).read_bytes()
        orig_class = (self.live / CLASS_NAME).read_bytes()
        # Contains cycle (Energy -> Root while Root -> Energy already exists) must fail closed!
        s1, s2, s3 = self._make_task_zips(
            "Conflict",
            edges=[("Energy", "Root", "20261204", "contains", NOTE)],
            new_meta=None,
            cleaned_label="Energy",
        )
        with self.assertRaises(ValueError):
            exec_svc.prepare_gui_commit_plan(
                s1, s2, s3,
                domain="能源安全", topic="循環衝突測試", task_date="20261204",
                runtime_root=self.runtime,
                archive_root=self.archive,
                baseline_dir=self.live,
            )
        self.assertEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual((self.live / CLASS_NAME).read_bytes(), orig_class)
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_guided_recovery_blocks_new_commit_and_recovers_interrupted_transaction(self):
        from unittest import mock

        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        orig_tree = (self.live / TREE_NAME).read_bytes()
        orig_class = (self.live / CLASS_NAME).read_bytes()
        s1, s2, s3 = self._make_task_zips(
            "Crash",
            edges=[("Energy", "Wind", "20261204", "contains", NOTE)],
            new_meta=[("Wind", "風電", "離岸風電", NOTE)],
            cleaned_label="Wind",
        )
        plan = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="離岸風電", task_date="20261204",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )

        class _SimulatedCrash(RuntimeError):
            pass

        # Simulate crash right after PAIR_WRITTEN and before atomic archive publish!
        with mock.patch.object(
            coord.pub, "publish_staged_directory", side_effect=_SimulatedCrash("simulated crash")
        ):
            with self.assertRaises(_SimulatedCrash):
                exec_svc.execute_gui_commit_plan(plan, confirmed=True)

        # Live CSVs were written before crash, archive was NOT published.
        self.assertNotEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual(list(self.archive.iterdir()), [])

        # New commit preflight must return RECOVERY_REQUIRED (blocking new commits!).
        blocked = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="離岸風電", task_date="20261204",
            runtime_root=self.runtime,
            archive_root=self.archive,
            baseline_dir=self.live,
        )
        self.assertEqual(blocked["Status"], "RECOVERY_REQUIRED")

        # Wrong runtime root is rejected cleanly during recovery preview.
        other_runtime = self.root / "OtherRuntime"
        other_runtime.mkdir()
        with self.assertRaises(exec_svc.GuiExecutionError):
            exec_svc.prepare_gui_recovery_plan(
                runtime_root=other_runtime, archive_root=self.archive, baseline_dir=self.live
            )

        # Correct runtime root previews ABORT_AND_ROLLBACK and confirmed recovery restores original CSVs & HEALTHY_IDLE.
        rec_plan = exec_svc.prepare_gui_recovery_plan(
            runtime_root=self.runtime, archive_root=self.archive, baseline_dir=self.live
        )
        self.assertEqual(rec_plan["RecoveryPreview"]["Action"], "ABORT_AND_ROLLBACK")
        rec_res = exec_svc.execute_gui_recovery_plan(rec_plan, confirmed=True)
        self.assertEqual(rec_res["Status"], "RECOVERED")
        self.assertEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual((self.live / CLASS_NAME).read_bytes(), orig_class)
        health = exec_svc.diagnose_for_gui(baseline_dir=self.live, archive_root=self.archive)
        self.assertEqual(health["OverallStatus"], "HEALTHY_IDLE")

    def test_format_diagnostics_text_handles_null_sections_and_shows_bound_backup_root(self):
        # Uninitialized baseline returns None for PairJournal / TaskCoordinator / BackupRetention.
        uninit = exec_svc.diagnose_for_gui(baseline_dir=self.live, archive_root=self.archive)
        self.assertIsNone(uninit["PairJournal"])
        self.assertIsNone(uninit["TaskCoordinator"])
        self.assertIsNone(uninit["BackupRetention"])
        text = exec_svc.format_diagnostics_text(uninit)
        self.assertIn("UNINITIALIZED_READ_ONLY_BASELINE", text)
        self.assertIn("尚未初始化", text)
        self.assertEqual(sorted(p.name for p in self.live.iterdir()), sorted([TREE_NAME, CLASS_NAME]))

        # After initialization, bound backup root and synchronized retention summary must appear.
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        healthy = exec_svc.diagnose_for_gui(baseline_dir=self.live, archive_root=self.archive)
        healthy_text = exec_svc.format_diagnostics_text(healthy)
        self.assertIn(str((self.runtime / "backups").resolve()), healthy_text)
        self.assertIn("已同步", healthy_text)

    def test_switched_runtime_root_with_staging_dir_is_rejected_before_confirmation(self):
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        switched_runtime = self.root / "SwitchedRuntime"
        for sub in ("backups", "staging", "kpi_ledger"):
            (switched_runtime / sub).mkdir(parents=True)
        s1, s2, s3 = self._make_task_zips(
            "Switched",
            edges=[("Energy", "Hydro", "20261204", "contains", NOTE)],
            new_meta=[("Hydro", "水力", "水力發電", NOTE)],
            cleaned_label="Hydro",
        )
        with self.assertRaises(exec_svc.GuiExecutionError) as ctx:
            exec_svc.prepare_gui_commit_plan(
                s1, s2, s3,
                domain="能源安全", topic="水力", task_date="20261204",
                runtime_root=switched_runtime,
                archive_root=self.archive,
                baseline_dir=self.live,
            )
        self.assertIn("已綁定的備份目錄不一致", str(ctx.exception))
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_old_node_supplements_distinguished_in_confirmation_and_committed_additively(self):
        # Add an existing TopicTree node "LegacyNode" that is NOT yet in ClassTable!
        base_tree = _csv_bytes(TREE_HEADERS, [
            ("Root", "Energy", "20260101", "contains", "seed"),
            ("Energy", "LegacyNode", "20260101", "contains", "seed"),
        ])
        (self.live / TREE_NAME).write_bytes(base_tree)
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        s1 = self.zips / "1. OldNode_分類擴增成果.zip"
        s2 = self.zips / "2. OldNode_爬文結果.zip"
        s3 = self.zips / "3. OldNode_清整結果.zip"
        _write_zip(s1, {
            INPUT_NAMES["edges"]: _csv_bytes(TREE_HEADERS, [("Energy", "Grid", "20261204", "contains", NOTE)]),
            INPUT_NAMES["new_metadata"]: _csv_bytes(HEADERS, [("Grid", "電網韌性", "電網擴建", NOTE)]),
            INPUT_NAMES["old_node_metadata"]: _csv_bytes(
                HEADERS, [("LegacyNode", "舊節點補寫", "既有節點缺少的說明", NOTE)]
            ),
            "report.md": b"# stage 1",
        })
        _write_zip(s2, {"#T#[Grid]/raw.txt": b"raw"})
        _write_zip(s3, {
            "#T#[Grid]/clean1.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"log",
        })

        plan = exec_svc.prepare_gui_commit_plan(
            s1, s2, s3,
            domain="能源安全", topic="既有節點補寫測試", task_date="20261204",
            runtime_root=self.runtime, archive_root=self.archive, baseline_dir=self.live,
        )
        self.assertEqual(plan["Status"], "READY_FOR_CONFIRMATION")
        self.assertIn("新節點 1 筆 ＋ 既有節點補充 1 筆", plan["ConfirmationText"])
        self.assertIn("ClassTable_既有節點補充建議.csv", plan["ConfirmationText"])
        self.assertIn("LegacyNode", plan["ConfirmationText"])

        sugg_text = exec_svc.format_classtable_suggestions_text(plan["TaskReviewReport"])
        self.assertIn("舊節點補寫", sugg_text)
        self.assertEqual(exec_svc.suggestions_tab_title(plan["TaskReviewReport"]), "ClassTable 建議與修訂 (補充 1)")

        committed = exec_svc.execute_gui_commit_plan(plan, confirmed=True)
        self.assertEqual(committed["Status"], "COMMITTED")
        self.assertIn("新節點 1 筆／既有節點補充 1 筆", committed["SummaryText"])
        self.assertIn("舊節點補寫", (self.live / CLASS_NAME).read_text(encoding="utf-8-sig"))

    def test_revision_suggestions_block_formal_commit_with_zero_writes_and_rich_12col_details(self):
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        orig_tree = (self.live / TREE_NAME).read_bytes()
        orig_class = (self.live / CLASS_NAME).read_bytes()
        rev_headers = (
            "檔案定位", "ClassLabel", "修改欄位", "原CT", "建議新CT",
            "原Explanation", "建議新Explanation", "原Notes", "建議Notes",
            "修訂原因", "實際來源或例證", "審核狀態",
        )
        rev_rows = [
            (
                "review-only（差異審核檔，非正式四欄ClassTable）",
                "Climate And Resource Security",
                "Explanation",
                "氣候與資源安全",
                "氣候與資源安全",
                "與「Climate and Resource Security」僅英文大小寫不同；請確認是否應在TopicTree整併。",
                "",
                "AI新增｜來源=TopicTree.csv",
                "AI補充｜日期=2026-12-03｜理由=過時整併提醒已不適用",
                "小寫變體已完全不存在，保留將誤導審核者",
                "2-1.TopicTree_old.csv全域精確與不分大小寫比對",
                "待人工審核",
            ),
        ]
        # Add 9 more rows to reach HIGH_VOLUME_SUGGESTION_THRESHOLD (10) and verify anomaly alert!
        for i in range(2, 11):
            rev_rows.append((
                "review-only", f"Node{i}", "Explanation", f"類別{i}", f"類別{i}",
                f"舊說明{i}", f"新說明{i}", "舊備註", "新備註", f"原因{i}", "來源比對", "待人工審核",
            ))
        s1 = self.zips / "1. Rev_分類擴增成果.zip"
        s2 = self.zips / "2. Rev_爬文結果.zip"
        s3 = self.zips / "3. Rev_清整結果.zip"
        _write_zip(s1, {
            INPUT_NAMES["edges"]: _csv_bytes(TREE_HEADERS, [("Energy", "Grid", "20261204", "contains", NOTE)]),
            INPUT_NAMES["new_metadata"]: _csv_bytes(HEADERS, [("Grid", "電網韌性", "電網擴建", NOTE)]),
            INPUT_NAMES["revisions"]: _csv_bytes(rev_headers, rev_rows),
            "report.md": b"# stage 1",
        })
        _write_zip(s2, {"#T#[Grid]/raw.txt": b"raw"})
        _write_zip(s3, {
            "#T#[Grid]/clean1.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"log",
        })

        with self.assertRaises(exec_svc.GuiCommitBlockedByRevisionsError) as ctx:
            exec_svc.prepare_gui_commit_plan(
                s1, s2, s3,
                domain="能源安全", topic="修訂阻擋測試", task_date="20261204",
                runtime_root=self.runtime, archive_root=self.archive, baseline_dir=self.live,
            )
        exc = ctx.exception
        self.assertEqual(exc.revision_count, 10)
        self.assertIn("異常大量提醒", str(exc))
        self.assertEqual((self.live / TREE_NAME).read_bytes(), orig_tree)
        self.assertEqual((self.live / CLASS_NAME).read_bytes(), orig_class)
        self.assertEqual(list(self.archive.iterdir()), [])

        details = exec_svc.format_classtable_suggestions_text(exc.report)
        self.assertIn("Climate And Resource Security", details)
        self.assertIn("（留空／建議清除或改寫）", details)
        self.assertIn("CT（維持不變）：氣候與資源安全", details)
        self.assertIn("異常大量提醒", details)
        self.assertEqual(exec_svc.suggestions_tab_title(exc.report), "ClassTable 建議與修訂 (⚠修訂 10)")

    def test_identical_replay_without_old_node_file_is_not_misattributed(self):
        report = {
            "TaxonomyDelta": {
                "InputSha256": {"edges": "e", "new_metadata": "nm"},
                "NewGraphNodes": [],
                "ProposedMetadataAdditions": {},
                "IdenticalExistingMetadata": {
                    "Grid": {"CT": "電網", "Explanation": "說明", "Notes": NOTE},
                },
                "Conflicts": [],
            },
        }
        sugg = exec_svc.classify_classtable_suggestions(report)
        self.assertEqual(len(sugg["IdenticalExisting"]), 1)
        text = exec_svc.format_classtable_suggestions_text(report)
        self.assertIn("- ClassTable_既有節點補充建議.csv：未附檔（預計補入 0 筆）", text)
        self.assertIn("既有基準完全一致（無異動重播，可來自新增條目或既有節點補充）：1 筆", text)
        self.assertNotIn("另有 1 筆既有節點條目", text)

    def test_blank_12col_classlabel_custom_columns_and_metadata_conflicts_formatting(self):
        cols = ("檔案定位", "ClassLabel", "修改欄位", "修訂原因", "自訂欄")
        rows = [
            ("review-only（差異審核檔）", "", "Explanation", "空白類別測試", "額外值"),
            ("review-only（差異審核檔）", "   ", "CT", None, None),
        ]
        old_sup = {
            f"Old{i:02d}": {"CT": f"舊類別{i}", "Explanation": f"補充說明{i}", "Notes": NOTE}
            for i in range(1, 12)
        }
        report = {
            "TaxonomyDelta": {
                "InputSha256": {"old_node_metadata": "o", "revisions": "r"},
                "NewGraphNodes": [],
                "ProposedMetadataAdditions": old_sup,
                "IdenticalExistingMetadata": {},
                "ExplicitRevisionReviewOnly": {"Columns": cols, "Rows": rows},
                "Conflicts": [
                    {"Kind": "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED", "Count": 2},
                    {"Kind": "EXISTING_METADATA_DIFFERS_OR_ORPHAN", "Label": "Energy"},
                ],
            },
        }
        self.assertEqual(
            exec_svc.suggestions_tab_title(report),
            "ClassTable 建議與修訂 (⚠修訂 2／補充 11)",
        )
        # Blank/whitespace ClassLabel must NOT fall back to 檔案定位 ("review-only...")
        line1 = exec_svc.format_revision_summary_line(1, cols, rows[0])
        line2 = exec_svc.format_revision_summary_line(2, cols, rows[1])
        self.assertIn("（未標示 ClassLabel）", line1)
        self.assertNotIn("review-only", line1)
        self.assertIn("（未標示 ClassLabel）", line2)

        text = exec_svc.format_classtable_suggestions_text(report)
        self.assertIn("異常大量提醒：既有節點補充建議高達 11 筆", text)
        self.assertIn("自訂欄：額外值", text)
        self.assertIn("四、ClassTable 中繼資料衝突項目（共 1 項）", text)
        self.assertIn("EXISTING_METADATA_DIFFERS_OR_ORPHAN", text)

    def test_revisions_with_cooccurring_cycle_and_existing_dest_surfaces_all_warnings(self):
        exec_svc.initialize_baseline_runtime(
            self.runtime, baseline_dir=self.live, archive_root=self.archive, confirmed=True
        )
        # Pre-create destination directory so DESTINATION_REVIEW_REQUIRED triggers too.
        existing_dest = self.archive / "能源安全" / "複合衝突" / "20261204"
        existing_dest.mkdir(parents=True)
        s1 = self.zips / "1. Multi_分類擴增成果.zip"
        s2 = self.zips / "2. Multi_爬文結果.zip"
        s3 = self.zips / "3. Multi_清整結果.zip"
        _write_zip(s1, {
            INPUT_NAMES["edges"]: _csv_bytes(TREE_HEADERS, [("Energy", "Root", "20261204", "contains", NOTE)]),
            INPUT_NAMES["revisions"]: _csv_bytes(("ClassLabel", "修訂原因"), [("Energy", "測試修訂")]),
            "report.md": b"# stage 1",
        })
        _write_zip(s2, {"#T#[Energy]/raw.txt": b"raw"})
        _write_zip(s3, {
            "#T#[Energy]/clean1.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"log",
        })
        with self.assertRaises(exec_svc.GuiCommitBlockedByRevisionsError) as ctx:
            exec_svc.prepare_gui_commit_plan(
                s1, s2, s3,
                domain="能源安全", topic="複合衝突", task_date="20261204",
                runtime_root=self.runtime, archive_root=self.archive, baseline_dir=self.live,
            )
        msg = str(ctx.exception)
        self.assertIn("其他分類／中繼資料衝突", msg)
        self.assertIn("歸檔目的路徑亦有異常", msg)


if __name__ == "__main__":
    unittest.main()
