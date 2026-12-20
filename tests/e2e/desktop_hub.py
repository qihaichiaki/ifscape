"""Verify the installed Hub on a private Windows desktop.

Run via tests/support/isolated_desktop.py. Gallery reads the actual scope; create
requires disposable settings/build paths. Play uses a copy of the scope with
only two ports overridden, plus a dedicated, initially empty Web registry.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import isolated_desktop
from tests.support.host import ROOT, require
from tests.integration.session_preview import Trial, ready
from toolchain.paths import TOOLS
from toolchain.workspace import workspace
from toolchain.projects.project import read_object, write_json
from toolchain.sessions.web import browser_path

TITLE = "月落 星港"


def created_files(folder):
    """Only called on the new disposable basic template, never a user's project."""
    return {f.relative_to(folder).as_posix(): [f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).hexdigest()]
            for f in folder.rglob("*") if f.is_file()}


def launch_exe(install):
    return launch_window(install / "Ifscape.exe", "若境中心 · Ifscape Hub")


def launch_window(executable, title, *, env=None, cwd=None):
    """Execute Main in the real EXE and close only this process's own window."""
    user = ct.WinDLL("user32", use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    windows = []

    @callback
    def visit(hwnd, _):
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value == process.pid:
            buf = ct.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, buf, len(buf))
            if buf.value == title:
                windows.append(hwnd)
        return True

    start = time.monotonic()
    process = subprocess.Popen([executable], cwd=cwd or executable.parent, env=env)
    while not windows and time.monotonic() - start < 12 and process.poll() is None:
        user.EnumWindows(visit, 0)
        if not windows:
            time.sleep(.025)
    require(len(windows) == 1, f"No window for {executable.name}")
    elapsed = round((time.monotonic() - start) * 1000)
    time.sleep(1.5)
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(windows[0], ct.byref(pid))
    require(pid.value == process.pid and process.poll() is None, "Unexpected window owner")
    require(user.PostMessageW(windows[0], 0x10, 0, 0), f"{executable.name} did not receive WM_CLOSE")
    require(process.wait(timeout=10) == 0, f"{executable.name} did not exit normally")
    return {"windowMs": elapsed, "exitCode": process.returncode}


def answer_stop(worker, owner, *, confirm):
    """Answer only this isolated driver's own modal confirmation."""
    user = ct.WinDLL("user32", use_last_error=True)
    user.GetWindow.argtypes = [wt.HWND, wt.UINT]
    user.GetWindow.restype = wt.HWND
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.GetDlgItem.argtypes = [wt.HWND, ct.c_int]
    user.GetDlgItem.restype = wt.HWND
    user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user.IsWindowVisible.argtypes = [wt.HWND]
    pid = wt.DWORD()
    title, kind = ct.create_unicode_buffer(120), ct.create_unicode_buffer(40)
    thread = user.GetWindowThreadProcessId(owner, ct.byref(pid))
    require(worker.poll() is None and pid.value == worker.pid, "Wrong test window")
    user.GetWindowTextW(owner, title, 120)
    require(title.value == "若境中心 · Ifscape Hub", "Wrong test owner")
    dialogs = []
    callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    @callback
    def find(dialog, _):
        # On a non-input desktop a dialog may never become the active popup.
        if user.GetWindow(dialog, 4) == owner and user.IsWindowVisible(dialog):  # GW_OWNER
            user.GetClassNameW(dialog, kind, 40)
            if kind.value == "#32770":
                dialogs.append(dialog)
        return True

    deadline = time.monotonic() + 7
    while time.monotonic() < deadline and worker.poll() is None:
        user.EnumThreadWindows(thread, find, 0)
        if dialogs:
            dialog, = dialogs
            user.GetWindowThreadProcessId(dialog, ct.byref(pid))
            user.GetClassNameW(dialog, kind, 40)
            user.GetWindowTextW(dialog, title, 120)
            require(pid.value == worker.pid and kind.value == "#32770" and title.value == "若境中心",
                    "Unexpected dialog in test")
            # BM_CLICK on the Yes/No push button, no keyboard or mouse input.
            button = user.GetDlgItem(dialog, 6 if confirm else 7)
            require(button and user.PostMessageW(button, 0xF5, 0, 0), "No confirmation button")
            return
        time.sleep(.025)
    raise RuntimeError("Expected the test window's stop confirmation")


