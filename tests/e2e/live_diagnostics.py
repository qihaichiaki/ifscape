"""On tests/support/isolated_desktop.py, exercise the real Windows live + Hub CLIs.

Use a fresh task directory. --install points at a candidate work package.
--no-build reuses a matching task-local build that has no current mailbox.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, released, require
from tests.support import isolated_desktop
from toolchain.workspace import locations, workspace
from toolchain.sessions import windows_process
from toolchain.projects.project import read_object, write_json


def run(args, report):
    api = isolated_desktop.Windows()
    desktop = api.name(api.current(api.thread()))
    require(desktop.startswith("IfscapeQA-"), "Run using tests/support/isolated_desktop.py")
    isolated_desktop.probe(api, desktop)
    work = workspace.guard_project(args.work)
    require(work.is_dir(), "Use an existing task directory")
    os.environ.update(TEMP=str(work), TMPDIR=str(work), TMP=str(work))
    if args.install:
        home = workspace.guard(args.install)
        os.environ["IFSCAPE_HOME"] = str(home)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        require(workspace.scope()["configured"], "Check the candidate scope first")
        cli = [workspace.guard(home / "Ifscape.Cli.exe")]
        report["revision"] = read_object(workspace.guard(home / "package.json"))["revision"]
    else:
        os.environ["IFSCAPE_HOME"] = str(work)
        cli = [sys.executable, "-B", "-S", ROOT / "ifscape.py"]
    report.update(entry=str(cli[-1]), dev=args.dev)
    variant = "windows-dev" if args.dev else "windows"
    directory = workspace.guard_project(work / ".local/build" / "skyway" / variant)
    locations.protect_generated(directory)
    current = workspace.guard_project(directory / "live/current.json")
    require(not current.exists(), "Use an untouched private build")
    extra = ["--build-dir", directory, *(["--dev"] if args.dev else [])]

    def call(*params, limit=30):
        report["stage"] = str(params[0])
        result = subprocess.run([*cli, *params, "--json"], cwd=work, timeout=limit,
                                capture_output=True, stdin=subprocess.DEVNULL)
        # Never put a control token, recording, or interpreter output in reports.
        require(len(result.stdout.splitlines()) == 1, "Expected one JSON response")
        data = json.loads(result.stdout)
        require(data.get("ok") and result.returncode == 0, "CLI command failed")
        return data

    if not args.no_build:
        require(not directory.exists(), "Build destination must be new")
        call("build", "skyway", *extra, "--jobs", "2", limit=240)
    recording = work / "diagnostic-private-inputs.json"
    require(not recording.exists(), "Choose a fresh workspace")

    def live(*params):
        # Cover the configured controller lookup from source, but give an
        # installed package only this isolated, explicitly chosen build.
        options = extra if args.install else (["--dev"] if args.dev else [])
        return call("live", "skyway", *options, "--select", "/frame", *params)

    opened = live("--start", "--hidden", "--paused", "--no-build", "--record", recording)
    launch = read_object(current)
    pid, token = opened["pid"], opened["session"]
    stamp = launch["diagnostic"]["created"]
    executable = directory / "bin/skyway.exe"
    folder = workspace.guard_project(directory / "live" / token)

    def snapshot(expected, *params, explicit=True):
        data = call("hub", "live", *(["--build-dir", directory] if explicit else []), *params)
        text = json.dumps(data, ensure_ascii=False)
        require(not any(word in text for word in (token, recording.name, '"session"', '"checksum"', '"recording"')),
                "Private live fields leaked")
        require(data["explicit"] == explicit, "Wrong build selection")
        rows = data["live"]
        if not expected:
            require(not rows, "Unrelated instance returned")
            return
        require(len(rows) == 1 and rows[0]["state"] == expected, f"Expected {expected}")
        row = rows[0]
        if expected == "running":
            require(data["running"] == data["measured"] == 1 and row["pid"] == pid and row["created"] == stamp,
                    "Process identity or measured counts differ")
            require(0 < row["workingSetBytes"] == data["workingSetBytes"] <= row["peakWorkingSetBytes"] and
                    row["cpuMs"] >= 0, "Current working set unavailable")
        else:
            require(not data["running"] and not data["measured"] and "pid" not in row and
                    "workingSetBytes" not in row, "Unconfirmed rows must not count")
        report["samples"].append({**row, "explicit": explicit, "elapsedMs": data["elapsedMs"]})
        return row

    def mailbox():
        return [(f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in [current, *sorted(folder.iterdir())]]

    try:
        require(launch["session"] == token and launch["pid"] == pid and opened["selected"]["/frame"] == 0
                and "diagnostic" not in opened, "Changed live reply")
        before = mailbox()
        active = snapshot("running", "--project", "skyway", explicit=bool(args.install))
        snapshot("running", "--project", active["copy"])
        snapshot("running", "--project", active["path"])
        snapshot(None, "--project", "other")
        require(mailbox() == before and read_object(current) == launch, "A read-only query changed the mailbox")
        report["mailboxUnchanged"] = True

        # Change only this disposable test registration. Confirm old and
        # altered records are distinguished without controlling any player.
        legacy = {k: v for k, v in launch.items() if k != "diagnostic"}
        for expected, temporary in [("legacy", legacy), ("modified", {**launch, "pid": pid + 1})]:
            require(read_object(current) == launch, "Registration changed before fixture")
            write_json(current, temporary)
            try:
                snapshot(expected)
            finally:
                require(read_object(current) == temporary, "Unexpected new registration")
                write_json(current, launch)
        require(live()["selected"]["/frame"] == 0, "Read-only diagnostics advanced the paused game")
        report["frameAfterQuery"] = 0
        step = live("--op", '{"op":"step","frames":3}')
        report["frameAfterStep"] = step["selected"]["/frame"]
        require(report["frameAfterStep"] == 3, "Original live control no longer advances the player")
    finally:
        require(read_object(current) == launch and
                windows_process.query(pid, created=stamp, executable=executable)[0] == "running",
                "Cannot verify our player for orderly shutdown")
        final = live("--close")
        released(final["released"])
        report["released"] = final["released"]
    require(windows_process.query(pid, created=stamp)[0] in {"gone", "pid_reused"}, "Player still alive")
    snapshot("exited")
    require(recording.is_file(), "Expected the private recording only in the test directory")
    report.update(ok=True, stage="finished")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--install", type=Path)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    file = workspace.guard_project(args.report)
    locations.protect_generated(file)
    require(not file.exists(), "Choose a new report")
    started = time.monotonic()
    report = {"ok": False, "samples": []}
    try:
        run(args, report)
    finally:
        report["seconds"] = round(time.monotonic() - started, 3)
        write_json(file, report)


if __name__ == "__main__":
    main()
