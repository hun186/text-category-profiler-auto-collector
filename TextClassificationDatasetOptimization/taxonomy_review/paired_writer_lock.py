"""Local cooperative writer lock for one canonical baseline directory.

Every ATEI writer/recovery operation must share this persistent lock inode.
Do not unlink, truncate, rename or replace it, even after a crash. An OS
lock, not file existence, defines ownership. No live CSV writes here.
This is not a distributed lock, a journal, or protection against editors
which ignore it. Do not fork while holding the lease.
"""
from __future__ import annotations

from contextlib import contextmanager
import errno
import math
import os
from pathlib import Path
import stat
import time

from taxonomy_review.archive_path_preview import _real_directory
from taxonomy_review.paired_version_store import capture_pair

LOCK_NAME = ".atei-pair-writer.lock"
MAX_WAIT_SECONDS = 60.0
POLL_SECONDS = 0.05


class PairLockError(ValueError):
    pass


class PairLockBusy(TimeoutError):
    pass


def _regular(info):
    return (stat.S_ISREG(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & 0x400
            and info.st_nlink == 1)


def _directory(value):
    path = Path(value).resolve(strict=True)
    _real_directory(path)
    return path


def _check_identity(path, fd):
    opened, current = os.fstat(fd), path.lstat()
    if not _regular(opened) or not _regular(current) or not os.path.samestat(opened, current):
        raise PairLockError("lock file identity changed or is not a plain single-link file")


def _open_lock(path):
    # Never truncate a lock file. Refuse existing unsafe files before open,
    # then check the opened descriptor against the directory entry.
    try:
        previous = path.lstat()
    except FileNotFoundError:
        previous = None
    if previous is not None and not _regular(previous):
        raise PairLockError("unsafe existing lock file")
    flags = (os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOINHERIT", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(path, flags, 0o600)
    try:
        os.set_inheritable(fd, False)
        _check_identity(path, fd)
        if previous is not None and not os.path.samestat(previous, os.fstat(fd)):
            raise PairLockError("lock file replaced while opening")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _try_lock(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        # Windows permits locking a byte beyond EOF. No shared initialization
        # write is needed, and the persistent file may remain empty.
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                return False
            raise
    elif os.name == "posix":
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return False
            raise
    else:
        raise PairLockError("unsupported operating system for writer locking")
    return True


def _unlock(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


class PairWriterLease:
    """Valid only within its owning process and context manager."""

    def __init__(self, directory, fd):
        self._directory = directory
        self._fd = fd
        self._pid = os.getpid()
        self._active = True

    @property
    def directory(self):
        return self._directory

    def check(self):
        if not self._active or self._pid != os.getpid():
            raise PairLockError("writer lease is inactive or belongs to another process")
        _check_identity(self.directory / LOCK_NAME, self._fd)

    def capture_reviewed_pair(self, tree_path, class_path, expected_hashes):
        """Revalidate the exact reviewed base pair *after* acquiring the lock."""
        self.check()
        paths = []
        for value in (tree_path, class_path):
            requested = Path(value).absolute()
            if _directory(requested.parent) != self.directory:
                raise PairLockError("baseline pair must be in the locked directory")
            path = self.directory / requested.name
            info = path.lstat()
            if (path.name.casefold() == LOCK_NAME.casefold()
                    or not _regular(info)):
                raise PairLockError("baseline must be a plain single-link file")
            paths.append(path)
        pair = capture_pair(*paths, expected_hashes)
        self.check()
        return pair


@contextmanager
def pair_writer_lock(directory, *, timeout=0):
    """Acquire one stable OS writer lock, including for future recovery.

    Default is fail-fast; optional bounded waiting uses a monotonic deadline.
    The lock can be acquired even when a previous transaction left one
    compatibility CSV missing, so future recovery can use this same lock.
    Only the sidecar lock file may be created; never modify CSVs here.
    """
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or not 0 <= timeout <= MAX_WAIT_SECONDS):
        raise PairLockError("timeout must be finite and between 0 and 60 seconds")
    directory = _directory(directory)
    path = directory / LOCK_NAME
    fd = _open_lock(path)
    acquired = False
    lease = None
    owner = os.getpid()
    try:
        deadline = time.monotonic() + timeout
        while True:
            _check_identity(path, fd)
            acquired = _try_lock(fd)
            if acquired:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PairLockBusy("another ATEI writer owns the baseline lock")
            time.sleep(min(POLL_SECONDS, remaining))
        _check_identity(path, fd)
        lease = PairWriterLease(directory, fd)
        yield lease
    finally:
        if lease is not None:
            lease._active = False
        try:
            # A forked child must never unlock the parent's file description.
            if acquired and owner == os.getpid():
                _unlock(fd)
        finally:
            os.close(fd)


@contextmanager
def locked_reviewed_pair(tree_path, class_path, expected_hashes, *, timeout=0):
    """Acquire shared directory lock and capture fresh reviewed pair bytes."""
    directory = _directory(Path(tree_path).absolute().parent)
    if _directory(Path(class_path).absolute().parent) != directory:
        raise PairLockError("both baseline tables must share one directory")
    with pair_writer_lock(directory, timeout=timeout) as lease:
        yield lease, lease.capture_reviewed_pair(tree_path, class_path, expected_hashes)
