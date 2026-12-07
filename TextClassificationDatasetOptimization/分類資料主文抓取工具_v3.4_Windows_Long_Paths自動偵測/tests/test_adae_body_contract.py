import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

import scrape_articles as scraper
from adae_body_contract import MARKERS, parse_record, choose_body

BODY = "Synthetic article about cooling equipment and water. " * 14
HEADER = "#T#[Data Centers]\n格式版本：ADAE-1.0\nAI服務：Antigravity\n記錄類型：單篇來源\n來源標題（原文）：Synthetic test\n原文／索引連結：https://example.org/article\n"


def framed(body=BODY, state="RETRIEVED_RAW", retrieved="是", header=HEADER):
    return header + f"正文取得：{retrieved}\n正文狀態：{state}\n" + "\n".join(
        (MARKERS[0], body, MARKERS[1], MARKERS[2], "AI SUMMARY ONLY", MARKERS[3], ""))


class BodyContractTests(unittest.TestCase):
    def test_framed_extracts_only_body(self):
        rec = parse_record(framed())
        self.assertEqual(rec.body, BODY.strip())
        self.assertEqual(rec.service, "Antigravity")
        self.assertNotIn("AI SUMMARY", rec.body)
        self.assertNotIn("example.org", rec.body)

    def test_english_and_crlf(self):
        header = HEADER.replace("記錄類型：單篇來源", "Record type: single source")
        text = framed(header=header).replace("正文取得：是", "Body retrieved: yes").replace("正文狀態：", "Body status: ")
        self.assertEqual(parse_record(text.replace("\n", "\r\n")).body, BODY.strip())

    def test_invalid_framed_never_falls_back(self):
        for bad in (framed().replace(MARKERS[1], ""), framed().replace(MARKERS[0], MARKERS[0]+"\n"+MARKERS[0]),
                    framed().replace("ADAE-1.0", "ADAE-9"), framed()+"extra",
                    framed("", "RETRIEVED_RAW"), framed(BODY, "VERIFIED_ONLY", "否")):
            with self.subTest(bad=bad[:100]), self.assertRaises(ValueError):
                parse_record(bad)

    def test_empty_valid_and_partial_rejected_for_reuse(self):
        for state in ("NOT_RETRIEVED", "VERIFIED_ONLY", "RETRIEVAL_FAILED", "ACCESS_RESTRICTED"):
            self.assertFalse(parse_record(framed("", state, "否")).body)
        partial = parse_record(framed(BODY, "RETRIEVED_PARTIAL"))
        self.assertIsNone(choose_body([partial], mode="adaptive", min_chars=5, blocked=lambda _: False)[0])

    def test_legacy_ambiguous_no_reuse(self):
        head = HEADER.replace("格式版本：ADAE-1.0\n", "").replace("AI服務：Antigravity\n", "")
        old = head + "正文取得：是\n正文狀態：已取得乾淨正文\n正文：\n" + BODY + "\n中文分類摘要：\nsummary"
        self.assertEqual(parse_record(old).body, BODY.strip())
        self.assertEqual(parse_record(old).state, "RETRIEVED_RAW")
        self.assertFalse(parse_record(old + "\n中文分類摘要：\nother").body)
        self.assertFalse(parse_record(old.replace("中文分類摘要：", "missing")).body)

    def test_policy_conflicts_and_access(self):
        first = parse_record(framed())
        second = parse_record(framed(BODY + "different"))
        restricted = parse_record(framed("", "ACCESS_RESTRICTED", "否"))
        for records, mode, reason in (([first, second], "adaptive", "CONFLICTING_STAGE1_BODIES"),
                                      ([first, restricted], "recrawl", "ACCESS_RESTRICTED"),
                                      ([first], "recrawl", "FORCE_RECRAWL")):
            self.assertEqual(choose_body(records, mode=mode, min_chars=5, blocked=lambda _: False), (None, reason))


