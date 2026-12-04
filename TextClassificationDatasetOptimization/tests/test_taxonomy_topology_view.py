import math
import tempfile
import unittest
from pathlib import Path

from taxonomy_review.class_table_metadata import DEFAULT_CSV
from taxonomy_review.taxonomy_topology_view import (
    build_topology_graph,
    format_node_detail,
    layout_topology_graph,
    load_baseline_metadata_safe,
    render_topology_html,
)


def _sample_multiparent_report():
    return {
        "TaxonomyDelta": {
            "ProposedEdgeAdditions": [
                ("Information Infrastructure", "AI And Data Center Resource Demand", "2026-04-06", "contains", ""),
                ("Artificial Intelligence", "AI And Data Center Resource Demand", "2026-04-06", "contains", ""),
                ("AI And Data Center Resource Demand", "AI Data Center Power Demand", "2026-04-06", "contains", ""),
                ("Energy Security", "AI Data Center Power Demand", "2026-04-06", "related", "cross-domain"),
            ],
            "IdenticalExistingEdges": [
                ("Energy Security", "Information Infrastructure", "2025-01-01", "related", ""),
            ],
            "NewGraphNodes": [
                "AI And Data Center Resource Demand",
                "AI Data Center Power Demand",
            ],
            "ProposedMetadataAdditions": {
                "AI And Data Center Resource Demand": {
                    "CT": "AI與資料中心資源需求",
                    "Explanation": "聚焦大型AI與資料中心之電力與水資源需求。",
                    "Notes": "2026-04-06",
                },
                "AI Data Center Power Demand": {
                    "CT": "AI資料中心電力需求",
                    "Explanation": "資料中心用電負載與併網需求。",
                    "Notes": "2026-04-06",
                },
                "Energy Security": {
                    "CT": "能源安全",
                    "Explanation": "補充既有錨點中繼資料。",
                    "Notes": "",
                },
            },
            "IdenticalExistingMetadata": {},
            "Conflicts": [],
        }
    }


