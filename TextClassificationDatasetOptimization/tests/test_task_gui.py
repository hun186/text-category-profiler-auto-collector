import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import patch
from taxonomy_review import task_gui


class GuiAdapterTests(unittest.TestCase):
    def test_select_three_paths_with_unicode_and_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / f"階段 {n}.ZIP" for n in range(3)]
            for path in paths:
                path.touch()
            self.assertEqual(task_gui.selected_paths(list(map(str, paths))),
                             tuple(p.resolve() for p in paths))
            for values in (["", "", ""], [str(paths[0])]*3, [str(paths[0])]):
                with self.assertRaises(ValueError):
                    task_gui.selected_paths(values)

    def test_worker_delegates_to_existing_read_only_engine(self):
        q = Queue()
        inputs = tuple(Path(f"{i}.zip") for i in range(3))
        with patch.object(task_gui, "preview_task", return_value={"Approved": False}) as engine:
            task_gui.run_preview(inputs, q)
        engine.assert_called_once_with(*inputs)
        self.assertEqual(q.get_nowait(), ("result", {"Approved": False}))

    def test_adae_preview_binds_exact_archive_hashes(self):
        report = {"Archive": {"PayloadIntegrityVerified": True,
                  "ArchiveVerification": {"Stage1": {"ArchiveSha256": "a"},
                                          "Stage2": {"ArchiveSha256": "b"}}}}
        receipt = {"Status": "BYTE_HASHES_MATCH", "Stage1ArchiveSha256": "a",
                   "Stage2ArchiveSha256": "b", "ReportedUniqueUrls": 10,
                   "ReportedReusedUrls": 7, "ReportedCrawlerUrls": 2,
                   "ReportedNotFetchedUrls": 1, "OutputBodyFiles": 12}
        with patch.object(task_gui, "audit_stage2", return_value=receipt) as audit:
            task_gui.attach_adae_preview(report, ("a.zip", "b.zip", "c.zip"))
        audit.assert_called_once_with("a.zip", "b.zip")
        self.assertTrue(report["ADAEProvenancePreview"]["AdvisoryOnly"])
        self.assertFalse(report["ADAEProvenancePreview"]["Approved"])
        result = task_gui.adae_preview_text(report)
        self.assertIn("70.0%", result)
        self.assertIn("20.0%", result)
        self.assertIn("12", result)
        self.assertIn("非 HTTP 請求次數", result)

    def test_adae_changed_archive_never_displays_rates(self):
        report = {"Archive": {"PayloadIntegrityVerified": True,
                  "ArchiveVerification": {"Stage1": {"ArchiveSha256": "a"},
                                          "Stage2": {"ArchiveSha256": "b"}}}}
        with patch.object(task_gui, "audit_stage2", return_value={
            "Status": "BYTE_HASHES_MATCH", "Stage1ArchiveSha256": "changed",
            "Stage2ArchiveSha256": "b"
        }):
            task_gui.attach_adae_preview(report, ("a", "b", "c"))
        self.assertEqual(report["ADAEProvenancePreview"]["Status"], "INPUT_CHANGED_REVIEW_REQUIRED")
        self.assertNotIn("正文重用率：", task_gui.adae_preview_text(report))

    def test_adae_legacy_and_audit_failure_are_not_pass(self):
        report = {"Archive": {"PayloadIntegrityVerified": True,
                  "ArchiveVerification": {"Stage1": {"ArchiveSha256": "a"},
                                          "Stage2": {"ArchiveSha256": "b"}}}}
        with patch.object(task_gui, "audit_stage2", return_value={
            "Status": "UNAVAILABLE", "Stage1ArchiveSha256": "a",
            "Stage2ArchiveSha256": "b", "Reason": "LEGACY_NO_ADAE_FIELDS"
        }):
            task_gui.attach_adae_preview(report, ("a", "b", "c"))
        self.assertIn("無法核對", task_gui.adae_preview_text(report))
        with patch.object(task_gui, "audit_stage2", side_effect=ValueError("bad report")):
            task_gui.attach_adae_preview(report, ("a", "b", "c"))
        self.assertEqual(report["ADAEProvenancePreview"]["Status"], "AUDIT_UNAVAILABLE")
        self.assertNotIn("正文重用率：", task_gui.adae_preview_text(report))

    def test_adae_empty_and_mismatch_rates_not_fabricated(self):
        value = {"ADAEProvenancePreview": {"Status": "BYTE_HASHES_MATCH",
                 "ReportedUniqueUrls": 0, "ReportedReusedUrls": 0,
                 "ReportedCrawlerUrls": 0, "ReportedNotFetchedUrls": 0, "OutputBodyFiles": 0}}
        self.assertIn("正文重用率：無資料", task_gui.adae_preview_text(value))
        value["ADAEProvenancePreview"]["Status"] = "MISMATCH_REVIEW_REQUIRED"
        self.assertNotIn("正文重用率：", task_gui.adae_preview_text(value))

    def test_worker_error_does_not_report_success(self):
        q = Queue()
        with patch.object(task_gui, "preview_task", side_effect=ValueError("bad ZIP")):
            task_gui.run_preview(("a", "b", "c"), q)
        kind, message = q.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("bad ZIP", message)

    def test_summary_explicitly_read_only_and_conflicts(self):
        report = {"Archive": {"PayloadIntegrityVerified": True,
                  "Stage1": {"ExcludeFiles": ["link"]}, "Stage2": {"MemberFiles": 2},
                  "Stage3": {"LabelledTextFiles": 1, "Labels": ["A"]}},
                  "TaxonomyDelta": {"Conflicts": [{"Kind": "MISSING_LABEL"}],
                  "ProposedEdgeAdditions": [("Root", "A", "", "contains", "")],
                  "NewGraphNodes": ["A"], "ProposedMetadataAdditions": {},
                  "IdenticalExistingEdges": [], "IdenticalExistingMetadata": {}}}
        value = task_gui.summary_text(report)
        self.assertIn("尚未入庫", value)
        self.assertIn("尚未驗證", value)
        self.assertIn("MISSING_LABEL", value)
        self.assertIn("Root", value)

    def test_set_text_keeps_widget_normal_for_selection_and_copy(self):
        events = []

        class FakeText:
            def configure(self, **kwargs):
                events.append(("configure", kwargs))

            def delete(self, start, end):
                events.append(("delete", start, end))

            def insert(self, index, value):
                events.append(("insert", index, value))

        task_gui.ReviewWindow.set_text(FakeText(), "hello")
        self.assertEqual(
            events,
            [
                ("configure", {"state": "normal"}),
                ("delete", "1.0", "end"),
                ("insert", "1.0", "hello"),
            ],
        )

    def test_show_topology_and_copy_current_tab_guards(self):
        win = object.__new__(task_gui.ReviewWindow)
        win.busy = False
        win.last_report = None
        win.root = object()

        with patch.object(task_gui, "open_topology_window") as opener:
            win.show_topology()
            opener.assert_not_called()
            win.last_report = {"TaxonomyDelta": {}}
            win.busy = True
            win.show_topology()
            opener.assert_not_called()
            win.busy = False
            win.show_topology()
            opener.assert_called_once_with(win.root, win.last_report)

        copied = []
        status_updates = []

        class FakeNotebook:
            def select(self):
                return "pane-1"

        class FakeStatus:
            def set(self, value):
                status_updates.append(value)

        win.notebook = FakeNotebook()
        win._copy_tab_callbacks = {"pane-1": lambda: copied.append("copied")}
        win.status = FakeStatus()
        win.copy_current_tab()
        self.assertEqual(copied, ["copied"])
        self.assertEqual(len(status_updates), 1)
        self.assertIn("剪貼簿", status_updates[0])

    def test_show_kpi_report_respects_busy_guard(self):
        win = object.__new__(task_gui.ReviewWindow)
        win.busy = True
        win.root = object()

        class FakeVar:
            def get(self):
                return "/tmp/archive"

        win.archive_root = FakeVar()
        with patch.object(task_gui, "open_kpi_window") as opener:
            win.show_kpi_report()
            opener.assert_not_called()
            win.busy = False
            win.show_kpi_report()
            opener.assert_called_once_with(win.root, archive_root="/tmp/archive")

    def test_show_kpi_report_forwards_existing_isolated_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_root = Path(tmp) / "ATEI_Runtime"
            ledger_dir = runtime_root / "kpi_ledger"
            ledger_dir.mkdir(parents=True)
            ledger_file = ledger_dir / "atei-kpi-history.json"
            ledger_file.write_text("{}", encoding="utf-8")

            win = object.__new__(task_gui.ReviewWindow)
            win.busy = False
            win.root = object()

            class FakeVar:
                def __init__(self, val): self._val = val
                def get(self): return self._val

            win.archive_root = FakeVar("/tmp/archive")
            win.runtime_root = FakeVar(str(runtime_root))
            with patch.object(task_gui, "open_kpi_window") as opener:
                win.show_kpi_report()
                opener.assert_called_once_with(
                    win.root, archive_root="/tmp/archive", ledger_path=ledger_file.absolute()
                )

    def test_snapshot_workers_report_actual_result_and_failure(self):
        q = Queue()
        with patch.object(task_gui.exec_svc, "prepare_gui_snapshot_export",
                          return_value={"VersionId": "test"}) as preflight:
            task_gui._run_snapshot_preflight_worker("out", "runtime", "archive", ("scan",), q)
        preflight.assert_called_once_with(
            "out", runtime_root="runtime", archive_root="archive", training_scan_roots=("scan",))
        self.assertEqual(q.get_nowait(), ("snapshot_plan", {"VersionId": "test"}))
        with patch.object(task_gui.exec_svc, "execute_gui_snapshot_export",
                          return_value={"Verified": True}) as export:
            task_gui._run_snapshot_export_worker({"VersionId": "test"}, q)
        export.assert_called_once_with({"VersionId": "test"}, confirmed=True)
        self.assertEqual(q.get_nowait(), ("snapshot_exported", {"Verified": True}))
        with patch.object(task_gui.exec_svc, "execute_gui_snapshot_export",
                          side_effect=ValueError("blocked")):
            task_gui._run_snapshot_export_worker({}, q)
        self.assertEqual(q.get_nowait()[0], "error")

    def test_snapshot_confirmation_cancel_never_starts_writer(self):
        win = object.__new__(task_gui.ReviewWindow)
        win.root = object()
        win.dpi_scale = 1
        class Status:
            def set(self, _value):
                pass
        win.status = Status()
        plan = {"TrainingScanRoots": ("scan",), "VersionId": "test", "ExportRoot": "out"}
        with patch.object(task_gui, "_confirm_action_modal", return_value=False), \
                patch.object(task_gui.threading, "Thread") as thread:
            win._handle_snapshot_plan(plan)
        thread.assert_not_called()

    def test_close_blocks_destroy_while_formal_write_in_progress(self):
        import sys
        import types

        destroyed = []
        warnings = []

        class FakeRoot:
            def destroy(self):
                destroyed.append(True)

        fake_mb = types.ModuleType("tkinter.messagebox")
        fake_mb.showwarning = lambda title, msg, **_kw: warnings.append((title, msg))
        fake_tk = types.ModuleType("tkinter")
        fake_tk.messagebox = fake_mb

        win = object.__new__(task_gui.ReviewWindow)
        win.root = FakeRoot()
        win.busy = True
        win.write_in_progress = True
        with patch.dict(sys.modules, {"tkinter": fake_tk, "tkinter.messagebox": fake_mb}):
            win.close()
        self.assertEqual(destroyed, [])
        self.assertEqual(len(warnings), 1)

    def test_summary_surfaces_old_node_supplements_revisions_and_high_volume_alerts(self):
        rev_cols = ("ClassLabel", "修改欄位", "原Explanation", "建議新Explanation", "修訂原因")
        rev_rows = [(f"Label{i}", "Explanation", f"舊{i}", "", f"原因{i}") for i in range(1, 12)]
        report = {
            "Archive": {
                "PayloadIntegrityVerified": True,
                "Stage1": {"ExcludeFiles": []},
                "Stage2": {"MemberFiles": 1},
                "Stage3": {"LabelledTextFiles": 1, "Labels": ["NewA"]},
            },
            "TaxonomyDelta": {
                "InputSha256": {
                    "new_metadata": "a", "old_node_metadata": "b", "revisions": "c",
                },
                "Conflicts": [{"Kind": "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED", "Count": 11}],
                "ProposedEdgeAdditions": [("Root", "NewA", "20261204", "contains", "n")],
                "NewGraphNodes": ["NewA"],
                "ProposedMetadataAdditions": {
                    "NewA": {"CT": "新類別A", "Explanation": "新說明", "Notes": "n"},
                    "OldRoot": {"CT": "既有根補寫", "Explanation": "既有節點補充說明", "Notes": "n"},
                },
                "IdenticalExistingEdges": [],
                "IdenticalExistingMetadata": {},
                "ExplicitRevisionReviewOnly": {"Columns": rev_cols, "Rows": rev_rows},
            },
        }
        text = task_gui.summary_text(report)
        self.assertIn("ClassTable 新增條目（新節點）：1 筆", text)
        self.assertIn("ClassTable 既有節點補充建議：1 筆", text)
        self.assertIn("ClassTable 既有條目修訂建議：11 筆", text)
        self.assertIn("異常大量提醒", text)
        self.assertIn("既有根補寫", text)
        self.assertIn("Label1（修改欄位：Explanation）", text)
        self.assertIn("其餘 6 筆完整對照請切換至「ClassTable 建議與修訂」分頁", text)

    def test_preflight_worker_forwards_revision_blocked_event(self):
        from taxonomy_review import gui_execution_service as exec_svc

        q = Queue()
        fake_report = {"TaxonomyDelta": {}}
        err = exec_svc.GuiCommitBlockedByRevisionsError(
            "blocked by revisions", report=fake_report, revision_count=3
        )
        with patch.object(exec_svc, "prepare_gui_commit_plan", side_effect=err):
            task_gui._run_commit_preflight_worker(
                ("s1.zip", "s2.zip", "s3.zip"),
                ("/tmp/arch", "D", "T", "20261204"),
                "/tmp/runtime",
                q,
            )
        kind, payload = q.get_nowait()
        self.assertEqual(kind, "revision_blocked")
        self.assertEqual(payload["RevisionCount"], 3)
        self.assertIs(payload["Report"], fake_report)
        self.assertEqual(payload["Message"], "blocked by revisions")

    def test_summary_handles_blank_12col_classlabel_and_high_volume_old_supplements(self):
        rev_cols = ("檔案定位", "ClassLabel", "修改欄位", "修訂原因")
        rev_rows = [
            ("review-only（差異審核檔）", "", "Explanation", "原因1"),
            ("review-only（差異審核檔）", "   ", "CT", "原因2"),
        ]
        old_sup = {
            f"Legacy{i:02d}": {"CT": f"既有{i}", "Explanation": f"補充{i}", "Notes": "n"}
            for i in range(1, 11)
        }
        report = {
            "Archive": {
                "PayloadIntegrityVerified": True,
                "Stage1": {"ExcludeFiles": []},
                "Stage2": {"MemberFiles": 1},
                "Stage3": {"LabelledTextFiles": 1, "Labels": ["Legacy01"]},
            },
            "TaxonomyDelta": {
                "InputSha256": {"old_node_metadata": "o", "revisions": "r"},
                "Conflicts": [{"Kind": "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED", "Count": 2}],
                "ProposedEdgeAdditions": [],
                "NewGraphNodes": [],
                "ProposedMetadataAdditions": old_sup,
                "IdenticalExistingEdges": [],
                "IdenticalExistingMetadata": {},
                "ExplicitRevisionReviewOnly": {"Columns": rev_cols, "Rows": rev_rows},
            },
        }
        text = task_gui.summary_text(report)
        self.assertIn("1. （未標示 ClassLabel）（修改欄位：Explanation）", text)
        self.assertIn("2. （未標示 ClassLabel）（修改欄位：CT）", text)
        self.assertNotIn("1. review-only", text)
        self.assertIn("其餘 2 筆請切換至「ClassTable 建議與修訂」分頁", text)
        self.assertIn("異常大量提醒：既有節點補充建議高達 10 筆", text)

    def test_poll_revision_blocked_switches_tab_and_subsequent_error_restores_summary_focus(self):
        import sys
        import types

        class FakeText:
            def __init__(self):
                self.value = ""

            def configure(self, **_kw):
                pass

            def delete(self, _s, _e):
                self.value = ""

            def insert(self, _i, val):
                self.value = val

        class FakeNotebook:
            def __init__(self):
                self.selected = "summary-pane"
                self.tab_titles = {"suggestions-pane": "ClassTable 建議與修訂"}

            def select(self, pane=None):
                if pane is not None:
                    self.selected = pane
                return self.selected

            def tab(self, pane, text=None):
                if text is not None:
                    self.tab_titles[pane] = text
                return self.tab_titles.get(pane, "")

        class FakeVar:
            def __init__(self):
                self.val = ""

            def set(self, v):
                self.val = v

            def get(self):
                return self.val

        class FakeWidget:
            def __init__(self):
                self.state = "normal"

            def configure(self, **kw):
                if "state" in kw:
                    self.state = kw["state"]

            def start(self, *_a):
                pass

            def stop(self):
                pass

        warnings = []
        fake_mb = types.ModuleType("tkinter.messagebox")
        fake_mb.showwarning = lambda title, msg, **_kw: warnings.append((title, msg))
        fake_tk = types.ModuleType("tkinter")
        fake_tk.messagebox = fake_mb

        win = object.__new__(task_gui.ReviewWindow)
        win.root = object()
        win.results = Queue()
        win.busy = True
        win.write_in_progress = False
        win.last_report = None
        win.summary_pane = "summary-pane"
        win.suggestions_pane = "suggestions-pane"
        win.notebook = FakeNotebook()
        win.summary = FakeText()
        win.suggestions = FakeText()
        win.details = FakeText()
        win.destination = FakeText()
        win.status = FakeVar()
        win.select_buttons = []
        win.archive_inputs = []
        for name in (
            "start", "commit_button", "clear", "root_button", "runtime_button",
            "copy_tab_button", "kpi_button", "diag_button", "snapshot_button",
            "topology_button", "progress",
        ):
            setattr(win, name, FakeWidget())

        rev_report = {
            "Archive": {
                "PayloadIntegrityVerified": True,
                "Stage1": {"ExcludeFiles": []},
                "Stage2": {"MemberFiles": 1},
                "Stage3": {"LabelledTextFiles": 1, "Labels": ["A"]},
            },
            "TaxonomyDelta": {
                "InputSha256": {"revisions": "r"},
                "Conflicts": [{"Kind": "EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED", "Count": 1}],
                "ProposedEdgeAdditions": [],
                "NewGraphNodes": [],
                "ProposedMetadataAdditions": {},
                "IdenticalExistingEdges": [],
                "IdenticalExistingMetadata": {},
                "ExplicitRevisionReviewOnly": {"Columns": ("ClassLabel",), "Rows": [("NodeX",)]},
            },
        }
        win.results.put(("revision_blocked", {"Report": rev_report, "Message": "blocked", "RevisionCount": 1}))
        with patch.dict(sys.modules, {"tkinter": fake_tk, "tkinter.messagebox": fake_mb}):
            win.poll()
        self.assertEqual(win.notebook.selected, "suggestions-pane")
        self.assertEqual(win.notebook.tab_titles["suggestions-pane"], "ClassTable 建議與修訂 (⚠修訂 1)")
        self.assertIn("NodeX", win.suggestions.value)
        self.assertEqual(win.topology_button.state, "normal")
        self.assertEqual(len(warnings), 1)

        # Subsequent error must clear suggestions, reset tab badge, AND restore focus to summary_pane!
        win.results.put(("error", "模擬失敗"))
        win.poll()
        self.assertEqual(win.notebook.selected, "summary-pane")
        self.assertEqual(win.suggestions.value, "")
        self.assertEqual(win.notebook.tab_titles["suggestions-pane"], "ClassTable 建議與修訂")
        self.assertEqual(win.summary.value, "模擬失敗")
        self.assertEqual(win.topology_button.state, "disabled")

        # invalidate() from suggestions tab also restores summary focus cleanly.
        win.notebook.select("suggestions-pane")
        win.invalidate()
        self.assertEqual(win.notebook.selected, "summary-pane")