class Stage1InputBudgetTests(unittest.TestCase):
    def test_aggregate_preflight_rejects_before_decompression(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "oversized.zip"
            record = framed("a" * 4096).encode("utf-8")
            with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for i in range(4):
                    zf.writestr(f"record{i}.txt", record)
            self.assertLess(source.stat().st_size, len(record))
            with patch.object(scraper, "MAX_STAGE1_TXT_BYTES", len(record) * 3), patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("must reject before decompressing")):
                with self.assertRaisesRegex(ValueError, "累計"):
                    scraper.read_entries(source)

    def test_member_count_preflight_rejects_before_decompression(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "many.zip"
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("record.txt", framed())
                zf.writestr("other.csv", "metadata")
            with patch.object(scraper, "MAX_STAGE1_MEMBERS", 1), patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("must reject before decompressing")):
                with self.assertRaisesRegex(ValueError, "成員數"):
                    scraper.read_entries(source)

    def test_exact_total_budget_is_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "exact.zip"
            record = framed().encode("utf-8")
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("record.txt", record)
            with patch.object(scraper, "MAX_STAGE1_TXT_BYTES", len(record)):
                self.assertEqual(len(scraper.read_entries(source)), 1)

    def test_every_mode_rejects_before_output_cleanup_or_network(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source, out = root / "oversized.zip", root / "out"
            out.mkdir()
            sentinel = out / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("record.txt", framed())
            for mode in ("adaptive", "recrawl", "reuse-only"):
                for dry in ([], ["--dry-run"]):
                    args = ["scrape_articles.py", "--input-zip", str(source),
                            "--output-dir", str(out), "--log-dir", str(root / "logs"),
                            "--output-zip", str(root / "output.zip"), "--clean-output",
                            "--body-mode", mode, *dry]
                    with patch.object(sys, "argv", args), patch.object(scraper, "MAX_STAGE1_TXT_BYTES", 1), patch.object(scraper, "fetch_one", side_effect=AssertionError("network")), patch.object(scraper, "fetch_index_one", side_effect=AssertionError("network")):
                        with self.assertRaisesRegex(ValueError, "累計"):
                            scraper.main()
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")


class ScraperReuseIntegrationTests(unittest.TestCase):
    def run_case(self, records, mode, expected_fetches, fetched=None):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.zip"
            with zipfile.ZipFile(source, "w") as zf:
                for i, record in enumerate(records):
                    zf.writestr(f"record{i}.txt", record)
            original = source.read_bytes()
            out = root / "out"
            output_zip = root / "result.zip"
            args = ["scrape_articles.py", "--input-zip", str(source), "--output-dir", str(out),
                    "--output-zip", str(output_zip), "--log-dir", str(root / "logs"),
                    "--body-mode", mode, "--min-chars", "10"]
            with patch.object(sys, "argv", args), patch.object(scraper, "fetch_one",
                      return_value=fetched if fetched is not None else scraper.FetchResult("https://example.org/article", True, BODY, "mock")) as fetch, patch.object(scraper, "fetch_index_one", side_effect=AssertionError("unexpected index request")):
                scraper.main()
                self.assertEqual(fetch.call_count, expected_fetches)
            self.assertEqual(source.read_bytes(), original)
            with zipfile.ZipFile(output_zip) as zf:
                rows = list(csv.DictReader(zf.read("抓取結果.csv").decode("utf-8-sig").splitlines()))
                files = [n for n in zf.namelist() if n.startswith("#T#[")]
                for name in files:
                    content = zf.read(name).decode("utf-8")
                    self.assertNotIn("AI SUMMARY", content)
                    self.assertNotIn("<<<", content)
                return rows, files

    def test_adaptive_reuses_and_preserves_classification_paths(self):
        rows, files = self.run_case([framed(), framed(header=HEADER.replace("Data Centers", "Water Demand"))], "adaptive", 0)
        self.assertEqual(len(files), 2)
        self.assertEqual({r["正文取得方式"] for r in rows}, {"Stage1Reuse"})
        self.assertTrue(all(r["正文SHA256"] and r["重用來源SHA256"] for r in rows))

    def test_mixed_reuses_and_fetches_missing(self):
        missing = framed("", "VERIFIED_ONLY", "否", HEADER.replace("/article", "/other"))
        rows, files = self.run_case([framed(), missing], "adaptive", 1)
        self.assertEqual(len(files), 2)
        self.assertEqual({r["正文取得方式"] for r in rows}, {"Stage1Reuse", "Stage2Crawler"})

    def test_reuse_only_does_not_fetch_missing(self):
        rows, files = self.run_case([framed("", "VERIFIED_ONLY", "否")], "reuse-only", 0)
        self.assertFalse(files)
        self.assertEqual(rows[0]["正文取得方式"], "NotFetched")

    def test_recrawl_mode(self):
        rows, files = self.run_case([framed()], "recrawl", 1)
        self.assertEqual(len(files), 1)
        self.assertEqual(rows[0]["正文取得方式"], "Stage2Crawler")


if __name__ == "__main__":
    unittest.main()
