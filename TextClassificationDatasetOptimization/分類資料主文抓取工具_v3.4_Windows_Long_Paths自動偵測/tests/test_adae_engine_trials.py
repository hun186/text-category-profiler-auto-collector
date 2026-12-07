"""Offline synthetic evidence: static engine trial receipts, not quality ground truth."""
import json
import unittest
from unittest.mock import patch

import scrape_articles as scraper
from adae_engine_trials import run_trial, serialize_trials, ENGINES
import test_adae_body_contract as fixtures
from test_adae_body_quality import MIXED, BODY


class EngineTrialTests(unittest.TestCase):
    def test_actual_extractor_calls_and_selected_static(self):
        trials = []
        with patch.object(scraper, "trafilatura", None), \
                patch.object(scraper, "Document", None), \
                patch.object(scraper, "extract_with_bs4", return_value=BODY) as bs, \
                patch.object(scraper, "extract_public_article_body", return_value="short") as ld:
            text, engine = scraper.extract_html("<html></html>", "https://example.org", trial_records=trials)
        self.assertEqual((text, engine), (BODY, "beautifulsoup"))
        self.assertEqual(bs.call_count, 1)
        self.assertEqual(ld.call_count, 1)
        result = json.loads(serialize_trials(trials, engine))
        self.assertEqual([t["engine"] for t in result["trials"]], list(ENGINES))
        self.assertEqual([t["outcome"] for t in result["trials"]],
                         ["UNAVAILABLE", "UNAVAILABLE", "USABLE", "REJECTED"])
        self.assertEqual([t["selected_static"] for t in result["trials"]], [False, False, True, False])
        self.assertIsNone(result["trials"][0]["elapsed_us"])
        self.assertGreaterEqual(result["trials"][2]["elapsed_us"], 0)
        self.assertNotIn(BODY, serialize_trials(trials, engine))

    def test_error_payload_never_recorded(self):
        def fail():
            raise ValueError("private URL or content")
        body, trial = run_trial("json-ld", fail, 500, lambda _: False)
        self.assertEqual(body, "")
        self.assertEqual(trial.outcome, "ERROR")
        self.assertNotIn("private", repr(trial))

    def test_blocked_candidate_is_not_usable(self):
        _, trial = run_trial("beautifulsoup", lambda: BODY, 500, lambda _: True)
        self.assertEqual(trial.outcome, "BLOCKED")

    def test_recrawl_fallback_keeps_trial_receipt(self):
        trials = []
        with patch.object(scraper, "trafilatura", None), \
                patch.object(scraper, "Document", None), \
                patch.object(scraper, "extract_with_bs4", return_value="short"), \
                patch.object(scraper, "extract_public_article_body", return_value=""):
            _, engine = scraper.extract_html("<html></html>", "https://example.org", trial_records=trials)
        receipt = serialize_trials(trials, engine)
        fetched = scraper.FetchResult("https://example.org/article", False, error="quality rejected",
                                      static_engine_trials=receipt)
        rows, files = fixtures.ScraperReuseIntegrationTests().run_case(
            [fixtures.framed(MIXED)], "adaptive", 1, fetched=fetched)
        self.assertEqual(len(files), 1)
        self.assertEqual(rows[0]["正文取得方式"], "Stage1Reuse")
        self.assertEqual(rows[0]["靜態引擎試驗JSON"], receipt)

    def test_direct_reuse_has_no_engine_trials(self):
        rows, files = fixtures.ScraperReuseIntegrationTests().run_case(
            [fixtures.framed()], "adaptive", 0)
        self.assertEqual(rows[0]["靜態引擎試驗JSON"], "")


if __name__ == "__main__":
    unittest.main()
