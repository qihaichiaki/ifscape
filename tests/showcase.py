"""Check both real showcase ZIPs, the native launcher and the HTTP landing page."""
from __future__ import annotations

import argparse
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import tempfile
import time

import host
from host import ROOT, require
from package_support import DIST, GAMES, VERSION, entrypoints, extract, now
from tools.cli.project import read_object, scratch_dir, write_json
from tools.cli.web import serve, browser_path
from tools.cli.package import sha256
from PIL import ImageGrab, Image, ImageChops, ImageStat
import io


def screenshot(path, expected):
    from PIL import Image, ImageStat
    with Image.open(path) as image:
        require(image.size == expected, f"Snapshot size {image.size}")
        require(min(ImageStat.Stat(image.convert("RGB")).stddev) > 15, "Blank showcase")
    return {"file": path.name, "dimensions": list(expected), "sha256": sha256(path)}


class Windows:
    """Address only the launcher or the exact game image inside this freshly extracted folder."""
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
        self.open = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        self.image = api(kernel, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, ptr)
        self.wait = api(kernel, "WaitForSingleObject", wt.DWORD, wt.HANDLE, wt.DWORD)
        self.exit_code = api(kernel, "GetExitCodeProcess", wt.BOOL, wt.HANDLE, ptr)
        self.close = api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)

    def pid(self, window):
        pid = wt.DWORD()
        self.owner(window, ct.byref(pid))
        return pid.value

    def lookup(self, klass, title, path, expected_pid=None):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            window = None
            while window := self.find(None, window, klass, title):
                pid = self.pid(window)
                if not pid or (expected_pid and expected_pid != pid):
                    continue
                if klass == "GLFW30" and not self.visible(window):
                    continue
                process = self.open(0x101000, False, pid)  # synchronize and query own child's image
                if not process:
                    continue
                value = ct.create_unicode_buffer(32768)
                length = wt.DWORD(len(value))
                if self.image(process, 0, value, ct.byref(length)) and Path(value.value) == path:
                    return window, pid, process
                self.close(process)
            time.sleep(.025)
        raise TimeoutError(f"Window for {path.name} did not open")

    def message(self, window, pid, message, key=0):
        require(self.pid(window) == pid, "Test window changed ownership")
        require(self.post(window, message, key, 0), "Window message failed")

    def launch(self, launcher, number, game, directory):
        exe = directory / game / (game + ".exe")
        title = read_object(exe.parent / "data/game.json")["title"]
        start = time.perf_counter()
        self.message(*launcher, 0x0100, ord(str(number)))
        window, pid, process = self.lookup("GLFW30", title, exe)
        elapsed = time.perf_counter() - start
        try:
            rect = wt.RECT()
            valid = self.client(window, ct.byref(rect))
            time.sleep(.4)
            self.message(window, pid, 0x0010)  # WM_CLOSE through the application's message loop
            require(self.wait(process, 15000) == 0, "Player did not close")
            code = wt.DWORD()
            require(self.exit_code(process, ct.byref(code)) and code.value == 0, f"Game exit {code.value}")
            require(valid and rect.right > 0 and rect.bottom > 0, "Empty client area")
            return {"title": title, "clientSize": [rect.right, rect.bottom], "shortcut": number,
                    "visibleAfterMs": round(elapsed * 1000, 2), "exitCode": code.value}
        finally:
            self.close(process)


