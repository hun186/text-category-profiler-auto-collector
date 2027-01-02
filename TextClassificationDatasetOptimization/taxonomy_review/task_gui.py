"""ATEI desktop front end for read-only task preview and confirmed formal execution."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from queue import Empty, Queue
import threading

from taxonomy_review.class_table_metadata import DEFAULT_CSV, DEFAULT_TREE
from taxonomy_review.task_review import preview_partial_task, preview_task
from taxonomy_review.adae_provenance_audit import audit_stage2
from taxonomy_review.archive_path_preview import (
    DEFAULT_ARCHIVE_ROOT, plan_archive_paths, verify_member_destinations,
)
from taxonomy_review import gui_execution_service as exec_svc
from taxonomy_review.archive_corpus_auditor import open_archive_auditor_window
from taxonomy_review.backup_inspector import open_backup_inspector_window
from taxonomy_review.baseline_taxonomy_explorer import open_baseline_explorer_window
from taxonomy_review.kpi_report import open_kpi_window
from taxonomy_review.multi_task_merge_preview import open_multi_task_merge_window
from taxonomy_review.snapshot_inspector import open_snapshot_inspector_window
from taxonomy_review.task_discovery import (
    discover_task_directory,
    format_discovery_text,
    list_archive_domains_and_topics,
)
from taxonomy_review.taxonomy_topology_view import (
    apply_scaled_window_bounds,
    configure_hidpi_ui,
    configure_readonly_copyable_text,
    enable_windows_dpi_awareness,
    open_topology_window,
    scaled_px,
)

STAGES = ("1. 分類擴增成果 ZIP", "2. 智慧正文取得成果 ZIP", "3. AI 清整成果 ZIP")


def selected_paths(values):
    if len(values) != 3 or any(not value for value in values):
        raise ValueError("請選取三個階段的 ZIP 檔案。")
    paths = tuple(Path(value).resolve(strict=True) for value in values)
    if len(set(paths)) != 3 or any(not p.is_file() or p.suffix.lower() != ".zip" for p in paths):
        raise ValueError("請選取三個不同且存在的 ZIP 檔案。")
    return paths


def selected_preview_paths(values):
    """Allow Stage 1 only, Stage 1+2, or full 3-stage read-only preview."""
    if len(values) != 3:
        raise ValueError("請選取第一階段 ZIP（可單獨預覽第一階段、第一＋二階段，或完整三階段）。")
    if not values[0]:
        raise ValueError("請至少選取第一階段 ZIP（可單獨預覽第一階段、第一＋二階段，或完整三階段）。")
    if values[2] and not values[1]:
        raise ValueError("選取第三階段 ZIP 時，須同時選取第一與第二階段 ZIP 才能進行完整三階段預覽。")
    if all(values):
        return selected_paths(values)
    resolved = []
    seen = set()
    for val in values:
        if not val:
            resolved.append(None)
            continue
        p = Path(val).resolve(strict=True)
        if not p.is_file() or p.suffix.lower() != ".zip":
            raise ValueError("請選取存在的 ZIP 檔案。")
        if p in seen:
            raise ValueError("不同階段不可選取同一個 ZIP 檔案。")
        seen.add(p)
        resolved.append(p)
    return tuple(resolved)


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
        if report.get("PreviewScope") in ("STAGE1_ONLY", "STAGE1_AND_STAGE2"):
            return "目前為提早唯讀預覽（尚未選取第三階段 ZIP），歸檔目標與正式入庫須選齊三階段。"
        return "未設定歸檔位置；本次僅進行分類審核。"
    if plan.get("Status") == "PARTIAL_PREVIEW_STAGE3_PENDING":
        return "提早唯讀預覽模式（尚未選取第三階段 ZIP）：\n" + plan["Error"]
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
        if summary.get("Stage1StrippedWrapperDir"):
            lines.append(f"已自動去除第 1 階段多餘單層外殼資料夾：{summary['Stage1StrippedWrapperDir']}")
        if summary.get("Stage3StrippedWrapperDir"):
            lines.append(f"已自動去除第 3 階段多餘單層外殼資料夾：{summary['Stage3StrippedWrapperDir']}")
    lines.extend(plan["Warnings"])
    if plan.get("MemberDestinationPathsVerified"):
        lines.append("此結果為唯讀路徑驗證，尚未建立目錄，也不是正式入庫核准。")
    else:
        lines.append("此結果尚未驗證每個解壓目的路徑，也不是正式入庫核准。")
    return "\n".join(lines)


def attach_adae_preview(report, paths):
    """Advisory only; bind the audit to the already verified selected ZIP bytes."""
    archive = report.get("Archive", {})
    verified = archive.get("ArchiveVerification", {})
    if not archive.get("PayloadIntegrityVerified") or not all(
        isinstance(verified.get(stage), dict) and verified[stage].get("ArchiveSha256")
        for stage in ("Stage1", "Stage2")
    ):
        return
    try:
        result = audit_stage2(paths[0], paths[1])
        if any(result.get(stage + "ArchiveSha256") != verified[stage]["ArchiveSha256"]
               for stage in ("Stage1", "Stage2")):
            result = {"Status": "INPUT_CHANGED_REVIEW_REQUIRED",
                      "Issues": [{"Kind": "PREVIEW_ARCHIVE_HASH_MISMATCH"}]}
    except (OSError, ValueError) as exc:
        result = {"Status": "AUDIT_UNAVAILABLE", "Error": str(exc), "Issues": []}
    report["ADAEProvenancePreview"] = {**result, "Approved": False,
                                      "FilesModified": False, "AdvisoryOnly": True}


def adae_preview_text(report):
    audit = report.get("ADAEProvenancePreview", {})
    status = audit.get("Status", "NOT_RUN")
    lines = ["【ADAE 正文取得與來源核對（唯讀）】"]
    labels = {
        "BYTE_HASHES_MATCH": "記錄成員雜湊及覆蓋一致",
        "MISMATCH_REVIEW_REQUIRED": "發現來源／正文差異，請複查",
        "INPUT_CHANGED_REVIEW_REQUIRED": "核對期間輸入與預覽不一致，請重新預覽",
        "UNAVAILABLE": "歷史或缺少 ADAE 紀錄，無法核對",
        "AUDIT_UNAVAILABLE": "無法完成 ADAE 核對",
        "NOT_RUN": "尚未核對",
    }
    lines.append(labels.get(status, "未知狀態，須複查"))
    if status == "BYTE_HASHES_MATCH":
        n = audit["ReportedUniqueUrls"]
        reused = audit["ReportedReusedUrls"]
        crawled = audit["ReportedCrawlerUrls"]
        skipped = audit["ReportedNotFetchedUrls"]
        lines.extend([
            f"不重複文章網址：{n}；重用 {reused}；爬蟲取得工作 {crawled}；未抓取 {skipped}",
            f"正文重用率：{reused / n:.1%}" if n else "正文重用率：無資料",
            f"爬取工作比例：{crawled / n:.1%}" if n else "爬取工作比例：無資料",
            f"輸出正文檔：{audit['OutputBodyFiles']} 篇（跨類別可有多檔）",
            "比例按報告中的唯一文章網址計算；爬蟲工作含失敗，非 HTTP 請求次數或實測節省時間。",
        ])
    if audit.get("Reason"):
        lines.append(str(audit["Reason"]))
    if audit.get("Error"):
        lines.append(str(audit["Error"]))
    lines.extend(json.dumps(issue, ensure_ascii=False) for issue in audit.get("Issues", []))
    lines.append("僅為來源紀錄與位元組核對，非原文真實性、分類品質、AI 身分或入庫核准。")
    return "\n".join(lines)


def run_preview(paths, results, settings=None):
    # No Tk calls in the worker thread; snapshot selected paths and settings.
    try:
        is_full_three = len(paths) == 3 and paths[1] is not None and paths[2] is not None
        if not is_full_three:
            stage1, stage2 = paths[0], paths[1]
            report = preview_partial_task(stage1, stage2)
            if stage2 is not None:
                attach_adae_preview(report, (stage1, stage2))
            if settings is not None:
                report["ArchiveDestination"] = {
                    "Status": "PARTIAL_PREVIEW_STAGE3_PENDING",
                    "Error": "目前為提早唯讀預覽（尚未選取第三階段 ZIP），歸檔位置完整驗證與正式入庫須選齊三階段 ZIP。",
                    "FilesModified": False,
                    "Approved": False,
                }
            results.put(("result", report))
            return
        report = preview_task(*paths)
        attach_adae_preview(report, paths)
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
    scope = report.get("PreviewScope")
    stage2 = archive.get("Stage2")
    stage3 = archive.get("Stage3")
    conflicts = delta["Conflicts"]
    suggestions = exec_svc.classify_classtable_suggestions(report)
    new_meta = suggestions["NewNodeAdditions"]
    old_sup = suggestions["OldNodeSupplements"]
    rev_rows = suggestions["RevisionRows"]
    rev_cols = suggestions["RevisionColumns"]
    pairing = report.get("TaskPairing", {})
    coverage = report.get("CleaningCoverage", {})
    coverage_label = {
        "COVERAGE_CONSISTENT": "清校紀錄與原始／輸出檔名一致",
        "COVERAGE_REVIEW_REQUIRED": "發現紀錄與檔案差異",
        "COVERAGE_UNAVAILABLE": "紀錄缺失、歧義或格式不支援",
        "STAGE3_NOT_PROVIDED": "尚未選取第三階段（略過清校覆蓋檢查）",
    }.get(coverage.get("Status"), "尚未驗證")
    pairing_label = {
        "CORROBORATED_NOT_VERIFIED": "既有紀錄互相吻合，仍須人工確認",
        "STAGE1_STAGE2_SOURCE_NAME_MATCHES_STAGE3_PENDING": "第一、二階段來源檔名吻合（第三階段待補，仍須人工確認）",
        "STAGE1_ONLY_PAIRING_NOT_APPLICABLE": "僅第一階段預覽，尚無配對對象",
        "MISMATCH_REVIEW_REQUIRED": "發現配對差異，請檢查選取檔案",
        "INSUFFICIENT_EVIDENCE": "既有紀錄不足，須人工確認",
    }.get(pairing.get("Status"), "尚未驗證")
    if scope == "STAGE1_ONLY":
        heading = "提早唯讀預覽完成（僅第 1 階段；第 2／3 階段待補，尚未入庫）"
    elif scope == "STAGE1_AND_STAGE2":
        heading = "提早唯讀預覽完成（第 1＋2 階段；第 3 階段待補，尚未入庫）"
    else:
        heading = "唯讀預覽完成（尚未入庫）"
    stage2_line = (
        f"第二階段：保留 ZIP，不解壓縮（{stage2['MemberFiles']} 個成員）"
        if isinstance(stage2, dict) else "第二階段：（未選取）"
    )
    if isinstance(stage3, dict):
        stage3_line = f"第三階段正文：{stage3['LabelledTextFiles']} 篇"
    elif isinstance(stage2, dict) and "LabelledTextFiles" in stage2:
        stage3_line = f"第三階段正文：（尚未選取；第二階段原始正文 {stage2['LabelledTextFiles']} 篇）"
    else:
        stage3_line = "第三階段正文：（尚未選取）"
    lines = [
        heading,
        f"任務配對檢查：{pairing_label}，請勿視為正式核准。",
        f"清校紀錄覆蓋檢查：{coverage_label}（不代表語意驗證）",
        f"ZIP 內容完整性：{'通過' if archive['PayloadIntegrityVerified'] else '未驗證'}",
        f"第一階段排除連結檔：{len(archive['Stage1']['ExcludeFiles'])} 個",
        stage2_line,
        stage3_line,
        f"TopicTree 新增關係：{len(delta['ProposedEdgeAdditions'])} 筆",
        f"TopicTree 新圖節點：{len(delta['NewGraphNodes'])} 個",
        f"ClassTable 新增條目（新節點）：{len(new_meta)} 筆",
        f"ClassTable 既有節點補充建議：{len(old_sup)} 筆（無衝突時正式入庫會一併補入）",
        f"ClassTable 既有條目修訂建議：{len(rev_rows)} 筆（不自動覆寫，將阻擋正式入庫）",
        f"既有相同關係：{len(delta['IdenticalExistingEdges'])} 筆",
        f"既有相同 metadata：{len(delta['IdenticalExistingMetadata'])} 筆",
        f"待處理衝突：{len(conflicts)} 項",
    ]
    if suggestions["Alerts"]:
        lines.append("\n【⚠ 重要提醒】")
        lines.extend(f"- {alert}" for alert in suggestions["Alerts"])
    lines.extend(["", "【新增關係（候選）】"])
    lines.extend(f"{row[0]}  →  {row[1]}  ({row[3]})"
                 for row in delta["ProposedEdgeAdditions"])
    lines.append("\n【新增 ClassTable（新節點）】")
    lines.extend(f"{label}  —  {value['CT']}" for label, value in new_meta)
    if old_sup:
        lines.append("\n【既有節點補充建議（來自 ClassTable_既有節點補充建議.csv，將一併補入）】")
        for label, value in old_sup[:8]:
            exp = (value.get("Explanation") or "").strip()
            exp_suffix = f"｜{exp[:48]}{'…' if len(exp) > 48 else ''}" if exp else ""
            lines.append(f"{label}  —  {value['CT']}{exp_suffix}")
        if len(old_sup) > 8:
            lines.append(f"…其餘 {len(old_sup) - 8} 筆請切換至「ClassTable 建議與修訂」分頁檢視完整明細。")
    if rev_rows:
        lines.append("\n【既有條目修訂建議（來自 ClassTable_既有條目修訂建議.csv — 阻擋自動入庫）】")
        for idx, row in enumerate(rev_rows[:5], 1):
            lines.append(exec_svc.format_revision_summary_line(idx, rev_cols, row))
        if len(rev_rows) > 5:
            lines.append(f"…其餘 {len(rev_rows) - 5} 筆完整對照請切換至「ClassTable 建議與修訂」分頁檢視。")
        else:
            lines.append("（完整欄位對照與修訂理由請見「ClassTable 建議與修訂」分頁。）")
    if isinstance(stage3, dict):
        lines.append("\n【清整正文分類】")
        lines.extend(stage3["Labels"])
    elif isinstance(stage2, dict) and stage2.get("Labels"):
        lines.append("\n【第二階段原始正文分類（尚未清整）】")
        lines.extend(stage2["Labels"])
    else:
        lines.append("\n【正文分類】")
        lines.append("（僅第一階段預覽，尚無正文分類。）")
    lines.append("\n【任務配對紀錄】")
    lines.extend(f"一致：{name}" for name in pairing.get("MatchingCrawlerRecords", []))
    lines.extend(json.dumps(item, ensure_ascii=False) for item in pairing.get("Issues", []))
    lines.extend(json.dumps(item, ensure_ascii=False) for item in pairing.get("UnavailableEvidence", []))
    lines.append("\n【清校紀錄與正文對照】")
    if "RecordRows" in coverage:
        lines.append(f"紀錄 {coverage['RecordRows']} 筆；原文 {coverage['RawArticles']} 篇；清整 {coverage['CleanedArticles']} 篇")
    lines.extend(json.dumps(item, ensure_ascii=False) for item in coverage.get("Issues", []))
    lines.append("\n" + adae_preview_text(report))
    lines.append("\n【分類衝突】")
    lines.extend(json.dumps(item, ensure_ascii=False) for item in conflicts)
    if not conflicts:
        lines.append("未發現本次結構預覽涵蓋的衝突；不代表任務已配對或資料已核准。")
    lines.append("\n正式分類表、訓練資料及原始 ZIP 均未修改。")
    return "\n".join(lines)


def _confirm_action_modal(parent, *, title, heading, details_text, checkbox_label, confirm_label, dpi_scale):
    """Display a modal dialog requiring explicit checkbox + confirm click (Cancel/X -> False)."""
    import tkinter as tk
    from tkinter import ttk

    accepted = [False]
    win = tk.Toplevel(parent)
    win.title(title)
    apply_scaled_window_bounds(win, 760, 560, 560, 420, dpi_scale)
    win.transient(parent)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(1, weight=1)

    header = ttk.Frame(win, padding=(12, 10))
    header.grid(row=0, column=0, sticky="ew")
    ttk.Label(header, text=heading, font=("Microsoft JhengHei UI", 11, "bold")).pack(anchor="w")

    body = ttk.Frame(win, padding=(12, 0, 12, 8))
    body.grid(row=1, column=0, sticky="nsew")
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)
    text = tk.Text(
        body, wrap="word", font=("Microsoft JhengHei UI", 10),
        padx=8, pady=8, spacing1=1, spacing3=2,
    )
    bar = ttk.Scrollbar(body, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=bar.set)
    text.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(text, win)
    text.insert("1.0", details_text)

    footer = ttk.Frame(win, padding=(12, 6, 12, 12))
    footer.grid(row=2, column=0, sticky="ew")
    checked = tk.BooleanVar(master=win, value=False)

    buttons = ttk.Frame(footer)
    buttons.pack(fill="x", pady=(8, 0))
    confirm_btn = ttk.Button(buttons, text=confirm_label, state="disabled")

    def on_toggle():
        confirm_btn.configure(state="normal" if checked.get() else "disabled")

    def on_confirm():
        if not checked.get():
            return
        accepted[0] = True
        win.destroy()

    def on_cancel():
        accepted[0] = False
        win.destroy()

    confirm_btn.configure(command=on_confirm)
    ttk.Checkbutton(footer, text=checkbox_label, variable=checked, command=on_toggle).pack(anchor="w")
    cancel_btn = ttk.Button(buttons, text="取消（不寫入）", command=on_cancel)
    cancel_btn.pack(side="right")
    confirm_btn.pack(side="right", padx=(0, 8))

    win.protocol("WM_DELETE_WINDOW", on_cancel)
    win.bind("<Escape>", lambda _e: on_cancel())
    win.grab_set()
    cancel_btn.focus_set()
    parent.wait_window(win)
    return accepted[0]


def _run_commit_preflight_worker(paths, settings, runtime_root, results):
    try:
        archive_root, domain, topic, task_date = settings
        plan = exec_svc.prepare_gui_commit_plan(
            *paths,
            domain=domain,
            topic=topic,
            task_date=task_date,
            runtime_root=runtime_root,
            archive_root=archive_root,
        )
        results.put(("commit_plan", plan))
    except exec_svc.GuiCommitBlockedByRevisionsError as exc:
        results.put((
            "revision_blocked",
            {
                "Report": exc.report,
                "Message": str(exc),
                "RevisionCount": exc.revision_count,
            },
        ))
    except Exception as exc:
        results.put(("error", f"正式執行前檢查失敗：{type(exc).__name__}: {exc}"))


def _run_initialize_worker(runtime_root, archive_root, results):
    try:
        res = exec_svc.initialize_baseline_runtime(
            runtime_root,
            archive_root=archive_root,
            confirmed=True,
        )
        results.put(("initialized", res))
    except Exception as exc:
        results.put(("error", f"初始化失敗：{type(exc).__name__}: {exc}"))


def _run_commit_execute_worker(plan, results):
    try:
        res = exec_svc.execute_gui_commit_plan(plan, confirmed=True)
        results.put(("committed", res))
    except Exception as exc:
        results.put(("error", f"正式執行入庫失敗：{type(exc).__name__}: {exc}"))


def _run_recovery_preflight_worker(runtime_root, archive_root, results):
    try:
        plan = exec_svc.prepare_gui_recovery_plan(
            runtime_root=runtime_root,
            archive_root=archive_root,
        )
        results.put(("recovery_plan", plan))
    except Exception as exc:
        results.put(("recovery_preflight_error", str(exc)))


def _run_recovery_execute_worker(plan, results):
    try:
        res = exec_svc.execute_gui_recovery_plan(plan, confirmed=True)
        results.put(("recovered", res))
    except Exception as exc:
        results.put(("error", f"交易復原失敗：{type(exc).__name__}: {exc}"))


def _run_snapshot_preflight_worker(export_root, runtime_root, archive_root, scan_roots, results):
    try:
        plan = exec_svc.prepare_gui_snapshot_export(
            export_root, runtime_root=runtime_root, archive_root=archive_root,
            training_scan_roots=scan_roots,
        )
        results.put(("snapshot_plan", plan))
    except Exception as exc:
        results.put(("error", f"雙表快照匯出前檢查失敗：{exc}"))


def _run_snapshot_export_worker(plan, results):
    try:
        result = exec_svc.execute_gui_snapshot_export(plan, confirmed=True)
        results.put(("snapshot_exported", result))
    except Exception as exc:
        results.put(("error", f"雙表快照匯出失敗：{exc}"))


def _run_discover_folder_worker(directory, results):
    try:
        report = discover_task_directory(directory)
        results.put(("discovered", report))
    except Exception as exc:
        results.put(("error", f"資料夾自動偵測 ZIP 失敗：{type(exc).__name__}: {exc}"))


def _select_discovered_bundle_modal(parent, report, *, dpi_scale=1.0):
    """Display discovered candidate bundles and let the user pick one explicitly (Cancel -> None)."""
    import tkinter as tk
    from tkinter import ttk

    bundles = report.get("CandidateBundles") or []
    if not bundles:
        return None
    selected = [None]
    win = tk.Toplevel(parent)
    win.title("選擇偵測到的任務 ZIP 組合（唯讀）")
    apply_scaled_window_bounds(win, 820, 560, 620, 420, dpi_scale)
    win.transient(parent)
    win.columnconfigure(0, weight=1)
    win.rowconfigure(1, weight=1)
    win.rowconfigure(2, weight=1)

    header = ttk.Frame(win, padding=(12, 10))
    header.grid(row=0, column=0, sticky="ew")
    ttk.Label(
        header,
        text="偵測到多組候選或配對差異，請明確選擇要載入的組合（尚未驗證任務身分）：",
        font=("Microsoft JhengHei UI", 11, "bold"),
    ).pack(anchor="w")

    list_frame = ttk.Frame(win, padding=(12, 0, 12, 6))
    list_frame.grid(row=1, column=0, sticky="nsew")
    list_frame.columnconfigure(0, weight=1)
    list_frame.rowconfigure(0, weight=1)
    listbox = tk.Listbox(list_frame, font=("Microsoft JhengHei UI", 10), exportselection=False)
    list_bar = ttk.Scrollbar(list_frame, orient="vertical", command=listbox.yview)
    listbox.configure(yscrollcommand=list_bar.set)
    listbox.grid(row=0, column=0, sticky="nsew")
    list_bar.grid(row=0, column=1, sticky="ns")

    scope_labels = {
        "FULL_THREE_STAGE": "完整三階段",
        "STAGE1_AND_STAGE2": "第 1＋2 階段",
        "STAGE1_ONLY": "僅第 1 階段",
    }
    for idx, bundle in enumerate(bundles, 1):
        s1_name = Path(bundle["Stage1"]).name
        s2_name = Path(bundle["Stage2"]).name if bundle.get("Stage2") else "無"
        s3_name = Path(bundle["Stage3"]).name if bundle.get("Stage3") else "無"
        warn_mark = " ⚠" if bundle.get("Warnings") or bundle.get("CorrelationLevel") == "MISMATCH_WARNING" else ""
        listbox.insert(
            "end",
            f"{idx}. [{scope_labels.get(bundle['Scope'], bundle['Scope'])}{warn_mark}] 1:{s1_name} | 2:{s2_name} | 3:{s3_name}",
        )

    detail_frame = ttk.Frame(win, padding=(12, 0, 12, 8))
    detail_frame.grid(row=2, column=0, sticky="nsew")
    detail_frame.columnconfigure(0, weight=1)
    detail_frame.rowconfigure(0, weight=1)
    detail = tk.Text(
        detail_frame, wrap="word", font=("Microsoft JhengHei UI", 10),
        padx=8, pady=8, spacing1=1, spacing3=2,
    )
    detail_bar = ttk.Scrollbar(detail_frame, orient="vertical", command=detail.yview)
    detail.configure(yscrollcommand=detail_bar.set)
    detail.grid(row=0, column=0, sticky="nsew")
    detail_bar.grid(row=0, column=1, sticky="ns")
    configure_readonly_copyable_text(detail, win)
    detail.insert("1.0", format_discovery_text(report))

    footer = ttk.Frame(win, padding=(12, 6, 12, 12))
    footer.grid(row=3, column=0, sticky="ew")
    load_btn = ttk.Button(footer, text="載入所選組合", state="disabled")

    def on_select(_event=None):
        sel = listbox.curselection()
        load_btn.configure(state="normal" if sel else "disabled")

    def on_load():
        sel = listbox.curselection()
        if not sel:
            return
        selected[0] = bundles[sel[0]]
        win.destroy()

    def on_cancel():
        selected[0] = None
        win.destroy()

    listbox.bind("<<ListboxSelect>>", on_select)
    listbox.bind("<Double-Button-1>", lambda _e: on_load())
    load_btn.configure(command=on_load)
    cancel_btn = ttk.Button(footer, text="取消", command=on_cancel)
    cancel_btn.pack(side="right")
    load_btn.pack(side="right", padx=(0, 8))

    win.protocol("WM_DELETE_WINDOW", on_cancel)
    win.bind("<Escape>", lambda _e: on_cancel())
    win.grab_set()
    cancel_btn.focus_set()
    parent.wait_window(win)
    return selected[0]


class ReviewWindow:
    def __init__(self, root):
        # Lazy Tk imports keep headless unit tests dependency-light.
        import tkinter as tk
        from tkinter import ttk
        self.root = root
        self.tk = tk
        self.dpi_scale = configure_hidpi_ui(root)
        self.busy = False
        self.write_in_progress = False
        self.last_report = None
        self._copy_tab_callbacks = {}
        self.results = Queue()
        self.paths = [tk.StringVar(master=root) for _ in STAGES]
        self.status = tk.StringVar(
            master=root,
            value="可選取第 1 階段或第 1＋2 階段提早「執行唯讀審核預覽」；選齊三階段後可「正式執行入庫…」。",
        )
        root.title("ATEI 智慧分類審核與入庫工具")
        apply_scaled_window_bounds(root, 1120, 780, 800, 560, self.dpi_scale)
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
                            f"{DEFAULT_TREE.parent}", wraplength=scaled_px(760, self.dpi_scale))
        baseline.grid(row=4, column=0, columnspan=3, sticky="w", pady=8)
        destination = ttk.LabelFrame(frame, text="歸檔位置與正式執行設定（預覽可留空；正式入庫必填）", padding=6)
        destination.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        destination.columnconfigure(1, weight=1)
        self.archive_root = tk.StringVar(master=root, value=str(DEFAULT_ARCHIVE_ROOT))
        self.runtime_root = tk.StringVar(master=root, value=str(exec_svc.default_runtime_root()))
        self.domain = tk.StringVar(master=root)
        self.topic = tk.StringVar(master=root)
        self.task_date = tk.StringVar(master=root)
        self.archive_inputs = []
        self._archive_catalog = {"Domains": [], "TopicsByDomain": {}}
        self.domain_combo = None
        self.topic_combo = None
        ttk.Label(destination, text="歸檔根目錄").grid(row=0, column=0, sticky="w")
        ttk.Entry(destination, textvariable=self.archive_root, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=4)
        self.root_button = ttk.Button(destination, text="選擇…", command=self.choose_archive_root)
        self.root_button.grid(row=0, column=2, sticky="e")
        ttk.Label(destination, text="隔離備份／暫存目錄").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(destination, textvariable=self.runtime_root, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=4, pady=(4, 0))
        self.runtime_button = ttk.Button(destination, text="選擇…", command=self.choose_runtime_root)
        self.runtime_button.grid(row=1, column=2, sticky="e", pady=(4, 0))
        fields = ttk.Frame(destination)
        fields.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        for i, (label, value) in enumerate((("領域", self.domain), ("主題", self.topic),
                                            ("任務日期 YYYYMMDD", self.task_date))):
            fields.columnconfigure(2*i+1, weight=1)
            ttk.Label(fields, text=label).grid(row=0, column=2*i, sticky="w", padx=(0, 4))
            if i == 0:
                widget = ttk.Combobox(fields, textvariable=value, width=14, state="normal")
                self.domain_combo = widget
            elif i == 1:
                widget = ttk.Combobox(fields, textvariable=value, width=14, state="normal")
                self.topic_combo = widget
            else:
                widget = ttk.Entry(fields, textvariable=value, width=12)
            widget.grid(row=0, column=2*i+1, sticky="ew", padx=(0, 8))
            self.archive_inputs.append(widget)
        dest_tools = ttk.Frame(destination)
        dest_tools.grid(row=3, column=0, columnspan=3, sticky="w", pady=(5, 0))
        self.discover_button = ttk.Button(
            dest_tools, text="從資料夾自動偵測 ZIP…", command=self.begin_discover_folder,
        )
        self.discover_button.pack(side="left")
        self.snapshot_button = ttk.Button(
            dest_tools, text="匯出已提交雙表快照…", command=self.begin_snapshot_export,
        )
        self.snapshot_button.pack(side="left", padx=(8, 0))
        self.snapshot_inspector_button = ttk.Button(
            dest_tools, text="檢驗已匯出快照…", command=self.show_snapshot_inspector,
        )
        self.snapshot_inspector_button.pack(side="left", padx=(8, 0))
        self.merge_preview_button = ttk.Button(
            dest_tools, text="多任務合併預覽…", command=self.show_multi_task_merge,
        )
        self.merge_preview_button.pack(side="left", padx=(8, 0))
        self.backup_inspector_button = ttk.Button(
            dest_tools, text="備份盤點與版本比對…", command=self.show_backup_inspector,
        )
        self.backup_inspector_button.pack(side="left", padx=(8, 0))
        dest_tools_row2 = ttk.Frame(destination)
        dest_tools_row2.grid(row=4, column=0, columnspan=3, sticky="w", pady=(5, 0))
        self.baseline_explorer_button = ttk.Button(
            dest_tools_row2, text="瀏覽現行基準分類表…", command=self.show_baseline_explorer,
        )
        self.baseline_explorer_button.pack(side="left")
        self.archive_auditor_button = ttk.Button(
            dest_tools_row2, text="歸檔語料健檢…", command=self.show_archive_auditor,
        )
        self.archive_auditor_button.pack(side="left", padx=(8, 0))
        actions = ttk.Frame(frame)
        actions.grid(row=6, column=0, columnspan=3, sticky="ew")
        self.start = ttk.Button(actions, text="執行唯讀審核預覽", command=self.begin)
        self.start.pack(side="left")
        self.commit_button = ttk.Button(actions, text="正式執行入庫…", command=self.begin_commit)
        self.commit_button.pack(side="left", padx=(8, 0))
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
        self.diag_button = ttk.Button(
            actions, text="交易診斷／復原", command=self.show_diagnostics,
        )
        self.diag_button.pack(side="left", padx=(0, 8))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=scaled_px(130, self.dpi_scale))
        self.progress.pack(side="left", padx=4)
        ttk.Label(frame, textvariable=self.status, wraplength=scaled_px(820, self.dpi_scale)).grid(
            row=7, column=0, columnspan=3, sticky="w", pady=8)
        notebook = ttk.Notebook(frame)
        notebook.grid(row=8, column=0, columnspan=3, sticky="nsew")
        self.notebook = notebook
        self.summary_pane, self.summary = self.make_text(
            notebook, "審核摘要", wrap="word", return_pane=True,
        )
        self.suggestions_pane, self.suggestions = self.make_text(
            notebook, "ClassTable 建議與修訂", wrap="word", return_pane=True,
        )
        self.details = self.make_text(notebook, "完整差異與驗證紀錄", wrap="word", monospace=True)
        self.destination = self.make_text(notebook, "歸檔位置預覽", wrap="word")
        ttk.Label(
            frame,
            text="「執行唯讀審核預覽」支援第 1、第 1＋2 或完整三階段（不修改任何檔案）；「正式執行入庫…」須選齊三階段並通過衝突檢查、備份與人工勾選確認。",
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._refresh_archive_catalog()
        self.archive_root.trace_add("write", lambda *_: self._refresh_archive_catalog())
        self.domain.trace_add("write", lambda *_: self._refresh_topic_values())
        for var in (self.archive_root, self.runtime_root, self.domain, self.topic, self.task_date):
            var.trace_add("write", lambda *_: self.invalidate())
        root.protocol("WM_DELETE_WINDOW", self.close)

    def make_text(self, notebook, title, wrap, *, monospace=False, return_pane=False):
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
        if return_pane:
            return pane, widget
        return widget

    @staticmethod
    def set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def _select_summary_tab(self):
        pane = getattr(self, "summary_pane", None)
        if pane is not None:
            self.notebook.select(pane)

    def _populate_report(self, report):
        self.last_report = report
        self.set_text(self.summary, summary_text(report))
        self.set_text(self.suggestions, exec_svc.format_classtable_suggestions_text(report))
        self.notebook.tab(self.suggestions_pane, text=exec_svc.suggestions_tab_title(report))
        self.set_text(self.details, json.dumps(report, ensure_ascii=False, indent=2))
        self.set_text(self.destination, archive_destination_text(report))

    def invalidate(self):
        self.last_report = None
        self.topology_button.configure(state="disabled")
        self.set_text(self.summary, "")
        self.set_text(self.suggestions, "")
        self.notebook.tab(self.suggestions_pane, text=exec_svc.suggestions_tab_title(None))
        self.set_text(self.details, "")
        self.set_text(self.destination, "")
        self._select_summary_tab()
        self.status.set("已清除先前結果；可執行「唯讀審核預覽」或「正式執行入庫…」。")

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

    def choose_runtime_root(self):
        from tkinter import filedialog
        if self.busy:
            return
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="選擇隔離備份／暫存目錄（須與歸檔同磁碟區，且位於專案與歸檔目錄外）",
            mustexist=False,
        )
        if chosen:
            self.runtime_root.set(chosen)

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

    def show_multi_task_merge(self):
        if self.busy:
            return
        initial_paths = None
        stage1_val = self.paths[0].get().strip()
        if stage1_val:
            try:
                p = Path(stage1_val).resolve(strict=True)
                if p.is_file() and p.suffix.lower() == ".zip":
                    initial_paths = [str(p)]
            except OSError:
                initial_paths = None
        open_multi_task_merge_window(self.root, initial_paths=initial_paths)

    def show_backup_inspector(self):
        if self.busy:
            return
        initial_backup_root = None
        runtime_var = getattr(self, "runtime_root", None)
        if runtime_var is not None and runtime_var.get().strip():
            candidate = exec_svc.runtime_subdirectories(runtime_var.get().strip())["BackupRoot"]
            if candidate.is_dir():
                initial_backup_root = str(candidate)
        open_backup_inspector_window(
            self.root,
            archive_root=self.archive_root.get(),
            initial_backup_root=initial_backup_root,
        )

    def show_snapshot_inspector(self):
        if self.busy:
            return
        open_snapshot_inspector_window(self.root)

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
        kwargs = {"archive_root": self.archive_root.get()}
        runtime_var = getattr(self, "runtime_root", None)
        if runtime_var is not None and runtime_var.get():
            ledger_candidate = exec_svc.runtime_subdirectories(runtime_var.get())["KpiLedgerPath"]
            if ledger_candidate.is_file():
                kwargs["ledger_path"] = ledger_candidate
        open_kpi_window(self.root, **kwargs)

    def show_diagnostics(self):
        if self.busy:
            return
        from tkinter import messagebox
        try:
            report = exec_svc.diagnose_for_gui(archive_root=self.archive_root.get())
            text = exec_svc.format_diagnostics_text(report)
        except Exception as exc:
            messagebox.showerror("交易診斷失敗", f"無法執行唯讀診斷：{exc}", parent=self.root)
            return
        self.set_text(self.summary, text)
        self.set_text(self.details, json.dumps(report, ensure_ascii=False, indent=2))
        self._select_summary_tab()
        self.status.set(f"唯讀交易健康診斷完成：{report['OverallStatus']}（未建立鎖檔或修改任何資料）。")
        if report["OverallStatus"] == "RECOVERY_REQUIRED":
            self._prompt_guided_recovery()

    def show_baseline_explorer(self):
        if self.busy:
            return
        open_baseline_explorer_window(self.root)

    def show_archive_auditor(self):
        if self.busy:
            return
        open_archive_auditor_window(self.root, archive_root=self.archive_root.get())

    def set_busy(self, busy, *, writing=False):
        self.busy = busy
        self.write_in_progress = bool(busy and writing)
        for button in [
            *self.select_buttons, self.start, self.commit_button, self.clear,
            self.root_button, self.runtime_button, self.copy_tab_button,
            self.kpi_button, self.diag_button, self.discover_button,
            self.snapshot_button, self.snapshot_inspector_button,
            self.merge_preview_button, self.backup_inspector_button,
            self.baseline_explorer_button, self.archive_auditor_button,
            *self.archive_inputs,
        ]:
            button.configure(state="disabled" if busy else "normal")
        self.topology_button.configure(
            state="normal" if (not busy and self.last_report is not None) else "disabled"
        )
        if busy:
            self.progress.start(15)
        else:
            self.progress.stop()

    def _refresh_archive_catalog(self):
        root_val = self.archive_root.get().strip() if getattr(self, "archive_root", None) else ""
        if not root_val:
            catalog = {"Domains": [], "TopicsByDomain": {}}
        else:
            catalog = list_archive_domains_and_topics(root_val)
        self._archive_catalog = catalog
        domain_combo = getattr(self, "domain_combo", None)
        if domain_combo is not None:
            domain_combo.configure(values=tuple(catalog.get("Domains", [])))
        self._refresh_topic_values()

    def _refresh_topic_values(self):
        topic_combo = getattr(self, "topic_combo", None)
        if topic_combo is None:
            return
        domain_val = self.domain.get().strip() if getattr(self, "domain", None) else ""
        topics = getattr(self, "_archive_catalog", {}).get("TopicsByDomain", {}).get(domain_val, [])
        topic_combo.configure(values=tuple(topics))

    def begin_discover_folder(self):
        if self.busy:
            return
        from tkinter import filedialog
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="選擇包含三階段成果 ZIP 的資料夾（唯讀自動偵測）",
            mustexist=True,
        )
        if not chosen:
            return
        self.status.set("正在唯讀掃描資料夾並比對三階段 ZIP 關聯…")
        self.set_busy(True, writing=False)
        threading.Thread(
            target=_run_discover_folder_worker,
            args=(chosen, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def _apply_discovered_bundle(self, bundle, *, source_status):
        self.paths[0].set(bundle.get("Stage1") or "")
        self.paths[1].set(bundle.get("Stage2") or "")
        self.paths[2].set(bundle.get("Stage3") or "")
        self.invalidate()
        scope_text = {
            "FULL_THREE_STAGE": "完整三階段",
            "STAGE1_AND_STAGE2": "第 1＋2 階段（第 3 階段待補）",
            "STAGE1_ONLY": "僅第 1 階段（第 2／3 階段待補）",
        }.get(bundle.get("Scope"), "候選組合")
        warn_suffix = " ⚠ 含配對差異警告，請務必核對。" if bundle.get("CorrelationLevel") == "MISMATCH_WARNING" else ""
        self.status.set(
            f"已自動填入{scope_text} ZIP（{source_status}；尚未驗證任務身分，請點選「執行唯讀審核預覽」）。{warn_suffix}"
        )

    def _handle_discovery_result(self, report):
        text = format_discovery_text(report)
        details_json = json.dumps(report, ensure_ascii=False, indent=2)
        recommended = report.get("RecommendedBundle")
        candidates = report.get("CandidateBundles") or []
        if recommended is not None:
            self._apply_discovered_bundle(recommended, source_status=report.get("Status", "UNIQUE"))
            self.set_text(self.summary, text)
            self.set_text(self.details, details_json)
            self._select_summary_tab()
            return
        if candidates:
            picked = _select_discovered_bundle_modal(self.root, report, dpi_scale=self.dpi_scale)
            if picked is not None:
                self._apply_discovered_bundle(picked, source_status="已人工選擇")
                self.set_text(self.summary, text)
                self.set_text(self.details, details_json)
                self._select_summary_tab()
            else:
                self.set_text(self.summary, text)
                self.set_text(self.details, details_json)
                self._select_summary_tab()
                self.status.set("已取消自動填入；未變更目前選取。")
            return
        self.set_text(self.summary, text)
        self.set_text(self.details, details_json)
        self._select_summary_tab()
        self.status.set(f"資料夾自動偵測完成：{report.get('Status', 'UNKNOWN')}（未變更目前選取）。")

    def begin_snapshot_export(self):
        if self.busy:
            return
        from tkinter import filedialog, simpledialog
        chosen = filedialog.askdirectory(
            parent=self.root, title="選擇既有隔離快照匯出目錄（須在專案與訓練掃描範圍外）",
            mustexist=True,
        )
        if not chosen:
            return
        extra = simpledialog.askstring(
            "額外訓練掃描根目錄",
            "歸檔根目錄已自動列入保護。請輸入所有其他訓練掃描根目錄（絕對路徑，以 | 分隔）；"
            "確定沒有其他根目錄才留空。取消不匯出。",
            parent=self.root,
        )
        if extra is None:
            return
        scan_roots = tuple(part.strip() for part in extra.split("|") if part.strip())
        if any(not Path(part).is_absolute() for part in scan_roots):
            self.status.set("額外訓練掃描根目錄必須是絕對路徑。")
            return
        self.status.set("正在確認已提交雙表版本與隔離匯出位置…")
        self.set_busy(True, writing=False)
        threading.Thread(
            target=_run_snapshot_preflight_worker,
            args=(chosen, self.runtime_root.get(), self.archive_root.get(), scan_roots, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def _handle_snapshot_plan(self, plan):
        roots = "\n".join(str(p) for p in plan["TrainingScanRoots"])
        details = (
            f"已提交雙表 VersionId：{plan['VersionId']}\n"
            f"匯出根目錄：{plan['ExportRoot']}\n"
            f"受保護訓練掃描根目錄：\n{roots}\n\n"
            "只匯出不可變雙表與 manifest，不修改基準 CSV、不入庫、不覆寫快照。"
            "若版本已變更，須重新確認。"
        )
        if not _confirm_action_modal(
            self.root, title="確認雙表快照匯出", heading="匯出已提交版本",
            details_text=details, checkbox_label="我已列出全部訓練掃描根目錄並確認匯出位置",
            confirm_label="確認匯出", dpi_scale=self.dpi_scale,
        ):
            self.status.set("已取消雙表快照匯出（未寫入）。")
            return
        self.status.set("正在匯出已提交雙表快照…")
        self.set_busy(True, writing=True)
        threading.Thread(
            target=_run_snapshot_export_worker, args=(plan, self.results), daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def begin(self):
        if self.busy:
            return
        self.invalidate()
        try:
            paths = selected_preview_paths([value.get() for value in self.paths])
            settings = archive_settings(self.archive_root.get(), self.domain.get(),
                                        self.topic.get(), self.task_date.get())
        except (OSError, ValueError) as exc:
            self.status.set(f"輸入有誤：{exc}")
            return
        if paths[1] is None:
            self.status.set("正在進行第 1 階段提早唯讀預覽（驗證 ZIP 與雙表差異），尚未修改任何資料。")
        elif paths[2] is None:
            self.status.set("正在進行第 1＋2 階段提早唯讀預覽（驗證 ZIP、雙表差異與來源核對），尚未修改任何資料。")
        else:
            self.status.set("正在驗證三階段 ZIP 及分類差異，尚未修改任何資料。")
        self.set_busy(True, writing=False)
        threading.Thread(target=run_preview, args=(paths, self.results, settings), daemon=True).start()
        self.root.after(80, self.poll)

    def begin_commit(self):
        if self.busy:
            return
        try:
            paths = selected_paths([value.get() for value in self.paths])
            settings = archive_settings(self.archive_root.get(), self.domain.get(),
                                        self.topic.get(), self.task_date.get())
            if settings is None:
                raise ValueError("正式執行入庫必須填寫「領域」、「主題」與「任務日期 YYYYMMDD」。")
            runtime_root = self.runtime_root.get().strip()
            if not runtime_root:
                raise ValueError("正式執行入庫必須指定隔離備份／暫存目錄。")
        except (OSError, ValueError) as exc:
            self.status.set(f"正式執行輸入檢查未通過：{exc}")
            return
        self.status.set("正在執行正式入庫前唯讀檢查與差異驗證（尚未寫入任何檔案）…")
        self.set_busy(True, writing=False)
        threading.Thread(
            target=_run_commit_preflight_worker,
            args=(paths, settings, runtime_root, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def _prompt_guided_recovery(self):
        runtime_root = self.runtime_root.get().strip()
        archive_root = self.archive_root.get()
        self.status.set("正在於背景檢查中斷交易與復原預覽（尚未修改任何資料）…")
        self.set_busy(True, writing=False)
        threading.Thread(
            target=_run_recovery_preflight_worker,
            args=(runtime_root, archive_root, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def _handle_recovery_plan(self, rec_plan):
        ok = _confirm_action_modal(
            self.root,
            title="ATEI 中斷交易復原 — 人工確認",
            heading="偵測到先前未完成的交易，請檢閱復原計畫後再確認執行：",
            details_text=rec_plan["ConfirmationText"],
            checkbox_label="我已核對雙表與歸檔現況，確認執行上述復原動作",
            confirm_label="確認執行復原",
            dpi_scale=self.dpi_scale,
        )
        if not ok:
            self.status.set("已取消復原；先前未完成交易仍保留原狀。")
            return
        self.status.set("正在執行受保護交易復原…")
        self.set_busy(True, writing=True)
        threading.Thread(
            target=_run_recovery_execute_worker,
            args=(rec_plan, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def _handle_commit_plan(self, plan):
        from tkinter import messagebox
        status = plan.get("Status")
        if status == "INITIALIZATION_REQUIRED":
            rt = plan["RuntimePaths"]
            init_text = (
                "目前基準表目錄尚未建立 ATEI 交易日誌與初始備份。\n"
                "首次使用「正式執行入庫」前，系統須先執行一次性安全初始化：\n\n"
                f"1. 基準表目錄：{plan['BaselineDirectory']}（本次初始化完全不修改兩張 CSV 內容）\n"
                f"2. 建立隔離備份目錄並備份目前原始雙表：{rt['BackupRoot']}\n"
                f"3. 建立同磁碟區隔離暫存目錄：{rt['StagingRoot']}\n"
                f"4. 建立隔離 KPI 持久化帳本目錄：{rt['KpiLedgerDir']}\n"
                "5. 建立交易日誌 (.atei-pair-state.json) 與備份保留帳本（預設保留 10 個完整版本）\n\n"
                "初始化完成後，請再點一次「正式執行入庫…」即可進入實際差異確認視窗。"
            )
            ok = _confirm_action_modal(
                self.root,
                title="首次初始化基準表交易備份 — 人工確認",
                heading="首次啟用正式寫入前，須先備份原始雙表並初始化交易日誌（不改寫 CSV）：",
                details_text=init_text,
                checkbox_label="我確認建立上述隔離目錄、備份原始雙表並初始化交易日誌",
                confirm_label="確認執行初始化",
                dpi_scale=self.dpi_scale,
            )
            if not ok:
                self.status.set("已取消初始化；未建立任何目錄或檔案。")
                return
            self.status.set("正在建立隔離目錄並備份原始基準雙表（不改寫 CSV）…")
            self.set_busy(True, writing=True)
            threading.Thread(
                target=_run_initialize_worker,
                args=(rt["RuntimeRoot"], plan["ArchiveRoot"], self.results),
                daemon=True,
            ).start()
            self.root.after(80, self.poll)
            return

        if status == "RECOVERY_REQUIRED":
            self.set_text(self.summary, exec_svc.format_diagnostics_text(plan["Diagnostics"]))
            self.set_text(self.details, json.dumps(plan["Diagnostics"], ensure_ascii=False, indent=2))
            self.status.set("偵測到先前中斷的交易；新任務已阻擋，須先完成復原。")
            self._prompt_guided_recovery()
            return

        if status != "READY_FOR_CONFIRMATION":
            messagebox.showerror("正式執行檢查失敗", f"未預期的預覽狀態：{status}", parent=self.root)
            return

        # Populate the read-only tabs with the exact preview being confirmed.
        report = plan["TaskReviewReport"]
        self._populate_report(report)
        self.topology_button.configure(state="normal")

        ok = _confirm_action_modal(
            self.root,
            title="正式執行入庫 — 最後人工確認",
            heading="請仔細核對以下雙表異動、自動備份位置與三階段歸檔目標：",
            details_text=plan["ConfirmationText"],
            checkbox_label="我已核對上述雙表差異、備份位置與歸檔路徑，確認正式寫入",
            confirm_label="確認正式執行入庫",
            dpi_scale=self.dpi_scale,
        )
        if not ok:
            self.status.set("已取消正式執行入庫；未修改正式基準表與歸檔目錄。")
            return

        self.status.set("正在原子化備份、寫入雙表並發布三階段歸檔，請勿關閉視窗…")
        self.set_busy(True, writing=True)
        threading.Thread(
            target=_run_commit_execute_worker,
            args=(plan, self.results),
            daemon=True,
        ).start()
        self.root.after(80, self.poll)

    def poll(self):
        try:
            kind, value = self.results.get_nowait()
        except Empty:
            self.root.after(80, self.poll)
            return
        followup = None
        try:
            if kind == "result":
                self._populate_report(value)
                sugg = exec_svc.classify_classtable_suggestions(value)
                rev_n = len(sugg["RevisionRows"])
                old_n = len(sugg["OldNodeSupplements"])
                scope = value.get("PreviewScope")
                prefix = {
                    "STAGE1_ONLY": "第 1 階段提早唯讀預覽完成（尚未入庫）",
                    "STAGE1_AND_STAGE2": "第 1＋2 階段提早唯讀預覽完成（尚未入庫）",
                }.get(scope, "唯讀預覽完成")
                adae_status = (value.get("ADAEProvenancePreview") or {}).get("Status")
                if rev_n:
                    hv = "（⚠ 異常大量）" if sugg["HighVolumeRevisions"] else ""
                    self.status.set(
                        f"{prefix}；⚠ 偵測到 {rev_n} 筆「ClassTable_既有條目修訂建議」{hv}，"
                        "將阻擋正式入庫，請先切換至「ClassTable 建議與修訂」分頁檢視。"
                    )
                elif value.get("ArchiveDestination", {}).get("Status") == "DESTINATION_REVIEW_REQUIRED":
                    self.status.set("唯讀審核完成；歸檔位置需檢查，沒有正式入庫。")
                elif adae_status in ("MISMATCH_REVIEW_REQUIRED", "INPUT_CHANGED_REVIEW_REQUIRED"):
                    self.status.set(f"{prefix}；⚠ ADAE 來源／正文核對發現差異，請檢視摘要。")
                elif value.get("TaskPairing", {}).get("Issues"):
                    self.status.set(f"{prefix}；⚠ 任務配對發現差異，請檢查選取檔案。")
                elif old_n:
                    hv = "（⚠ 異常大量）" if sugg["HighVolumeOldNodeSupplements"] else ""
                    self.status.set(
                        f"{prefix}；偵測到 {old_n} 筆「ClassTable_既有節點補充建議」{hv}"
                        "（正式入庫會一併補入），尚未正式入庫。"
                    )
                elif scope == "STAGE1_ONLY":
                    self.status.set(f"{prefix}；可先檢視分類拓撲與 ClassTable 建議，待第 2／3 階段備妥後再執行正式入庫。")
                elif scope == "STAGE1_AND_STAGE2":
                    adae_note = "ADAE 雜湊核對一致；" if adae_status == "BYTE_HASHES_MATCH" else ""
                    self.status.set(f"{prefix}；{adae_note}待第 3 階段備妥後再執行正式入庫。")
                else:
                    self.status.set("唯讀預覽完成；任務配對尚未驗證，沒有正式入庫。")
            elif kind == "discovered":
                followup = ("discovered", value)
            elif kind == "snapshot_plan":
                followup = ("snapshot_plan", value)
            elif kind == "snapshot_exported":
                self.set_text(
                    self.summary,
                    "已匯出並驗證雙表快照（未修改原基準表）：\n"
                    f"SnapshotDirectory：{value['SnapshotDirectory']}\n"
                    f"SnapshotId：{value['SnapshotId']}\n"
                    f"VersionId：{value['Snapshot']['VersionId']}\n\n"
                    "請保留上述三項供主系統 Smart Merge 使用。",
                )
                self.set_text(self.details, json.dumps(value, ensure_ascii=False, indent=2))
                self._select_summary_tab()
                self.status.set("雙表快照匯出完成；主系統尚未載入。")
            elif kind == "revision_blocked":
                self._populate_report(value["Report"])
                self.notebook.select(self.suggestions_pane)
                rev_n = value["RevisionCount"]
                self.status.set(
                    f"已阻擋正式入庫（未修改任何檔案）：偵測到 {rev_n} 筆「ClassTable_既有條目修訂建議」，"
                    "請檢視「ClassTable 建議與修訂」分頁並人工處理完再重跑。"
                )
                followup = ("revision_blocked", value)
            elif kind == "commit_plan":
                followup = ("commit_plan", value)
            elif kind == "recovery_plan":
                followup = ("recovery_plan", value)
            elif kind == "recovery_preflight_error":
                followup = ("recovery_preflight_error", value)
            elif kind == "initialized":
                self.set_text(
                    self.summary,
                    "基準表交易日誌與初始備份初始化完成（原雙表 CSV 零修改）！\n"
                    f"初始版本 (InitialVersionId)：{value['InitialVersionId']}\n"
                    f"備份目錄：{value['BackupRoot']}\n"
                    f"暫存目錄：{value['StagingRoot']}\n"
                    f"KPI 帳本目錄：{value['KpiLedgerDir']}\n\n"
                    "現在可再次點擊「正式執行入庫…」進行實際任務差異確認與入庫。",
                )
                self.set_text(self.details, json.dumps(value, ensure_ascii=False, indent=2))
                self._select_summary_tab()
                self.status.set("基準表交易初始化完成（原雙表未修改）；請再點一次「正式執行入庫…」。")
            elif kind == "committed":
                report = value["TaskReviewReport"]
                self.last_report = report
                self.set_text(self.summary, value["SummaryText"])
                self.set_text(self.suggestions, exec_svc.format_classtable_suggestions_text(report))
                self.notebook.tab(self.suggestions_pane, text=exec_svc.suggestions_tab_title(report))
                self.set_text(self.details, json.dumps(value["CommitResult"], ensure_ascii=False, indent=2))
                self.set_text(
                    self.destination,
                    f"已完成三階段歸檔發布：\n{value['CommitResult']['ArchivePublication']['TaskDirectory']}\n\n"
                    f"KPI 帳本同步：{value['KpiLedgerSync'].get('Status', 'N/A')}",
                )
                self._select_summary_tab()
                self.status.set("正式執行入庫完成！雙表已備份並更新，三階段歸檔已原子發布。")
            elif kind == "recovered":
                self.set_text(
                    self.summary,
                    "中斷交易復原完成！\n" + json.dumps(value["RecoveryResult"], ensure_ascii=False, indent=2),
                )
                self.set_text(self.details, json.dumps(value, ensure_ascii=False, indent=2))
                self._select_summary_tab()
                self.status.set("中斷交易復原完成；基準表與歸檔狀態已一致。")
            else:
                self.last_report = None
                self.status.set("操作未完成或檢查未通過，請檢視摘要訊息。")
                self.set_text(self.summary, value)
                self.set_text(self.suggestions, "")
                self.notebook.tab(self.suggestions_pane, text=exec_svc.suggestions_tab_title(None))
                self._select_summary_tab()
        finally:
            self.set_busy(False)
        if followup is not None:
            if followup[0] == "discovered":
                self._handle_discovery_result(followup[1])
            elif followup[0] == "snapshot_plan":
                self._handle_snapshot_plan(followup[1])
            elif followup[0] == "commit_plan":
                self._handle_commit_plan(followup[1])
            elif followup[0] == "revision_blocked":
                from tkinter import messagebox
                messagebox.showwarning(
                    "正式入庫已阻擋 — 偵測到既有條目修訂建議",
                    followup[1]["Message"],
                    parent=self.root,
                )
            elif followup[0] == "recovery_plan":
                self._handle_recovery_plan(followup[1])
            elif followup[0] == "recovery_preflight_error":
                from tkinter import messagebox
                self.status.set("無法自動建立復原預覽，請先檢視交易診斷資訊。")
                messagebox.showwarning(
                    "需要人工檢視復原狀態",
                    f"偵測到未完成交易，但無法自動建立復原預覽：\n{followup[1]}",
                    parent=self.root,
                )

    def close(self):
        from tkinter import messagebox
        if self.write_in_progress:
            messagebox.showwarning(
                "正式交易進行中",
                "正式備份、雙表寫入、快照匯出或復原交易正在執行中，請待操作完成再關閉視窗。",
                parent=self.root,
            )
            return
        if self.busy:
            # Read-only worker performs only reads; closing must never be mistaken for success.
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
