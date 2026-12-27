import errno
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from taxonomy_review import archive_publication as pub
from taxonomy_review.archive_path_preview import ArchivePathError, plan_archive_paths
from taxonomy_review.archive_staging import StagingError


def confirm_from(preview):
    return {
        "PublicationPreviewId": preview["PublicationPreviewId"],
        "PathPreviewId": preview["PathPreviewId"],
        "TaskPreviewId": preview["TaskPreviewId"],
        "ArchiveSha256": dict(preview["ArchiveSha256"]),
        "TaskDirectory": preview["TaskDirectory"],
        "Decision": pub.CONFIRM_DECISION,
    }


class ArchivePublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.scratch, self.archive, self.scan = [
            self.base / p for p in ("scratch", "archive", "scan")
        ]
        for path in (self.scratch, self.archive, self.scan):
            path.mkdir()
        self.sources = [
            self.base / "1. Topic_分類擴增成果.zip",
            self.base / "2. Topic_爬文結果.zip",
            self.base / "3. Topic_清整結果.zip",
        ]
        self.first = {
            "新增邊.csv": b"#\xe6\xaf\x8d\xe9\xa1\x9e\xe5\x88\xa5,\xe5\xad\x90\xe9\xa1\x9e\xe5\x88\xa5\r\n",
            "report.md": b"summary",
            "文本元素據連結檔案/index.txt": b"link index",
            "文本元素據連結檔案/#T#[A]/url.txt": b"url",
            "other/#T#[A]/url.txt": b"url",
        }
        self.raw = {"#T#[A]/raw.txt": b"original raw"}
        self.clean = {
            "#T#[A]/clean.txt": "正文內容".encode("utf-8"),
            "文本清校處理紀錄.csv": b"legacy record",
        }
        self.task_id = "e" * 64
        self.write_zips()

    def write_zips(self):
        for path, files in zip(self.sources, (self.first, self.raw, self.clean)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
        self.hashes = {
            f"Stage{i}": hashlib.sha256(p.read_bytes()).hexdigest()
            for i, p in enumerate(self.sources, 1)
        }
        self.plan = plan_archive_paths(*self.sources, "金融", "主題", "20261203", self.archive)

    def preview(self, **overrides):
        args = dict(
            domain="金融", topic="主題", task_date="20261203",
            expected_archive_hashes=self.hashes,
            expected_path_preview_id=self.plan["PathPreviewId"],
            expected_task_preview_id=self.task_id,
            staging_root=self.scratch,
            training_scan_roots=[self.scan, self.archive],
            archive_root=self.archive,
            archive_only_no_taxonomy_change=True,
        )
        args.update(overrides)
        return pub.preview_archive_publication(*self.sources, **args)

    def publish(self, **overrides):
        args = dict(
            domain="金融", topic="主題", task_date="20261203",
            expected_archive_hashes=self.hashes,
            expected_path_preview_id=self.plan["PathPreviewId"],
            expected_task_preview_id=self.task_id,
            staging_root=self.scratch,
            training_scan_roots=[self.scan, self.archive],
            archive_root=self.archive,
            archive_only_no_taxonomy_change=True,
        )
        args.update(overrides)
        return pub.publish_task_archives(*self.sources, **args)

    def stage_raw(self):
        return pub.stage_publishable_archive(
            *self.sources, domain="金融", topic="主題", task_date="20261203",
            expected_archive_hashes=self.hashes,
            expected_path_preview_id=self.plan["PathPreviewId"],
            staging_root=self.scratch, training_scan_roots=[self.scan],
            archive_root=self.archive,
        )

    def cleanup_raw(self, staged):
        pub.cleanup_staged_archive(
            staged, staging_root=self.scratch,
            training_scan_roots=[self.scan], archive_root=self.archive,
        )

    def test_preview_is_strictly_read_only(self):
        result = self.preview()
        self.assertEqual(result["Mode"], "READ_ONLY_ARCHIVE_PUBLICATION_PREVIEW")
        self.assertTrue(result["SameFilesystemVerified"])
        self.assertFalse(result["Published"])
        self.assertFalse(result["Approved"])
        self.assertFalse(result["FilesModified"])
        self.assertFalse(result["TrainingManifestRequired"])
        self.assertEqual(result["Stage3Labels"], ["A"])
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_publish_stages_excludes_links_keeps_raw_zip_extracts_cleaned_and_verifies(self):
        raw_bytes = self.sources[1].read_bytes()
        preview = self.preview()
        result = self.publish(human_confirmation=confirm_from(preview))
        self.assertEqual(result["Status"], "ARCHIVE_PUBLICATION_COMPLETE")
        self.assertTrue(result["Published"])
        self.assertTrue(result["Verified"])
        self.assertTrue(result["AtomicNoReplaceRename"])
        self.assertTrue(result["ConfirmationMatched"])
        self.assertFalse(result["BaselineFilesModified"])
        self.assertFalse(result["Approved"])
        self.assertFalse(result["TrainingManifestRequired"])

        task_dir = Path(result["TaskDirectory"])
        self.assertEqual(task_dir, self.archive / "金融" / "主題" / "20261203")
        stage1_dir = task_dir / Path(self.plan["Stages"][0]["Destination"]).name
        stage2_zip = task_dir / Path(self.plan["Stages"][1]["Destination"]).name
        stage3_dir = task_dir / Path(self.plan["Stages"][2]["Destination"]).name

        self.assertEqual({p.name for p in stage1_dir.iterdir()}, {"新增邊.csv", "report.md"})
        self.assertFalse((stage1_dir / "文本元素據連結檔案").exists())
        self.assertEqual(stage2_zip.read_bytes(), raw_bytes)
        self.assertEqual((stage3_dir / "#T#[A]" / "clean.txt").read_bytes(), "正文內容".encode("utf-8"))
        self.assertTrue((stage3_dir / "文本清校處理紀錄.csv").is_file())
        self.assertEqual(list(self.scratch.iterdir()), [])

        manifest = pub.build_directory_manifest(task_dir)
        self.assertEqual(manifest["ManifestSha256"], result["ManifestSha256"])
        self.assertTrue(pub.verify_published_archive(task_dir, manifest)["Verified"])

        (stage3_dir / "#T#[A]" / "clean.txt").write_bytes(b"tampered")
        with self.assertRaisesRegex(pub.PublicationError, "manifest mismatch"):
            pub.verify_published_archive(task_dir, manifest)

    def test_archive_only_flag_and_confirmation_required_before_any_write(self):
        with self.assertRaisesRegex(pub.PublicationError, "no taxonomy change"):
            self.preview(archive_only_no_taxonomy_change=False)
        preview = self.preview()
        valid = confirm_from(preview)
        bad_cases = [
            None, True, {},
            {**valid, "Decision": "WRONG"},
            {**valid, "PublicationPreviewId": "0" * 64},
            {**valid, "PathPreviewId": "0" * 64},
            {**valid, "TaskPreviewId": "0" * 64},
            {**valid, "TaskDirectory": str(self.archive / "other")},
            {**valid, "ArchiveSha256": {**self.hashes, "Stage1": "0" * 64}},
            {**valid, "Extra": "unexpected"},
        ]
        for consent in bad_cases:
            with self.subTest(consent=consent), self.assertRaisesRegex(
                    pub.PublicationError, "human confirmation"):
                self.publish(human_confirmation=consent)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_existing_empty_or_nonempty_task_directory_never_overwritten(self):
        preview = self.preview()
        task_dir = Path(self.plan["TaskDirectory"])
        task_dir.mkdir(parents=True)
        with self.assertRaisesRegex(ArchivePathError, "already exists"):
            self.publish(human_confirmation=confirm_from(preview))
        self.assertEqual(list(task_dir.iterdir()), [])
        self.assertEqual(list(self.scratch.iterdir()), [])

        # Also test late race right before publish_staged_directory on an empty dir.
        task_dir.rmdir()
        staged = self.stage_raw()
        task_dir.mkdir(parents=True)
        try:
            with self.assertRaisesRegex(ArchivePathError, "already exists"):
                pub.publish_staged_directory(
                    staged,
                    expected_path_preview_id=self.plan["PathPreviewId"],
                    staging_root=self.scratch,
                    training_scan_roots=[self.scan],
                    archive_root=self.archive,
                )
            self.assertEqual(list(task_dir.iterdir()), [])
        finally:
            self.cleanup_raw(staged)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_toctou_race_empty_destination_before_real_rename_never_replaced(self):
        # Create an empty destination directory AFTER all lexists() checks,
        # immediately before invoking the kernel no-replace rename.
        preview = self.preview()
        real_rename = pub._rename_noreplace
        created_inode = {}

        def race_create_empty_dest(src, dst):
            Path(dst).mkdir()
            created_inode["stat"] = Path(dst).lstat()
            return real_rename(src, dst)

        with patch.object(pub, "_rename_noreplace", side_effect=race_create_empty_dest):
            with self.assertRaisesRegex(pub.PublicationError, "already exists"):
                self.publish(human_confirmation=confirm_from(preview))

        task_dir = Path(self.plan["TaskDirectory"])
        self.assertTrue(task_dir.is_dir())
        self.assertEqual(list(task_dir.iterdir()), [])
        if os.name == "posix":
            self.assertEqual(task_dir.lstat().st_ino, created_inode["stat"].st_ino)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_unsupported_platform_or_fs_for_noreplace_fails_closed(self):
        with patch.object(pub.os, "name", "posix"), patch.object(pub.sys, "platform", "unknownos"):
            with self.assertRaisesRegex(pub.PublicationError, "unsupported"):
                pub._rename_noreplace(self.scratch, self.archive / "x")

    def test_casefold_collision_and_symlink_destination_rejected(self):
        (self.archive / "Finance").mkdir()
        with self.assertRaisesRegex(ArchivePathError, "case-insensitive"):
            plan_archive_paths(*self.sources, "finance", "主題", "20261203", self.archive)

        outside = self.base / "outside"
        outside.mkdir()
        link_domain = self.archive / "金融"
        try:
            link_domain.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable on this runner")
        with self.assertRaisesRegex(ArchivePathError, "not a plain directory"):
            self.preview()

    def test_cross_filesystem_staging_rejected_in_preview_and_rename(self):
        real_lstat = Path.lstat

        class FakeStat:
            def __init__(self, wrapped, dev):
                self._wrapped = wrapped
                self.st_dev = dev

            def __getattr__(self, name):
                return getattr(self._wrapped, name)

        def different_dev(path_self):
            info = real_lstat(path_self)
            if path_self == self.scratch:
                return FakeStat(info, info.st_dev + 999)
            return info

        with patch.object(Path, "lstat", different_dev):
            with self.assertRaisesRegex(pub.PublicationError, "share one filesystem"):
                self.preview()
        self.assertEqual(list(self.scratch.iterdir()), [])

        preview = self.preview()
        with patch.object(
                pub, "_rename_noreplace",
                side_effect=pub.PublicationError(
                    "cross-device archive rename is not atomic; refusing non-atomic copy"
                )):
            with self.assertRaisesRegex(pub.PublicationError, "cross-device"):
                self.publish(human_confirmation=confirm_from(preview))
        self.assertFalse(Path(self.plan["TaskDirectory"]).exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_source_changed_after_preview_rejected_before_staging(self):
        preview = self.preview()
        self.sources[2].write_bytes(b"corrupted after preview")
        with self.assertRaises(ValueError):
            self.publish(human_confirmation=confirm_from(preview))
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_tampered_staged_payload_detected_before_rename(self):
        staged = self.stage_raw()
        try:
            payload = Path(staged["StagedPayloadDir"])
            (payload / "rogue.txt").write_bytes(b"injected")
            with self.assertRaisesRegex(pub.PublicationError, "manifest mismatch"):
                pub.publish_staged_directory(
                    staged,
                    expected_path_preview_id=self.plan["PathPreviewId"],
                    staging_root=self.scratch,
                    training_scan_roots=[self.scan],
                    archive_root=self.archive,
                )
            self.assertFalse(Path(self.plan["TaskDirectory"]).exists())
            # Replacing staged["Manifest"] to match rogue payload must still
            # fail against the immutable ownership marker's ManifestSha256.
            rebuilt = pub.build_directory_manifest(payload)
            tampered_manifest = {**staged, "Manifest": rebuilt}
            with self.assertRaisesRegex(pub.PublicationError, "ownership marker"):
                pub.publish_staged_directory(
                    tampered_manifest,
                    expected_path_preview_id=self.plan["PathPreviewId"],
                    staging_root=self.scratch,
                    training_scan_roots=[self.scan],
                    archive_root=self.archive,
                )
            self.assertEqual(list(self.archive.iterdir()), [])
        finally:
            self.cleanup_raw(staged)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_tampered_descriptor_destination_cannot_bypass_marker(self):
        staged = self.stage_raw()
        try:
            other_task = self.archive / "金融" / "未審核主題" / "20261203"
            tampered = {**staged, "Topic": "未審核主題", "TaskDirectory": str(other_task)}
            with self.assertRaisesRegex(pub.PublicationError, "ownership marker mismatch"):
                pub.publish_staged_directory(
                    tampered,
                    expected_path_preview_id=self.plan["PathPreviewId"],
                    staging_root=self.scratch,
                    training_scan_roots=[self.scan],
                    archive_root=self.archive,
                )
            self.assertEqual(list(self.archive.iterdir()), [])
        finally:
            self.cleanup_raw(staged)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_forged_staging_work_dir_rejected_without_touching_unrelated_dirs(self):
        # 1) Unrelated dir outside staging_root whose name starts with atei-pub-stage-
        outside = self.base / "atei-pub-stage-unrelated"
        outside.mkdir()
        outside_sentinel = outside / "important.txt"
        outside_sentinel.write_bytes(b"keep-outside")

        # 2) Unowned dir inside staging_root with matching prefix but no marker/payload
        inside_unowned = self.scratch / "atei-pub-stage-unowned"
        inside_unowned.mkdir()
        inside_sentinel = inside_unowned / "keep.txt"
        inside_sentinel.write_bytes(b"keep-inside")

        for target in (outside, inside_unowned):
            forged = {
                "StagingRoot": str(self.scratch),
                "StagingWorkDir": str(target),
                "StagedPayloadDir": str(target / "payload"),
                "StagingToken": "a" * 64,
                "ArchiveRoot": str(self.archive),
                "Domain": "金融", "Topic": "主題", "TaskDate": "20261203",
                "TaskDirectory": self.plan["TaskDirectory"],
                "PathPreviewId": self.plan["PathPreviewId"],
                "ManifestSha256": "b" * 64,
                "Manifest": {"ManifestSha256": "b" * 64, "Directories": [], "Files": []},
            }
            with self.subTest(target=target):
                with self.assertRaises(pub.PublicationError):
                    self.cleanup_raw(forged)
                with self.assertRaises(pub.PublicationError):
                    pub.publish_staged_directory(
                        forged,
                        expected_path_preview_id=self.plan["PathPreviewId"],
                        staging_root=self.scratch,
                        training_scan_roots=[self.scan],
                        archive_root=self.archive,
                    )
        self.assertEqual(outside_sentinel.read_bytes(), b"keep-outside")
        self.assertEqual(inside_sentinel.read_bytes(), b"keep-inside")

        # 3) Real staged work dir with wrong StagingToken or extra unexpected entry
        staged = self.stage_raw()
        try:
            bad_token = {**staged, "StagingToken": "0" * 64}
            with self.assertRaisesRegex(pub.PublicationError, "ownership marker mismatch"):
                self.cleanup_raw(bad_token)
            extra = Path(staged["StagingWorkDir"]) / "extra.txt"
            extra.write_bytes(b"unexpected")
            with self.assertRaisesRegex(pub.PublicationError, "unexpected entries"):
                self.cleanup_raw(staged)
            extra.unlink()
        finally:
            self.cleanup_raw(staged)

    def test_overlap_with_scan_roots_or_archive_root_rejected(self):
        for overrides in (
            {"staging_root": self.archive},
            {"staging_root": self.scan},
            {"training_scan_roots": [self.scratch]},
            {"training_scan_roots": []},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(StagingError):
                self.preview(**overrides)

    def test_post_rename_verification_failure_never_deletes_published_archive(self):
        preview = self.preview()
        real_verify = pub.verify_published_archive
        calls = 0

        def fail_second_verify(task_dir, expected_manifest):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise pub.PublicationError("simulated post-rename read mismatch")
            return real_verify(task_dir, expected_manifest)

        with patch.object(pub, "verify_published_archive", side_effect=fail_second_verify):
            with self.assertRaisesRegex(pub.PublicationError, "post-rename"):
                self.publish(human_confirmation=confirm_from(preview))
        task_dir = Path(self.plan["TaskDirectory"])
        self.assertTrue(task_dir.is_dir())
        stage3_dir = task_dir / Path(self.plan["Stages"][2]["Destination"]).name
        self.assertTrue((stage3_dir / "#T#[A]" / "clean.txt").is_file())

    def test_publish_strips_redundant_stage3_wrapper_directory(self):
        wrapper = "Article_Text_Package_20261222_100107(1)_Cleaned"
        self.clean = {
            f"{wrapper}/#T#[A]/clean.txt": "正文內容".encode("utf-8"),
            f"{wrapper}/文本清校處理紀錄.csv": b"legacy record",
        }
        self.write_zips()
        preview = self.preview()
        result = self.publish(human_confirmation=confirm_from(preview))
        self.assertEqual(result["Status"], "ARCHIVE_PUBLICATION_COMPLETE")
        self.assertEqual(result["Stages"][2]["StrippedWrapperDir"], wrapper)
        task_dir = Path(result["TaskDirectory"])
        stage3_dir = task_dir / Path(self.plan["Stages"][2]["Destination"]).name
        self.assertFalse((stage3_dir / wrapper).exists())
        self.assertEqual((stage3_dir / "#T#[A]" / "clean.txt").read_bytes(), "正文內容".encode("utf-8"))
        self.assertTrue((stage3_dir / "文本清校處理紀錄.csv").is_file())
        manifest = pub.build_directory_manifest(task_dir)
        self.assertEqual(manifest["ManifestSha256"], result["ManifestSha256"])
        self.assertTrue(pub.verify_published_archive(task_dir, manifest)["Verified"])

