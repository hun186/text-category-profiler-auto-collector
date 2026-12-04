import csv
import io
import tempfile
import unittest
from pathlib import Path
import zipfile
from unittest.mock import patch

from taxonomy_review import task_review, task_zip_plan
from taxonomy_review.cleaning_record_coverage import REQUIRED
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class CoverageIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [self.root / f"{i}.zip" for i in range(3)]
        self.tree = self.root / "tree.csv"
        self.meta = self.root / "class.csv"
        self.tree.write_bytes(csv_bytes(TREE_HEADERS, [("Root", "A", "", "", "")]))
        self.meta.write_bytes(csv_bytes(HEADERS, [("Root", "根", "", "")]))
        self.first = {"新增邊.csv": csv_bytes(TREE_HEADERS, [])}
        self.raw = {"outer/#T#[A]/a.txt": b"original"}
        self.log = csv_bytes(REQUIRED, [("#T#[A]", "a.txt", "保留並清理",
                                       "#T#[A]", "b.txt", "否", "", "否")])
        self.clean = {"wrapper/#T#[A]/b.txt": b"cleaned",
                      "wrapper/文本清校處理紀錄.csv": self.log}

    def preview(self):
        for path, items in zip(self.paths, (self.first, self.raw, self.clean)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for name, body in items.items():
                    z.writestr(name, body)
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        r = task_review.preview_task(*self.paths, self.tree, self.meta)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        self.assertFalse(r["SameTaskVerified"])
        self.assertFalse(r["Approved"])
        self.assertTrue(r["Archive"]["PayloadIntegrityVerified"])
        return r

    def test_log_and_members_verified_without_extraction(self):
        r = self.preview()
        c = r["CleaningCoverage"]
        self.assertEqual(c["Status"], "COVERAGE_CONSISTENT")
        self.assertEqual(c["RecordRows"], 1)
        self.assertEqual(c, r["Archive"]["CleaningCoverage"])
        self.assertEqual(r["Status"], "REVIEW_REQUIRED_TASK_PAIRING_UNVERIFIED")

    def test_unlogged_cleaned_member_requires_review(self):
        self.clean["wrapper/#T#[A]/unlogged.txt"] = b"another"
        r = self.preview()
        self.assertEqual(r["Status"], "REVIEW_CLEANING_COVERAGE_REQUIRED")
        self.assertIn("CLEANED_ARTICLE_WITHOUT_RECORD", {x["Kind"] for x in r["CleaningCoverage"]["Issues"]})

    def test_duplicate_log_not_silently_selected(self):
        self.clean["another/文本清校處理紀錄.csv"] = self.log
        r = self.preview()
        self.assertEqual(r["CleaningCoverage"]["Issues"][0]["Kind"], "AMBIGUOUS_CLEANING_LOG")

    def test_oversized_log_not_captured(self):
        with patch.object(task_zip_plan, "MAX_LOG_BYTES", 5):
            r = self.preview()
        self.assertEqual(r["CleaningCoverage"]["Issues"][0]["Kind"], "CLEANING_LOG_EXCEEDS_BUDGET")

    def test_bad_format_visible_without_claiming_archive_damage(self):
        self.clean["wrapper/文本清校處理紀錄.csv"] = b"legacy format"
        r = self.preview()
        self.assertEqual(r["CleaningCoverage"]["Status"], "COVERAGE_UNAVAILABLE")
        self.assertEqual(r["Status"], "REVIEW_CLEANING_COVERAGE_REQUIRED")

    def test_labelled_log_cannot_supply_coverage(self):
        del self.clean["wrapper/文本清校處理紀錄.csv"]
        self.clean["#T#[A]/文本清校處理紀錄.csv"] = self.log
        r = self.preview()
        self.assertEqual(r["CleaningCoverage"]["Issues"][0]["Kind"], "CLEANING_LOG_MISSING")

    def test_summary_shows_coverage_failure(self):
        from taxonomy_review.task_gui import summary_text
        self.clean["wrapper/文本清校處理紀錄.csv"] = b"legacy format"
        text = summary_text(self.preview())
        self.assertIn("清校紀錄覆蓋檢查", text)
        self.assertIn("CLEANING_LOG_OR_MEMBER_FORMAT_UNSUPPORTED", text)
