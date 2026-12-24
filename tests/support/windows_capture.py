"""Windows test window lookup, targeted messages and guarded client capture."""

from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import time

from tests.support.host import require
from tests.support.isolated_desktop import Windows as DesktopAPI
from PIL import ImageGrab


class Windows:
    """Address only the expected player process and its own visible client area."""

    def __init__(self):
        user = ct.WinDLL("user32", use_last_error=True)
        kernel = ct.WinDLL("kernel32", use_last_error=True)

        def api(lib, name, result, *arguments):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, arguments
            return fn

        ptr = ct.POINTER(wt.DWORD)
        self.find = api(user, "FindWindowExW", wt.HWND, wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
        self.owner = api(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ptr)
        self.post = api(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.client = api(user, "GetClientRect", wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
        self.visible = api(user, "IsWindowVisible", wt.BOOL, wt.HWND)
        self.foreground = api(user, "GetForegroundWindow", wt.HWND)
        self.iconic = api(user, "IsIconic", wt.BOOL, wt.HWND)
        self.to_screen = api(user, "ClientToScreen", wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
        self.at_point = api(user, "WindowFromPoint", wt.HWND, wt.POINT)
        self.top = api(user, "GetTopWindow", wt.HWND, wt.HWND)
        self.neighbor = api(user, "GetWindow", wt.HWND, wt.HWND, wt.UINT)
        self.rect = api(user, "GetWindowRect", wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
        self.awareness = api(user, "SetThreadDpiAwarenessContext", ct.c_void_p, ct.c_void_p)
        self.desktops = DesktopAPI()
        self.open = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        self.image = api(kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, ptr)
        self.close = api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)

    def pid(self, window):
        pid = wt.DWORD()
        self.owner(window, ct.byref(pid))
        return pid.value

    def capture_region(self, window, pid):
        """Pillow on Windows may sample screen coordinates even with window=."""
        owner = wt.DWORD()
        thread = self.owner(window, ct.byref(owner))
        require(thread and owner.value == pid, "Test window changed ownership")
        api = self.desktops
        require(
            api.name(api.current(thread)) == api.name(api.current(api.thread())) == api.input_name(),
            "Screen capture refused on a non-input desktop",
        )
        require(
            self.foreground() == window and self.visible(window) and not self.iconic(window),
            "Test window is not in the foreground",
        )
        point, size = wt.POINT(), wt.RECT()
        require(
            self.client(window, ct.byref(size))
            and self.to_screen(window, ct.byref(point))
            and size.right > 0
            and size.bottom > 0,
            "Missing test window",
        )
        left, top = point.x, point.y
        right, bottom = left + size.right, top + size.bottom
        for x, y in (
            (left, top),
            (right - 1, top),
            (left, bottom - 1),
            (right - 1, bottom - 1),
            ((left + right) // 2, (top + bottom) // 2),
        ):
            require(self.at_point(wt.POINT(x, y)) == window, "Test client is clipped or covered")
        # Check even a small overlapping popup away from the sampled points.
        # Only window bounds are queried. Never copy the screen to find occluders.
        other, seen = self.top(None), set()
        while other != window:
            require(other and other not in seen, "Window order changed while checking visibility")
            seen.add(other)
            if self.visible(other) and not self.iconic(other):
                bounds = wt.RECT()
                require(self.rect(other, ct.byref(bounds)), "Window bounds changed")
                require(
                    bounds.right <= left
                    or right <= bounds.left
                    or bounds.bottom <= top
                    or bottom <= bounds.top
                    or bounds.left >= bounds.right
                    or bounds.top >= bounds.bottom,
                    "Test client is covered",
                )
            other = self.neighbor(other, 2)  # GW_HWNDNEXT
        return left, top, size.right, size.bottom

    def capture(self, window, pid):
        previous = self.awareness(-4)  # Per-monitor physical pixels.
        require(previous, "Cannot check physical window bounds")
        try:
            region = self.capture_region(window, pid)
            frame = ImageGrab.grab(window=window)
            require(
                self.capture_region(window, pid) == region and frame.size == region[2:],
                "Test window moved or changed size during capture",
            )
            return frame
        finally:
            self.awareness(previous)

    def lookup(self, klass, title, path, expected_pid):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            window = None
            while window := self.find(None, window, klass, title):
                pid = self.pid(window)
                if not pid or expected_pid != pid:
                    continue
                if klass == "GLFW30" and not self.visible(window):
                    continue
                process = self.open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
                if not process:
                    continue
                value = ct.create_unicode_buffer(32768)
                length = wt.DWORD(len(value))
                if self.image(process, 0, value, ct.byref(length)) and Path(value.value) == path:
                    return window, pid, process
                self.close(process)
            time.sleep(0.025)
        raise TimeoutError(f"Window for {path.name} did not open")

    def message(self, window, pid, message, key=0):
        require(self.pid(window) == pid, "Test window changed ownership")
        require(self.post(window, message, key, 0), "Window message failed")
