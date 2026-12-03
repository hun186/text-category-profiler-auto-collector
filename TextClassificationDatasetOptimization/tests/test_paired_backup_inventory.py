import csv
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taxonomy_review import paired_backup_inventory as inv
from taxonomy_review import paired_version_store as store
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class BackupInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.backup, self.scan, self.archive = [self.base / x for x in ("backup", "scan", "archive")]
        for path in (self.backup, self.scan, self.archive):
            path.mkdir()

    def create(self, index):
        pair = store.make_pair_version(
            csv_bytes(TREE_HEADERS, [("Root", "A", "", "", "")]),
            csv_bytes(HEADERS, [("Root", "根", str(index), "")]))
        saved = store.save_pair_version(pair, backup_root=self.backup,
            training_scan_roots=[self.scan], archive_root=self.archive)
        return pair, Path(saved["BackupPath"])

    def inspect(self, **kwargs):
        return inv.inspect_backup_inventory(self.backup, **kwargs)

    def test_count_and_protected_versions_no_writes(self):
        a, _ = self.create(1)
        self.create(2)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.backup.iterdir()}
        r = self.inspect(retain=1, protected_version_ids=[a.version_id])
        self.assertEqual(r["VerifiedCount"], 2)
        self.assertEqual(r["CountAboveTarget"], 1)
        self.assertEqual([x["VersionId"] for x in r["VerifiedVersions"] if x["ExplicitlyProtected"]], [a.version_id])
        self.assertFalse(r["PruningAllowed"])
        self.assertFalse(r["CommitHistoryVerified"])
        self.assertEqual(r["DeletionEligibleVersions"], [])
        self.assertFalse(r["FilesModified"])
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.backup.iterdir()})

    def test_missing_or_corrupt_protected_version(self):
        a, path = self.create(1)
        path.write_bytes(b"corrupted")
        r = self.inspect(protected_version_ids=[a.version_id, "0"*64])
        self.assertEqual(r["VerifiedCount"], 0)
        self.assertEqual(set(r["ProtectedVersionsNotVerified"]), {a.version_id, "0"*64})
        self.assertEqual(r["Issues"][0]["Kind"], "BACKUP_VERIFICATION_FAILED")
        self.assertEqual(path.read_bytes(), b"corrupted")

    def test_wrong_filename_identity(self):
        _, path = self.create(1)
        path.rename(self.backup / ("pair-"+"0"*64+".zip"))
        self.assertEqual(self.inspect()["Issues"][0]["Kind"], "BACKUP_VERIFICATION_FAILED")

    def test_unrecognized_entries_untouched(self):
        draft = self.backup / "atei-pair-abandoned"
        draft.mkdir()
        (draft / "keep.txt").write_bytes(b"keep")
        (self.backup / "notes.txt").write_bytes(b"notes")
        self.assertEqual(self.inspect()["UnrecognizedEntries"], ["atei-pair-abandoned", "notes.txt"])
        self.assertEqual((draft / "keep.txt").read_bytes(), b"keep")

    def test_directory_with_canonical_name_is_unsafe(self):
        path = self.backup / ("pair-"+"0"*64+".zip")
        path.mkdir()
        self.assertEqual(self.inspect()["Issues"][0]["Kind"], "UNSAFE_BACKUP_ENTRY")
        self.assertTrue(path.is_dir())

    def test_hardlinked_backup_not_verified(self):
        _, path = self.create(1)
        alias = self.base / "alias.zip"
        os.link(path, alias)
        self.assertEqual(self.inspect()["Issues"][0]["Kind"], "UNSAFE_BACKUP_ENTRY")
        self.assertEqual(path.read_bytes(), alias.read_bytes())

    def test_case_collision_if_supported(self):
        _, path = self.create(1)
        alias = path.with_name(path.name.upper())
        if alias.exists():
            self.skipTest("case-insensitive filesystem")
        alias.write_bytes(path.read_bytes())
        r = self.inspect()
        self.assertEqual(r["Issues"][0]["Kind"], "CASE_COLLISION")
        self.assertEqual(r["VerifiedCount"], 0)

    def test_invalid_parameters(self):
        for args in ({"retain": True}, {"retain": 0}, {"retain": 513},
                     {"protected_version_ids": "a"*64}, {"protected_version_ids": ["../escape"]}):
            with self.subTest(args=args), self.assertRaises(inv.BackupInventoryError):
                self.inspect(**args)

    def test_bounded_budgets(self):
        self.create(1)
        self.create(2)
        with patch.object(inv, "MAX_ENTRIES", 1):
            with self.assertRaisesRegex(inv.BackupInventoryError, "entry budget"):
                self.inspect()
        with patch.object(inv, "MAX_VERIFY_BYTES", 1):
            with self.assertRaisesRegex(inv.BackupInventoryError, "byte budget"):
                self.inspect()

    def test_changed_backup_during_read(self):
        _, path = self.create(1)
        original = store.load_pair_version
        def change(*args):
            result = original(*args)
            path.write_bytes(b"changed")
            return result
        with patch.object(store, "load_pair_version", side_effect=change):
            with self.assertRaisesRegex(inv.BackupInventoryError, "changed during"):
                self.inspect()

    def test_new_entry_during_scan(self):
        self.create(1)
        original = store.load_pair_version
        def change(*args):
            result = original(*args)
            (self.backup / "new.txt").touch()
            return result
        with patch.object(store, "load_pair_version", side_effect=change):
            with self.assertRaisesRegex(inv.BackupInventoryError, "directory changed"):
                self.inspect()
