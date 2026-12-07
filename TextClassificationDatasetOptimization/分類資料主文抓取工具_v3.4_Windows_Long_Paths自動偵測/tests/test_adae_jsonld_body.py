"""JSON-LD candidates: offline, synthetic, access-conservative fixtures."""
import json
import unittest
from unittest.mock import patch

import scrape_articles as scraper
from adae_jsonld_body import extract_public_article_body, MAX_SCRIPT_CHARS

URL = "https://example.org/articles/energy"
BODY = "Public synthetic article describes data centre energy demand and cooling. " * 12


def article(**kwargs):
    node = {"@context": "https://schema.org", "@type": "NewsArticle",
            "url": URL, "isAccessibleForFree": True, "articleBody": BODY}
    node.update(kwargs)
    return node


def page(*nodes, visible="Public article"):
    return "<html><body><p>" + visible + "</p>" + "".join(
        '<script type="application/ld+json">' + json.dumps(node) + "</script>"
        for node in nodes) + "</body></html>"


class JsonLdBodyTests(unittest.TestCase):
    def extract(self, html):
        return extract_public_article_body(html, URL, scraper.canonicalize_article_url)

    def test_matching_public_article(self):
        self.assertEqual(self.extract(page(article())), BODY.strip())
        self.assertEqual(self.extract(page({"@graph": [article()]})), BODY.strip())

    def test_unrelated_article_and_fragment_only_rejected(self):
        self.assertEqual(self.extract(page(article(url="https://example.org/other"))), "")
        self.assertEqual(self.extract(page(article(url="#article"))), "")

    def test_no_access_declaration_or_restricted_part(self):
        for node in (article(isAccessibleForFree=None), article(isAccessibleForFree=False),
                     article(hasPart={"isAccessibleForFree": False}),
                     article(hasPart={"@id": "https://example.org/part"})):
            with self.subTest(node=node):
                self.assertEqual(self.extract(page(node)), "")

    def test_visible_access_notice_blocks_candidate(self):
        self.assertEqual(self.extract(page(article(), visible="Sign in to continue")), "")
        self.assertEqual(self.extract(page(article(), visible="訂閱後繼續閱讀")), "")

    def test_matching_restricted_duplicate_vetoes_public_candidate(self):
        self.assertEqual(self.extract(page(article(), article(isAccessibleForFree=False))), "")

    def test_conflicting_bodies_not_ranked_as_article(self):
        self.assertEqual(self.extract(page(article(), article(articleBody=BODY + "different"))), "")

    def test_same_body_duplicate_is_acceptable(self):
        self.assertEqual(self.extract(page(article(), article())), BODY.strip())

    def test_malformed_and_oversized_script(self):
        self.assertEqual(self.extract('<script type="application/ld+json">{broken</script>'), "")
        self.assertEqual(self.extract(page(article(articleBody="x" * MAX_SCRIPT_CHARS))), "")

    def test_integration_quality_ranking(self):
        with patch.object(scraper, "trafilatura", None), \
                patch.object(scraper, "Document", None), \
                patch.object(scraper, "extract_with_bs4", return_value="short"):
            text, method = scraper.extract_html(page(article()), URL)
            self.assertEqual(method, "json-ld")
            self.assertEqual(text, BODY.strip())

    def test_restriction_never_uses_structured_candidate(self):
        with patch.object(scraper, "trafilatura", None), \
                patch.object(scraper, "Document", None), \
                patch.object(scraper, "extract_with_bs4", return_value="short"):
            text, method = scraper.extract_html(page(article(isAccessibleForFree=False)), URL)
            self.assertEqual(method, "beautifulsoup")
            self.assertEqual(text, "short")


if __name__ == "__main__":
    unittest.main()
