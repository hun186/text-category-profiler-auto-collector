import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from queue import Queue
import tempfile
import unittest
import zipfile

from taxonomy_review import multi_task_merge_preview as mmp
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.taxonomy_topology_view import build_topology_graph

NOTE_A = "AI新增｜日期=2026-12-26｜來源=類別結構分析｜理由=任務A新增｜狀態=待人工審核"
NOTE_B = "AI新增｜日期=2026-12-26｜來源=類別結構分析｜理由=任務B新增｜狀態=待人工審核"
NOTE_C = "AI新增｜日期=2026-12-26｜來源=類別結構分析｜理由=任務C新增｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def write_stage1_zip(
    path: Path,
    edges,
    *,
    new_meta=None,
    old_node_meta=None,
    revisions=None,
    extra_entries=None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"bundle/{INPUT_NAMES['edges']}", csv_bytes(TREE_HEADERS, edges))
        if new_meta is not None:
            z.writestr(f"bundle/{INPUT_NAMES['new_metadata']}", csv_bytes(HEADERS, new_meta))
        if old_node_meta is not None:
            z.writestr(
                f"bundle/{INPUT_NAMES['old_node_metadata']}",
                csv_bytes(HEADERS, old_node_meta),
            )
        if revisions is not None:
            cols, rows = revisions
            z.writestr(f"bundle/{INPUT_NAMES['revisions']}", csv_bytes(cols, rows))
        z.writestr("bundle/links/#T#[Sample]/url.txt", b"https://example.invalid/article")
        for name, body in (extra_entries or {}).items():
            z.writestr(name, body)
    return path


class MultiTaskMergePreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base_tree = self.root / "2-1.TopicTree_old.csv"
        self.base_class = self.root / "2-2.ClassTable_old.csv"
        self.base_tree.write_bytes(
            csv_bytes(TREE_HEADERS, [
                ("Root", "A", "20200101", "contains", "old"),
                ("Root", "B", "20200101", "contains", "old"),
                ("Root", "C", "20200101", "contains", "old"),
            ])
        )
        self.base_class.write_bytes(
            csv_bytes(HEADERS, [
                ("Root", "根", "", "old"),
                ("A", "甲", "", "old"),
                ("B", "乙", "", "old"),
            ])
        )

    def _snapshot(self, paths):
        return {p: p.read_bytes() for p in paths}

    def test_disjoint_two_and_three_task_merge_and_topology_preview(self):
        z1 = write_stage1_zip(
            self.root / "task_a.zip",
            [("A", "A1", "20261226", "contains", "AI新增")],
            new_meta=[("A1", "甲一", "說明A1", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "task_b.zip",
            [("B", "B1", "20261226", "contains", "AI新增")],
            new_meta=[("B1", "乙一", "說明B1", NOTE_B)],
        )
        z3 = write_stage1_zip(
            self.root / "task_c.zip",
            [("C", "C1", "20261226", "contains", "AI新增")],
            new_meta=[("C1", "丙一", "說明C1", NOTE_C)],
        )
        before = self._snapshot([self.base_tree, self.base_class, z1, z2, z3])

        bundle2 = mmp.preview_stage1_zips_merge(
            [z1, z2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(bundle2["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertFalse(bundle2["CommitEligible"])
        self.assertFalse(bundle2["Approved"])
        self.assertFalse(bundle2["CommittedGeneration"])
        self.assertFalse(bundle2["FilesModified"])
        self.assertTrue(bundle2["MergeReport"]["SequentialCommitEquivalenceVerified"])
        self.assertTrue(bundle2["MergeReport"]["ReplayNoOpVerified"])
        self.assertEqual(bundle2["MergeReport"]["AddedRows"], {"TopicTree": 2, "ClassTable": 2})

        graph2 = build_topology_graph(bundle2["TopologyPreview"])
        self.assertEqual(graph2["Summary"]["NewNodeCount"], 2)
        self.assertEqual(graph2["Summary"]["ProposedEdgeCount"], 2)
        self.assertFalse(graph2["HasConflicts"])

        bundle3 = mmp.preview_stage1_zips_merge(
            [z1, z2, z3], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(bundle3["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(bundle3["MergeReport"]["SerializedTaskOrder"], ["task_a", "task_b", "task_c"])
        self.assertEqual(bundle3["MergeReport"]["AddedRows"], {"TopicTree": 3, "ClassTable": 3})
        graph3 = build_topology_graph(bundle3["TopologyPreview"])
        self.assertEqual(graph3["Summary"]["NewNodeCount"], 3)
        self.assertEqual(graph3["Summary"]["ProposedEdgeCount"], 3)
        self.assertEqual(before, self._snapshot([self.base_tree, self.base_class, z1, z2, z3]))

        summary = mmp.format_merge_summary_text(bundle3)
        details = mmp.format_merge_details_text(bundle3)
        self.assertIn("無衝突", summary)
        self.assertIn("task_a → task_b → task_c", summary)
        self.assertIn("序列提交位元組等價驗證：通過", summary)
        self.assertIn("序列提交等價步驟", details)

    def test_shared_identical_additions_explicitly_disclosed(self):
        shared_edge = ("A", "Shared", "20261226", "contains", "AI新增")
        shared_meta = ("Shared", "共用", "共用說明", NOTE_A)
        z1 = write_stage1_zip(
            self.root / "s1.zip",
            [shared_edge, ("Root", "A", "20200101", "contains", "old")],
            new_meta=[shared_meta],
        )
        z2 = write_stage1_zip(
            self.root / "s2.zip",
            [shared_edge, ("B", "Only2", "20261226", "contains", "AI新增")],
            new_meta=[shared_meta, ("Only2", "獨二", "說明2", NOTE_B)],
        )
        bundle = mmp.preview_stage1_zips_merge(
            [z1, z2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(bundle["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(len(bundle["MergeReport"]["SharedIdenticalEdgeAdditions"]), 1)
        self.assertEqual(len(bundle["MergeReport"]["SharedIdenticalMetadataAdditions"]), 1)
        self.assertEqual(len(bundle["TopologyPreview"]["TaxonomyDelta"]["IdenticalExistingEdges"]), 1)

        summary = mmp.format_merge_summary_text(bundle)
        details = mmp.format_merge_details_text(bundle)
        self.assertIn("邊 1 條、ClassTable 1 筆", summary)
        self.assertIn("s1, s2", details)
        self.assertIn("Shared", details)

    def test_blocked_conflicts_and_localized_formatting(self):
        # 1. Cross-task metadata conflict
        z1 = write_stage1_zip(
            self.root / "m1.zip",
            [("A", "Same", "20261226", "contains", "AI新增")],
            new_meta=[("Same", "同名甲", "說明1", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "m2.zip",
            [("A", "Same", "20261226", "contains", "AI新增")],
            new_meta=[("Same", "同名乙", "說明2", NOTE_B)],
        )
        b_meta = mmp.preview_stage1_zips_merge(
            [z1, z2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(b_meta["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(b_meta["TopologyPreview"])
        self.assertIn("跨任務 ClassTable 內容衝突", mmp.format_merge_details_text(b_meta))

        # 2. Cross-task edge relation conflict
        r1 = write_stage1_zip(
            self.root / "r1.zip",
            [("A", "Target", "20261226", "contains", "AI新增")],
            new_meta=[("Target", "目標", "說明", NOTE_A)],
        )
        r2 = write_stage1_zip(
            self.root / "r2.zip",
            [("A", "Target", "20261226", "related", "AI新增")],
            new_meta=[("Target", "目標", "說明", NOTE_A)],
        )
        b_rel = mmp.preview_stage1_zips_merge(
            [r1, r2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(b_rel["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(b_rel["TopologyPreview"])
        self.assertIn("跨任務邊關係衝突", mmp.format_merge_details_text(b_rel))

        # 3. Cross-task hierarchy cycle
        c1 = write_stage1_zip(
            self.root / "c1.zip",
            [("A", "Mid", "20261226", "contains", "AI新增")],
            new_meta=[("Mid", "中繼", "說明", NOTE_A)],
        )
        c2 = write_stage1_zip(
            self.root / "c2.zip",
            [("Mid", "Root", "20261226", "contains", "AI新增")],
            new_meta=[("Mid", "中繼", "說明", NOTE_A)],
        )
        b_cyc = mmp.preview_stage1_zips_merge(
            [c1, c2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(b_cyc["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(b_cyc["TopologyPreview"])
        self.assertIn("跨任務階層循環", mmp.format_merge_details_text(b_cyc))

        # 4. Cross-task node case collision
        k1 = write_stage1_zip(
            self.root / "k1.zip",
            [("A", "Energy", "20261226", "contains", "AI新增")],
            new_meta=[("Energy", "能源", "說明", NOTE_A)],
        )
        k2 = write_stage1_zip(
            self.root / "k2.zip",
            [("B", "energy", "20261226", "contains", "AI新增")],
            new_meta=[("energy", "能源", "說明", NOTE_B)],
        )
        b_case = mmp.preview_stage1_zips_merge(
            [k1, k2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(b_case["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(b_case["TopologyPreview"])
        self.assertIn("跨任務節點大小寫碰撞", mmp.format_merge_details_text(b_case))

        # 5. Per-task conflict (revision file present in task 1)
        p1 = write_stage1_zip(
            self.root / "p1.zip",
            [("A", "Clean1", "20261226", "contains", "AI新增")],
            new_meta=[("Clean1", "潔一", "說明", NOTE_A)],
            revisions=(
                ("ClassLabel", "修訂原因", "審核狀態"),
                [("A", "補說明", "待人工審核")],
            ),
        )
        p2 = write_stage1_zip(
            self.root / "p2.zip",
            [("B", "Clean2", "20261226", "contains", "AI新增")],
            new_meta=[("Clean2", "潔二", "說明", NOTE_B)],
        )
        b_rev = mmp.preview_stage1_zips_merge(
            [p1, p2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(b_rev["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(b_rev["TopologyPreview"])
        self.assertEqual(b_rev["SuggestionsSummary"]["TotalRevisionSuggestions"], 1)
        self.assertEqual(b_rev["SuggestionsSummary"]["TasksWithRevisions"], ["p1"])
        summary_rev = mmp.format_merge_summary_text(b_rev)
        details_rev = mmp.format_merge_details_text(b_rev)
        self.assertIn("⚠ 注意：共偵測到 1 筆「ClassTable_既有條目修訂建議.csv」", summary_rev)
        self.assertIn("受影響任務在正式入庫時仍會被阻擋", summary_rev)
        self.assertIn("單一任務衝突", details_rev)

        # Verify remaining formatter branches directly
        self.assertIn(
            "跨任務邊屬性衝突",
            mmp._format_conflict_entry(1, {
                "Kind": "CROSS_TASK_EDGE_ATTRIBUTE_CONFLICT",
                "Parent": "A", "Child": "X", "Relation": "contains",
                "FirstTaskId": "t1", "FirstRow": ["1"], "TaskId": "t2", "ConflictingRow": ["2"],
            }),
        )
        self.assertIn(
            "跨任務 ClassTable 大小寫碰撞",
            mmp._format_conflict_entry(1, {
                "Kind": "CROSS_TASK_METADATA_CASE_COLLISION",
                "ClassLabel": "x", "ConflictingLabel": "X", "TaskId": "t2", "OtherTaskId": "t1",
            }),
        )
        self.assertIn(
            "跨任務新節點說明不對稱",
            mmp._format_conflict_entry(1, {
                "Kind": "CROSS_TASK_NEW_NODE_METADATA_ASYMMETRY",
                "ClassLabel": "N", "TasksWithMetadata": ["t1"], "TasksWithoutMetadata": ["t2"],
            }),
        )
        self.assertIn(
            "FUTURE_KIND",
            mmp._format_conflict_entry(1, {"Kind": "FUTURE_KIND", "Detail": "ok"}),
        )

    def test_validation_task_id_disambiguation_and_corrupt_zip(self):
        z1 = write_stage1_zip(
            self.root / "dir1" / "task.zip",
            [("A", "A1", "20261226", "contains", "AI新增")],
            new_meta=[("A1", "甲一", "", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "dir2" / "task.zip",
            [("B", "B1", "20261226", "contains", "AI新增")],
            new_meta=[("B1", "乙一", "", NOTE_B)],
        )
        ids = [tid for tid, _ in mmp.validate_stage1_zip_paths([z1, z2])]
        self.assertEqual(ids, ["task", "task#2"])

        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1])
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, z1])
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths(str(z1))
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, z2], max_tasks=1)
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, z2, z1], max_tasks=2)
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, self.root / "missing.zip"])
        txt = self.root / "not_a_zip.txt"
        txt.write_text("hi", encoding="utf-8")
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, txt])

        bad_zip = self.root / "corrupt.zip"
        bad_zip.write_bytes(b"not-a-valid-zip")
        with self.assertRaises(mmp.MultiTaskMergePreviewError) as ctx:
            mmp.preview_stage1_zips_merge(
                [z1, bad_zip], base_tree=self.base_tree, base_class=self.base_class,
            )
        self.assertIn("corrupt.zip", str(ctx.exception))

    def test_worker_helper_success_and_error(self):
        z1 = write_stage1_zip(
            self.root / "w1.zip",
            [("A", "W1", "20261226", "contains", "AI新增")],
            new_meta=[("W1", "工一", "", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "w2.zip",
            [("B", "W2", "20261226", "contains", "AI新增")],
            new_meta=[("W2", "工二", "", NOTE_B)],
        )
        q = Queue()
        mmp.run_merge_preview_worker([z1, z2], q, base_tree=self.base_tree, base_class=self.base_class)
        kind, payload = q.get_nowait()
        self.assertEqual(kind, "result")
        self.assertEqual(payload["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")

        q_err = Queue()
        mmp.run_merge_preview_worker([z1], q_err, base_tree=self.base_tree, base_class=self.base_class)
        kind, payload = q_err.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("MultiTaskMergePreviewError", payload)

    def test_cli_json_summary_and_errors(self):
        z1 = write_stage1_zip(
            self.root / "cli1.zip",
            [("A", "L1", "20261226", "contains", "AI新增")],
            new_meta=[("L1", "列一", "", NOTE_A)],
            old_node_meta=[("C", "丙", "補充說明", NOTE_C)],
        )
        z2 = write_stage1_zip(
            self.root / "cli2.zip",
            [("B", "L2", "20261226", "contains", "AI新增")],
            new_meta=[("L2", "列二", "", NOTE_B)],
        )

        out = io.StringIO()
        with redirect_stdout(out):
            rc = mmp.main([
                str(z1), str(z2),
                "--base-tree", str(self.base_tree),
                "--base-class", str(self.base_class),
            ])
        self.assertEqual(rc, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(parsed["SuggestionsSummary"]["TotalOldNodeSupplements"], 1)

        out_sum = io.StringIO()
        with redirect_stdout(out_sum):
            rc = mmp.main([
                str(z1), str(z2),
                "--base-tree", str(self.base_tree),
                "--base-class", str(self.base_class),
                "--summary",
            ])
        self.assertEqual(rc, 0)
        text = out_sum.getvalue()
        self.assertIn("【ATEI-006 多任務三方合併唯讀預覽摘要】", text)
        self.assertIn("ClassTable_既有節點補充建議.csv", text)
        self.assertIn("【1. 各任務摘要】", text)

        # Unpaired --base-tree must exit 2
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            mmp.main([str(z1), str(z2), "--base-tree", str(self.base_tree)])
        self.assertEqual(cm.exception.code, 2)

        # Invalid input (< 2 ZIPs) must exit 2
        err2 = io.StringIO()
        with redirect_stderr(err2), self.assertRaises(SystemExit) as cm2:
            mmp.main([str(z1), "--base-tree", str(self.base_tree), "--base-class", str(self.base_class)])
        self.assertEqual(cm2.exception.code, 2)

    def test_cli_summary_and_errors_safe_on_cp950_and_cp1252(self):
        z_rev = write_stage1_zip(
            self.root / "rev_warn.zip",
            [("A", "RV1", "20261226", "contains", "AI新增")],
            new_meta=[("RV1", "修一", "", NOTE_A)],
            revisions=(
                ("ClassLabel", "修訂原因", "審核狀態"),
                [(f"Node{i}", "原因", "待人工審核") for i in range(10)],
            ),
        )
        z_old = write_stage1_zip(
            self.root / "old_sup.zip",
            [("B", "OS1", "20261226", "contains", "AI新增")],
            new_meta=[("OS1", "補一", "", NOTE_B)],
            old_node_meta=[("C", "丙", "補充說明", NOTE_C)],
        )
        bundle = mmp.preview_stage1_zips_merge(
            [z_rev, z_old], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(bundle["SuggestionsSummary"]["HighVolumeRevisionTasks"], ["rev_warn"])
        summary = mmp.format_merge_summary_text(bundle)
        self.assertIn("已阻擋，未產生合併候選", summary)
        self.assertIn("各任務合計", summary)
        self.assertIn("異常大量任務：rev_warn", summary)

        for enc in ("cp950", "cp1252"):
            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding=enc, errors="strict")
            with redirect_stdout(stream):
                rc = mmp.main([
                    str(z_rev), str(z_old),
                    "--base-tree", str(self.base_tree),
                    "--base-class", str(self.base_class),
                    "--summary",
                ])
            stream.flush()
            self.assertEqual(rc, 0)
            decoded = buf.getvalue().decode(enc)
            self.assertIn("rev_warn", decoded)

            err_buf = io.BytesIO()
            err_stream = io.TextIOWrapper(err_buf, encoding=enc, errors="strict")
            with redirect_stderr(err_stream), self.assertRaises(SystemExit) as cm:
                mmp.main([
                    str(z_rev),
                    "--base-tree", str(self.base_tree),
                    "--base-class", str(self.base_class),
                ])
            err_stream.flush()
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("ERROR:", err_buf.getvalue().decode(enc))

    def test_high_volume_old_node_supplements_in_summary_and_shared_wording(self):
        extra_nodes = [f"OldExtra{i}" for i in range(10)]
        self.base_tree.write_bytes(
            csv_bytes(TREE_HEADERS, [
                ("Root", "A", "20200101", "contains", "old"),
                ("Root", "B", "20200101", "contains", "old"),
                ("Root", "C", "20200101", "contains", "old"),
                *[("Root", name, "20200101", "contains", "old") for name in extra_nodes],
            ])
        )
        z1 = write_stage1_zip(
            self.root / "hv_old1.zip",
            [("A", "H1", "20261226", "contains", "AI新增")],
            new_meta=[("H1", "高一", "", NOTE_A)],
            old_node_meta=[(name, name, "補", NOTE_A) for name in extra_nodes],
        )
        z2 = write_stage1_zip(
            self.root / "hv_old2.zip",
            [("B", "H2", "20261226", "contains", "AI新增")],
            new_meta=[("H2", "高二", "", NOTE_B)],
            old_node_meta=[("C", "丙", "補", NOTE_B)],
        )
        bundle = mmp.preview_stage1_zips_merge(
            [z1, z2], base_tree=self.base_tree, base_class=self.base_class,
        )
        self.assertEqual(bundle["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(bundle["SuggestionsSummary"]["TotalOldNodeSupplements"], 11)
        self.assertEqual(bundle["SuggestionsSummary"]["HighVolumeOldNodeSupplementTasks"], ["hv_old1"])
        summary = mmp.format_merge_summary_text(bundle)
        self.assertIn("共包含 11 筆「ClassTable_既有節點補充建議.csv」（各任務合計）", summary)
        self.assertIn("異常大量任務：hv_old1", summary)

    def test_baseline_bounded_read_and_validation_edge_cases(self):
        z1 = write_stage1_zip(
            self.root / "dir1" / "a.zip",
            [("A", "A1", "20261226", "contains", "AI新增")],
            new_meta=[("A1", "甲一", "", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "dir2" / "a.zip",
            [("B", "B1", "20261226", "contains", "AI新增")],
            new_meta=[("B1", "乙一", "", NOTE_B)],
        )
        z3 = write_stage1_zip(
            self.root / "dir3" / "a#2.zip",
            [("C", "C1", "20261226", "contains", "AI新增")],
            new_meta=[("C1", "丙一", "", NOTE_C)],
        )
        self.assertEqual(
            [tid for tid, _ in mmp.validate_stage1_zip_paths([z1, z2, z3])],
            ["a", "a#2", "a#2#2"],
        )
        self.assertEqual(
            [tid for tid, _ in mmp.validate_stage1_zip_paths([z3, z1, z2])],
            ["a#2", "a", "a#3"],
        )
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, "   "])
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.validate_stage1_zip_paths([z1, z2], max_tasks=True)

        # Oversized baseline rejected via MAX_CSV_BYTES bound
        big_tree = self.root / "big_tree.csv"
        big_tree.write_bytes(b"x" * (delta.MAX_CSV_BYTES + 1))
        with self.assertRaises(mmp.MultiTaskMergePreviewError) as ctx:
            mmp.preview_stage1_zips_merge(
                [z1, z2], base_tree=big_tree, base_class=self.base_class,
            )
        self.assertIn("上限", str(ctx.exception))

        # Missing baseline rejected cleanly
        with self.assertRaises(mmp.MultiTaskMergePreviewError):
            mmp.preview_stage1_zips_merge(
                [z1, z2], base_tree=self.root / "no_tree.csv", base_class=self.base_class,
            )

        # Symlink pointing to same ZIP rejected as duplicate
        link = self.root / "alias_a.zip"
        try:
            link.symlink_to(z1)
        except OSError:
            pass
        else:
            with self.assertRaises(mmp.MultiTaskMergePreviewError):
                mmp.validate_stage1_zip_paths([z1, link])

    def test_gui_window_text_state_reorder_status_remove_and_poll_alerts(self):
        import types
        import sys
        from unittest import mock

        created_texts = []
        created_buttons = {}
        created_vars = []
        after_callbacks = []

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                self.kwargs = dict(kwargs)
                self.state = kwargs.get("state", "normal")
                self.command = kwargs.get("command")
                if "text" in kwargs:
                    created_buttons[kwargs["text"]] = self

            def pack(self, *a, **k): pass
            def grid(self, *a, **k): pass
            def columnconfigure(self, *a, **k): pass
            def rowconfigure(self, *a, **k): pass
            def configure(self, **kw):
                self.kwargs.update(kw)
                if "state" in kw:
                    self.state = kw["state"]
                if "command" in kw:
                    self.command = kw["command"]
            def start(self, *a): pass
            def stop(self): pass
            def set(self, *a): pass
            def yview(self, *a): pass
            def xview(self, *a): pass
            def add(self, *a, **k): pass
            def select(self, *a): return ""

        class FakeText(FakeWidget):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.state_history = [self.state]
                self.content = ""
                created_texts.append(self)

            def configure(self, **kw):
                super().configure(**kw)
                if "state" in kw:
                    self.state_history.append(kw["state"])

            def delete(self, *a): self.content = ""
            def insert(self, _idx, val): self.content = val
            def get(self, *a): return self.content

        class FakeListbox(FakeWidget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.items = []
                self.selected = []

            def delete(self, *a):
                self.items.clear()
                self.selected.clear()

            def insert(self, _idx, val): self.items.append(val)
            def curselection(self): return tuple(self.selected)
            def selection_set(self, idx): self.selected.append(idx)

        class FakeVar:
            def __init__(self, master=None, value=""):
                self.value = value
                created_vars.append(self)

            def set(self, val): self.value = val
            def get(self): return self.value

        class FakeToplevel(FakeWidget):
            def title(self, *a): pass
            def winfo_exists(self): return True
            def after(self, _ms, cb): after_callbacks.append(cb)

        fake_tk = types.SimpleNamespace(
            Toplevel=FakeToplevel, StringVar=FakeVar, Listbox=FakeListbox, Text=FakeText,
        )
        fake_ttk = types.SimpleNamespace(
            Frame=FakeWidget, LabelFrame=FakeWidget, Scrollbar=FakeWidget,
            Button=FakeWidget, Progressbar=FakeWidget, Label=FakeWidget, Notebook=FakeWidget,
        )
        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.SimpleNamespace(askopenfilenames=lambda **k: ())
        fake_tk.messagebox = types.SimpleNamespace(showwarning=lambda *a, **k: None)

        z1 = write_stage1_zip(
            self.root / "g1.zip",
            [("A", "G1", "20261226", "contains", "AI新增")],
            new_meta=[("G1", "圖一", "", NOTE_A)],
        )
        z2 = write_stage1_zip(
            self.root / "g2.zip",
            [("B", "G2", "20261226", "contains", "AI新增")],
            new_meta=[("G2", "圖二", "", NOTE_B)],
        )

        # Capture the last Listbox instance created
        listbox_ref = []
        orig_lb_init = FakeListbox.__init__

        def track_lb(self, *a, **k):
            orig_lb_init(self, *a, **k)
            listbox_ref.append(self)

        FakeListbox.__init__ = track_lb

        with mock.patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
            "tkinter.messagebox": fake_tk.messagebox,
        }), mock.patch.object(mmp, "get_dpi_scale", return_value=1.0), \
             mock.patch.object(mmp, "apply_scaled_window_bounds"), \
             mock.patch.object(mmp, "configure_readonly_copyable_text", return_value=lambda: None), \
             mock.patch.object(mmp, "run_merge_preview_worker") as worker:

            mmp.open_multi_task_merge_window(
                object(), initial_paths=[str(z1), str(z2)],
                base_tree=self.base_tree, base_class=self.base_class,
            )
            status = created_vars[0]
            lb = listbox_ref[0]

            # Run preview and simulate completion with high-volume old-node supplements
            created_buttons["執行唯讀合併預覽"].command()
            worker_args = worker.call_args[0]
            results_q = worker_args[1]
            results_q.put(("result", {
                "Status": "MERGE_READY_FOR_HUMAN_REVIEW",
                "MergePreviewId": "mp-1",
                "CommonBase": {"TreePath": "t", "ClassPath": "c", "VersionId": "v1"},
                "InputTasks": [],
                "MergeReport": {
                    "Status": "MERGE_READY_FOR_HUMAN_REVIEW",
                    "SerializedTaskOrder": ["g1", "g2"],
                    "AddedRows": {"TopicTree": 2, "ClassTable": 2},
                    "SharedIdenticalEdgeAdditions": [],
                    "SharedIdenticalMetadataAdditions": [],
                    "Conflicts": [],
                    "SequentialCommitSteps": [],
                    "SequentialCommitEquivalenceVerified": True,
                    "ReplayNoOpVerified": True,
                    "MergedCandidateVersionId": "v2",
                },
                "SuggestionsSummary": {
                    "TotalRevisionSuggestions": 0,
                    "TotalOldNodeSupplements": 12,
                    "TasksWithRevisions": [],
                    "HighVolumeRevisionTasks": [],
                    "HighVolumeOldNodeSupplementTasks": ["g1"],
                },
                "TopologyPreview": {"TaxonomyDelta": {}},
            }))
            after_callbacks.pop(0)()

            # 1. Text widgets must NEVER transition to state="disabled"
            for txt in created_texts:
                self.assertNotIn("disabled", txt.state_history)
            # 2. Status bar must surface old-node supplement count & high-volume flag
            self.assertIn("含 12 筆既有節點補充建議", status.value)
            self.assertIn("異常大量", status.value)

            # 3. Reordering must invalidate results AND update status_var
            lb.selected = [1]
            created_buttons["上移"].command()
            self.assertIn("已調整任務順序", status.value)
            self.assertEqual(created_buttons["檢視合併後分類拓撲圖"].state, "disabled")

            lb.selected = [0]
            created_buttons["下移"].command()
            self.assertIn("已調整任務順序", status.value)

            # 4. Removing must NOT call Path.resolve() again
            lb.selected = [0]
            with mock.patch.object(Path, "resolve", side_effect=AssertionError("must not resolve on remove")):
                created_buttons["移除選取"].command()
            self.assertIn("已移除選取項目", status.value)
            self.assertEqual(len(lb.items), 1)

