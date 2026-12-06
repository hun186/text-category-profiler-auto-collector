"""Real Chromium regression on trusted synthetic HTML only; not worker isolation acceptance."""
import os
import unittest
from adae_offline_render import visible_candidates

@unittest.skipUnless(os.environ.get("ADAE_REAL_BROWSER_TEST") == "1",
                     "explicit real browser regression only")
class VisibleBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        # Only trusted hard-coded fixtures; production worker retains its sandbox.
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def extract(self, html):
        context = self.browser.new_context(offline=True, service_workers="block")
        try:
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content(html, wait_until="domcontentloaded")
            return visible_candidates(page)
        finally:
            context.close()

    def test_hidden_containers_and_descendants_never_become_candidates(self):
        hidden = "HIDDEN SECRET TEXT " * 100
        html = ("<html><body>"
                + "".join(f'<article style="display:none">{hidden}</article>' for _ in range(5))
                + f'<div hidden><main>{hidden}</main></div>'
                + f'<main style="visibility:hidden">{hidden}</main>'
                + f'<article style="opacity:0">{hidden}</article>'
                + f'<div style="content-visibility:hidden"><article>{hidden}</article></div>'
                + '<article><p>Visible first paragraph.</p>'
                + f'<div style="opacity:0">{hidden}</div><p>Visible second paragraph.</p>'
                + f'<p style="display:none">{hidden}</p></article></body></html>')
        candidates = self.extract(html)
        self.assertTrue(candidates)
        self.assertTrue(any("Visible first paragraph." in text and
                            "Visible second paragraph." in text for text in candidates))
        self.assertTrue(all("HIDDEN SECRET TEXT" not in text for text in candidates))

    def test_hidden_body_returns_no_text(self):
        self.assertEqual(self.extract('<body style="display:none"><article>Hidden</article></body>'), [])

    def test_visible_inline_text_and_paragraphs(self):
        candidates = self.extract('<article><p>Power <b>and water</b> demand.</p><p>第二段文字。</p></article>')
        self.assertTrue(any("Power and water demand.\n第二段文字。" in text for text in candidates))

    def test_visible_br_boundaries_preserve_words(self):
        candidates = self.extract("<article><p>Energy demand<br>Water demand"
                                  "<br><br><b>Grid capacity</b></p></article>")
        self.assertTrue(candidates)
        self.assertTrue(all("Energy demand\nWater demand\nGrid capacity" in text
                            for text in candidates))
        self.assertTrue(all("demandWater" not in text for text in candidates))

    def test_hidden_br_does_not_split_visible_inline_text(self):
        candidates = self.extract('<article><p>Energy<br style="display:none"> demand'
                                  '<span hidden><br>HIDDEN</span> grows.<br>Next line.'
                                  '</p></article>')
        self.assertTrue(candidates)
        self.assertTrue(all("Energy demand grows.\nNext line." in text for text in candidates))
        self.assertTrue(all("HIDDEN" not in text for text in candidates))

    def test_whitespace_only_separators_between_inline_siblings(self):
        candidates = self.extract("<article><p><span>Energy</span> \n "
                                  "<span><b>demand</b></span>   "
                                  "<span>grows</span>.</p></article>")
        self.assertTrue(candidates)
        self.assertTrue(all("Energy demand grows." in text for text in candidates))

    def test_hidden_spaces_and_adjacent_inline_words(self):
        candidates = self.extract('<article><p><span>inter</span>'
                                  '<span hidden> </span><b>national</b>'
                                  '<span style="opacity:0"> HIDDEN </span>'
                                  ' trade.<br> <span>Water</span> <b>use</b>.</p></article>')
        self.assertTrue(candidates)
        self.assertTrue(all("international trade.\nWater use." in text for text in candidates))
        self.assertTrue(all("HIDDEN" not in text for text in candidates))

    def test_css_block_spans_preserve_boundaries(self):
        candidates = self.extract('<article><span style="display:block">Energy demand</span>'
                                  '<span style="display:block"><b>Water demand</b></span>'
                                  '<span style="display:none">HIDDEN</span>'
                                  '<span style="display:flow-root">Grid capacity</span></article>')
        self.assertTrue(candidates)
        self.assertTrue(all("Energy demand\nWater demand\nGrid capacity" in text
                            for text in candidates))
        self.assertTrue(all("HIDDEN" not in text for text in candidates))

    def test_css_inline_divs_do_not_insert_boundaries(self):
        candidates = self.extract('<article><div style="display:inline">inter</div>'
                                  '<div style="display:inline">national</div>'
                                  '<span style="display:contents"> trade.</span>'
                                  '<span style="display:block">Next paragraph.</span></article>')
        self.assertTrue(candidates)
        self.assertTrue(all("international trade.\nNext paragraph." in text
                            for text in candidates))

    def test_css_flex_and_grid_children_preserve_boundaries(self):
        candidates = self.extract('<article><section style="display:flex">'
                                  '<span>Power</span><span>Water</span></section>'
                                  '<section style="display:grid">'
                                  '<span>Grid</span><span>Capacity</span></section></article>')
        self.assertTrue(candidates)
        self.assertTrue(all("Power\nWater\nGrid\nCapacity" in text
                            for text in candidates))

if __name__ == "__main__":
    unittest.main()
