import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from taxonomy_review import archive_staging as staging
from taxonomy_review import kpi_report
from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE


def _write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.write_bytes(buf.getvalue().encode("utf-8-sig"))


def _build_synthetic_workspace(root):
    archive_root = root / "archive"
    archive_root.mkdir()
    base_dir = root / "baseline"
    base_dir.mkdir()

    base_tree = base_dir / "2-1.TopicTree_old.csv"
    base_class = base_dir / "2-2.ClassTable_old.csv"
    _write_csv(
        base_tree,
        ["#母類別", "子類別", "日期", "關係", "備註"],
        [
            ["Root", "Finance", "20261001", "contains", ""],
            ["Finance", "Private Credit", "20261130", "contains", ""],
            ["Root", "Sports", "20261105", "contains", ""],
        ],
    )
    _write_csv(
        base_class,
        ["ClassLabel", "CT", "Explanation", "Notes"],
        [
            ["Finance", "金融", "金融領域", ""],
            ["Private Credit", "私募信貸", "私募信貸", ""],
            ["Sports", "體育", "體育領域", ""],
        ],
    )

    # Task 1: older task (20261015) without ClassTable_新增條目.csv (fallback to 新增邊 child count).
    t1 = archive_root / "金融" / "傳統債市" / "20261015"
    _write_csv(
        t1 / "1. 傳統債市_解壓_除去文本元素據連結檔案" / "新增邊.csv",
        ["#母類別", "子類別", "日期", "關係", "備註"],
        [
            ["Finance", "Bond Risk", "20261015", "contains", ""],
            ["Finance", "Yield Curve", "20261015", "contains", ""],
            ["Root", "Yield Curve", "20261015", "related", ""],
        ],
    )
    # Stage 1 link subtrees MUST NOT be counted as cleaned articles!
    link_file = t1 / "1. 傳統債市_解壓_除去文本元素據連結檔案" / "文本元素據連結檔案" / "#T#[Bond Risk]" / "link.txt"
    link_file.parent.mkdir(parents=True, exist_ok=True)
    link_file.write_text("https://example.com", encoding="utf-8")
    # Stage 2 raw ZIP MUST NOT be counted!
    (t1 / "2. Article_Text_Package_20261015_爬文結果.zip").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    # Stage 3 cleaned articles MUST be counted!
    for idx in range(3):
        p = t1 / "3. Article_Text_Package_20261015_Cleaned_清整結果" / "#T#[Bond Risk]" / f"a{idx}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("cleaned prose", encoding="utf-8")

    # Task 2: nested multi-level sub-domain (20261105) with ClassTable_新增條目.csv.
    t2 = archive_root / "體育" / "國際運動會" / "青年奧運會" / "2026年達卡青年奧運會" / "20261105"
    _write_csv(
        t2 / "1. Dakar_解壓_除去文本元素據連結檔案" / "新增邊.csv",
        ["#母類別", "子類別", "日期", "關係", "備註"],
        [
            ["Sports", "Dakar 2026", "20261105", "contains", ""],
            ["Dakar 2026", "Dakar Venues", "20261105", "contains", ""],
        ],
    )
    _write_csv(
        t2 / "1. Dakar_解壓_除去文本元素據連結檔案" / "ClassTable_新增條目.csv",
        ["ClassLabel", "CT", "Explanation", "Notes"],
        [
            ["Dakar 2026", "2026達卡青奧", "青奧主類", ""],
            ["Dakar Venues", "達卡場館", "場館", ""],
            ["Dakar Legacy", "青奧遺產", "額外條目", ""],
        ],
    )
    for idx in range(2):
        p = t2 / "3. Cleaned" / "#T#[Dakar 2026]" / f"b{idx}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("cleaned prose", encoding="utf-8")

    # Task 3: formula-injection-like topic name in 20261130 + mixed undated legacy dir in same domain.
    t3 = archive_root / "金融" / "=FormulaTopic" / "20261130"
    _write_csv(
        t3 / "1. Stage1" / "新增邊.csv",
        ["#母類別", "子類別", "日期", "關係", "備註"],
        [["Finance", "Private Credit", "20261130", "contains", ""]],
    )
    _write_csv(
        t3 / "1. Stage1" / "ClassTable_新增條目.csv",
        ["ClassLabel", "CT", "Explanation", "Notes"],
        [["Private Credit", "私募信貸", "私募信貸", ""]],
    )
    p3 = t3 / "3. Cleaned" / "#T#[Private Credit]" / "c0.txt"
    p3.parent.mkdir(parents=True, exist_ok=True)
    p3.write_text("cleaned prose", encoding="utf-8")

    # Undated legacy folder under the SAME domain ("金融") — must NOT shadow dated siblings!
    legacy = archive_root / "金融" / "#T#[Legacy Finance]" / "old.txt"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("legacy prose", encoding="utf-8")

    return archive_root, base_tree, base_class


