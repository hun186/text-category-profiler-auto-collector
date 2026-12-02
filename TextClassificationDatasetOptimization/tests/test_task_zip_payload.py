import hashlib
import struct
import zlib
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

    def custom_cleaned_archive(self, compressed, declared, *, descriptor=False):
        """Build a normal central directory around arbitrary raw DEFLATE bytes."""
        target = self.paths[2]
        self.write()
        with zipfile.ZipFile(target) as z:
            records = [(i.filename, z.read(i)) for i in z.infolist()]
        local, central = bytearray(), bytearray()
        for name, body in records:
            encoded = name.encode("utf-8")
            offset = len(local)
            flags = 0x800 | (8 if descriptor else 0)
            method = 8
            if name.endswith("clean.txt"):
                stream, expected = compressed, declared
            else:
                comp = zlib.compressobj(wbits=-15)
                stream, expected = comp.compress(body) + comp.flush(), body
            crc = zlib.crc32(expected)
            sizes = (crc, len(stream), len(expected))
            local.extend(struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, flags, method, 0, 0,
                                     *( (0, 0, 0) if descriptor else sizes), len(encoded), 0))
            local.extend(encoded + stream)
            if descriptor:
                local.extend(b"PK\x07\x08" + struct.pack("<III", *sizes))
            central.extend(struct.pack("<4s6H3I5H2I", b"PK\x01\x02", 20, 20, flags,
                                       method, 0, 0, *sizes, len(encoded), 0, 0, 0, 0, 0, offset))
            central.extend(encoded)
        end = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, len(records), len(records),
                          len(central), len(local), 0)
        target.write_bytes(local + central + end)

    def deflate(self, content):
        comp = zlib.compressobj(wbits=-15)
        return comp.compress(content) + comp.flush()

    def test_deflate_hidden_suffix_past_declared_size(self):
        self.custom_cleaned_archive(self.deflate(b"hello\x00hidden"), b"hello")
        with self.assertRaisesRegex(plan.ImportPlanError, "actual uncompressed size"):
            plan.verify_three_stage(*self.paths)

    def test_deflate_missing_end_marker(self):
        self.custom_cleaned_archive(self.deflate(b"hello")[:-1], b"hello")
        with self.assertRaisesRegex(plan.ImportPlanError, "incomplete DEFLATE"):
            plan.verify_three_stage(*self.paths)

    def test_deflate_trailing_bytes(self):
        self.custom_cleaned_archive(self.deflate(b"hello") + b"hidden", b"hello")
        with self.assertRaisesRegex(plan.ImportPlanError, "trailing bytes"):
            plan.verify_three_stage(*self.paths)

    def test_valid_deflate_and_descriptor_small_chunks(self):
        body = ("中文正文" * 300).encode("utf-8")
        for descriptor in (False, True):
            with self.subTest(descriptor=descriptor):
                self.custom_cleaned_archive(self.deflate(body), body, descriptor=descriptor)
                with mock.patch.object(plan, "READ_CHUNK", 7):
                    report, _ = plan.verify_three_stage(*self.paths)
                self.assertTrue(report["PayloadIntegrityVerified"])

    def test_unsupported_compression_fails_closed(self):
        self.write()
        with zipfile.ZipFile(self.paths[2], "w", compression=zipfile.ZIP_BZIP2) as z:
            for name, body in self.stage3.items():
                z.writestr(name, body)
        with self.assertRaisesRegex(plan.ImportPlanError, "unsupported ZIP compression"):
            plan.verify_three_stage(*self.paths)
