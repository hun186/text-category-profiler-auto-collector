"""ATEI desktop front end for the read-only three-stage task preview."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from queue import Empty, Queue
import threading

from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.task_review import preview_task
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, plan_archive_paths, verify_member_destinations,
)
from taxonomy_review.kpi_report import open_kpi_window
from taxonomy_review.taxonomy_topology_view import (
    configure_hidpi_ui,
    configure_readonly_copyable_text,
    enable_windows_dpi_awareness,
    open_topology_window,
    scaled_px,
)

STAGES = ("1. 分類擴增成果 ZIP", "2. 本機爬文成果 ZIP", "3. ChatGPT 清整成果 ZIP")


def selected_paths(values):
    if len(values) != 3 or any(not value for value in values):
        raise ValueError("請選取三個階段的 ZIP 檔案。")
    paths = tuple(Path(value).resolve(strict=True) for value in values)
    if len(set(paths)) != 3 or any(not p.is_file() or p.suffix.lower() != ".zip" for p in paths):
        raise ValueError("請選取三個不同且存在的 ZIP 檔案。")
    return paths


def archive_settings(root, domain, topic, day):
    # All blank means taxonomy-only preview. Never guess the operation date.
    if not any((domain, topic, day)):
        return None
    if not all((root, domain, topic, day)):
        raise ValueError("歸檔預覽需要根目錄、領域、主題及 YYYYMMDD 日期；或將三個欄位全部留空。")
    return (root, domain, topic, day)


def archive_destination_text(report):
    plan = report.get("ArchiveDestination")
    if plan is None:
        return "未設定歸檔位置；本次僅進行分類審核。"
    if plan.get("Status") == "DESTINATION_REVIEW_REQUIRED":
        return "歸檔位置需檢查（尚未建立目錄）：\n" + plan["Error"]
    lines = ["歸檔位置唯讀預覽（尚未建立目錄）", plan["TaskDirectory"], ""]
    actions = ("解壓並排除連結子目錄", "保留原始 ZIP", "解壓清整成果")
    for stage, action in zip(plan["Stages"], actions):
        lines.extend([f"{stage['Stage']}. {action}", stage["Destination"], ""])
    summary = plan.get("MemberSummary")
    if plan.get("MemberDestinationPathsVerified") and isinstance(summary, dict):
        lines.append(
            f"成員目的路徑唯讀檢查通過：Stage 1 保留 {summary['Stage1KeptFiles']} 檔"
            f"（排除 {summary['Stage1ExcludedFiles']} 檔）、"
            f"Stage 3 解壓 {summary['Stage3ExtractedFiles']} 檔、"
            f"最長路徑 {summary['MaxDestinationUtf16Units']} UTF-16 units。"
        )
    lines.extend(plan["Warnings"])
    if plan.get("MemberDestinationPathsVerified"):
        lines.append("此結果為唯讀路徑驗證，尚未建立目錄，也不是正式入庫核准。")
    else:
        lines.append("此結果尚未驗證每個解壓目的路徑，也不是正式入庫核准。")
    return "\n".join(lines)


def run_preview(paths, results, settings=None):
    # No Tk calls in the worker thread; snapshot selected paths and settings.
    try:
        report = preview_task(*paths)
        if settings is not None:
            root, domain, topic, day = settings
            try:
                archive = report.get("Archive") if isinstance(report, dict) else None
                verification = (
                    archive.get("ArchiveVerification") if isinstance(archive, dict) else None
                )
                if (isinstance(verification, dict)
                        and set(verification) == {"Stage1", "Stage2", "Stage3"}
                        and all(isinstance(verification[k], dict)
                                and "ArchiveSha256" in verification[k]
                                for k in ("Stage1", "Stage2", "Stage3"))):
                    hashes = {k: verification[k]["ArchiveSha256"] for k in ("Stage1", "Stage2", "Stage3")}
                    destination = verify_member_destinations(
                        *paths, domain, topic, day,
                        archive_root=root,
                        expected_archive_hashes=hashes,
                        zip_payload_verified=bool(archive.get("PayloadIntegrityVerified")),
                    )
                else:
                    destination = plan_archive_paths(*paths, domain, topic, day, archive_root=root)
                report["ArchiveDestination"] = {"Status": "DESTINATION_PREVIEW", **destination}
            except (OSError, ValueError) as exc:
                report["ArchiveDestination"] = {
                    "Status": "DESTINATION_REVIEW_REQUIRED", "Error": str(exc),
                    "FilesModified": False, "Approved": False,
                }
        results.put(("result", report))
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
        self.dpi_scale = configure_hidpi_ui(root)
        self.busy = False
        self.last_report = None
        self._copy_tab_callbacks = {}
        self.results = Queue()
        self.paths = [tk.StringVar(master=root) for _ in STAGES]
        self.status = tk.StringVar(master=root, value="請選取三個 ZIP，再執行唯讀預覽。")
        root.title("ATEI 智慧分類審核工具 — 唯讀預覽")
        root.geometry(f"{scaled_px(1080, self.dpi_scale)}x{scaled_px(740, self.dpi_scale)}")
        root.minsize(scaled_px(760, self.dpi_scale), scaled_px(520, self.dpi_scale))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(8, weight=1)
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
                            f"{DEFAULT_TREE.parent}", wraplength=scaled_px(700, self.dpi_scale))
        baseline.grid(row=4, column=0, columnspan=3, sticky="w", pady=8)
        destination = ttk.LabelFrame(frame, text="歸檔位置（選填；僅預覽）", padding=6)
        destination.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        destination.columnconfigure(1, weight=1)
        self.archive_root = tk.StringVar(master=root, value=str(DEFAULT_ARCHIVE_ROOT))
        self.domain = tk.StringVar(master=root)
        self.topic = tk.StringVar(master=root)
        self.task_date = tk.StringVar(master=root)
        self.archive_inputs = []
        ttk.Label(destination, text="根目錄").grid(row=0, column=0, sticky="w")
        ttk.Entry(destination, textvariable=self.archive_root, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=4)
        self.root_button = ttk.Button(destination, text="選擇…", command=self.choose_archive_root)
        self.root_button.grid(row=0, column=2, sticky="e")
        fields = ttk.Frame(destination)
        fields.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        for i, (label, value) in enumerate((("領域", self.domain), ("主題", self.topic),
                                            ("任務日期 YYYYMMDD", self.task_date))):
            fields.columnconfigure(2*i+1, weight=1)
            ttk.Label(fields, text=label).grid(row=0, column=2*i, sticky="w", padx=(0, 4))
            entry = ttk.Entry(fields, textvariable=value, width=12)
            entry.grid(row=0, column=2*i+1, sticky="ew", padx=(0, 8))
            self.archive_inputs.append(entry)
        actions = ttk.Frame(frame)
        actions.grid(row=6, column=0, columnspan=3, sticky="ew")
        self.start = ttk.Button(actions, text="執行唯讀審核預覽", command=self.begin)
        self.start.pack(side="left")
        self.clear = ttk.Button(actions, text="清除選取", command=self.reset)
        self.clear.pack(side="left", padx=8)
        self.topology_button = ttk.Button(
            actions, text="檢視分類拓撲圖", command=self.show_topology, state="disabled",
        )
        self.topology_button.pack(side="left", padx=(0, 8))
        self.copy_tab_button = ttk.Button(
            actions, text="複製目前分頁", command=self.copy_current_tab,
        )
        self.copy_tab_button.pack(side="left", padx=(0, 8))
        self.kpi_button = ttk.Button(
            actions, text="KPI 歷史統計報表", command=self.show_kpi_report,
        )
        self.kpi_button.pack(side="left", padx=(0, 8))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=scaled_px(160, self.dpi_scale))
        self.progress.pack(side="left", padx=8)
        ttk.Label(frame, textvariable=self.status, wraplength=scaled_px(740, self.dpi_scale)).grid(
            row=7, column=0, columnspan=3, sticky="w", pady=8)
        notebook = ttk.Notebook(frame)
        notebook.grid(row=8, column=0, columnspan=3, sticky="nsew")
        self.notebook = notebook
        self.summary = self.make_text(notebook, "審核摘要", wrap="word")
        self.details = self.make_text(notebook, "完整差異與驗證紀錄", wrap="word", monospace=True)
        self.destination = self.make_text(notebook, "歸檔位置預覽", wrap="word")
        ttk.Label(
            frame,
            text="目前不提供正式寫入、解壓歸檔或 Yes/No 提交；文字區可拖曳選取並以 Ctrl+C 或右鍵複製。",
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(8, 0))
        for var in (self.archive_root, self.domain, self.topic, self.task_date):
            var.trace_add("write", lambda *_: self.invalidate())
        root.protocol("WM_DELETE_WINDOW", self.close)

    def make_text(self, notebook, title, wrap, *, monospace=False):
        from tkinter import ttk
        pane = ttk.Frame(notebook)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(0, weight=1)
        text_font = ("Consolas", 10) if monospace else ("Microsoft JhengHei UI", 10)
        widget = self.tk.Text(
            pane, wrap=wrap, font=text_font, padx=6, pady=6, spacing1=1, spacing3=2,
        )
        copy_all = configure_readonly_copyable_text(widget, self.root)
        bar = ttk.Scrollbar(pane, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=bar.set)
        widget.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        notebook.add(pane, text=title)
        self._copy_tab_callbacks[str(pane)] = copy_all
        return widget

    @staticmethod
    def set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def invalidate(self):
        self.last_report = None
        self.topology_button.configure(state="disabled")
        self.set_text(self.summary, "")
        self.set_text(self.details, "")
        self.set_text(self.destination, "")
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

    def choose_archive_root(self):
        from tkinter import filedialog
        if self.busy:
            return
        chosen = filedialog.askdirectory(parent=self.root, title="選擇既有歸檔根目錄",
                                         mustexist=True)
        if chosen:
            self.archive_root.set(chosen)

    def reset(self):
        if self.busy:
            return
        for path in self.paths:
            path.set("")
        for var in (self.domain, self.topic, self.task_date):
            var.set("")
        self.invalidate()

    def show_topology(self):
        if self.busy or self.last_report is None:
            return
        open_topology_window(self.root, self.last_report)

    def copy_current_tab(self):
        if self.busy:
            return
        selected_tab = self.notebook.select()
        callback = self._copy_tab_callbacks.get(str(selected_tab))
        if callback is not None:
            callback()
            self.status.set("已複製目前分頁全文至剪貼簿（亦可直接拖曳選取片段後 Ctrl+C 或右鍵複製）。")

    def show_kpi_report(self):
        if self.busy:
            return
        open_kpi_window(self.root, archive_root=self.archive_root.get())

    def set_busy(self, busy):
        self.busy = busy
        for button in [*self.select_buttons, self.start, self.clear, self.root_button,
                       self.copy_tab_button, self.kpi_button, *self.archive_inputs]:
            button.configure(state="disabled" if busy else "normal")
        self.topology_button.configure(
            state="normal" if (not busy and self.last_report is not None) else "disabled"
        )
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
            settings = archive_settings(self.archive_root.get(), self.domain.get(),
                                        self.topic.get(), self.task_date.get())
        except (OSError, ValueError) as exc:
            self.status.set(f"輸入有誤：{exc}")
            return
        self.status.set("正在驗證 ZIP 及分類差異，尚未修改任何資料。")
        self.set_busy(True)
        threading.Thread(target=run_preview, args=(paths, self.results, settings), daemon=True).start()
        self.root.after(80, self.poll)

    def poll(self):
        try:
            kind, value = self.results.get_nowait()
        except Empty:
            self.root.after(80, self.poll)
            return
        try:
            if kind == "result":
                self.last_report = value
                self.set_text(self.summary, summary_text(value))
                self.set_text(self.details, json.dumps(value, ensure_ascii=False, indent=2))
                self.set_text(self.destination, archive_destination_text(value))
                if value.get("ArchiveDestination", {}).get("Status") == "DESTINATION_REVIEW_REQUIRED":
                    self.status.set("唯讀審核完成；歸檔位置需檢查，沒有正式入庫。")
                else:
                    self.status.set("唯讀預覽完成；任務配對尚未驗證，沒有正式入庫。")
            else:
                self.last_report = None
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
    enable_windows_dpi_awareness()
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
