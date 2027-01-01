"""Unit tests for strictly read-only task directory ZIP discovery and archive catalog."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from taxonomy_review import task_discovery as disc


def _write_zip(path: Path, members: dict[str, str | bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            zf.writestr(name, body)
    return path


def _stage1_members(*, extra: dict[str, str | bytes] | None = None) -> dict[str, str | bytes]:
    data: dict[str, str | bytes] = {
        "pkg/新增邊.csv": "#母類別,子類別,日期,關係,備註\nRoot,A,20261201,contains,\n",
        "pkg/README.md": "report",
        "pkg/文本元素據連結檔案/#T#[A]/url.txt": "https://example.invalid/a\n",
    }
    if extra:
        data.update(extra)
    return data


def _stage2_members(
    *,
    source_ref: str | None = "stage1_task.zip",
    report_body: str | None = "url,status\nhttps://example.invalid/a,ok\n",
    include_summary: bool = True,
    extra: dict[str, str | bytes] | None = None,
) -> dict[str, str | bytes]:
    data: dict[str, str | bytes] = {
        "#T#[A]/raw_article.txt": "raw body text",
    }
    if include_summary:
        summary = "抓取完成\n"
        if source_ref is not None:
            summary += f"來源元素據：{source_ref}\n"
        data["抓取摘要.txt"] = summary
    if report_body is not None:
        data["抓取結果.csv"] = report_body
    if extra:
        data.update(extra)
    return data


def _stage3_members(
    *,
    source_ref: str | None = "stage1_task.zip",
    report_body: str | None = "url,status\nhttps://example.invalid/a,ok\n",
    include_summary: bool = True,
    extra: dict[str, str | bytes] | None = None,
) -> dict[str, str | bytes]:
    data: dict[str, str | bytes] = {
        "#T#[A]/cleaned_article.txt": "cleaned body text",
        "文本清校處理紀錄.csv": "action\nretain\n",
        "文本清校摘要.txt": "summary",
    }
    if include_summary:
        summary = "抓取完成\n"
        if source_ref is not None:
            summary += f"來源元素據：{source_ref}\n"
        data["抓取摘要.txt"] = summary
    if report_body is not None:
        data["抓取結果.csv"] = report_body
    if extra:
        data.update(extra)
    return data


class ClassifyZipFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_stage1_with_labelled_link_subtree_is_classified_as_stage1(self):
        p = _write_zip(self.root / "1. task_a.zip", _stage1_members())
        res = disc.classify_zip_file(p)
        self.assertEqual(res["Role"], "Stage1")
        self.assertEqual(res["NormalizedBasename"], "task_a.zip")
        self.assertEqual(res["KeepCount"], 2)
        self.assertEqual(res["ExcludeCount"], 1)

    def test_stage2_with_and_without_crawler_records(self):
        p_with = _write_zip(
            self.root / "2. Article_Text_Package_20261201_120000_爬文結果.zip",
            _stage2_members(source_ref="1. task_a.zip"),
        )
        res = disc.classify_zip_file(p_with)
        self.assertEqual(res["Role"], "Stage2")
        self.assertEqual(res["PackageTimestamp"], "20261201_120000")
        self.assertIn("抓取摘要.txt", res["CrawlerRecords"])
        self.assertEqual(
            res["CrawlerRecords"]["抓取摘要.txt"][0]["SourceArchiveReferences"],
            ["1. task_a.zip"],
        )

        p_without = _write_zip(
            self.root / "raw_only.zip",
            _stage2_members(source_ref=None, report_body=None, include_summary=False),
        )
        res2 = disc.classify_zip_file(p_without)
        self.assertEqual(res2["Role"], "Stage2")
        self.assertEqual(res2["CrawlerRecords"], {})

    def test_stage3_classified_and_records_hashed(self):
        p = _write_zip(
            self.root / "3. Article_Text_Package_20261201_120000_Cleaned_清整結果.zip",
            _stage3_members(source_ref="task_a.zip"),
        )
        res = disc.classify_zip_file(p)
        self.assertEqual(res["Role"], "Stage3")
        self.assertEqual(res["PackageTimestamp"], "20261201_120000")
        self.assertIn("抓取結果.csv", res["CrawlerRecords"])
        self.assertEqual(len(res["CrawlerRecords"]["抓取結果.csv"][0]["Sha256"]), 64)

    def test_hybrid_zip_with_mixed_markers_is_ambiguous(self):
        p1 = _write_zip(
            self.root / "mixed_cleaning.zip",
            _stage1_members(extra={"文本清校處理紀錄.csv": "x"}),
        )
        self.assertEqual(disc.classify_zip_file(p1)["Role"], "AMBIGUOUS")

        p2 = _write_zip(
            self.root / "mixed_crawler.zip",
            _stage1_members(extra={"抓取摘要.txt": "x"}),
        )
        self.assertEqual(disc.classify_zip_file(p2)["Role"], "AMBIGUOUS")

    def test_unknown_and_invalid_zips(self):
        unknown = _write_zip(self.root / "random.zip", {"notes.txt": "hello"})
        self.assertEqual(disc.classify_zip_file(unknown)["Role"], "UNKNOWN")

        corrupt = self.root / "corrupt.zip"
        corrupt.write_bytes(b"not a zip file")
        self.assertEqual(disc.classify_zip_file(corrupt)["Role"], "INVALID")

        traversal = _write_zip(self.root / "traversal.zip", {"../escape.txt": "bad"})
        self.assertEqual(disc.classify_zip_file(traversal)["Role"], "INVALID")

        # CRC mismatch inside a crawler record fails closed as INVALID.
        bad_crc = _write_zip(self.root / "bad_crc.zip", _stage2_members())
        raw = bytearray(bad_crc.read_bytes())
        # Corrupt the CRC32 byte of 抓取摘要.txt in local header? Simpler: patch CRC in info.
        with zipfile.ZipFile(bad_crc, "r") as zf:
            summary_info = zf.getinfo("抓取摘要.txt")
        pos = summary_info.header_offset + 14
        raw[pos] ^= 0xFF
        bad_crc.write_bytes(bytes(raw))
        res = disc.classify_zip_file(bad_crc)
        self.assertEqual(res["Role"], "INVALID")

    def test_oversized_crawler_record_emits_warning_without_crashing(self):
        p = _write_zip(self.root / "oversized_summary.zip", _stage2_members())
        with patch.object(disc, "MAX_SUMMARY_READ_BYTES", 2):
            res = disc.classify_zip_file(p)
        self.assertEqual(res["Role"], "Stage2")
        self.assertTrue(res["CrawlerRecords"]["抓取摘要.txt"][0]["Oversized"])
        self.assertIn("CRAWLER_RECORD_EXCEEDS_BUDGET:抓取摘要.txt", res["Warnings"])


class DiscoverTaskDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _assert_readonly_flags(self, report: dict):
        self.assertEqual(report["SchemaVersion"], 1)
        self.assertEqual(report["Mode"], "READ_ONLY_TASK_DIRECTORY_DISCOVERY")
        self.assertFalse(report["SameTaskVerified"])
        self.assertFalse(report["PayloadIntegrityVerified"])
        self.assertFalse(report["Approved"])
        self.assertFalse(report["FilesModified"])
        self.assertFalse(report["LockFileCreated"])

    def test_unique_corroborated_triple(self):
        _write_zip(self.root / "1. task_alpha.zip", _stage1_members())
        _write_zip(
            self.root / "2. Article_Text_Package_20261201_100000_爬文結果.zip",
            _stage2_members(source_ref="task_alpha.zip"),
        )
        _write_zip(
            self.root / "3. Article_Text_Package_20261201_100000_Cleaned_清整結果.zip",
            _stage3_members(source_ref="task_alpha.zip"),
        )
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        report = disc.discover_task_directory(self.root)
        after = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.assertEqual(before, after)
        self._assert_readonly_flags(report)
        self.assertEqual(report["Status"], "UNIQUE_TRIPLE")
        rec = report["RecommendedBundle"]
        self.assertIsNotNone(rec)
        self.assertEqual(rec["Scope"], "FULL_THREE_STAGE")
        self.assertEqual(rec["CorrelationLevel"], "CORROBORATED")
        self.assertIn("SOURCE_ARCHIVE_NAME_MATCHES", rec["Signals"])

    def test_unique_uncorroborated_triple_still_recommends_with_disclosure(self):
        _write_zip(self.root / "s1.zip", _stage1_members())
        _write_zip(
            self.root / "s2.zip",
            _stage2_members(source_ref=None, report_body=None, include_summary=False),
        )
        _write_zip(
            self.root / "s3.zip",
            _stage3_members(source_ref=None, report_body=None, include_summary=False),
        )
        report = disc.discover_task_directory(self.root)
        self.assertEqual(report["Status"], "UNIQUE_TRIPLE")
        self.assertEqual(report["RecommendedBundle"]["CorrelationLevel"], "SOLE_UNCORROBORATED")

    def test_unique_stage1_and_stage2_and_stage1_only(self):
        _write_zip(self.root / "s1.zip", _stage1_members())
        report1 = disc.discover_task_directory(self.root)
        self.assertEqual(report1["Status"], "UNIQUE_STAGE1_ONLY")
        self.assertEqual(report1["RecommendedBundle"]["Scope"], "STAGE1_ONLY")
        self.assertIsNone(report1["RecommendedBundle"]["Stage2"])

        _write_zip(self.root / "s2.zip", _stage2_members(source_ref="s1.zip"))
        report2 = disc.discover_task_directory(self.root)
        self.assertEqual(report2["Status"], "UNIQUE_STAGE1_AND_STAGE2")
        self.assertEqual(report2["RecommendedBundle"]["Scope"], "STAGE1_AND_STAGE2")
        self.assertEqual(report2["RecommendedBundle"]["CorrelationLevel"], "CORROBORATED")
        self.assertIsNone(report2["RecommendedBundle"]["Stage3"])

    def test_mismatch_cases_block_auto_recommendation(self):
        # Case 1: Stage 2 source ref disagrees with Stage 1 name.
        d1 = self.root / "src_mismatch"
        d1.mkdir()
        _write_zip(d1 / "task_real.zip", _stage1_members())
        _write_zip(d1 / "s2.zip", _stage2_members(source_ref="task_other.zip"))
        _write_zip(d1 / "s3.zip", _stage3_members(source_ref="task_other.zip"))
        r1 = disc.discover_task_directory(d1)
        self.assertEqual(r1["Status"], "MISMATCH_REVIEW_REQUIRED")
        self.assertIsNone(r1["RecommendedBundle"])

        # Case 2: Stage 2/3 crawler record hash disagrees.
        d2 = self.root / "hash_mismatch"
        d2.mkdir()
        _write_zip(d2 / "task_a.zip", _stage1_members())
        _write_zip(d2 / "s2.zip", _stage2_members(source_ref="task_a.zip", report_body="url\nhttps://a/\n"))
        _write_zip(d2 / "s3.zip", _stage3_members(source_ref="task_a.zip", report_body="url\nhttps://b/\n"))
        r2 = disc.discover_task_directory(d2)
        self.assertEqual(r2["Status"], "MISMATCH_REVIEW_REQUIRED")
        self.assertIsNone(r2["RecommendedBundle"])

        # Case 3: Package timestamps disagree.
        d3 = self.root / "stamp_mismatch"
        d3.mkdir()
        _write_zip(d3 / "task_a.zip", _stage1_members())
        _write_zip(
            d3 / "2. Article_Text_Package_20261201_100000_爬文結果.zip",
            _stage2_members(source_ref="task_a.zip"),
        )
        _write_zip(
            d3 / "3. Article_Text_Package_20261202_100000_Cleaned_清整結果.zip",
            _stage3_members(source_ref="task_a.zip"),
        )
        r3 = disc.discover_task_directory(d3)
        self.assertEqual(r3["Status"], "MISMATCH_REVIEW_REQUIRED")
        self.assertIsNone(r3["RecommendedBundle"])

    def test_multiple_tasks_correlates_without_auto_recommendation(self):
        _write_zip(self.root / "1. task_a.zip", _stage1_members())
        _write_zip(
            self.root / "2. Article_Text_Package_20261201_100000_爬文結果.zip",
            _stage2_members(source_ref="task_a.zip", report_body="task=a\n"),
        )
        _write_zip(
            self.root / "3. Article_Text_Package_20261201_100000_Cleaned_清整結果.zip",
            _stage3_members(source_ref="task_a.zip", report_body="task=a\n"),
        )
        _write_zip(self.root / "1. task_b.zip", _stage1_members())
        _write_zip(
            self.root / "2. Article_Text_Package_20261202_100000_爬文結果.zip",
            _stage2_members(source_ref="task_b.zip", report_body="task=b\n"),
        )
        _write_zip(
            self.root / "3. Article_Text_Package_20261202_100000_Cleaned_清整結果.zip",
            _stage3_members(source_ref="task_b.zip", report_body="task=b\n"),
        )
        report = disc.discover_task_directory(self.root)
        self.assertEqual(report["Status"], "MULTIPLE_CANDIDATES")
        self.assertIsNone(report["RecommendedBundle"])
        self.assertEqual(len(report["CandidateBundles"]), 2)
        for bundle in report["CandidateBundles"]:
            self.assertEqual(bundle["Scope"], "FULL_THREE_STAGE")
            self.assertEqual(bundle["CorrelationLevel"], "CORROBORATED")
        names = [Path(b["Stage1"]).name for b in report["CandidateBundles"]]
        self.assertEqual(names, ["1. task_a.zip", "1. task_b.zip"])

    def test_uncorroborated_multiple_stage2_zips_all_remain_selectable(self):
        d = self.root / "two_uncorr_s2"
        d.mkdir()
        _write_zip(d / "1. task.zip", _stage1_members())
        _write_zip(d / "s2_a.zip", _stage2_members(source_ref=None, report_body=None, include_summary=False))
        _write_zip(d / "s2_b.zip", _stage2_members(source_ref=None, report_body=None, include_summary=False))
        report = disc.discover_task_directory(d)
        self.assertEqual(report["Status"], "MULTIPLE_CANDIDATES")
        self.assertIsNone(report["RecommendedBundle"])
        self.assertFalse(report["CandidateBundlesTruncated"])
        pairs = [(Path(b["Stage1"]).name, Path(b["Stage2"]).name, b["Stage3"]) for b in report["CandidateBundles"]]
        self.assertEqual(pairs, [("1. task.zip", "s2_a.zip", None), ("1. task.zip", "s2_b.zip", None)])
        for bundle in report["CandidateBundles"]:
            self.assertEqual(bundle["Scope"], "STAGE1_AND_STAGE2")
            self.assertEqual(bundle["CorrelationLevel"], "SOLE_UNCORROBORATED")

    def test_multiple_corroborated_stage3_revisions_all_preserved(self):
        d = self.root / "multi_corr_s3"
        d.mkdir()
        _write_zip(d / "1. task.zip", _stage1_members())
        _write_zip(d / "s2.zip", _stage2_members(source_ref="task.zip", report_body="same=1\n"))
        _write_zip(d / "s3_a.zip", _stage3_members(source_ref="task.zip", report_body="same=1\n"))
        _write_zip(d / "s3_b.zip", _stage3_members(source_ref="task.zip", report_body="same=1\n"))
        report = disc.discover_task_directory(d)
        self.assertEqual(report["Status"], "MULTIPLE_CANDIDATES")
        self.assertIsNone(report["RecommendedBundle"])
        triples = [
            (Path(b["Stage1"]).name, Path(b["Stage2"]).name, Path(b["Stage3"]).name)
            for b in report["CandidateBundles"]
        ]
        self.assertEqual(
            triples,
            [("1. task.zip", "s2.zip", "s3_a.zip"), ("1. task.zip", "s2.zip", "s3_b.zip")],
        )
        for bundle in report["CandidateBundles"]:
            self.assertEqual(bundle["CorrelationLevel"], "CORROBORATED")

    def test_uncovered_mismatched_stage3_remains_selectable_with_warning(self):
        d = self.root / "corr_and_mismatch_s3"
        d.mkdir()
        _write_zip(d / "1. task.zip", _stage1_members())
        _write_zip(d / "s2.zip", _stage2_members(source_ref="task.zip", report_body="same=1\n"))
        _write_zip(d / "s3_match.zip", _stage3_members(source_ref="task.zip", report_body="same=1\n"))
        _write_zip(d / "s3_mismatch.zip", _stage3_members(source_ref="task.zip", report_body="different=2\n"))
        report = disc.discover_task_directory(d)
        self.assertEqual(report["Status"], "MULTIPLE_CANDIDATES")
        self.assertIsNone(report["RecommendedBundle"])
        self.assertEqual(len(report["CandidateBundles"]), 2)
        first, second = report["CandidateBundles"]
        self.assertEqual(Path(first["Stage3"]).name, "s3_match.zip")
        self.assertEqual(first["CorrelationLevel"], "CORROBORATED")
        self.assertEqual(Path(second["Stage3"]).name, "s3_mismatch.zip")
        self.assertEqual(second["CorrelationLevel"], "MISMATCH_WARNING")
        self.assertTrue(any("CRAWLER_RECORD_CONTENT_DIFFERS" in w for w in second["Warnings"]))

    def test_candidate_bundles_truncation_cap_and_formatter_warning(self):
        d = self.root / "bundle_cap"
        d.mkdir()
        _write_zip(d / "1. task.zip", _stage1_members())
        for name in ("s2_a.zip", "s2_b.zip", "s2_c.zip"):
            _write_zip(d / name, _stage2_members(source_ref=None, report_body=None, include_summary=False))
        with patch.object(disc, "MAX_CANDIDATE_BUNDLES", 2):
            report = disc.discover_task_directory(d)
            text = disc.format_discovery_text(report)
        self.assertTrue(report["CandidateBundlesTruncated"])
        self.assertEqual(len(report["CandidateBundles"]), 2)
        self.assertIn("候選組合已達上限（2 組）", text)

    def test_ambiguous_empty_and_stage1_missing_statuses(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(disc.discover_task_directory(empty)["Status"], "NO_TASK_ZIPS_FOUND")

        only_s2 = self.root / "only_s2"
        only_s2.mkdir()
        _write_zip(only_s2 / "s2.zip", _stage2_members(source_ref=None))
        self.assertEqual(disc.discover_task_directory(only_s2)["Status"], "STAGE1_MISSING")

        ambig = self.root / "ambig"
        ambig.mkdir()
        _write_zip(ambig / "s1.zip", _stage1_members())
        _write_zip(ambig / "mixed.zip", _stage1_members(extra={"文本清校處理紀錄.csv": "x"}))
        r_ambig = disc.discover_task_directory(ambig)
        self.assertEqual(r_ambig["Status"], "AMBIGUOUS_CANDIDATES")
        self.assertIsNone(r_ambig["RecommendedBundle"])

    def test_symlink_is_skipped_and_cli_works(self):
        target = _write_zip(self.root / "elsewhere_target.zip", _stage2_members(source_ref="task_a.zip"))
        scan_dir = self.root / "scan"
        scan_dir.mkdir()
        _write_zip(scan_dir / "1. task_a.zip", _stage1_members())
        try:
            os.symlink(target, scan_dir / "link_stage2.zip")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this platform")

        report = disc.discover_task_directory(scan_dir)
        self.assertEqual(report["Status"], "UNIQUE_STAGE1_ONLY")
        self.assertEqual(len(report["SkippedEntries"]), 1)
        self.assertEqual(report["SkippedEntries"][0]["Kind"], "SYMLINK_OR_REPARSE_SKIPPED")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = disc.main(["--dir", str(scan_dir), "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["Status"], "UNIQUE_STAGE1_ONLY")

        txt_buf = io.StringIO()
        with redirect_stdout(txt_buf):
            rc_txt = disc.main(["--dir", str(scan_dir)])
        self.assertEqual(rc_txt, 0)
        self.assertIn("尚未驗證完整 payload 或任務身分", txt_buf.getvalue())

        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc_err = disc.main(["--dir", str(self.root / "missing_dir")])
        self.assertEqual(rc_err, 2)


class ArchiveCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_lists_domains_and_topics_sorted_excluding_labels_and_dates(self):
        arch = self.root / "archive"
        (arch / "國際經濟" / "主題B" / "20261201").mkdir(parents=True)
        (arch / "國際經濟" / "主題A").mkdir(parents=True)
        (arch / "國際經濟" / "20261202").mkdir(parents=True)
        (arch / "國際經濟" / "#T#[Bad]").mkdir(parents=True)
        (arch / "能源安全" / "電網韌性").mkdir(parents=True)
        (arch / "20261203").mkdir(parents=True)
        (arch / "#T#[RootLabel]").mkdir(parents=True)
        (arch / "readme.txt").write_text("file", encoding="utf-8")

        real_outside = self.root / "outside"
        real_outside.mkdir()
        try:
            os.symlink(real_outside, arch / "symlink_domain")
        except (OSError, NotImplementedError):
            pass

        catalog = disc.list_archive_domains_and_topics(arch)
        self.assertIsNone(catalog["Error"])
        self.assertFalse(catalog["FilesModified"])
        self.assertFalse(catalog["Truncated"])
        self.assertEqual(catalog["Domains"], ["國際經濟", "能源安全"])
        self.assertEqual(catalog["TopicsByDomain"]["國際經濟"], ["主題A", "主題B"])
        self.assertEqual(catalog["TopicsByDomain"]["能源安全"], ["電網韌性"])

    def test_missing_archive_root_returns_empty_without_creating(self):
        missing = self.root / "does_not_exist"
        catalog = disc.list_archive_domains_and_topics(missing)
        self.assertFalse(missing.exists())
        self.assertEqual(catalog["Domains"], [])
        self.assertEqual(catalog["TopicsByDomain"], {})
        self.assertIsNotNone(catalog["Error"])
        self.assertFalse(catalog["FilesModified"])


if __name__ == "__main__":
    unittest.main()
