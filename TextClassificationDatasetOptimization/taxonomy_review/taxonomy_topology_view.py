"""Strictly read-only DAG topology layout, Tkinter visualizer, and HTML export.

Builds a layered topological graph for the candidate taxonomy changes produced
by `task_review.preview_task` (`ProposedEdgeAdditions`, `IdenticalExistingEdges`,
`NewGraphNodes`, and `ProposedMetadataAdditions`), enriched with read-only
`CT` / `Explanation` / `Notes` lookup from `2-2.ClassTable_old.csv`.

Safety invariants:
- Purely read-only on baseline CSVs and preview reports (zero mutations).
- Cycle-safe layering (never infinite-loops even when a preview contains cyclic
  conflict edges).
- Lazy `tkinter` import so headless unit tests run without a display.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict, defaultdict, deque
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import stat
import sys
import textwrap
import threading
import webbrowser

from taxonomy_review.archive_path_preview import DEFAULT_ARCHIVE_ROOT
from taxonomy_review.class_table_metadata import (
    DEFAULT_CSV, DEFAULT_TREE, MetadataError, load_class_table,
)

CARD_WIDTH = 310
CARD_HEIGHT = 76
LAYER_GAP_X = 95
NODE_GAP_Y = 26
CANVAS_PAD_X = 48
CANVAS_PAD_Y = 48

NODE_STYLES = {
    "NEW_NODE": {"fill": "#E6F4EA", "outline": "#1E8E3E", "badge": "本次新增"},
    "EXISTING_META_ADDED": {"fill": "#FEF7E0", "outline": "#E37400", "badge": "既有節點＋補中繼資料"},
    "EXISTING_ANCHOR": {"fill": "#E8F0FE", "outline": "#1A73E8", "badge": "既有基準節點"},
}


def load_baseline_metadata_safe(base_class=DEFAULT_CSV):
    """Best-effort read-only ClassTable metadata lookup for anchor node display."""
    if base_class is None:
        return {}
    path = Path(base_class)
    if not path.is_file():
        return {}
    try:
        return load_class_table(path)
    except (OSError, MetadataError, ValueError):
        return {}


def build_topology_graph(report, *, baseline_metadata=None, include_identical_edges=True):
    """Extract normalized nodes and edges from a read-only preview report."""
    delta = report.get("TaxonomyDelta") if isinstance(report, dict) else None
    if not isinstance(delta, dict):
        return {
            "Nodes": [],
            "Edges": [],
            "HasConflicts": False,
            "Summary": {"NodeCount": 0, "NewNodeCount": 0, "ProposedEdgeCount": 0, "IdenticalEdgeCount": 0},
        }
    base_meta = baseline_metadata if isinstance(baseline_metadata, dict) else {}
    proposed_edges = [tuple(row) for row in delta.get("ProposedEdgeAdditions", []) if len(row) >= 4]
    identical_edges = (
        [tuple(row) for row in delta.get("IdenticalExistingEdges", []) if len(row) >= 4]
        if include_identical_edges else []
    )
    new_nodes = set(delta.get("NewGraphNodes", []))
    proposed_meta = delta.get("ProposedMetadataAdditions") or {}
    identical_meta = delta.get("IdenticalExistingMetadata") or {}

    node_names = set(new_nodes) | set(proposed_meta)
    for row in (*proposed_edges, *identical_edges):
        node_names.add(row[0])
        node_names.add(row[1])

    parents_of = defaultdict(list)
    children_of = defaultdict(list)
    edges = []
    seen_edges = set()

    def add_edge(row, kind):
        key = (row[0], row[1], row[3], kind)
        if key in seen_edges:
            return
        seen_edges.add(key)
        edges.append({
            "Parent": row[0],
            "Child": row[1],
            "Date": row[2] if len(row) > 2 else "",
            "Relation": row[3] if len(row) > 3 else "",
            "Note": row[4] if len(row) > 4 else "",
            "Kind": kind,
        })
        if row[0] not in parents_of[row[1]]:
            parents_of[row[1]].append(row[0])
        if row[1] not in children_of[row[0]]:
            children_of[row[0]].append(row[1])

    for row in proposed_edges:
        add_edge(row, "PROPOSED")
    for row in identical_edges:
        add_edge(row, "IDENTICAL_EXISTING")

    nodes = []
    for label in sorted(node_names):
        if label in new_nodes:
            kind = "NEW_NODE"
        elif label in proposed_meta:
            kind = "EXISTING_META_ADDED"
        else:
            kind = "EXISTING_ANCHOR"
        meta = (
            proposed_meta.get(label)
            or identical_meta.get(label)
            or base_meta.get(label)
            or {}
        )
        nodes.append({
            "Label": label,
            "Kind": kind,
            "CT": str(meta.get("CT", "")),
            "Explanation": str(meta.get("Explanation", "")),
            "Notes": str(meta.get("Notes", "")),
            "MetadataSource": (
                "PROPOSED" if label in proposed_meta
                else "BASELINE" if (label in base_meta or label in identical_meta)
                else "NONE"
            ),
            "Parents": sorted(parents_of[label]),
            "Children": sorted(children_of[label]),
        })

    return {
        "Nodes": nodes,
        "Edges": edges,
        "HasConflicts": bool(delta.get("Conflicts")),
        "Summary": {
            "NodeCount": len(nodes),
            "NewNodeCount": sum(1 for n in nodes if n["Kind"] == "NEW_NODE"),
            "ProposedEdgeCount": sum(1 for e in edges if e["Kind"] == "PROPOSED"),
            "IdenticalEdgeCount": sum(1 for e in edges if e["Kind"] == "IDENTICAL_EXISTING"),
        },
    }


def _assign_layers(nodes, edges):
    """Cycle-safe longest-path topological layer assignment."""
    names = [n["Label"] for n in nodes]
    name_set = set(names)
    indegree = {name: 0 for name in names}
    outgoing = defaultdict(list)
    for edge in edges:
        u, v = edge["Parent"], edge["Child"]
        if u in name_set and v in name_set and u != v:
            outgoing[u].append(v)
            indegree[v] += 1

    # Kahn's topological order; if a cycle exists, break remaining nodes deterministically.
    queue = deque(sorted(name for name, deg in indegree.items() if deg == 0))
    order = []
    visited = set()
    while len(order) < len(names):
        if not queue:
            remaining = sorted(name for name in names if name not in visited)
            queue.append(remaining[0])
        u = queue.popleft()
        if u in visited:
            continue
        visited.add(u)
        order.append(u)
        for v in sorted(outgoing[u]):
            indegree[v] -= 1
            if indegree[v] == 0 and v not in visited:
                queue.append(v)

    rank = {name: idx for idx, name in enumerate(order)}
    layer = {name: 0 for name in names}
    for u in order:
        for v in outgoing[u]:
            # Only advance forward edges in topo order so cyclic graphs terminate cleanly.
            if rank[v] > rank[u]:
                if layer[v] < layer[u] + 1:
                    layer[v] = layer[u] + 1
    return layer


def layout_topology_graph(graph):
    """Assign deterministic left-to-right layered DAG coordinates to every node."""
    nodes = list(graph.get("Nodes", []))
    edges = list(graph.get("Edges", []))
    if not nodes:
        return {
            **graph,
            "Width": 640,
            "Height": 320,
            "PositionedNodes": [],
            "PositionedEdges": [],
        }

    layer_map = _assign_layers(nodes, edges)
    by_layer = defaultdict(list)
    node_by_name = {n["Label"]: n for n in nodes}
    for node in nodes:
        by_layer[layer_map[node["Label"]]].append(node["Label"])

    max_layer = max(by_layer)
    # Barycenter ordering within each layer to reduce edge crossings.
    y_index = {}
    ordered_layers = {}
    for depth in range(max_layer + 1):
        members = by_layer.get(depth, [])
        if depth == 0:
            members.sort(key=lambda label: (0 if node_by_name[label]["Kind"] != "NEW_NODE" else 1, label))
        else:
            def sort_key(label):
                parent_pos = [y_index[p] for p in node_by_name[label]["Parents"] if p in y_index]
                avg = sum(parent_pos) / len(parent_pos) if parent_pos else 10**6
                return (avg, label)
            members.sort(key=sort_key)
        ordered_layers[depth] = members
        for idx, label in enumerate(members):
            y_index[label] = idx

    max_col_nodes = max(len(members) for members in ordered_layers.values())
    total_height = max(
        360,
        2 * CANVAS_PAD_Y + max_col_nodes * CARD_HEIGHT + max(0, max_col_nodes - 1) * NODE_GAP_Y,
    )
    total_width = max(
        680,
        2 * CANVAS_PAD_X + (max_layer + 1) * CARD_WIDTH + max(0, max_layer) * LAYER_GAP_X,
    )

    positioned_nodes = []
    coords = {}
    for depth in range(max_layer + 1):
        members = ordered_layers[depth]
        col_height = len(members) * CARD_HEIGHT + max(0, len(members) - 1) * NODE_GAP_Y
        start_y = (total_height - col_height) / 2.0
        x = CANVAS_PAD_X + depth * (CARD_WIDTH + LAYER_GAP_X)
        for idx, label in enumerate(members):
            y = start_y + idx * (CARD_HEIGHT + NODE_GAP_Y)
            info = {
                **node_by_name[label],
                "Layer": depth,
                "X": round(x, 1),
                "Y": round(y, 1),
                "Width": CARD_WIDTH,
                "Height": CARD_HEIGHT,
            }
            positioned_nodes.append(info)
            coords[label] = info

    positioned_edges = []
    for edge in edges:
        src = coords.get(edge["Parent"])
        dst = coords.get(edge["Child"])
        if src is None or dst is None:
            continue
        if dst["Layer"] > src["Layer"]:
            x1 = src["X"] + src["Width"]
            y1 = src["Y"] + src["Height"] / 2.0
            x2 = dst["X"]
            y2 = dst["Y"] + dst["Height"] / 2.0
        elif dst["Layer"] < src["Layer"]:
            x1 = src["X"]
            y1 = src["Y"] + src["Height"] / 2.0
            x2 = dst["X"] + dst["Width"]
            y2 = dst["Y"] + dst["Height"] / 2.0
        else:
            x1 = src["X"] + src["Width"] / 2.0
            y1 = src["Y"] + (src["Height"] if dst["Y"] >= src["Y"] else 0.0)
            x2 = dst["X"] + dst["Width"] / 2.0
            y2 = dst["Y"] + (0.0 if dst["Y"] >= src["Y"] else dst["Height"])
        positioned_edges.append({
            **edge,
            "X1": round(x1, 1),
            "Y1": round(y1, 1),
            "X2": round(x2, 1),
            "Y2": round(y2, 1),
        })

    return {
        **graph,
        "Width": round(total_width, 1),
        "Height": round(total_height, 1),
        "PositionedNodes": positioned_nodes,
        "PositionedEdges": positioned_edges,
    }


def format_node_detail(node):
    """Format selectable/copyable Traditional Chinese inspector details for a node."""
    badge = NODE_STYLES.get(node["Kind"], {}).get("badge", node["Kind"])
    lines = [
        f"分類標籤 (ClassLabel)：{node['Label']}",
        f"中文名稱 (CT)：{node['CT'] or '（無 ClassTable 中文名稱）'}",
        f"節點狀態：{badge}",
        f"母類別：{', '.join(node['Parents']) if node['Parents'] else '（此子圖根節點）'}",
        f"子類別：{', '.join(node['Children']) if node['Children'] else '（此子圖葉節點）'}",
        f"說明 (Explanation)：{node['Explanation'] or '（無）'}",
        f"備註 (Notes)：{node['Notes'] or '（無）'}",
    ]
    return "\n".join(lines)


def _wrap_card_title(text, width=36, max_lines=2):
    wrapped = textwrap.wrap(text, width=width, break_long_words=True, break_on_hyphens=False)
    if not wrapped:
        return [""]
    if len(wrapped) > max_lines:
        wrapped = wrapped[:max_lines]
        wrapped[-1] = wrapped[-1][: max(1, width - 1)] + "…"
    return wrapped


def render_topology_html(layout_data, *, title="ATEI 分類拓撲預覽"):
    """Render a self-contained offline interactive SVG/HTML topology viewer."""
    width = int(layout_data["Width"])
    height = int(layout_data["Height"])
    svg_edges = []
    for edge in layout_data["PositionedEdges"]:
        x1, y1, x2, y2 = edge["X1"], edge["Y1"], edge["X2"], edge["Y2"]
        dx = max(36.0, abs(x2 - x1) * 0.45)
        cx1 = x1 + dx if x2 >= x1 else x1 - dx
        cx2 = x2 - dx if x2 >= x1 else x2 + dx
        is_contains = edge["Relation"].strip().casefold() in ("", "contains")
        color = "#9AA0A6" if edge["Kind"] == "IDENTICAL_EXISTING" else ("#1E8E3E" if is_contains else "#9334E6")
        dash = ' stroke-dasharray="6,4"' if (not is_contains or edge["Kind"] == "IDENTICAL_EXISTING") else ""
        marker = "arrow-gray" if edge["Kind"] == "IDENTICAL_EXISTING" else ("arrow-green" if is_contains else "arrow-purple")
        svg_edges.append(
            f'<path class="edge" data-parent="{html.escape(edge["Parent"])}" '
            f'data-child="{html.escape(edge["Child"])}" '
            f'd="M {x1} {y1} C {cx1} {y1}, {cx2} {y2}, {x2} {y2}" '
            f'fill="none" stroke="{color}" stroke-width="2"{dash} marker-end="url(#{marker})" />'
        )

    svg_nodes = []
    node_payload = {}
    for idx, node in enumerate(layout_data["PositionedNodes"]):
        style = NODE_STYLES.get(node["Kind"], NODE_STYLES["EXISTING_ANCHOR"])
        x, y, w, h = node["X"], node["Y"], node["Width"], node["Height"]
        title_lines = _wrap_card_title(node["Label"], width=34, max_lines=2)
        ct_lines = _wrap_card_title(node["CT"] or f"[{style['badge']}]", width=22, max_lines=1)
        tspans = "".join(
            f'<tspan x="{x + 12}" dy="{"0" if i == 0 else "15"}">{html.escape(line)}</tspan>'
            for i, line in enumerate(title_lines)
        )
        ct_y = y + (46 if len(title_lines) == 1 else 58)
        svg_nodes.append(
            f'<g class="node" data-idx="{idx}" tabindex="0">'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" ry="10" '
            f'fill="{style["fill"]}" stroke="{style["outline"]}" stroke-width="2" />'
            f'<text x="{x + 12}" y="{y + 22}" font-size="12" font-weight="600" fill="#202124">{tspans}</text>'
            f'<text x="{x + 12}" y="{ct_y}" font-size="12" fill="#3C4043">{html.escape(ct_lines[0])}</text>'
            f"</g>"
        )
        node_payload[str(idx)] = format_node_detail(node)

    # Escape HTML-sensitive chars and JS line separators so embedded JSON can never break out of <script>.
    safe_json = (
        json.dumps(node_payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    summary = layout_data["Summary"]
    safe_title = html.escape(title)
    conflict_note = (
        '<div style="padding:8px 18px;background:#FCE8E6;color:#A50E0E;border-bottom:1px solid #F6AEA9;font-size:13px;">'
        "注意：本次預覽包含分類衝突，此圖僅供唯讀結構檢視，請先檢視審核摘要與衝突細節。"
        "</div>"
        if layout_data.get("HasConflicts") else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
  body {{ font-family: "Microsoft JhengHei UI", "Segoe UI", sans-serif; margin: 0; background: #f8f9fa; color: #202124; }}
  header {{ padding: 12px 18px; background: #fff; border-bottom: 1px solid #dadce0; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
  .legend span {{ display: inline-block; margin-right: 12px; font-size: 13px; }}
  .dot {{ display: inline-block; width: 12px; height: 12px; border-radius: 3px; vertical-align: -2px; margin-right: 4px; border: 2px solid; }}
  .canvas-wrap {{ overflow: auto; max-height: 68vh; background: #fff; border-bottom: 1px solid #dadce0; }}
  .node {{ cursor: pointer; }}
  .node:hover rect {{ stroke-width: 3; filter: drop-shadow(0 2px 4px rgba(0,0,0,0.12)); }}
  #detail {{ margin: 12px 18px; padding: 12px; background: #fff; border: 1px solid #dadce0; border-radius: 8px; white-space: pre-wrap; font-family: Consolas, "Microsoft JhengHei UI", monospace; font-size: 13px; user-select: text; }}
</style>
</head>
<body>
<header>
  <div><strong>{safe_title}</strong>（唯讀預覽：節點 {summary['NodeCount']} 個，新增節點 {summary['NewNodeCount']} 個，新增邊 {summary['ProposedEdgeCount']} 條）</div>
  <div class="legend">
    <span><i class="dot" style="background:#E6F4EA;border-color:#1E8E3E"></i>本次新增</span>
    <span><i class="dot" style="background:#FEF7E0;border-color:#E37400"></i>既有節點＋補中繼資料</span>
    <span><i class="dot" style="background:#E8F0FE;border-color:#1A73E8"></i>既有基準節點</span>
  </div>
</header>
{conflict_note}
<div class="canvas-wrap">
  <svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <marker id="arrow-green" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#1E8E3E"/></marker>
      <marker id="arrow-purple" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#9334E6"/></marker>
      <marker id="arrow-gray" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#9AA0A6"/></marker>
    </defs>
    {"".join(svg_edges)}
    {"".join(svg_nodes)}
  </svg>
</div>
<div id="detail">點選上方任一分類節點，可在此檢視與複製完整的英文標籤、中文名稱、Explanation 與 Notes。</div>
<script>
const DETAILS = {safe_json};
const box = document.getElementById("detail");
for (const el of document.querySelectorAll(".node")) {{
  el.addEventListener("click", () => {{
    box.textContent = DETAILS[el.dataset.idx] || "";
  }});
}}
</script>
</body>
</html>
"""


