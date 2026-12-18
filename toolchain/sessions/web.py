"""Loopback-only static hosting and browser-side replay execution."""

from __future__ import annotations

from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import sys
from threading import Thread

from toolchain.paths import TOOLS
from toolchain.projects.project import ROOT, Problem
from toolchain.workspace.workspace import guard


class LoopbackServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR can attach to an already listening endpoint.
    # Sharing a port would also share the browser's storage origin.
    allow_reuse_address = os.name != "nt"
    allow_reuse_port = False


class _StaticFiles(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm", ".js": "text/javascript", ".data": "application/octet-stream",
    }

    def target(self):
        from toolchain.workspace.inventory import private, protected_location
        root = Path(self.directory)
        path = guard(self.translate_path(self.path))
        protected = self.server.protected
        if (not path.is_relative_to(root) or protected_location(path, protected) or private(path) or
                any(name.lower() == ".git" for name in path.relative_to(root).parts)):
            raise Problem("private_path", "Private data is not part of the Web player.")
        if path.is_dir():
            for name in ("index.html", "index.htm"):
                candidate = guard(path / name)
                if protected_location(candidate, protected):
                    raise Problem("private_path", "Private data is not part of the Web player.")
                if candidate.is_file():
                    return candidate
        return path

    def send_head(self):
        try:
            self.target()
        except (OSError, ValueError, Problem):
            self.send_error(403)
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format, *args):
        pass


@contextmanager
def serve(folder: Path, port: int = 0, *, protected=()):
    handler = partial(_StaticFiles, directory=str(guard(folder)))
    with LoopbackServer(("127.0.0.1", port), handler) as server:
        server.protected = protected
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            worker.join()


def browser_path() -> str | None:
    custom = os.environ.get("IFSCAPE_BROWSER")
    if custom:
        if not Path(custom).is_file():
            raise Problem("missing_browser", f"IFSCAPE_BROWSER does not point to a browser: {custom}")
        return custom
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if base in os.environ:
            for exe in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                file = Path(os.environ[base]) / exe
                if file.is_file():
                    return str(file)
    return shutil.which("chromium") or shutil.which("google-chrome")


def replay(folder: Path, script: dict, width: int, height: int, timeout: int) -> dict:
    local_tools = TOOLS / "python"
    if local_tools.is_dir() and str(local_tools) not in sys.path:
        sys.path.insert(0, str(local_tools))
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise Problem("missing_playwright", "Web automation needs Playwright. See docs/reference/cli.md.") from exc
    diagnostics = []
    errors = []
    try:
        with serve(folder) as url, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True, timeout=timeout * 1000)
            try:
                page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
                page.set_default_timeout(timeout * 1000)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda item: diagnostics.append(item.text) if item.type in ("error", "warning") else None)
                page.goto(url + "?test=1", wait_until="domcontentloaded")
                ready = page.wait_for_function(
                    "window.ifscapeError || typeof window.ifscape?.run === 'function'"
                ).json_value()
                if ready is not True:
                    raise Problem("browser_startup", str(ready), browserLog=(errors + diagnostics)[-20:])
                # Queue the call so Playwright can enforce a timeout while the engine is stepping.
                page.evaluate("""script => {
                    const advance = start => {
                        try {
                            const report = script.pace
                                ? window.ifscape.control(start ? {op:"pace",script} : {op:"paceFrame"})
                                : window.ifscape.run(script);
                            if (report.pending) requestAnimationFrame(() => advance(false));
                            else window.__ifscapeCliResult = {report};
                        }
                        catch (e) { window.__ifscapeCliResult = {error: String(e)}; }
                    };
                    setTimeout(() => advance(true), 0);
                }""", script)
                result = page.wait_for_function(
                    "window.ifscapeError ? {error: window.ifscapeError} : window.__ifscapeCliResult"
                ).json_value()
                if result.get("error") or errors:
                    raise Problem("browser_runtime", result.get("error") or errors[0], browserLog=diagnostics[-20:])
                report = result.get("report")
                if not isinstance(report, dict):
                    raise Problem("invalid_report", "window.ifscape.run() did not return an object.")
                report["browser"] = {"version": browser.version, "log": diagnostics[-20:]}
                return report
            finally:
                browser.close()
    except Error as exc:
        raise Problem("browser_failure", str(exc), browserLog=(errors + diagnostics)[-20:]) from exc
