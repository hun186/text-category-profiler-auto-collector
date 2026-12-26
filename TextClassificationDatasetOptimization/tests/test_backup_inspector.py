import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from queue import Queue
import sys
import tempfile
import types
import unittest
from unittest import mock

from taxonomy_review import backup_inspector as bi
from taxonomy_review import paired_backup_retention as retention
from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import pair_writer_lock

NOTE = "AI新增｜日期=2026-12-26｜來源=類別結構分析｜理由=測試備份｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class BackupInspectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive = [
            self.root / name for name in ("live", "backup", "scan", "archive")
        ]
        for path in (self.live, self.backup, self.scan, self.archive):
            path.mkdir()
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "20200101", "contains", "old")]),
            csv_bytes(HEADERS, [("Root", "根", "原說明", "old")]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def _init_committed_history(self):
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            pair_state = journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )
            ret_state = retention.initialize_retention_policy(
                lease, expected_pair_state_id=pair_state["StateId"], retain=2,
            )
        versions = [self.base.version_id]
        for idx in (1, 2, 3):
            parent = f"N{idx - 1}"
            child = f"N{idx}"
            candidates = {
                INPUT_NAMES["edges"]: csv_bytes(
                    TREE_HEADERS, [(parent, child, "20261226", "contains", "AI新增")],
                ),
                INPUT_NAMES["new_metadata"]: csv_bytes(
                    HEADERS, [(child, f"類{idx}", f"說明{idx}", NOTE)],
                ),
            }
            with pair_writer_lock(self.live) as lease:
                cur_pair = store.load_pair_version(
                    self.backup, pair_state["State"]["CommittedVersionId"],
                )
                review = delta.build_delta_plan_from_pair_bytes(
                    candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=[child],
                )
                preview = pair_commit.preview_pair_commit(
                    lease, pair_state["StateId"], candidates, review,
                    expected_task_preview_id=f"{idx:064x}", cleaned_labels=[child],
                    pair_only_no_publication=True,
                )
                consent = {
                    "CommitPreviewId": preview["CommitPreviewId"],
                    "StateId": preview["StateId"],
                    "BaseVersionId": preview["BaseVersionId"],
                    "CandidateVersionId": preview["CandidateVersionId"],
                    "MaterializationId": preview["MaterializationId"],
                    "TaskPreviewId": preview["TaskPreviewId"],
                    "Decision": pair_commit.CONFIRM_DECISION,
                }
                res = pair_commit.commit_candidate_pair(
                    lease, pair_state["StateId"], candidates, review,
                    expected_task_preview_id=f"{idx:064x}",
                    training_scan_roots=[self.scan], archive_root=self.archive,
                    cleaned_labels=[child], pair_only_no_publication=True,
                    human_confirmation=consent,
                )
                pair_state = res["State"]
                ret_state = retention.record_committed_version(
                    lease,
                    expected_pair_state_id=pair_state["StateId"],
                    expected_retention_state_id=ret_state["RetentionStateId"],
                )
                versions.append(res["CommittedVersionId"])
        # Pin Gen 0 so Gen 1 is prune-eligible under retain=2.
        with pair_writer_lock(self.live) as lease:
            retention.pin_backup_version(
                lease,
                expected_retention_state_id=ret_state["RetentionStateId"],
                version_id=versions[0],
            )
        return versions

    def test_baseline_linked_uninitialized_creates_zero_files(self):
        before = sorted(p.name for p in self.live.iterdir())
        bundle = bi.inspect_backups_readonly(
            baseline_dir=self.live,
            archive_root=self.archive,
            training_scan_roots=[self.scan],
        )
        after = sorted(p.name for p in self.live.iterdir())
        self.assertEqual(before, after)
        self.assertEqual(bundle["InspectionScope"], "BASELINE_LINKED")
        self.assertEqual(bundle["OverallStatus"], "UNINITIALIZED_READ_ONLY_BASELINE")
        self.assertIsNone(bundle["BackupRoot"])
        self.assertEqual(bundle["LivePair"]["VersionId"], self.base.version_id)
        self.assertFalse(bundle["PruningAllowed"])
        self.assertFalse(bundle["FilesDeleted"])
        self.assertFalse(bundle["FilesModified"])
        self.assertFalse(bundle["Approved"])
        summary = bi.format_backup_summary_text(bundle)
        self.assertIn("UNINITIALIZED_READ_ONLY_BASELINE", summary)
        self.assertIn("尚未初始化", summary)

    def test_baseline_linked_initialized_roles_and_zero_writes(self):
        versions = self._init_committed_history()
        untracked = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "Foreign", "", "contains", "")]),
            csv_bytes(HEADERS, [("Root", "外", "", "")]),
        )
        store.save_pair_version(
            untracked, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        (self.backup / "operator.txt").write_text("note", encoding="utf-8")

        live_before = {p.name: p.read_bytes() for p in self.live.iterdir()}
        backup_before = {p.name: p.read_bytes() for p in self.backup.iterdir()}

        bundle = bi.inspect_backups_readonly(
            baseline_dir=self.live,
            archive_root=self.archive,
            training_scan_roots=[self.scan],
        )
        self.assertEqual(live_before, {p.name: p.read_bytes() for p in self.live.iterdir()})
        self.assertEqual(backup_before, {p.name: p.read_bytes() for p in self.backup.iterdir()})
        self.assertEqual(bundle["OverallStatus"], "HEALTHY_PRUNE_ADVISORY")
        self.assertEqual(bundle["BackupRoot"], str(self.backup.resolve()))
        # Owner marker must be filtered out when owner is verified
        self.assertEqual(bundle["UnrecognizedEntries"], ["operator.txt"])
        by_id = {item["VersionId"]: item for item in bundle["Versions"]}
        self.assertTrue(by_id[versions[3]]["IsCurrentCommitted"])
        self.assertTrue(by_id[versions[3]]["MatchesLiveBaseline"])
        self.assertIn("目前提交世代", by_id[versions[3]]["RoleLabel"])
        self.assertTrue(by_id[versions[0]]["IsPinned"])
        self.assertIn("已釘選", by_id[versions[0]]["RoleLabel"])
        self.assertTrue(by_id[versions[1]]["IsPruneCandidate"])
        self.assertIn("可評估裁剪", by_id[versions[1]]["RoleLabel"])
        self.assertTrue(by_id[untracked.version_id]["IsUntracked"])
        self.assertIn("未列管歷史", by_id[untracked.version_id]["RoleLabel"])

        summary = bi.format_backup_summary_text(bundle)
        details = bi.format_backup_inventory_text(bundle)
        self.assertIn("候選 1 版", summary)
        self.assertIn("已釘選 1 版", summary)
        self.assertIn("operator.txt", details)
        self.assertIn(versions[3][:16], details)

    def test_standalone_backup_root_with_corrupt_and_unrecognized(self):
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        bad_vid = "a" * 64
        (self.backup / f"pair-{bad_vid}.zip").write_bytes(b"corrupt")
        (self.backup / "misc.log").write_text("hi", encoding="utf-8")

        bundle = bi.inspect_backups_readonly(
            baseline_dir=self.live,
            backup_root=self.backup,
        )
        self.assertEqual(bundle["InspectionScope"], "STANDALONE_BACKUP_ROOT")
        self.assertEqual(bundle["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(len(bundle["Versions"]), 1)
        self.assertTrue(bundle["Versions"][0]["MatchesLiveBaseline"])
        self.assertEqual(bundle["UnrecognizedEntries"], ["misc.log"])
        self.assertEqual(bundle["Inventory"]["Issues"][0]["Kind"], "BACKUP_VERIFICATION_FAILED")
        details = bi.format_backup_inventory_text(bundle)
        self.assertIn("備份完整性驗證失敗", details)
        self.assertIn("misc.log", details)

        with self.assertRaises(bi.BackupInspectorError):
            bi.inspect_backups_readonly(baseline_dir=self.live, retain=True)
        with self.assertRaises(bi.BackupInspectorError):
            bi.inspect_backups_readonly(baseline_dir=self.live, retain=0)

    def test_compare_backup_versions_live_pair_truncation_and_errors(self):
        v1 = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [
                ("Root", "N0", "20200101", "contains", "old"),
                ("N0", "OldChild", "20200102", "contains", "old"),
            ]),
            csv_bytes(HEADERS, [
                ("Root", "根", "原說明", "old"),
                ("OldChild", "舊子", "待移除", "old"),
            ]),
        )
        v2 = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [
                ("Root", "N0", "20200101", "contains", "old"),
                ("N0", "NewChild", "20261226", "contains", "AI新增"),
            ]),
            csv_bytes(HEADERS, [
                ("Root", "根", "新說明", "updated"),
                ("NewChild", "新子", "說明", NOTE),
            ]),
        )
        for p in (self.base, v1, v2):
            store.save_pair_version(
                p, backup_root=self.backup,
                training_scan_roots=[self.scan], archive_root=self.archive,
            )

        diff_same = bi.compare_backup_versions(
            self.backup, self.base.version_id,
            base_tree=self.live / TREE_NAME, base_class=self.live / CLASS_NAME,
        )
        self.assertTrue(diff_same["Identical"])
        self.assertIn("位元組完全相同", bi.format_version_diff_text(diff_same))

        diff_pair = bi.compare_backup_versions(
            self.backup, v1.version_id, target_version_id=v2.version_id,
        )
        self.assertFalse(diff_pair["Identical"])
        self.assertEqual(diff_pair["TargetKind"], "BACKUP_VERSION")
        self.assertEqual(diff_pair["TopicTreeDiff"]["NewNodes"], ["NewChild"])
        self.assertEqual(diff_pair["TopicTreeDiff"]["RemovedNodes"], ["OldChild"])
        self.assertEqual(len(diff_pair["TopicTreeDiff"]["AddedEdges"]), 1)
        self.assertEqual(len(diff_pair["TopicTreeDiff"]["RemovedEdges"]), 1)
        self.assertEqual([c["ClassLabel"] for c in diff_pair["ClassTableDiff"]["AddedClasses"]], ["NewChild"])
        self.assertEqual([c["ClassLabel"] for c in diff_pair["ClassTableDiff"]["RemovedClasses"]], ["OldChild"])
        self.assertEqual([c["ClassLabel"] for c in diff_pair["ClassTableDiff"]["ModifiedClasses"]], ["Root"])

        # Verify truncation notice in formatter
        diff_text = bi.format_version_diff_text(diff_pair, max_items=1)
        self.assertIn("異動 ClassTable 條目", diff_text)
        big_diff = {
            **diff_pair,
            "TopicTreeDiff": {
                **diff_pair["TopicTreeDiff"],
                "NewNodes": [f"N{i}" for i in range(5)],
            },
        }
        self.assertIn("尚餘 3 筆未展開", bi.format_version_diff_text(big_diff, max_items=2))

        # Invalid VersionId rejected
        with self.assertRaises(bi.BackupInspectorError):
            bi.compare_backup_versions(self.backup, "not-a-hex-id")
        with self.assertRaises(bi.BackupInspectorError):
            bi.compare_backup_versions(self.backup, v1.version_id, target_version_id="BAD")

        # Oversized live CSV rejected by bounded read
        big_tree = self.root / "big_tree.csv"
        big_tree.write_bytes(b"x" * (delta.MAX_CSV_BYTES + 1))
        with self.assertRaises(bi.BackupInspectorError) as ctx:
            bi.compare_backup_versions(
                self.backup, v1.version_id,
                base_tree=big_tree, base_class=self.live / CLASS_NAME,
            )
        self.assertIn("上限", str(ctx.exception))

        # Symlink live CSV rejected
        sym_tree = self.root / "sym_tree.csv"
        try:
            sym_tree.symlink_to(self.live / TREE_NAME)
        except OSError:
            pass
        else:
            with self.assertRaises(bi.BackupInspectorError):
                bi.compare_backup_versions(
                    self.backup, v1.version_id,
                    base_tree=sym_tree, base_class=self.live / CLASS_NAME,
                )

    def test_workers_and_cli_encoding_safety(self):
        versions = self._init_committed_history()
        q = Queue()
        bi.run_backup_inspect_worker(
            {"baseline_dir": self.live, "archive_root": self.archive}, q,
        )
        kind, payload = q.get_nowait()
        self.assertEqual(kind, "inspect_result")
        self.assertEqual(payload["BackupRoot"], str(self.backup.resolve()))

        q_diff = Queue()
        bi.run_version_diff_worker(
            {
                "backup_root": self.backup,
                "source_version_id": versions[0],
                "target_version_id": versions[3],
            },
            q_diff,
        )
        kind, diff_payload = q_diff.get_nowait()
        self.assertEqual(kind, "diff_result")
        self.assertFalse(diff_payload["Identical"])

        q_err = Queue()
        bi.run_backup_inspect_worker({"baseline_dir": self.root / "missing"}, q_err)
        kind, err_payload = q_err.get_nowait()
        self.assertEqual(kind, "inspect_error")
        self.assertIn("BackupInspectorError", err_payload)

        q_derr = Queue()
        bi.run_version_diff_worker(
            {"backup_root": self.backup, "source_version_id": "BAD"}, q_derr,
        )
        kind, derr_payload = q_derr.get_nowait()
        self.assertEqual(kind, "diff_error")
        self.assertIn("BackupInspectorError", derr_payload)

        # CLI JSON & --summary on strict cp950 and cp1252 streams
        out_json = io.StringIO()
        with redirect_stdout(out_json):
            rc = bi.main([
                "--baseline-dir", str(self.live),
                "--archive-root", str(self.archive),
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out_json.getvalue())["OverallStatus"], "HEALTHY_PRUNE_ADVISORY")

        for enc in ("cp950", "cp1252"):
            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding=enc, errors="strict")
            with redirect_stdout(stream):
                rc = bi.main([
                    "--baseline-dir", str(self.live),
                    "--archive-root", str(self.archive),
                    "--summary",
                ])
            stream.flush()
            self.assertEqual(rc, 0)
            self.assertIn("HEALTHY_PRUNE_ADVISORY", buf.getvalue().decode(enc))

            diff_buf = io.BytesIO()
            diff_stream = io.TextIOWrapper(diff_buf, encoding=enc, errors="strict")
            with redirect_stdout(diff_stream):
                rc = bi.main([
                    "--baseline-dir", str(self.live),
                    "--archive-root", str(self.archive),
                    "--diff-version", versions[0],
                    "--against-version", versions[3],
                    "--summary",
                ])
            diff_stream.flush()
            self.assertEqual(rc, 0)
            self.assertIn("N3", diff_buf.getvalue().decode(enc))

            err_buf = io.BytesIO()
            err_stream = io.TextIOWrapper(err_buf, encoding=enc, errors="strict")
            with redirect_stderr(err_stream), self.assertRaises(SystemExit) as cm:
                bi.main(["--backup-root", str(self.root / "nope")])
            err_stream.flush()
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("ERROR:", err_buf.getvalue().decode(enc))

        # --against-version without --diff-version rejected
        err_arg = io.StringIO()
        with redirect_stderr(err_arg), self.assertRaises(SystemExit) as cm2:
            bi.main(["--against-version", versions[0]])
        self.assertEqual(cm2.exception.code, 2)

    def test_gui_window_text_state_and_selection_diff_buttons(self):
        created_texts = []
        created_buttons = {}
        created_vars = []
        after_callbacks = []
        tv_ref = []

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                self.kwargs = dict(kwargs)
                self.state = kwargs.get("state", "normal")
                self.command = kwargs.get("command")
                if "text" in kwargs:
                    created_buttons[kwargs["text"]] = self

            def pack(self, *a, **k): pass
            def grid(self, *a, **k): pass
            def columnconfigure(self, *a, **k): pass
            def rowconfigure(self, *a, **k): pass
            def configure(self, **kw):
                self.kwargs.update(kw)
                if "state" in kw:
                    self.state = kw["state"]
                if "command" in kw:
                    self.command = kw["command"]
            def start(self, *a): pass
            def stop(self): pass
            def set(self, *a): pass
            def yview(self, *a): pass
            def xview(self, *a): pass
            def add(self, *a, **k): pass
            def select(self, *a): return ""
            def bind(self, *a, **k): pass

        class FakeText(FakeWidget):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.state_history = [self.state]
                self.content = ""
                created_texts.append(self)

            def configure(self, **kw):
                super().configure(**kw)
                if "state" in kw:
                    self.state_history.append(kw["state"])

            def delete(self, *a): self.content = ""
            def insert(self, _idx, val): self.content = val
            def get(self, *a): return self.content

        class FakeTreeview(FakeWidget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.rows = {}
                self._sel = ()
                self._bound = {}
                tv_ref.append(self)

            def heading(self, *a, **k): pass
            def column(self, *a, **k): pass
            def get_children(self): return list(self.rows)
            def delete(self, iid): self.rows.pop(iid, None)
            def insert(self, _p, _idx, iid, values): self.rows[iid] = values
            def selection(self): return self._sel
            def bind(self, event, cb): self._bound[event] = cb

        class FakeVar:
            def __init__(self, master=None, value=""):
                self.value = value
                created_vars.append(self)

            def set(self, val): self.value = val
            def get(self): return self.value

        class FakeToplevel(FakeWidget):
            def title(self, *a): pass
            def winfo_exists(self): return True
            def after(self, _ms, cb): after_callbacks.append(cb)
            def protocol(self, *a): pass
            def destroy(self): pass

        fake_tk = types.SimpleNamespace(Toplevel=FakeToplevel, StringVar=FakeVar, Text=FakeText)
        fake_ttk = types.SimpleNamespace(
            Frame=FakeWidget, LabelFrame=FakeWidget, Scrollbar=FakeWidget,
            Button=FakeWidget, Progressbar=FakeWidget, Label=FakeWidget,
            Notebook=FakeWidget, Treeview=FakeTreeview,
        )
        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.SimpleNamespace(askdirectory=lambda **k: str(self.backup))
        fake_tk.messagebox = types.SimpleNamespace(
            showwarning=lambda *a, **k: None, showerror=lambda *a, **k: None,
        )
        fake_tk.simpledialog = types.SimpleNamespace(
            askinteger=lambda *a, **k: None, askstring=lambda *a, **k: None,
        )

        with mock.patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
            "tkinter.messagebox": fake_tk.messagebox,
            "tkinter.simpledialog": fake_tk.simpledialog,
        }), mock.patch.object(bi, "get_dpi_scale", return_value=1.0), \
             mock.patch.object(bi, "apply_scaled_window_bounds"), \
             mock.patch.object(bi, "configure_readonly_copyable_text", return_value=lambda: None), \
             mock.patch.object(bi, "run_backup_inspect_worker") as inspect_worker:

            bi.open_backup_inspector_window(
                object(), baseline_dir=self.live, archive_root=self.archive,
            )
            results_q = inspect_worker.call_args[0][1]
            v1, v2 = "1" * 64, "2" * 64
            results_q.put(("inspect_result", {
                "InspectionScope": "BASELINE_LINKED",
                "OverallStatus": "HEALTHY_IDLE",
                "BaselineDirectory": str(self.live),
                "BackupRoot": str(self.backup),
                "LivePair": {"VersionId": v2, "TreeBytes": 100, "ClassBytes": 50},
                "Inventory": {
                    "VerifiedCount": 2, "RetentionTarget": 10, "CountAboveTarget": 0,
                    "Issues": [], "ProtectedVersionsNotVerified": [],
                },
                "Versions": [
                    {
                        "Name": f"pair-{v2}.zip", "VersionId": v2, "Bytes": 200,
                        "TreeBytes": 100, "TreeSha256": "a" * 64,
                        "ClassBytes": 50, "ClassSha256": "b" * 64,
                        "RoleLabel": "目前提交世代",
                    },
                    {
                        "Name": f"pair-{v1}.zip", "VersionId": v1, "Bytes": 180,
                        "TreeBytes": 90, "TreeSha256": "c" * 64,
                        "ClassBytes": 40, "ClassSha256": "d" * 64,
                        "RoleLabel": "一般已驗證備份",
                    },
                ],
                "UnrecognizedEntries": [],
                "RetentionSummary": None,
                "PruneAdvisory": None,
            }))
            after_callbacks.pop(0)()

            # 1. Text widgets must NEVER transition to state="disabled"
            for txt in created_texts:
                self.assertNotIn("disabled", txt.state_history)

            tv = tv_ref[0]
            diff_live_btn = created_buttons["與現行基準比對差異（唯讀）"]
            diff_pair_btn = created_buttons["比對所選兩版本（唯讀）"]
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 2. Selecting 1 row enables live diff only
            tv._sel = (v1,)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(diff_live_btn.state, "normal")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 3. Selecting 2 rows enables pair diff only
            tv._sel = (v1, v2)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "normal")

            # 4. Switching to standalone directory updates target root & triggers inspect
            inspect_worker.reset_mock()
            after_callbacks.clear()
            created_buttons["選擇備份目錄…"].command()
            self.assertEqual(inspect_worker.call_args[0][0]["backup_root"], str(self.backup))

            # 5. diff_error isolates message to diff tab without clearing valid summary/treeview
            summary_before = created_texts[0].content
            results_q.put(("diff_error", "BackupInspectorError: bad diff"))
            after_callbacks.pop(0)()
            self.assertEqual(created_texts[0].content, summary_before)
            self.assertIn("bad diff", created_texts[2].content)
            self.assertEqual(len(tv.rows), 2)

            # 6. inspect_error clears stale backup_root, treeview, detail/diff/json tabs, and disables diff buttons
            created_buttons["重新掃描（唯讀）"].command()
            results_q.put(("inspect_error", "BackupInspectorError: missing root"))
            after_callbacks.pop(0)()
            self.assertIn("missing root", created_texts[0].content)
            self.assertEqual(created_texts[1].content, "")
            self.assertEqual(created_texts[2].content, "")
            self.assertEqual(created_texts[3].content, "")
            self.assertEqual(len(tv.rows), 0)
            self.assertEqual(created_vars[0].value, "備份盤點失敗（唯讀）")
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 7. INTEGRITY_STOP without bound root must NOT claim uninitialized
            created_vars.clear()
            after_callbacks.clear()
            bi.open_backup_inspector_window(
                object(), baseline_dir=self.live, archive_root=self.archive,
                initial_backup_root=str(self.backup),
            )
            results_q2 = inspect_worker.call_args[0][1]
            results_q2.put(("inspect_result", {
                "InspectionScope": "BASELINE_LINKED",
                "OverallStatus": "INTEGRITY_STOP",
                "BaselineDirectory": str(self.live),
                "BackupRoot": None,
                "LivePair": None,
                "Diagnostics": {"BackupOwner": {"Verified": False}, "Errors": [{"Stage": "backup_owner", "ErrorType": "JournalError", "Message": "tampered"}]},
                "Inventory": None,
                "InventoryError": None,
                "Versions": [],
                "UnrecognizedEntries": [],
                "RetentionSummary": None,
                "PruneAdvisory": None,
            }))
            after_callbacks.pop(0)()
            self.assertNotIn("尚未初始化", created_vars[1].value)
            self.assertIn("INTEGRITY_STOP", created_vars[1].value)

    def test_owner_unverified_symlink_backup_root_retain_override_and_paths(self):
        versions = self._init_committed_history()

        # 1. Retain override note shown distinctly when ledger cap differs
        bundle_ov = bi.inspect_backups_readonly(
            baseline_dir=self.live, archive_root=self.archive,
            training_scan_roots=[self.scan], retain=5,
        )
        summary_ov = bi.format_backup_summary_text(bundle_ov)
        self.assertIn("保留目標上限：5 版", summary_ov)
        self.assertIn("保留帳本上限為 2 版", summary_ov)

        # 2. Unverified BackupOwner refuses scanning bound_root & refuses CLI auto-root
        with mock.patch.object(
            journal, "verify_backup_owner",
            side_effect=journal.JournalError("owner mismatch"),
        ):
            bundle_bad = bi.inspect_backups_readonly(
                baseline_dir=self.live, archive_root=self.archive,
                training_scan_roots=[self.scan],
            )
            self.assertEqual(bundle_bad["OverallStatus"], "INTEGRITY_STOP")
            self.assertIsNone(bundle_bad["Inventory"])
            self.assertEqual(bundle_bad["Versions"], [])
            self.assertIn("BackupOwner.Verified=False", bundle_bad["InventoryError"])
            summary_bad = bi.format_backup_summary_text(bundle_bad)
            inv_bad = bi.format_backup_inventory_text(bundle_bad)
            self.assertIn("備份擁有權驗證失敗", summary_bad)
            self.assertIn("owner mismatch", summary_bad)
            self.assertIn("（無法盤點）", inv_bad)
            self.assertNotIn("無異常項目。", inv_bad)
            self.assertNotIn("無未識別項目。", inv_bad)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf), self.assertRaises(SystemExit) as cm:
                bi.main([
                    "--baseline-dir", str(self.live),
                    "--archive-root", str(self.archive),
                    "--diff-version", versions[0],
                ])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("擁有權驗證失敗", err_buf.getvalue())

        # 3. Symlinked backup_root rejected by compare_backup_versions
        sym_backup = self.root / "sym_backup"
        try:
            sym_backup.symlink_to(self.backup, target_is_directory=True)
        except OSError:
            pass
        else:
            with self.assertRaises(bi.BackupInspectorError):
                bi.compare_backup_versions(sym_backup, versions[0], target_version_id=versions[1])

        # 4. Single string training_scan_roots and blank paths rejected
        with self.assertRaises(bi.BackupInspectorError):
            bi.inspect_backups_readonly(
                baseline_dir=self.live, archive_root=self.archive,
                training_scan_roots=str(self.scan),
            )
        with self.assertRaises(bi.BackupInspectorError):
            bi.inspect_backups_readonly(baseline_dir=self.live, backup_root="")
        with self.assertRaises(bi.BackupInspectorError):
            bi.inspect_backups_readonly(baseline_dir=self.live, archive_root="   ")

    def test_live_pair_capture_respects_writer_lock_recheck_and_sidecars(self):
        versions = self._init_committed_history()

        # 1. Busy writer lock rejects live-baseline diff and returns None in safe helper
        with pair_writer_lock(self.live):
            with self.assertRaises(bi.BackupInspectorError) as ctx:
                bi.compare_backup_versions(
                    self.backup, versions[0],
                    base_tree=self.live / TREE_NAME,
                    base_class=self.live / CLASS_NAME,
                )
            self.assertIn("鎖", str(ctx.exception))
            self.assertIsNone(bi._inspect_live_pair_safe(self.live))

        # 2. Idle existing writer lock succeeds without mutating live or backup files
        live_before = {p.name: p.read_bytes() for p in self.live.iterdir()}
        diff = bi.compare_backup_versions(
            self.backup, versions[0],
            base_tree=self.live / TREE_NAME,
            base_class=self.live / CLASS_NAME,
        )
        self.assertEqual(diff["TargetKind"], "LIVE_BASELINE")
        self.assertEqual(live_before, {p.name: p.read_bytes() for p in self.live.iterdir()})

        # 3. Mid-read CSV mutation detected by double-read recheck
        orig_read = bi._read_regular_csv_bytes
        calls = {"n": 0}

        def mutating_read(path, label):
            data = orig_read(path, label)
            calls["n"] += 1
            if calls["n"] == 3:
                return data + b"\n"
            return data

        with mock.patch.object(bi, "_read_regular_csv_bytes", side_effect=mutating_read):
            with self.assertRaises(bi.BackupInspectorError) as ctx2:
                bi.compare_backup_versions(
                    self.backup, versions[0],
                    base_tree=self.live / TREE_NAME,
                    base_class=self.live / CLASS_NAME,
                )
            self.assertIn("發生變更", str(ctx2.exception))

        # 4. Sidecar present without persistent writer lock fails closed
        orphan_dir = self.root / "orphan_sidecar"
        orphan_dir.mkdir()
        (orphan_dir / TREE_NAME).write_bytes(self.base.tree_bytes)
        (orphan_dir / CLASS_NAME).write_bytes(self.base.class_bytes)
        (orphan_dir / journal.STATE_NAME).write_bytes(b"{}")
        with self.assertRaises(bi.BackupInspectorError) as ctx3:
            bi.compare_backup_versions(
                self.backup, versions[0],
                base_tree=orphan_dir / TREE_NAME,
                base_class=orphan_dir / CLASS_NAME,
            )
        self.assertIn("缺少寫入鎖檔", str(ctx3.exception))

    def test_gui_retention_controls_gating_modal_cancel_confirm_and_close_guard(self):
        created_buttons = {}
        after_callbacks = []
        protocols = {}
        destroyed = []
        warnings = []
        tv_ref = []
        created_vars = []

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                self.kwargs = dict(kwargs)
                self.state = kwargs.get("state", "normal")
                self.text = kwargs.get("text")
                self.command = kwargs.get("command")
                if self.text is not None:
                    created_buttons[self.text] = self

            def pack(self, *a, **k): pass
            def grid(self, *a, **k): pass
            def columnconfigure(self, *a, **k): pass
            def rowconfigure(self, *a, **k): pass
            def configure(self, **kw):
                self.kwargs.update(kw)
                if "state" in kw:
                    self.state = kw["state"]
                if "text" in kw:
                    self.text = kw["text"]
                if "command" in kw:
                    self.command = kw["command"]
            def start(self, *a): pass
            def stop(self): pass
            def set(self, *a): pass
            def yview(self, *a): pass
            def xview(self, *a): pass
            def add(self, *a, **k): pass
            def select(self, *a): return ""
            def bind(self, *a, **k): pass
            def delete(self, *a): pass
            def insert(self, *a): pass

        class FakeTreeview(FakeWidget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.rows = {}
                self._sel = ()
                self._bound = {}
                tv_ref.append(self)

            def heading(self, *a, **k): pass
            def column(self, *a, **k): pass
            def get_children(self): return list(self.rows)
            def delete(self, iid): self.rows.pop(iid, None)
            def insert(self, _p, _idx, iid, values): self.rows[iid] = values
            def selection(self): return self._sel
            def bind(self, event, cb): self._bound[event] = cb

        class FakeVar:
            def __init__(self, master=None, value=""):
                self.value = value
                created_vars.append(self)

            def set(self, val): self.value = val
            def get(self): return self.value

        class FakeToplevel(FakeWidget):
            def title(self, *a): pass
            def winfo_exists(self): return True
            def after(self, _ms, cb): after_callbacks.append(cb)
            def protocol(self, name, cb): protocols[name] = cb
            def destroy(self): destroyed.append(True)

        fake_tk = types.SimpleNamespace(Toplevel=FakeToplevel, StringVar=FakeVar, Text=FakeWidget)
        fake_ttk = types.SimpleNamespace(
            Frame=FakeWidget, LabelFrame=FakeWidget, Scrollbar=FakeWidget,
            Button=FakeWidget, Progressbar=FakeWidget, Label=FakeWidget,
            Notebook=FakeWidget, Treeview=FakeTreeview,
        )
        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.SimpleNamespace(askdirectory=lambda **k: "")
        fake_tk.messagebox = types.SimpleNamespace(
            showwarning=lambda *a, **k: warnings.append(a),
            showerror=lambda *a, **k: None,
        )
        fake_tk.simpledialog = types.SimpleNamespace(
            askinteger=lambda *a, **k: 5,
            askstring=lambda *a, **k: "",
        )

        v1, v2 = "1" * 64, "2" * 64

        def make_bundle(scope, overall, *, owner_ok=True, ret_init=True, prune_count=0):
            return {
                "InspectionScope": scope,
                "OverallStatus": overall,
                "BaselineDirectory": str(self.live),
                "BackupRoot": str(self.backup),
                "LivePair": {"VersionId": v2, "TreeBytes": 100, "ClassBytes": 50},
                "Diagnostics": {
                    "BackupOwner": {"Verified": owner_ok},
                    "RecoveryRequired": False,
                    "Errors": [],
                },
                "Inventory": {
                    "VerifiedCount": 2, "RetentionTarget": 2, "CountAboveTarget": prune_count,
                    "Issues": [], "ProtectedVersionsNotVerified": [],
                },
                "Versions": [
                    {
                        "Name": f"pair-{v2}.zip", "VersionId": v2, "Bytes": 200,
                        "TreeBytes": 100, "TreeSha256": "a" * 64,
                        "ClassBytes": 50, "ClassSha256": "b" * 64,
                        "IsPinned": True, "RoleLabel": "已釘選",
                    },
                    {
                        "Name": f"pair-{v1}.zip", "VersionId": v1, "Bytes": 180,
                        "TreeBytes": 90, "TreeSha256": "c" * 64,
                        "ClassBytes": 40, "ClassSha256": "d" * 64,
                        "IsPinned": False, "RoleLabel": "可評估裁剪",
                    },
                ],
                "UnrecognizedEntries": [],
                "RetentionSummary": {
                    "Initialized": ret_init, "Valid": True, "RetainCompleteVersions": 2,
                    "HistoryLength": 2, "PinnedVersionIds": [v2], "PrunedCount": 0,
                },
                "PruneAdvisory": {"PruneCandidateCount": prune_count, "UntrackedVerifiedVersions": []},
            }

        with mock.patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
            "tkinter.messagebox": fake_tk.messagebox,
            "tkinter.simpledialog": fake_tk.simpledialog,
        }), mock.patch.object(bi, "get_dpi_scale", return_value=1.0), \
             mock.patch.object(bi, "apply_scaled_window_bounds"), \
             mock.patch.object(bi, "configure_readonly_copyable_text", return_value=lambda: None), \
             mock.patch.object(bi, "run_backup_inspect_worker") as inspect_worker, \
             mock.patch.object(bi, "run_retention_plan_worker"), \
             mock.patch.object(bi, "run_retention_execute_worker") as exec_worker, \
             mock.patch.object(bi, "_confirm_retention_action_modal") as modal:

            bi.open_backup_inspector_window(
                object(), baseline_dir=self.live, archive_root=self.archive,
            )
            results_q = inspect_worker.call_args[0][1]
            pin_btn = created_buttons["釘選版本…"]
            retain_btn = created_buttons["調整保留上限…"]
            sync_btn = created_buttons["同步保留帳本…"]
            prune_btn = created_buttons["裁剪過期備份…"]
            tv = tv_ref[0]

            # 1. INTEGRITY_STOP disables all 4 management buttons
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "INTEGRITY_STOP", owner_ok=False)))
            after_callbacks.pop(0)()
            for b in (pin_btn, retain_btn, sync_btn, prune_btn):
                self.assertEqual(b.state, "disabled")

            # 2. RETENTION_SYNC_REQUIRED enables sync & retain (not prune)
            created_buttons["重新掃描（唯讀）"].command()
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "RETENTION_SYNC_REQUIRED")))
            after_callbacks.pop(0)()
            self.assertEqual(retain_btn.state, "normal")
            self.assertEqual(sync_btn.state, "normal")
            self.assertEqual(prune_btn.state, "disabled")

            # 3. HEALTHY_PRUNE_ADVISORY enables prune (not sync) & toggles pin label
            created_buttons["重新掃描（唯讀）"].command()
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY", prune_count=1)))
            after_callbacks.pop(0)()
            self.assertEqual(retain_btn.state, "normal")
            self.assertEqual(sync_btn.state, "disabled")
            self.assertEqual(prune_btn.state, "normal")
            tv._sel = (v2,)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(pin_btn.text, "取消釘選…")
            self.assertEqual(pin_btn.state, "normal")
            tv._sel = (v1,)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(pin_btn.text, "釘選版本…")

            # 4. Modal Cancel does NOT execute write
            sample_plan = {"Status": "READY_FOR_CONFIRMATION", "Action": "PIN", "ConfirmationText": "ok"}
            modal.return_value = False
            pin_btn.command()
            results_q.put(("retention_plan", sample_plan))
            after_callbacks.pop(0)()
            exec_worker.assert_not_called()
            self.assertIn("已取消", created_vars[1].value)

            # 5. Modal Confirm starts execute worker & blocks WM_DELETE_WINDOW while writing
            modal.return_value = True
            pin_btn.command()
            results_q.put(("retention_plan", sample_plan))
            after_callbacks.pop(0)()
            exec_worker.assert_called_once()
            protocols["WM_DELETE_WINDOW"]()
            self.assertEqual(len(warnings), 1)
            self.assertEqual(destroyed, [])

            # 6. retention_done triggers automatic refresh & allows close once idle
            inspect_worker.reset_mock()
            results_q.put(("retention_done", {"Status": "PINNED", "VersionId": v1}))
            after_callbacks.pop(0)()
            inspect_worker.assert_called_once()
            self.assertIn("已完成釘選", created_vars[1].value)
            # Complete refresh to leave idle
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "HEALTHY_IDLE")))
            after_callbacks.pop(0)()
            protocols["WM_DELETE_WINDOW"]()
            self.assertEqual(destroyed, [True])

    def test_gui_retention_execute_error_daemon_scan_roots_and_eligibility(self):
        # 1. Worker emits retention_execute_error (distinct from retention_error)
        q_exec = Queue()

        def boom(_plan, *, confirmed=False):
            raise RuntimeError("partial failure")

        bi.run_retention_execute_worker(boom, {"Action": "PRUNE"}, q_exec)
        err_kind, err_msg = q_exec.get_nowait()
        self.assertEqual(err_kind, "retention_execute_error")
        self.assertIn("partial failure", err_msg)

        created_buttons = {}
        after_callbacks = []
        warnings = []
        errors = []
        created_vars = []
        thread_calls = []
        win_alive = [True]

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                self.kwargs = dict(kwargs)
                self.state = kwargs.get("state", "normal")
                self.text = kwargs.get("text")
                self.command = kwargs.get("command")
                if self.text is not None:
                    created_buttons[self.text] = self

            def pack(self, *a, **k): pass
            def grid(self, *a, **k): pass
            def columnconfigure(self, *a, **k): pass
            def rowconfigure(self, *a, **k): pass
            def configure(self, **kw):
                self.kwargs.update(kw)
                if "state" in kw:
                    self.state = kw["state"]
                if "text" in kw:
                    self.text = kw["text"]
                if "command" in kw:
                    self.command = kw["command"]
            def start(self, *a): pass
            def stop(self): pass
            def set(self, *a): pass
            def yview(self, *a): pass
            def xview(self, *a): pass
            def add(self, *a, **k): pass
            def select(self, *a): return ""
            def bind(self, *a, **k): pass
            def delete(self, *a): pass
            def insert(self, *a): pass

        class FakeTreeview(FakeWidget):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.rows = {}
            def heading(self, *a, **k): pass
            def column(self, *a, **k): pass
            def get_children(self): return list(self.rows)
            def delete(self, iid): self.rows.pop(iid, None)
            def insert(self, _p, _idx, iid, values): self.rows[iid] = values
            def selection(self): return ()

        class FakeVar:
            def __init__(self, master=None, value=""):
                self.value = value
                created_vars.append(self)
            def set(self, val): self.value = val
            def get(self): return self.value

        class FakeToplevel(FakeWidget):
            def title(self, *a): pass
            def winfo_exists(self): return win_alive[0]
            def after(self, _ms, cb): after_callbacks.append(cb)
            def protocol(self, *a): pass
            def destroy(self): win_alive[0] = False

        class FakeThread:
            def __init__(self, *, target, args=(), daemon=None):
                thread_calls.append({"target": target, "args": args, "daemon": daemon})
            def start(self): pass

        askstring_values = []
        askinteger_values = []

        def fake_askstring(*a, **k):
            return askstring_values.pop(0)

        def fake_askinteger(*a, **k):
            val, close_win = askinteger_values.pop(0)
            if close_win:
                win_alive[0] = False
            return val

        fake_tk = types.SimpleNamespace(Toplevel=FakeToplevel, StringVar=FakeVar, Text=FakeWidget)
        fake_ttk = types.SimpleNamespace(
            Frame=FakeWidget, LabelFrame=FakeWidget, Scrollbar=FakeWidget,
            Button=FakeWidget, Progressbar=FakeWidget, Label=FakeWidget,
            Notebook=FakeWidget, Treeview=FakeTreeview,
        )
        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.SimpleNamespace(askdirectory=lambda **k: "")
        fake_tk.messagebox = types.SimpleNamespace(
            showwarning=lambda *a, **k: warnings.append(a),
            showerror=lambda *a, **k: errors.append(a),
        )
        fake_tk.simpledialog = types.SimpleNamespace(
            askinteger=fake_askinteger,
            askstring=fake_askstring,
        )

        def make_bundle(scope, overall, *, owner_ok=True, ret_init=True, ret_valid=True,
                        recovery_req=False, prune_count=1):
            return {
                "InspectionScope": scope,
                "OverallStatus": overall,
                "BaselineDirectory": str(self.live),
                "BackupRoot": str(self.backup),
                "LivePair": None,
                "Diagnostics": {
                    "BackupOwner": {"Verified": owner_ok},
                    "RecoveryRequired": recovery_req,
                    "Errors": [],
                },
                "Inventory": {
                    "VerifiedCount": 1, "RetentionTarget": 2, "CountAboveTarget": prune_count,
                    "Issues": [], "ProtectedVersionsNotVerified": [],
                },
                "Versions": [],
                "UnrecognizedEntries": [],
                "RetentionSummary": {
                    "Initialized": ret_init, "Valid": ret_valid, "RetainCompleteVersions": 2,
                    "HistoryLength": 1, "PinnedVersionIds": [], "PrunedCount": 0,
                },
                "PruneAdvisory": {"PruneCandidateCount": prune_count, "UntrackedVerifiedVersions": []},
            }

        with mock.patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
            "tkinter.messagebox": fake_tk.messagebox,
            "tkinter.simpledialog": fake_tk.simpledialog,
        }), mock.patch.object(bi, "get_dpi_scale", return_value=1.0), \
             mock.patch.object(bi, "apply_scaled_window_bounds"), \
             mock.patch.object(bi, "configure_readonly_copyable_text", return_value=lambda: None), \
             mock.patch.object(bi.threading, "Thread", FakeThread), \
             mock.patch.object(bi, "_confirm_retention_action_modal", return_value=True) as modal:

            bi.open_backup_inspector_window(
                object(), baseline_dir=self.live, archive_root=self.archive,
            )
            results_q = thread_calls[-1]["args"][1]
            pin_btn = created_buttons["釘選版本…"]
            retain_btn = created_buttons["調整保留上限…"]
            sync_btn = created_buttons["同步保留帳本…"]
            prune_btn = created_buttons["裁剪過期備份…"]

            # 2. _retention_mgmt_eligible rejects standalone, RecoveryRequired, uninitialized, invalid
            for bad_bundle in (
                make_bundle("STANDALONE_BACKUP_ROOT", "STANDALONE_INVENTORY_OK"),
                make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY", recovery_req=True),
                make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY", ret_init=False),
                make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY", ret_valid=False),
            ):
                results_q.put(("inspect_result", bad_bundle))
                after_callbacks.pop(0)()
                for b in (pin_btn, retain_btn, sync_btn, prune_btn):
                    self.assertEqual(b.state, "disabled")
                created_buttons["重新掃描（唯讀）"].command()

            # Load eligible bundle
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY")))
            after_callbacks.pop(0)()
            self.assertEqual(prune_btn.state, "normal")

            # 3. Malformed pipe segments and relative paths warn and do not launch worker
            before_threads = len(thread_calls)
            for bad_input in (" | ", "   ", "|||", f"{self.scan}||{self.archive}", "relative/path"):
                warnings.clear()
                askstring_values.append(bad_input)
                prune_btn.command()
                self.assertEqual(len(warnings), 1, f"Expected warning for {bad_input!r}")
                self.assertEqual(len(thread_calls), before_threads)

            # 4. Exact empty string passes training_scan_roots=()
            askstring_values.append("")
            prune_btn.command()
            self.assertEqual(len(thread_calls), before_threads + 1)
            self.assertEqual(thread_calls[-1]["target"], bi.run_retention_plan_worker)
            self.assertEqual(thread_calls[-1]["args"][1]["training_scan_roots"], ())

            # 5. Confirm launches execute worker with daemon=False
            results_q.put(("retention_plan", {
                "Status": "READY_FOR_CONFIRMATION", "Action": "PRUNE", "ConfirmationText": "prune",
            }))
            after_callbacks.pop(0)()
            self.assertEqual(thread_calls[-1]["target"], bi.run_retention_execute_worker)
            self.assertIs(thread_calls[-1]["daemon"], False)

            # 6. retention_execute_error triggers automatic refresh and error dialog
            before_refresh = len(thread_calls)
            results_q.put(("retention_execute_error", "RuntimeError: disk full"))
            after_callbacks.pop(0)()
            self.assertEqual(len(errors), 1)
            self.assertIn("可能已部分變更", errors[0][1])
            self.assertEqual(len(thread_calls), before_refresh + 1)
            self.assertEqual(thread_calls[-1]["target"], bi.run_backup_inspect_worker)
            self.assertIn("可能已部分變更", created_vars[1].value)

            # Complete refresh to leave idle
            results_q.put(("inspect_result", make_bundle("BASELINE_LINKED", "HEALTHY_PRUNE_ADVISORY")))
            after_callbacks.pop(0)()

            # 7. Window destroyed during modal does not launch execute worker
            def close_in_modal(*a, **k):
                win_alive[0] = False
                return True

            modal.side_effect = close_in_modal
            askstring_values.append("")
            prune_btn.command()
            before_modal = len(thread_calls)
            results_q.put(("retention_plan", {
                "Status": "READY_FOR_CONFIRMATION", "Action": "PRUNE", "ConfirmationText": "prune",
            }))
            after_callbacks.pop(0)()
            self.assertEqual(len(thread_calls), before_modal)

            # 8. Window destroyed during askinteger does not launch plan worker
            win_alive[0] = True
            askinteger_values.append((5, True))
            retain_btn.command()
            self.assertEqual(len(thread_calls), before_modal)
