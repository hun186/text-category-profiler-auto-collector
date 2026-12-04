import csv
import io
import tempfile
import unittest
from pathlib import Path
import zipfile

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import task_review as review


def csv_bytes(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class PairingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [self.root / "1. 主題_分類擴增成果.zip",
                      self.root / "2. Article_Text_Package_20261130_165515_爬文結果.zip",
                      self.root / "3. Article_Text_Package_20261130_165515_Cleaned.zip"]
        self.tree, self.meta = self.root / "tree.csv", self.root / "class.csv"
        self.tree.write_bytes(csv_bytes(delta.TREE_HEADERS, [("Root", "Old", "20200101", "", "")]))
        self.meta.write_bytes(csv_bytes(delta.HEADERS, [("Root", "根", "", "old")]))
        self.first = {"新增邊.csv": csv_bytes(delta.TREE_HEADERS, []),
                      "links/#T#[Old]/link.txt": b"https://example.invalid/"}
        self.records = {"抓取摘要.txt": "分類訓練正文抓取摘要\n來源元素據：1. 主題_分類擴增成果.zip\n".encode(),
                        "抓取結果.csv": b"crawler result",
                        "索引展開結果.csv": b"index result"}
        self.raw = {"#T#[Old]/raw.txt": b"raw", **self.records}
        self.clean = {"#T#[Old]/clean.txt": b"clean",
                      "文本清校處理紀錄.csv": csv_bytes(("原始類別目錄", "原始檔名", "處理動作", "輸出類別目錄", "輸出檔名", "是否切割", "切割片段編號", "是否移動類別"),
                          [("#T#[Old]", "raw.txt", "保留並清理", "#T#[Old]", "clean.txt", "否", "", "否")]), **self.records}

    def preview(self):
        for path, items in zip(self.paths, (self.first, self.raw, self.clean)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for name, content in items.items():
                    z.writestr(name, content)
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        report = review.preview_task(*self.paths, self.tree, self.meta)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        self.assertFalse(report["SameTaskVerified"])
        self.assertFalse(report["Approved"])
        return report

    def test_full_record_agreement_is_corroboration_not_approval(self):
        r = self.preview()
        p = r["TaskPairing"]
        self.assertEqual(p["Status"], "CORROBORATED_NOT_VERIFIED")
        self.assertTrue(p["PackageTimestampMatches"])
        self.assertTrue(p["SourceArchiveNameMatches"])
        self.assertEqual(len(p["MatchingCrawlerRecords"]), 3)
        self.assertEqual(r["Status"], "REVIEW_REQUIRED_TASK_PAIRING_UNVERIFIED")

    def test_crawler_report_mismatch_even_same_timestamp(self):
        self.clean["抓取結果.csv"] = b"different task"
        r = self.preview()
        self.assertEqual(r["Status"], "REVIEW_TASK_PAIRING_MISMATCH")
        self.assertEqual(r["TaskPairing"]["Issues"][0]["Kind"], "CRAWLER_RECORD_CONTENT_DIFFERS")

    def test_wrong_stage1_name_detected(self):
        self.paths[0] = self.root / "different.zip"
        r = self.preview()
        self.assertFalse(r["TaskPairing"]["SourceArchiveNameMatches"])
        self.assertEqual(r["TaskPairing"]["Status"], "MISMATCH_REVIEW_REQUIRED")

    def test_wrong_package_stamp_detected(self):
        self.paths[2] = self.root / "Article_Text_Package_20261130_165516_Cleaned.zip"
        r = self.preview()
        self.assertFalse(r["TaskPairing"]["PackageTimestampMatches"])
        self.assertEqual(r["TaskPairing"]["Status"], "MISMATCH_REVIEW_REQUIRED")

    def test_old_missing_reports_remain_reviewable_not_verified(self):
        del self.clean["索引展開結果.csv"]
        r = self.preview()
        self.assertEqual(r["TaskPairing"]["Status"], "INSUFFICIENT_EVIDENCE")

    def test_duplicate_summary_is_ambiguous(self):
        self.raw["another/抓取摘要.txt"] = self.records["抓取摘要.txt"]
        r = self.preview()
        self.assertEqual(r["TaskPairing"]["Status"], "MISMATCH_REVIEW_REQUIRED")
        self.assertIn("AMBIGUOUS_CRAWLER_RECORD", {x["Kind"] for x in r["TaskPairing"]["Issues"]})

    def test_article_named_report_cannot_supply_lineage(self):
        del self.raw["抓取結果.csv"]
        self.raw["#T#[Old]/抓取結果.csv"] = self.records["抓取結果.csv"]
        r = self.preview()
        self.assertEqual(r["TaskPairing"]["Status"], "INSUFFICIENT_EVIDENCE")
