"""Offline synthetic regression; real user ZIP remains outside Git."""
import unittest
from unittest.mock import patch

from adae_body_quality import assess_body
from adae_body_contract import choose_body, parse_record
from test_adae_body_contract import framed, BODY, ScraperReuseIntegrationTests
import scrape_articles as scraper


NAV = "\n".join(["登入", "主選單", "加入會員", "搜尋", "語言", "首頁",
                 "企業合作", "服務引擎", "會員服務", "相關新聞",
                 "延伸閱讀", "EN", "繁", "GO"] * 20)
MIXED = BODY + "\n" + "\n".join(["登入", "主選單", "搜尋", "會員服務"] * 4)


class BodyQualityTests(unittest.TestCase):
    def test_long_navigation_not_reusable(self):
        self.assertGreater(len(NAV), 500)
        self.assertFalse(assess_body(NAV, 500).usable)
        self.assertIsNone(choose_body([parse_record(framed(NAV))], mode="adaptive",
                                     min_chars=500, blocked=lambda _: False)[0])

    def test_normal_article_and_list_not_rejected(self):
        self.assertTrue(assess_body(BODY, 500).usable)
        table = "\n".join(f"Capacity {n} MW" for n in range(100))
        self.assertTrue(assess_body(table, 500).usable)

    def test_mixed_content_is_eligible_for_comparison(self):
        self.assertTrue(assess_body(MIXED, 500).usable)
        self.assertTrue(assess_body(MIXED, 500).suspect)
        self.assertGreater(assess_body(BODY, 500).rank, assess_body(MIXED, 500).rank)

    def test_chinese_restriction(self):
        self.assertFalse(assess_body(BODY + "\n登入後才能閱讀", 500).usable)

    def test_html_candidate_selection_not_longest_navigation(self):
        class FakeTrafilatura:
            @staticmethod
            def extract(*args, **kwargs):
                return NAV
        with patch.object(scraper, "trafilatura", FakeTrafilatura()), \
                patch.object(scraper, "Document", None), \
                patch.object(scraper, "extract_with_bs4", return_value=BODY):
            text, method = scraper.extract_html("<html></html>", "https://example.org/")
        self.assertEqual(method, "beautifulsoup")
        self.assertEqual(text, BODY)

    def test_mixed_recrawl_better(self):
        rows, files = ScraperReuseIntegrationTests().run_case([framed(MIXED)], "adaptive", 1)
        self.assertEqual(len(files), 1)
        self.assertEqual(rows[0]["正文取得方式"], "Stage2Crawler")
        self.assertEqual(rows[0]["正文品質決策"], "RECRAWL_BETTER")


if __name__ == "__main__":
    unittest.main()
