"""Run a trusted Python UI test on a temporary, non-input Windows desktop.

    python -B tests/support/isolated_desktop.py --check
    python -B tests/support/isolated_desktop.py --timeout 180 path/to/input_only_test.py

The desktop isolates windows only. Use disposable player copies and an isolated
IFSCAPE_HOME as usual. Use only tests that address their own windows and
require no desktop capture. See docs/development/testing.md for the screenshot boundary.
"""
from __future__ import annotations

import argparse
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import subprocess
import sys
import time
import uuid


class Startup(ct.Structure):
    _fields_ = [("cb", wt.DWORD), ("reserved", wt.LPWSTR), ("desktop", wt.LPWSTR), ("title", wt.LPWSTR),
                ("positionSizeConsoleAndFlags", wt.DWORD * 8), ("show", wt.WORD), ("reservedSize", wt.WORD),
                ("reservedData", wt.LPVOID), ("stdin", wt.HANDLE), ("stdout", wt.HANDLE), ("stderr", wt.HANDLE)]


class Process(ct.Structure):
    _fields_ = [("process", wt.HANDLE), ("thread", wt.HANDLE), ("pid", wt.DWORD), ("tid", wt.DWORD)]


def checked(value):
    if not value:
        raise ct.WinError(ct.get_last_error())
    return value


class Windows:
    def __init__(self):
        user = ct.WinDLL("user32", use_last_error=True)
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        h, d, b, p, s = wt.HANDLE, wt.DWORD, wt.BOOL, wt.LPVOID, wt.LPCWSTR

        def api(lib, name, result, *params):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, params
            return fn

        self.create = api(user, "CreateDesktopW", h, s, s, p, d, d, p)
        self.active = api(user, "OpenInputDesktop", h, d, b, d)
        self.current = api(user, "GetThreadDesktop", h, d)
        self.info = api(user, "GetUserObjectInformationW", b, h, ct.c_int, p, d, ct.POINTER(d))
        self.release = api(user, "CloseDesktop", b, h)
        self.thread = api(kernel, "GetCurrentThreadId", d)
        self.launch = api(kernel, "CreateProcessW", b, s, wt.LPWSTR, p, p, b, d, p, s, ct.POINTER(Startup),
                          ct.POINTER(Process))
        self.job = api(kernel, "CreateJobObjectW", h, p, s)
        self.assign = api(kernel, "AssignProcessToJobObject", b, h, h)
        self.cancel = api(kernel, "TerminateJobObject", b, h, wt.UINT)
        self.resume = api(kernel, "ResumeThread", d, h)
        self.wait = api(kernel, "WaitForSingleObject", d, h, d)
        self.status = api(kernel, "GetExitCodeProcess", b, h, ct.POINTER(d))
        self.terminate = api(kernel, "TerminateProcess", b, h, wt.UINT)
        self.close = api(kernel, "CloseHandle", b, h)

    def name(self, handle):
        buffer = ct.create_unicode_buffer(256)
        checked(self.info(handle, 2, buffer, ct.sizeof(buffer), None))  # UOI_NAME
        return buffer.value

    def input_name(self):
        desktop = checked(self.active(0, False, 1))  # DESKTOP_READOBJECTS
        try:
            return self.name(desktop)
        finally:
            checked(self.release(desktop))


def probe(api, expected):
    if api.name(checked(api.current(api.thread()))) != expected or api.input_name() == expected:
        raise RuntimeError("The test did not inherit an isolated desktop")


def worker(api, expected, command):
    probe(api, expected)
    # Verify the same Popen path used for players before opening any windows.
    subprocess.run([sys.executable, "-B", __file__, "--probe", expected], check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    return subprocess.call([sys.executable, "-B", "-u", *command]) if command else 0


def run(api, command, timeout):
    before = api.input_name()
    name = "IfscapeQA-" + uuid.uuid4().hex
    start = Startup(cb=ct.sizeof(Startup), desktop=name)
    process = Process()
    args = [sys.executable, "-B", "-u", __file__, "--worker", name, *command]
    line = ct.create_unicode_buffer(subprocess.list2cmdline(args))
    desktop = checked(api.create(name, None, None, 0, 3, None))  # READOBJECTS | CREATEWINDOW
    job, attached, checks = None, False, 0
    try:
        job = checked(api.job(None, None))
        # CREATE_SUSPENDED keeps all descendants in this test's unnamed job.
        checked(api.launch(sys.executable, line, None, None, False, 4, None, None, ct.byref(start), ct.byref(process)))
        attached = checked(api.assign(job, process.process))
        if api.resume(process.thread) == 0xffffffff:
            raise ct.WinError(ct.get_last_error())
        started = time.monotonic()
        while True:
            state = api.wait(process.process, 250)
            if api.input_name() != before:
                raise RuntimeError("Input desktop changed during test")
            checks += 1
            if state == 0:
                break
            if state != 258:  # WAIT_TIMEOUT
                raise ct.WinError(ct.get_last_error())
            if timeout and time.monotonic() - started > timeout:
                raise TimeoutError(f"Isolated test exceeded {timeout} seconds")
        code = wt.DWORD()
        checked(api.status(process.process, ct.byref(code)))
    finally:
        if attached:
            api.cancel(job, 1)  # Also close any abandoned child of the test.
        elif process.process:
            api.terminate(process.process, 1)
        if process.process:
            api.wait(process.process, 5000)
        for handle in (process.thread, process.process, job):
            if handle:
                api.close(handle)
        checked(api.release(desktop))
    print(f"Input desktop unchanged at {checks} checks. Test exit {code.value}.", file=sys.stderr)
    return code.value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.platform != "win32":
        parser.error("A Windows desktop session is required")
    api = Windows()
    if sys.argv[1:2] == ["--worker"]:
        return worker(api, sys.argv[2], sys.argv[3:])
    if sys.argv[1:2] == ["--probe"]:
        return probe(api, sys.argv[2])
    parser.add_argument("--check", action="store_true", help="Probe desktop inheritance without starting a test")
    parser.add_argument("--timeout", type=int, default=0, help="Maximum seconds, 0 for no limit")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Python test file followed by its arguments")
    args = parser.parse_args()
    if args.timeout < 0 or args.check == bool(args.command):
        parser.error("Choose --check or a test file, with an optional nonnegative --timeout")
    if args.command and (Path(args.command[0]).suffix.lower() != ".py" or not Path(args.command[0]).is_file()):
        parser.error("Expected a Python test script")
    return run(api, args.command, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
