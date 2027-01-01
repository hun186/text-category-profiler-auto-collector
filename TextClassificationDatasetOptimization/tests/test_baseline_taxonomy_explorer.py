"""Unit tests for strictly read-only baseline taxonomy explorer and health auditor."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from taxonomy_review import baseline_taxonomy_explorer as exp
from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.paired_writer_lock import pair_writer_lock


def _write_pair(root: Path, tree_rows: list[str], class_rows: list[str]) -> tuple[Path, Path]:
    tree_path = root / "2-1.TopicTree_old.csv"
    class_path = root / "2-2.ClassTable_old.csv"
    tree_path.write_text("#母類別,子類別,日期,關係,備註\n" + "\n".join(tree_rows) + "\n", encoding="utf-8")
    class_path.write_text("ClassLabel,CT,Explanation,Notes\n" + "\n".join(class_rows) + "\n", encoding="utf-8")
    return tree_path, class_path


class BaselineHealthAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_clean_multiparent_dag_reports_healthy_and_zero_writes(self):
        tree, cls = _write_pair(
            self.root,
            [
                "Root,BranchA,20261201,contains,",
                "Root,BranchB,20261201,contains,",
                "BranchA,SharedLeaf,20261202,contains,",
                "BranchB,SharedLeaf,20261202,contains,",
                "BranchA,BranchB,20261202,related_to,cross link",
            ],
            [
                "Root,根類別,最上層,",
                "BranchA,分支A,第一個分支,",
                "BranchB,分支B,第二個分支,",
                "SharedLeaf,共同葉節點,多母類別葉節點,AI新增｜來源=Test｜理由=測試｜狀態=待人工審核",
            ],
        )
        before = sorted(p.name for p in self.root.iterdir())
        idx = exp.load_baseline_index(tree, cls)
        after = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(before, after)
        self.assertFalse(idx["FilesModified"])
        self.assertFalse(idx["LockFileCreated"])
        self.assertFalse(idx["Approved"])

        audit = exp.audit_baseline_health(idx)
        self.assertEqual(audit["HealthStatus"], "HEALTHY")
        self.assertEqual(audit["HierarchyCycles"], [])
        self.assertEqual(audit["SelfLoops"], [])
        self.assertEqual(audit["DuplicateGraphEdges"], [])
        self.assertEqual(audit["CaseInsensitiveCollisions"], [])
        self.assertEqual(audit["WhitespaceAnomalies"], [])
        self.assertEqual(audit["OrphanClassTableRows"], [])
        stats = audit["GraphStats"]
        self.assertEqual(stats["EdgeCount"], 5)
        self.assertEqual(stats["HierarchyEdgeCount"], 4)
        self.assertEqual(stats["NonHierarchyEdgeCount"], 1)
        self.assertEqual(stats["GraphNodeCount"], 4)
        self.assertEqual(stats["RootNodeCount"], 1)
        self.assertEqual(stats["LeafNodeCount"], 1)
        self.assertEqual(stats["MultiParentNodeCount"], 2)  # SharedLeaf (2) + BranchB (Root + BranchA)
        self.assertEqual(stats["MetadataCoverageRate"], 1.0)
        self.assertEqual(audit["RelationCounts"], {"contains": 4, "related_to": 1})

    def test_detects_cycles_self_loops_duplicates_case_whitespace_blank_missing_and_orphans(self):
        tree, cls = _write_pair(
            self.root,
            [
                "A,B,20261201,contains,",
                "B,C,20261201,contains,",
                "C,A,20261201,contains,",       # 3-node cycle
                "X,Y,20261201,contains,",
                "Y,X,20261201,contains,",       # 2-node cycle
                "Self,Self,20261201,contains,", # self-loop
                "A,B,20261202,contains,",       # duplicate (A, B, contains)
                "Root,a,20261201,,",            # blank relation + case collision with A
                "Root,Trail ,20261201,contains,", # trailing whitespace + missing metadata
            ],
            [
                "A,甲,說明A,",
                "Orphan,孤立類別,不在圖中,",
            ],
        )
        idx = exp.load_baseline_index(tree, cls)
        audit = exp.audit_baseline_health(idx)
        self.assertEqual(audit["HealthStatus"], "ANOMALIES_DETECTED")
        self.assertEqual(audit["HierarchyCycles"], [["A", "B", "C"], ["X", "Y"]])
        self.assertEqual(audit["SelfLoops"], [{"Label": "Self", "Relation": "contains"}])
        self.assertEqual(
            audit["DuplicateGraphEdges"],
            [{"Parent": "A", "Child": "B", "Relation": "contains", "Count": 2}],
        )
        self.assertEqual(audit["CaseInsensitiveCollisions"], [["A", "a"]])
        self.assertEqual(audit["WhitespaceAnomalies"], ["Trail "])
        self.assertEqual(audit["BlankRelationEdgeCount"], 1)
        self.assertEqual(audit["OrphanClassTableRows"], ["Orphan"])
        self.assertIn("Trail ", audit["GraphNodesMissingMetadata"])

    def test_duplicate_edge_only_tags_both_endpoints_for_filter_and_inspector(self):
        tree, cls = _write_pair(
            self.root,
            [
                "Root,Child,20261201,contains,",
                "Root,Child,20261202,contains,",
            ],
            [
                "Root,根,上層,",
                "Child,子,下層,",
            ],
        )
        idx = exp.load_baseline_index(tree, cls)
        audit = exp.audit_baseline_health(idx)
        self.assertEqual(audit["HealthStatus"], "ANOMALIES_DETECTED")
        filtered = exp.search_taxonomy(idx, filter_mode="HAS_ANOMALY")
        self.assertEqual([r["Label"] for r in filtered["Results"]], ["Child", "Root"])
        for label in ("Root", "Child"):
            detail = exp.inspect_node(idx, label)
            self.assertIn("DUPLICATE_EDGE", detail["Anomalies"])

    def test_real_repo_baseline_loads_read_only_with_zero_lock_file(self):
        lock_file = DEFAULT_TREE.parent / ".atei-pair-writer.lock"
        existed_before = lock_file.exists()
        idx = exp.load_baseline_index(DEFAULT_TREE, DEFAULT_CSV)
        self.assertEqual(lock_file.exists(), existed_before)
        self.assertFalse(idx["FilesModified"])
        self.assertFalse(idx["LockFileCreated"])
        audit = exp.audit_baseline_health(idx)
        self.assertGreater(audit["GraphStats"]["GraphNodeCount"], 100)
        self.assertGreater(audit["GraphStats"]["EdgeCount"], 100)
        text = exp.format_health_report_text(idx, audit)
        self.assertIn("現行基準雙表健康稽核（唯讀）", text)
        self.assertIn("未建立鎖檔，亦未修改基準 CSV", text)

    def test_busy_lock_and_sidecar_without_lock_fail_closed(self):
        tree, cls = _write_pair(self.root, ["Root,Child,20261201,contains,"], ["Root,根,,"])
        with pair_writer_lock(tree.parent, timeout=0.0):
            with self.assertRaises(exp.BaselineExplorerError):
                exp.load_baseline_index(tree, cls)

        # Sidecar without lock file must fail closed.
        d2 = self.root / "orphan_sidecar"
        d2.mkdir()
        tree2, cls2 = _write_pair(d2, ["Root,Child,20261201,contains,"], ["Root,根,,"])
        (d2 / ".atei-pair-state.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(exp.BaselineExplorerError):
            exp.load_baseline_index(tree2, cls2)


class SearchInspectSubgraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tree, self.cls = _write_pair(
            self.root,
            [
                "Energy,Grid,20261201,contains,",
                "Energy,Nuclear,20261201,contains,",
                "Security,Energy,20261201,contains,",
                "Policy,Energy,20261201,contains,",
                "Grid,Storage,20261202,contains,",
                "Nuclear,SMR,20261202,contains,",
                "CycA,CycB,20261202,contains,",
                "CycB,CycA,20261202,contains,",
            ],
            [
                "Energy,能源,能源政策與基礎設施,備註含 grid 關鍵字",
                "EnergySystem,能源系統,與 energy prefix 匹配,",
                "MyEnergy,我的能源,包含 energy 字串,",
                "Grid,電網,電力傳輸網路,",
                "Storage,儲能,電池與抽蓄,",
                "Nuclear,核能,核電,",
                "Security,安全,國家安全,",
                "Policy,政策,公共政策,",
                "PowerGridRef,相關主題,說明提及 energy 關鍵字,",
            ],
        )
        self.idx = exp.load_baseline_index(self.tree, self.cls)

    def test_search_ranking_filters_and_limit(self):
        res = exp.search_taxonomy(self.idx, "energy")
        labels = [r["Label"] for r in res["Results"]]
        self.assertEqual(
            labels,
            ["Energy", "EnergySystem", "MyEnergy", "PowerGridRef"],
        )
        self.assertEqual(res["Results"][0]["MatchField"], "LABEL_EXACT")
        self.assertEqual(res["Results"][1]["MatchField"], "LABEL_PREFIX")
        self.assertEqual(res["Results"][2]["MatchField"], "LABEL")
        self.assertEqual(res["Results"][3]["MatchField"], "EXPLANATION")

        ct_res = exp.search_taxonomy(self.idx, "電網")
        self.assertEqual([r["Label"] for r in ct_res["Results"]], ["Grid"])
        self.assertEqual(ct_res["Results"][0]["MatchField"], "CT_EXACT")

        self.assertEqual(
            [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="MISSING_METADATA")["Results"]],
            ["CycA", "CycB", "SMR"],
        )
        self.assertEqual(
            [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="ORPHAN_METADATA")["Results"]],
            ["EnergySystem", "MyEnergy", "PowerGridRef"],
        )
        self.assertEqual(
            [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="MULTI_PARENT")["Results"]],
            ["Energy"],
        )
        self.assertEqual(
            [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="ROOTS")["Results"]],
            ["Policy", "Security"],
        )
        self.assertEqual(
            [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="LEAVES")["Results"]],
            ["SMR", "Storage"],
        )
        anom_labels = [r["Label"] for r in exp.search_taxonomy(self.idx, filter_mode="HAS_ANOMALY")["Results"]]
        self.assertEqual(anom_labels, ["CycA", "CycB", "EnergySystem", "MyEnergy", "PowerGridRef"])

        limited = exp.search_taxonomy(self.idx, "", limit=3)
        self.assertTrue(limited["Truncated"])
        self.assertEqual(limited["ReturnedCount"], 3)

        with self.assertRaises(exp.BaselineExplorerError):
            exp.search_taxonomy(self.idx, "", filter_mode="INVALID")

    def test_inspect_node_lineage_siblings_cycle_safety_and_orphan(self):
        detail = exp.inspect_node(self.idx, "Grid")
        self.assertEqual(detail["CT"], "電網")
        self.assertEqual(detail["DescendantCount"], 1)
        self.assertEqual(detail["Siblings"], ["Nuclear"])
        self.assertEqual(
            detail["AncestorPaths"],
            [["Policy", "Energy", "Grid"], ["Security", "Energy", "Grid"]],
        )
        self.assertFalse(detail["PathsTruncated"])
        text = exp.format_node_inspection_text(detail)
        self.assertIn("Policy → Energy → Grid", text)
        self.assertIn("Nuclear", text)

        # Cycle node must terminate cleanly without infinite recursion.
        cyc = exp.inspect_node(self.idx, "CycA")
        self.assertIn("IN_HIERARCHY_CYCLE", cyc["Anomalies"])
        self.assertTrue(cyc["PathsTruncated"])

        # Orphan ClassTable node can still be inspected.
        orphan = exp.inspect_node(self.idx, "MyEnergy")
        self.assertFalse(orphan["InTopicTree"])
        self.assertTrue(orphan["InClassTable"])
        self.assertIn("ORPHAN_CLASSTABLE_ROW", orphan["Anomalies"])

        with self.assertRaises(exp.BaselineExplorerError):
            exp.inspect_node(self.idx, "DoesNotExist")

    def test_subgraph_depth_truncation_and_xss_safe_html(self):
        sub = exp.build_node_subgraph(self.idx, "Energy", ancestor_depth=1, descendant_depth=1)
        node_names = sorted(n["Label"] for n in sub["Nodes"])
        self.assertEqual(node_names, ["Energy", "Grid", "Nuclear", "Policy", "Security"])
        center_node = next(n for n in sub["Nodes"] if n["Label"] == "Energy")
        self.assertEqual(center_node["Kind"], "CENTER")

        trunc = exp.build_node_subgraph(self.idx, "Energy", ancestor_depth=2, descendant_depth=2, max_nodes=3)
        self.assertTrue(trunc["SubgraphTruncated"])
        self.assertEqual(len(trunc["Nodes"]), 3)

        # XSS breakout payloads and Unicode line separators must be safely escaped.
        xss_root = self.root / "xss"
        xss_root.mkdir()
        xss_tree, xss_cls = _write_pair(
            xss_root,
            ["Root,Child,20261201,contains,"],
            ['Root,根,</script><img src=x onerror=alert(1)>\u2028\u2029,'],
        )
        xss_idx = exp.load_baseline_index(xss_tree, xss_cls)
        xss_sub = exp.build_node_subgraph(xss_idx, "Root")
        html_doc = exp.render_baseline_subgraph_html(xss_sub)
        self.assertIn("基準雙表局部拓撲（唯讀）", html_doc)
        self.assertNotIn("本次新增", html_doc)
        self.assertNotIn("</script><img", html_doc)
        self.assertIn("\\u003c/script\\u003e", html_doc)
        self.assertIn("\\u2028", html_doc)
        self.assertIn("\\u2029", html_doc)

    def test_cli_modes_and_error_exit_codes(self):
        # Audit JSON
        out = io.StringIO()
        with redirect_stdout(out):
            rc = exp.main(["--base-tree", str(self.tree), "--base-class", str(self.cls), "--audit", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["HealthStatus"], "ANOMALIES_DETECTED")

        # Search
        s_out = io.StringIO()
        with redirect_stdout(s_out):
            rc_s = exp.main(["--base-tree", str(self.tree), "--base-class", str(self.cls), "--search", "電網"])
        self.assertEqual(rc_s, 0)
        self.assertIn("Grid", s_out.getvalue())

        # Node
        n_out = io.StringIO()
        with redirect_stdout(n_out):
            rc_n = exp.main(["--base-tree", str(self.tree), "--base-class", str(self.cls), "--node", "Grid", "--json"])
        self.assertEqual(rc_n, 0)
        self.assertEqual(json.loads(n_out.getvalue())["CT"], "電網")

        # Subgraph
        g_out = io.StringIO()
        with redirect_stdout(g_out):
            rc_g = exp.main(["--base-tree", str(self.tree), "--base-class", str(self.cls), "--subgraph", "Energy", "--json"])
        self.assertEqual(rc_g, 0)
        self.assertEqual(json.loads(g_out.getvalue())["CenterLabel"], "Energy")

        # Partial baseline args -> exit 2
        err = io.StringIO()
        with redirect_stderr(err):
            rc_p = exp.main(["--base-tree", str(self.tree)])
        self.assertEqual(rc_p, 2)

        # Missing node -> exit 2
        err2 = io.StringIO()
        with redirect_stderr(err2):
            rc_m = exp.main(["--base-tree", str(self.tree), "--base-class", str(self.cls), "--node", "Nope"])
        self.assertEqual(rc_m, 2)


if __name__ == "__main__":
    unittest.main()
