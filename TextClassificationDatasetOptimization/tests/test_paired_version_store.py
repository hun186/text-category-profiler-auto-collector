import csv
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

from taxonomy_review import paired_version_store as store
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS


def csv_bytes(header, rows, newline="\r\n"):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator=newline)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class PairVersionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.backup, self.scan, self.archive = [self.base / x for x in ("backup", "scan", "archive")]
        for p in (self.backup, self.scan, self.archive):
            p.mkdir()
        self.tree, self.meta = self.base / "tree.csv", self.base / "meta.csv"
        self.tree.write_bytes(csv_bytes(TREE_HEADERS, [("Root", "A", "20200101", "", "historical")]))
        self.meta.write_bytes(csv_bytes(HEADERS, [("Root", "根", "", "old")], "\n"))
        self.originals = self.tree.read_bytes(), self.meta.read_bytes()
        self.hashes = dict(zip(("base_tree", "base_class"),
                               (hashlib.sha256(b).hexdigest() for b in self.originals)))

    def capture(self):
        return store.capture_pair(self.tree, self.meta, self.hashes)

    def save(self, pair=None, **overrides):
        args = dict(backup_root=self.backup, training_scan_roots=[self.scan], archive_root=self.archive)
        args.update(overrides)
        return store.save_pair_version(pair or self.capture(), **args)

    def test_exact_bytes_roundtrip_and_no_live_updates(self):
        pair = self.capture()
        r = self.save(pair)
        self.assertTrue(r["BackupCreated"])
        self.assertTrue(r["BackupVerified"])
        self.assertFalse(r["CommittedGeneration"])
        self.assertFalse(r["LiveBaselineModified"])
        self.assertFalse(r["RetentionPruned"])
        self.assertEqual(r["DefaultRetentionTarget"], 10)
        loaded = store.load_pair_version(self.backup, pair.version_id)
        self.assertEqual((loaded.tree_bytes, loaded.class_bytes), self.originals)
        self.assertEqual((self.tree.read_bytes(), self.meta.read_bytes()), self.originals)
        self.assertEqual(len(list(self.backup.iterdir())), 1)

    def test_identical_replay_no_overwrite(self):
        a = self.save()
        target = Path(a["BackupPath"])
        before = target.read_bytes(), target.stat().st_mtime_ns
        b = self.save()
        self.assertFalse(b["BackupCreated"])
        self.assertEqual(a["VersionId"], b["VersionId"])
        self.assertEqual(before, (target.read_bytes(), target.stat().st_mtime_ns))

    def test_changed_single_table_changes_version(self):
        a = self.capture()
        b = store.make_pair_version(a.tree_bytes, csv_bytes(HEADERS, [("Root", "根", "補充", "old")]))
        self.assertNotEqual(a.version_id, b.version_id)
        self.save(a)
        self.save(b)
        self.assertEqual(len(list(self.backup.iterdir())), 2)

    def test_stale_review_hash_rejected(self):
        self.meta.write_bytes(csv_bytes(HEADERS, [("Root", "根", "changed", "old")]))
        with self.assertRaisesRegex(store.PairVersionError, "changed since preview"):
            self.capture()

    def test_change_during_capture_rejected(self):
        with patch.object(store, "_read_plain", side_effect=[*self.originals,
                self.originals[0], self.originals[1] + b"\n"]):
            with self.assertRaisesRegex(store.PairVersionError, "changed during capture"):
                self.capture()

    def test_corrupt_existing_version_not_replaced(self):
        pair = self.capture()
        dest = Path(self.save(pair)["BackupPath"])
        dest.write_bytes(b"corrupted")
        with self.assertRaises(store.PairVersionError):
            self.save(pair)
        self.assertEqual(dest.read_bytes(), b"corrupted")

    def test_forged_manifest_rejected(self):
        pair = self.capture()
        dest = Path(self.save(pair)["BackupPath"])
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr(store.TREE_NAME, pair.tree_bytes)
            z.writestr(store.CLASS_NAME, pair.class_bytes)
            z.writestr(store.MANIFEST_NAME, b"{}")
        with self.assertRaisesRegex(store.PairVersionError, "manifest mismatch"):
            store.load_pair_version(self.backup, pair.version_id)

    def test_link_failure_no_fallback_or_partial_version(self):
        with patch.object(store.os, "link", side_effect=OSError("not supported")):
            with self.assertRaisesRegex(OSError, "not supported"):
                self.save()
        self.assertEqual(list(self.backup.iterdir()), [])

    def test_scan_root_overlap_rejected(self):
        with self.assertRaises(ValueError):
            self.save(backup_root=self.scan)
        self.assertEqual(list(self.scan.iterdir()), [])

    def test_invalid_version_path_and_invalid_pair(self):
        with self.assertRaises(store.PairVersionError):
            store.load_pair_version(self.backup, "../escape")
        with self.assertRaises(ValueError):
            store.make_pair_version(b"invalid", self.originals[1])

    def test_missing_hash_and_same_source_rejected(self):
        with self.assertRaises(store.PairVersionError):
            store.capture_pair(self.tree, self.meta, {})
        with self.assertRaisesRegex(store.PairVersionError, "distinct"):
            store.capture_pair(self.tree, self.tree, self.hashes)

    def test_concurrent_existing_version_verified_without_replace(self):
        pair = self.capture()
        real_link = store.os.link
        def competing_link(src, dst):
            real_link(src, dst)
            raise FileExistsError(str(dst))
        with patch.object(store.os, "link", side_effect=competing_link):
            r = self.save(pair)
        self.assertFalse(r["BackupCreated"])
        self.assertEqual(store.load_pair_version(self.backup, pair.version_id), pair)