def check_windows(directory, work, report):
    api = Windows()
    exe = directory / "Ifscape.exe"
    env = os.environ.copy()
    system = Path(os.environ["SystemRoot"])
    env["PATH"] = os.pathsep.join(map(str, (system / "System32", system)))
    env["LOCALAPPDATA"] = str(work / "profile")
    env.pop("IFSCAPE_HOME", None)
    saves = work / "isolated" / "userdata/saves"
    env["IFSCAPE_HOME"] = str(work / "isolated")
    write_json(saves / "vale/save-journey.json", {"muted": True, "best": 0})
    (saves / "tide").mkdir()
    (saves / "tide/save-muted.json").write_text("true", encoding="utf-8")
    output = report / "launcher-windows.png"
    result = {"directDLLs": entrypoints(exe), "players": {}}
    require("--snapshot".encode("utf-16-le") not in exe.read_bytes(), "Launcher includes writable diagnostics")
    player = subprocess.Popen([str(exe)], cwd=work, env=env)
    try:
        window, pid, process = api.lookup("IfscapeShowcase", None, exe, player.pid)
        try:
            time.sleep(.25)
            frame = ImageGrab.grab(window=window)
            frame.save(output)
            result["screenshot"] = screenshot(output, frame.size)
            for number, name in enumerate(GAMES, 1):
                result["players"][name] = api.launch((window, pid), number, name, directory)
        finally:
            api.message(window, pid, 0x0010)
            api.close(process)
        result["exitCode"] = player.wait(timeout=15)
        require(result["exitCode"] == 0, "Launcher failed")
    finally:
        if player.poll() is None:
            player.terminate()
            player.wait(timeout=10)
    return result


def check_browser(directory, report):
    from playwright.sync_api import sync_playwright
    errors, outside = [], []
    with serve(directory) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path(), headless=True)
        try:
            page = browser.new_page(device_scale_factor=1)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("request", lambda req: outside.append(req.url) if not req.url.startswith((url, "data:", "blob:")) else None)
            page.goto(url)
            page.wait_for_function("Array.from(document.images).every(i=>i.complete && i.naturalWidth===1280)")
            result = {"version": browser.version, "sizes": [], "players": {}}
            for width, height in [(390, 844), (800, 600), (1024, 768), (1360, 850)]:
                page.set_viewport_size({"width": width, "height": height})
                stats = page.evaluate("""() => ({
                    width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,
                    cards:[...document.links].map(a=>[a.getAttribute("href"),a.clientWidth,
                        a.scrollWidth,a.querySelector('.play').getBoundingClientRect().right])
                })""")
                require(stats["scrollWidth"] == width and [c[0] for c in stats["cards"]] == ["tide/", "vale/"], stats)
                require(all(scroll <= w + 1 and right <= width for _, w, scroll, right in stats["cards"]), stats)
                result["sizes"].append(stats)
            output = report / "launcher-web.png"
            page.screenshot(path=str(output))
            result["screenshot"] = screenshot(output, (width, height))
            for index, name in enumerate(GAMES):
                if index == 0:
                    page.keyboard.press("1")
                else:
                    page.locator('a[href="vale/"]').click()
                page.wait_for_url(url + name + "/")
                page.wait_for_selector("#loader[hidden]", state="attached")
                require(page.evaluate("!window.ifscape && !window.Module"), "Expected standalone web player")
                opening = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
                page.keyboard.press("Enter")
                page.wait_for_timeout(450)
                entered = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
                delta = ImageStat.Stat(ImageChops.difference(opening, entered)).mean
                require(min(delta) > 4 and min(ImageStat.Stat(entered).stddev) > 10, (name, delta))
                result["players"][name] = {"input": "Enter", "meanDelta": delta, "size": list(entered.size)}
                page.go_back()
                page.wait_for_url(url)
                page.locator('a[href="vale/"]').wait_for()
            require(not errors and not outside, errors + outside)
            result.update(pageErrors=errors, externalRequests=outside)
            return result
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local/release")
    args = parser.parse_args()
    reports = args.reports.resolve()
    bundles = read_object(reports / "bundles.json")
    require(bundles["version"] == VERSION, "Version mismatch")
    result = {"version": VERSION, "startedUtc": now()}
    with tempfile.TemporaryDirectory(prefix="showcase-qa-", dir=scratch_dir()) as temp:
        for item in bundles["releases"]:
            platform = item["platform"]
            folder = Path(temp) / "若境 体验包" / platform
            package = extract(args.dist, Path(item["archive"]).stem, folder)
            require(item["sha256"] == package["sha256"], "Wrong release")
            check = check_windows(folder, Path(temp), reports) if platform == "windows" else check_browser(folder, reports)
            result[platform] = {**package, **check}
            print(platform, check["players"], flush=True)
    require(set(result) >= {"windows", "web"}, "Missing platform")
    result.update(ok=True, finishedUtc=now())
    write_json(reports / "showcase.json", result)


if __name__ == "__main__":
    main()
