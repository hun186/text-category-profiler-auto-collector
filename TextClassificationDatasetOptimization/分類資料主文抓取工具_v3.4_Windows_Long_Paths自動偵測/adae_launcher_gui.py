"""ADAE optional desktop launcher. Existing drag-and-drop BAT remains the default."""
from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tempfile

from adae_delivery_eval import run_observation
from adae_hidpi import (apply_scaled_window_bounds, configure_hidpi_ui,
                        enable_windows_dpi_awareness, scaled_px)

MODES = (
    ("智慧取得與整合（預設）", "adaptive"),
    ("強制重新爬取", "recrawl"),
    ("僅使用既有正文（不連網爬文）", "reuse-only"),
)


OBSERVATION_FIELDS = (
    ("service", "AI 服務", "--ai-service"),
    ("model", "模型名稱", "--ai-model"),
    ("reasoning", "推理強度", "--ai-reasoning"),
    ("elapsed", "Stage 1 耗時（秒）", "--ai-elapsed-seconds"),
    ("quota", "額度／費用數值", "--ai-quota"),
    ("unit", "額度／費用單位", "--ai-quota-unit"),
)


def observation_args(values=None):
    """Validate optional operator input using the existing receipt contract."""
    values = {} if values is None else values
    normalized = {key: (values.get(key, "").strip() or None)
                  for key, _, _ in OBSERVATION_FIELDS}
    run_observation(**normalized)
    return [f"{flag}={normalized[key]}" for key, _, flag in OBSERVATION_FIELDS
            if normalized[key] is not None]


def prepare_run(input_zip, mode, *, test=False, dry=False, observation=None, evaluate_v15=False):
    """Reserve a new isolated output root; never clear prior output."""
    if mode not in {value for _, value in MODES}:
        raise ValueError("未知正文取得模式")
    extra_args = observation_args(observation)
    source = Path(input_zip).resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".zip":
        raise ValueError("請選取存在的 ZIP 檔")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_root = Path(tempfile.mkdtemp(prefix=f"ADAE_Run_{stamp}_", dir=source.parent))
    name = f"Article_Text_Package_{'TEST_' if test else ''}{stamp}"
    output = run_root / name
    output_zip = run_root / (name + ".zip")
    logs = run_root / "logs"
    command = [sys.executable, "-u", str(Path(__file__).resolve().with_name("scrape_articles.py")),
               "--input-zip", str(source), "--output-dir", str(output),
               "--output-zip", str(output_zip), "--log-dir", str(logs),
               "--body-mode", mode, "--dedupe-scope", "category"]
    command.extend(extra_args)
    if evaluate_v15:
        command.append("--evaluate-v15")
    if test:
        command.append("--test-mode")
    if dry:
        command.append("--dry-run")
    return command, run_root, output_zip


