import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import task_review as review


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class UnifiedTaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [self.root / f"{i}.zip" for i in range(3)]
        self.tree = self.root / "tree.csv"
        self.meta = self.root / "class.csv"
        self.tree.write_bytes(csv_bytes(delta.TREE_HEADERS, [("Root", "Old", "20200101", "", "")]))
        self.meta.write_bytes(csv_bytes(delta.HEADERS, [("Root", "根", "", "historical")]))
        self.first = {"bundle/新增邊.csv": csv_bytes(delta.TREE_HEADERS,
                      [("Old", "New", "20261130", "contains", "new")]),
                      "bundle/links/#T#[New]/url.txt": b"https://example.invalid/"}
        self.raw = {"#T#[New]/raw.txt": b"original"}
        self.clean = {"#T#[New]/clean.txt": b"cleaned",
                      "文本清校處理紀錄.csv": csv_bytes(("原始類別目錄", "原始檔名", "處理動作", "輸出類別目錄", "輸出檔名", "是否切割", "切割片段編號", "是否移動類別"),
                          [("#T#[New]", "raw.txt", "保留並清理", "#T#[New]", "clean.txt", "否", "", "否")])}

    def write(self):
        for path, items in zip(self.paths, (self.first, self.raw, self.clean)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for name, body in items.items():
                    z.writestr(name, body)

    def preview(self):
        self.write()
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        result = review.preview_task(*self.paths, self.tree, self.meta)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        self.assertFalse(result["Approved"])
        self.assertFalse(result["SameTaskVerified"])
        self.assertFalse(result["TrainingManifestRequired"])
        return result

    def test_direct_bytes_and_optional_metadata(self):
        r = self.preview()
        self.assertTrue(r["Archive"]["PayloadIntegrityVerified"])
        self.assertEqual(r["TaxonomyDelta"]["NewGraphNodesWithoutMetadata"], ["New"])
        self.assertTrue(r["TaxonomyDelta"]["CleanedLabelCheck"]["AllLabelsPresent"])
        self.assertEqual(r["Status"], "REVIEW_REQUIRED_TASK_PAIRING_UNVERIFIED")
        self.assertEqual(r["Archive"]["CandidateSha256"]["新增邊.csv"],
                         r["TaxonomyDelta"]["InputSha256"]["edges"])

    def test_existing_graph_label_without_metadata_is_valid(self):
        self.clean = {"#T#[Old]/clean.txt": b"cleaned", "文本清校處理紀錄.csv": b"record"}
        self.assertTrue(self.preview()["TaxonomyDelta"]["CleanedLabelCheck"]["AllLabelsPresent"])

    def test_missing_or_wrong_case_label_reported(self):
        self.clean = {"#T#[new]/clean.txt": b"cleaned", "文本清校處理紀錄.csv": b"record"}
        r = self.preview()
        self.assertEqual(r["Status"], "REVIEW_CONFLICTS")
        self.assertEqual(r["TaxonomyDelta"]["CleanedLabelCheck"]["MissingLabels"], ["new"])
        self.assertFalse(r["TaxonomyCompatibilityVerified"])

    def test_task_identity_changes_when_raw_or_cleaned_bytes_change(self):
        a = self.preview()
        self.raw["#T#[New]/raw.txt"] = b"another raw"
        b = self.preview()
        self.assertNotEqual(a["TaskPreviewId"], b["TaskPreviewId"])
        self.assertEqual(a["TaxonomyDelta"]["PlanId"], b["TaxonomyDelta"]["PlanId"])
        self.clean["#T#[New]/clean.txt"] = b"another cleaned"
        self.assertNotEqual(b["TaskPreviewId"], self.preview()["TaskPreviewId"])

    def test_bad_candidate_csv_fails_before_review(self):
        self.first["bundle/新增邊.csv"] = b"wrong header\n"
        self.write()
        with self.assertRaises(delta.MetadataError):
            review.preview_task(*self.paths, self.tree, self.meta)

    def test_direct_bytes_matches_existing_directory_adapter(self):
        self.write()
        r = review.preview_task(*self.paths, self.tree, self.meta)
        directory = self.root / "candidates"
        directory.mkdir()
        (directory / "新增邊.csv").write_bytes(self.first["bundle/新增邊.csv"])
        old = delta.build_delta_plan(directory, self.tree, self.meta)
        self.assertEqual(old["InputSha256"], r["TaxonomyDelta"]["InputSha256"])
        self.assertEqual(old["ProposedEdgeAdditions"], r["TaxonomyDelta"]["ProposedEdgeAdditions"])

    def test_candidate_hash_mismatch_fails_closed(self):
        self.write()
        original = review.build_delta_plan_from_bytes

        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            result["InputSha256"]["edges"] = "0" * 64
            return result

        with mock.patch.object(review, "build_delta_plan_from_bytes", side_effect=changed):
            with self.assertRaisesRegex(review.ImportPlanError, "hash mismatch"):
                review.preview_task(*self.paths, self.tree, self.meta)