class KpiReportTests(unittest.TestCase):
    def test_archive_scan_nested_domains_excludes_stage1_links_and_computes_cumulatives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_root, base_tree, base_class = _build_synthetic_workspace(root)
            before_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))

            report = kpi_report.build_kpi_report(
                archive_root, base_tree=base_tree, base_class=base_class
            )

            self.assertFalse(report["FilesModified"])
            self.assertFalse(report["Approved"])
            # Strictly read-only: zero files created or modified.
            after_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
            self.assertEqual(before_files, after_files)

            totals = report["Totals"]
            self.assertEqual(totals["TotalTasks"], 3)
            self.assertEqual(totals["TotalDomains"], 2)
            self.assertEqual(totals["TotalTopics"], 3)
            # Task 1: 2 distinct child labels from 新增邊 (no ClassTable CSV)
            # Task 2: 3 entries from ClassTable_新增條目
            # Task 3: 1 entry from ClassTable_新增條目
            self.assertEqual(totals["TotalAddedNewCategories"], 6)
            self.assertEqual(totals["TotalAddedEdges"], 6)
            # Articles: 3 + 2 + 1 = 6 (Stage 1 link.txt excluded; undated legacy counted separately)
            self.assertEqual(totals["TotalCleanedArticles"], 6)
            self.assertEqual(totals["UndatedLegacyFolders"], 1)
            self.assertEqual(totals["UndatedLegacyArticles"], 1)
            self.assertEqual(totals["TotalBaselineGraphNodes"], 4)
            self.assertEqual(totals["TotalBaselineTopicTreeEdges"], 3)
            self.assertEqual(totals["TotalBaselineClassTableEntries"], 3)

            # Verify nested topic path preserved.
            t2 = next(t for t in report["Tasks"] if t["TaskDate"] == "20261105")
            self.assertEqual(t2["Domain"], "體育")
            self.assertEqual(t2["Topic"], "國際運動會/青年奧運會/2026年達卡青年奧運會")
            self.assertEqual(t2["CategoryCountSource"], "CLASS_TABLE_CSV")

            t1 = next(t for t in report["Tasks"] if t["TaskDate"] == "20261015")
            self.assertEqual(t1["CategoryCountSource"], "NEW_EDGES_CHILDREN")
            self.assertTrue(t1["HasStage2Zip"])

            # Verify monthly cumulative progression.
            self.assertEqual([m["Month"] for m in report["ByMonth"]], ["2026-10", "2026-11"])
            self.assertEqual(report["ByMonth"][0]["CumulativeTasks"], 1)
            self.assertEqual(report["ByMonth"][0]["CumulativeAddedCategories"], 2)
            self.assertEqual(report["ByMonth"][0]["CumulativeCleanedArticles"], 3)
            self.assertEqual(report["ByMonth"][1]["CumulativeTasks"], 3)
            self.assertEqual(report["ByMonth"][1]["CumulativeAddedCategories"], 6)
            self.assertEqual(report["ByMonth"][1]["CumulativeCleanedArticles"], 6)

            # Verify CSV UTF-8-SIG + formula-injection neutralization.
            csv_bytes = kpi_report.render_kpi_csv(report)
            self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
            rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"), newline="")))
            self.assertEqual(len(rows), 4)  # header + 3 tasks
            formula_row = rows[3]
            self.assertEqual(formula_row[3], "'=FormulaTopic")
            self.assertEqual(formula_row[8], "3")  # CumulativeTasks
            self.assertEqual(formula_row[9], "6")  # CumulativeAddedCategories
            self.assertEqual(formula_row[10], "6")  # CumulativeCleanedArticles

            # Verify Markdown report includes all requested sections.
            md = kpi_report.render_kpi_markdown(report)
            self.assertIn("月份統計與累積趨勢", md)
            self.assertIn("領域別統計", md)
            self.assertIn("逐次任務持久化清單", md)
            self.assertIn("未標記日期之既有遺留資料夾", md)

    def test_append_only_ledger_isolation_idempotency_tamper_and_deduplicated_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_root, base_tree, base_class = _build_synthetic_workspace(root)
            scan_root = root / "training_corpus"
            scan_root.mkdir()
            ledger_dir = root / "isolated_ledger"
            ledger_dir.mkdir()

            # Ledger inside archive_root or training_scan_roots MUST fail closed.
            with self.assertRaises(staging.StagingError):
                kpi_report.append_kpi_ledger_entry(
                    archive_root,
                    training_scan_roots=[scan_root],
                    archive_root=archive_root,
                    domain="金融",
                    topic="傳統債市",
                    task_date="20261015",
                    added_edges=3,
                    added_new_categories=2,
                    cleaned_articles=3,
                )
            with self.assertRaises(staging.StagingError):
                kpi_report.append_kpi_ledger_entry(
                    scan_root,
                    training_scan_roots=[scan_root],
                    archive_root=archive_root,
                    domain="金融",
                    topic="傳統債市",
                    task_date="20261015",
                    added_edges=3,
                    added_new_categories=2,
                    cleaned_articles=3,
                )

            # Append overlapping task (same key as Task 1 in archive) + new ledger-only task.
            res1 = kpi_report.append_kpi_ledger_entry(
                ledger_dir,
                training_scan_roots=[scan_root],
                archive_root=archive_root,
                domain="金融",
                topic="傳統債市",
                task_date="20261015",
                added_edges=3,
                added_new_categories=2,
                cleaned_articles=5,  # Intentionally differs from archive's 3 to test warning
                covered_labels=["Bond Risk"],
                notes="formal commit record",
            )
            self.assertTrue(res1["Appended"])
            self.assertEqual(res1["Entry"]["Sequence"], 1)

            # Exact replay is idempotent no-op.
            replay = kpi_report.append_kpi_ledger_entry(
                ledger_dir,
                training_scan_roots=[scan_root],
                archive_root=archive_root,
                domain="金融",
                topic="傳統債市",
                task_date="20261015",
                added_edges=3,
                added_new_categories=2,
                cleaned_articles=5,
                covered_labels=["Bond Risk"],
                notes="formal commit record",
            )
            self.assertFalse(replay["Appended"])
            self.assertTrue(replay["IdempotentReplay"])
            self.assertEqual(replay["LedgerId"], res1["LedgerId"])

            # Conflicting payload for existing key fails closed.
            with self.assertRaises(kpi_report.KpiLedgerError):
                kpi_report.append_kpi_ledger_entry(
                    ledger_dir,
                    training_scan_roots=[scan_root],
                    archive_root=archive_root,
                    domain="金融",
                    topic="傳統債市",
                    task_date="20261015",
                    added_edges=99,
                    added_new_categories=2,
                    cleaned_articles=5,
                )

            # Second task only in ledger.
            res2 = kpi_report.append_kpi_ledger_entry(
                ledger_dir,
                training_scan_roots=[scan_root],
                archive_root=archive_root,
                domain="能源安全",
                topic="AI資料中心資源需求",
                task_date="20261204",
                added_edges=15,
                added_new_categories=10,
                cleaned_articles=42,
                covered_labels=["AI And Data Center Resource Demand"],
            )
            self.assertTrue(res2["Appended"])
            self.assertEqual(res2["Entry"]["Sequence"], 2)

            # Merged report deduplicates Task 1 (3 archive + 1 ledger-only = 4 total, NOT 5!).
            ledger_file = ledger_dir / kpi_report.LEDGER_FILENAME
            merged = kpi_report.build_kpi_report(
                archive_root,
                base_tree=base_tree,
                base_class=base_class,
                ledger_path=ledger_file,
            )
            self.assertEqual(merged["Totals"]["TotalTasks"], 4)
            # Articles: Task1(ledger 5) + Task2(2) + Task3(1) + Task4(42) = 50
            self.assertEqual(merged["Totals"]["TotalCleanedArticles"], 50)
            sources = {(t["Domain"], t["Topic"], t["TaskDate"]): t["Source"] for t in merged["Tasks"]}
            self.assertEqual(sources[("金融", "傳統債市", "20261015")], "LEDGER+ARCHIVE")
            self.assertEqual(sources[("能源安全", "AI資料中心資源需求", "20261204")], "LEDGER")
            self.assertEqual(sources[("金融", "=FormulaTopic", "20261130")], "ARCHIVE_SCAN")
            self.assertTrue(any("帳本與歸檔篇數差異" in w for w in merged["Warnings"]))

            # Tampering with ledger fails closed.
            tampered = json.loads(ledger_file.read_text(encoding="utf-8"))
            tampered["State"]["Entries"][0]["CleanedArticles"] = 999
            ledger_file.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaises(kpi_report.KpiLedgerError):
                kpi_report.read_kpi_ledger(ledger_file)

    def test_real_repo_readonly_cli_smoke(self):
        before_tree = DEFAULT_TREE.read_bytes()
        before_class = DEFAULT_CSV.read_bytes()
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = kpi_report.main([
                "--archive-root", str(DEFAULT_ARCHIVE_ROOT),
                "--base-tree", str(DEFAULT_TREE),
                "--base-class", str(DEFAULT_CSV),
                "--format", "json",
            ])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertFalse(parsed["FilesModified"])
        self.assertGreater(parsed["Totals"]["TotalBaselineTopicTreeEdges"], 0)
        self.assertGreater(parsed["Totals"]["TotalBaselineClassTableEntries"], 0)
        if DEFAULT_ARCHIVE_ROOT.is_dir():
            self.assertGreater(parsed["Totals"]["TotalTasks"], 0)
            self.assertGreater(parsed["Totals"]["TotalCleanedArticles"], 0)
        else:
            # Sparse CI checkouts omit ChatGPT提供/; scanner must still succeed read-only with a warning.
            self.assertEqual(parsed["Totals"]["TotalTasks"], 0)
            self.assertTrue(any("歸檔根目錄不存在" in w for w in parsed["Warnings"]))
        self.assertEqual(DEFAULT_TREE.read_bytes(), before_tree)
        self.assertEqual(DEFAULT_CSV.read_bytes(), before_class)

    def test_export_destination_blocks_protected_archive_and_baseline_via_gui_callbacks(self):
        import sys
        import types

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_root, base_tree, base_class = _build_synthetic_workspace(root)
            archived_csv = (
                archive_root / "金融" / "傳統債市" / "20261015"
                / "1. 傳統債市_解壓_除去文本元素據連結檔案" / "新增邊.csv"
            )
            original_bytes = archived_csv.read_bytes()

            # Direct helper rejects archive files, baseline dir, and default repo dirs.
            for forbidden in (
                archived_csv,
                archive_root / "report.md",
                base_tree,
                base_class,
                base_tree.parent / "other.csv",
                DEFAULT_ARCHIVE_ROOT / "kpi.csv",
                DEFAULT_TREE,
            ):
                with self.assertRaises(kpi_report.KpiReportError):
                    kpi_report.validate_export_destination(
                        forbidden,
                        archive_root=archive_root,
                        base_tree=base_tree,
                        base_class=base_class,
                    )

            # Safe external export path succeeds.
            safe_csv = root / "exports" / "kpi.csv"
            safe_csv.parent.mkdir()
            self.assertEqual(
                kpi_report.validate_export_destination(
                    safe_csv,
                    archive_root=archive_root,
                    base_tree=base_tree,
                    base_class=base_class,
                ),
                safe_csv.resolve(),
            )

            # Exercise actual open_kpi_window CSV and Markdown export callbacks headlessly.
            button_commands = {}
            errors = []
            infos = []
            chosen_target = [str(archived_csv)]

            class FakeWidget:
                def __init__(self, *args, **kwargs):
                    text = kwargs.get("text")
                    cmd = kwargs.get("command")
                    if text and cmd is not None:
                        button_commands[text] = cmd

                def title(self, *_a, **_kw): pass
                def geometry(self, *_a, **_kw): pass
                def minsize(self, *_a, **_kw): pass
                def columnconfigure(self, *_a, **_kw): pass
                def rowconfigure(self, *_a, **_kw): pass
                def grid(self, *_a, **_kw): pass
                def pack(self, *_a, **_kw): pass
                def configure(self, *_a, **_kw): pass
                def bind(self, *_a, **_kw): pass
                def insert(self, *_a, **_kw): pass
                def add_command(self, *_a, **_kw): pass
                def add_separator(self, *_a, **_kw): pass
                def xview(self, *_a, **_kw): pass
                def yview(self, *_a, **_kw): pass
                def set(self, *_a, **_kw): pass
                def heading(self, *_a, **_kw): pass
                def column(self, *_a, **_kw): pass
                def tag_configure(self, *_a, **_kw): pass
                def add(self, *_a, **_kw): pass

            fake_tk = types.ModuleType("tkinter")
            fake_tk.TclError = Exception
            for name in ("Toplevel", "Text", "Menu", "StringVar"):
                setattr(fake_tk, name, FakeWidget)

            fake_ttk = types.ModuleType("tkinter.ttk")
            for name in ("Frame", "Label", "Scrollbar", "Button", "Notebook", "Treeview", "Style"):
                setattr(fake_ttk, name, FakeWidget)

            fake_fd = types.ModuleType("tkinter.filedialog")
            fake_fd.asksaveasfilename = lambda **_kw: chosen_target[0]
            fake_mb = types.ModuleType("tkinter.messagebox")
            fake_mb.showerror = lambda title, msg, **_kw: errors.append((title, msg))
            fake_mb.showinfo = lambda title, msg, **_kw: infos.append((title, msg))
            fake_tk.ttk = fake_ttk
            fake_tk.filedialog = fake_fd
            fake_tk.messagebox = fake_mb

            browser_payloads = []
            with patch.dict(sys.modules, {
                "tkinter": fake_tk,
                "tkinter.ttk": fake_ttk,
                "tkinter.filedialog": fake_fd,
                "tkinter.messagebox": fake_mb,
            }), patch.object(
                kpi_report, "open_html_in_browser",
                side_effect=lambda body: (browser_payloads.append(body), "http://127.0.0.1:9999/view/tok")[1],
            ):
                kpi_report.open_kpi_window(
                    FakeWidget(),
                    archive_root=archive_root,
                    base_tree=base_tree,
                    base_class=base_class,
                )
                # Attempt CSV export over archived 新增邊.csv -> blocked, original bytes intact!
                button_commands["匯出 Excel CSV…"]()
                self.assertEqual(len(errors), 1)
                self.assertEqual(archived_csv.read_bytes(), original_bytes)

                # Attempt Markdown & HTML export inside archive_root -> blocked, files not created!
                blocked_md = archive_root / "KPI.md"
                chosen_target[0] = str(blocked_md)
                button_commands["匯出 Markdown…"]()
                self.assertEqual(len(errors), 2)
                self.assertFalse(blocked_md.exists())

                blocked_html = archive_root / "KPI.html"
                chosen_target[0] = str(blocked_html)
                button_commands["匯出 HTML…"]()
                self.assertEqual(len(errors), 3)
                self.assertFalse(blocked_html.exists())

                # Safe external CSV & HTML export -> succeed!
                chosen_target[0] = str(safe_csv)
                button_commands["匯出 Excel CSV…"]()
                self.assertEqual(len(infos), 1)
                self.assertTrue(safe_csv.read_bytes().startswith(b"\xef\xbb\xbf"))

                safe_html = root / "exports" / "kpi.html"
                chosen_target[0] = str(safe_html)
                button_commands["匯出 HTML…"]()
                self.assertEqual(len(infos), 2)
                self.assertIn("<!DOCTYPE html>", safe_html.read_text(encoding="utf-8"))

                # In-memory browser preview -> invokes open_html_in_browser with rendered HTML!
                button_commands["瀏覽器美觀檢閱"]()
                self.assertEqual(len(browser_payloads), 1)
                self.assertIn("月份統計與累積趨勢", browser_payloads[0])

    def test_concurrent_subprocesses_ledger_append_preserves_all_entries_and_busy_timeout(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_root = root / "archive"
            archive_root.mkdir()
            scan_root = root / "corpus"
            scan_root.mkdir()
            ledger_dir = root / "isolated_ledger"
            ledger_dir.mkdir()

            # Holding the lock makes lock_timeout_seconds=0 fail with KpiLedgerBusyError.
            with kpi_report._ledger_writer_lock(ledger_dir, timeout_seconds=5.0):
                with self.assertRaises(kpi_report.KpiLedgerBusyError):
                    kpi_report.append_kpi_ledger_entry(
                        ledger_dir,
                        training_scan_roots=[scan_root],
                        archive_root=archive_root,
                        domain="能源安全",
                        topic="忙碌鎖測試",
                        task_date="20261201",
                        added_edges=1,
                        added_new_categories=1,
                        cleaned_articles=1,
                        lock_timeout_seconds=0.0,
                    )

            # Launch two real concurrent subprocesses appending distinct tasks simultaneously.
            worker_code = (
                "import sys; from taxonomy_review import kpi_report; "
                "kpi_report.append_kpi_ledger_entry("
                "sys.argv[1], training_scan_roots=[sys.argv[2]], archive_root=sys.argv[3], "
                "domain='能源安全', topic=sys.argv[4], task_date=sys.argv[5], "
                "added_edges=3, added_new_categories=2, cleaned_articles=10, "
                "covered_labels=[sys.argv[4]], lock_timeout_seconds=15.0)"
            )
            cwd = str(Path(__file__).resolve().parents[1])
            p1 = subprocess.Popen(
                [sys.executable, "-c", worker_code, str(ledger_dir), str(scan_root), str(archive_root), "TopicA", "20261202"],
                cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            p2 = subprocess.Popen(
                [sys.executable, "-c", worker_code, str(ledger_dir), str(scan_root), str(archive_root), "TopicB", "20261203"],
                cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            out1, err1 = p1.communicate(timeout=30)
            out2, err2 = p2.communicate(timeout=30)
            self.assertEqual(p1.returncode, 0, f"p1 failed: {out1}\n{err1}")
            self.assertEqual(p2.returncode, 0, f"p2 failed: {out2}\n{err2}")

            doc = kpi_report.read_kpi_ledger(ledger_dir / kpi_report.LEDGER_FILENAME)
            entries = doc["State"]["Entries"]
            self.assertEqual(len(entries), 2)
            self.assertEqual([e["Sequence"] for e in entries], [1, 2])
            self.assertEqual({e["Topic"] for e in entries}, {"TopicA", "TopicB"})

    def test_by_month_includes_baseline_only_months_even_without_archive_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_archive = root / "empty_archive"
            empty_archive.mkdir()
            base_tree = root / "2-1.TopicTree_old.csv"
            base_class = root / "2-2.ClassTable_old.csv"
            _write_csv(
                base_tree,
                ["#母類別", "子類別", "日期", "關係", "備註"],
                [
                    ["Root", "LegacyA", "20240315", "contains", ""],
                    ["Root", "LegacyB", "20240320", "contains", ""],
                    ["Root", "RecentC", "20260501", "contains", ""],
                ],
            )
            _write_csv(
                base_class,
                ["ClassLabel", "CT", "Explanation", "Notes"],
                [["LegacyA", "舊類A", "說明", ""]],
            )

            report = kpi_report.build_kpi_report(
                empty_archive, base_tree=base_tree, base_class=base_class
            )
            self.assertEqual([m["Month"] for m in report["ByMonth"]], ["2024-03", "2026-05"])
            self.assertEqual(report["ByMonth"][0]["TaskCount"], 0)
            self.assertEqual(report["ByMonth"][0]["BaselineTopicTreeEdgesInMonth"], 2)
            self.assertEqual(report["ByMonth"][1]["TaskCount"], 0)
            self.assertEqual(report["ByMonth"][1]["BaselineTopicTreeEdgesInMonth"], 1)

    def test_render_kpi_html_escapes_xss_and_cli_html_format(self):
        fake_report = {
            "ArchiveRoot": "/tmp/<script>alert(1)</script>",
            "Totals": {
                "TotalTasks": 1, "TotalDomains": 1, "TotalTopics": 1,
                "TotalAddedEdges": 2, "TotalAddedNewCategories": 1, "TotalCleanedArticles": 5,
                "UndatedLegacyFolders": 0, "UndatedLegacyArticles": 0,
                "TotalBaselineGraphNodes": 10, "TotalBaselineTopicTreeEdges": 12,
                "TotalBaselineClassTableEntries": 10,
            },
            "ByMonth": [{
                "Month": "2026-12", "TaskCount": 1, "AddedEdges": 2, "AddedNewCategories": 1,
                "CleanedArticles": 5, "CumulativeTasks": 1, "CumulativeAddedEdges": 2,
                "CumulativeAddedCategories": 1, "CumulativeCleanedArticles": 5,
                "BaselineTopicTreeEdgesInMonth": 2,
            }],
            "ByDomain": [{
                "Domain": "<img src=x onerror=alert(1)>", "TaskCount": 1, "TopicCount": 1,
                "AddedEdges": 2, "AddedNewCategories": 1, "CleanedArticles": 5, "ArticleSharePct": 100.0,
            }],
            "Tasks": [{
                "TaskDate": "20261204", "Month": "2026-12",
                "Domain": "<img src=x onerror=alert(1)>", "Topic": "<b>Topic</b>",
                "AddedEdges": 2, "AddedNewCategories": 1, "CleanedArticles": 5,
                "CumulativeAddedCategories": 1, "CumulativeCleanedArticles": 5,
                "Source": "ARCHIVE_SCAN",
            }],
            "UndatedLegacyFolders": [],
            "Warnings": ["<script>warn()</script>"],
        }
        doc = kpi_report.render_kpi_html(fake_report, title="<script>t</script>")
        self.assertNotIn("<script>alert(1)</script>", doc)
        self.assertNotIn("<img src=x", doc)
        self.assertNotIn("<script>warn()</script>", doc)
        self.assertNotIn("<script>t</script>", doc)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", doc)
        self.assertIn("月份統計與累積趨勢", doc)

        with tempfile.TemporaryDirectory() as tmp:
            archive_root, base_tree, base_class = _build_synthetic_workspace(Path(tmp))
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = kpi_report.main([
                    "--archive-root", str(archive_root),
                    "--base-tree", str(base_tree),
                    "--base-class", str(base_class),
                    "--format", "html",
                ])
            self.assertEqual(rc, 0)
            self.assertIn("<!DOCTYPE html>", buf.getvalue())
            self.assertIn("2026年達卡青年奧運會", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