def start_scraper(command, log_file):
    """Always use UTF-8 for redirected Chinese diagnostics, independent of locale."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.Popen(command, shell=False, cwd=Path(__file__).resolve().parent,
                            stdout=log_file, stderr=subprocess.STDOUT, env=env)


class Launcher:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox
        self.root, self.dialog, self.messagebox = root, filedialog, messagebox
        self.process = None
        self.log_file = None
        self.log_path = None
        self.output_zip = None
        self.dry = False
        root.title("ADAE 智慧正文取得工具")
        scale = configure_hidpi_ui(root)
        apply_scaled_window_bounds(root, 740, 380, 620, 340, scale)
        root.columnconfigure(0, weight=1)
        frame = ttk.Frame(root, padding=scaled_px(14, scale))
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)
        self.source = tk.StringVar()
        self.mode = tk.StringVar(value="adaptive")
        self.test_mode = tk.BooleanVar(value=False)
        self.dry_run = tk.BooleanVar(value=False)
        self.evaluate_v15 = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="請選取 Stage 1 分類擴增成果 ZIP。")
        ttk.Label(frame, text="Stage 1 來源 ZIP").grid(row=0, column=0, sticky="w")
        self.entry = ttk.Entry(frame, textvariable=self.source)
        self.entry.grid(row=1, column=0, sticky="ew", pady=5)
        self.pick = ttk.Button(frame, text="瀏覽…", command=self.choose)
        self.pick.grid(row=1, column=1, padx=(8, 0))
        ttk.Label(frame, text="正文取得模式").grid(row=2, column=0, sticky="w", pady=(10, 5))
        self.controls = [self.entry, self.pick]
        for i, (label, value) in enumerate(MODES, 3):
            control = ttk.Radiobutton(frame, text=label, value=value, variable=self.mode)
            control.grid(row=i, column=0, columnspan=2, sticky="w", pady=3)
            self.controls.append(control)
        for i, (label, variable) in enumerate((
            ("測試模式（索引最多 10 篇／每類最多 20 篇）", self.test_mode),
            ("只檢查資料格式（乾跑，不爬文）", self.dry_run),
        ), 6):
            control = ttk.Checkbutton(frame, text=label, variable=variable)
            control.grid(row=i, column=0, sticky="w", pady=3)
            self.controls.append(control)
        observation = ttk.LabelFrame(frame, text="AI 執行資訊（選填）", padding=scaled_px(8, scale))
        observation.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        observation.columnconfigure(1, weight=1)
        observation.columnconfigure(3, weight=1)
        self.observation = {}
        for index, (key, label, _) in enumerate(OBSERVATION_FIELDS):
            row, col = divmod(index, 2)
            col *= 2
            variable = tk.StringVar(master=root)
            self.observation[key] = variable
            ttk.Label(observation, text=label).grid(row=row, column=col, sticky="w", padx=(0, 4), pady=2)
            field = ttk.Entry(observation, textvariable=variable, width=16)
            field.grid(row=row, column=col+1, sticky="ew", padx=(0, 8), pady=2)
            self.controls.append(field)
        ttk.Label(observation, text="服務與模型須成對；額度與單位須成對。未填不估算，僅記錄本次 Stage 1。",
                  wraplength=scaled_px(580, scale), justify="left").grid(row=3, column=0, columnspan=4, sticky="w")
        contract = ttk.Checkbutton(observation, text="來源使用 V15（另行統計格式契約遵循率）", variable=self.evaluate_v15)
        contract.grid(row=4, column=0, columnspan=4, sticky="w", pady=3)
        self.controls.append(contract)
        self.start = ttk.Button(frame, text="執行正文取得", command=self.begin)
        self.start.grid(row=9, column=0, sticky="w", pady=10)
        self.controls.append(self.start)
        ttk.Label(frame, textvariable=self.status, wraplength=scaled_px(580, scale), justify="left").grid(
            row=10, column=0, columnspan=2, sticky="w")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def choose(self):
        path = self.dialog.askopenfilename(parent=self.root, filetypes=[("ZIP", "*.zip")])
        if path:
            self.source.set(path)

    def begin(self):
        if self.process is not None:
            return
        try:
            self.dry = self.dry_run.get()
            command, run_root, self.output_zip = prepare_run(
                self.source.get(), self.mode.get(), test=self.test_mode.get(), dry=self.dry,
                observation={key: var.get() for key, var in self.observation.items()},
                evaluate_v15=self.evaluate_v15.get())
            self.log_path = run_root / "launcher.log"
            self.log_file = self.log_path.open("xb")
            self.process = start_scraper(command, self.log_file)
        except (ValueError, OSError) as exc:
            if self.log_file is not None:
                self.log_file.close()
                self.log_file = None
            self.status.set(f"啟動失敗：{exc}")
            return
        for control in self.controls:
            control.configure(state="disabled")
        self.status.set(f"執行中：{self.mode.get()}\n詳細紀錄：{self.log_path}")
        self.root.after(200, self.poll)

    def poll(self):
        if self.process is None:
            return
        rc = self.process.poll()
        if rc is None:
            self.root.after(200, self.poll)
            return
        self.log_file.close()
        self.log_file = None
        self.process = None
        for control in self.controls:
            control.configure(state="normal")
        if rc == 0 and self.dry:
            self.status.set(f"乾跑完成，未產生正文 ZIP。\n紀錄：{self.log_path}")
        elif rc == 0 and self.output_zip.is_file():
            self.status.set(f"正文取得程序完成，仍須 Stage 3 清校。\nZIP：{self.output_zip}\n紀錄：{self.log_path}")
        else:
            self.status.set(f"程序未完成（exit={rc}）；保留已產生的檔案。\n紀錄：{self.log_path}")

    def close(self):
        if self.process is not None:
            self.messagebox.showwarning("作業執行中", "請勿在正文取得程序執行期間關閉視窗。", parent=self.root)
            return
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args(argv)
    import tkinter as tk
    enable_windows_dpi_awareness()
    root = tk.Tk()
    if args.smoke_test:
        root.withdraw()
    Launcher(root)
    if args.smoke_test:
        root.update_idletasks()
        root.destroy()
    else:
        root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
