import csv
import hashlib
import io
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
import threading
import unittest

from taxonomy_review import paired_writer_lock as lock
from taxonomy_review.paired_delta_plan import TREE_HEADERS, HEADERS
from taxonomy_review.paired_version_store import PairVersionError, TREE_NAME, CLASS_NAME

WORKDIR = Path(__file__).resolve().parents[1]


def csv_bytes(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


CHILD = """
import sys
from pathlib import Path
from taxonomy_review.paired_writer_lock import pair_writer_lock, PairLockBusy
try:
    with pair_writer_lock(sys.argv[1], timeout=float(sys.argv[2])):
        print("LOCKED", flush=True)
        if sys.argv[3] == "hold":
            sys.stdin.read()
        elif sys.argv[3] == "edit":
            Path(sys.argv[4]).write_bytes(Path(sys.argv[5]).read_bytes())
except PairLockBusy:
    print("BUSY", flush=True)
"""


class WriterLockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tree, self.meta = self.root / TREE_NAME, self.root / CLASS_NAME
        self.tree.write_bytes(csv_bytes(TREE_HEADERS, [("Root", "A", "", "", "")]))
        self.meta.write_bytes(csv_bytes(HEADERS, [("Root", "根", "", "old")]))
        self.originals = self.tree.read_bytes(), self.meta.read_bytes()
        self.hashes = dict(zip(("base_tree", "base_class"),
                               (hashlib.sha256(b).hexdigest() for b in self.originals)))

    def command(self, timeout=0, mode="try", *extra):
        return [sys.executable, "-c", CHILD, str(self.root), str(timeout), mode, *map(str, extra)]

    def child(self, timeout=0, mode="try", *extra):
        return subprocess.run(self.command(timeout, mode, *extra), cwd=WORKDIR,
                              capture_output=True, text=True, check=True, timeout=20).stdout.strip()

    def holding_child(self):
        process = subprocess.Popen(self.command(0, "hold"), cwd=WORKDIR,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_child, process)
        ready = Queue()
        threading.Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        self.assertEqual(ready.get(timeout=15).strip(), "LOCKED")
        return process

    @staticmethod
    def stop_child(process):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=15)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()

    def test_capture_under_lock_and_persistent_sidecar(self):
        with lock.locked_reviewed_pair(self.tree, self.meta, self.hashes) as (lease, pair):
            lease.check()
            self.assertEqual((pair.tree_bytes, pair.class_bytes), self.originals)
        sidecar = self.root / lock.LOCK_NAME
        self.assertTrue(sidecar.is_file())
        inode = sidecar.stat()
        with lock.pair_writer_lock(self.root):
            self.assertTrue(__import__("os").path.samestat(inode, sidecar.stat()))
        self.assertEqual((self.tree.read_bytes(), self.meta.read_bytes()), self.originals)
        with self.assertRaisesRegex(lock.PairLockError, "inactive"):
            lease.check()

    def test_actual_child_writer_excluded(self):
        with lock.pair_writer_lock(self.root):
            self.assertEqual(self.child(), "BUSY")
        self.assertEqual(self.child(), "LOCKED")

    def test_actual_child_writer_with_bounded_wait(self):
        with lock.pair_writer_lock(self.root):
            self.assertEqual(self.child(0.15), "BUSY")
        self.assertEqual(self.child(0.15), "LOCKED")

    def test_same_process_second_open_is_excluded(self):
        with lock.pair_writer_lock(self.root):
            with self.assertRaises(lock.PairLockBusy):
                with lock.pair_writer_lock(self.root):
                    self.fail("second writer acquired")

    def test_killed_process_releases_os_lock_without_deleting_sidecar(self):
        process = self.holding_child()
        sidecar = self.root / lock.LOCK_NAME
        before = sidecar.stat()
        with self.assertRaises(lock.PairLockBusy):
            with lock.pair_writer_lock(self.root):
                self.fail("writer acquired while child alive")
        process.kill()
        process.wait(timeout=15)
        with lock.pair_writer_lock(self.root, timeout=2):
            self.assertTrue(__import__("os").path.samestat(before, sidecar.stat()))

    def test_exception_releases_lock(self):
        with self.assertRaisesRegex(RuntimeError, "failure"):
            with lock.pair_writer_lock(self.root):
                raise RuntimeError("failure")
        self.assertEqual(self.child(), "LOCKED")

    def test_stale_review_after_real_other_process_update(self):
        replacement = self.root / "replacement.csv"
        replacement.write_bytes(csv_bytes(HEADERS, [("Root", "根", "changed", "old")]))
        self.assertEqual(self.child(0, "edit", self.meta, replacement), "LOCKED")
        with self.assertRaisesRegex(PairVersionError, "changed since preview"):
            with lock.locked_reviewed_pair(self.tree, self.meta, self.hashes):
                self.fail("accepted stale reviewed pair")
        # Failure releases the lock, but never restores or changes either file.
        self.assertEqual(self.meta.read_bytes(), replacement.read_bytes())
        self.assertEqual(self.child(), "LOCKED")

    def test_capture_other_directory_rejected(self):
        other = self.root / "other"
        other.mkdir()
        copy = other / CLASS_NAME
        copy.write_bytes(self.meta.read_bytes())
        with lock.pair_writer_lock(self.root) as lease:
            with self.assertRaisesRegex(lock.PairLockError, "locked directory"):
                lease.capture_reviewed_pair(self.tree, copy, self.hashes)
        with self.assertRaisesRegex(lock.PairLockError, "share one directory"):
            with lock.locked_reviewed_pair(self.tree, copy, self.hashes):
                self.fail("accepted cross-directory pair")

    def test_unsafe_lock_path_not_removed(self):
        sidecar = self.root / lock.LOCK_NAME
        sidecar.mkdir()
        with self.assertRaisesRegex(lock.PairLockError, "unsafe"):
            with lock.pair_writer_lock(self.root):
                self.fail("accepted directory lock")
        self.assertTrue(sidecar.is_dir())

    def test_lock_hardlink_rejected(self):
        import os
        sidecar = self.root / lock.LOCK_NAME
        os.link(self.tree, sidecar)
        with self.assertRaisesRegex(lock.PairLockError, "unsafe"):
            with lock.pair_writer_lock(self.root):
                self.fail("accepted aliased lock")
        self.assertEqual(self.tree.read_bytes(), self.originals[0])

    def test_baseline_hardlink_rejected(self):
        import os
        other = self.root / "alias.csv"
        os.link(self.tree, other)
        with self.assertRaisesRegex(lock.PairLockError, "single-link"):
            with lock.locked_reviewed_pair(self.tree, self.meta, self.hashes):
                self.fail("accepted aliased baseline")

    def test_recovery_lock_does_not_require_both_csvs_to_exist(self):
        self.meta.unlink()
        with lock.pair_writer_lock(self.root):
            self.assertFalse(self.meta.exists())

    def test_invalid_wait_values(self):
        for timeout in (-1, 61, float("nan"), float("inf"), True, "1"):
            with self.subTest(timeout=timeout), self.assertRaises(lock.PairLockError):
                with lock.pair_writer_lock(self.root, timeout=timeout):
                    self.fail("accepted invalid timeout")
