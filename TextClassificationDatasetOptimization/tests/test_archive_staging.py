import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

from taxonomy_review import archive_staging as staging
from taxonomy_review.archive_path_preview import plan_archive_paths


class ArchiveStagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.scratch, self.archive, self.scan = [self.base / p for p in ("scratch", "archive", "scan")]
        for p in (self.scratch, self.archive, self.scan):
            p.mkdir()
        self.sources = [self.base / f"{n}.zip" for n in range(3)]
        self.first = {"新增邊.csv": b"candidate", "report.md": b"report",
                      "文本元素據連結檔案/index.txt": b"link index",
                      "文本元素據連結檔案/#T#[A]/url.txt": b"url",
                      "other/#T#[A]/url.txt": b"url"}
        self.raw = {"#T#[A]/raw.txt": b"original"}
        self.clean = {"#T#[A]/clean.txt": "正文".encode(),
                      "文本清校處理紀錄.csv": b"legacy record"}
        self.write()

    def write(self):
        for path, files in zip(self.sources, (self.first, self.raw, self.clean)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
        self.hashes = {f"Stage{i}": hashlib.sha256(p.read_bytes()).hexdigest()
                       for i, p in enumerate(self.sources, 1)}
        self.plan = plan_archive_paths(*self.sources, "金融", "主題", "20261130", self.archive)

    def stage(self, **overrides):
        args = dict(domain="金融", topic="主題", task_date="20261130",
                    expected_archive_hashes=self.hashes,
                    expected_path_preview_id=self.plan["PathPreviewId"],
                    staging_root=self.scratch, training_scan_roots=[self.scan],
                    archive_root=self.archive)
        args.update(overrides)
        return staging.stage_task_archives(*self.sources, **args)

    def test_materialized_layout_and_exact_raw_zip_then_cleanup(self):
        originals = [p.read_bytes() for p in self.sources]
        with self.stage() as report:
            path = Path(report["StagedTaskDirectory"])
            a, b, c = [Path(s["StagedPath"]) for s in report["Stages"]]
            self.assertEqual({p.name for p in a.iterdir()}, {"新增邊.csv", "report.md"})
            self.assertEqual(report["Stages"][0]["ExcludedFiles"], 3)
            self.assertEqual(b.read_bytes(), originals[1])
            self.assertEqual((c / "#T#[A]/clean.txt").read_bytes(), "正文".encode())
            self.assertTrue((c / "文本清校處理紀錄.csv").is_file())
            self.assertFalse(report["Published"])
            self.assertFalse(report["Approved"])
            self.assertFalse(report["FormalFilesModified"])
            self.assertFalse(report["TrainingManifestRequired"])
            self.assertFalse(report["AllScanRootsDiscovered"])
        self.assertFalse(path.exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])
        self.assertEqual(originals, [p.read_bytes() for p in self.sources])

    def test_changed_input_hash_rejected_and_cleanup(self):
        self.sources[1].write_bytes(b"changed")
        with self.assertRaisesRegex(staging.StagingError, "changed since preview"):
            with self.stage():
                self.fail("unexpected materialization")
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_changed_destination_and_existing_task_rejected(self):
        with self.assertRaisesRegex(staging.StagingError, "destination preview changed"):
            with self.stage(task_date="20261201"):
                self.fail("unexpected materialization")
        Path(self.plan["TaskDirectory"]).mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "already exists"):
            with self.stage():
                self.fail("unexpected materialization")

    def test_scan_root_overlap_both_directions_and_missing_list(self):
        nested = self.scan / "inside"
        nested.mkdir()
        for args in ({"staging_root": nested}, {"training_scan_roots": [self.scratch]},
                     {"staging_root": self.base}, {"training_scan_roots": []},
                     {"staging_root": self.archive}):
            with self.subTest(args=args), self.assertRaises(staging.StagingError):
                with self.stage(**args):
                    self.fail("unexpected materialization")

    def test_cleanup_on_extraction_failure(self):
        with patch.object(staging, "_extract", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                with self.stage():
                    self.fail("unexpected materialization")
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_cleanup_on_caller_failure(self):
        with self.assertRaisesRegex(RuntimeError, "caller failure"):
            with self.stage():
                raise RuntimeError("caller failure")
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_unsafe_member_rejected_without_writing_offsite(self):
        self.first["../escape.txt"] = b"escape"
        self.write()
        with self.assertRaises(ValueError):
            with self.stage():
                self.fail("unexpected materialization")
        self.assertFalse((self.base / "escape.txt").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_candidate_in_named_link_container_rejected(self):
        del self.first["新增邊.csv"]
        self.first["文本元素據連結檔案/新增邊.csv"] = b"candidate"
        self.write()
        with self.assertRaisesRegex(staging.StagingError, "candidate CSV inside"):
            with self.stage():
                self.fail("unexpected materialization")
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_invalid_windows_member_names_even_on_posix(self):
        for name in ("report/" + "x"*256 + ".txt", "CONIN$.md", "CON .md"):
            with self.subTest(name=name):
                self.first[name] = b"invalid"
                self.write()
                with self.assertRaises(ValueError):
                    with self.stage():
                        self.fail("unexpected materialization")
                del self.first[name]
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_malformed_zip_cannot_be_staged_even_with_matching_hash(self):
        self.sources[1].write_bytes(b"not a zip")
        self.hashes["Stage2"] = hashlib.sha256(b"not a zip").hexdigest()
        with self.assertRaises(ValueError):
            with self.stage():
                self.fail("unexpected materialization")
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_resolved_source_spelling_does_not_change_reviewed_destination(self):
        # Model Windows short-name expansion / alias resolution independently
        # of runner filesystem configuration.
        actual = self.base / "resolved-source.zip"
        actual.write_bytes(self.sources[0].read_bytes())
        original = staging.zp._input_paths
        calls = 0

        def resolve(*paths):
            nonlocal calls
            calls += 1
            if calls == 1:
                return [actual.resolve(), self.sources[1].resolve(), self.sources[2].resolve()]
            return original(*paths)

        with patch.object(staging.zp, "_input_paths", side_effect=resolve):
            with self.stage() as report:
                self.assertEqual(report["PathPreviewId"], self.plan["PathPreviewId"])
                self.assertEqual(Path(report["Stages"][0]["StagedPath"]).name,
                                 Path(self.plan["Stages"][0]["Destination"]).name)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_strips_single_wrapper_dir_and_preserves_single_label_dir(self):
        s1_wrap = "Stage1_Wrap"
        s3_wrap = "Article_Text_Package_20261222_100107(1)_Cleaned"
        self.first = {f"{s1_wrap}/{k}": v for k, v in self.first.items()}
        self.clean = {f"{s3_wrap}/{k}": v for k, v in self.clean.items()}
        self.write()
        with self.stage() as report:
            a, _, c = [Path(s["StagedPath"]) for s in report["Stages"]]
            self.assertEqual(report["Stages"][0]["StrippedWrapperDir"], s1_wrap)
            self.assertEqual(report["Stages"][0]["ExcludedFiles"], 3)
            self.assertEqual({p.name for p in a.iterdir()}, {"新增邊.csv", "report.md"})
            self.assertEqual(report["Stages"][2]["StrippedWrapperDir"], s3_wrap)
            self.assertFalse((c / s3_wrap).exists())
            self.assertEqual((c / "#T#[A]/clean.txt").read_bytes(), "正文".encode())
            self.assertTrue((c / "文本清校處理紀錄.csv").is_file())

        # Single-category Stage 3 ZIP with all files inside #T#[OnlyLabel]/ preserves label folder
        self.clean = {
            "#T#[OnlyLabel]/clean.txt": "單類別".encode(),
            "#T#[OnlyLabel]/文本清校處理紀錄.csv": b"legacy record",
        }
        self.write()
        with self.stage() as report:
            _, _, c = [Path(s["StagedPath"]) for s in report["Stages"]]
            self.assertIsNone(report["Stages"][2]["StrippedWrapperDir"])
            self.assertEqual((c / "#T#[OnlyLabel]/clean.txt").read_bytes(), "單類別".encode())