def studio(page, folder, index):
    page.wait_for_function("""() => document.querySelector('#busy')?.hidden &&
        document.querySelector('.node') && document.querySelector('#currentTicks')?.textContent.includes('帧')""")
    page.keyboard.press("F5")
    if not page.locator("iframe").count():
        page.wait_for_selector("#studio.playing")
        page.wait_for_function(
            r"() => Number(document.querySelector('#currentTicks')?.textContent.match(/(\d+)\s*帧/)?.[1]) > 2"
        )
        result = {"target": "windows", "currentTicks": page.locator("#currentTicks").inner_text()}
        page.screenshot(path=folder / f"studio-{index}.png")
        page.keyboard.press("Shift+F5")
        page.wait_for_function("!document.querySelector('#studio').classList.contains('playing')")
        page.close()
        return result
    page.wait_for_selector("#previewButton[data-state=running]")
    page.click("#previewButton")
    page.click('#previewPanel [data-limit="30"]')
    page.wait_for_selector('#previewButton[data-limit="30"][data-state="running"]')
    page.wait_for_timeout(1300)
    result = {key: page.locator("#" + key).text_content()
              for key in ["currentTicks", "previewFps", "previewSteps", "previewMs"]}
    result["target"] = "web"
    require(float(result["previewFps"]) > 0, result)
    page.screenshot(path=folder / f"studio-{index}.png")
    page.click('#previewPanel [data-limit="0"]')
    page.wait_for_selector('#previewButton[data-limit="0"]')
    page.click("#previewClose")
    page.keyboard.press("Shift+F5")
    page.wait_for_function("!document.querySelector('#studio').classList.contains('playing')")
    page.close()
    return result


def ports():
    with socket.socket() as a, socket.socket() as b:
        for sock in (a, b):
            sock.bind(("127.0.0.1", 0))
        return [a.getsockname()[1], b.getsockname()[1]]


