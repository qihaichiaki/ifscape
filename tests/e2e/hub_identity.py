"""Create disposable games through an installed Hub and read their real player saves.

Run via tests/support/isolated_desktop.py. Only paths created by this test are edited.
Use an isolated candidate with its build and data settings below TMPDIR.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlsplit
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import isolated_desktop
from tests.support.host import browser_path, require, serve
from tests.support.package_support import extract
from tests.e2e import retail
from playwright.sync_api import sync_playwright
from toolchain.workspace import workspace
from toolchain.projects.project import Project, read_object, write_json


COUNTER = """local function start(ctx)
    local n = ctx.load("visits", 0)
    ctx.save("visits", n + 1)
    ctx.state = {phase="ready", previous=n}
end
return {start=start, update=function(ctx) end}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    api = isolated_desktop.Windows()
    name = api.name(api.current(api.thread()))
    require(name.startswith("IfscapeQA-"), "Run via tests/support/isolated_desktop.py")
    isolated_desktop.probe(api, name)
    package = workspace.guard(args.install)
    os.environ["IFSCAPE_HOME"] = str(package)
    os.environ.pop("IFSCAPE_HUB_CONFIG", None)
    work = workspace.guard(args.work)
    temp = Path(os.environ["TMPDIR"]).resolve()
    require(work.is_relative_to(temp), "Choose a new work directory under TMPDIR.")
    work.mkdir(parents=True)
    reports = workspace.guard(args.reports)
    reports.mkdir(parents=True)

    def cli(*args, code=0):
        proc = subprocess.run([package / "Ifscape.Cli.exe", *args, "--json"], cwd=work,
                              timeout=900, capture_output=True)
        reply = json.loads(proc.stdout)
        require(proc.returncode == code and reply["ok"] == (code == 0), str(reply.get("error"))[:1600])
        return reply

    paths = cli("paths", "get")["paths"]
    for key in ("build", "cache", "studio", "feedback", "saves"):
        require(Path(paths[key]["path"]).is_relative_to(temp), f"Isolate {key} before testing")
    report = {"revision": read_object(package / "package.json")["revision"], "games": [], "retail": {}}
    title = "回声 海岸"
    for template in ("basic2d", "basic3d"):
        parent = work / template
        row = cli("hub", "create", title, "--parent", parent, "--template", template)
        path = Path(row["path"])
        require(path == parent / title and row["title"] == title, row)
        original = (path / "game.json").read_bytes()
        error = cli("hub", "create", title, "--parent", parent, code=1)["error"]
        require(error["code"] == "exists" and original == (path / "game.json").read_bytes(), error)
        row["checks"] = {}
        for platform in ("windows", "web"):
            route = reports / template / platform
            suite = cli("test", path, "-p", platform, "-j", "4", "--report", route / "initial.json")
            require(suite["passed"] == 1, suite)
            picture = cli("screenshot", path, "-p", platform, "--no-build", "--frames", "60",
                          "--out", route / "view.png", "--report", route / "view.json")
            row["checks"][platform] = {"passed": suite["passed"], "frame": picture["frame"]}
        report["games"].append(row)
        write_json(reports / "identity.json", report)
    require(len({row["id"] for row in report["games"]}) == 2, "Save ID collision")
    initial = report["games"][0]
    current = Path(initial["path"])
    (current / "assets/scripts/main.lua").write_text(COUNTER, encoding="utf-8")
    # Catch a broken test callback before any modal release-player startup.
    check = cli("inspect", current, "--frames", "2", "--select", "/state/previous",
                "--report", reports / "counter.json")
    require(check["frame"] == 2, check)
    # Create both revisions first. Restart Windows with a copy of the first
    # player's private save and serve both Web builds at exactly one origin.
    revisions = []
    for index in range(2):
        if index:
            old = current
            current = work / "移动后的工程"
            require(current.is_relative_to(work) and not current.exists() and old.is_relative_to(work), "Wrong test root")
            old.rename(current)
            write_json(current / "game.json", dict(read_object(current / "game.json"), title="回声 新海岸"))
            moved = cli("hub", "remember", current / "game.json")
            require(moved["id"] == initial["id"] and moved["copy"] != initial["copy"], moved)
            report["moved"] = moved
        game = Project.load(str(current))
        dest = work / ("export-" + str(index))
        inventory = {}
        for platform in ("windows", "web"):
            cli("package", current, "-p", platform, "-j", "4", "--dest", dest)
            folder = work / str(index) / platform
            inventory[platform] = extract(dest, game.id + "-" + platform, folder)
            retail.check_bytes(folder, game, platform)
        report["retail"][str(index)] = inventory
        revisions.append(game)
        write_json(reports / "identity.json", report)
    for index, game in enumerate(revisions):
        root = work / str(index)
        if index:
            shutil.copytree(work / "0/windows/userdata", root / "windows/userdata")
        details = report["retail"][str(index)]
        with retail.desktop(game, root / "windows", root, details) as player:
            count = player.read()["visits"]
            require(count == index + 1, "Wrong Windows save")
            details["windowsVisits"] = count
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=browser_path())
        page = browser.new_page()
        port = 0
        for index, game in enumerate(revisions):
            with serve(work / str(index) / "web", port) as url:
                port = urlsplit(url).port
                details = report["retail"][str(index)]
                player = retail.Browser(game, page, url, {})
                player.start()
                count = player.read()["visits"]
                require(count == index + 1, "Wrong Web save")
                details["webVisits"] = count
                player.close()
        browser.close()
    report["ok"] = True
    write_json(reports / "identity.json", report)
    print("Two games, four runs, four retail ZIPs, preserved ID and both saves verified")


if __name__ == "__main__":
    main()
