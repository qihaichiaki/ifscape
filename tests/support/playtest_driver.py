"""Exercise the development player's own controls. The caller owns the host.

Use host.native(...) or host.browser(..., test=False). The native window stays
hidden. WM_CHAR verifies Unicode EDIT handling, not the desktop IME candidate UI.
No system input injection, clipboard, or changes to desktop settings are used.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import math
from pathlib import Path
import shutil
import struct
import time
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from tests.support.host import Native, Web


def _require(ok, reason):
    if not ok:
        raise AssertionError(reason)


# Playwright physical code, Windows virtual key, scan code including extended bit.
_KEYS = {
    "LEFT": ("ArrowLeft", 0x25, 0x14B), "RIGHT": ("ArrowRight", 0x27, 0x14D),
    "UP": ("ArrowUp", 0x26, 0x148), "DOWN": ("ArrowDown", 0x28, 0x150),
    "ENTER": ("Enter", 13, 0x1C), "SPACE": ("Space", 32, 0x39),
    "TAB": ("Tab", 9, 0x0F), "ESCAPE": ("Escape", 27, 1),
    "BACKSPACE": ("Backspace", 8, 0x0E), "DELETE": ("Delete", 0x2E, 0x153),
    "SHIFT": ("ShiftLeft", 0xA0, 0x2A), "CTRL": ("ControlLeft", 0xA2, 0x1D),
    "ALT": ("AltLeft", 0xA4, 0x38),
}
for _row, _start in (("1234567890", 2), ("QWERTYUIOP", 0x10), ("ASDFGHJKL", 0x1E), ("ZXCVBNM", 0x2C)):
    for _scan, _letter in enumerate(_row, _start):
        _KEYS[_letter] = (("Digit" if _letter.isdigit() else "Key") + _letter, ord(_letter), _scan)
for _i in range(1, 13):
    _KEYS[f"F{_i}"] = (f"F{_i}", 0x6F + _i, (0x3A if _i <= 10 else 0x4C) + _i)


def _pixel(x, y, width, height):
    """Inverse of Runtime::pointer, including the centered letterbox."""
    scale = min(width / 1280, height / 720)
    cw = max(1, math.floor(scale * 1280 + .5))
    ch = max(1, math.floor(scale * 720 + .5))
    return (width - cw) // 2 + x * cw / 1280, (height - ch) // 2 + y * ch / 720


class _Window:
    """Only the GLFW window of this live, hidden host and its two EDIT children."""

    def __init__(self, proc):
        _require("--hidden" in proc.args and proc.poll() is None, "Expected a live hidden player")
        self.proc = proc
        self.api = api = c.WinDLL("user32", use_last_error=True)
        callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

        def bind(function, result, *arguments):
            function.restype = result
            function.argtypes = arguments

        bind(api.EnumWindows, w.BOOL, callback, w.LPARAM)
        bind(api.GetWindowThreadProcessId, w.DWORD, w.HWND, c.POINTER(w.DWORD))
        bind(api.GetClassNameW, c.c_int, w.HWND, w.LPWSTR, c.c_int)
        bind(api.IsWindowVisible, w.BOOL, w.HWND)
        bind(api.GetDlgItem, w.HWND, w.HWND, c.c_int)
        bind(api.GetParent, w.HWND, w.HWND)
        bind(api.GetWindowLongW, w.LONG, w.HWND, c.c_int)
        bind(api.SetThreadDpiAwarenessContext, c.c_void_p, c.c_void_p)
        bind(api.GetClientRect, w.BOOL, w.HWND, c.POINTER(w.RECT))
        bind(api.GetWindowRect, w.BOOL, w.HWND, c.POINTER(w.RECT))
        bind(api.SetWindowPos, w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
        bind(api.SendMessageTimeoutW, c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM,
             w.UINT, w.UINT, c.POINTER(c.c_size_t))
        windows = []

        @callback
        def visit(hwnd, _):
            if self.owned(hwnd, "glfw30"):
                windows.append(hwnd)
            return True

        _require(api.EnumWindows(visit, 0) and len(windows) == 1, "Expected one GLFW window in test process")
        self.hwnd = windows[0]
        self.check()

    def owned(self, hwnd, kind):
        pid = w.DWORD()
        self.api.GetWindowThreadProcessId(hwnd, c.byref(pid))
        if pid.value != self.proc.pid:
            return False
        name = c.create_unicode_buffer(128)
        self.api.GetClassNameW(hwnd, name, len(name))
        return name.value.lower() == kind

    def check(self):
        _require(self.proc.poll() is None and self.owned(self.hwnd, "glfw30")
                 and not self.api.IsWindowVisible(self.hwnd), "Hidden test window is no longer available")

    def edit(self, field):
        self.check()
        child = self.api.GetDlgItem(self.hwnd, 0x4950 + field)
        _require(child and self.api.GetParent(child) == self.hwnd and self.owned(child, "edit"),
                 f"Missing native playtest EDIT {field}")
        return child

    @contextmanager
    def pixels(self):
        # Same temporary, thread-local coordinate context as tests/regression/input_edges.py.
        self.check()
        switch = self.api.SetThreadDpiAwarenessContext
        previous = switch(-4)
        _require(previous, "Cannot enter player pixel coordinates")
        try:
            yield
        finally:
            _require(switch(previous), "Cannot restore test thread DPI context")

    def send(self, message, parameter=0, bits=0, *, field=None):
        with self.pixels():
            target = self.hwnd if field is None else self.edit(field)
            result = c.c_size_t()
            ok = self.api.SendMessageTimeoutW(target, message, parameter, bits, 0x22, 5000, c.byref(result))
            _require(ok, f"Player message {message:#x} failed with Win32 error {c.get_last_error()}")
            return result.value

    def rect(self, client=True):
        rect = w.RECT()
        query = self.api.GetClientRect if client else self.api.GetWindowRect
        _require(query(self.hwnd, c.byref(rect)), "Cannot read player bounds")
        return rect.right - rect.left, rect.bottom - rect.top

    def resize(self, width, height):
        with self.pixels():
            ow, oh = self.rect(False)
            cw, ch = self.rect()
            # NOMOVE | NOZORDER | NOACTIVATE | NOOWNERZORDER. Never show the window.
            ok = self.api.SetWindowPos(self.hwnd, None, 0, 0, width + ow - cw, height + oh - ch, 0x216)
            _require(ok and self.rect() == (width, height), "Failed to resize hidden player client")
            self.check()

    def point(self, x, y):
        with self.pixels():
            px, py = _pixel(x, y, *self.rect())
        return (round(px) & 0xFFFF) | ((round(py) & 0xFFFF) << 16)

    def note(self, value):
        # WM_SETTEXT clears the control. WM_CHAR feeds UTF-16 code units individually.
        empty = c.create_unicode_buffer(1)
        _require(self.send(0x000C, 0, c.addressof(empty), field=0), "Cannot clear note")
        for (unit,) in struct.iter_unpack("<H", value.replace("\n", "\r").encode("utf-16-le")):
            self.send(0x0102, unit, 1, field=0)

    def read(self, field):
        # GetWindowText cannot retrieve an EDIT's contents across processes.
        size = self.send(0x000E, field=field) + 1
        text = c.create_unicode_buffer(size)
        count = self.send(0x000D, size, c.addressof(text), field=field)
        _require(count == size - 1, "Native input changed during read")
        return text.value.replace("\r\n", "\n")


class Driver:
    def __init__(self, player: Native | Web, output: Path):
        self.player = player
        self.output = Path(output)
        self.page = getattr(player, "page", None)
        self.window = _Window(player.proc) if self.page is None else None

    def state(self) -> dict:
        if self.page is not None:
            return self.page.evaluate("() => window.ifscape.inspect()")
        reply = self.player.send({"op": "inspect"})
        _require(reply["ok"], reply.get("errors"))
        return reply["final"]

    def wait(self, predicate: Callable[[dict], bool], timeout=10) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            state = self.state()
            if predicate(state):
                return state
            if time.monotonic() >= deadline:
                panel = state.get("playtest", {})
                raise TimeoutError(f"Player condition timed out after {timeout}s, frame={state.get('frame')}, "
                                   f"panel={panel.get('open')}, status={panel.get('status')!r}")
            time.sleep(.015)

    def key(self, name, down):
        code, vk, scan = _KEYS[name.upper()]
        if self.window:
            bits = 1 | (scan << 16) | (0 if down else 0xC0000000)
            self.window.send(0x0100 if down else 0x0101, vk, bits)
        else:
            (self.page.keyboard.down if down else self.page.keyboard.up)(code)

    def tap(self, name):
        self.key(name, True)
        self.key(name, False)

    def _canvas(self):
        return self.page.locator("#canvas").evaluate("""canvas => {
            const b=canvas.getBoundingClientRect();
            return [canvas.width,canvas.height,b.left,b.top,b.width,b.height];
        }""")

    def _css(self, x, y):
        width, height, left, top, cw, ch = self._canvas()
        px, py = _pixel(x, y, width, height)
        return left + px * cw / width, top + py * ch / height

    def click(self, x, y):
        if self.window:
            point = self.window.point(x, y)
            self.window.send(0x0200, 0, point)
            self.window.send(0x0201, 1, point)
            self.window.send(0x0202, 0, point)
        else:
            self.page.mouse.click(*self._css(x, y))

    def drag(self, x0, y0, x1, y1):
        if self.window:
            first, last = self.window.point(x0, y0), self.window.point(x1, y1)
            self.window.send(0x0200, 0, first)
            self.window.send(0x0201, 1, first)
            try:
                self.window.send(0x0200, 1, last)
            finally:
                self.window.send(0x0202, 0, last)
        else:
            mouse = self.page.mouse
            mouse.move(*self._css(x0, y0))
            mouse.down()
            try:
                mouse.move(*self._css(x1, y1), steps=6)
            finally:
                mouse.up()

    def resize(self, width, height):
        _require(width > 0 and height > 0, "Expected a positive client size")
        if self.window:
            self.window.resize(width, height)
            target = [width, height]
        else:
            self.page.set_viewport_size({"width": width, "height": height})
            self.page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            canvas = self._canvas()
            _require(canvas[4:] == [width, height], "Web player did not resize its canvas")
            target = canvas[:2]
        current = self.wait(lambda s: s["performance"]["viewport"] == target)
        drawn = current["performance"]["renderedFrames"]
        self.wait(lambda s: s["performance"]["viewport"] == target and s["performance"]["renderedFrames"] > drawn)

    def note(self, text):
        value = text.replace("\r\n", "\n").replace("\r", "\n")
        if self.window:
            # A hidden parent makes IsWindowVisible false even for a shown child.
            self.wait(lambda s: s["playtest"]["open"] and
                      self.window.api.GetWindowLongW(self.window.edit(0), -16) & 0x10000000)
            self.window.note(value)
        else:
            note = self.page.locator("#ifscape-note")
            note.click(timeout=10000)
            note.fill("")
            self.page.keyboard.insert_text(value)
        _require(self.read(0) == value, "Player changed the original note")

    def read(self, field) -> str:
        _require(field in (0, 1), "Invalid playtest field")
        if self.window:
            return self.window.read(field)
        return self.page.locator(("#ifscape-note", "#ifscape-details")[field]).input_value()

    def button(self, label):
        buttons = self.state()["playtest"]["buttons"]
        compact = "".join(label.split())
        found = next((b for b in buttons if b["label"] == label), None)
        if found is None:
            found = next((b for b in buttons if "".join(b["label"].split()).startswith(compact)), None)
        _require(compact and found, f"Missing button {label!r}; available: {[b['label'] for b in buttons]}")
        x, y, width, height = found["bounds"]
        self.click(x + width / 2, y + height / 2)

    def save(self, label="保存反馈") -> Path:
        """Keep an exact copy outside the disposable host. Never replace an earlier export."""
        if self.window:
            folder = self.player.folder / "local" / "userdata" / "feedback"
            before = set(folder.glob("*.iffeedback.json"))
            self.button(label)
            new = set(folder.glob("*.iffeedback.json")) - before
            if len(new) != 1:
                status = self.state()["playtest"]["status"]
                raise AssertionError(f"Expected one new native export, got {len(new)}, status={status!r}")
            source = new.pop()
            name = source.name
        else:
            with self.page.expect_download(timeout=10000) as event:
                self.button(label)
            download = event.value
            name = download.suggested_filename
            failure = download.failure()
            _require(failure is None, f"Feedback download failed: {failure}")
            source = download.path()
        _require(name == Path(name).name and name.endswith(".iffeedback.json"), "Invalid feedback filename")
        _require(self.state()["playtest"]["lastSaved"] == name, "Export differs from the player's saved ID")
        _require(source and source.is_file() and source.stat().st_size > 0, "Missing feedback bytes")
        self.output.mkdir(parents=True, exist_ok=True)
        target = self.output / name
        if target.resolve() != source.resolve():
            with source.open("rb") as data, target.open("xb") as result:
                shutil.copyfileobj(data, result)
        return target

    def open(self, file: Path):
        """Pass a file to the browser input. Native imports use the host's --feedback argument."""
        _require(self.page is not None, "Use --feedback at native startup")
        self.page.locator("#ifscape-import").set_input_files(str(Path(file).resolve(strict=True)))
