"""Standalone ADAE DPI helpers adapted from the existing ATEI UI policy.
No taxonomy or scraper dependency; preserve portable scraper distribution.
"""

import math
import sys


def enable_windows_dpi_awareness():
    """Enable Windows High-DPI awareness before creating Tk root to prevent blurry bitmap scaling."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return None
        user32 = getattr(windll, "user32", None)
        if user32 is not None and hasattr(user32, "SetProcessDpiAwarenessContext"):
            fn = user32.SetProcessDpiAwarenessContext
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = ctypes.c_bool
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4 (Windows 10 1703+)
            if fn(ctypes.c_void_p(-4)):
                return "PER_MONITOR_V2"
        shcore = getattr(windll, "shcore", None)
        if shcore is not None and hasattr(shcore, "SetProcessDpiAwareness"):
            fn = shcore.SetProcessDpiAwareness
            fn.argtypes = [ctypes.c_int]
            fn.restype = ctypes.c_long
            # 2 = PROCESS_PER_MONITOR_DPI_AWARE, 1 = PROCESS_SYSTEM_DPI_AWARE
            if fn(2) == 0:
                return "PER_MONITOR_V1"
            if fn(1) == 0:
                return "SYSTEM_DPI_AWARE"
        if user32 is not None and hasattr(user32, "SetProcessDPIAware"):
            fn = user32.SetProcessDPIAware
            fn.argtypes = []
            fn.restype = ctypes.c_bool
            if fn():
                return "LEGACY_DPI_AWARE"
    except (AttributeError, OSError, ValueError):
        return None
    return None


def get_dpi_scale(widget):
    """Return active display DPI scale factor relative to 96 DPI, clamped to [1.0, 2.5]."""
    try:
        dpi = float(widget.winfo_fpixels("1i"))
    except Exception:
        return 1.0
    if not math.isfinite(dpi) or dpi <= 0:
        return 1.0
    return max(1.0, min(2.5, dpi / 96.0))


def scaled_px(value, scale):
    """Scale a logical 96-DPI pixel measurement by the active DPI factor."""
    return max(1, int(round(value * scale)))


def apply_scaled_window_bounds(win, width, height, min_width, min_height, scale):
    """Apply DPI-scaled minimum size without overriding Tk content-driven geometry."""
    target_w = scaled_px(width, scale)
    target_h = scaled_px(height, scale)
    min_w = scaled_px(min_width, scale)
    min_h = scaled_px(min_height, scale)
    try:
        screen_w = int(win.winfo_screenwidth())
        screen_h = int(win.winfo_screenheight())
    except Exception:
        screen_w = screen_h = 0
    if screen_w > 0 and screen_h > 0:
        # Leave margin for taskbar and window decorations so panels stay onscreen.
        max_w = max(320, int(screen_w * 0.92))
        max_h = max(240, int(screen_h * 0.88))
        target_w = min(target_w, max_w)
        target_h = min(target_h, max_h)
        min_w = min(min_w, target_w)
        min_h = min(min_h, target_h)
    # Do not set explicit geometry: wrapped status paths can grow after launch.
    # Tk must remain free to resize to the requested content height.
    win.minsize(min_w, min_h)
    return (target_w, target_h, min_w, min_h)


def configure_hidpi_ui(root):
    """Configure crisp Windows ClearType UI fonts on Tk/ttk and return the active DPI scale."""
    scale = get_dpi_scale(root)
    if sys.platform == "win32":
        try:
            from tkinter import font as tkfont
            from tkinter import ttk
            for name, size in (
                ("TkDefaultFont", 10),
                ("TkTextFont", 10),
                ("TkMenuFont", 10),
                ("TkHeadingFont", 10),
                ("TkCaptionFont", 10),
                ("TkSmallCaptionFont", 9),
                ("TkTooltipFont", 9),
            ):
                try:
                    tkfont.nametofont(name).configure(family="Microsoft JhengHei UI", size=size)
                except Exception:
                    pass
            try:
                tkfont.nametofont("TkFixedFont").configure(family="Consolas", size=10)
            except Exception:
                pass
            style = ttk.Style(root)
            for elem in ("TLabel", "TButton", "TEntry", "TRadiobutton", "TCheckbutton", "TNotebook.Tab", "TLabelframe.Label"):
                try:
                    style.configure(elem, font=("Microsoft JhengHei UI", 10))
                except Exception:
                    pass
        except Exception:
            pass
    return scale
