"""ADAE GUI DPI regressions without a display."""
import unittest
from unittest.mock import Mock, patch
import adae_launcher_gui
from adae_hidpi import get_dpi_scale, apply_scaled_window_bounds, scaled_px


class ADAEHiDPITests(unittest.TestCase):
    def test_dpi_awareness_precedes_root_creation(self):
        events = []
        root = Mock()
        with patch("adae_launcher_gui.enable_windows_dpi_awareness",
                   side_effect=lambda: events.append("awareness")), \
             patch("tkinter.Tk", side_effect=lambda: (events.append("root"), root)[1]), \
             patch("adae_launcher_gui.Launcher"):
            self.assertEqual(adae_launcher_gui.main(["--smoke-test"]), 0)
        self.assertEqual(events, ["awareness", "root"])
        root.destroy.assert_called_once()

    def test_scale_and_bounds_at_150_percent(self):
        root = Mock()
        root.winfo_fpixels.return_value = 144
        root.winfo_screenwidth.return_value = 1920
        root.winfo_screenheight.return_value = 1080
        scale = get_dpi_scale(root)
        self.assertEqual(scale, 1.5)
        self.assertEqual(scaled_px(580, scale), 870)
        self.assertEqual(apply_scaled_window_bounds(root, 740, 380, 620, 340, scale),
                         (1110, 570, 930, 510))
        root.geometry.assert_not_called()
        root.minsize.assert_called_once_with(930, 510)

    def test_bounds_capped_on_small_screen(self):
        root = Mock()
        root.winfo_screenwidth.return_value = 1024
        root.winfo_screenheight.return_value = 768
        w, h, mw, mh = apply_scaled_window_bounds(root, 740, 380, 620, 340, 2.5)
        self.assertLessEqual(w, int(1024 * .92))
        self.assertLessEqual(h, int(768 * .88))
        self.assertLessEqual(mw, w)
        self.assertLessEqual(mh, h)
        root.geometry.assert_not_called()

    def test_invalid_dpi_fallback(self):
        root = Mock()
        for value in (0, -1, float("nan"), float("inf")):
            root.winfo_fpixels.return_value = value
            self.assertEqual(get_dpi_scale(root), 1.0)


if __name__ == "__main__":
    unittest.main()
