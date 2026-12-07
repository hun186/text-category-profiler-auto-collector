"""Wire v1 and archived report aggregation regressions; synthetic receipts only."""
import json
import unittest
from taxonomy_review import adae_history as history
from taxonomy_review.adae_trial_history import FIELD, ENGINES, parse_receipt
from taxonomy_review.adae_provenance_audit import REQUIRED
from test_adae_history import row, report


def receipt(elapsed=1000):
    trials = []
    for engine, outcome in zip(ENGINES, ("USABLE", "UNAVAILABLE", "REJECTED", "EMPTY")):
        t = dict(engine=engine, outcome=outcome, elapsed_us=None if outcome == "UNAVAILABLE" else elapsed,
                 effective_chars=1000 if outcome == "USABLE" else 5 if outcome == "REJECTED" else 0,
                 noise_chars=10 if outcome == "USABLE" else 0, suspect=outcome == "REJECTED",
                 quality_reason="BODY_CANDIDATE" if outcome == "USABLE" else
                                "INSUFFICIENT_BODY" if outcome == "REJECTED" else "",
                 selected_static=outcome == "USABLE")
        trials.append(t)
    return json.dumps({"version":1,"scope":"STATIC_HTML_EXTRACTION_ONLY","trials":trials})


def crawler(url="https://example.org/a", raw=None, label="A", name="body.txt", method="Stage2Crawler"):
    return {**row(url=url, method=method, label=label, name=name,
                  status="失敗" if method == "NotFetched" else "成功"),
            FIELD: receipt() if raw is None else raw}


def parse(rows):
    return history.parse_report(report(rows, tuple(REQUIRED) + (FIELD,)))


class TrialHistoryTests(unittest.TestCase):
    def test_per_engine_unique_url_and_unavailable_denominator(self):
        a = parse([crawler(), crawler(label="B")])["EngineTrialHistory"]
        self.assertEqual(a["ReceiptStatusCounts"], {"VALID":1})
        by = {r["Engine"]:r for r in a["ByDomainAndEngine"]}
        self.assertEqual(by["trafilatura"]["ReportedUsableRatePct"], 100)
        self.assertEqual(by["trafilatura"]["MeanExtractionMs"], 1)
        self.assertEqual(by["trafilatura"]["MeanUsableEffectiveChars"], 1000)
        self.assertEqual(by["readability"]["Attempted"], 0)
        self.assertIsNone(by["readability"]["ReportedUsableRatePct"])
        self.assertEqual(by["beautifulsoup"]["ReportedUsableRatePct"], 0)

    def test_reuse_fallback_not_discarded(self):
        a = parse([crawler(method="Stage1Reuse")])["EngineTrialHistory"]
        self.assertEqual(a["ReceiptStatusCounts"], {"VALID":1})
        self.assertEqual(len(a["ByDomainAndEngine"]), 4)

    def test_invalid_and_conflicting_optional_receipts_do_not_destroy_existing_kpi(self):
        a = parse([crawler(), crawler(label="B", raw=receipt(2000)),
                   crawler("https://example.org/b", raw="{", name="b.txt"),
                   crawler("https://example.org/c", raw="", name="c.txt"),
                   crawler("https://example.org/d", method="NotFetched"),
                   crawler("https://example.org/e", name="e.txt")])
        self.assertEqual(a["Status"], "REPORT_AVAILABLE")
        self.assertEqual(a["ReportedUniqueUrls"], 5)
        self.assertEqual(a["EngineTrialHistory"]["ReceiptStatusCounts"],
                         {"CONFLICTING":1,"INVALID":2,"MISSING":1,"VALID":1})

    def test_invalid_shape_types_selection_and_duplicate_keys(self):
        for field, value in [("elapsed_us", True), ("effective_chars", -1), ("outcome", []),
                             ("quality_reason", "PRIVATE"), ("selected_static", False)]:
            v = json.loads(receipt())
            v["trials"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse_receipt(json.dumps(v))
        with self.assertRaises(ValueError):
            parse_receipt(receipt().replace('"version": 1','"version": 1, "version": 1'))
        with self.assertRaises(ValueError):
            parse_receipt("x"*8193)

    def test_legacy_and_excluded_hosts(self):
        old = history.parse_report(report([crawler()]))["EngineTrialHistory"]
        self.assertFalse(old["FieldAvailable"])
        self.assertEqual(old["ByDomainAndEngine"], [])
        a = parse([crawler("http://127.0.0.1/a")])["EngineTrialHistory"]
        self.assertEqual(a["ReceiptStatusCounts"], {"EXCLUDED_HOST":1})

    def test_weighted_across_tasks_not_average_of_averages(self):
        a = parse([crawler(raw=receipt(1000))])
        b = parse([crawler(raw=receipt(4000)), crawler("https://example.org/b", raw=receipt(4000), name="b.txt")])
        r = history.aggregate([{"Month":"2026-12","ADAEHistory":a},
            {"Month":"2026-12","ADAEHistory":b}])["EngineTrialHistory"]
        t = next(x for x in r["ByDomainAndEngine"] if x["Engine"] == "trafilatura")
        self.assertEqual(t["Attempted"], 3)
        self.assertEqual(t["MeanExtractionMs"], 3)
        self.assertEqual(r["ReportsWithTrialField"], 2)

if __name__ == "__main__":
    unittest.main()
