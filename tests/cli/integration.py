"""Opt-in end-to-end checks. Build template copies outside the checkout, then unpack and replay."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from toolchain.paths import TOOLS
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Project, read_object, scratch_dir, write_json
from toolchain.sessions.runner import execute


def require(ok, detail):
    if not ok:
        raise RuntimeError(json.dumps(detail, ensure_ascii=False, default=str))


def cli(*args, expected=0, stdin=None):
    command = [sys.executable, str(ROOT / "ifscape.py"), "--json", *map(str, args)]
    response = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=1800, input=stdin)
    require(response.returncode == expected, [args, response.stdout, response.stderr])
    require(len(response.stdout.splitlines()) == 1, response.stdout)
    data = json.loads(response.stdout)
    require(data["ok"] == (expected == 0), data)
    return data


def action(template: str):
    if template == "2d":
        path, target = "/state/score", 2
        moves = [{"op": "key", "key": "RIGHT", "down": True}, {"op": "advance", "frames": 75},
                 {"op": "key", "key": "RIGHT", "down": False}]
    else:
        path, target = "/state/lit", 2
        moves = [{"op": "mouse", "x": 640, "y": 340, "button": "LEFT", "down": True},
                 {"op": "advance", "frames": 1},
                 {"op": "mouse", "x": 640, "y": 340, "button": "LEFT", "down": False}]
    frame = moves[1]["frames"]
    steps = moves + [
        {"op": "pause", "value": True}, {"op": "advance", "frames": 9},
        {"op": "assert", "path": "/frame", "eq": frame}, {"op": "step", "frames": 1},
        {"op": "pause", "value": False}, {"op": "assert", "path": path, "eq": target},
    ]
    return {"seed": 31415, "steps": steps}, {"/frame": frame + 1, "/seed": 31415, path: target}


def check_frame(capture):
    sys.path.insert(0, str(TOOLS / "python"))
    from PIL import Image
    with Image.open(capture["file"]) as image:
        require(image.size == (1280, 720), image.size)
        require(image.convert("RGB").getcolors(32) is None, "Frame contains 32 or fewer colors.")


def check_stdin(shared, template, out):
    if template == "2d":
        setting, field, expected = "/config/speed=180", "/entities/pilot/position/0", 460
        steps = [{"op": "key", "key": "RIGHT", "down": True}, {"op": "advance", "frames": 60}]
    else:
        setting, field, expected = "/config/glow=0.25", "/entities/lamp2/mesh/emissive", .25
        steps = [{"op": "tap", "key": "2"}]
    steps.append({"op": "assert", "path": field, "near": expected, "tolerance": .001})
    result = cli("inspect", *shared, "--script", "-", "--set", setting, "--select", field,
                 "--report", out / "stdin.json", stdin=json.dumps({"steps": steps}))
    require(abs(result["selected"][field] - expected) <= .001, result)
    return result["selected"]


def check_live(game, root, template, out, shared):
    trace = root / "实机 回放.json"
    client = ["live", game.path, "--build-dir", root / "build"]
    opening = cli(*client, "--start", "--hidden", "--paused", "--record", trace,
                  "--no-build", "--select", "/frame")
    manifest = game.path / "game.json"
    source_bytes = manifest.read_bytes()
    try:
        require(opening["selected"]["/frame"] == 0, opening)
        script, expected = action(template)
        del expected["/seed"]  # The live session uses the project's own seed.
        # Keep the real-time clock stopped throughout, step only when requested.
        script["steps"][1]["op"] = "step"
        steps = [step for step in script["steps"] if step["op"] != "pause"]
        pointers = [item for key in expected for item in ("--select", key)]
        run = cli(*client, "--script", "-", *pointers, stdin=json.dumps({"steps": steps}))
        require(run["selected"] == expected, run)
        manifest.write_bytes(b"{")
        held = cli(*client, "--op", '{"op":"reloadData"}', expected=1)
        require(held["final"]["frame"] == expected["/frame"] and held["errors"], held)
        # A failed link should still allow the existing process to close.
        (root / "build/.ifscape-incomplete").write_text("interrupted", encoding="ascii")
        require(cli(*client, "--select", "/frame")["selected"]["/frame"] == expected["/frame"], "incomplete")
    finally:
        try:
            closing = cli(*client, "--close")
        finally:
            manifest.write_bytes(source_bytes)
    require(not any(closing["released"][key] for key in
                    ("liveBytes", "liveFiles", "decodedBytes", "gpuObjects", "sessionActive")), closing["released"])
    # This game was created in our disposable test directory. Force an immediate
    # relink on Windows so a leftover process holding its EXE open fails the test.
    source = next((game.path / "src").rglob("*.cpp"))
    source.touch()
    cli("build", game.path, "--build-dir", root / "build")
    require(read_object(trace)["recordedTicks"] == expected["/frame"], trace)
    replay = cli("inspect", *shared, "--script", trace, *pointers, "--report", out / "recorded.json")
    require(replay["selected"] == expected, replay)
    before = sha256(trace)
    rejected = cli("run", *shared, "--record", trace, expected=1)
    require(rejected["error"]["code"] == "recording_path" and sha256(trace) == before, rejected)
    shutil.copyfile(trace, out / "live.json")
    return {"recorded": run["selected"], "replayed": replay["selected"], "released": closing["released"],
            "overwriteRefused": rejected["error"]["code"]}


def incremental(game, platform, build, out, jobs, replay, expected_hash):
    """Upgrade a disposable clean build in place, including a parent-only rename."""
    shared = [game.path, "-p", platform, "--build-dir", build]
    previous = "assets/pilot.png"
    checks = []
    for index, name in enumerate(("assets/PILOT.png", "assets/Flight/PILOT.png", "assets/FLIGHT/PILOT.png")):
        old, new = game.path / previous, game.path / name
        if index == 2:
            old.parent.rename(game.path / "moving").rename(new.parent)
        else:
            new.parent.mkdir(exist_ok=True)
            old.rename(game.path / "moving.png").rename(new)
        for target in (game.path / "game.json", game.path / "scenes/main.json"):
            text = target.read_text(encoding="utf-8")
            require(previous in text, target)
            target.write_text(text.replace(previous, name), encoding="utf-8", newline="\n")
        cli("validate", game.path)
        cli("build", *shared, "--jobs", jobs)
        data = build / ("staging" if platform == "web" else "bin") / "data"
        staged = {p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()}
        require(name in staged and previous not in staged, staged)
        frame = cli("screenshot", *shared, "--no-build", "--script", replay,
                    "--out", out / f"rename{index}.png", "--report", out / f"rename{index}.json")["captures"][-1]
        require(frame["sha256"] == expected_hash, frame)
        checks.append({"asset": name, "sha256": frame["sha256"]})
        previous = name
    restored = []
    if platform == "web":
        for name in ("game.data", "game.wasm"):
            target = build / "bin" / name
            digest = sha256(target)
            target.unlink()
            cli("build", *shared, "--jobs", jobs)
            require(sha256(target) == digest, name)
            restored.append(name)
        cli("test", *shared, "--no-build", "--report", out / "restored.json")
    return {"renames": checks, "restored": restored}


def exercise(game: Project, template: str, platform: str, root: Path, out: Path, jobs: int):
    print(f"{template} {platform} · building {game.path}", file=sys.stderr, flush=True)
    shared = [game.path, "--platform", platform, "--build-dir", root / "build"]
    cli("build", *shared, "--clean", "--jobs", jobs, *(["--tests"] if platform == "windows" else []))
    shared.append("--no-build")
    suite = cli("test", *shared, "--report", out / "suite.json")
    require(suite["passed"] == 1 and suite["failed"] == 0 and suite["cases"][0]["assertionCount"] >= 4, suite)
    script, expected = action(template)
    replay = out / "input.json"
    write_json(replay, script)
    pointers = [item for key in expected for item in ("--select", key)]
    inspect = cli("inspect", *shared, "--script", replay, "--report", out / "inspect.json", *pointers)
    require(inspect["selected"] == expected, inspect)
    stdin_fields = check_stdin(shared, template, out)
    live = check_live(game, root, template, out, shared) if platform == "windows" else None
    capture = cli("screenshot", *shared, "--script", replay, "--report", out / "render.json",
                  "--out", out / "render.png")["captures"][-1]
    check_frame(capture)
    perf = cli("benchmark", *shared, "--frames", 90, "--warmup", 10, "--render",
               "--report", out / "benchmark.json")["benchmark"]
    require(perf["frames"] == 90 and perf["meanMs"] > 0 and perf["p95Ms"] > 0, perf)
    bad = out / "must-fail.json"
    write_json(bad, {"steps": [{"op": "assert", "path": "/frame", "eq": 99999}]})
    negative = cli("test", *shared, "--script", bad, "--report", out / "negative.json", expected=1)
    require(negative["failed"] == 1 and negative["cases"][0]["assertionCount"] == 1, negative)
    require(negative["cases"][0]["assertions"][0]["ok"] is False, negative)
    release = cli("package", *shared, "--test-host", "--dest", root / "dist")
    require(sha256(Path(release["archive"])) == release["sha256"], release)
    unpacked = root / "extracted"
    with zipfile.ZipFile(release["archive"]) as archive:
        require(archive.testzip() is None, "Damaged release")
        archive.extractall(unpacked)
    script["steps"].append({"op": "capture", "name": "unpacked"})
    evidence = execute(game, platform, unpacked, script, out, timeout=120, render=True)
    write_json(out / "unpacked.json", evidence)
    require(evidence["ok"] and evidence["final"]["frame"] == expected["/frame"], evidence)
    check_frame(evidence["captures"][-1])
    state_match = cli("compare", out / "inspect.json", out / "unpacked.json")
    frame_match = cli("compare", out / "render.png", out / "unpacked.png")
    require(state_match["changed"] == 0 and frame_match["changedPixels"] == 0, [state_match, frame_match])
    released = evidence["released"]
    require(all(released[key] == 0 for key in ("liveBytes", "liveFiles", "gpuObjects", "sessionActive")), released)
    changes = incremental(game, platform, root / "build", out, jobs, replay,
                          capture["sha256"]) if template == "2d" else None
    return {
        "incremental": changes,
        "template": template, "platform": platform, "selected": inspect["selected"],
        "stdinOverrides": stdin_fields, "live": live, "compared": state_match["compared"],
        "assertions": suite["cases"][0]["assertionCount"], "rejectedBadAssertions": negative["failed"],
        "benchmark": perf, "zipBytes": release["bytes"], "zipSha256": release["sha256"],
        "beforeSha256": capture["sha256"], "afterSha256": evidence["captures"][-1]["sha256"],
        "evidence": str(out),
    }


def summary(results, folder: Path):
    """Copy only verified unpacked PNGs and aggregate fields, with no developer machine paths."""
    folder.mkdir(parents=True, exist_ok=True)
    cases = []
    pixels = {}
    for item in results:
        source = Path(item["evidence"])
        replay = read_object(source / "unpacked.json")
        capture = replay["captures"][-1]
        name = source.name + ".png"
        target = folder / name
        shutil.copyfile(source / "unpacked.png", target)
        require(sha256(target) == capture["sha256"] == item["afterSha256"], name)
        gpu = replay["final"]["resources"]["gpu"]
        perf = item["benchmark"]
        cases.append({
            "incremental": item["incremental"],
            "image": name, "engine": replay["version"], "graphics": gpu["version"],
            **({"chromium": replay["browser"]["version"]} if "browser" in replay else {}),
            "suiteAssertions": item["assertions"], "intentionalFailuresDetected": item["rejectedBadAssertions"],
            "replay": item["selected"], "stdinOverrides": item["stdinOverrides"],
            **({"live": item["live"]} if item["live"] else {}),
            "zipBytes": item["zipBytes"], "imageSha256": item["afterSha256"],
            "samePngAfterExtraction": item["beforeSha256"] == item["afterSha256"],
            "identicalStateFieldsAfterExtraction": item["compared"],
            "released": replay["released"], "meanMs": round(perf["meanMs"], 5), "p95Ms": perf["p95Ms"],
        })
        from PIL import Image
        with Image.open(target) as image:
            pixels.setdefault(item["template"], {})[item["platform"]] = image.convert("RGB").tobytes()
    distances = {}
    for template, pair in pixels.items():
        if len(pair) == 2:
            left, right = pair["windows"], pair["web"]
            require(len(left) == len(right), "Mismatched image size")
            distances[template] = round(sum(abs(x - y) for x, y in zip(left, right)) / len(left), 6)
    write_json(folder / "summary.json", {
        "finishedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runner": "tests/cli/integration.py", "viewport": [1280, 720],
        "benchmark": {"warmup": perf["warmup"], "frames": perf["frames"], "render": perf["render"]},
        "windowsVsWebMeanAbsoluteRgbDifferenceOutOf255": distances, "cases": cases,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("windows", "web", "both"), default="both")
    parser.add_argument("--template", choices=("2d", "3d", "both"), default="both")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--out", type=Path, default=ROOT / ".local/reports/local" / "cli-integration")
    parser.add_argument("--summary-dir", type=Path, help="copy a compact JSON summary and unpacked screenshots here")
    args = parser.parse_args()
    out = args.out.resolve()
    temp = scratch_dir()
    os.environ.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
    results = []
    with tempfile.TemporaryDirectory(prefix="ifscape-ci-", dir=temp) as work:
        for template in ("2d", "3d") if args.template == "both" else (args.template,):
            for platform in ("windows", "web") if args.platform == "both" else (args.platform,):
                name = template + "-" + platform
                path = Path(work) / ("独立 项目 " + name)
                cli("new", path, "--id", "cli_" + template, "--template", template, "--title", "若境 · " + template)
                cli("validate", path)
                result = exercise(Project.load(str(path)), template, platform, Path(work) / name, out / name, args.jobs)
                results.append(result)
                write_json(out / (name + ".json"), result)
    if args.summary_dir:
        summary(results, args.summary_dir)
    print(json.dumps({"ok": True, "cases": results}, ensure_ascii=True))


if __name__ == "__main__":
    main()
