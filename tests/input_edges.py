"""Input and replay regressions in real players. No desktop-wide input injection."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

from host import ROOT, browser, native, require
from package_support import DIST, VERSION, extract, now
from tools.cli.project import scratch_dir, read_object, write_json

KEYS = {"SHIFT": ("ShiftLeft", "ShiftRight"), "CTRL": ("ControlLeft", "ControlRight"),
        "ALT": ("AltLeft", "AltRight"), "ENTER": ("Enter", "NumpadEnter")}


def win_keys(host):
    """Send paired key messages only to our hidden player's own GLFW window."""
    import ctypes as c
    from ctypes import wintypes as w
    api = c.WinDLL("user32", use_last_error=True)
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    windows = []

    @callback
    def visit(hwnd, _):
        pid = w.DWORD()
        api.GetWindowThreadProcessId(w.HWND(hwnd), c.byref(pid))
        if pid.value == host.proc.pid:
            name = c.create_unicode_buffer(128)
            api.GetClassNameW(w.HWND(hwnd), name, len(name))
            if name.value == "GLFW30":
                windows.append(hwnd)
        return True

    api.EnumWindows(visit, 0)
    require(len(windows) == 1, f"Expected one hidden GLFW window in test process, got {len(windows)}")
    codes = {"ShiftLeft": (0xA0, 0x2A), "ShiftRight": (0xA1, 0x36),
             "ControlLeft": (0xA2, 0x1D), "ControlRight": (0xA3, 0x11D),
             "AltLeft": (0xA4, 0x38), "AltRight": (0xA5, 0x138),
             "Enter": (13, 0x1C), "NumpadEnter": (13, 0x11C)}

    def send(name, down):
        vk, scan = codes[name]
        bits = 1 | (scan << 16) | (0 if down else 0xC0000000)
        result = c.c_size_t()
        ok = api.SendMessageTimeoutW(w.HWND(windows[0]), 0x100 if down else 0x101,
                                     w.WPARAM(vk), w.LPARAM(bits), 2, 5000, c.byref(result))
        require(ok, f"Failed to send test message to player: {c.get_last_error()}")
    return send


def aliases(host, emit):
    results = {}
    for logical, pair in KEYS.items():
        for first, other in (pair, pair[::-1]):
            host.send({"op": "clear"})
            seen = []
            for code, down in [(first, True), (other, True), (first, False), (other, False)]:
                emit(code, down)
                report = host.send({"op": "inspect"})
                require(report["ok"], report["errors"])
                seen.append(logical in report["final"]["input"]["keys"])
            require(seen == [True, True, True, False], (logical, first, seen))
            results[first] = seen
    return results


def clicks(host, page=None):
    results = {}
    for label, press, end in [("inside", 485, 485), ("outside", 490, 490),
                              ("leave", 485, 490), ("enter", 490, 485)]:
        host.send({"op": "pause", "value": True}, {"op": "reset"})
        if page:
            page.mouse.move(press, 410)
            page.mouse.down()
            page.mouse.move(end, 410)
            page.mouse.up()
        else:
            host.send({"op": "mouse", "x": press, "y": 410, "button": "LEFT", "down": True},
                      {"op": "mouse", "x": end, "y": 410, "button": "LEFT", "down": False})
        inputs = host.send({"op": "inspect"})["final"]["input"]
        require(inputs["presses"] == [{"button": "LEFT", "position": [press, 410]}], inputs)
        require(inputs["mouse"] == [end, 410] and not inputs["buttons"], inputs)
        result = host.send({"op": "step", "frames": 1})
        phase = result["final"]["state"]["phase"]
        require(result["ok"] and phase == ("playing" if press == 485 else "menu"), (label, phase))
        require("presses" not in result["final"]["input"], "Old edge visible after step")
        results[label] = phase
    return results


def comparison(web, temp):
    with browser(web) as player:
        paths = []
        for index in range(2):
            replay = player.page.evaluate("s=>ifscape.run(s)", {"steps": [{"op": "advance", "frames": 19}]})
            require(replay["ok"], replay["errors"])
            paths.append(temp / f"replay-{index}.json")
            write_json(paths[-1], replay)
    summary = {}
    for mode, options, code in [("default", [], 1), ("simulation", ["--simulation"], 0)]:
        proc = subprocess.run([sys.executable, str(ROOT / "ifscape.py"), "compare", *paths, *options, "--json"],
                              capture_output=True, timeout=30)
        require(proc.returncode == code, proc.stdout[:500])
        path = temp / (mode + ".json")
        path.write_bytes(proc.stdout)
        summary[mode] = read_object(path)
    require([x["path"] for x in summary["default"]["differences"]] == ["/generation"], summary)
    require(summary["simulation"]["changed"] == 0, summary)
    return summary


def test_players(win, web, temp):
    with native(win / "tide.exe") as host:
        windows = {"keys": aliases(host, win_keys(host)), "clicks": clicks(host)}
    windows["released"] = host.released
    with browser(web, test=False) as host:
        page = host.page
        host.send({"op": "pause", "value": True})
        keyboard = page.keyboard
        chromium = {"browser": host.version, "keys": aliases(host, lambda code, down:
                    (keyboard.down if down else keyboard.up)(code)), "clicks": clicks(host, page)}
        keyboard.down("ShiftLeft")
        keyboard.down("ShiftRight")
        page.mouse.down()
        page.evaluate("window.dispatchEvent(new Event('blur'))")
        page.mouse.move(485, 410)
        page.mouse.up()
        keyboard.up("ShiftLeft")
        keyboard.up("ShiftRight")
        after = host.send({"op": "inspect"})["final"]["input"]
        require(not after["keys"] and not after["buttons"] and "presses" not in after, after)
        chromium["blur"] = after
    chromium["released"] = host.released
    return {"windows": windows, "web": chromium, "compare": comparison(web, temp)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="input-", dir=scratch_dir()) as tmp:
        work = Path(tmp)
        packages = {p: extract(args.dist, "tide-" + p, work / p) for p in ("windows", "web")}
        results = test_players(work / "windows", work / "web", work)
    report = {"version": VERSION, "finishedUtc": now(), "packages": packages, **results}
    write_json(args.reports / "input-edges.json", report)
    print("Input and same-page replay checks passed", results["web"]["browser"])


if __name__ == "__main__":
    main()
