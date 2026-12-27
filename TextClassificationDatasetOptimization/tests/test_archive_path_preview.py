import tempfile
import unittest
from pathlib import Path

from taxonomy_review.archive_path_preview import ArchivePathError, plan_archive_paths


class ArchivePathPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "ChatGPT提供"
        self.root.mkdir()
        self.sources = [
            self.base / "1. AI_Infrastructure_Debt_Financing_Boom_分類擴增成果.zip",
            self.base / "Article_Text_Package_20261130_165515.zip",
            self.base / "Article_Text_Package_20261130_165515_Cleaned.zip",
        ]
        for path in self.sources:
            path.write_bytes(b"not verified here")

    def preview(self, domain="金融", topic="人工智慧基礎設施債務融資熱潮", day="20261130"):
        before = sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*"))
        r = plan_archive_paths(*self.sources, domain, topic, day, self.root)
        self.assertEqual(before, sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*")))
        self.assertFalse(r["FilesModified"])
        self.assertFalse(r["Approved"])
        self.assertFalse(r["ZipPayloadVerified"])
        self.assertFalse(r["MemberDestinationPathsVerified"])
        self.assertFalse(r["TrainingManifestRequired"])
        return r

    def test_matches_existing_manual_archive_names(self):
        r = self.preview()
        self.assertEqual(Path(r["TaskDirectory"]).relative_to(self.root).parts,
                         ("金融", "人工智慧基礎設施債務融資熱潮", "20261130"))
        self.assertEqual([Path(s["Destination"]).name for s in r["Stages"]], [
            "1. AI_Infrastructure_Debt_Financing_Boom_分類擴增成果_解壓_除去文本元素據連結檔案",
            "2. Article_Text_Package_20261130_165515_爬文結果.zip",
            "3. Article_Text_Package_20261130_165515_Cleaned_清整結果",
        ])
        self.assertEqual(r["Stages"][1]["Action"], "COPY_ORIGINAL_ZIP_UNEXTRACTED")

    def test_existing_domain_topic_allowed_but_date_never_overwritten(self):
        topic = self.root / "金融" / "主題"
        topic.mkdir(parents=True)
        r = self.preview(topic="主題")
        Path(r["TaskDirectory"]).mkdir()
        with self.assertRaisesRegex(ArchivePathError, "already exists"):
            self.preview(topic="主題")

    def test_case_collision(self):
        (self.root / "Finance").mkdir()
        with self.assertRaisesRegex(ArchivePathError, "case-insensitive"):
            self.preview(domain="finance")

    def test_invalid_windows_components_and_label_ancestor(self):
        for value in ("../escape", "C:foo", "a/b", "a\\b", "CON.txt",
                      "LPT¹", "CONIN$", "trailing.", " trailing", "x#T#[A]", "x"*256):
            with self.subTest(value=value), self.assertRaises(ArchivePathError):
                self.preview(domain=value)

    def test_date_validation(self):
        for day in ("2026-11-30", "20260229", "20261301", "00000000"):
            with self.subTest(day=day), self.assertRaises(ArchivePathError):
                self.preview(day=day)
        self.preview(day="20280229")

    def test_existing_non_directory_rejected(self):
        (self.root / "金融").touch()
        with self.assertRaisesRegex(ArchivePathError, "not a plain directory"):
            self.preview()

    def test_existing_link_rejected(self):
        destination = self.base / "outside"
        destination.mkdir()
        try:
            (self.root / "金融").symlink_to(destination, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable on this runner")
        with self.assertRaisesRegex(ArchivePathError, "not a plain directory"):
            self.preview()

    def test_stage_prefix_and_suffix_idempotent(self):
        raw = self.base / "2. Raw_爬文結果.zip"
        clean = self.base / "3. Clean_清整結果.zip"
        raw.touch()
        clean.touch()
        self.sources[1:] = [raw, clean]
        r = self.preview()
        self.assertEqual(Path(r["Stages"][1]["Destination"]).name, raw.name)
        self.assertEqual(Path(r["Stages"][2]["Destination"]).name, clean.stem)
        self.sources[2] = self.base / "2. Wrong.zip"
        self.sources[2].touch()
        with self.assertRaisesRegex(ArchivePathError, "stage prefix"):
            self.preview()

    def test_duplicate_input_rejected(self):
        self.sources[2] = self.sources[1]
        with self.assertRaisesRegex(ArchivePathError, "distinct"):
            self.preview()

    def test_path_preview_identity_binds_destination_not_payload(self):
        a = self.preview()
        self.assertEqual(a["PathPreviewId"], self.preview()["PathPreviewId"])
        self.assertNotEqual(a["PathPreviewId"], self.preview(day="20261201")["PathPreviewId"])
        self.sources[0].write_bytes(b"changed")
        self.assertEqual(a["PathPreviewId"], self.preview()["PathPreviewId"])
        self.assertFalse(a["SourceHashesBound"])

    def test_archive_root_with_label_marker_rejected(self):
        bad = self.base / "#T#[A]" / "archive"
        bad.mkdir(parents=True)
        with self.assertRaises(ArchivePathError):
            plan_archive_paths(*self.sources, "金融", "主題", "20261130", bad)


class MemberDestinationVerificationTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        import zipfile
        self._hashlib = hashlib
        self._zipfile = zipfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "ChatGPT提供"
        self.root.mkdir()
        self.s1 = self.base / "1. Task_分類擴增成果.zip"
        self.s2 = self.base / "2. Task_爬文結果.zip"
        self.s3 = self.base / "3. Task_清整結果.zip"

    def write_zip(self, path, files):
        with self._zipfile.ZipFile(path, "w", compression=self._zipfile.ZIP_STORED) as zf:
            for name, content in files.items():
                zf.writestr(name, content)

    def make_valid_zips(self, *, extra_stage1=None, extra_stage3=None):
        s1_files = {
            "新增邊.csv": b"#\xe6\xaf\x8d\xe9\xa1\x9e\xe5\x88\xa5,\xe5\xad\x90\xe9\xa1\x9e\xe5\x88\xa5,\xe6\x97\xa5\xe6\x9c\x9f,\xe9\x97\x9c\xe4\xbf\x82,\xe5\x82\x99\xe8\xa8\xbb\r\nA,B,20261203,contains,AI\xe6\x96\xb0\xe5\xa2\x9e\r\n",
            "report.md": b"summary",
            "文本元素據連結檔案/index.txt": b"excluded index",
            "文本元素據連結檔案/#T#[B]/url.txt": b"excluded url",
        }
        if extra_stage1:
            s1_files.update(extra_stage1)
        s2_files = {"#T#[B]/raw.txt": b"raw text"}
        s3_files = {
            "#T#[B]/clean.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"log",
        }
        if extra_stage3:
            s3_files.update(extra_stage3)
        self.write_zip(self.s1, s1_files)
        self.write_zip(self.s2, s2_files)
        self.write_zip(self.s3, s3_files)
        return {
            f"Stage{i}": self._hashlib.sha256(p.read_bytes()).hexdigest()
            for i, p in enumerate((self.s1, self.s2, self.s3), 1)
        }

    def test_verifies_member_destinations_excludes_stage1_links_and_binds_hashes(self):
        from taxonomy_review.archive_path_preview import verify_member_destinations

        hashes = self.make_valid_zips()
        before = sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*"))
        res = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
            expected_archive_hashes=hashes, zip_payload_verified=True,
        )
        self.assertEqual(before, sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*")))
        self.assertTrue(res["MemberDestinationPathsVerified"])
        self.assertTrue(res["SourceHashesBound"])
        self.assertTrue(res["ZipPayloadVerified"])
        self.assertFalse(res["FilesModified"])
        self.assertFalse(res["Approved"])
        self.assertEqual(res["SourceArchiveSha256"], hashes)
        self.assertEqual(res["MemberSummary"]["Stage1KeptFiles"], 2)
        self.assertEqual(res["MemberSummary"]["Stage1ExcludedFiles"], 2)
        self.assertEqual(res["MemberSummary"]["Stage3ExtractedFiles"], 2)
        self.assertEqual(len(res["MemberDestinationPreviewId"]), 64)

        # Hash mismatch and zip_payload_verified without hashes fail closed.
        with self.assertRaisesRegex(ArchivePathError, "hash mismatch"):
            verify_member_destinations(
                self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
                expected_archive_hashes={**hashes, "Stage1": "0" * 64},
            )
        with self.assertRaisesRegex(ArchivePathError, "expected_archive_hashes"):
            verify_member_destinations(
                self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
                zip_payload_verified=True,
            )

    def test_long_member_destination_emits_warning_and_bad_segments_rejected(self):
        from taxonomy_review.archive_path_preview import verify_member_destinations

        # Deep valid Stage 3 member exceeding 240 UTF-16 units triggers long-path warning.
        self.make_valid_zips(extra_stage3={f"#T#[B]/{'a' * 120}/{'b' * 120}.txt": b"long path ok"})
        res = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
        )
        self.assertIn("LONG_PATH_SUPPORT_REQUIRED_FOR_MEMBER_DESTINATIONS", res["Warnings"])
        self.assertGreater(res["MemberSummary"]["LongPathMemberCount"], 0)
        self.assertGreater(res["MemberSummary"]["MaxDestinationUtf16Units"], 240)

        # Windows reserved stem with trailing space before extension fails closed.
        self.make_valid_zips(extra_stage3={"#T#[B]/CON .txt": b"bad device"})
        with self.assertRaisesRegex(ArchivePathError, "unsafe Windows"):
            verify_member_destinations(
                self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
            )

        # Stage 1 kept file containing '#T#[' in filename fails closed.
        self.make_valid_zips(extra_stage1={"note_#T#[B].md": b"bad label in filename"})
        with self.assertRaisesRegex(ArchivePathError, "label marker"):
            verify_member_destinations(
                self.s1, self.s2, self.s3, "金融", "主題", "20261203", self.root,
            )

    def test_strips_single_wrapper_dir_and_preserves_label_and_link_roots(self):
        from taxonomy_review.archive_path_preview import verify_member_destinations

        s1_wrap = "Stage1_Wrapped"
        s3_wrap = "Article_Text_Package_20261222_100107(1)_Cleaned"
        s1_flat = {
            "新增邊.csv": b"#\xe6\xaf\x8d\xe9\xa1\x9e\xe5\x88\xa5,\xe5\xad\x90\xe9\xa1\x9e\xe5\x88\xa5,\xe6\x97\xa5\xe6\x9c\x9f,\xe9\x97\x9c\xe4\xbf\x82,\xe5\x82\x99\xe8\xa8\xbb\r\nA,B,20261222,contains,AI\xe6\x96\xb0\xe5\xa2\x9e\r\n",
            "report.md": b"summary",
            "文本元素據連結檔案/index.txt": b"excluded index",
            "文本元素據連結檔案/#T#[B]/url.txt": b"excluded url",
        }
        s3_flat = {
            "#T#[B]/clean.txt": "清整正文".encode("utf-8"),
            "文本清校處理紀錄.csv": b"log",
        }
        s2_files = {"#T#[B]/raw.txt": b"raw text"}

        # 1. Wrapped Stage 1 & Stage 3 report stripped wrapper dirs and match flattened lengths
        self.write_zip(self.s1, {f"{s1_wrap}/{k}": v for k, v in s1_flat.items()})
        self.write_zip(self.s2, s2_files)
        self.write_zip(self.s3, {f"{s3_wrap}/{k}": v for k, v in s3_flat.items()})
        res_wrapped = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261222", self.root,
        )
        self.assertEqual(res_wrapped["MemberSummary"]["Stage1StrippedWrapperDir"], s1_wrap)
        self.assertEqual(res_wrapped["MemberSummary"]["Stage3StrippedWrapperDir"], s3_wrap)
        self.assertEqual(res_wrapped["MemberSummary"]["Stage1KeptFiles"], 2)
        self.assertEqual(res_wrapped["MemberSummary"]["Stage1ExcludedFiles"], 2)
        self.assertEqual(res_wrapped["MemberSummary"]["Stage3ExtractedFiles"], 2)

        # Verify MaxDestinationUtf16Units matches the exact unwrapped archive layout
        self.write_zip(self.s1, s1_flat)
        self.write_zip(self.s3, s3_flat)
        res_flat = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261222", self.root,
        )
        self.assertIsNone(res_flat["MemberSummary"]["Stage1StrippedWrapperDir"])
        self.assertIsNone(res_flat["MemberSummary"]["Stage3StrippedWrapperDir"])
        self.assertEqual(
            res_wrapped["MemberSummary"]["MaxDestinationUtf16Units"],
            res_flat["MemberSummary"]["MaxDestinationUtf16Units"],
        )

        # 2. Single-category Stage 3 ZIP with only #T#[OnlyLabel]/... NEVER strips label dir
        from taxonomy_review.archive_path_preview import LINK_CONTAINER, _single_wrapper_prefix
        self.assertIsNone(_single_wrapper_prefix([("#T#[OnlyLabel]", "clean.txt")]))
        self.assertIsNone(_single_wrapper_prefix([(LINK_CONTAINER, "index.txt")]))
        self.write_zip(self.s3, {
            "#T#[OnlyLabel]/clean.txt": "單類別".encode("utf-8"),
            "#T#[OnlyLabel]/文本清校處理紀錄.csv": b"log",
        })
        res_single_label = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261222", self.root,
        )
        self.assertIsNone(res_single_label["MemberSummary"]["Stage3StrippedWrapperDir"])

        # 3. Stage 1 ZIP with sub/新增邊.csv + root 文本元素據連結檔案/... does NOT strip sub/
        self.write_zip(self.s1, {
            "sub/新增邊.csv": s1_flat["新增邊.csv"],
            "文本元素據連結檔案/#T#[B]/url.txt": b"excluded url",
        })
        self.write_zip(self.s3, s3_flat)
        res_mixed = verify_member_destinations(
            self.s1, self.s2, self.s3, "金融", "主題", "20261222", self.root,
        )
        self.assertIsNone(res_mixed["MemberSummary"]["Stage1StrippedWrapperDir"])


