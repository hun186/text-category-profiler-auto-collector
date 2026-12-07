"""Historical report domain observations: not engine performance or body quality."""
import unittest
from taxonomy_review import adae_history as history
from taxonomy_review.adae_domain_observations import hostname, SCOPE
from taxonomy_review.adae_provenance_audit import REQUIRED
from test_adae_history import row, report


def crawler(url, method="", status="成功", label="A", name="body.txt"):
    return {**row(url=url, method="Stage2Crawler", status=status, label=label, name=name),
            "擷取方法": method}


class DomainObservationTests(unittest.TestCase):
    def parse(self, rows):
        return history.parse_report(report(rows, tuple(REQUIRED) + ("擷取方法",)))

    def test_only_actual_crawler_rows_unique_per_task(self):
        rows = [crawler("https://EXAMPLE.org/a", "trafilatura"),
                crawler("https://EXAMPLE.org/a", "trafilatura", label="B"),
                crawler("https://example.org/b", "readability", "失敗"),
                crawler("https://example.org/c", "beautifulsoup", name="c.txt"),
                row(url="https://example.org/reused", name="reuse.txt"),
                row(url="https://example.org/notfetched", method="NotFetched", status="失敗")]
        result = self.parse(rows)["DomainObservations"]
        self.assertEqual(result["Scope"], SCOPE)
        self.assertEqual(result["ByDomain"], [{
            "Domain": "example.org", "ReportedCrawlerUrls": 3,
            "ReportedSuccessfulCrawlerUrls": 2,
            "SelectedEngineCounts": {"beautifulsoup": 1, "trafilatura": 1}}])

    def test_conflicting_and_unknown_engines_not_attributed(self):
        result = self.parse([crawler("https://example.org/a", "trafilatura"),
            crawler("https://example.org/a", "readability", label="B"),
            crawler("https://example.org/b", "arbitrary report string", name="b.txt"),
            crawler("https://example.org/c", "", name="c.txt")])["DomainObservations"]
        self.assertEqual(result["ByDomain"][0]["SelectedEngineCounts"],
                         {"Conflicting": 1, "Other": 1, "Unrecorded": 1})

    def test_old_report_without_engine_field_still_usable(self):
        r = history.parse_report(report([crawler("https://example.org/a", "trafilatura")]))
        self.assertEqual(r["Status"], "REPORT_AVAILABLE")
        self.assertFalse(r["DomainObservations"]["EngineFieldAvailable"])
        self.assertEqual(r["DomainObservations"]["ByDomain"][0]["SelectedEngineCounts"],
                         {"Unrecorded": 1})

    def test_hostname_no_path_or_credentials_and_skip_local(self):
        self.assertEqual(hostname("https://EXAMPLE.org:443/path?token=private"), "example.org")
        self.assertEqual(hostname("https://例子.example/article"), "xn--fsqu00a.example")
        for url in ("https://user:secret@example.org/a", "file:///tmp/foo",
                    "http://127.0.0.1/a", "http://[::1]/a", "http://localhost/a",
                    "http://name.local/a", "http://example.org:bad/a"):
            with self.subTest(url=url):
                self.assertIsNone(hostname(url))
        r = self.parse([crawler("http://localhost/a")])["DomainObservations"]
        self.assertEqual(r["ExcludedCrawlerUrls"], 1)
        self.assertEqual(r["ByDomain"], [])

    def test_aggregation_is_weighted_by_task_url_count(self):
        a = self.parse([crawler("https://example.org/a", "trafilatura")])
        b = self.parse([crawler("https://example.org/a", "readability"),
                        crawler("https://example.org/b", "", "失敗")])
        result = history.aggregate([{"Month":"2026-12","ADAEHistory":a},
            {"Month":"2026-12","ADAEHistory":b}, {"Month":"2026-12"}])["DomainObservations"]
        self.assertEqual(result["ReportsWithObservations"], 2)
        self.assertEqual(result["ReportsWithEngineField"], 2)
        self.assertEqual(result["ByDomain"], [{"Domain":"example.org", "ReportedCrawlerUrls":3,
            "ReportedSuccessfulCrawlerUrls":2, "ReportedCrawlerSuccessRatePct":66.67,
            "SelectedEngineCounts":{"readability":1,"trafilatura":1}}])

    def test_legacy_report_not_inflated(self):
        a = history.parse_report(report([row()], ("狀態", "原文連結")))
        result = history.aggregate([{"Month":"2026-12","ADAEHistory":a}])["DomainObservations"]
        self.assertEqual(result["ReportsWithObservations"], 0)
        self.assertEqual(result["ByDomain"], [])


if __name__ == "__main__":
    unittest.main()
