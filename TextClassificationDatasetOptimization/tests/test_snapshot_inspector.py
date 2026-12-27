from contextlib import redirect_stderr, redirect_stdout
import csv
import io
import json
import os
from pathlib import Path
from queue import Queue
import sys
import tempfile
import types
import unittest
from unittest import mock

from taxonomy_review import paired_commit_orchestrator as pair_commit
from taxonomy_review import paired_delta_plan as delta
from taxonomy_review import paired_snapshot_exchange as snap_ex
from taxonomy_review import paired_transaction_journal as journal
from taxonomy_review import paired_version_store as store
from taxonomy_review import snapshot_inspector as si
from taxonomy_review.paired_delta_plan import HEADERS, INPUT_NAMES, TREE_HEADERS
from taxonomy_review.paired_version_store import CLASS_NAME, TREE_NAME
from taxonomy_review.paired_writer_lock import pair_writer_lock

NOTE = "AI新增｜日期=2026-12-27｜來源=類別結構分析｜理由=快照檢驗測試｜狀態=待人工審核"


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class SnapshotInspectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live, self.backup, self.scan, self.archive, self.exports = [
            self.root / name for name in ("live", "backup", "scan", "archive", "exports")
        ]
        for path in (self.live, self.backup, self.scan, self.archive, self.exports):
            path.mkdir()
        self.base = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "N0", "20200101", "contains", "old")]),
            csv_bytes(HEADERS, [("Root", "根", "原說明", "old")]),
        )
        (self.live / TREE_NAME).write_bytes(self.base.tree_bytes)
        (self.live / CLASS_NAME).write_bytes(self.base.class_bytes)

    def _init_journal(self):
        store.save_pair_version(
            self.base, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        with pair_writer_lock(self.live) as lease:
            self.pair_state = journal.initialize_journal(
                lease, self.backup,
                {"base_tree": self.base.tree_sha256, "base_class": self.base.class_sha256},
            )

    def _commit_generation(self, index):
        parent = f"N{index - 1}"
        child = f"N{index}"
        candidates = {
            INPUT_NAMES["edges"]: csv_bytes(
                TREE_HEADERS, [(parent, child, "20261227", "contains", "AI新增")],
            ),
            INPUT_NAMES["new_metadata"]: csv_bytes(
                HEADERS, [(child, f"類{index}", f"說明{index}", NOTE)],
            ),
        }
        with pair_writer_lock(self.live) as lease:
            cur_pair = store.load_pair_version(
                self.backup, self.pair_state["State"]["CommittedVersionId"],
            )
            review = delta.build_delta_plan_from_pair_bytes(
                candidates, cur_pair.tree_bytes, cur_pair.class_bytes, cleaned_labels=[child],
            )
            preview = pair_commit.preview_pair_commit(
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}", cleaned_labels=[child],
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
                lease, self.pair_state["StateId"], candidates, review,
                expected_task_preview_id=f"{index:064x}",
                training_scan_roots=[self.scan], archive_root=self.archive,
                cleaned_labels=[child], pair_only_no_publication=True,
                human_confirmation=consent,
            )
            self.pair_state = res["State"]
            return res["CommittedVersionId"]

    def _export(self, *, name=None, fallback=False):
        return snap_ex.export_frozen_snapshot(
            self.live,
            self.exports,
            snapshot_name=name,
            allow_uninitialized_fallback=fallback,
            training_scan_roots=[self.scan],
            archive_root=self.archive,
        )

    def test_single_snapshot_valid_and_tampered_zero_writes(self):
        # Export uninitialized fallback snapshot without creating any lock file in live dir
        live_before = sorted(p.name for p in self.live.iterdir())
        exported = self._export(name="snap-fallback", fallback=True)
        snap_dir = Path(exported["SnapshotDirectory"])
        snap_before = {p.name: p.read_bytes() for p in snap_dir.iterdir()}

        bundle = si.inspect_snapshots_readonly(snap_dir, baseline_dir=self.live)
        self.assertEqual(bundle["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(bundle["OverallStatus"], "SNAPSHOT_VERIFIED_OK")
        self.assertEqual(bundle["VerifiedCount"], 1)
        self.assertEqual(bundle["Issues"], [])
        self.assertFalse(bundle["FilesModified"])
        self.assertFalse(bundle["LockFileCreated"])
        self.assertFalse(bundle["Approved"])
        item = bundle["Snapshots"][0]
        self.assertTrue(item["MatchesLiveBaseline"])
        self.assertEqual(item["Source"], "UNINITIALIZED_COMPATIBILITY_FALLBACK")
        self.assertIn("未初始化相容快照", item["RoleLabel"])
        self.assertIn("吻合現行雙表", item["RoleLabel"])
        self.assertEqual(live_before, sorted(p.name for p in self.live.iterdir()))
        self.assertEqual(snap_before, {p.name: p.read_bytes() for p in snap_dir.iterdir()})

        summary = si.format_snapshot_summary_text(bundle)
        details = si.format_snapshot_details_text(bundle)
        self.assertIn("SNAPSHOT_VERIFIED_OK", summary)
        self.assertIn("snap-fallback", details)
        self.assertIn(exported["SnapshotId"], details)

        # Tamper CSV -> ISSUES_DETECTED
        (snap_dir / CLASS_NAME).write_bytes(self.base.class_bytes + b"\n")
        bad_bundle = si.inspect_snapshots_readonly(snap_dir, baseline_dir=self.live)
        self.assertEqual(bad_bundle["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(bad_bundle["VerifiedCount"], 0)
        self.assertEqual(bad_bundle["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")
        self.assertIn("快照完整性驗證失敗", si.format_snapshot_details_text(bad_bundle))

        # Tamper manifest in fresh snapshot -> ISSUES_DETECTED
        exported2 = self._export(name="snap-bad-manifest", fallback=True)
        snap_dir2 = Path(exported2["SnapshotDirectory"])
        (snap_dir2 / snap_ex.SNAPSHOT_MANIFEST_NAME).write_text("{corrupt", encoding="ascii")
        bad_manifest = si.inspect_snapshots_readonly(snap_dir2, baseline_dir=self.live)
        self.assertEqual(bad_manifest["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(bad_manifest["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")

    def test_export_root_sorting_staging_symlink_unrecognized_and_empty(self):
        # Empty export root
        empty_bundle = si.inspect_snapshots_readonly(self.exports, baseline_dir=self.live)
        self.assertEqual(empty_bundle["InspectionScope"], "EXPORT_ROOT")
        self.assertEqual(empty_bundle["OverallStatus"], "EMPTY_EXPORT_ROOT")
        self.assertEqual(empty_bundle["VerifiedCount"], 0)
        self.assertIn("尚未找到", si.format_snapshot_summary_text(empty_bundle))

        # Export fallback snapshot (no Generation), then committed Gen 0 and Gen 1
        snap_fb = self._export(name="snapshot-fallback-old", fallback=True)
        self._init_journal()
        snap_g0 = self._export(name="snapshot-gen0")
        self._commit_generation(1)
        snap_g1 = self._export(name="snapshot-gen1")

        # Add leftover staging dir, broken snapshot dir, unexpected file named snapshot-*, and normal note
        leftover = self.exports / ".atei-snap-stage-broken"
        leftover.mkdir()
        broken = self.exports / "snapshot-broken"
        broken.mkdir()
        (broken / TREE_NAME).write_bytes(b"incomplete")
        (self.exports / "snapshot-file.txt").write_text("bad type", encoding="utf-8")
        (self.exports / "operator-readme.txt").write_text("keep", encoding="utf-8")

        has_symlink = False
        sym = self.exports / "snapshot-symlink"
        try:
            sym.symlink_to(Path(snap_g1["SnapshotDirectory"]), target_is_directory=True)
        except OSError:
            pass
        else:
            has_symlink = True

        bundle = si.inspect_snapshots_readonly(self.exports, baseline_dir=self.live)
        self.assertEqual(bundle["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(bundle["VerifiedCount"], 3)
        self.assertEqual(
            [s["SnapshotId"] for s in bundle["Snapshots"]],
            [snap_g1["SnapshotId"], snap_g0["SnapshotId"], snap_fb["SnapshotId"]],
        )
        self.assertTrue(bundle["Snapshots"][0]["MatchesLiveBaseline"])
        self.assertEqual(bundle["Snapshots"][0]["Generation"], 1)
        self.assertEqual(bundle["UnrecognizedEntries"], ["operator-readme.txt"])

        issue_kinds = {i["Kind"] for i in bundle["Issues"]}
        self.assertIn("LEFTOVER_STAGING_DIRECTORY", issue_kinds)
        self.assertIn("SNAPSHOT_VERIFICATION_FAILED", issue_kinds)
        self.assertIn("UNSAFE_SNAPSHOT_ENTRY", issue_kinds)
        if has_symlink:
            sym_issues = [i for i in bundle["Issues"] if i["Name"] == "snapshot-symlink"]
            self.assertEqual(len(sym_issues), 1)
            self.assertEqual(sym_issues[0]["Kind"], "UNSAFE_SNAPSHOT_ENTRY")

        # Clean export root with only valid snapshots -> EXPORT_ROOT_VERIFIED_OK
        clean_dir = self.root / "clean_exports"
        clean_dir.mkdir()
        snap_ex.export_frozen_snapshot(
            self.live, clean_dir, snapshot_name="snapshot-clean",
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        clean_bundle = si.inspect_snapshots_readonly(clean_dir, baseline_dir=self.live)
        self.assertEqual(clean_bundle["OverallStatus"], "EXPORT_ROOT_VERIFIED_OK")
        self.assertEqual(clean_bundle["VerifiedCount"], 1)

    def test_scan_budget_overflow_and_case_collision(self):
        with mock.patch.object(si, "MAX_SCAN_ENTRIES", 2):
            for idx in range(3):
                (self.exports / f"item-{idx}.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(si.SnapshotInspectorError) as ctx:
                si.inspect_snapshots_readonly(self.exports, baseline_dir=self.live)
            self.assertIn("上限", str(ctx.exception))

        # Mocked case-collision detection (works cross-OS including Windows/macOS)
        fake_entries = [
            types.SimpleNamespace(name="Snapshot-A", path=str(self.exports / "Snapshot-A")),
            types.SimpleNamespace(name="snapshot-a", path=str(self.exports / "snapshot-a")),
        ]

        class FakeScanCtx:
            def __enter__(self_inner):
                return iter(fake_entries)

            def __exit__(self_inner, *a):
                return False

        with mock.patch.object(si.os, "scandir", return_value=FakeScanCtx()):
            coll_bundle = si.inspect_snapshots_readonly(self.exports, baseline_dir=self.live)
        self.assertEqual(coll_bundle["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(coll_bundle["VerifiedCount"], 0)
        self.assertEqual(coll_bundle["Issues"][0]["Kind"], "CASE_COLLISION")

        # Invalid blank paths rejected
        with self.assertRaises(si.SnapshotInspectorError):
            si.inspect_snapshots_readonly("   ", baseline_dir=self.live)
        with self.assertRaises(si.SnapshotInspectorError):
            si.inspect_snapshots_readonly(self.exports, baseline_dir="")

    def test_compare_frozen_snapshots_live_pair_truncation_lock_and_tamper(self):
        self._init_journal()
        snap_g0 = Path(self._export(name="snapshot-g0")["SnapshotDirectory"])
        self._commit_generation(1)
        snap_g1 = Path(self._export(name="snapshot-g1")["SnapshotDirectory"])

        # Identical against live
        diff_same = si.compare_frozen_snapshots(
            snap_g1, base_tree=self.live / TREE_NAME, base_class=self.live / CLASS_NAME,
        )
        self.assertTrue(diff_same["Identical"])
        self.assertEqual(diff_same["TargetKind"], "LIVE_BASELINE")
        self.assertFalse(diff_same["FilesModified"])
        self.assertFalse(diff_same["LockFileCreated"])
        self.assertIn("位元組完全相同", si.format_snapshot_diff_text(diff_same))

        # Different against live (g0 -> g1 live)
        diff_live = si.compare_frozen_snapshots(
            snap_g0, base_tree=self.live / TREE_NAME, base_class=self.live / CLASS_NAME,
        )
        self.assertFalse(diff_live["Identical"])
        self.assertEqual(diff_live["TopicTreeDiff"]["NewNodes"], ["N1"])
        self.assertEqual([c["ClassLabel"] for c in diff_live["ClassTableDiff"]["AddedClasses"]], ["N1"])

        # Snapshot vs snapshot
        diff_pair = si.compare_frozen_snapshots(snap_g0, target_snapshot_dir=snap_g1)
        self.assertEqual(diff_pair["TargetKind"], "FROZEN_SNAPSHOT")
        self.assertEqual(diff_pair["TopicTreeDiff"]["NewNodes"], ["N1"])
        self.assertIn("新增節點", si.format_snapshot_diff_text(diff_pair))

        # Truncation message
        big_diff = {
            **diff_pair,
            "TopicTreeDiff": {
                **diff_pair["TopicTreeDiff"],
                "NewNodes": [f"N{i}" for i in range(5)],
            },
        }
        self.assertIn("尚餘 3 筆未展開", si.format_snapshot_diff_text(big_diff, max_items=2))

        # Busy writer lock blocks live-baseline diff
        with pair_writer_lock(self.live):
            with self.assertRaises(si.SnapshotInspectorError) as ctx:
                si.compare_frozen_snapshots(
                    snap_g0, base_tree=self.live / TREE_NAME, base_class=self.live / CLASS_NAME,
                )
            self.assertIn("鎖", str(ctx.exception))

        # Tampered snapshot rejected
        bad_snap = Path(self._export(name="snapshot-tampered")["SnapshotDirectory"])
        (bad_snap / TREE_NAME).write_bytes(b"tampered")
        with self.assertRaises(si.SnapshotInspectorError):
            si.compare_frozen_snapshots(bad_snap, target_snapshot_dir=snap_g1)
        with self.assertRaises(si.SnapshotInspectorError):
            si.compare_frozen_snapshots(snap_g0, target_snapshot_dir=bad_snap)

        # Symlink snapshot dir rejected when supported
        sym_snap = self.root / "sym_snap"
        try:
            sym_snap.symlink_to(snap_g0, target_is_directory=True)
        except OSError:
            pass
        else:
            with self.assertRaises(si.SnapshotInspectorError):
                si.compare_frozen_snapshots(sym_snap, target_snapshot_dir=snap_g1)
            with self.assertRaises(si.SnapshotInspectorError):
                si.inspect_snapshots_readonly(sym_snap, baseline_dir=self.live)

    def test_workers_and_cli_encoding_safety(self):
        self._init_journal()
        snap_g0 = Path(self._export(name="snapshot-g0")["SnapshotDirectory"])
        self._commit_generation(1)
        snap_g1 = Path(self._export(name="snapshot-g1")["SnapshotDirectory"])

        # Workers
        q = Queue()
        si.run_snapshot_inspect_worker({"target_dir": self.exports, "baseline_dir": self.live}, q)
        kind, payload = q.get_nowait()
        self.assertEqual(kind, "inspect_result")
        self.assertEqual(payload["VerifiedCount"], 2)

        q_err = Queue()
        si.run_snapshot_inspect_worker({"target_dir": self.root / "missing"}, q_err)
        kind, err_msg = q_err.get_nowait()
        self.assertEqual(kind, "inspect_error")
        self.assertIn("SnapshotInspectorError", err_msg)

        q_diff = Queue()
        si.run_snapshot_diff_worker(
            {"source_snapshot_dir": snap_g0, "target_snapshot_dir": snap_g1}, q_diff,
        )
        kind, d_payload = q_diff.get_nowait()
        self.assertEqual(kind, "diff_result")
        self.assertFalse(d_payload["Identical"])

        q_derr = Queue()
        si.run_snapshot_diff_worker({"source_snapshot_dir": self.root / "missing"}, q_derr)
        kind, d_err = q_derr.get_nowait()
        self.assertEqual(kind, "diff_error")
        self.assertIn("SnapshotInspectorError", d_err)

        # CLI JSON output
        out_json = io.StringIO()
        with redirect_stdout(out_json):
            rc = si.main(["--target", str(self.exports), "--baseline-dir", str(self.live)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out_json.getvalue())["OverallStatus"], "EXPORT_ROOT_VERIFIED_OK")

        # CLI --summary & diffs on strict cp950 and cp1252
        for enc in ("cp950", "cp1252"):
            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding=enc, errors="strict")
            with redirect_stdout(stream):
                rc = si.main([
                    "--target", str(self.exports), "--baseline-dir", str(self.live), "--summary",
                ])
            stream.flush()
            self.assertEqual(rc, 0)
            self.assertIn("EXPORT_ROOT_VERIFIED_OK", buf.getvalue().decode(enc))

            live_buf = io.BytesIO()
            live_stream = io.TextIOWrapper(live_buf, encoding=enc, errors="strict")
            with redirect_stdout(live_stream):
                rc = si.main([
                    "--target", str(snap_g0), "--baseline-dir", str(self.live),
                    "--diff-live", "--summary",
                ])
            live_stream.flush()
            self.assertEqual(rc, 0)
            self.assertIn("N1", live_buf.getvalue().decode(enc))

            pair_buf = io.BytesIO()
            pair_stream = io.TextIOWrapper(pair_buf, encoding=enc, errors="strict")
            with redirect_stdout(pair_stream):
                rc = si.main([
                    "--target", str(snap_g0), "--against-snapshot", str(snap_g1), "--summary",
                ])
            pair_stream.flush()
            self.assertEqual(rc, 0)
            self.assertIn("N1", pair_buf.getvalue().decode(enc))

            err_buf = io.BytesIO()
            err_stream = io.TextIOWrapper(err_buf, encoding=enc, errors="strict")
            with redirect_stderr(err_stream), self.assertRaises(SystemExit) as cm:
                si.main(["--target", str(self.root / "missing")])
            err_stream.flush()
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("ERROR:", err_buf.getvalue().decode(enc))

        # Mutually exclusive flags rejected
        err_excl = io.StringIO()
        with redirect_stderr(err_excl), self.assertRaises(SystemExit) as cm2:
            si.main(["--target", str(snap_g0), "--diff-live", "--against-snapshot", str(snap_g1)])
        self.assertEqual(cm2.exception.code, 2)

    def test_gui_window_text_state_selection_picker_closed_guard_and_errors(self):
        created_texts = []
        created_buttons = {}
        created_vars = []
        after_callbacks = []
        tv_ref = []
        win_alive = [True]
        picker_value = [str(self.exports)]
        close_in_picker = [False]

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
            def delete(self, iid):
                self.rows.pop(iid, None)
                self._sel = tuple(x for x in self._sel if x != iid)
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
            def winfo_exists(self): return win_alive[0]
            def after(self, _ms, cb): after_callbacks.append(cb)
            def protocol(self, *a): pass
            def destroy(self): win_alive[0] = False

        def fake_askdirectory(**k):
            if close_in_picker[0]:
                win_alive[0] = False
            return picker_value[0]

        fake_tk = types.SimpleNamespace(Toplevel=FakeToplevel, StringVar=FakeVar, Text=FakeText)
        fake_ttk = types.SimpleNamespace(
            Frame=FakeWidget, LabelFrame=FakeWidget, Scrollbar=FakeWidget,
            Button=FakeWidget, Progressbar=FakeWidget, Label=FakeWidget,
            Notebook=FakeWidget, Treeview=FakeTreeview,
        )
        fake_tk.ttk = fake_ttk
        fake_tk.filedialog = types.SimpleNamespace(askdirectory=fake_askdirectory)

        with mock.patch.dict(sys.modules, {
            "tkinter": fake_tk,
            "tkinter.ttk": fake_ttk,
            "tkinter.filedialog": fake_tk.filedialog,
        }), mock.patch.object(si, "get_dpi_scale", return_value=1.0), \
             mock.patch.object(si, "apply_scaled_window_bounds"), \
             mock.patch.object(si, "configure_readonly_copyable_text", return_value=lambda: None), \
             mock.patch.object(si, "run_snapshot_inspect_worker") as inspect_worker, \
             mock.patch.object(si, "run_snapshot_diff_worker") as diff_worker:

            si.open_snapshot_inspector_window(object(), baseline_dir=self.live)
            inspect_worker.assert_not_called()
            self.assertIn("尚未選擇", created_vars[0].value)

            # Pick directory triggers inspect
            created_buttons["選擇快照／匯出目錄…"].command()
            inspect_worker.assert_called_once()
            results_q = inspect_worker.call_args[0][1]
            s1, s2 = str(self.exports / "snapshot-1"), str(self.exports / "snapshot-2")
            results_q.put(("inspect_result", {
                "InspectionScope": "EXPORT_ROOT",
                "OverallStatus": "EXPORT_ROOT_VERIFIED_OK",
                "TargetDirectory": str(self.exports),
                "BaselineDirectory": str(self.live),
                "LivePair": {"VersionId": "1" * 64, "TreeBytes": 100, "ClassBytes": 50},
                "VerifiedCount": 2,
                "Snapshots": [
                    {
                        "Name": "snapshot-1", "SnapshotDirectory": s1,
                        "SnapshotId": "a" * 64, "VersionId": "1" * 64,
                        "Source": "COMMITTED_JOURNAL_PAIR", "Generation": 1,
                        "TreeBytes": 100, "TreeSha256": "c" * 64,
                        "ClassBytes": 50, "ClassSha256": "d" * 64,
                        "MatchesLiveBaseline": True, "RoleLabel": "已提交快照／吻合現行雙表",
                    },
                    {
                        "Name": "snapshot-2", "SnapshotDirectory": s2,
                        "SnapshotId": "b" * 64, "VersionId": "2" * 64,
                        "Source": "COMMITTED_JOURNAL_PAIR", "Generation": 0,
                        "TreeBytes": 90, "TreeSha256": "e" * 64,
                        "ClassBytes": 40, "ClassSha256": "f" * 64,
                        "MatchesLiveBaseline": False, "RoleLabel": "已提交快照",
                    },
                ],
                "Issues": [],
                "UnrecognizedEntries": [],
            }))
            after_callbacks.pop(0)()

            # 1. Text widgets NEVER transition to disabled
            for txt in created_texts:
                self.assertNotIn("disabled", txt.state_history)

            tv = tv_ref[0]
            diff_live_btn = created_buttons["與現行基準比對差異（唯讀）"]
            diff_pair_btn = created_buttons["比對所選兩快照（唯讀）"]
            refresh_btn = created_buttons["重新驗證（唯讀）"]
            self.assertEqual(refresh_btn.state, "normal")
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 2. Selecting 1 row enables live diff only
            tv._sel = (s1,)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(diff_live_btn.state, "normal")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 3. Selecting 2 rows enables pair diff only
            tv._sel = (s1, s2)
            tv._bound["<<TreeviewSelect>>"]()
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "normal")

            # 4. diff_error isolates message to diff tab without clearing valid summary/treeview
            summary_before = created_texts[0].content
            diff_pair_btn.command()
            diff_worker.assert_called_once()
            results_q.put(("diff_error", "SnapshotInspectorError: bad diff"))
            after_callbacks.pop(0)()
            self.assertEqual(created_texts[0].content, summary_before)
            self.assertIn("bad diff", created_texts[2].content)
            self.assertEqual(len(tv.rows), 2)

            # 5. inspect_error clears stale treeview & tabs and disables diff buttons
            refresh_btn.command()
            results_q.put(("inspect_error", "SnapshotInspectorError: missing dir"))
            after_callbacks.pop(0)()
            self.assertIn("missing dir", created_texts[0].content)
            self.assertEqual(created_texts[1].content, "")
            self.assertEqual(created_texts[2].content, "")
            self.assertEqual(created_texts[3].content, "")
            self.assertEqual(len(tv.rows), 0)
            self.assertEqual(diff_live_btn.state, "disabled")
            self.assertEqual(diff_pair_btn.state, "disabled")

            # 6. Post-picker closed-window guard does not launch inspect worker
            inspect_worker.reset_mock()
            close_in_picker[0] = True
            created_buttons["選擇快照／匯出目錄…"].command()
            inspect_worker.assert_not_called()

    def test_incomplete_snapshots_and_explicit_inspect_modes(self):
        # 1. Default snapshot-* dir missing snapshot-manifest.json fails closed directly
        default_dir = Path(self._export(name="snapshot-missing-manifest", fallback=True)["SnapshotDirectory"])
        (default_dir / snap_ex.SNAPSHOT_MANIFEST_NAME).unlink()
        res_default = si.inspect_snapshots_readonly(default_dir, baseline_dir=self.live)
        self.assertEqual(res_default["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(res_default["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(res_default["VerifiedCount"], 0)
        self.assertEqual(res_default["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")

        # 2. Custom-named snapshot missing manifest fails closed both directly and from parent
        custom_dir = Path(self._export(name="custom-snap", fallback=True)["SnapshotDirectory"])
        (custom_dir / snap_ex.SNAPSHOT_MANIFEST_NAME).unlink()
        res_custom_direct = si.inspect_snapshots_readonly(custom_dir, baseline_dir=self.live)
        self.assertEqual(res_custom_direct["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(res_custom_direct["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(res_custom_direct["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")

        res_parent = si.inspect_snapshots_readonly(self.exports, baseline_dir=self.live)
        self.assertEqual(res_parent["InspectionScope"], "EXPORT_ROOT")
        self.assertEqual(res_parent["OverallStatus"], "ISSUES_DETECTED")
        failed_names = {
            i["Name"] for i in res_parent["Issues"]
            if i["Kind"] == "SNAPSHOT_VERIFICATION_FAILED"
        }
        self.assertIn("snapshot-missing-manifest", failed_names)
        self.assertIn("custom-snap", failed_names)

        # 3. Empty snapshot-wiped/ dir treated as SINGLE_SNAPSHOT failure
        wiped = self.root / "snapshot-wiped"
        wiped.mkdir()
        res_wiped = si.inspect_snapshots_readonly(wiped, baseline_dir=self.live)
        self.assertEqual(res_wiped["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(res_wiped["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(res_wiped["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")

        # 4. Export root named snapshot-exports/ containing a valid child snapshot stays EXPORT_ROOT
        named_root = self.root / "snapshot-exports"
        named_root.mkdir()
        snap_ex.export_frozen_snapshot(
            self.live, named_root, snapshot_name="snapshot-valid",
            allow_uninitialized_fallback=True,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )
        res_named_root = si.inspect_snapshots_readonly(named_root, baseline_dir=self.live)
        self.assertEqual(res_named_root["InspectionScope"], "EXPORT_ROOT")
        self.assertEqual(res_named_root["OverallStatus"], "EXPORT_ROOT_VERIFIED_OK")
        self.assertEqual(res_named_root["VerifiedCount"], 1)

        # 5. Explicit mode="single", mode="export_root", and invalid mode
        empty_any = self.root / "empty-any"
        empty_any.mkdir()
        res_force_single = si.inspect_snapshots_readonly(
            empty_any, baseline_dir=self.live, mode="single",
        )
        self.assertEqual(res_force_single["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(res_force_single["OverallStatus"], "ISSUES_DETECTED")
        self.assertEqual(res_force_single["Issues"][0]["Kind"], "SNAPSHOT_VERIFICATION_FAILED")

        valid_snap = Path(self._export(name="snapshot-mode-test", fallback=True)["SnapshotDirectory"])
        res_force_root = si.inspect_snapshots_readonly(
            valid_snap, baseline_dir=self.live, mode="export_root",
        )
        self.assertEqual(res_force_root["InspectionScope"], "EXPORT_ROOT")

        with self.assertRaises(si.SnapshotInspectorError):
            si.inspect_snapshots_readonly(valid_snap, baseline_dir=self.live, mode="bad")

        # 6. CLI --mode single / export_root and mutual exclusion with diff flags
        out_single = io.StringIO()
        with redirect_stdout(out_single):
            rc = si.main(["--target", str(empty_any), "--baseline-dir", str(self.live), "--mode", "single"])
        self.assertEqual(rc, 0)
        parsed_single = json.loads(out_single.getvalue())
        self.assertEqual(parsed_single["InspectionScope"], "SINGLE_SNAPSHOT")
        self.assertEqual(parsed_single["OverallStatus"], "ISSUES_DETECTED")

        out_root = io.StringIO()
        with redirect_stdout(out_root):
            rc = si.main(["--target", str(valid_snap), "--baseline-dir", str(self.live), "--mode", "export_root"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out_root.getvalue())["InspectionScope"], "EXPORT_ROOT")

        err_buf = io.StringIO()
        with redirect_stderr(err_buf), self.assertRaises(SystemExit) as cm:
            si.main(["--target", str(valid_snap), "--mode", "export_root", "--diff-live"])
        self.assertEqual(cm.exception.code, 2)

