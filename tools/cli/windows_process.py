"""Query one known Windows process, with no enumeration or control rights."""
from __future__ import annotations

import ctypes as ct
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path


class _Counters(ct.Structure):
    # PROCESS_MEMORY_COUNTERS from psapi.h. SIZE_T follows the interpreter ABI.
    _fields_ = [("cb", ct.c_uint32), ("pageFaults", ct.c_uint32),
                ("peak", ct.c_size_t), ("workingSet", ct.c_size_t),
                ("other", ct.c_size_t * 6)]


def started_at(created):
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    return (epoch + timedelta(microseconds=int(created) // 10)).isoformat(timespec="milliseconds")


def summary(rows, active):
    """Add current working sets only. Per-process peaks occur at different times."""
    running = [row for row in rows if row["state"] in active]
    measured = [row["workingSetBytes"] for row in running if row.get("workingSetBytes") is not None]
    return dict(running=len(running), measured=len(measured), workingSetBytes=sum(measured))


def query(pid, *, created=None, executable=None):
    """Return (status, fields). Only a matched process can supply resource use.

    Keep the same handle throughout. A reused PID cannot redirect the second
    half of a measurement, even if the original process exits during a poll.
    """
    if os.name != "nt" or type(pid) is not int or not 0 < pid < 2**32:
        return "unknown", {}
    api = ct.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.restype = ct.c_void_p
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    handle = api.OpenProcess(0x100000 | 0x1000, False, ct.c_uint32(pid))
    if not handle:
        return ("gone" if ct.get_last_error() == 87 else "unknown"), {}
    handle = ct.c_void_p(handle)
    try:
        state = api.WaitForSingleObject(handle, 0)
        if state != 258:  # WAIT_TIMEOUT means still running
            return ("gone" if state == 0 else "unknown"), {}
        times = [ct.c_uint64() for _ in range(4)]
        if not api.GetProcessTimes(handle, *(ct.byref(t) for t in times)):
            return "unknown", {}
        stamp = str(times[0].value)
        if created is not None and stamp != created:
            return "pid_reused", {}
        if executable is not None:
            image = ct.create_unicode_buffer(32768)
            length = ct.c_uint32(len(image))
            if not api.QueryFullProcessImageNameW(handle, 0, image, ct.byref(length)):
                return "unknown", {}
            if Path(image.value) != Path(executable):
                return "image_changed", {}
        fields = {"created": stamp}
        if created is not None and executable is not None:
            fields["cpuMs"] = (times[2].value + times[3].value) // 10000
            counts = _Counters(cb=ct.sizeof(_Counters))
            if api.K32GetProcessMemoryInfo(handle, ct.byref(counts), counts.cb):
                fields.update(workingSetBytes=counts.workingSet, peakWorkingSetBytes=counts.peak)
        state = api.WaitForSingleObject(handle, 0)
        if state != 258:
            return ("gone" if state == 0 else "unknown"), {}
        return "running", fields
    finally:
        api.CloseHandle(handle)
