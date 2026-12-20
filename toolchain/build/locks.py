"""Crash-released, process-local handles to build-directory locks."""

from contextlib import contextmanager
from functools import cache
import hashlib
import os
import time

from toolchain.workspace import locations


class BuildBusy(ValueError):
    pass


@cache
def _windows_lock():
    import ctypes as ct
    import msvcrt

    # The CRT's LK_NBRLCK also excludes other readers. Windows LockFileEx
    # permits concurrent readers on this same one-byte region.
    class Overlapped(ct.Structure):
        _fields_ = [("internal", ct.c_size_t * 2), ("offset", ct.c_uint32 * 2), ("event", ct.c_void_p)]

    lock = ct.WinDLL("kernel32", use_last_error=True).LockFileEx

    def attempt(stream, shared):
        handle = ct.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        flags = 1 if shared else 3  # FAIL_IMMEDIATELY, optionally EXCLUSIVE_LOCK
        if lock(handle, flags, 0, 1, 0, ct.byref(Overlapped())):
            return True
        error = ct.get_last_error()
        if error != 33:  # ERROR_LOCK_VIOLATION
            raise ct.WinError(error)
        return False

    return attempt


def _try_lock(stream, shared):
    if os.name == "nt":
        return _windows_lock()(stream, shared)
    import fcntl

    try:
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(stream, mode | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


@contextmanager
def build_lock(directory, *, shared=False, wait=False):
    """Return milliseconds spent waiting. Closing the stream releases the lock even after interruption."""
    locks = locations.location("cache") / "locks"
    locations.protect_generated(locks)
    locks.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(directory)))).hexdigest()
    with (locks / (key + ".lock")).open("a+b") as stream:
        elapsed = 0
        if not _try_lock(stream, shared):
            if not wait:
                raise BuildBusy(f"Build already running at {directory}. Use a separate --build-dir.")
            start = time.monotonic()
            delay = 0.01
            while True:
                time.sleep(delay)
                if _try_lock(stream, shared):
                    break
                delay = min(0.05, delay * 2)
            elapsed = round((time.monotonic() - start) * 1000, 2)
        yield elapsed
