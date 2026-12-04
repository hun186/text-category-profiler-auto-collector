import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from taxonomy_review import historical_replay as replay
from taxonomy_review import paired_delta_plan as delta


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class HistoricalReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [self.root / name for name in (
            "first.zip", "Article_Text_Package_20261130_120000.zip",
            "Article_Text_Package_20261130_120000_Cleaned.zip", "tree.csv", "class.csv")]
        self.paths[3].write_bytes(csv_bytes(delta.TREE_HEADERS,
            [("Root", "Old", "20200101", "", "")]))
        self.paths[4].write_bytes(csv_bytes(delta.HEADERS,
            [("Root", "根", "", "historical")]))
        self.stage1 = {
            "新增邊.csv": csv_bytes(delta.TREE_HEADERS,
                [("Old", "PrivateLabel", "20261130", "contains", "private-note")]),
            "links/#T#[PrivateLabel]/source.txt": b"https://example.invalid/",
        }
        self.stage2 = {"#T#[PrivateLabel]/raw.txt": b"private raw content"}
        self.stage3 = {
            "#T#[PrivateLabel]/clean.txt": b"private cleaned content",
            "文本清校處理紀錄.csv": csv_bytes(
                ("原始類別目錄", "原始檔名", "處理動作", "輸出類別目錄",
                 "輸出檔名", "是否切割", "切割片段編號", "是否移動類別"),
                [("#T#[PrivateLabel]", "raw.txt", "保留並清理",
                  "#T#[PrivateLabel]", "clean.txt", "否", "", "否")]),
        }
        self.write()

    def write(self):
        for path, entries in zip(self.paths, (self.stage1, self.stage2, self.stage3)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for name, body in entries.items():
                    z.writestr(name, body)

    def test_real_engine_receipt_is_read_only_and_content_free(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = replay.replay_task(*self.paths)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertTrue(result["InputFingerprintsUnchanged"])
        self.assertTrue(result["PayloadIntegrityVerified"])
        self.assertEqual(result["RawArticleCount"], 1)
        self.assertEqual(result["CleanedArticleCount"], 1)
        self.assertEqual(result["TaxonomyConflictCount"], 0)
        self.assertEqual(result["Status"], "REPLAY_COMPLETED_REVIEW_REQUIRED")
        self.assertFalse(result["Approved"])
        self.assertFalse(result["SameTaskVerified"])
        self.assertFalse(result["TaxonomyCompatibilityVerified"])
        self.assertTrue(result["RequiresBatchConfirmation"])
        encoded = json.dumps(result)
        for private in ("PrivateLabel", "private-note", "raw.txt", "clean.txt", str(self.root)):
            self.assertNotIn(private, encoded)

    def test_taxonomy_conflict_is_not_relabelled_as_approval(self):
        self.stage3["#T#[Unmapped]/clean.txt"] = self.stage3.pop("#T#[PrivateLabel]/clean.txt")
        self.write()
        result = replay.replay_task(*self.paths)
        self.assertEqual(result["EngineStatus"], "REVIEW_CONFLICTS")
        self.assertGreater(result["TaxonomyConflictCount"], 0)
        self.assertEqual(result["MissingCleanedLabelCount"], 1)
        self.assertFalse(result["Approved"])

    def test_changed_input_refuses_receipt(self):
        original = replay.preview_task
        def changed(*args):
            result = original(*args)
            with self.paths[1].open("ab") as stream:
                stream.write(b"changed")
            return result
        with mock.patch.object(replay, "preview_task", side_effect=changed):
            with self.assertRaisesRegex(replay.ReplayError, "fingerprints"):
                replay.replay_task(*self.paths)

    def test_mismatched_engine_hash_refuses_receipt(self):
        original = replay.preview_task
        def changed(*args):
            result = original(*args)
            result["TaxonomyDelta"]["InputSha256"]["base_tree"] = "0" * 64
            return result
        with mock.patch.object(replay, "preview_task", side_effect=changed):
            with self.assertRaisesRegex(replay.ReplayError, "fingerprints"):
                replay.replay_task(*self.paths)

    def test_cli_requires_both_baselines_and_suppresses_failure_payload(self):
        args = [v for pair in zip(("--stage1", "--stage2", "--stage3",
                                 "--base-tree", "--base-class"), map(str, self.paths))
                for v in pair]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            replay.main(args[:-2])
        self.assertEqual(exc.exception.code, 2)
        self.paths[0].write_bytes(b"private broken data")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as exc:
                replay.main(args)
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn(str(self.root), stderr.getvalue())
        self.assertNotIn("private broken data", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
