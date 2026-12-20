"""Run Studio with an isolated preference store and an installed desktop browser."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

PYTHON = [sys.executable, "-B", *(["-S"] if sys.flags.no_site else [])]
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.projects.project import scratch_dir, write_json
from toolchain.sessions.web import browser_path


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def command(entry):
    return [str(entry)] if entry else [*PYTHON, str(ROOT / "ifscape.py")]


def cli(*args, env=None, code=0, wait=1200, entry=None):
    p = subprocess.run([*command(entry), *map(str, args), "--json"],
                       env=env, cwd=entry.parent if entry else ROOT,
                       capture_output=True, encoding="utf-8", timeout=wait)
    result = json.loads(p.stdout)
    require(p.returncode == code, (result.get("error", result), p.stderr[-1000:]))
    return result


class Running:
    def __init__(
        self,
        project,
        home,
        *,
        share=True,
        use_build=False,
        build_dir=None,
        feedback=None,
        proposal=None,
        jobs=None,
        entry=None,
        serve_seconds=None,
        target="web",
    ):
        self.env = {**os.environ, "IFSCAPE_HOME": str(home), "PYTHONUTF8": "1"}
        self.entry = entry
        self.begin = time.perf_counter()
        args = [
            *command(entry),
            "studio",
            "open",
            str(project),
            *(["--target", target] if target else []),
            *(["--hidden"] if target in ("windows", None) else []),
            "--no-open",
            "--json",
            *(["--collaborate"] if share else []),
            *(["--serve-seconds", str(serve_seconds)] if serve_seconds else []),
            *(["--feedback", str(feedback)] if feedback else []),
            *(["--proposal", str(proposal)] if proposal else []),
            *(["--jobs", str(jobs)] if jobs is not None and not use_build else []),
            *(["--no-build"] if use_build else []),
            *(["--build-dir", str(build_dir)] if build_dir else []),
        ]
        self.proc = subprocess.Popen(args, cwd=entry.parent if entry else ROOT, env=self.env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, encoding="utf-8")
        first = self.proc.stdout.readline()
        if not first:
            raise RuntimeError(self.proc.stderr.read()[-2000:])
        self.info = json.loads(first)
        require(self.info["ok"], self.info.get("error"))
        self.url = self.info["url"]
        self.sid = self.info["session"]

    def cli(self, command, *args, **kwargs):
        return cli("studio", command, "--session", self.sid, *args, env=self.env, entry=self.entry, **kwargs)

    def state(self, full=False):
        return self.cli("state", *(["--full"] if full else []))

    def op(self, op, args=None, *, base=None, code=0):
        if base is None:
            base = self.state()["revision"]
        return self.cli("op", "--op", op, "--args", json.dumps(args or {}, ensure_ascii=False),
                        "--base", base, code=code)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.cli("close", wait=8)
                self.proc.wait(timeout=10)
            except Exception:
                if self.proc.poll() is None:
                    self.proc.terminate()
                    self.proc.wait(timeout=10)
        errors = self.proc.stderr.read()
        require(not errors.strip(), errors[-2500:])


@contextmanager
def server(project, home, **kwargs):
    running = Running(project, home, **kwargs)
    try:
        yield running
    finally:
        running.close()


@contextmanager
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        web = p.chromium.launch(headless=True, executable_path=browser_path())
        try:
            yield web
        finally:
            web.close()


def single_mount(page):
    """One Web iframe in Web mode. Native operations must never start one."""
    expected = 1 if page.locator("#studio").get_attribute("data-target") == "windows" else 2
    return len(page.frames) == expected


def before_resource_accept(page, callback):
    """Change an isolated fixture after candidate validation but before the write."""

    def intercept(route):
        if route.request.post_data_json.get("op") == "resources.accept":
            callback(route)
            page.unroute("**/ui", intercept)
        else:
            route.continue_()

    page.route("**/ui", intercept)


def page_for(web, running, size=(1600, 900), dpr=1):
    page = web.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=dpr)
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error.stack or error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto(running.url, wait_until="domcontentloaded")
    try:
        page.wait_for_timeout(500)
        require(not errors, errors)
        page.wait_for_selector("#busy[hidden]", state="attached", timeout=45000)
        # A scene can draw every object in code and have no entity rows.
        page.wait_for_selector(".root-node")
        page.wait_for_function("document.querySelector('#currentTicks').textContent.includes('帧')")
    except Exception as exc:
        raise AssertionError((errors, page.locator("body").inner_text()[-1200:])) from exc
    require(not errors, errors)
    return page, errors


@contextmanager
def freeze_with_pending(page, operation):
    """Let someone interact with the F8 panel before a queued Studio write takes effect."""
    held = []

    def matches(request):
        return request.url.endswith("/ui") and request.post_data_json.get("op") == operation

    def intercept(route):
        if not held and matches(route.request):
            held.append(route)
        else:
            route.continue_()

    page.route("**/ui", intercept)
    try:
        with page.expect_request(matches):
            page.keyboard.press("F8")
        page.wait_for_selector("#note")
        require(held, f"Expected a pending {operation} request")
        yield
    finally:
        if held:
            held[0].continue_()
        page.unroute("**/ui", intercept)
    reply = held[0].request.response().json()
    require(reply.get("ok"), (operation, reply.get("error")))
    page.wait_for_function(
        "n => Number(document.querySelector('.revision').textContent.slice(1)) >= n", arg=reply["revision"]
    )


def shot(page, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    page.evaluate("document.fonts.ready")
    require(not re.search(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+", page.locator("body").inner_text()),
            f"Machine path visible in {target.name}")
    page.screenshot(path=target, animations="disabled")
