"""ATEI desktop front end for the read-only three-stage task preview."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from queue import Empty, Queue
import threading

from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.task_review import preview_task

STAGES = ("1. 分類擴增成果 ZIP", "2. 本機爬文成果 ZIP", "3. ChatGPT 清整成果 ZIP")


def selected_paths(values):
    if len(values) != 3 or any(not value for value in values):
        raise ValueError("請選取三個階段的 ZIP 檔案。")
    paths = tuple(Path(value).resolve(strict=True) for value in values)
    if len(set(paths)) != 3 or any(not p.is_file() or p.suffix.lower() != ".zip" for p in paths):
        raise ValueError("請選取三個不同且存在的 ZIP 檔案。")
    return paths


def run_preview(paths, results):
    # No Tk calls in the worker thread; only immutable selected paths.
    try:
        results.put(("result", preview_task(*paths)))
    except Exception as exc:
        results.put(("error", f"{type(exc).__name__}: {exc}"))


def summary_text(report):
    archive, delta = report["Archive"], report["TaxonomyDelta"]
    conflicts = delta["Conflicts"]
    pairing = report.get("TaskPairing", {})
    coverage = report.get("CleaningCoverage", {})
    coverage_label = {
        "COVERAGE_CONSISTENT": "清校紀錄與原始／輸出檔名一致",
        "COVERAGE_REVIEW_REQUIRED": "發現紀錄與檔案差異",
        "COVERAGE_UNAVAILABLE": "紀錄缺失、歧義或格式不支援",
    }.get(coverage.get("Status"), "尚未驗證")
    pairing_label = {
        "CORROBORATED_NOT_VERIFIED": "既有紀錄互相吻合，仍須人工確認",
        "MISMATCH_REVIEW_REQUIRED": "發現配對差異，請檢查選取檔案",
        "INSUFFICIENT_EVIDENCE": "既有紀錄不足，須人工確認",
    }.get(pairing.get("Status"), "尚未驗證")
    lines = [
        "唯讀預覽完成（尚未入庫）",
        f"三階段是否同一任務：{pairing_label}，請勿視為正式核准。",
        f"清校紀錄覆蓋檢查：{coverage_label}（不代表語意驗證）",
        f"ZIP 內容完整性：{'通過' if archive['PayloadIntegrityVerified'] else '未驗證'}",
        f"第一階段排除連結檔：{len(archive['Stage1']['ExcludeFiles'])} 個",
        f"第二階段：保留 ZIP，不解壓縮（{archive['Stage2']['MemberFiles']} 個成員）",
        f"第三階段正文：{archive['Stage3']['LabelledTextFiles']} 篇",
        f"TopicTree 新增關係：{len(delta['ProposedEdgeAdditions'])} 筆",
        f"TopicTree 新圖節點：{len(delta['NewGraphNodes'])} 個",
        f"ClassTable 新增條目：{len(delta['ProposedMetadataAdditions'])} 筆",
        f"既有相同關係：{len(delta['IdenticalExistingEdges'])} 筆",
        f"既有相同 metadata：{len(delta['IdenticalExistingMetadata'])} 筆",
        f"待處理衝突：{len(conflicts)} 項",
        "",
        "【新增關係（候選）】",
    ]
    lines.extend(f"{row[0]}  →  {row[1]}  ({row[3]})"
                 for row in delta["ProposedEdgeAdditions"])
    lines.append("\n【新增 ClassTable 候選】")
    lines.extend(f"{label}  —  {value['CT']}"
                 for label, value in delta["ProposedMetadataAdditions"].items())
    lines.append("\n【清整正文分類】")
    lines.extend(archive["Stage3"]["Labels"])
    lines.append("\n【任務配對紀錄】")
    lines.extend(f"一致：{name}" for name in pairing.get("MatchingCrawlerRecords", []))
    lines.extend(json.dumps(item, ensure_ascii=False) for item in pairing.get("Issues", []))
    lines.extend(json.dumps(item, ensure_ascii=False) for item in pairing.get("UnavailableEvidence", []))
    lines.append("\n【清校紀錄與正文對照】")
    if "RecordRows" in coverage:
        lines.append(f"紀錄 {coverage['RecordRows']} 筆；原文 {coverage['RawArticles']} 篇；清整 {coverage['CleanedArticles']} 篇")
    lines.extend(json.dumps(item, ensure_ascii=False) for item in coverage.get("Issues", []))
    lines.append("\n【分類衝突】")
    lines.extend(json.dumps(item, ensure_ascii=False) for item in conflicts)
    if not conflicts:
        lines.append("未發現本次結構預覽涵蓋的衝突；不代表任務已配對或資料已核准。")
    lines.append("\n正式分類表、訓練資料及原始 ZIP 均未修改。")
    return "\n".join(lines)


class ReviewWindow:
    def __init__(self, root):
        # Lazy Tk imports keep headless unit tests dependency-light.
        import tkinter as tk
        from tkinter import ttk
        self.root = root
        self.tk = tk
        self.busy = False
        self.results = Queue()
        self.paths = [tk.StringVar(master=root) for _ in STAGES]
        self.status = tk.StringVar(master=root, value="請選取三個 ZIP，再執行唯讀預覽。")
        root.title("ATEI 智慧分類審核工具 — 唯讀預覽")
        root.geometry("1080x740")
        root.minsize(760, 520)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(7, weight=1)
        ttk.Label(frame, text="三階段成果匯入", font=("Microsoft JhengHei UI", 14, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        self.select_buttons = []
        for i, (stage, value) in enumerate(zip(STAGES, self.paths)):
            ttk.Label(frame, text=stage).grid(row=i+1, column=0, sticky="w", padx=(0, 8), pady=4)
            ttk.Entry(frame, textvariable=value, state="readonly").grid(
                row=i+1, column=1, sticky="ew", pady=4)
            button = ttk.Button(frame, text="瀏覽…", command=lambda n=i: self.choose(n))
            button.grid(row=i+1, column=2, padx=(8, 0))
            self.select_buttons.append(button)
        baseline = ttk.Label(frame, text=f"目前基準：{DEFAULT_TREE.name} / {DEFAULT_CSV.name}\n"
                            f"{DEFAULT_TREE.parent}", wraplength=700)
        baseline.grid(row=4, column=0, columnspan=3, sticky="w", pady=8)
        actions = ttk.Frame(frame)
        actions.grid(row=5, column=0, columnspan=3, sticky="ew")
        self.start = ttk.Button(actions, text="執行唯讀審核預覽", command=self.begin)
        self.start.pack(side="left")
        self.clear = ttk.Button(actions, text="清除選取", command=self.reset)
        self.clear.pack(side="left", padx=8)
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=160)
        self.progress.pack(side="left", padx=8)
        ttk.Label(frame, textvariable=self.status, wraplength=740).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=8)
        notebook = ttk.Notebook(frame)
        notebook.grid(row=7, column=0, columnspan=3, sticky="nsew")
        self.summary = self.make_text(notebook, "審核摘要", wrap="word")
        self.details = self.make_text(notebook, "完整差異與驗證紀錄", wrap="word")
        ttk.Label(frame, text="目前不提供正式寫入、解壓歸檔或 Yes/No 提交。").grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(8, 0))
        root.protocol("WM_DELETE_WINDOW", self.close)

    def make_text(self, notebook, title, wrap):
        from tkinter import ttk
        pane = ttk.Frame(notebook)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(0, weight=1)
        widget = self.tk.Text(pane, wrap=wrap, state="disabled")
        bar = ttk.Scrollbar(pane, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=bar.set)
        widget.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        notebook.add(pane, text=title)
        return widget

    @staticmethod
    def set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def invalidate(self):
        self.set_text(self.summary, "")
        self.set_text(self.details, "")
        self.status.set("請執行唯讀預覽；先前結果已清除。")

    def choose(self, index):
        from tkinter import filedialog
        if self.busy:
            return
        selected = filedialog.askopenfilename(parent=self.root, title=STAGES[index],
                                               filetypes=[("ZIP 檔案", "*.zip")])
        if selected:
            self.paths[index].set(selected)
            self.invalidate()

    def reset(self):
        if self.busy:
            return
        for path in self.paths:
            path.set("")
        self.invalidate()

    def set_busy(self, busy):
        self.busy = busy
        for button in [*self.select_buttons, self.start, self.clear]:
            button.configure(state="disabled" if busy else "normal")
        if busy:
            self.progress.start(15)
        else:
            self.progress.stop()

    def begin(self):
        if self.busy:
            return
        self.invalidate()
        try:
            paths = selected_paths([value.get() for value in self.paths])
        except (OSError, ValueError) as exc:
            self.status.set(f"輸入有誤：{exc}")
            return
        self.status.set("正在驗證 ZIP 及分類差異，尚未修改任何資料。")
        self.set_busy(True)
        threading.Thread(target=run_preview, args=(paths, self.results), daemon=True).start()
        self.root.after(80, self.poll)

    def poll(self):
        try:
            kind, value = self.results.get_nowait()
        except Empty:
            self.root.after(80, self.poll)
            return
        try:
            if kind == "result":
                self.set_text(self.summary, summary_text(value))
                self.set_text(self.details, json.dumps(value, ensure_ascii=False, indent=2))
                self.status.set("唯讀預覽完成；任務配對尚未驗證，沒有正式入庫。")
            else:
                self.status.set("預覽失敗，沒有修改資料。")
                self.set_text(self.summary, value)
        finally:
            self.set_busy(False)

    def close(self):
        if self.busy:
            # Worker performs only reads; closing must never be mistaken for success.
            from tkinter import messagebox
            if not messagebox.askyesno("結束預覽", "唯讀驗證尚未完成，要關閉工具嗎？",
                                       parent=self.root):
                return
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    import tkinter as tk
    root = tk.Tk()
    if args.smoke_test:
        root.withdraw()
    ReviewWindow(root)
    if args.smoke_test:
        root.update_idletasks()
        root.update()
        root.destroy()
        print("ATEI GUI smoke test passed.")
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
