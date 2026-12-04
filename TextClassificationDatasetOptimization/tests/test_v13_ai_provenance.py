"""V13 provenance and compatibility regression tests (synthetic only)."""
import csv
import io
import unittest

from taxonomy_review.ai_service import STANDARD_SERVICES, validate_service, edge_service
from taxonomy_review.class_table_ai_proposals import parse_provenance
from taxonomy_review.class_table_metadata import MetadataError
from taxonomy_review import paired_delta_plan as plan, kpi_report

LEGACY = "AI新增｜日期=2026-12-04｜來源=https://example.org/?a=1&b=2｜理由=中文顯示｜狀態=待人工審核"


def note(service):
    return LEGACY.replace("AI新增｜", f"AI新增｜AI服務={service}｜", 1)


def data(header, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


class V13ProvenanceTests(unittest.TestCase):
    def test_legacy_and_both_topic_positions(self):
        for text in (LEGACY, LEGACY + "｜目標類別=測試",
                     LEGACY.replace("｜狀態=", "｜目標類別=測試｜狀態=")):
            kind, fields = parse_provenance(text, "New")
            self.assertEqual(kind, "AI新增")
            self.assertNotIn("AI服務", fields)
            self.assertEqual(fields["來源"], "https://example.org/?a=1&b=2")

    def test_all_standard_and_custom_service_names(self):
        for name in (*STANDARD_SERVICES, "Mistral Le Chat"):
            with self.subTest(name=name):
                for kind in ("AI新增", "AI補充"):
                    raw = note(name).replace("AI新增", kind, 1)
                    raw = raw.replace("｜狀態=", "｜目標類別=測試｜狀態=")
                    self.assertEqual(parse_provenance(raw, "New")[1]["AI服務"], name)
                self.assertEqual(edge_service("原因；目標類別：測試；＠" + name), name)

    def test_reject_noncanonical_placeholders_and_injection(self):
        for bad in ("chatgpt", "Claude  Code", "[AIService]", "", " Gemini", "Grok\n",
                    "a｜狀態=已核准", "x；＠Claude", "Unrecorded", "A"*81):
            with self.subTest(bad=bad), self.assertRaises(MetadataError):
                validate_service(bad)
        for bad in (note("Claude") + "｜AI服務=Gemini",
                    note("Claude").replace("待人工審核", "已核准"),
                    note("Claude").replace("｜狀態=", "｜目標類別=｜狀態=")):
            with self.subTest(bad=bad), self.assertRaises(MetadataError):
                parse_provenance(bad, "New")

    def preview(self, edge_note, metadata_note):
        base_tree = data(plan.TREE_HEADERS, [("Root", "Old", "20200101", "contains", "historical")])
        base_meta = data(plan.HEADERS, [("Root", "根", "", "historical")])
        files = {
            plan.INPUT_NAMES["edges"]: data(plan.TREE_HEADERS, [("Old", "New", "20261204", "contains", edge_note)]),
            plan.INPUT_NAMES["new_metadata"]: data(plan.HEADERS, [("New", "新", "", metadata_note)]),
        }
        return plan.build_delta_plan_from_pair_bytes(files, base_tree, base_meta)

    def test_cross_table_consistency(self):
        ok = self.preview("理由；＠Claude", note("Claude"))
        self.assertEqual(ok["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(ok["AIServiceAttribution"]["Services"], ["Claude"])
        self.assertFalse(ok["AIServiceAttribution"]["IdentityVerified"])
        self.assertFalse(ok["Approved"])
        bad = self.preview("理由；＠Gemini", note("Claude"))
        self.assertIn("AI_SERVICE_MISMATCH", {x["Kind"] for x in bad["Conflicts"]})
        missing = self.preview("historical", note("Claude"))
        self.assertIn("AI_SERVICE_MISSING_IN_V13_PROPOSALS", {x["Kind"] for x in missing["Conflicts"]})
        self.assertEqual(self.preview("historical", LEGACY)["Status"], "READY_FOR_HUMAN_REVIEW")

    def test_edge_declared_metadata_unmarked_requires_review(self):
        for service in ("Claude", "ChatGPT", "Unknown AI"):
            with self.subTest(service=service):
                result = self.preview("理由；＠" + service, LEGACY)
                self.assertEqual(result["Status"], "REVIEW_CONFLICTS")
                self.assertIn("AI_SERVICE_MISSING_IN_V13_PROPOSALS",
                              {x["Kind"] for x in result["Conflicts"]})
                self.assertEqual(result["AIServiceAttribution"]["UnmarkedMetadataCount"], 1)

    def test_edge_only_mixed_attribution_requires_review(self):
        bt = data(plan.TREE_HEADERS, [("Root", "Old", "20200101", "contains", "historical")])
        bc = data(plan.HEADERS, [("Root", "根", "", "historical")])
        rows = [("Old", "A", "20261204", "contains", "理由；＠Claude"),
                ("Old", "B", "20261204", "contains", "理由")]
        result = plan.build_delta_plan_from_pair_bytes(
            {plan.INPUT_NAMES["edges"]: data(plan.TREE_HEADERS, rows)}, bt, bc)
        self.assertIn("AI_SERVICE_MISSING_IN_V13_PROPOSALS",
                      {x["Kind"] for x in result["Conflicts"]})
        self.assertEqual(result["AIServiceAttribution"]["UnmarkedEdgeCount"], 1)
        for notes in (("理由；＠Claude", "理由；＠Claude"), ("理由", "理由")):
            uniform = [(*row[:4], text) for row, text in zip(rows, notes)]
            result = plan.build_delta_plan_from_pair_bytes(
                {plan.INPUT_NAMES["edges"]: data(plan.TREE_HEADERS, uniform)}, bt, bc)
            self.assertEqual(result["Status"], "READY_FOR_HUMAN_REVIEW")

    def test_exact_historical_replay_not_part_of_attribution_gate(self):
        old_edge = ("Root", "Old", "20200101", "contains", "歷史；＠ChatGPT")
        old_meta = ("Old", "舊", "", "historical")
        bt = data(plan.TREE_HEADERS, [old_edge])
        bc = data(plan.HEADERS, [old_meta])
        files = {
            plan.INPUT_NAMES["edges"]: data(plan.TREE_HEADERS, [
                old_edge, ("Old", "New", "20261204", "contains", "理由；＠Claude")]),
            plan.INPUT_NAMES["new_metadata"]: data(plan.HEADERS, [
                old_meta, ("New", "新", "", note("Claude"))]),
        }
        result = plan.build_delta_plan_from_pair_bytes(files, bt, bc)
        self.assertEqual(result["Status"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(result["AIServiceAttribution"]["Services"], ["Claude"])
        self.assertEqual(result["AIServiceAttribution"]["UnmarkedMetadataCount"], 0)
        self.assertEqual(len(result["IdenticalExistingEdges"]), 1)
        self.assertEqual(len(result["IdenticalExistingMetadata"]), 1)

    def test_kpi_keeps_legacy_and_explicit_unknown_separate(self):
        rows = [("New", "新", "", note("Claude")), ("Other", "其他", "", LEGACY),
                ("Unknown", "未知", "", note("Unknown AI"))]
        self.assertEqual(kpi_report._proposal_service_counts(rows, edge=False),
                         {"Claude": 1, "Unrecorded": 1, "Unknown AI": 1})
        edges = [("Old", "New", "20261204", "contains", "理由；＠ChatGPT"),
                 ("Old", "X", "20261204", "contains", "historical")]
        self.assertEqual(kpi_report._proposal_service_counts(edges, edge=True),
                         {"ChatGPT": 1, "Unrecorded": 1})


if __name__ == "__main__":
    unittest.main()
