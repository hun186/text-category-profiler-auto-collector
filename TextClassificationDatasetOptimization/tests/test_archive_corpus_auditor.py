"""Unit tests for strictly read-only archived corpus health and label alignment auditor."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from taxonomy_review import archive_corpus_auditor as aud
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE


def _write_baseline(root: Path, tree_rows: list[str], class_rows: list[str]) -> tuple[Path, Path]:
    base_dir = root / "baseline"
    base_dir.mkdir(parents=True, exist_ok=True)
    tree = base_dir / "2-1.TopicTree_old.csv"
    cls = base_dir / "2-2.ClassTable_old.csv"
    tree.write_text("#母類別,子類別,日期,關係,備註\n" + "\n".join(tree_rows) + "\n", encoding="utf-8")
    cls.write_text("ClassLabel,CT,Explanation,Notes\n" + "\n".join(class_rows) + "\n", encoding="utf-8")
    return tree, cls


def _write_valid_zip(path: Path, name: str = "#T#[Grid]/raw.txt", body: str = "raw") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, body)
    return path


def _make_clean_task(task_dir: Path, *, label: str = "Grid", article_text: str = "有效正文內容") -> None:
    s1 = task_dir / "1. task_解壓_除去文本元素據連結檔案"
    s1.mkdir(parents=True, exist_ok=True)
    (s1 / "新增邊.csv").write_text("#母類別,子類別,日期,關係,備註\n", encoding="utf-8")
    _write_valid_zip(task_dir / "2. task_爬文結果.zip", name=f"#T#[{label}]/raw.txt")
    s3 = task_dir / "3. task_清整結果"
    lbl_dir = s3 / f"#T#[{label}]"
    lbl_dir.mkdir(parents=True, exist_ok=True)
    (s3 / "文本清校處理紀錄.csv").write_text("action\nretain\n", encoding="utf-8")
    (lbl_dir / "article1.txt").write_text(article_text, encoding="utf-8")


class ArchiveCorpusAuditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.arch = self.root / "archive"
        self.arch.mkdir()
        self.tree, self.cls = _write_baseline(
            self.root,
            [
                "Energy,Grid,20261201,contains,",
                "Energy,NoMetaNode,20261201,contains,",
            ],
            [
                "Energy,能源,能源類別,",
                "Grid,電網,電網類別,",
            ],
        )

    def test_clean_nested_subdomain_task_and_informational_missing_classtable(self):
        task_dir = self.arch / "地緣政治" / "中東衝突" / "電網主題" / "20261201"
        _make_clean_task(task_dir, label="NoMetaNode")
        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        self.assertEqual(report["OverallStatus"], "HEALTHY")
        self.assertFalse(report["FilesModified"])
        self.assertFalse(report["LockFileCreated"])
        self.assertFalse(report["Approved"])
        s = report["Summary"]
        self.assertEqual(s["TaskCount"], 1)
        self.assertEqual(s["HealthyTaskCount"], 1)
        self.assertEqual(s["TotalArticles"], 1)
        self.assertEqual(s["CriticalFindingCount"], 0)
        self.assertEqual(s["WarningFindingCount"], 0)
        self.assertEqual(report["Tasks"][0]["Domain"], "地緣政治/中東衝突")
        self.assertEqual(report["Tasks"][0]["Topic"], "電網主題")
        self.assertEqual(report["Tasks"][0]["TaskDate"], "20261201")
        # Missing ClassTable is informational only and does not degrade HEALTHY.
        self.assertEqual(len(report["LabelAlignment"]["MissingClassTable"]), 1)
        self.assertEqual(report["LabelAlignment"]["MissingClassTable"][0]["ArchivedLabel"], "NoMetaNode")

    def test_stage1_link_subtree_leak_is_critical(self):
        task_dir = self.arch / "能源" / "主題A" / "20261202"
        _make_clean_task(task_dir, label="Grid")
        s1 = task_dir / "1. task_解壓_除去文本元素據連結檔案"
        (s1 / "文本元素據連結檔案" / "#T#[Grid]").mkdir(parents=True)
        (s1 / "#T#[Grid]").mkdir(parents=True)
        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        self.assertEqual(report["OverallStatus"], "CRITICAL_ISSUES")
        self.assertGreaterEqual(report["Summary"]["Stage1LinkLeakCount"], 2)
        self.assertEqual(report["Tasks"][0]["Status"], "CRITICAL")

    def test_label_case_mismatch_and_not_in_topictree(self):
        t1 = self.arch / "能源" / "主題1" / "20261203"
        _make_clean_task(t1, label="grid")  # case mismatch with Grid
        t2 = self.arch / "能源" / "主題2" / "20261204"
        _make_clean_task(t2, label="UnknownLabel")
        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        self.assertEqual(report["OverallStatus"], "CRITICAL_ISSUES")
        la = report["LabelAlignment"]
        self.assertEqual(len(la["CaseMismatches"]), 1)
        self.assertEqual(la["CaseMismatches"][0]["ArchivedLabel"], "grid")
        self.assertEqual(la["CaseMismatches"][0]["BaselineMatches"], ["Grid"])
        self.assertEqual(len(la["NotInTopicTree"]), 1)
        self.assertEqual(la["NotInTopicTree"][0]["ArchivedLabel"], "UnknownLabel")

    def test_stage2_stage3_structural_and_article_content_issues(self):
        t = self.arch / "能源" / "壞任務" / "20261205"
        s1 = t / "1. task_解壓_除去文本元素據連結檔案"
        s1.mkdir(parents=True)
        # Missing 新增邊.csv warning
        (t / "2. extracted_raw").mkdir()  # unexpected extracted dir
        (t / "2. corrupt_爬文結果.zip").write_bytes(b"not a zip")
        s3 = t / "3. task_清整結果"
        # Missing cleaning record warning
        (s3 / "#T#[Grid]" / "#T#[Energy]").mkdir(parents=True)  # nested label dir
        (s3 / "#T#[Grid]" / "blank.txt").write_text("   \n", encoding="utf-8")
        (s3 / "#T#[Grid]" / "nul.txt").write_bytes(b"abc\x00def")
        (s3 / "#T#[Grid]" / "bad_utf8.txt").write_bytes(b"\xff\xfe\x80")
        (s3 / "#T#[Energy]").mkdir(exist_ok=True)  # empty inner label dir

        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls, check_article_encoding=True,
        )
        kinds = report["Summary"]["FindingCountsByKind"]
        self.assertEqual(report["OverallStatus"], "CRITICAL_ISSUES")
        self.assertIn("STAGE1_MISSING_NEW_EDGES", kinds)
        self.assertIn("STAGE2_EXTRACTED_DIR_UNEXPECTED", kinds)
        self.assertIn("STAGE2_ZIP_INVALID", kinds)
        self.assertIn("STAGE3_MISSING_CLEANING_RECORD", kinds)
        self.assertIn("NESTED_LABEL_DIRECTORY", kinds)
        self.assertIn("EMPTY_LABEL_DIRECTORY", kinds)
        self.assertEqual(kinds.get("ARTICLE_EMPTY_OR_BLANK"), 1)
        self.assertEqual(kinds.get("ARTICLE_NUL_BYTE"), 1)
        self.assertEqual(kinds.get("ARTICLE_INVALID_UTF8"), 1)

        # With check_article_encoding=False, article content issues are skipped.
        report_skip = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls, check_article_encoding=False,
        )
        self.assertEqual(report_skip["Summary"]["ArticleContentIssueCount"], 0)

    def test_stage3_unlabelled_txt_and_missing_label_dirs_reported(self):
        # Legitimate Stage 3 report TXT files outside #T#[label] stay HEALTHY.
        t_ok = self.arch / "能源" / "正常報告" / "20261208"
        _make_clean_task(t_ok, label="Grid")
        s3_ok = t_ok / "3. task_清整結果"
        (s3_ok / "抓取摘要.txt").write_text("crawler summary", encoding="utf-8")
        (s3_ok / "文本清校摘要.txt").write_text("cleaning summary", encoding="utf-8")
        r_ok = aud.audit_archived_corpus(self.arch, base_tree=self.tree, base_class=self.cls)
        self.assertEqual(r_ok["OverallStatus"], "HEALTHY")
        self.assertEqual(r_ok["Summary"]["CriticalFindingCount"], 0)

        # Unlabelled invalid-UTF-8 TXT with zero #T#[label] dirs must be CRITICAL.
        t_lost = self.arch / "能源" / "遺失標籤" / "20261209"
        s1 = t_lost / "1. task_解壓_除去文本元素據連結檔案"
        s1.mkdir(parents=True)
        (s1 / "新增邊.csv").write_text("#母類別,子類別,日期,關係,備註\n", encoding="utf-8")
        _write_valid_zip(t_lost / "2. task_爬文結果.zip", name="#T#[Grid]/raw.txt")
        s3_lost = t_lost / "3. task_清整結果"
        s3_lost.mkdir(parents=True)
        (s3_lost / "文本清校處理紀錄.csv").write_text("action\nretain\n", encoding="utf-8")
        (s3_lost / "lost.txt").write_bytes(b"\xff\xfe\x80")

        # Empty Stage 3 dir with no #T#[label] dirs and no TXT files must also be CRITICAL.
        t_empty = self.arch / "能源" / "空清整" / "20261210"
        s1e = t_empty / "1. task_解壓_除去文本元素據連結檔案"
        s1e.mkdir(parents=True)
        (s1e / "新增邊.csv").write_text("#母類別,子類別,日期,關係,備註\n", encoding="utf-8")
        _write_valid_zip(t_empty / "2. task_爬文結果.zip", name="#T#[Grid]/raw.txt")
        s3_empty = t_empty / "3. task_清整結果"
        s3_empty.mkdir(parents=True)
        (s3_empty / "文本清校處理紀錄.csv").write_text("action\nretain\n", encoding="utf-8")

        r = aud.audit_archived_corpus(self.arch, base_tree=self.tree, base_class=self.cls, check_article_encoding=True)
        self.assertEqual(r["OverallStatus"], "CRITICAL_ISSUES")
        by_path = {t["RelativePath"]: t for t in r["Tasks"]}
        lost_task = by_path["能源/遺失標籤/20261209"]
        lost_kinds = {f["Kind"] for f in lost_task["Findings"]}
        self.assertEqual(lost_task["Status"], "CRITICAL")
        self.assertIn("STAGE3_UNLABELLED_TXT", lost_kinds)
        self.assertIn("STAGE3_NO_LABEL_DIRECTORIES", lost_kinds)
        self.assertIn("ARTICLE_INVALID_UTF8", lost_kinds)

        empty_task = by_path["能源/空清整/20261210"]
        empty_kinds = {f["Kind"] for f in empty_task["Findings"]}
        self.assertEqual(empty_task["Status"], "CRITICAL")
        self.assertIn("STAGE3_NO_LABEL_DIRECTORIES", empty_kinds)

        # Even when skipping encoding checks, structural Stage 3 findings persist.
        r_skip = aud.audit_archived_corpus(self.arch, base_tree=self.tree, base_class=self.cls, check_article_encoding=False)
        lost_skip_kinds = {
            f["Kind"] for f in {t["RelativePath"]: t for t in r_skip["Tasks"]}["能源/遺失標籤/20261209"]["Findings"]
        }
        self.assertIn("STAGE3_UNLABELLED_TXT", lost_skip_kinds)
        self.assertIn("STAGE3_NO_LABEL_DIRECTORIES", lost_skip_kinds)
        self.assertNotIn("ARTICLE_INVALID_UTF8", lost_skip_kinds)

    def test_unreadable_stage3_dir_and_entry_stat_error_reported(self):
        task_dir = self.arch / "能源" / "不可讀" / "20261211"
        _make_clean_task(task_dir, label="Grid")
        locked = task_dir / "3. task_清整結果" / "#T#[Grid]" / "locked_sub"
        locked.mkdir(parents=True)
        (locked / "hidden.txt").write_bytes(b"\xff\xfe\x80")
        real_scandir = os.scandir

        # Case 1: os.scandir raises PermissionError on nested Stage 3 subdir.
        def scandir_deny_locked(target):
            if Path(target) == locked:
                raise PermissionError("denied")
            return real_scandir(target)

        with mock.patch.object(aud.os, "scandir", side_effect=scandir_deny_locked):
            report = aud.audit_archived_corpus(
                self.arch, base_tree=self.tree, base_class=self.cls,
            )
        self.assertEqual(report["OverallStatus"], "WARNINGS_ONLY")
        task = report["Tasks"][0]
        self.assertEqual(task["Status"], "WARNING")
        unreadable = [f for f in task["Findings"] if f["Kind"] == "UNREADABLE_PATH_SKIPPED"]
        self.assertEqual(len(unreadable), 1)
        self.assertIn("locked_sub", unreadable[0]["Path"])

        # Case 2: entry.stat(follow_symlinks=False) raises PermissionError.
        class _DeniedEntry:
            def __init__(self, wrapped):
                self._wrapped = wrapped
                self.name = wrapped.name
                self.path = wrapped.path

            def stat(self, *, follow_symlinks=False):
                raise PermissionError("stat denied")

        class _ProxyScandir:
            def __init__(self, inner):
                self._inner = inner

            def __enter__(self):
                entries = []
                for e in self._inner.__enter__():
                    if Path(e.path) == locked:
                        entries.append(_DeniedEntry(e))
                    else:
                        entries.append(e)
                return iter(entries)

            def __exit__(self, exc_type, exc, tb):
                return self._inner.__exit__(exc_type, exc, tb)

        def scandir_proxy_stat_err(target):
            if Path(target) == locked.parent:
                return _ProxyScandir(real_scandir(target))
            return real_scandir(target)

        with mock.patch.object(aud.os, "scandir", side_effect=scandir_proxy_stat_err):
            report2 = aud.audit_archived_corpus(
                self.arch, base_tree=self.tree, base_class=self.cls,
            )
        self.assertEqual(report2["OverallStatus"], "WARNINGS_ONLY")
        task2 = report2["Tasks"][0]
        self.assertEqual(task2["Status"], "WARNING")
        unreadable2 = [f for f in task2["Findings"] if f["Kind"] == "UNREADABLE_PATH_SKIPPED"]
        self.assertEqual(len(unreadable2), 1)
        self.assertIn("locked_sub", unreadable2[0]["Path"])

    def test_duplicate_label_dir_one_empty_reports_empty_directory(self):
        task_dir = self.arch / "能源" / "重複標籤" / "20261212"
        _make_clean_task(task_dir, label="Grid")
        empty_dup = task_dir / "3. task_清整結果" / "other-package" / "#T#[Grid]"
        empty_dup.mkdir(parents=True)

        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        self.assertEqual(report["OverallStatus"], "WARNINGS_ONLY")
        task = report["Tasks"][0]
        self.assertEqual(task["Status"], "WARNING")
        self.assertEqual(task["ArticleCount"], 1)
        empty_findings = [f for f in task["Findings"] if f["Kind"] == "EMPTY_LABEL_DIRECTORY"]
        self.assertEqual(len(empty_findings), 1)
        self.assertIn("other-package/#T#[Grid]", empty_findings[0]["Path"])

    def test_undated_legacy_label_dir_and_symlink_safety(self):
        legacy = self.arch / "舊分類" / "#T#[Grid]"
        legacy.mkdir(parents=True)
        (legacy / "legacy_doc.txt").write_text("歷史文章", encoding="utf-8")

        outside = self.root / "outside_dir"
        outside.mkdir()
        (outside / "secret.txt").write_text("outside", encoding="utf-8")
        has_symlink = False
        try:
            os.symlink(outside, self.arch / "sym_link_dir")
            has_symlink = True
        except (OSError, NotImplementedError):
            pass

        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        self.assertEqual(report["Summary"]["UndatedLegacyDirCount"], 1)
        self.assertEqual(report["UndatedLegacyDirs"][0]["Label"], "Grid")
        self.assertEqual(report["UndatedLegacyDirs"][0]["ArticleCount"], 1)
        if has_symlink:
            self.assertGreaterEqual(report["Summary"]["SymlinkSkippedCount"], 1)

    def test_render_audit_html_escapes_xss_and_never_includes_prose(self):
        secret_prose = "SUPER_SECRET_PROSE_TOKEN_98765"
        task_dir = self.arch / "Domain&1" / "Topic'2" / "20261206"
        _make_clean_task(task_dir, label="BadLabel&Co", article_text=secret_prose)
        report = aud.audit_archived_corpus(
            self.arch, base_tree=self.tree, base_class=self.cls,
        )
        # Inject angle-bracket XSS payloads directly into report fields so the
        # test also runs on Windows (where `<`/`>` are forbidden in paths).
        report["ArchiveRoot"] = r"C:\arch\<script>alert(1)</script>"
        report["Tasks"][0]["RelativePath"] = "Domain<script>/Topic&1/20261206"
        report["LabelAlignment"]["NotInTopicTree"][0]["ArchivedLabel"] = (
            "BadLabel<img src=x onerror=alert(1)>"
        )
        html_doc = aud.render_audit_html(report)
        self.assertNotIn(secret_prose, html_doc)
        self.assertNotIn("<script>", html_doc)
        self.assertNotIn("<img src=x", html_doc)
        self.assertIn("&lt;script&gt;", html_doc)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_doc)
        self.assertIn("Topic&amp;1", html_doc)

    def test_render_audit_html_and_text_include_legacy_and_root_findings(self):
        secret_prose = "LEGACY_SECRET_PROSE_424242"
        legacy = self.arch / "舊分類" / "#T#[Grid]"
        legacy.mkdir(parents=True)
        (legacy / "broken.txt").write_bytes(b"\xff\xfe\x80")
        (legacy / "ok.txt").write_text(secret_prose, encoding="utf-8")
        locked_root = self.arch / "locked_root_dir"
        locked_root.mkdir()
        real_scandir = os.scandir

        def scandir_deny_root(target):
            if Path(target) == locked_root:
                raise PermissionError("root denied")
            return real_scandir(target)

        with mock.patch.object(aud.os, "scandir", side_effect=scandir_deny_root):
            report = aud.audit_archived_corpus(
                self.arch, base_tree=self.tree, base_class=self.cls,
            )

        self.assertEqual(report["OverallStatus"], "CRITICAL_ISSUES")
        html_doc = aud.render_audit_html(report)
        text_doc = aud.format_audit_text(report)
        self.assertNotIn(secret_prose, html_doc)
        self.assertNotIn(secret_prose, text_doc)
        for token in (
            "ARTICLE_INVALID_UTF8",
            "舊分類/#T#[Grid]",
            "broken.txt",
            "UNREADABLE_PATH_SKIPPED",
            "locked_root_dir",
        ):
            self.assertIn(token, html_doc)
        for token in (
            "ARTICLE_INVALID_UTF8",
            "舊分類/#T#[Grid]",
            "UNREADABLE_PATH_SKIPPED",
            "locked_root_dir",
        ):
            self.assertIn(token, text_doc)

        # Ensure XSS payloads in RootFindings and UndatedLegacyDirs are escaped.
        report["RootFindings"][0]["Path"] = "root/<script>alert(1)</script>"
        report["RootFindings"][0]["Detail"] = "err<script>alert(2)</script>"
        report["UndatedLegacyDirs"][0]["RelativePath"] = "legacy/<script>alert(3)</script>"
        xss_html = aud.render_audit_html(report)
        self.assertNotIn("<script>", xss_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_html)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", xss_html)
        self.assertIn("&lt;script&gt;alert(3)&lt;/script&gt;", xss_html)

        # Blank/whitespace archive_root must fail closed instead of scanning CWD.
        with self.assertRaises(aud.ArchiveAuditError):
            aud._validate_plain_dir("")
        with self.assertRaises(aud.ArchiveAuditError):
            aud.audit_archived_corpus("   ", base_tree=self.tree, base_class=self.cls)

    def test_real_repo_archive_and_baseline_read_only_smoke(self):
        if not DEFAULT_ARCHIVE_ROOT.is_dir():
            self.skipTest("ChatGPT提供/ is not present in this checkout (e.g., sparse Hosted CI)")
        lock_file = DEFAULT_TREE.parent / ".atei-pair-writer.lock"
        existed_before = lock_file.exists()
        report = aud.audit_archived_corpus(
            DEFAULT_ARCHIVE_ROOT,
            base_tree=DEFAULT_TREE,
            base_class=DEFAULT_CSV,
            check_article_encoding=False,
        )
        self.assertEqual(lock_file.exists(), existed_before)
        self.assertFalse(report["FilesModified"])
        self.assertFalse(report["LockFileCreated"])
        self.assertGreater(report["Summary"]["TaskCount"], 0)
        self.assertGreater(report["Summary"]["TotalArticles"], 0)

    def test_cli_modes_and_error_exit_codes(self):
        task_dir = self.arch / "能源" / "主題" / "20261207"
        _make_clean_task(task_dir, label="Grid")

        out_json = io.StringIO()
        with redirect_stdout(out_json):
            rc = aud.main([
                "--archive-root", str(self.arch),
                "--base-tree", str(self.tree),
                "--base-class", str(self.cls),
                "--json",
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out_json.getvalue())["OverallStatus"], "HEALTHY")

        out_txt = io.StringIO()
        with redirect_stdout(out_txt):
            rc_t = aud.main([
                "--archive-root", str(self.arch),
                "--base-tree", str(self.tree),
                "--base-class", str(self.cls),
                "--skip-encoding-check",
            ])
        self.assertEqual(rc_t, 0)
        self.assertIn("歸檔語料健檢與基準標籤對齊報告（唯讀）", out_txt.getvalue())

        err1 = io.StringIO()
        with redirect_stderr(err1):
            rc_e1 = aud.main(["--base-tree", str(self.tree)])
        self.assertEqual(rc_e1, 2)

        err2 = io.StringIO()
        with redirect_stderr(err2):
            rc_e2 = aud.main([
                "--archive-root", str(self.root / "nonexistent"),
                "--base-tree", str(self.tree),
                "--base-class", str(self.cls),
            ])
        self.assertEqual(rc_e2, 2)


if __name__ == "__main__":
    unittest.main()
