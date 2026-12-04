"""Synthetic ZIP byte-lineage tests; no live crawling, no real article payloads."""
import csv
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from taxonomy_review.adae_provenance_audit import audit_stage2, REQUIRED
from taxonomy_review.task_zip_plan import ImportPlanError

SOURCE = "links/#T#[Test]/source.txt"
BODY = "#T#[Test]/body.txt"
RAW_SOURCE = b"synthetic source record"
RAW_BODY = b"synthetic body\n"
URL = "https://example.invalid/article"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def row(**changes):
    result = {
        "狀態": "成功", "原文連結": URL, "類別": "Test", "輸出檔": BODY.replace("/", "\\"),
        "正文取得方式": "Stage1Reuse", "重用來源元素據檔": SOURCE,
        "重用來源SHA256": sha(RAW_SOURCE), "正文來源AI": "Antigravity",
        "正文SHA256": sha(RAW_BODY), "正文決策": "STAGE1_REUSE",
    }
    result.update(changes)
    return result


def report(rows, headers=REQUIRED):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def write_zip(path, members):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, value in members.items():
            zf.writestr(name, value)


class ADAEProvenanceAuditTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.s1, self.s2 = self.root / "s1.zip", self.root / "s2.zip"
        write_zip(self.s1, {SOURCE: RAW_SOURCE})

    def audit(self, rows, *, bodies=None, headers=REQUIRED):
        if bodies is None:
            bodies = {BODY: RAW_BODY}
        write_zip(self.s2, {**bodies, "抓取結果.csv": report(rows, headers)})
        before = (self.s1.read_bytes(), self.s2.read_bytes())
        result = audit_stage2(self.s1, self.s2)
        self.assertEqual((self.s1.read_bytes(), self.s2.read_bytes()), before)
        self.assertFalse(result["Approved"])
        self.assertFalse(result["IdentityVerified"])
        self.assertFalse(result["BodyDerivationVerified"])
        return result

    def test_reuse_byte_hashes_match(self):
        result = self.audit([row()])
        self.assertEqual(result["Status"], "BYTE_HASHES_MATCH")
        self.assertEqual(result["ReportedReusedUrls"], 1)
        self.assertEqual(result["ReportedRowsByMethod"]["Stage1Reuse"], 1)
        self.assertEqual(result["OutputBodyFiles"], 1)

    def test_multiple_labels_one_url(self):
        second = "#T#[Other]/second.txt"
        result = self.audit([row(), row(類別="Other", 輸出檔=second)],
                            bodies={BODY: RAW_BODY, second: RAW_BODY})
        self.assertEqual(result["Status"], "BYTE_HASHES_MATCH")
        self.assertEqual(result["ReportedReusedUrls"], 1)
        self.assertEqual(result["OutputBodyFiles"], 2)

    def test_source_and_body_hash_mismatch(self):
        write_zip(self.s1, {SOURCE: b"changed"})
        result = self.audit([row()], bodies={BODY: b"changed body"})
        self.assertEqual({i["Kind"] for i in result["Issues"]},
                         {"SOURCE_MEMBER_HASH_MISMATCH", "OUTPUT_BODY_HASH_MISMATCH"})

    def test_unaccounted_body_and_duplicate_row(self):
        result = self.audit([row(), row()], bodies={BODY: RAW_BODY, "#T#[Test]/extra.txt": b"x"})
        self.assertEqual({i["Kind"] for i in result["Issues"]},
                         {"DUPLICATE_OUTPUT_ROW", "UNACCOUNTED_BODY"})

    def test_reject_unsafe_output_and_label_mismatch(self):
        result = self.audit([row(輸出檔="../body.txt"), row(類別="Other")])
        self.assertEqual({i["Kind"] for i in result["Issues"]},
                         {"OUTPUT_BODY_HASH_MISMATCH", "OUTPUT_LABEL_MISMATCH"})

    def test_legacy_is_unavailable_not_pass(self):
        result = self.audit([row()], headers=("狀態", "原文連結", "類別", "輸出檔"))
        self.assertEqual(result["Status"], "UNAVAILABLE")
        self.assertEqual(result["Reason"], "LEGACY_NO_ADAE_FIELDS")

    def test_partial_contract_is_error(self):
        with self.assertRaises(ImportPlanError):
            self.audit([row()], headers=("狀態", "正文取得方式"))

    def test_crawler_and_not_fetched_rows(self):
        crawler = row(正文取得方式="Stage2Crawler", 重用來源元素據檔="", 重用來源SHA256="",
                      正文來源AI="", 正文決策="NO_USABLE_STAGE1_BODY")
        skipped = dict(crawler, 狀態="失敗", 原文連結=URL+"/2", 正文取得方式="NotFetched",
                       輸出檔="", 正文SHA256="", 正文決策="NO_USABLE_STAGE1_BODY")
        result = self.audit([crawler, skipped])
        self.assertEqual(result["Status"], "BYTE_HASHES_MATCH")
        self.assertEqual(result["ReportedCrawlerUrls"], 1)
        self.assertEqual(result["ReportedNotFetchedUrls"], 1)

    def test_ambiguous_report_rejected(self):
        write_zip(self.s2, {BODY: RAW_BODY, "抓取結果.csv": report([row()]),
                           "wrapper/抓取結果.csv": report([row()])})
        with self.assertRaises(ImportPlanError):
            audit_stage2(self.s1, self.s2)


if __name__ == "__main__":
    unittest.main()
