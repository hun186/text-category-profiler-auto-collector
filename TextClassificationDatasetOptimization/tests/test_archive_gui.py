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

    def test_verified_archive_runs_member_destination_verification(self):
        import hashlib
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "ChatGPT提供"
            root.mkdir()
            s1, s2, s3 = base / "1. T.zip", base / "2. T.zip", base / "3. T.zip"
            with zipfile.ZipFile(s1, "w") as zf:
                zf.writestr("新增邊.csv", b"#\xe6\xaf\x8d\xe9\xa1\x9e\xe5\x88\xa5,\xe5\xad\x90\xe9\xa1\x9e\xe5\x88\xa5,\xe6\x97\xa5\xe6\x9c\x9f,\xe9\x97\x9c\xe4\xbf\x82,\xe5\x82\x99\xe8\xa8\xbb\r\nA,B,20261203,contains,AI\xe6\x96\xb0\xe5\xa2\x9e\r\n")
                zf.writestr("文本元素據連結檔案/#T#[B]/link.txt", b"excluded")
            with zipfile.ZipFile(s2, "w") as zf:
                zf.writestr("#T#[B]/raw.txt", b"raw")
            with zipfile.ZipFile(s3, "w") as zf:
                zf.writestr("#T#[B]/clean.txt", b"clean")
                zf.writestr("文本清校處理紀錄.csv", b"log")
            hashes = {
                f"Stage{i}": {"ArchiveSha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                for i, p in enumerate((s1, s2, s3), 1)
            }
            fake_report = {
                "Approved": False,
                "Archive": {
                    "PayloadIntegrityVerified": True,
                    "ArchiveVerification": hashes,
                },
            }
            q = Queue()
            with patch.object(task_gui, "preview_task", return_value=fake_report):
                task_gui.run_preview((s1, s2, s3), q, (str(root), "金融", "主題", "20261203"))
            kind, report = q.get_nowait()
            self.assertEqual(kind, "result")
            dest = report["ArchiveDestination"]
            self.assertEqual(dest["Status"], "DESTINATION_PREVIEW")
            self.assertTrue(dest["MemberDestinationPathsVerified"])
            self.assertTrue(dest["SourceHashesBound"])
            self.assertTrue(dest["ZipPayloadVerified"])
            self.assertFalse(dest["FilesModified"])
            self.assertIn("成員目的路徑唯讀檢查通過", task_gui.archive_destination_text(report))

