import csv
import tempfile
import unittest
from pathlib import Path
from taxonomy_review import paired_delta_plan as plan

NOTE = "AI新增｜日期=2026-11-30｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


class PairedDeltaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.candidates = self.root / "candidate"
        self.candidates.mkdir()
        self.tree = self.root / "tree.csv"
        self.meta = self.root / "class.csv"
        self.original = [("Root", "Old", "20200101", "", ""),
                         ("Old", "Existing", "20200101", "contains", "old")]
        self.original_meta = [("Root", "根", "", "historical")]
        self.write(self.tree, plan.TREE_HEADERS, self.original)
        self.write(self.meta, plan.HEADERS, self.original_meta)
        self.edges = [("Old", "New", "20261130", "contains", "new"),
                      ("New", "Leaf", "20261130", "contains", "new")]
        self.put("edges", self.edges)

    def write(self, path, header, rows):
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)

    def put(self, role, rows, header=None):
        self.write(self.candidates / plan.INPUT_NAMES[role],
                   header or (plan.TREE_HEADERS if role == "edges" else plan.HEADERS), rows)

    def preview(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*.csv")}
        report = plan.build_delta_plan(self.candidates, self.tree, self.meta)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.csv")})
        self.assertFalse(report["Approved"])
        self.assertFalse(report["FilesModified"])
        return report

    def kinds(self, report):
        return {x["Kind"] for x in report["Conflicts"]}

    def test_optional_metadata_and_old_node_supplement(self):
        self.put("new_metadata", [("New", "新", "", NOTE+"｜目標類別=測試")])
        self.put("old_node_metadata", [("Old", "舊", "", NOTE)])
        r = self.preview()
        self.assertEqual(r["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(set(r["ProposedMetadataAdditions"]), {"New", "Old"})
        self.assertEqual(r["NewGraphNodesWithoutMetadata"], ["Leaf"])
        self.assertEqual(r["PlanId"], self.preview()["PlanId"])

    def test_no_metadata_is_valid(self):
        r = self.preview()
        self.assertEqual(r["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(r["NewGraphNodesWithoutMetadata"], ["Leaf", "New"])

    def test_exact_existing_edge_noop_and_legacy_edge_conflict(self):
        exact = self.original[1]
        self.put("edges", [exact, ("Root", "Old", "20261130", "contains", "new")])
        r = self.preview()
        self.assertEqual(r["IdenticalExistingEdges"], [exact])
        self.assertIn("LEGACY_HIERARCHY_EDGE_EXISTS", self.kinds(r))
        self.assertEqual(r["ProposedEdgeAdditions"], [])

    def test_existing_metadata_and_edge_change_not_overwritten(self):
        self.put("edges", [("Old", "Existing", "20261130", "contains", "changed")])
        self.put("old_node_metadata", [("Root", "修改", "", NOTE)])
        r = self.preview()
        self.assertEqual(self.kinds(r), {"EXISTING_EDGE_METADATA_DIFFERS",
                                         "EXISTING_METADATA_DIFFERS_OR_ORPHAN"})

    def test_new_cycle_via_legacy_blank_and_case_conflict(self):
        self.put("edges", [("Existing", "Root", "20261130", "contains", ""),
                           ("Old", "old", "20261130", "contains", "")])
        r = self.preview()
        self.assertIn("NEW_HIERARCHY_CYCLE", self.kinds(r))
        self.assertIn("CASE_OR_WHITESPACE_COLLISION", self.kinds(r))

    def test_duplicate_unanchored_and_wrong_metadata_scope(self):
        self.put("edges", [self.edges[0], self.edges[0], ("X", "Y", "20261130", "contains", "")])
        self.put("new_metadata", [("Old", "舊", "", NOTE)])
        r = self.preview()
        self.assertTrue({"DUPLICATE_CANDIDATE_EDGE", "NEW_NODES_WITHOUT_BASE_HIERARCHY_PATH",
                         "METADATA_SCOPE_MISMATCH"} <= self.kinds(r))

    def test_explicit_revision_is_preserved_only(self):
        self.put("revisions", [("Root", "根", "新根")], ("ClassLabel", "OldCT", "NewCT"))
        r = self.preview()
        self.assertIn("EXPLICIT_METADATA_REVISION_REVIEW_REQUIRED", self.kinds(r))
        self.assertEqual(r["ExplicitRevisionReviewOnly"]["Rows"], [("Root", "根", "新根")])

    def test_input_byte_change_invalidates_plan(self):
        a = self.preview()["PlanId"]
        self.put("edges", [(*self.edges[0][:4], "changed"), self.edges[1]])
        self.assertNotEqual(a, self.preview()["PlanId"])

    def test_replay_identical_metadata_and_graph(self):
        row = ("New", "新", "", NOTE)
        self.write(self.tree, plan.TREE_HEADERS, self.original + self.edges)
        self.write(self.meta, plan.HEADERS, self.original_meta + [row])
        self.put("new_metadata", [row])
        r = self.preview()
        self.assertEqual(r["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(r["ProposedEdgeAdditions"], [])
        self.assertEqual(r["ProposedMetadataAdditions"], {})
        self.assertIn("New", r["IdenticalExistingMetadata"])

    def test_malformed_csv_fails_closed(self):
        self.put("edges", [("a", "b")])
        with self.assertRaises(plan.MetadataError):
            self.preview()

    def test_exact_legacy_blank_edge_replay(self):
        self.put("edges", [self.original[0]])
        r = self.preview()
        self.assertEqual(r["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(r["IdenticalExistingEdges"], [self.original[0]])
        self.assertEqual(r["ProposedEdgeAdditions"], [])

    def test_new_blank_relation_still_rejected(self):
        self.put("edges", [("Old", "New", "20261130", "", "")])
        with self.assertRaisesRegex(plan.MetadataError, "explicit relation"):
            self.preview()

    def test_exact_historical_metadata_replay_without_provenance(self):
        self.put("old_node_metadata", [self.original_meta[0]])
        r = self.preview()
        self.assertEqual(r["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertIn("Root", r["IdenticalExistingMetadata"])
        self.assertEqual(r["ProposedMetadataAdditions"], {})

    def test_new_metadata_still_requires_provenance(self):
        self.put("new_metadata", [("New", "新", "", "historical")])
        with self.assertRaises(plan.MetadataError):
            self.preview()

    def test_changed_historical_notes_conflict_without_overwrite(self):
        self.put("old_node_metadata", [("Root", "根", "", "changed historical")])
        r = self.preview()
        self.assertIn("EXISTING_METADATA_DIFFERS_OR_ORPHAN", self.kinds(r))
        self.assertEqual(r["ProposedMetadataAdditions"], {})
