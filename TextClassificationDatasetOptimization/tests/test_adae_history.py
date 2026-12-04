"""Report-only historical metrics: old archives never inflate evidence."""
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile
import struct

from taxonomy_review import adae_history as history, kpi_report
from taxonomy_review.adae_provenance_audit import REQUIRED
from taxonomy_review.task_zip_plan import ImportPlanError


def row(url="https://example.invalid/a", service="Antigravity", method="Stage1Reuse",
        label="A", name="body.txt", status="成功"):
    reused = method == "Stage1Reuse"
    return {"狀態": status, "原文連結": url, "類別": label,
            "輸出檔": f"#T#[{label}]/{name}" if status == "成功" else "",
            "正文取得方式": method, "重用來源元素據檔": "links/source.txt" if reused else "",
            "重用來源SHA256": "a"*64 if reused else "", "正文來源AI": service if reused else "",
            "正文SHA256": "b"*64 if status == "成功" else "",
            "正文決策": "STAGE1_REUSE" if reused else "NO_USABLE_STAGE1_BODY"}


def report(rows, fields=REQUIRED):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


class HistoricalADAEKPITests(unittest.TestCase):
    def test_url_count_not_classification_row_count(self):
        result = history.parse_report(report([
            row(), row(label="B"), row(url="https://example.invalid/b", method="Stage2Crawler", name="crawl.txt"),
            row(url="https://example.invalid/c", method="NotFetched", status="失敗")]))
        self.assertEqual(result["ReportedUniqueUrls"], 3)
        self.assertEqual(result["ReportedReusedUrls"], 1)
        self.assertEqual(result["ReportedCrawlerUrls"], 1)
        self.assertEqual(result["ReportedNotFetchedUrls"], 1)
        self.assertEqual(result["ReportedOutputRows"], 3)
        self.assertEqual(result["ReportedReuseByAIService"], {"Antigravity": 1})
        self.assertFalse(result["SourceHashesVerified"])
        self.assertFalse(result["BodyHashesVerified"])

    def test_legacy_and_empty_distinct(self):
        legacy = history.parse_report(report([row()], ("狀態", "原文連結")))
        self.assertEqual(legacy["Reason"], "LEGACY_NO_ADAE_FIELDS")
        empty = history.parse_report(report([]))
        total = history.aggregate([{"Month": "2026-12", "ADAEHistory": empty}])
        self.assertIsNone(total["Totals"]["ReuseRatePct"])
        self.assertEqual(total["TasksWithReports"], 1)

    def test_conflicting_url_or_duplicate_output_rejected(self):
        for rows in ([row(), row(label="B", service="Claude")],
                     [row(), row(label="B", method="Stage2Crawler")],
                     [row(), row(url="https://example.invalid/other")]):
            with self.subTest(rows=rows), self.assertRaises(ImportPlanError):
                history.parse_report(report(rows))

    def test_explicit_unknown_distinct_from_unrecorded(self):
        result = history.parse_report(report([
            row(service=""), row(url="https://example.invalid/b", service="Unknown AI", name="b.txt")]))
        self.assertEqual(result["ReportedReuseByAIService"], {"Unrecorded": 1, "Unknown AI": 1})

    def test_cross_task_weighted_monthly_aggregation(self):
        first = history.parse_report(report([row()]))
        second = history.parse_report(report([row(),
            row(url="https://example.invalid/b", method="Stage2Crawler", status="失敗"),
            row(url="https://example.invalid/c", method="NotFetched", status="失敗")]))
        result = history.aggregate([{"Month":"2026-11", "ADAEHistory":first},
            {"Month":"2026-12","ADAEHistory":second}, {"Month":"2026-12"}])
        self.assertEqual(result["Totals"]["ReportedUniqueUrls"], 4)
        self.assertEqual(result["Totals"]["ReuseRatePct"], 50.0)
        self.assertEqual(result["TasksWithoutReports"], 1)
        self.assertEqual(result["ByAIService"], [{"AIService":"Antigravity","ReportedReusedUrls":2}])

    def test_report_only_archive_scan_and_budget(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "stage2.zip"
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("抓取結果.csv", report([row()]))
                zf.writestr("#T#[A]/body.txt", b"intentionally not the claimed hash")
            before = path.read_bytes()
            budget = {"archives":0, "bytes":0}
            result = history.read_archived_report(path,budget)
            self.assertEqual(result["Status"],"REPORT_AVAILABLE")
            self.assertFalse(result["BodyHashesVerified"])
            with patch.object(history,"MAX_HISTORY_ARCHIVES",1):
                self.assertEqual(history.read_archived_report(path,budget)["Reason"],"HISTORY_SCAN_BUDGET_EXHAUSTED")
            self.assertEqual(path.read_bytes(),before)

    def test_ambiguous_result_report_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "stage2.zip"
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("抓取結果.csv",report([row()]))
                zf.writestr("nested/抓取結果.csv",report([row()]))
            self.assertEqual(history.read_archived_report(path,{"archives":0,"bytes":0})["Reason"],
                             "AMBIGUOUS_RESULT_REPORT")

    def test_producer_case_variants_normalized_without_losing_urls(self):
        result = history.parse_report(report([
            row(service="chatgpt"), row(label="B", service="CHATGPT"),
            row(url="https://example.invalid/b", name="b.txt", service="antigravity"),
            row(url="https://example.invalid/c", name="c.txt", service="unknown ai"),
            row(url="https://example.invalid/d", name="d.txt", service="Custom Agent")]))
        self.assertEqual(result["ReportedUniqueUrls"], 4)
        self.assertEqual(result["ReportedReusedUrls"], 4)
        self.assertEqual(result["ReportedReuseByAIService"],
                         {"ChatGPT": 1, "Antigravity": 1, "Unknown AI": 1, "Custom Agent": 1})
        # Invalid values remain invalid, rather than silently becoming unknown.
        for bad in ("Unrecorded", "Chat GPT  ", "[AIService]"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                history.parse_report(report([row(service=bad)]))

    def test_real_corrupt_deflate_does_not_abort_other_tasks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad = root / "Domain" / "Topic" / "20261203" / "2. broken.zip"
            good = root / "Domain" / "Topic" / "20261204" / "2. good.zip"
            for path in (bad, good):
                path.parent.mkdir(parents=True)
                with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("抓取結果.csv", report([row(service="chatgpt")]))
            # Reserved DEFLATE block type 3 provokes an actual zlib.error.
            payload = bytearray(bad.read_bytes())
            with zipfile.ZipFile(bad) as zf:
                offset = zf.getinfo("抓取結果.csv").header_offset
            name_len, extra_len = struct.unpack_from("<HH", payload, offset + 26)
            start = offset + 30 + name_len + extra_len
            payload[start] = (payload[start] & 0xf8) | 0x07
            bad.write_bytes(payload)
            before = {p: p.read_bytes() for p in (bad, good)}
            result = kpi_report.build_kpi_report(root, base_tree=None, base_class=None)
            h = result["ADAEHistory"]
            self.assertEqual(h["TaskEvidenceStatusCounts"],
                             {"REPORT_AVAILABLE": 1, "REPORT_INVALID": 1})
            self.assertEqual(h["Totals"]["ReportedUniqueUrls"], 1)
            self.assertEqual(h["ByAIService"], [{"AIService": "ChatGPT", "ReportedReusedUrls": 1}])
            self.assertEqual(before, {p: p.read_bytes() for p in (bad, good)})

    def test_kpi_archive_integration_and_exports(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = root / "Domain" / "Topic" / "20261204"
            task.mkdir(parents=True)
            raw = task / "2. raw.zip"
            with zipfile.ZipFile(raw,"w") as zf:
                zf.writestr("抓取結果.csv",report([row()]))
            before = raw.read_bytes()
            result = kpi_report.build_kpi_report(root,base_tree=None,base_class=None)
            self.assertEqual(result["ADAEHistory"]["Totals"]["ReuseRatePct"],100.0)
            self.assertEqual(result["ADAEHistory"]["TasksWithReports"],1)
            self.assertIn("未重新驗證來源或正文雜湊",kpi_report.render_kpi_markdown(result))
            self.assertIn("Antigravity",kpi_report.render_kpi_html(result))
            self.assertIn("ADAE紀錄狀態",kpi_report.render_kpi_csv(result).decode("utf-8-sig"))
            self.assertEqual(raw.read_bytes(),before)
            (task / "2. duplicate.zip").write_bytes(before)
            result = kpi_report.build_kpi_report(root,base_tree=None,base_class=None)
            self.assertIsNone(result["ADAEHistory"]["Totals"]["ReuseRatePct"])
            self.assertEqual(result["ADAEHistory"]["TaskEvidenceStatusCounts"],{"AMBIGUOUS_STAGE2_ARCHIVES":1})


if __name__ == "__main__":
    unittest.main()
