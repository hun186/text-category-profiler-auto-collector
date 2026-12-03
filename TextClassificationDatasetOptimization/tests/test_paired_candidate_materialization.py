import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review.paired_version_store import make_pair_version, PairVersion
from taxonomy_review.paired_candidate_materialization import (
    materialize_candidate_pair, MaterializationError,
)

NOTE = "AI新增｜日期=2026-11-30｜來源=類別結構分析｜理由=中文顯示｜狀態=待人工審核"


def csv_bytes(header, rows, newline="\n", bom=False):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator=newline)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig" if bom else "utf-8")


class MaterializationTests(unittest.TestCase):
    def setUp(self):
        self.original_edges = [("Root", "Old", "20200101", "", "historic, note"),
                               ("Root", "Old", "20200101", "", "historic, note")]
        self.original_meta = [("Root", "根", "第一行\r\n第二行", "old")]
        # Preserve BOM, mixed original newlines, and absent final newline.
        tree = csv_bytes(delta.TREE_HEADERS, self.original_edges, "\n", True).rstrip(b"\n")
        meta = csv_bytes(delta.HEADERS, self.original_meta, "\r\n")
        self.base = make_pair_version(tree, meta)
        self.edges = [("Old", "New", "20261130", "contains", "quoted, value")]
        self.meta = [("New", "新", "line 1\r\nline 2", NOTE)]
        self.candidates = {
            delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, self.edges),
            delta.INPUT_NAMES["new_metadata"]: csv_bytes(delta.HEADERS, self.meta),
        }

    def preview(self, labels=None):
        return delta.build_delta_plan_from_pair_bytes(
            self.candidates, self.base.tree_bytes, self.base.class_bytes,
            cleaned_labels=labels)

    def materialize(self, labels=None, review=None):
        report, pair = materialize_candidate_pair(
            self.base, self.candidates, self.preview(labels) if review is None else review,
            cleaned_labels=labels)
        self.assertFalse(report["Approved"])
        self.assertFalse(report["FilesModified"])
        self.assertFalse(report["CommittedGeneration"])
        self.assertTrue(report["RoundTripVerified"])
        self.assertTrue(report["ReplayNoOpVerified"])
        return report, pair

    def test_preserve_exact_bytes_and_historical_duplicate_rows(self):
        r, pair = self.materialize(["New"])
        self.assertTrue(pair.tree_bytes.startswith(self.base.tree_bytes))
        self.assertTrue(pair.class_bytes.startswith(self.base.class_bytes))
        self.assertEqual(delta._parse_csv_bytes(pair.tree_bytes, delta.TREE_HEADERS, "tree")[2],
                         self.original_edges + self.edges)
        self.assertEqual(delta._parse_csv_bytes(pair.class_bytes, delta.HEADERS, "meta")[2],
                         self.original_meta + self.meta)
        self.assertEqual(r["AddedRows"], {"TopicTree": 1, "ClassTable": 1})
        self.assertNotEqual(pair.version_id, self.base.version_id)

    def test_metadata_optional_and_unchanged_bytes_exact(self):
        del self.candidates[delta.INPUT_NAMES["new_metadata"]]
        _, pair = self.materialize(["New"])
        self.assertEqual(pair.class_bytes, self.base.class_bytes)

    def test_existing_node_metadata_only(self):
        self.candidates = {
            delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, []),
            delta.INPUT_NAMES["old_node_metadata"]: csv_bytes(delta.HEADERS, [("Old", "舊", "", NOTE)]),
        }
        r, pair = self.materialize(["Old"])
        self.assertEqual(pair.tree_bytes, self.base.tree_bytes)
        self.assertEqual(r["AddedRows"], {"TopicTree": 0, "ClassTable": 1})

    def test_exact_replay_leaves_version_unchanged(self):
        self.candidates = {
            delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, [self.original_edges[0]]),
            delta.INPUT_NAMES["old_node_metadata"]: csv_bytes(delta.HEADERS, self.original_meta),
        }
        r, pair = self.materialize()
        self.assertTrue(r["NoChanges"])
        self.assertEqual(pair, self.base)

    def test_editing_report_cannot_bypass_recomputed_plan(self):
        report = self.preview()
        report["ProposedEdgeAdditions"] = []
        with self.assertRaisesRegex(MaterializationError, "review changed"):
            self.materialize(review=report)

    def test_stale_candidate_and_baseline(self):
        report = self.preview()
        original = self.candidates[delta.INPUT_NAMES["edges"]]
        self.candidates[delta.INPUT_NAMES["edges"]] = original + b"Old,Other,20261130,contains,new\n"
        with self.assertRaisesRegex(MaterializationError, "review changed"):
            self.materialize(review=report)
        self.candidates[delta.INPUT_NAMES["edges"]] = original
        self.base = make_pair_version(self.base.tree_bytes + b"\n",
                                      self.base.class_bytes)
        with self.assertRaisesRegex(MaterializationError, "review changed"):
            self.materialize(review=report)

    def test_same_legacy_plan_id_different_cleaned_labels_rejected(self):
        review = self.preview(["Old"])
        self.assertEqual(review["PlanId"], self.preview(["New"])["PlanId"])
        with self.assertRaisesRegex(MaterializationError, "review changed"):
            self.materialize(["New"], review=review)

    def test_missing_label_cycle_case_and_revision_stop(self):
        with self.assertRaisesRegex(MaterializationError, "unresolved"):
            self.materialize(["Missing"])
        for edge in (("Old", "Root", "", "contains", ""),
                     ("Old", "old", "", "contains", "")):
            self.candidates = {delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, [edge])}
            with self.assertRaisesRegex(MaterializationError, "unresolved"):
                self.materialize()
        self.candidates = {
            delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, []),
            delta.INPUT_NAMES["revisions"]: csv_bytes(("ClassLabel", "NewCT"), [("Root", "新根")]),
        }
        with self.assertRaisesRegex(MaterializationError, "unresolved"):
            self.materialize()

    def test_report_json_roundtrip_and_determinism(self):
        review = json.loads(json.dumps(self.preview(["New"])))
        a, pair = self.materialize(["New"], review=review)
        b, other = self.materialize(["New"])
        self.assertEqual(a, b)
        self.assertEqual(pair, other)
        self.assertNotEqual(a["MaterializationId"], self.materialize(["Old"])[0]["MaterializationId"])

    def test_file_adapter_matches_pure_adapter_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, meta = Path(tmp) / "tree.csv", Path(tmp) / "meta.csv"
            tree.write_bytes(self.base.tree_bytes)
            meta.write_bytes(self.base.class_bytes)
            before = {p: p.read_bytes() for p in Path(tmp).iterdir()}
            report = delta.build_delta_plan_from_bytes(self.candidates, tree, meta, cleaned_labels=["New"])
            self.assertEqual(report, self.preview(["New"]))
            self.materialize(["New"], review=report)
            self.assertEqual(before, {p: p.read_bytes() for p in Path(tmp).iterdir()})

    def test_forged_pair_rejected(self):
        forged = PairVersion("0"*64, self.base.tree_bytes, self.base.class_bytes,
                             self.base.tree_sha256, self.base.class_sha256)
        with self.assertRaisesRegex(MaterializationError, "invalid baseline"):
            materialize_candidate_pair(forged, self.candidates, self.preview())

    def test_existing_metadata_change_never_materialized(self):
        self.candidates = {
            delta.INPUT_NAMES["edges"]: csv_bytes(delta.TREE_HEADERS, []),
            delta.INPUT_NAMES["old_node_metadata"]: csv_bytes(delta.HEADERS, [("Root", "修改", "", NOTE)]),
        }
        with self.assertRaisesRegex(MaterializationError, "unresolved"):
            self.materialize()
