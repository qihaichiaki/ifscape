"""Real packaged-player test clients. No global input or audio settings are touched."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.sessions.live import wait_for
from toolchain.projects.project import read_object, write_json, scratch_dir
from toolchain.sessions.web import serve, browser_path


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def report_error(player, message):
    """Use the player's published data layout in diagnostics, including paths with mixed slashes."""
    if isinstance(player, Native):
        root = player.exe.parent / "data"
        for prefix in (str(root), root.as_posix()):
            for separator in ("\\", "/"):
                message = message.replace(prefix + separator, "data/")
    return message


def released(stats):
    require(stats.get("sessionActive") is False and stats.get("luaVMs", 0) == stats.get("luaBytes", 0) == 0 and
            all(stats.get(k) == 0 for k in ("liveFiles", "liveBytes", "decodedBytes", "gpuObjects")),
            f"Resources still alive: {stats}")


class Native:
    def __init__(self, folder: Path, exe: Path, paused: bool, record: Path | None, feedback: Path | None = None, *, associated=False):
        self.folder = folder
        self.exe = exe
        self.released = None
        self.latency = time.perf_counter()
        # Keep only Windows system paths in the loader's PATH. Use a working
        # directory that has neither source nor a game data subdirectory.
        env = os.environ.copy()
        system = os.environ["SystemRoot"]
        env["PATH"] = os.pathsep.join([str(Path(system) / "System32"), system])
        env["LOCALAPPDATA"] = str(folder / "local")
        (folder / "local").mkdir(exist_ok=True)
        if associated:
            # Only for an explicitly associated disposable test copy.
            env.pop("IFSCAPE_HOME", None)
        else:
            env["IFSCAPE_HOME"] = str(folder / "local")
        args = [str(exe), "--control-dir", str(folder), "--hidden"]
        if paused:
            args.append("--paused")
        if record:
            args.extend(["--record", str(record.resolve())])
        if feedback:
            args.extend(["--feedback", str(feedback.resolve())])
        with (folder / "player.log").open("wb") as log:
            self.proc = subprocess.Popen(args, cwd=folder, env=env, stdout=log, stderr=log,
                                         stdin=subprocess.DEVNULL)

    def wait(self, name):
        return wait_for(self.folder, self.folder / name, time.monotonic() + 45, self.proc.pid)

    def ready(self):
        info = self.wait("ready.json")
        self.startup = (time.perf_counter() - self.latency) * 1000
        require(info["pid"] == self.proc.pid, "Wrong native player")

    def send(self, *steps):
        return self.command({"steps": list(steps)})

    def command(self, request):
        token = uuid.uuid4().hex
        pending = self.folder / (token + ".writing")
        write_json(pending, request)
        pending.replace(self.folder / (token + ".request"))
        return self.wait(token + ".response")

    def patch(self, name, data):
        # Only used with the disposable render fixture, never with player installations.
        target = self.exe.parent / "data" / name
        previous = target.read_bytes()
        target.write_bytes(data)
        accepted = False
        try:
            response = self.send({"op": "reload"})
            accepted = response["ok"]
            return response
        finally:
            if not accepted:
                target.write_bytes(previous)

    def close(self):
        if self.proc.poll() is None:
            self.send({"op": "quit"})
        self.released = self.wait("stopped.json")
        require(self.proc.wait(timeout=10) == 0, "Nonzero player exit")
        released(self.released)


@contextmanager
def native(exe: Path, paused=True, record: Path | None = None, feedback: Path | None = None, *, associated=False):
    with tempfile.TemporaryDirectory(prefix="ifscape-player-", dir=scratch_dir()) as root:
        host = Native(Path(root), exe.resolve(), paused, record, feedback, associated=associated)
        try:
            host.ready()
            yield host
            host.close()
        finally:
            # Limit cleanup on test failure to the exact child started above.
            if host.proc.poll() is None:
                host.proc.terminate()
                host.proc.wait(timeout=15)


class Web:
    def __init__(self, page):
        self.page = page
        self.released = None

    def send(self, *steps):
        return self.page.evaluate("steps => window.ifscape.control({steps})", list(steps))

    def patch(self, name, data):
        return self.page.evaluate("""([name, data]) => window.ifscape.patch(
            name, Uint8Array.from(atob(data), c => c.charCodeAt(0))
        )""", [name, base64.b64encode(data).decode()])

    def close(self):
        self.released = self.page.evaluate("window.ifscape.stop()")
        released(self.released)
        require(not self.page.locator("#ifscape-note, #ifscape-details, #ifscape-import").count(),
                "Development fields still attached after stop")


@contextmanager
def browser(folder: Path, *, test=True, executable=None, size=(1280, 720), route="", dpr=1):
    from playwright.sync_api import sync_playwright
    with serve(folder) as url, sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=executable or browser_path(), headless=True)
        errors = []
        try:
            page = app.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=dpr)
            page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            start = time.perf_counter()
            page.goto(url + route + ("?test=1" if test else ""), wait_until="domcontentloaded")
            ready = page.wait_for_function("window.ifscapeError || !!window.ifscape").json_value()
            require(ready is True, f"Web startup error: {ready}")
            host = Web(page)
            host.startup = (time.perf_counter() - start) * 1000
            host.version = app.version
            yield host
            host.close()
            require(not errors, f"Browser errors: {errors}")
        finally:
            app.close()


def capture(host, name):
    reply = host.send({"op": "capture", "name": name})
    require(reply["ok"], reply.get("errors"))
    item = reply["captures"][0]
    if "file" in item:
        return Path(item["file"]).read_bytes()
    return base64.b64decode(item["dataUrl"].split(",", 1)[1], validate=True)