def run(args, report, pw):
    install = workspace.guard(args.install)
    cli = install / "Ifscape.Cli.exe"
    os.environ["IFSCAPE_HOME"] = str(install)
    os.environ.pop("IFSCAPE_HUB_CONFIG", None)
    require(workspace.scope()["configured"], "Configure a workspace before launching this test")
    work = workspace.guard(args.work)
    out = workspace.guard(args.reports)
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    report["revision"] = read_object(install / "package.json")["revision"]

    def query(*command):
        p = subprocess.run([cli, *command, "--json"], cwd=work, timeout=120, capture_output=True)
        data = json.loads(p.stdout)
        require(p.returncode == 0 and data["ok"], data.get("error"))
        return data

    ids = args.games
    games = [g for g in query("hub", "library")["games"] if not g["sample"]]
    selection = [g for ident in ids for g in games if g.get("id") == ident]
    require(len(selection) == 2 and [g["id"] for g in selection] == ids, "Need two unique project ids")
    browser = trial = None
    obstruction = None
    if args.fail_first:
        require(args.mode == "create", "--fail-first is only for isolated creation tests")
    if args.mode == "gallery":
        report["executable"] = launch_exe(install)
        report["integrity"] = query("hub", "verify")
        require(report["integrity"]["revision"] == report["revision"], "Receipt and CLI disagree")
        report["copies"] = [g.get("copy", "") for g in games]
        usage = query("hub", "space")
        report["space"] = usage["total"]
        report["spaceMs"] = usage["elapsedMs"]
    else:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
    if args.mode == "create":
        paths = query("paths", "get")["paths"]
        for key in ("studio", "feedback", "build", "saves", "cache"):
            require(Path(paths[key]["path"]).is_relative_to(Path(os.environ["TMPDIR"])),
                    "First isolate this new candidate's data and build locations")
        # Exercise an actual refresh after a scope change, including the old
        # recently opened path. Only this test process sees the edited copy.
        policy = read_object(workspace.policy().file)
        write_json(work / "scope.json", policy)
        os.environ["IFSCAPE_HUB_CONFIG"] = str(work / "scope.json")
        if args.fail_first:
            # Both precompiled Lua hosts and source builds need this private
            # lock directory. A file there must block the build without being
            # replaced. Only this fresh, disposable installation is involved.
            obstruction = workspace.guard(Path(paths["cache"]["path"]) / "locks")
            obstruction.parent.mkdir(parents=True, exist_ok=True)
            with obstruction.open("xb") as fixture:
                fixture.write(b"Hub test, refuse unmanaged build output")
    if args.mode == "play":
        require(not query("session", "list")["sessions"], "Choose a new test installation")
        policy = read_object(workspace.policy().file)
        policy["ports"] = dict(zip([g["path"] for g in selection], ports()))
        write_json(work / "scope.json", policy)
        os.environ["IFSCAPE_HUB_CONFIG"] = str(work / "scope.json")
        trial = Trial([cli], install, work, report)
        trial.owner = "hub"

    env = dict(os.environ, IFSCAPE_TEST_TITLE=TITLE, IFSCAPE_TEST_GAMES=",".join(ids),
               IFSCAPE_TEST_VERIFIED=str(report.get("integrity", {}).get("checked", 0)))
    env["IFSCAPE_TEST_RETRY"] = "1" if args.fail_first else "0"
    worker = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-File",
                               Path(__file__).with_suffix(".ps1"), install, out, args.mode, work],
                              cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    done, tabs, extra, persistent = False, [], None, None
    try:
        for line in worker.stdout:
            event, _, arg = line.decode("utf-8", errors="replace").strip().partition(" ")
            if event == "READY":
                report["readyMs"] = int(arg)
            elif event in ("COPIES", "RELOAD"):
                require(report["copies"] == arg.split(","), "WPF library differs from CLI")
                report[event.lower() + "Match"] = True
            elif event == "LAST_SELECTION":
                require(arg == ids[1], "Stale storage selection")
                report["selectedDuringScan"] = arg
                report["fullPaths"] = True
            elif event == "COMPACT_OK":
                report["compactLayout"] = True
            elif event == "BYTES":
                require(int(arg) == report["space"]["bytes"], "WPF total differs from CLI")
                report["spaceMatch"] = True
            elif event == "SPACE_MS":
                report["wpfSpaceMs"] = int(arg)
            elif event == "OPEN_MS":
                report.setdefault("studioLaunchMs", []).append(int(arg))
            elif event == "RETRY":
                require(args.fail_first and obstruction is not None and
                        workspace.guard(obstruction).read_bytes() == b"Hub test, refuse unmanaged build output",
                        "Unexpected cache conflict")
                folder = work / "Flat" / TITLE
                require(read_object(folder / "game.json")["id"] == arg, "Failed launch lost the project")
                report["retryId"] = arg
                obstruction.rename(work / "verified-fixture.txt")
                worker.stdin.write(b"continue\n")
                worker.stdin.flush()
            elif event == "HIDE_RECENT":
                require(report["created"][-1] == arg, "Wrong selected copy before changing scope")
                recent = [g.get("id") for g in query("hub", "library")["games"][:2]]
                require(recent == report["created"][::-1], "Wrong recent projects")
                hidden = work / "Depth" / TITLE
                policy["exclude"].append(str(hidden))
                write_json(work / "scope.json", policy)
                require(arg not in [g.get("id") for g in query("hub", "library")["games"]],
                        "Excluded recent still returned by CLI")
                worker.stdin.write(b"continue\n")
                worker.stdin.flush()
            elif event == "HIDDEN":
                require(report["created"][-1] == arg, "UI checked the wrong excluded record")
                report["exclusionRefresh"] = True
            elif event == "OPEN":
                require(arg.startswith("http://127.0.0.1:"), "Unexpected browser destination")
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(30000)
                if args.mode == "create":
                    page.goto(arg, wait_until="domcontentloaded")
                    try:
                        report["studio"].append(studio(page, out, len(report["studio"])))
                    except Exception:
                        page.screenshot(path=out / "failure.png")
                        raise
                else:
                    row, = [r for r in query("session", "list", "--active")["sessions"] if r["url"] == arg]
                    game, = [g for g in selection if g["copy"] == row["copy"]]
                    require(row["url"] == arg and row["owner"] == "hub" and row["copy"] == game["copy"]
                            and row["port"] == policy["ports"][game["path"]], "Wrong Web origin or owner")
                    if row["id"] in trial.owned:
                        require(len(trial.owned) == 1 and extra is None, "Unexpected reused session")
                        extra = page
                        ready(extra, arg)
                        trial.status(row, "running", tabs=2)
                    else:
                        trial.owned[row["id"]] = row
                        ready(page, arg)
                        tabs.append(page)
                        if row["mode"] == "persistent":
                            persistent = row
            elif event == "CLOSE_EXTRA":
                extra.close()
                tabs[0].reload()
                tabs[0].wait_for_selector("#loader[hidden]", state="attached")
                trial.status(next(iter(trial.owned.values())), "running", tabs=1)
            elif event == "CHECK_BUDGET":
                budget = query("hub", "budget", "--memory-mib", "1")
                hosts = {r["pid"] for r in budget["processes"] if r["kind"] == "web"}
                require(hosts == {r["pid"] for r in trial.owned.values()} and len(hosts) == 2, "Wrong Web workers")
                require(budget["status"] == "over" and budget["workingSetBytes"] > 1024 ** 2,
                        "Budget status differs between Hub and CLI")
                report["memory"] = budget
                worker.stdin.write(b"continue\n")
                worker.stdin.flush()
            elif event == "CLOSE_FIRST":
                tabs[0].close()
            elif event == "CLOSE_LAST":
                require(len(query("session", "list", "--active")["sessions"]) == 1, "Expected one survivor")
                tabs[1].reload()
                tabs[1].wait_for_selector("#loader[hidden]", state="attached")
                tabs[1].close()
            elif event == "CLOSE_PERSISTENT":
                require(persistent and len(tabs) == 3, "Missing persistent player")
                tabs[2].close()
            elif event in ("CANCEL_STOP", "CONFIRM_STOP"):
                current = trial.status(persistent, "running", tabs=0)
                require(current["owner"] == "hub" and current["revision"] == persistent["revision"],
                        "Changed owner during confirmation")
                answer_stop(worker, int(arg), confirm=event == "CONFIRM_STOP")
                report["stopCancelled" if event == "CANCEL_STOP" else "stopConfirmed"] = True
            elif event == "FORM_RETAINED":
                report["selectionRetained"] = True
            elif event == "CREATED":
                name = "Flat" if not report["created"] else "Depth"
                folder = work / name / TITLE
                require(read_object(folder / "game.json")["id"] == arg, "Wrong new ID")
                require(query("validate", folder)["project"] == arg, "Invalid project")
                report["created"].append(arg)
                if name == "Flat":
                    original = created_files(folder)
            elif event == "DONE":
                done = True
            elif event == "FAILED":
                raise RuntimeError(arg)
        require(worker.wait(timeout=20) == 0 and done, "WPF driver did not finish")
        if args.mode == "create":
            os.environ.pop("IFSCAPE_HUB_CONFIG", None)
            require(len(set(report["created"])) == 2 and len(report["studio"]) == 4, "Missed a creation or reopen")
            require(report.get("exclusionRefresh"), "Missing exclusion refresh")
            require(not args.fail_first or report.get("retryId") == report["created"][0], "Wrong retry id")
            require("game.json" in original and original == created_files(work / "Flat" / TITLE),
                    "Creation conflict changed files in the original project")
            report["conflictUnchangedFiles"] = len(original)
            require([g.get("id") for g in query("hub", "library")["games"][:2]] == report["created"][::-1],
                    "Recent copies did not survive Hub exit")
        if trial:
            require(len(trial.owned) == 3 and extra and persistent, "Expected two normal and one persistent instance")
            for row in trial.owned.values():
                trial.status(row, "exited", reason="stopped" if row == persistent else "last_page")
    finally:
        if browser:
            browser.close()
        if trial:
            trial.cleanup()
        worker.stdin.close()
        worker.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path)
    parser.add_argument("--mode", choices=("gallery", "create", "play"), default="gallery")
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--games", nargs=2, required=True)
    parser.add_argument("--fail-first", action="store_true",
                        help="Exercise recovery on a brand new, isolated Studio engine build")
    args = parser.parse_args()
    windows = isolated_desktop.Windows()
    name = windows.name(windows.current(windows.thread()))
    require(name.startswith("IfscapeQA-"), "Run via tests/support/isolated_desktop.py")
    isolated_desktop.probe(windows, name)
    os.environ["IFSCAPE_TEST_DESKTOP"] = name
    sys.path.insert(0, str(TOOLS / "python"))
    from playwright.sync_api import sync_playwright
    report = {"mode": args.mode, "studio": [], "created": [], "calls": [], "observations": []}
    with sync_playwright() as pw:
        run(args, report, pw)
    write_json(args.reports / "hub.json", dict(report, ok=True))
    print("Installed Hub verified", args.mode, report["readyMs"], "ms")


if __name__ == "__main__":
    main()
