"""Upgrade LumenRelay in an isolated copy and replay the independent review on all six players."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, VERSION, PLATFORMS, GAMES, entrypoints, extract, game, now, run
from toolchain.inspection.compare import OBSERVATIONS, differences, pixels
from toolchain.build.package import package, sha256
from toolchain.projects.project import Project, build, read_object, write_json, scratch_dir
from toolchain.projects.validate import validate

IGNORE = {"dist", "build", ".git", "__pycache__"}


def files(root):
    return {path.relative_to(root).as_posix(): sha256(path) for path in sorted(root.rglob("*"))
            if path.is_file() and not set(path.relative_to(root).parts) & IGNORE}


def release(args, project, platform):
    folder = args.work / platform
    require(not folder.exists() or not any(folder.iterdir()), f"Choose an empty work directory: {folder}")
    start = time.perf_counter()
    binary = build(project, platform, folder, clean=False, no_build=False, jobs=args.jobs, quiet=False)
    elapsed = round(time.perf_counter()-start, 3)
    published = package(project, platform, binary, args.dist, test_host=True)
    return {"emptyBuildDirectory": True, "seconds": elapsed, "sha256": published["sha256"]}


def simulation(report):
    return {k: v for k, v in report["final"].items() if k not in (*OBSERVATIONS, "generation", "version")}


def old_replays(review, dist, root):
    results = {}
    for name in GAMES:
        script = review / "release" / (name + "-double.json")
        for platform in PLATFORMS:
            stem = name + "-" + platform
            player = root / stem
            metadata = extract(dist, stem, player)
            result = run(game(name), platform, player, read_object(script), root / "double" / stem)
            require(result["version"] == VERSION and len(result["assertions"]) > 0, stem)
            results[stem] = {"scriptSha256": sha256(script), "packageSha256": metadata["sha256"],
                             "assertions": len(result["assertions"]), "frame": result["final"]["frame"],
                             "captures": {x["name"]: x["sha256"] for x in result["captures"]},
                             "released": result["released"]}
            print(stem, "review replay", len(result["assertions"]), flush=True)
    return results


def verify_player(project, platform, folder, root, args, audit):
    key = project.id + "-" + platform
    item = extract(args.dist, key, folder)
    if platform == "windows":
        item["directDLLs"] = entrypoints(folder / "lumenrelay.exe")
    item["cases"] = {}
    for script in sorted((project.path / "tests").glob("*.json")):
        result = run(project, platform, folder, read_object(script), root / platform)
        require(result["version"] == VERSION and result["assertions"], script.name)
        item["cases"][script.name] = {"frame": result["final"]["frame"], "host": result["host"],
                                      "assertions": len(result["assertions"]), "released": result["released"]}
    require({"controls.json", "journey.json"} <= item["cases"].keys(), "Expected both original scripts")
    old = read_object(audit / "replayed.json")
    trace = run(project, platform, folder, read_object(audit / "native-input.json"), root / platform)
    item["legacyRecording"] = differences(simulation(old), simulation(trace), 0, 8)
    require(item["legacyRecording"]["ok"], item["legacyRecording"])
    item["legacyRecording"].update(frame=trace["final"]["frame"], released=trace["released"])
    images = args.reports / "lumen" / platform
    route = run(project, platform, folder, read_object(audit / "visual.json"), images)
    final = route["final"]
    baseline = read_object(audit / "results.json")
    require(final["state"]["complete"] and final["state"]["level"] == 6, "Incomplete game")
    require(final["state"] == baseline["packages"][platform]["final"], "Journey result changed")
    item.update(version=route["version"], renderer=route["host"], frame=final["frame"],
                final=final["state"], visualAssertions=len(route["assertions"]), released=route["released"])
    require(item["version"] == VERSION and len(route["captures"]) == 12, "Wrong version or missing level")
    item["captures"] = {}
    for shot in route["captures"]:
        name = shot["name"]
        old_png = audit / platform / (name + ".png")
        reference = baseline["frames"][name]
        old_hash = reference["web" if platform == "web" else "native"]
        require(sha256(old_png) == old_hash and reference["frame"] == shot["frame"], "Wrong reference frame")
        delta = pixels(old_png, Path(shot["file"]), 0.001)
        require(delta["ok"], (name, delta))
        item["captures"][name] = {"frame": shot["frame"], "sha256": shot["sha256"],
                                  "original": old_hash, "vsOriginal": delta}
    print(key, item["cases"].keys(), "six levels and original recording passed", flush=True)
    return item, route


def windows_interaction(exe):
    with host.native(exe) as client:
        reply = client.send({"op": "tap", "key": "H"}, {"op": "tap", "key": "SPACE"})
        state = reply["final"]["state"]
        require(reply["ok"] and state["turns"] == 1 and state["lit"] == 3, state)
        time.sleep(.5)
        audio = client.send({"op": "inspect"})["final"]["audio"]
        require(audio["mixedFrames"] > 0 and audio["signalPeak"] > 0, "Silent mixer")
    return {"state": state, "audio": audio, "startupMs": client.startup, "released": client.released}


def browser_interaction(folder, exe):
    with host.browser(folder, test=False, size=(1100, 800), executable=exe) as client:
        page = client.page
        page.set_default_timeout(15000)

        def click(x, y, button="left"):
            page.mouse.click(x*1100/1280, (y-360)*1100/1280+400, button=button)

        def wait(condition):
            page.wait_for_function("window.ifscape && (" + condition + ")")

        wait("ifscape.inspect().state.level===1")
        click(542, 232)
        wait("ifscape.inspect().state.turns===1")
        click(542, 232, "right")
        wait("ifscape.inspect().state.turns===0")
        page.keyboard.press("h")
        wait("ifscape.inspect().state.hint===13")
        page.keyboard.press("Space")
        wait("ifscape.inspect().state.lit===3")
        click(542, 484)
        wait("ifscape.inspect().state.won && ifscape.inspect().audio.activated")
        win = page.evaluate("ifscape.inspect().state")
        page.reload()
        wait("ifscape.inspect().state.level===2 && ifscape.inspect().state.best[0]===2")
        saved = page.evaluate("ifscape.inspect().state")
        page.keyboard.press("6")
        wait("ifscape.inspect().state.level===6")
        page.keyboard.press("m")
        wait("ifscape.inspect().state.muted")
    return {"version": client.version, "startupMs": client.startup, "viewport": [1100, 800],
            "won": win, "afterReload": saved, "released": client.released}


def check(args, root):
    project_path = root / "LumenRelay"
    originals = files(args.project)
    shutil.copytree(args.project, project_path, ignore=shutil.ignore_patterns(*IGNORE))
    require(files(project_path) == originals, "Game copy differs from source")
    project = Project.load(str(project_path))
    require(project.id == "lumenrelay", "Expected the independent LumenRelay project")
    review = validate(project)
    require(review["ok"], review)
    audit = args.review / "lumen"
    summary = {"version": VERSION, "startedUtc": now(), "validation": review, "sourceSha256": originals,
               "builds": {}, "packages": {}, "frames": {}, "reviewSha256": files(audit)}
    if not args.verify_only:
        summary["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        for platform in PLATFORMS:
            summary["builds"][platform] = release(args, project, platform)
    players = {}
    states = []
    for platform in PLATFORMS:
        players[platform] = root / ("星灯 " + platform)
        item, route = verify_player(project, platform, players[platform], root, args, audit)
        summary["packages"]["lumenrelay-" + platform] = item
        if not args.verify_only:
            require(item["sha256"] == summary["builds"][platform]["sha256"], "Unexpected package")
        states.append({k: v for k, v in route["final"].items() if k not in OBSERVATIONS})
    summary["parity"] = differences(*states, 0, 10)
    require(summary["parity"]["ok"], summary["parity"])
    for name in summary["packages"]["lumenrelay-web"]["captures"]:
        images = [args.reports / "lumen" / p / (name + ".png") for p in PLATFORMS]
        delta = pixels(*images, 3)
        require(delta["ok"], (name, delta))
        summary["frames"][name] = delta
    summary["windows"] = windows_interaction(players["windows"] / "lumenrelay.exe")
    browsers = [Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe",
                Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"]
    summary["web"] = {p.stem: browser_interaction(players["web"], p) for p in browsers if p.is_file()}
    require(summary["web"], "No supported browser found")
    summary["legacy"] = old_replays(args.review, args.dist, root)
    require(files(project_path) == files(args.project) == originals, "Upgrade changed game files")
    require(files(audit) == summary["reviewSha256"], "Changed original review")
    summary.update(finishedUtc=now(), sourceUnchanged=True)
    write_json(args.reports / "compatibility.json", summary)
    print("All compatibility checks passed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="Read-only LumenRelay source")
    parser.add_argument("--review", required=True, type=Path, help="Read-only v0.1.0 review directory")
    parser.add_argument("--work", type=Path, default=ROOT / ".local/build/external-upgrade")
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/compatibility")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--verify-only", action="store_true", help="Check existing archives without rebuilding")
    args = parser.parse_args()
    for key in ("work", "dist", "reports"):
        target = getattr(args, key).resolve()
        require(not any(target.is_relative_to(p.resolve()) for p in (args.project, args.review)),
                f"Choose {key} outside the reference trees")
        setattr(args, key, target)
    with tempfile.TemporaryDirectory(prefix="compat-", dir=scratch_dir()) as temp:
        check(args, Path(temp))


if __name__ == "__main__":
    main()
