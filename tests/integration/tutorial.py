"""Build the literal examples in docs/reference/cpp.md and docs/tutorials/assets.md as an external project."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require, ROOT, released
from tests.support.package_support import now, VERSION
from toolchain.projects.project import read_object, write_json, scratch_dir
from toolchain.build.package import sha256
from tests.cli.integration import cli


def sample(document, language):
    text = (ROOT / "docs" / document).read_text(encoding="utf-8")
    matches = re.findall(r"^\x60{3}" + language + r"\n(.*?)^\x60{3}$", text, re.MULTILINE | re.DOTALL)
    require(len(matches) == 1, f"Expected one {language} example in {document}")
    return matches[0]


def author(path):
    cli("new", path, "--id", "workshop", "--template", "3d", "--title", "钟摆工坊")
    code = sample("reference/cpp.md", "cpp")
    creator = sample("tutorials/assets.md", "python")
    (path / "src/game.cpp").write_text(code, encoding="utf-8")
    (path / "art").mkdir(exist_ok=True)
    script = path / "art/bell.py"
    script.write_text(creator, encoding="utf-8")
    subprocess.run([sys.executable, str(script)], cwd=ROOT, check=True, timeout=40)
    info = cli("asset", "model", path / "assets/models/bell.glb")
    require(info["joints"] == [2] and "sway" in info["animations"] and info["materials"] == 3, info)
    tower = cli("asset", "unpack", ROOT / "examples/vale/assets/models/tower_maple.glb",
                "--out", path / "assets/maple")
    icons = ROOT / "examples/tide/assets/ui"
    atlas = cli("asset", "atlas", icons / "sound.png", icons / "muted.png", "--columns", "2",
                "--fps", "0", "--out", path / "assets/ui/sound.png")
    require(atlas["sprite"]["frames"] == 2 and tower["triangles"] > 0, "Asset import failed")
    scene = "scenes/workshop.json"
    write_json(path / scene, json.loads(sample("tutorials/assets.md", "json")))
    write_json(path / "game.json", {**read_object(path / "game.json"), "scene": scene})
    test = next((path / "tests").glob("*.json"))
    program = json.loads(sample("reference/cpp.md", "json"))
    program["steps"] += [
        {"op": "capture", "name": "counted"},
        {"op": "assert", "path": "/resources/gpu/stage/skinnedRigs", "eq": 1},
        {"op": "mouse", "x": 640, "y": 634, "button": "LEFT", "down": True},
        {"op": "advance", "frames": 23},
        {"op": "mouse", "x": 640, "y": 634, "button": "LEFT", "down": False},
        {"op": "step", "frames": 1},
        {"op": "assert", "path": "/state/count", "eq": 2},
        {"op": "capture", "name": "clicked"},
    ]
    write_json(test, program)
    valid = cli("validate", path)
    def digest(data):
        return hashlib.sha256(data.encode("utf-8")).hexdigest()
    return test, {"codeSHA256": digest(code), "generatorSHA256": digest(creator),
                  "scene": scene, "assets": valid["assets"], "joints": info["joints"],
                  "animations": info["animations"], "triangles": info["triangles"],
                  "modelSHA256": sha256(path / "assets/models/bell.glb"), "atlas": atlas["sprite"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/tutorial")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    report = args.reports.resolve()
    report.mkdir(parents=True, exist_ok=True)
    result = {"version": VERSION, "startedUtc": now(), "players": {}}
    with tempfile.TemporaryDirectory(prefix="manual-", dir=scratch_dir()) as work:
        temp = Path(work)
        project = temp / "工坊 示例"
        test, result["authoring"] = author(project)
        for platform in ("windows", "web"):
            print("Compiling the manual example for", platform, flush=True)
            output = temp / platform
            replay = cli("inspect", project, "-p", platform, "--script", test, "--select", "/state/count",
                         "--build-dir", temp / ("build-" + platform), "--jobs", args.jobs,
                         "--report", temp / (platform + ".json"), "--out", output)
            require(replay["selected"]["/state/count"] == 2 and replay["assertionCount"] >= 3, replay)
            released(replay["released"])
            frames = {}
            for item in replay["captures"]:
                target = report / (platform + "-" + item["name"] + ".png")
                shutil.copyfile(item["file"], target)
                require(sha256(target) == item["sha256"], target.name)
                frames[item["name"]] = {"name": target.name, "sha256": item["sha256"], "frame": item["frame"]}
            change = cli("compare", output / "counted.png", output / "clicked.png", expected=1)
            require(change["changedPixels"] > 1000, change)
            result["players"][platform] = {"captures": frames, "interactionChangedPixels": change["changedPixels"],
                                            "assertions": replay["assertionCount"], "released": replay["released"]}
        result["state"] = cli("compare", temp / "windows.json", temp / "web.json", "--tolerance", ".0001")
        result["images"] = {
            stage: cli("compare", report / ("windows-" + stage + ".png"),
                       report / ("web-" + stage + ".png"), "--mean-rgb", "3")
            for stage in ("counted", "clicked")
        }
    result.update(ok=True, finishedUtc=now())
    write_json(report / "summary.json", result)
    print("Verified tutorial source, art, input, rendering, state parity and cleanup.")


if __name__ == "__main__":
    main()
