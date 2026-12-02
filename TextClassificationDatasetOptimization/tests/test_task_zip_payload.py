import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from taxonomy_review import task_zip_plan as plan


class ZipPayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [self.root / f"{n}.zip" for n in range(3)]
        self.stage1 = {"bundle/新增邊.csv": b"candidate contents",
                       "bundle/links/#T#[A]/url.txt": b"https://example.invalid/"}
        self.stage2 = {"#T#[A]/raw.txt": b"original body"}
        self.stage3 = {"#T#[A]/clean.txt": "已清整正文".encode("utf-8"),
                       "文本清校處理紀錄.csv": b"record"}

    def write(self):
        for path, members in zip(self.paths, (self.stage1, self.stage2, self.stage3)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
                for name, content in members.items():
                    z.writestr(name, content)

    def test_verified_candidates_and_archive_hashes_no_disk_changes(self):
        self.write()
        before = {p: p.read_bytes() for p in self.paths}
        report, candidates = plan.verify_three_stage(*self.paths)
        self.assertTrue(report["PayloadIntegrityVerified"])
        self.assertFalse(report["SameTaskVerified"])
        self.assertFalse(report["TaxonomyCompatibilityVerified"])
        self.assertFalse(report["TrainingManifestRequired"])
        self.assertFalse(report["FilesModified"])
        self.assertEqual(candidates, {"新增邊.csv": b"candidate contents"})
        self.assertEqual(report["CandidateSha256"]["新增邊.csv"],
                         hashlib.sha256(b"candidate contents").hexdigest())
        for i, path in enumerate(self.paths, 1):
            self.assertEqual(report["ArchiveVerification"][f"Stage{i}"]["ArchiveSha256"],
                             hashlib.sha256(before[path]).hexdigest())
        self.assertEqual(before, {p: p.read_bytes() for p in self.paths})
        self.assertEqual(set(self.root.iterdir()), set(self.paths))

    def test_crc_failure_in_excluded_link_is_not_ignored(self):
        self.write()
        data = self.paths[0].read_bytes()
        self.assertEqual(data.count(b"https://example.invalid/"), 1)
        self.paths[0].write_bytes(data.replace(b"https://example.invalid/", b"https://example.invalie/"))
        self.assertFalse(plan.plan_three_stage(*self.paths)["PayloadIntegrityVerified"])
        with self.assertRaisesRegex(plan.ImportPlanError, "CRC"):
            plan.verify_three_stage(*self.paths)

    def test_raw_zip_crc_failure(self):
        self.write()
        data = self.paths[1].read_bytes()
        self.paths[1].write_bytes(data.replace(b"original body", b"corrupt! body"))
        with self.assertRaises(plan.ImportPlanError):
            plan.verify_three_stage(*self.paths)

    def test_cleaned_text_encoding_empty_and_nul(self):
        for body in (b"\xff", b" \r\n", b"hello\x00world"):
            with self.subTest(body=body):
                self.stage3["#T#[A]/clean.txt"] = body
                self.write()
                with self.assertRaises(plan.ImportPlanError):
                    plan.verify_three_stage(*self.paths)

    def test_incremental_utf8_decoder_accepts_split_character(self):
        self.write()
        with mock.patch.object(plan, "READ_CHUNK", 2):
            report, _ = plan.verify_three_stage(*self.paths)
        self.assertTrue(report["PayloadIntegrityVerified"])

    def test_candidate_limit_and_compressed_archive_limit(self):
        self.write()
        with mock.patch.object(plan, "MAX_CANDIDATE_BYTES", 2):
            with self.assertRaisesRegex(plan.ImportPlanError, "candidate CSV exceeds"):
                plan.verify_three_stage(*self.paths)
        with mock.patch.object(plan, "MAX_ARCHIVE_BYTES", 10):
            with self.assertRaisesRegex(plan.ImportPlanError, "compressed archive exceeds"):
                plan.verify_three_stage(*self.paths)

    def test_archive_change_detection(self):
        self.write()
        original = plan._archive_hash
        count = 0

        def changed(handle):
            nonlocal count
            count += 1
            value = original(handle)
            return "0" * 64 if count == 4 else value

        with mock.patch.object(plan, "_archive_hash", side_effect=changed):
            with self.assertRaisesRegex(plan.ImportPlanError, "changed during verification"):
                plan.verify_three_stage(*self.paths)