def configure_readonly_copyable_text(widget, root):
    """Make a Tk Text widget strictly read-only while allowing selection & copy."""
    import tkinter as tk

    # Exclude Tab so Tk's Text class binding never inserts a literal tab character.
    allowed_nav = {
        "Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next",
        "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
        "Escape",
    }

    def copy_selection(_event=None):
        try:
            selected = widget.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        root.clipboard_clear()
        root.clipboard_append(selected)
        root.update_idletasks()
        return "break"

    def copy_all(_event=None):
        content = widget.get("1.0", "end-1c")
        root.clipboard_clear()
        root.clipboard_append(content)
        root.update_idletasks()
        return "break"

    def select_all(_event=None):
        widget.tag_add("sel", "1.0", "end-1c")
        return "break"

    def on_key(event):
        ctrl = bool(event.state & 0x4)
        key = event.keysym
        if ctrl and key in ("c", "C", "Insert"):
            return copy_selection()
        if ctrl and key in ("a", "A"):
            return select_all()
        if key in allowed_nav:
            return None
        return "break"

    menu = tk.Menu(widget, tearoff=0)
    menu.add_command(label="複製選取文字 (Ctrl+C)", command=copy_selection)
    menu.add_command(label="全選 (Ctrl+A)", command=select_all)
    menu.add_separator()
    menu.add_command(label="複製整頁內容", command=copy_all)

    def show_menu(event):
        widget.focus_set()
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    widget.configure(state="normal", exportselection=True, undo=False)
    widget.bind("<Key>", on_key)
    widget.bind("<<Paste>>", lambda _e: "break")
    widget.bind("<<PasteSelection>>", lambda _e: "break")
    widget.bind("<<Cut>>", lambda _e: "break")
    widget.bind("<<Clear>>", lambda _e: "break")
    widget.bind("<Button-2>", lambda _e: "break")
    widget.bind("<Button-3>", show_menu)
    widget.bind("<Control-c>", copy_selection)
    widget.bind("<Control-C>", copy_selection)
    widget.bind("<Control-Insert>", copy_selection)
    widget.bind("<Control-a>", select_all)
    widget.bind("<Control-A>", select_all)
    return copy_all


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
    """Apply DPI-scaled initial geometry and minsize capped to fit the display."""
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
    win.geometry(f"{target_w}x{target_h}")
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
            for elem in ("TLabel", "TButton", "TEntry", "TNotebook.Tab", "TLabelframe.Label"):
                try:
                    style.configure(elem, font=("Microsoft JhengHei UI", 10))
                except Exception:
                    pass
        except Exception:
            pass
    return scale


