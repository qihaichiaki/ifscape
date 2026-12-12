"""Opt-in end-to-end checks. Build template copies outside the checkout, then unpack and replay."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.cli.package import sha256
from tools.cli.project import ROOT, Project, scratch_dir, write_json
from tools.cli.runner import execute


def require(ok, detail):
    if not ok:
        raise RuntimeError(json.dumps(detail, ensure_ascii=False, default=str))


def cli(*args, expected=0):
    command = [sys.executable, str(ROOT / "ifscape.py"), "--json", *map(str, args)]
    response = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=1800)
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
    sys.path.insert(0, str(ROOT / ".tools" / "python"))
    from PIL import Image
    with Image.open(capture["file"]) as image:
        require(image.size == (1280, 720), image.size)
        require(image.convert("RGB").getcolors(32) is None, "Frame contains 32 or fewer colors.")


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
    release = cli("package", *shared, "--dest", root / "dist")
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
    return {
        "template": template, "platform": platform, "selected": inspect["selected"],
        "assertions": suite["cases"][0]["assertionCount"], "rejectedBadAssertions": negative["failed"],
        "benchmark": perf, "zipBytes": release["bytes"], "zipSha256": release["sha256"],
        "beforeSha256": capture["sha256"], "afterSha256": evidence["captures"][-1]["sha256"],
        "evidence": str(out),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("windows", "web", "both"), default="both")
    parser.add_argument("--template", choices=("2d", "3d", "both"), default="both")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "local" / "cli-integration")
    args = parser.parse_args()
    out = args.out.resolve()
    temp = scratch_dir()
    os.environ.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
    results = []
    with tempfile.TemporaryDirectory(prefix="ifscape-ci-", dir=temp) as work:
        for template in ("2d", "3d") if args.template == "both" else (args.template,):
            path = Path(work) / ("独立 项目 " + template)
            cli("new", path, "--id", "cli_" + template, "--template", template, "--title", "若境 · " + template)
            cli("validate", path)
            for platform in ("windows", "web") if args.platform == "both" else (args.platform,):
                name = template + "-" + platform
                result = exercise(Project.load(str(path)), template, platform, Path(work) / name, out / name, args.jobs)
                results.append(result)
                write_json(out / (name + ".json"), result)
    print(json.dumps({"ok": True, "cases": results}, ensure_ascii=True))


if __name__ == "__main__":
    main()
