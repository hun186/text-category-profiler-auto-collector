import csv
import io
import unittest

from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_three_way_merge as merge
from taxonomy_review import paired_version_store as store
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS

NOTE_A = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=任務A新增｜狀態=待人工審核"
NOTE_B = "AI新增｜日期=2026-12-03｜來源=類別結構分析｜理由=任務B新增｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def make_candidates(edges, new_meta=None):
    data = {INPUT_NAMES["edges"]: csv_bytes(TREE_HEADERS, edges)}
    if new_meta is not None:
        data[INPUT_NAMES["new_metadata"]] = csv_bytes(HEADERS, new_meta)
    return data


class PairedThreeWayMergeTests(unittest.TestCase):
    def setUp(self):
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [
                ("Root", "A", "", "", "old"),
                ("Root", "B", "", "", "old"),
            ]),
            csv_bytes(HEADERS, [
                ("Root", "根", "", "old"),
                ("A", "甲", "", "old"),
                ("B", "乙", "", "old"),
            ]),
        )

    def test_disjoint_tasks_merge_cleanly_with_sequential_commit_equivalence(self):
        t1_bytes = make_candidates(
            [("A", "A1", "20261203", "contains", "AI新增")],
            [("A1", "甲一", "說明A1", NOTE_A)],
        )
        t2_bytes = make_candidates(
            [("B", "B1", "20261203", "contains", "AI新增")],
            [("B1", "乙一", "說明B1", NOTE_B)],
        )
        r1 = delta.build_delta_plan_from_pair_bytes(
            t1_bytes, self.base.tree_bytes, self.base.class_bytes, cleaned_labels=["A1"]
        )
        report, merged = merge.preview_three_way_merge(
            self.base,
            [
                {
                    "TaskId": "task-1",
                    "BaseVersionId": self.base.version_id,
                    "CandidateBytes": t1_bytes,
                    "CleanedLabels": ["A1"],
                    "ExpectedReview": r1,
                },
                {
                    "TaskId": "task-2",
                    "BaseVersionId": self.base.version_id,
                    "CandidateBytes": t2_bytes,
                    "CleanedLabels": ["B1"],
                },
            ],
        )
        self.assertEqual(report["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(report["Conflicts"], [])
        self.assertTrue(report["SequentialCommitEquivalenceVerified"])
        self.assertTrue(report["ReplayNoOpVerified"])
        self.assertFalse(report["SilentResolutionAllowed"])
        self.assertFalse(report["Approved"])
        self.assertFalse(report["FilesModified"])
        self.assertEqual(report["AddedRows"], {"TopicTree": 2, "ClassTable": 2})
        self.assertEqual(report["SerializedTaskOrder"], ["task-1", "task-2"])
        self.assertEqual(len(report["SequentialCommitSteps"]), 2)
        self.assertEqual(report["SequentialCommitSteps"][-1]["ResultVersionId"], merged.version_id)
        self.assertTrue(merged.tree_bytes.startswith(self.base.tree_bytes))
        self.assertTrue(merged.class_bytes.startswith(self.base.class_bytes))

    def test_identical_shared_additions_explicitly_disclosed_not_silently_collapsed(self):
        shared_edge = ("A", "Shared", "20261203", "contains", "AI新增")
        shared_meta = ("Shared", "共用", "共用說明", NOTE_A)
        t1 = make_candidates([shared_edge], [shared_meta])
        t2 = make_candidates(
            [shared_edge, ("B", "Only2", "20261203", "contains", "AI新增")],
            [shared_meta, ("Only2", "獨二", "說明2", NOTE_B)],
        )
        report, merged = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "task-1", "CandidateBytes": t1, "CleanedLabels": ["Shared"]},
                {"TaskId": "task-2", "CandidateBytes": t2, "CleanedLabels": ["Shared", "Only2"]},
            ],
        )
        self.assertEqual(report["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(len(report["SharedIdenticalEdgeAdditions"]), 1)
        self.assertEqual(report["SharedIdenticalEdgeAdditions"][0]["TaskIds"], ["task-1", "task-2"])
        self.assertEqual(len(report["SharedIdenticalMetadataAdditions"]), 1)
        self.assertEqual(report["SharedIdenticalMetadataAdditions"][0]["ClassLabel"], "Shared")
        self.assertEqual(report["AddedRows"], {"TopicTree": 2, "ClassTable": 2})
        self.assertIsNotNone(merged)

    def test_cross_task_hierarchy_cycle_blocks_merge_even_when_each_task_is_valid_alone(self):
        # Task 1 adds A -> B; Task 2 adds B -> A. Valid individually, cyclic combined.
        t1 = make_candidates([("A", "B", "20261203", "contains", "AI新增")])
        t2 = make_candidates([("B", "A", "20261203", "contains", "AI新增")])
        report, merged = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "task-1", "CandidateBytes": t1},
                {"TaskId": "task-2", "CandidateBytes": t2},
            ],
        )
        self.assertEqual(report["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(merged)
        self.assertIsNone(report["MergedCandidateVersionId"])
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_HIERARCHY_CYCLE" for c in report["Conflicts"]))

    def test_cross_task_attribute_relation_metadata_case_and_asymmetry_conflicts_block(self):
        # 1) Same edge key with differing Date/Note -> CROSS_TASK_EDGE_ATTRIBUTE_CONFLICT.
        rep_attr, merged_attr = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "t1", "CandidateBytes": make_candidates([("A", "X", "20261201", "contains", "AI新增")])},
                {"TaskId": "t2", "CandidateBytes": make_candidates([("A", "X", "20261202", "contains", "AI新增")])},
            ],
        )
        self.assertEqual(rep_attr["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertIsNone(merged_attr)
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_EDGE_ATTRIBUTE_CONFLICT" for c in rep_attr["Conflicts"]))

        # 2) Same (parent, child) with differing relation -> CROSS_TASK_EDGE_RELATION_CONFLICT.
        rep_rel, _ = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "t1", "CandidateBytes": make_candidates([("A", "X", "20261203", "contains", "AI新增")])},
                {"TaskId": "t2", "CandidateBytes": make_candidates([("A", "X", "20261203", "related", "AI新增")])},
            ],
        )
        self.assertEqual(rep_rel["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_EDGE_RELATION_CONFLICT" for c in rep_rel["Conflicts"]))

        # 3) Divergent ClassTable metadata -> CROSS_TASK_METADATA_CONFLICT.
        rep_meta, _ = merge.preview_three_way_merge(
            self.base,
            [
                {
                    "TaskId": "t1",
                    "CandidateBytes": make_candidates(
                        [("A", "X", "20261203", "contains", "AI新增")],
                        [("X", "名一", "說明一", NOTE_A)],
                    ),
                },
                {
                    "TaskId": "t2",
                    "CandidateBytes": make_candidates(
                        [("A", "X", "20261203", "contains", "AI新增")],
                        [("X", "名二", "說明二", NOTE_B)],
                    ),
                },
            ],
        )
        self.assertEqual(rep_meta["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_METADATA_CONFLICT" for c in rep_meta["Conflicts"]))

        # 4) Case-insensitive node collision across tasks -> CROSS_TASK_NODE_CASE_COLLISION.
        rep_case, _ = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "t1", "CandidateBytes": make_candidates([("A", "FinTech", "20261203", "contains", "AI新增")])},
                {"TaskId": "t2", "CandidateBytes": make_candidates([("B", "fintech", "20261203", "contains", "AI新增")])},
            ],
        )
        self.assertEqual(rep_case["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_NODE_CASE_COLLISION" for c in rep_case["Conflicts"]))

        # 5) One task adds new node without metadata while other adds same new node with metadata.
        rep_asym, _ = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "t1", "CandidateBytes": make_candidates([("A", "X", "20261203", "contains", "AI新增")])},
                {
                    "TaskId": "t2",
                    "CandidateBytes": make_candidates(
                        [("A", "X", "20261203", "contains", "AI新增")],
                        [("X", "名一", "說明一", NOTE_A)],
                    ),
                },
            ],
        )
        self.assertEqual(rep_asym["Status"], "MERGE_CONFLICTS_BLOCKED")
        self.assertTrue(any(c["Kind"] == "CROSS_TASK_NEW_NODE_METADATA_ASYMMETRY" for c in rep_asym["Conflicts"]))

    def test_mismatched_base_version_duplicate_task_id_and_stale_review_rejected(self):
        t1 = make_candidates([("A", "A1", "20261203", "contains", "AI新增")])
        t2 = make_candidates([("B", "B1", "20261203", "contains", "AI新增")])
        with self.assertRaisesRegex(merge.ThreeWayMergeError, "base version differs"):
            merge.preview_three_way_merge(
                self.base,
                [
                    {"TaskId": "t1", "BaseVersionId": "0" * 64, "CandidateBytes": t1},
                    {"TaskId": "t2", "CandidateBytes": t2},
                ],
            )
        with self.assertRaisesRegex(merge.ThreeWayMergeError, "duplicate TaskId"):
            merge.preview_three_way_merge(
                self.base,
                [
                    {"TaskId": "same", "CandidateBytes": t1},
                    {"TaskId": "same", "CandidateBytes": t2},
                ],
            )
        with self.assertRaisesRegex(merge.ThreeWayMergeError, "at least 2 tasks"):
            merge.preview_three_way_merge(self.base, [{"TaskId": "only", "CandidateBytes": t1}])

    def test_within_task_multi_relation_edges_merge_cleanly_with_disjoint_task(self):
        t1 = make_candidates([
            ("A", "B", "20261203", "contains", "AI新增"),
            ("A", "B", "20261203", "related", "AI新增"),
        ])
        t2 = make_candidates([("B", "C", "20261203", "contains", "AI新增")])
        report, merged = merge.preview_three_way_merge(
            self.base,
            [
                {"TaskId": "t1", "CandidateBytes": t1},
                {"TaskId": "t2", "CandidateBytes": t2},
            ],
        )
        self.assertEqual(report["Status"], "MERGE_READY_FOR_HUMAN_REVIEW")
        self.assertEqual(report["Conflicts"], [])
        self.assertEqual(report["AddedRows"], {"TopicTree": 3, "ClassTable": 0})
        self.assertTrue(report["SequentialCommitEquivalenceVerified"])
        self.assertIsNotNone(merged)

        # Partial subset relation mismatch must block identically in BOTH task orders.
        t_only_contains = make_candidates([("A", "B", "20261203", "contains", "AI新增")])
        for order in (
            [{"TaskId": "t1", "CandidateBytes": t1}, {"TaskId": "t_sub", "CandidateBytes": t_only_contains}],
            [{"TaskId": "t_sub", "CandidateBytes": t_only_contains}, {"TaskId": "t1", "CandidateBytes": t1}],
        ):
            with self.subTest(order=[x["TaskId"] for x in order]):
                rep_sub, merged_sub = merge.preview_three_way_merge(self.base, order)
                self.assertEqual(rep_sub["Status"], "MERGE_CONFLICTS_BLOCKED")
                self.assertIsNone(merged_sub)
                self.assertTrue(
                    any(c["Kind"] == "CROSS_TASK_EDGE_RELATION_CONFLICT" for c in rep_sub["Conflicts"])
                )