def open_topology_window(parent, report, *, base_class=DEFAULT_CSV):
    """Open an interactive read-only Tkinter Canvas window for the topology graph."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from taxonomy_review.class_table_metadata import DEFAULT_TREE

    baseline_meta = load_baseline_metadata_safe(base_class)
    graph = build_topology_graph(report, baseline_metadata=baseline_meta)
    layout_data = layout_topology_graph(graph)

    win = tk.Toplevel(parent)
    dpi_scale = get_dpi_scale(win)
    win.title("ATEI 分類拓撲可視化 — 唯讀預覽")
    apply_scaled_window_bounds(win, 1120, 780, 820, 560, dpi_scale)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(2, weight=1)

    zoom_level = [1.0]
    selected_label = [None]

    toolbar = ttk.Frame(win, padding=(10, 8))
    toolbar.grid(row=0, column=0, sticky="ew")
    summary = layout_data["Summary"]
    conflict_suffix = " ｜ ⚠ 含衝突（請見摘要）" if layout_data.get("HasConflicts") else ""
    ttk.Label(
        toolbar,
        text=(
            f"唯讀分類拓撲（節點 {summary['NodeCount']}、本次新增 {summary['NewNodeCount']}、"
            f"新增邊 {summary['ProposedEdgeCount']}、既有相同邊 {summary['IdenticalEdgeCount']}）"
            f"{conflict_suffix}"
        ),
        font=("Microsoft JhengHei UI", 10, "bold"),
    ).pack(side="left")

    legend = ttk.Frame(win, padding=(10, 0, 10, 6))
    legend.grid(row=1, column=0, sticky="ew")
    for text, bg, fg in (
        ("■ 本次新增節點", "#E6F4EA", "#1E8E3E"),
        ("■ 既有節點＋補中繼資料", "#FEF7E0", "#B06000"),
        ("■ 既有基準節點", "#E8F0FE", "#1A73E8"),
    ):
        tk.Label(
            legend, text=text, bg=bg, fg=fg,
            padx=6, pady=2, relief="solid", borderwidth=1,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side="left", padx=(0, 8))
    ttk.Label(
        legend,
        text="連線：綠實線＝contains 新增邊 ｜ 紫虛線＝其他關係新增邊 ｜ 灰虛線＝既有相同邊 ｜ 左鍵拖曳平移、Ctrl+滾輪縮放",
    ).pack(side="left", padx=(6, 0))

    canvas_frame = ttk.Frame(win)
    canvas_frame.grid(row=2, column=0, sticky="nsew")
    canvas_frame.columnconfigure(0, weight=1)
    canvas_frame.rowconfigure(0, weight=1)

    canvas = tk.Canvas(canvas_frame, bg="#FFFFFF", highlightthickness=0)
    hbar = ttk.Scrollbar(canvas_frame, orient="horizontal", command=canvas.xview)
    vbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=canvas.yview)
    canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")

    detail_frame = ttk.LabelFrame(win, text="節點詳細資訊（可滑鼠選取並 Ctrl+C／右鍵複製）", padding=6)
    detail_frame.grid(row=3, column=0, sticky="ew", padx=10, pady=(4, 10))
    detail_frame.columnconfigure(0, weight=1)
    detail_text = tk.Text(
        detail_frame, height=7, wrap="word",
        font=("Microsoft JhengHei UI", 10), padx=6, pady=4,
    )
    detail_text.grid(row=0, column=0, sticky="ew")
    configure_readonly_copyable_text(detail_text, win)

    def set_detail(content):
        detail_text.delete("1.0", "end")
        detail_text.insert("1.0", content)

    set_detail("點選上方任一分類節點卡片，即可檢視與複製完整的母子關係、中文名稱 (CT)、Explanation 與 Notes。")

    node_by_label = {n["Label"]: n for n in layout_data["PositionedNodes"]}

    def draw():
        canvas.delete("all")
        z = zoom_level[0]
        s = z * dpi_scale
        if not layout_data["PositionedNodes"]:
            canvas.create_text(
                scaled_px(320, dpi_scale), scaled_px(140, dpi_scale),
                text="本次預覽沒有新增分類邊或節點可顯示。",
                font=("Microsoft JhengHei UI", 12), fill="#5F6368",
            )
            canvas.configure(scrollregion=(0, 0, scaled_px(640, dpi_scale), scaled_px(280, dpi_scale)))
            return

        sel = selected_label[0]
        arrow_shape = (
            scaled_px(10, dpi_scale),
            scaled_px(12, dpi_scale),
            scaled_px(4, dpi_scale),
        )
        for edge in layout_data["PositionedEdges"]:
            is_contains = edge["Relation"].strip().casefold() in ("", "contains")
            highlighted = sel is not None and (edge["Parent"] == sel or edge["Child"] == sel)
            color = (
                "#D93025" if highlighted
                else "#9AA0A6" if edge["Kind"] == "IDENTICAL_EXISTING"
                else "#1E8E3E" if is_contains else "#9334E6"
            )
            width_px = scaled_px(3 if highlighted else 2, dpi_scale)
            x1, y1 = edge["X1"] * s, edge["Y1"] * s
            x2, y2 = edge["X2"] * s, edge["Y2"] * s
            mid_x = (x1 + x2) / 2.0
            dash = (6, 4) if (not is_contains or edge["Kind"] == "IDENTICAL_EXISTING") else None
            canvas.create_line(
                x1, y1, mid_x, y1, mid_x, y2, x2, y2,
                smooth=True, fill=color, width=width_px,
                arrow=tk.LAST, arrowshape=arrow_shape, dash=dash,
            )

        # Keep point-sized font proportional to zoom_level while pixel geometry scales by zoom * dpi_scale.
        font_size = max(7, int(round(9 * z)))
        for idx, node in enumerate(layout_data["PositionedNodes"]):
            style = NODE_STYLES.get(node["Kind"], NODE_STYLES["EXISTING_ANCHOR"])
            x1, y1 = node["X"] * s, node["Y"] * s
            x2, y2 = (node["X"] + node["Width"]) * s, (node["Y"] + node["Height"]) * s
            is_sel = node["Label"] == sel
            tag = f"node_{idx}"
            canvas.create_rectangle(
                x1, y1, x2, y2,
                fill=style["fill"],
                outline="#D93025" if is_sel else style["outline"],
                width=scaled_px(3 if is_sel else 2, dpi_scale),
                tags=(tag, "node_card"),
            )
            title_lines = _wrap_card_title(node["Label"], width=34, max_lines=2)
            ct_text = node["CT"] or f"[{style['badge']}]"
            label_str = "\n".join(title_lines) + "\n" + _wrap_card_title(ct_text, width=24, max_lines=1)[0]
            canvas.create_text(
                x1 + 10 * s, y1 + 8 * s,
                anchor="nw",
                text=label_str,
                font=("Microsoft JhengHei UI", font_size),
                fill="#202124",
                tags=(tag, "node_card"),
            )

        canvas.configure(scrollregion=(0, 0, layout_data["Width"] * s, layout_data["Height"] * s))

    def select_node(label):
        selected_label[0] = label
        node = node_by_label.get(label)
        if node is not None:
            set_detail(format_node_detail(node))
        draw()

    # Bind stable node tags once outside draw() so zooming/clicking never accumulates Tcl callbacks.
    for idx, node in enumerate(layout_data["PositionedNodes"]):
        canvas.tag_bind(f"node_{idx}", "<Button-1>", lambda _e, lbl=node["Label"]: select_node(lbl))

    def zoom(factor):
        zoom_level[0] = max(0.45, min(2.0, round(zoom_level[0] * factor, 2)))
        draw()

    def reset_zoom():
        zoom_level[0] = 1.0
        draw()

    def preview_in_browser():
        try:
            url = open_html_in_browser(render_topology_html(layout_data))
        except (OSError, ValueError) as exc:
            messagebox.showerror("瀏覽器檢閱失敗", f"無法啟動記憶體檢閱預覽：{exc}", parent=win)
            return
        set_detail(f"已於記憶體快取產製互動式 HTML 拓撲圖並呼叫瀏覽器開啟（未寫入磁碟）：\n{url}")

    def export_html():
        target = filedialog.asksaveasfilename(
            parent=win,
            title="匯出互動式 HTML 拓撲圖",
            defaultextension=".html",
            initialfile="ATEI_分類拓撲預覽.html",
            filetypes=[("HTML 網頁", "*.html")],
        )
        if not target:
            return
        raw = Path(target)
        if os.path.lexists(raw):
            info = raw.lstat()
            if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
                messagebox.showerror("匯出失敗", "禁止匯出至符號連結或重解析點。", parent=win)
                return
            if not stat.S_ISREG(info.st_mode):
                messagebox.showerror("匯出失敗", "匯出目標必須為一般檔案路徑。", parent=win)
                return
        lexical, resolved = raw.absolute(), raw.resolve()
        for protected in (DEFAULT_ARCHIVE_ROOT, DEFAULT_TREE.parent, DEFAULT_CSV.parent):
            for cand in (lexical, resolved):
                for prot in (protected.absolute(), protected.resolve()):
                    c_parts = tuple(p.casefold() for p in cand.parts)
                    p_parts = tuple(p.casefold() for p in prot.parts)
                    if len(c_parts) >= len(p_parts) and c_parts[:len(p_parts)] == p_parts:
                        messagebox.showerror(
                            "匯出失敗",
                            f"禁止將檔案匯出至受保護的歸檔或基準表目錄內：{protected}",
                            parent=win,
                        )
                        return
        try:
            resolved.write_text(render_topology_html(layout_data), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("匯出失敗", f"無法寫入檔案：{exc}", parent=win)
            return
        messagebox.showinfo("匯出完成", f"已匯出互動式 HTML 拓撲圖：\n{resolved}", parent=win)

    ttk.Button(toolbar, text="瀏覽器檢閱", command=preview_in_browser).pack(side="right", padx=4)
    ttk.Button(toolbar, text="匯出 HTML 拓撲圖…", command=export_html).pack(side="right", padx=4)
    ttk.Button(toolbar, text="100%", command=reset_zoom).pack(side="right", padx=2)
    ttk.Button(toolbar, text="縮小 (-)", command=lambda: zoom(0.85)).pack(side="right", padx=2)
    ttk.Button(toolbar, text="放大 (+)", command=lambda: zoom(1.18)).pack(side="right", padx=2)

    # Mouse drag panning and Ctrl+Wheel zoom.
    canvas.bind("<ButtonPress-1>", lambda e: canvas.scan_mark(e.x, e.y))
    canvas.bind("<B1-Motion>", lambda e: canvas.scan_dragto(e.x, e.y, gain=1))
    canvas.bind("<Control-MouseWheel>", lambda e: zoom(1.12 if e.delta > 0 else 0.89))
    canvas.bind("<Control-Button-4>", lambda _e: zoom(1.12))
    canvas.bind("<Control-Button-5>", lambda _e: zoom(0.89))

    draw()
    return win


MAX_PREVIEW_CACHE_ITEMS = 16
MAX_PREVIEW_PAGE_BYTES = 16 * 1024 * 1024
_PREVIEW_CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"


class _InMemoryPreviewServer:
    """Loopback-only HTTP server serving cached HTML pages directly from memory (zero disk writes)."""

    def __init__(self, *, max_items=MAX_PREVIEW_CACHE_ITEMS):
        self._lock = threading.Lock()
        self._cache = OrderedDict()
        self._max_items = max(1, int(max_items))
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self, send_body):
                path = self.path.split("?", 1)[0]
                if not path.startswith("/view/"):
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if send_body:
                        self.wfile.write(b"Not Found")
                    return
                token = path[len("/view/"):]
                with parent._lock:
                    payload = parent._cache.get(token)
                if payload is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if send_body:
                        self.wfile.write(b"Preview expired or not found")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", _PREVIEW_CSP)
                self.end_headers()
                if send_body:
                    self.wfile.write(payload)

            def do_GET(self):
                self._serve(True)

            def do_HEAD(self):
                self._serve(False)

            def log_message(self, format, *args):  # noqa: A002
                return

        class LoopbackServer(ThreadingHTTPServer):
            allow_reuse_address = False
            daemon_threads = True

        self._httpd = LoopbackServer(("127.0.0.1", 0), Handler)
        self._port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            daemon=True,
            name="atei-inmemory-preview",
        )
        self._thread.start()

    @property
    def port(self):
        return self._port

    def register_html(self, html_text):
        if not isinstance(html_text, str):
            raise ValueError("HTML preview content must be a string")
        payload = html_text.encode("utf-8")
        if len(payload) > MAX_PREVIEW_PAGE_BYTES:
            raise ValueError("HTML preview content exceeds in-memory byte budget")
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._cache[token] = payload
            while len(self._cache) > self._max_items:
                self._cache.popitem(last=False)
        return f"http://127.0.0.1:{self._port}/view/{token}"

    def close(self):
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()
            self._thread.join(timeout=2.0)


_PREVIEW_SERVER_LOCK = threading.Lock()
_PREVIEW_SERVER = None


def shutdown_preview_server():
    """Stop the singleton in-memory browser preview server if running."""
    global _PREVIEW_SERVER
    with _PREVIEW_SERVER_LOCK:
        server = _PREVIEW_SERVER
        _PREVIEW_SERVER = None
    if server is not None:
        server.close()


atexit.register(shutdown_preview_server)


def open_html_in_browser(html_text, *, opener=None):
    """Store rendered HTML in memory cache and open it in the user's browser (zero disk writes)."""
    global _PREVIEW_SERVER
    with _PREVIEW_SERVER_LOCK:
        if _PREVIEW_SERVER is None:
            _PREVIEW_SERVER = _InMemoryPreviewServer()
        server = _PREVIEW_SERVER
    url = server.register_html(html_text)
    launch = opener if opener is not None else (lambda target: webbrowser.open(target, new=2))
    launch(url)
    return url
