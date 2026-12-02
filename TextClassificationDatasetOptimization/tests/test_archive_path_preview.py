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
