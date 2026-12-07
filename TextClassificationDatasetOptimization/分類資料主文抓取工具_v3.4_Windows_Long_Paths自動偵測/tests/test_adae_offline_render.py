"""Offline-render policy tests; actual isolated browser acceptance is separate."""
import unittest
from unittest.mock import patch
import scrape_articles as scraper
import adae_offline_render as renderer

BODY = "Synthetic public article with a substantive paragraph about energy demand. " * 15


class OfflineRenderTests(unittest.TestCase):
    def test_good_static_never_launches(self):
        with patch.object(scraper, "render_offline", side_effect=AssertionError("unexpected launch")):
            self.assertEqual(scraper.maybe_render_body("<p>body</p>", BODY, "static", 500)[2],
                             "STATIC_ACCEPTABLE")

    def test_better_visible_candidate(self):
        with patch.object(scraper, "render_offline", return_value=renderer.RenderOutcome((BODY,), "RENDERED")):
            text, method, reason = scraper.maybe_render_body("<p>Loading</p>", "short", "static", 500)
        self.assertEqual((text, method, reason), (BODY.strip(), "playwright-offline", "RENDER_BETTER"))

    def test_no_usable_candidate_preserves_static(self):
        with patch.object(scraper, "render_offline", return_value=renderer.RenderOutcome(("登入\n主選單",), "RENDERED")):
            self.assertEqual(scraper.maybe_render_body("<p>Loading</p>", "short", "static", 500),
                             ("short", "static", "RENDER_NOT_BETTER"))

    def test_static_access_restriction_never_launches(self):
        for html in ('<p>Sign in to continue</p>',
                     '<script type="application/ld+json">{"isAccessibleForFree":false}</script>'):
            with patch.object(scraper, "render_offline", side_effect=AssertionError("unexpected launch")):
                self.assertEqual(scraper.maybe_render_body(html, "short", "static", 500)[2],
                                 "STATIC_ACCESS_RESTRICTED")

    def test_rendered_access_notice_veto(self):
        with patch.object(scraper, "render_offline",
                          return_value=renderer.RenderOutcome((BODY, "Sign in to continue"), "RENDERED")):
            self.assertEqual(scraper.maybe_render_body("<p>Loading</p>", "short", "static", 500)[2],
                             "RENDER_ACCESS_RESTRICTED")

    def test_windows_does_not_launch(self):
        with patch.object(renderer.sys, "platform", "win32"), \
                patch.object(renderer.subprocess, "Popen", side_effect=AssertionError("unexpected launch")):
            self.assertEqual(renderer.render_offline("<p>body</p>").reason, "ISOLATION_UNAVAILABLE")

    def test_worker_refuses_unchanged_namespace_before_playwright(self):
        with patch.object(renderer.sys, "platform", "linux"), patch.object(renderer, "_namespace", return_value="net:[1]"):
            self.assertEqual(renderer._worker("net:[1]"), 2)


if __name__ == "__main__":
    unittest.main()
