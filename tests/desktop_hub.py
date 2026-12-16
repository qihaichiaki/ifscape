"""Verify the installed Hub on a private Windows desktop. See docs/EXPORT.md.

Run via tests/isolated_desktop.py. Gallery reads the actual scope; create
requires disposable settings/build paths. Play uses a copy of the scope with
only two ports overridden, plus a dedicated, initially empty Web registry.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import isolated_desktop
from host import ROOT, require
from session_preview import Trial, ready
from tools.cli import workspace
from tools.cli.project import read_object, write_json
from tools.cli.web import browser_path

TITLE = "月落 星港"


def launch_exe(install):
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
            if buf.value == "若境中心 · Ifscape Hub":
                windows.append(hwnd)
        return True

    start = time.monotonic()
    process = subprocess.Popen([install / "Ifscape.exe"], cwd=install)
    while not windows and time.monotonic() - start < 12 and process.poll() is None:
        user.EnumWindows(visit, 0)
        if not windows:
            time.sleep(.025)
    require(len(windows) == 1, "No installed Hub window")
    elapsed = round((time.monotonic() - start) * 1000)
    time.sleep(1.5)
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(windows[0], ct.byref(pid))
    require(pid.value == process.pid and process.poll() is None, "Unexpected window owner")
    require(user.PostMessageW(windows[0], 0x10, 0, 0), "Hub did not receive WM_CLOSE")
    require(process.wait(timeout=10) == 0, "Hub did not exit normally")
    return {"windowMs": elapsed, "exitCode": process.returncode}


def studio(page, folder, index):
    page.wait_for_function("""() => document.querySelector('#busy')?.hidden &&
        document.querySelector('.node') && document.querySelector('#currentTicks')?.textContent.includes('帧')""")
    page.keyboard.press("F5")
    page.wait_for_selector("#previewButton[data-state=running]")
    page.click("#previewButton")
    page.click('#previewPanel [data-limit="30"]')
    page.wait_for_selector('#previewButton[data-limit="30"][data-state="running"]')
    page.wait_for_timeout(1300)
    result = {key: page.locator("#" + key).text_content()
              for key in ["currentTicks", "previewFps", "previewSteps", "previewMs"]}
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
    if args.mode == "gallery":
        report["executable"] = launch_exe(install)
        report["copies"] = [g.get("copy", "") for g in games]
        report["space"] = query("hub", "space")["total"]
    else:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
    if args.mode == "create":
        paths = query("paths", "get")["paths"]
        for key in ("studio", "feedback", "build", "saves"):
            require(Path(paths[key]["path"]).is_relative_to(Path(os.environ["TMPDIR"])),
                    "First isolate this new candidate's data and build locations")
    if args.mode == "play":
        require(not query("session", "list")["sessions"], "Choose a new test installation")
        policy = read_object(workspace.policy().file)
        policy["ports"] = dict(zip([g["path"] for g in selection], ports()))
        write_json(work / "scope.json", policy)
        os.environ["IFSCAPE_HUB_CONFIG"] = str(work / "scope.json")
        trial = Trial([cli], install, work, report)
        trial.owner = "hub"

    env = dict(os.environ, IFSCAPE_TEST_TITLE=TITLE, IFSCAPE_TEST_GAMES=",".join(ids))
    worker = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-File",
                               Path(__file__).with_suffix(".ps1"), install, out, args.mode, work],
                              cwd=work, stdout=subprocess.PIPE, env=env)
    done, tabs = False, []
    try:
        for line in worker.stdout:
            event, _, arg = line.decode("utf-8", errors="replace").strip().partition(" ")
            if event == "READY":
                report["readyMs"] = int(arg)
            elif event in ("COPIES", "RELOAD"):
                require(report["copies"] == arg.split(","), "WPF library differs from CLI")
                report[event] = True
            elif event == "BYTES":
                require(int(arg) == report["space"]["bytes"], "WPF total differs from CLI")
                report["spaceMatch"] = True
            elif event == "OPEN":
                require(arg.startswith("http://127.0.0.1:"), "Unexpected browser destination")
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(30000)
                if args.mode == "create":
                    page.goto(arg, wait_until="domcontentloaded")
                    report["studio"].append(studio(page, out, len(report["studio"])))
                else:
                    game = selection[len(tabs)]
                    row, = query("session", "list", "--project", game["path"])["sessions"]
                    require(row["url"] == arg and row["owner"] == "hub" and row["copy"] == game["copy"]
                            and row["port"] == policy["ports"][game["path"]], "Wrong Web origin or owner")
                    trial.owned[row["id"]] = row
                    ready(page, arg)
                    tabs.append(page)
            elif event == "CLOSE_FIRST":
                tabs[0].close()
            elif event == "CLOSE_LAST":
                require(len(query("session", "list", "--active")["sessions"]) == 1, "Expected one survivor")
                tabs[1].reload()
                tabs[1].wait_for_selector("#loader[hidden]", state="attached")
                tabs[1].close()
            elif event == "CREATED":
                name = "Flat" if not report["created"] else "Depth"
                folder = work / name / TITLE
                require(read_object(folder / "game.json")["id"] == arg, "Wrong new ID")
                require(query("validate", folder)["project"] == arg, "Invalid project")
                report["created"].append(arg)
            elif event == "DONE":
                done = True
            elif event == "FAILED":
                raise RuntimeError(arg)
        require(worker.wait(timeout=20) == 0 and done, "WPF driver did not finish")
        if args.mode == "create":
            require(len(set(report["created"])) == 2 and len(report["studio"]) == 4, "Missed a creation or reopen")
            require([g["id"] for g in query("hub", "library")["games"][:2]] == report["created"][::-1],
                    "Recent copies did not survive Hub exit")
        if trial:
            require(len(trial.owned) == 2, "Expected two independent Web instances")
            for row in trial.owned.values():
                trial.status(row, "exited", reason="last_page")
    finally:
        if browser:
            browser.close()
        if trial:
            trial.cleanup()
        worker.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path)
    parser.add_argument("--mode", choices=("gallery", "create", "play"), default="gallery")
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--games", nargs=2, required=True)
    args = parser.parse_args()
    windows = isolated_desktop.Windows()
    name = windows.name(windows.current(windows.thread()))
    require(name.startswith("IfscapeQA-"), "Run via tests/isolated_desktop.py")
    isolated_desktop.probe(windows, name)
    os.environ["IFSCAPE_TEST_DESKTOP"] = name
    sys.path.insert(0, str(ROOT / ".tools/python"))
    from playwright.sync_api import sync_playwright
    report = {"mode": args.mode, "studio": [], "created": [], "calls": [], "observations": []}
    with sync_playwright() as pw:
        run(args, report, pw)
    write_json(args.reports / "hub.json", dict(report, ok=True))
    print("Installed Hub verified", args.mode, report["readyMs"], "ms")


if __name__ == "__main__":
    main()
