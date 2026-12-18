"""Exercise two existing, trusted Web exports with disposable browser data.

The second game should save on Enter (e.g. Lamplighter). Use an isolated task
directory and a new evidence directory. With --install every request goes to
the installed CLI, using the installation's real workspace configuration.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, browser_path, require
from playwright.sync_api import sync_playwright
from toolchain.workspace import locations, workspace
from toolchain.sessions import sessions
from toolchain.build.package import sha256
from toolchain.projects.project import read_object, write_json
from toolchain.sessions.web import serve
from toolchain.sessions.web_preview import PLAYER_FILES, RECONNECT


def endpoints(project, choice):
    game = workspace.playable(project)
    site = workspace.guard(choice or game["web"])
    record = next(item for item in game["webs"] if Path(item["path"]) == site)
    return game, site, workspace.guard(record["manifest"])


def files(site, manifest):
    return {"manifest": sha256(manifest),
            **{name: sha256(workspace.guard(site / name)) for name in sorted(PLAYER_FILES)}}


def released(port, timeout=10):
    begin = time.monotonic()
    while True:
        with socket.socket() as check:
            try:
                check.bind(("127.0.0.1", port))
                return round(time.monotonic() - begin, 3)
            except OSError:
                if time.monotonic() - begin > timeout:
                    raise
        time.sleep(.035)


class Trial:
    def __init__(self, cli, home, folder, report):
        self.cli, self.home, self.folder, self.report = cli, home, folder, report
        self.owned = {}
        self.owner = "qa-" + uuid.uuid4().hex[:12]

    def call(self, *args, failure=None):
        start = time.perf_counter()
        result = subprocess.run([*self.cli, "session", *args, "--json"], cwd=self.folder,
                                timeout=40, capture_output=True)
        elapsed = round((time.perf_counter() - start) * 1000, 1)
        require(len(result.stdout.splitlines()) == 1, result.stderr)
        data = json.loads(result.stdout)
        require(data["ok"] == (failure is None) == (result.returncode == 0), data)
        if failure:
            require(data["error"]["code"] == failure, data)
            self.report.setdefault("expectedErrors", []).append(data["error"])
        elif args[0] in ("start", "transfer"):
            row = data["session"]
            require(row["creator"] == self.owner and "key" not in row, "Unrelated instance")
            self.owned[row["id"]] = row
        self.report["calls"].append({"action": args[0], "elapsedMs": elapsed, "ok": data["ok"]})
        return data

    def start(self, game, site, *extra, port=0, mode="test", failure=None):
        return self.call("start", game["path"], "--site", site, "--owner", self.owner,
                         "--mode", mode, "--no-open", "--port", str(port), *extra, failure=failure)

    def status(self, row, state=None, tabs=None, reason=None):
        listing = self.call("list", "--id", row["id"])
        rows = listing["sessions"]
        require(len(rows) == 1 and rows[0]["copy"] == row["copy"], rows)
        now = rows[0]
        if os.name == "nt" and state in {"waiting", "running", "grace"} and now["state"] == state:
            require(listing["measured"] == listing["running"] == 1 and
                    0 < now["workingSetBytes"] == listing["workingSetBytes"] <= now["peakWorkingSetBytes"],
                    "Service working set could not be verified")
        for name, expected in (("state", state), ("tabs", tabs), ("reason", reason)):
            if expected is not None:
                require(now[name] == expected, (name, expected, now))
        self.report["observations"].append(now)
        return now

    def stop(self, row, failure=None):
        return self.call("stop", row["id"], "--owner", row["owner"], "--revision", str(row["revision"]),
                         failure=failure)

    def cleanup(self):
        # The simulated handoff is part of this test. Leave changed ownership,
        # ambiguous identities, the shared start lock and other tasks alone.
        removed = self.report.setdefault("cleaned", [])
        retained = []
        for sid, expected in self.owned.items():
            if sid in removed:
                continue
            try:
                self.close_owned(sid, expected)
                removed.append(sid)
            except Exception as exc:
                # One ambiguous record must not orphan another test instance.
                retained.append({"id": sid, "reason": str(exc)})
        if retained:
            self.report["retained"] = retained
            raise RuntimeError(f"Unconfirmed session cleanup: {retained}")

    def close_owned(self, sid, expected):
        actual = self.status(expected)
        for key in ("id", "copy", "path", "site", "owner", "revision", "creator", "pid", "created", "startedAt"):
            require(actual.get(key) == expected.get(key), f"Changed {key}; retained {sid}")
        if actual["state"] in {"waiting", "running", "grace"}:
            actual = self.stop(expected)["session"]
        require(actual["state"] == "exited", f"Unconfirmed exit, retaining {sid}")
        stamp = sessions._created(actual["pid"])
        require(stamp is not None and stamp != actual["created"], f"Unconfirmed process exit {sid}")
        file = workspace.guard(self.home / ".ifscape-sessions/web" / (sid + ".json"))
        saved = read_object(file)
        require(saved.get("creator") == self.owner and saved.get("state") == "exited" and
                saved.get("id") == sid and saved.get("created") == actual["created"] and
                saved.get("owner") == expected["owner"] and saved.get("endedAt") == actual["endedAt"] and
                "key" not in saved, f"Unexpected local record, retained {sid}")
        file.unlink()


def ready(page, url):
    page.goto(url)
    page.wait_for_selector("#loader[hidden]", state="attached", timeout=15000)
    require(not page.evaluate("Boolean(window.ifscape || window.Module)"), "Expected a retail player")


def foreground(test, browser, site):
    """The original serve entry keeps its terminal and now follows the last tab."""
    command = [*test.cli, "serve", site, "--port", "0", "--no-open", "--json"]
    with subprocess.Popen(command, cwd=test.folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as process:
        data = json.loads(process.stdout.readline())
        require(data["ok"] and data["lifetime"] == "page" and not data["opened"], data)
        page = browser.new_page()
        try:
            ready(page, data["url"])
        finally:
            begin = time.monotonic()
            page.close()
        require(process.wait(timeout=15) == 0, "Foreground preview did not exit normally")
        released(int(data["url"].rstrip("/").rsplit(":", 1)[1]))
        return round(time.monotonic() - begin, 3)


class BackgroundTab:
    """Use real visibility in this disposable browser's default context.

    Playwright emulates foreground focus for Page objects. Simply calling
    bring_to_front on a second one would leave the first one visible.
    """

    def __init__(self, browser, url):
        self.channel = browser.new_browser_cdp_session()
        self.tab = self.channel.send("Target.createTarget", {"url": url})["targetId"]
        self.session = self.channel.send("Target.attachToTarget", {"targetId": self.tab})["sessionId"]
        self.pending = {}
        self.index = 0
        self.channel.on("Target.receivedMessageFromTarget", self.received)
        until = time.monotonic() + 15
        while not self.evaluate("Boolean(document.querySelector('#loader')?.hidden)"):
            require(time.monotonic() < until, "Background player did not start")
            time.sleep(.05)
        self.evaluate("""const lifecycleEvents = [];
            for (const name of ['visibilitychange', 'freeze', 'resume'])
              document.addEventListener(name, () => lifecycleEvents.push(name + ':' + document.visibilityState));""")

    def received(self, event):
        if event["sessionId"] == self.session:
            response = json.loads(event["message"])
            if "id" in response:
                self.pending[response["id"]] = response

    def command(self, name, **params):
        self.index += 1
        message = json.dumps({"id": self.index, "method": name, "params": params})
        self.channel.send("Target.sendMessageToTarget", {"sessionId": self.session, "message": message})
        until = time.monotonic() + 4
        while self.index not in self.pending:
            require(time.monotonic() < until, f"No acknowledgement for {name}")
            time.sleep(.015)
            self.channel.send("Target.getTargetInfo", {"targetId": self.tab})
        response = self.pending.pop(self.index)
        require("result" in response, response)
        return response["result"]

    def evaluate(self, expression):
        value = self.command("Runtime.evaluate", expression=expression, returnByValue=True)
        require("exceptionDetails" not in value, value)
        return value["result"].get("value")

    def freeze(self):
        self.blank = self.channel.send("Target.createTarget", {"url": "about:blank"})["targetId"]
        until = time.monotonic() + 3
        while not self.evaluate("document.hidden"):
            require(time.monotonic() < until, "Expected an actual background tab")
            time.sleep(.05)
        self.command("Page.setWebLifecycleState", state="frozen")

    def resume(self):
        self.command("Page.setWebLifecycleState", state="active")
        self.channel.send("Target.activateTarget", {"targetId": self.tab})
        events = self.evaluate("lifecycleEvents")
        require("freeze:hidden" in events and "resume:hidden" in events, events)
        for target in (self.blank, self.tab):
            self.channel.send("Target.closeTarget", {"targetId": target})
        return events


def run(test, browser, first, second, evidence):
    a, site_a, manifest_a = first
    b, site_b, manifest_b = second
    check = lambda: [files(site_a, manifest_a), files(site_b, manifest_b)]
    report = test.report
    report.update(files=check(), browser=browser.version, inputs=[str(site_a), str(site_b)])
    context = browser.new_context(viewport={"width": 960, "height": 540}, device_scale_factor=1)
    page = context.new_page()
    start = time.perf_counter()
    one = test.start(a, site_a, "--serve-seconds", "120")["session"]
    ready(page, one["url"])
    report["readyMs"] = round((time.perf_counter() - start) * 1000, 1)
    test.status(one, "running", 1)
    again = test.start(a, site_a, "--serve-seconds", "120")
    require(again["reused"] and again["session"]["id"] == one["id"], "Repeated start opened a second server")
    page.reload()
    page.wait_for_selector("#loader[hidden]", state="attached")
    test.status(one, "running", 1)
    duplicate = context.new_page()
    ready(duplicate, one["url"])
    test.status(one, "running", 2)
    page.close()
    test.status(one, "running", 1)
    duplicate.keyboard.press("Enter", delay=70)
    duplicate.wait_for_timeout(300)
    duplicate.screenshot(path=evidence / "first.png")
    duplicate.close()
    test.status(one, "grace", 0)
    survivor = context.new_page()
    ready(survivor, one["url"])
    test.status(one, "running", 1)

    two = test.start(b, site_b, "--serve-seconds", "10")["session"]
    second_page = context.new_page()
    ready(second_page, two["url"])
    test.status(two, "running", 1)
    key = "ifscape:" + b["id"] + ":"
    read = """prefix => Object.entries(localStorage).filter(([k]) => k.startsWith(prefix)).sort()"""
    require(not second_page.evaluate(read, key), "Expected fresh, isolated storage")
    second_page.keyboard.press("Enter", delay=85)
    second_page.wait_for_function("prefix => Object.keys(localStorage).some(k => k.startsWith(prefix))",
                                  arg=key, timeout=5000)
    saved = second_page.evaluate(read, key)
    report["saveSlots"] = [name.removeprefix(key) for name, _ in saved]
    second_page.screenshot(path=evidence / "second.png")
    handoff = test.call("transfer", two["id"], "--owner", test.owner, "--revision", "1", "--to", "hub")["session"]
    require(handoff["mode"] == "play" and handoff["revision"] == 2 and handoff["owner"] == "hub", handoff)
    test.stop(two, failure="ownership_changed")
    test.start(a, site_a, port=two["port"], failure="port_unavailable")
    absent = test.start(a, site_a, "--first-page-seconds", "2", "--serve-seconds", "20", port=free_port())["session"]
    listed = test.call("list", "--project", a["path"])["sessions"]
    require(all(item["copy"] == one["copy"] for item in listed) and
            {one["id"], absent["id"]} <= {r["id"] for r in listed}, "Wrong project filter")

    # Native WebSocket keepalive survives full page freezing (no JS timers).
    tab = BackgroundTab(browser, two["url"])
    test.status(handoff, "running", 2)
    require(second_page.evaluate(read, key) == saved, "Save changed before closing")
    second_page.close()
    before_freeze = test.status(handoff, "running", 1)
    tab.freeze()
    start = time.monotonic()
    survivor.close()
    grace = test.status(one, "grace", 0)
    require(1 <= grace["remainingSeconds"] <= RECONNECT, grace)
    released(one["port"])
    report["lastPageToReusableSeconds"] = round(time.monotonic() - start, 3)
    test.status(one, "exited", 0, "last_page")
    test.status(absent, "exited", 0, "no_page")
    released(absent["port"])
    # Let at least one native ping/pong run while the transferred tab is frozen.
    # In that interval test an actual render-process crash in a separate context.
    crashed = test.start(a, site_a, "--grace-seconds", "2", "--serve-seconds", "30")["session"]
    isolated = browser.new_context()
    lost = isolated.new_page()
    ready(lost, crashed["url"])
    test.status(crashed, "running", 1)
    # The crashed renderer cannot acknowledge its own command. Address this
    # particular target via our dedicated browser and wait for the crash event.
    target = isolated.new_cdp_session(lost).send("Target.getTargetInfo")["targetInfo"]["targetId"]
    control = browser.new_browser_cdp_session()
    child = control.send("Target.attachToTarget", {"targetId": target})["sessionId"]
    with lost.expect_event("crash", timeout=5000):
        control.send("Target.sendMessageToTarget", {"sessionId": child,
                                                   "message": json.dumps({"id": 1, "method": "Page.crash"})})
    report["crashToReusableSeconds"] = released(crashed["port"], 12)
    test.status(crashed, "exited", 0, "last_page")
    isolated.close()
    test.status(handoff, "running", 1)
    # Check an independent foreground CLI host and a read while frozen.
    report["foregroundLastPageSeconds"] = foreground(test, browser, site_a)
    with closing(http.client.HTTPConnection("127.0.0.1", handoff["port"], timeout=3)) as client:
        client.request("GET", "/game.wasm")
        response = client.getresponse()
        require(response.status == 200 and response.read().startswith(b"\0asm"), "Second player unavailable")
    remaining = start + 16 - time.monotonic()
    if remaining > 0:
        time.sleep(remaining)
    frozen = test.status(handoff, "running", 1)
    require(frozen["pongs"] > before_freeze["pongs"], "No native heartbeat received while the page was frozen")
    report["nativePongs"] = frozen["pongs"] - before_freeze["pongs"]
    report["frozenSeconds"] = round(time.monotonic() - start, 2)
    report["lifecycleEvents"] = tab.resume()
    test.stop(handoff)
    released(handoff["port"])

    # Same browser, game id and storage origin. A stale stop must not close the
    # replacement listener, even when the previous port was bound successfully.
    steady = test.start(b, site_b, "--grace-seconds", "1", port=handoff["port"], mode="persistent")["session"]
    require(steady["url"] == handoff["url"] and steady["id"] != handoff["id"], steady)
    require(test.stop(handoff)["reused"], "Repeated stop should be idempotent")
    resumed = context.new_page()
    ready(resumed, steady["url"])
    require(resumed.evaluate(read, key) == saved, "Save unavailable after a fresh service start")
    report["saveReopened"] = True
    resumed.close()
    time.sleep(1.3)
    test.status(steady, "running", 0)
    still_open = context.new_page()
    reconnects = []
    still_open.on("websocket", lambda channel: reconnects.append(channel))
    ready(still_open, steady["url"])
    test.status(steady, "running", 1)
    test.stop(steady)
    released(steady["port"])
    still_open.wait_for_timeout(700)
    require(len(reconnects) == 1 and reconnects[0].is_closed(), "A stopped page retried the previous address")
    report["normalCloseWithTabOpen"] = True
    context.close()
    report["unchanged"] = report["files"] == check()
    require(report["unchanged"], "Web export changed")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--first-site", type=Path)
    parser.add_argument("--second-site", type=Path)
    parser.add_argument("--install", type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    args = parser.parse_args()
    require(args.scratch.is_dir(), "Use an existing task folder")
    with tempfile.TemporaryDirectory(prefix="preview-", dir=args.scratch) as temp:
        folder = Path(temp).absolute()
        os.environ.update(TMPDIR=str(folder), TEMP=str(folder), TMP=str(folder))
        if args.install:
            home = workspace.guard(args.install)
            os.environ["IFSCAPE_HOME"] = str(home)
            os.environ.pop("IFSCAPE_HUB_CONFIG", None)
            cli = [workspace.guard(home / "Ifscape.Cli.exe")]
            require(workspace.scope()["configured"], "Check the installed workspace policy first")
        else:
            home = folder
            os.environ["IFSCAPE_HOME"] = str(home)
            cli = [sys.executable, "-B", "-S", ROOT / "ifscape.py"]
        first = endpoints(args.first, args.first_site)
        second = endpoints(args.second, args.second_site)
        evidence = workspace.guard(args.reports)
        locations.protect_generated(evidence)
        evidence.mkdir(parents=True, exist_ok=False)
        report = {"ok": False, "entry": str(cli[-1]), "calls": [], "observations": []}
        if args.install:
            report["revision"] = read_object(workspace.guard(home / "package.json"))["revision"]
        test = Trial(cli, home, folder, report)
        try:
            # An unrelated static host must stay usable and return unmodified bytes.
            with serve(first[1]) as static, sync_playwright() as p:
                browser = p.chromium.launch(executable_path=browser_path(), headless=True, args=["--mute-audio"])
                try:
                    run(test, browser, first, second, evidence)
                finally:
                    browser.close()
                with closing(http.client.HTTPConnection(static.removeprefix("http://").rstrip("/"), timeout=3)) as client:
                    client.request("GET", "/")
                    require(client.getresponse().read() == (first[1] / "index.html").read_bytes(), "Static host changed")
                report["independentStaticHost"] = True
            released(int(static.rstrip("/").rsplit(":", 1)[1]))
        except BaseException as exc:
            report["error"] = str(exc) or type(exc).__name__
            raise
        finally:
            try:
                test.cleanup()
                report["ok"] = "error" not in report
            finally:
                write_json(evidence / "sessions.json", report)
        print(f'Web session launch, handoff, crash recovery and storage passed. '
              f'Last page to port release: {report["lastPageToReusableSeconds"]} s.')


if __name__ == "__main__":
    main()
