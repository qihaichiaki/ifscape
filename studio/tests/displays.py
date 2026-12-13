"""Windows desktop test. Only the short-lived browser started by this test may be moved."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import sys
import time

from browser import browser_path, require, server, shot


class Monitor(c.Structure):
    _fields_ = [("size", w.DWORD), ("bounds", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


MonitorCallback = c.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, c.POINTER(w.RECT), w.LPARAM)
WindowCallback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


class Desktop:
    def __init__(self):
        api = self.api = c.WinDLL("user32", use_last_error=True)
        self.pid = None
        self.screens = {}

        def bind(name, result, *arguments):
            fn = getattr(api, name)
            fn.argtypes, fn.restype = arguments, result

        bind("SetThreadDpiAwarenessContext", c.c_void_p, c.c_void_p)
        bind("EnumDisplayMonitors", w.BOOL, w.HDC, c.POINTER(w.RECT), MonitorCallback, w.LPARAM)
        bind("GetMonitorInfoW", w.BOOL, w.HMONITOR, c.POINTER(Monitor))
        bind("MonitorFromWindow", w.HMONITOR, w.HWND, w.DWORD)
        bind("EnumWindows", w.BOOL, WindowCallback, w.LPARAM)
        bind("GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
        bind("IsWindowVisible", w.BOOL, w.HWND)
        bind("GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
        bind("GetDpiForWindow", w.UINT, w.HWND)
        bind("SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)

    def __enter__(self):
        @MonitorCallback
        def screen(handle, _, bounds, data):
            item = Monitor()
            item.size = c.sizeof(item)
            if not self.api.GetMonitorInfoW(handle, c.byref(item)):
                return False
            self.screens[handle] = item
            return True

        self.previous = self.api.SetThreadDpiAwarenessContext(-4)
        require(self.previous, "Cannot read physical display coordinates")
        if not self.api.EnumDisplayMonitors(None, None, screen, 0):
            self.__exit__()
            raise OSError("Failed to read display layout")
        return self

    def __exit__(self, *_):
        self.api.SetThreadDpiAwarenessContext(self.previous)

    def owned(self, hwnd):
        pid = w.DWORD()
        self.api.GetWindowThreadProcessId(hwnd, c.byref(pid))
        return self.pid and pid.value == self.pid and self.api.IsWindowVisible(hwnd)

    def window(self, page):
        # Lookup is restricted to the new test process. Never inspect another
        # application's window titles or dispatch system keyboard/mouse input.
        expected = page.title()
        require(expected, "Expected the test page's window title")
        matches = []

        @WindowCallback
        def find(hwnd, _):
            if self.owned(hwnd):
                text = c.create_unicode_buffer(300)
                self.api.GetWindowTextW(hwnd, text, len(text))
                if expected in text.value:
                    matches.append(hwnd)
            return True

        for _ in range(60):
            matches.clear()
            self.api.EnumWindows(find, 0)
            if len(matches) == 1:
                return matches[0]
            page.wait_for_timeout(80)
        raise AssertionError("Missing or ambiguous window in the test browser")

    def describe(self, hwnd, page, target):
        require(self.owned(hwnd) and self.api.MonitorFromWindow(hwnd, 0) == target, "Panel on the wrong screen")
        info = self.screens[target]
        bounds = info.bounds
        ratio = self.api.GetDpiForWindow(hwnd) / 96
        page.wait_for_function("scale=>Math.abs(devicePixelRatio-scale)<.02", arg=ratio)
        layout = page.evaluate("""() => {
            const button = document.querySelector('#dockAgain') || document.querySelector('#menu button');
            const box = button.getBoundingClientRect();
            return {ratio:devicePixelRatio, viewport:[innerWidth,innerHeight],
                    hit:button.contains(document.elementFromPoint(box.left+box.width/2,box.top+box.height/2)),
                    overflow:document.body.scrollWidth > innerWidth+1};
        }""")
        require(layout["hit"] and not layout["overflow"], layout)
        return {**layout, "primary": bool(info.flags & 1), "dpi": round(ratio*96),
                "size": [bounds.right-bounds.left, bounds.bottom-bounds.top],
                "negativeX": bounds.left < 0, "negativeY": bounds.top < 0}

    def move(self, page, target, width, height):
        hwnd = self.window(page)
        area = self.screens[target].work
        # No activation or change to z-order. Give Windows a chance to apply
        # the DPI change before requesting the final window size.
        for flags in (0x15, 0x14):
            scale = self.api.GetDpiForWindow(hwnd)/96
            require(self.owned(hwnd), "Test browser exited")
            require(self.api.SetWindowPos(hwnd, None, area.left+40, area.top+45,
                    min(round(scale*width), area.right-area.left-80),
                    min(round(scale*height), area.bottom-area.top-90), flags), "Could not move test browser")
            page.wait_for_timeout(350)
        return self.describe(hwnd, page, target)


def detach(page, name, errors):
    page.locator('[data-tab="'+name+'"]').click(button="right")
    with page.expect_popup() as pending:
        page.get_by_role("menuitem", name="拆到独立窗口").click()
    panel = pending.value
    panel.on("pageerror", lambda error: errors.append(error.stack or str(error)))
    panel.wait_for_selector("#panel-"+name)
    panel.wait_for_function("document.styleSheets.length && getComputedStyle(document.body).display==='flex'")
    return panel


def exercise(desktop, web, project, home, out, target):
    primary = next(k for k, v in desktop.screens.items() if v.flags & 1)
    second = next(k for k, v in desktop.screens.items() if not v.flags & 1)
    # Ask only our isolated Playwright browser for its own process ID.
    session = web.new_browser_cdp_session()
    try:
        desktop.pid = next(p["id"] for p in session.send("SystemInfo.getProcessInfo")["processInfo"]
                           if p["type"] == "browser")
    finally:
        session.detach()

    with server(project.path, home, use_build=True, build_dir=target) as running:
        context = web.new_context(no_viewport=True)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
        page.goto(running.url, wait_until="domcontentloaded")
        page.wait_for_selector("#busy[hidden]", state="attached", timeout=45000)
        page.wait_for_selector('[data-node="pilot"]')
        main = desktop.move(page, primary, 1536, 990)
        inspector = detach(page, "inspector", errors)
        side = desktop.move(inspector, second, 530, 840)
        page.locator('[data-node="pilot"]').click()
        inspector.wait_for_selector('input[data-path="/entities/pilot/position"]')
        speed = inspector.locator('input[data-path="/config/speed"]')
        require(speed.input_value() == "240", "Detached inspector did not follow selection")
        speed.fill("267")
        speed.press("Enter")
        page.wait_for_selector("#menu .changed-dot")
        until = time.monotonic()+12
        while True:
            state = running.state(True)
            if state["dirty"] and state["runtime"]["config"]["speed"] == 267:
                break
            require(time.monotonic() < until, "Detached edit did not reach player")
            page.wait_for_timeout(100)
        require(state["selection"] == "pilot" and not state["runtime"]["input"]["keys"], "Input crossed windows")
        shot(inspector, out/"second-inspector.png")
        page.locator('[data-action="undo"]').first.click()
        inspector.wait_for_function("document.querySelector('[data-path=\"/config/speed\"]').value==='240'")
        page.locator('[data-action="layouts"]').click()
        page.get_by_role("menuitem", name="找回独立窗口").click()
        page.wait_for_selector('#right [data-tab="inspector"]')
        require(inspector.is_closed() and not running.state()["dirty"], "Lost inspector or draft after recovery")

        # Detach from a monitor on the left or above the primary. Check the
        # actual screen before repositioning anything. Open the tree menu here.
        moved = desktop.move(page, second, 1460, 950)
        tree = detach(page, "tree", errors)
        tree.wait_for_timeout(300)
        popup = desktop.describe(desktop.window(tree), tree, second)
        node = tree.locator('[data-node="wind2"]')
        require(node.locator("small").is_visible() and node.locator("small").inner_text() == "wind2",
                "Detached tree lost the ID of an object with a shared name")
        node.click(button="right")
        menu = tree.get_by_role("menuitem", name="检查对象")
        menu.wait_for()
        require(not page.locator('#popup').is_visible(), "Context menu opened on the other screen")
        shot(tree, out/"second-tree.png")
        menu.click()
        page.wait_for_selector('input[data-path="/entities/wind2/position"]')
        tree.locator("#dockAgain").click()
        page.wait_for_selector('#left [data-tab="tree"]')
        require(tree.is_closed() and running.state()["selection"] == "wind2" and not errors, errors)
        page.locator("#menu button").filter(has_text="文件").click()
        page.get_by_role("menuitem", name="关闭工作台").click()
        require(running.proc.wait(timeout=15) == 0 and not errors, errors)
        context.close()
        return {"tested": True, "primary": main, "inspector": side, "moved": moved, "tree": popup,
                "screenCount": len(desktop.screens), "selectionLinked": True, "editUndone": True,
                "recovered": True, "localMenu": True, "closed": True, "browser": web.version}


def run(project, home, out, target):
    from playwright.sync_api import sync_playwright
    require(sys.platform == "win32", "The native display test requires Windows")
    with Desktop() as desktop:
        if len(desktop.screens) < 2:
            return {"tested": False, "reason": "singleMonitor", "screenCount": len(desktop.screens)}
        with sync_playwright() as p:
            # Command-line window bounds would also force the child popup onto
            # the primary display. Move just the test windows individually.
            app = p.chromium.launch(headless=False, executable_path=browser_path())
            try:
                return exercise(desktop, app, project, home, out, target)
            finally:
                app.close()
