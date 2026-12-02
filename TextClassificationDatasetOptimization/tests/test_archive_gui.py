import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import patch

from taxonomy_review import task_gui


class ArchiveGuiTests(unittest.TestCase):
    def test_optional_settings_and_no_guessed_date(self):
        self.assertIsNone(task_gui.archive_settings("root", "", "", ""))
        self.assertEqual(task_gui.archive_settings("root", "金融", "主題", "20261130"),
                         ("root", "金融", "主題", "20261130"))
        for inputs in (("root", "金融", "主題", ""), ("root", "", "", "20261130"),
                       ("", "金融", "主題", "20261130")):
            with self.assertRaises(ValueError):
                task_gui.archive_settings(*inputs)

    def test_real_destination_preview_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ChatGPT提供"
            root.mkdir()
            paths = tuple(Path(tmp) / f"{i}.zip" for i in range(3))
            for p in paths:
                p.write_bytes(b"input")
            before = sorted(Path(tmp).rglob("*"))
            q = Queue()
            with patch.object(task_gui, "preview_task", return_value={"Approved": False}):
                task_gui.run_preview(paths, q, (str(root), "金融", "主題", "20261130"))
            kind, report = q.get_nowait()
            self.assertEqual(kind, "result")
            destination = report["ArchiveDestination"]
            self.assertEqual(destination["Status"], "DESTINATION_PREVIEW")
            self.assertFalse(destination["Approved"])
            self.assertFalse(destination["SourceHashesBound"])
            self.assertFalse(destination["FilesModified"])
            self.assertEqual(before, sorted(Path(tmp).rglob("*")))
            self.assertIn("保留原始 ZIP", task_gui.archive_destination_text(report))
            self.assertIn("尚未建立目錄", task_gui.archive_destination_text(report))

    def test_destination_error_preserves_taxonomy_report(self):
        q = Queue()
        with patch.object(task_gui, "preview_task", return_value={"Approved": False, "TaxonomyDelta": "retained"}):
            with patch.object(task_gui, "plan_archive_paths", side_effect=ValueError("date exists")):
                task_gui.run_preview(("a", "b", "c"), q, ("root", "金融", "主題", "20261130"))
        kind, report = q.get_nowait()
        self.assertEqual(kind, "result")
        self.assertEqual(report["TaxonomyDelta"], "retained")
        self.assertEqual(report["ArchiveDestination"]["Status"], "DESTINATION_REVIEW_REQUIRED")
        self.assertIn("date exists", task_gui.archive_destination_text(report))

    def test_no_archive_settings_skips_planner(self):
        q = Queue()
        with patch.object(task_gui, "preview_task", return_value={"Approved": False}):
            with patch.object(task_gui, "plan_archive_paths") as planner:
                task_gui.run_preview(("a", "b", "c"), q)
        planner.assert_not_called()
        self.assertNotIn("ArchiveDestination", q.get_nowait()[1])
        self.assertIn("未設定歸檔位置", task_gui.archive_destination_text({}))

    def test_zip_failure_never_calls_destination_planner(self):
        q = Queue()
        with patch.object(task_gui, "preview_task", side_effect=ValueError("bad ZIP")):
            with patch.object(task_gui, "plan_archive_paths") as planner:
                task_gui.run_preview(("a", "b", "c"), q, ("root", "金融", "主題", "20261130"))
        planner.assert_not_called()
        self.assertEqual(q.get_nowait()[0], "error")