class TaxonomyTopologyViewTests(unittest.TestCase):
    def test_multiparent_dag_graph_and_layered_layout(self):
        baseline_meta = {
            "Information Infrastructure": {"CT": "資訊基礎設施", "Explanation": "既有資訊節點", "Notes": ""},
            "Artificial Intelligence": {"CT": "人工智慧", "Explanation": "既有AI節點", "Notes": ""},
        }
        graph = build_topology_graph(_sample_multiparent_report(), baseline_metadata=baseline_meta)
        self.assertFalse(graph["HasConflicts"])
        self.assertEqual(graph["Summary"]["NodeCount"], 5)
        self.assertEqual(graph["Summary"]["NewNodeCount"], 2)
        self.assertEqual(graph["Summary"]["ProposedEdgeCount"], 4)
        self.assertEqual(graph["Summary"]["IdenticalEdgeCount"], 1)

        by_label = {n["Label"]: n for n in graph["Nodes"]}
        self.assertEqual(by_label["Information Infrastructure"]["Kind"], "EXISTING_ANCHOR")
        self.assertEqual(by_label["Information Infrastructure"]["CT"], "資訊基礎設施")
        self.assertEqual(by_label["Energy Security"]["Kind"], "EXISTING_META_ADDED")
        self.assertEqual(by_label["AI And Data Center Resource Demand"]["Kind"], "NEW_NODE")
        self.assertEqual(
            by_label["AI And Data Center Resource Demand"]["Parents"],
            ["Artificial Intelligence", "Information Infrastructure"],
        )

        layout = layout_topology_graph(graph)
        pos = {n["Label"]: n for n in layout["PositionedNodes"]}
        self.assertEqual(len(pos), 5)
        self.assertEqual(len(layout["PositionedEdges"]), 5)
        # Every DAG edge strictly advances left-to-right across layers.
        for edge in layout["PositionedEdges"]:
            self.assertGreater(pos[edge["Child"]]["Layer"], pos[edge["Parent"]]["Layer"])
        # Layout must be deterministic across repeated calls.
        self.assertEqual(layout, layout_topology_graph(graph))

    def test_cycle_and_self_loop_layout_terminates_cleanly(self):
        cyclic_report = {
            "TaxonomyDelta": {
                "ProposedEdgeAdditions": [
                    ("Alpha", "Beta", "", "contains", ""),
                    ("Beta", "Gamma", "", "contains", ""),
                    ("Gamma", "Alpha", "", "contains", ""),
                    ("Alpha", "Alpha", "", "related", ""),
                ],
                "IdenticalExistingEdges": [],
                "NewGraphNodes": ["Alpha", "Beta", "Gamma"],
                "ProposedMetadataAdditions": {},
                "IdenticalExistingMetadata": {},
                "Conflicts": [{"Kind": "CYCLE_DETECTED"}],
            }
        }
        graph = build_topology_graph(cyclic_report)
        self.assertTrue(graph["HasConflicts"])
        layout = layout_topology_graph(graph)
        self.assertEqual(len(layout["PositionedNodes"]), 3)
        self.assertEqual(len(layout["PositionedEdges"]), 4)
        for node in layout["PositionedNodes"]:
            self.assertTrue(math.isfinite(node["X"]) and math.isfinite(node["Y"]))
        for edge in layout["PositionedEdges"]:
            for key in ("X1", "Y1", "X2", "Y2"):
                self.assertTrue(math.isfinite(edge[key]))

    def test_format_node_detail_contains_all_fields(self):
        graph = build_topology_graph(_sample_multiparent_report())
        node = next(n for n in graph["Nodes"] if n["Label"] == "AI And Data Center Resource Demand")
        detail = format_node_detail(node)
        self.assertIn("AI And Data Center Resource Demand", detail)
        self.assertIn("AI與資料中心資源需求", detail)
        self.assertIn("Artificial Intelligence, Information Infrastructure", detail)
        self.assertIn("AI Data Center Power Demand", detail)
        self.assertIn("聚焦大型AI與資料中心", detail)

    def test_render_topology_html_escapes_script_and_html_payloads(self):
        xss_report = {
            "TaxonomyDelta": {
                "ProposedEdgeAdditions": [
                    ("Root & Co", "</script><img src=x onerror=alert(1)>", "", "contains", ""),
                ],
                "IdenticalExistingEdges": [],
                "NewGraphNodes": ["</script><img src=x onerror=alert(1)>"],
                "ProposedMetadataAdditions": {
                    "</script><img src=x onerror=alert(1)>": {
                        "CT": "測試<!--註解--></script>",
                        "Explanation": "含 <script>alert(1)</script> 與 & 符號",
                        "Notes": "line\u2028sep",
                    }
                },
                "IdenticalExistingMetadata": {},
                "Conflicts": [{"Kind": "TEST_CONFLICT"}],
            }
        }
        layout = layout_topology_graph(build_topology_graph(xss_report))
        html_doc = render_topology_html(layout, title="<script>bad</script>")
        self.assertNotIn("<script>bad</script>", html_doc)
        self.assertNotIn("<img src=x", html_doc)
        self.assertNotIn("測試<!--註解--></script>", html_doc)
        self.assertIn("\\u003c/script\\u003e", html_doc)
        self.assertIn("本次預覽包含分類衝突", html_doc)

    def test_empty_report_handles_gracefully(self):
        graph = build_topology_graph({})
        layout = layout_topology_graph(graph)
        self.assertEqual(layout["PositionedNodes"], [])
        self.assertEqual(layout["PositionedEdges"], [])
        html_doc = render_topology_html(layout)
        self.assertIn("<svg", html_doc)

    def test_load_baseline_metadata_safe_readonly_and_missing(self):
        before = DEFAULT_CSV.read_bytes()
        meta = load_baseline_metadata_safe(DEFAULT_CSV)
        self.assertGreater(len(meta), 0)
        self.assertEqual(DEFAULT_CSV.read_bytes(), before)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_baseline_metadata_safe(Path(tmp) / "missing.csv"), {})
            corrupt = Path(tmp) / "corrupt.csv"
            corrupt.write_text("bad,header\n1,2\n", encoding="utf-8")
            self.assertEqual(load_baseline_metadata_safe(corrupt), {})

    def test_open_topology_window_binds_node_tags_once_across_redraws(self):
        import sys
        import types
        from unittest.mock import patch
        from taxonomy_review.taxonomy_topology_view import open_topology_window

        tag_bind_calls = []
        button_commands = {}

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                text = kwargs.get("text")
                cmd = kwargs.get("command")
                if text and cmd is not None:
                    button_commands[text] = cmd

            def title(self, *_a, **_kw): pass
            def geometry(self, *_a, **_kw): pass
            def minsize(self, *_a, **_kw): pass
            def columnconfigure(self, *_a, **_kw): pass
            def rowconfigure(self, *_a, **_kw): pass
            def grid(self, *_a, **_kw): pass
            def pack(self, *_a, **_kw): pass
            def configure(self, *_a, **_kw): pass
            def bind(self, *_a, **_kw): pass
            def delete(self, *_a, **_kw): pass
            def insert(self, *_a, **_kw): pass
            def add_command(self, *_a, **_kw): pass
            def add_separator(self, *_a, **_kw): pass
            def xview(self, *_a, **_kw): pass
            def yview(self, *_a, **_kw): pass
            def set(self, *_a, **_kw): pass
            def create_line(self, *_a, **_kw): pass
            def create_rectangle(self, *_a, **_kw): pass
            def create_text(self, *_a, **_kw): pass

            def tag_bind(self, tag, seq, func):
                tag_bind_calls.append((tag, seq, func))

        fake_tk = types.ModuleType("tkinter")
        fake_tk.LAST = "last"
        fake_tk.TclError = Exception
        for name in ("Toplevel", "Canvas", "Text", "Label", "Menu"):
            setattr(fake_tk, name, FakeWidget)

        fake_ttk = types.ModuleType("tkinter.ttk")
        for name in ("Frame", "Label", "Scrollbar", "LabelFrame", "Button"):
            setattr(fake_ttk, name, FakeWidget)

        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.ModuleType("tkinter.filedialog")
        fake_tk.messagebox = types.ModuleType("tkinter.messagebox")

        with patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
            "tkinter.messagebox": fake_tk.messagebox,
        }):
            open_topology_window(FakeWidget(), _sample_multiparent_report(), base_class=None)
            self.assertEqual(len(tag_bind_calls), 5)
            # Repeated zoom and node clicks redraw the canvas without re-binding node tags.
            for _ in range(5):
                button_commands["放大 (+)"]()
                button_commands["縮小 (-)"]()
                tag_bind_calls[0][2](None)
            self.assertEqual(len(tag_bind_calls), 5)

    def test_windows_dpi_awareness_and_scale_helpers(self):
        import types
        from unittest.mock import patch
        from taxonomy_review import taxonomy_topology_view as ttv

        # Non-Windows returns None cleanly.
        with patch.object(ttv.sys, "platform", "linux"):
            self.assertIsNone(ttv.enable_windows_dpi_awareness())

        # Mocked Windows: Per-Monitor v2 preferred, then Shcore, then legacy fallback.
        calls = []

        def make_fn(ret):
            def fn(*args):
                calls.append(args)
                return ret
            return fn

        fake_user32 = types.SimpleNamespace(
            SetProcessDpiAwarenessContext=make_fn(True),
            SetProcessDPIAware=make_fn(True),
        )
        fake_ctypes = types.SimpleNamespace(
            windll=types.SimpleNamespace(user32=fake_user32),
            c_void_p=lambda v: v,
            c_bool=bool,
            c_int=int,
            c_long=int,
        )
        with patch.object(ttv.sys, "platform", "win32"), patch.dict("sys.modules", {"ctypes": fake_ctypes}):
            self.assertEqual(ttv.enable_windows_dpi_awareness(), "PER_MONITOR_V2")

        fake_user32_fail = types.SimpleNamespace(
            SetProcessDpiAwarenessContext=make_fn(False),
            SetProcessDPIAware=make_fn(True),
        )
        fake_shcore = types.SimpleNamespace(SetProcessDpiAwareness=lambda mode: 0 if mode == 1 else -1)
        fake_ctypes2 = types.SimpleNamespace(
            windll=types.SimpleNamespace(user32=fake_user32_fail, shcore=fake_shcore),
            c_void_p=lambda v: v,
            c_bool=bool,
            c_int=int,
            c_long=int,
        )
        with patch.object(ttv.sys, "platform", "win32"), patch.dict("sys.modules", {"ctypes": fake_ctypes2}):
            self.assertEqual(ttv.enable_windows_dpi_awareness(), "SYSTEM_DPI_AWARE")

        # get_dpi_scale & scaled_px clamping and error safety.
        self.assertEqual(ttv.get_dpi_scale(types.SimpleNamespace(winfo_fpixels=lambda _s: 96.0)), 1.0)
        self.assertEqual(ttv.get_dpi_scale(types.SimpleNamespace(winfo_fpixels=lambda _s: 144.0)), 1.5)
        self.assertEqual(ttv.get_dpi_scale(types.SimpleNamespace(winfo_fpixels=lambda _s: 480.0)), 2.5)
        self.assertEqual(ttv.get_dpi_scale(types.SimpleNamespace(winfo_fpixels=lambda _s: float("nan"))), 1.0)
        self.assertEqual(ttv.get_dpi_scale(object()), 1.0)
        self.assertEqual(ttv.scaled_px(1080, 1.5), 1620)

        # 2.0x DPI on a 1920x1080 display must cap both geometry and minsize to fit onscreen.
        recorded = {}

        class FakeScreenWin:
            def winfo_screenwidth(self): return 1920
            def winfo_screenheight(self): return 1080
            def geometry(self, spec): recorded["geometry"] = spec
            def minsize(self, w, h): recorded["minsize"] = (w, h)

        tw, th, mw, mh = ttv.apply_scaled_window_bounds(FakeScreenWin(), 1120, 780, 820, 560, 2.0)
        self.assertLessEqual(tw, 1920)
        self.assertLessEqual(th, 1080)
        self.assertLessEqual(mw, tw)
        self.assertLessEqual(mh, th)
        self.assertEqual(recorded["geometry"], f"{tw}x{th}")
        self.assertEqual(recorded["minsize"], (mw, mh))

    def test_in_memory_browser_preview_server_and_eviction(self):
        import urllib.error
        import urllib.request
        from taxonomy_review import taxonomy_topology_view as ttv

        server = ttv._InMemoryPreviewServer(max_items=2)
        try:
            url1 = server.register_html("<html><body>第一個預覽</body></html>")
            self.assertTrue(url1.startswith(f"http://127.0.0.1:{server.port}/view/"))
            with urllib.request.urlopen(url1, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertIn("default-src 'none'", resp.headers.get("Content-Security-Policy", ""))
                self.assertIn("第一個預覽", resp.read().decode("utf-8"))

            # Unknown token and root path return 404.
            for bad_url in (f"http://127.0.0.1:{server.port}/", f"http://127.0.0.1:{server.port}/view/missing"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_url, timeout=5)
                self.assertEqual(ctx.exception.code, 404)

            # LRU eviction drops url1 once 2 newer pages are registered.
            url2 = server.register_html("<html><body>2</body></html>")
            url3 = server.register_html("<html><body>3</body></html>")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(url1, timeout=5)
            self.assertEqual(ctx.exception.code, 404)
            with urllib.request.urlopen(url2, timeout=5) as resp:
                self.assertEqual(resp.read().decode("utf-8"), "<html><body>2</body></html>")
            with urllib.request.urlopen(url3, timeout=5) as resp:
                self.assertEqual(resp.read().decode("utf-8"), "<html><body>3</body></html>")
        finally:
            server.close()

        # Singleton open_html_in_browser + clean shutdown.
        opened = []
        try:
            live_url = ttv.open_html_in_browser("<html><body>singleton</body></html>", opener=opened.append)
            self.assertEqual(opened, [live_url])
            with urllib.request.urlopen(live_url, timeout=5) as resp:
                self.assertEqual(resp.read().decode("utf-8"), "<html><body>singleton</body></html>")
        finally:
            ttv.shutdown_preview_server()


if __name__ == "__main__":
    unittest.main()
