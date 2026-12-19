"""Compare actual renderer output and force real shader, asset and scene reload failures."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.visual.fixture import MODES, ROOT
from tests.support import host
from tests.support.host import require
from toolchain.projects.project import Project, read_object, write_json, scratch_dir
from toolchain.sessions.runner import execute
from PIL import Image
import numpy as np


def pixels(data):
    with Image.open(io.BytesIO(data)) as image:
        return np.array(image.convert("RGB"), dtype=np.int16)


def difference(a, b):
    diff = np.abs(a - b)
    return {"meanRGB": round(float(diff.mean()), 6), "changedPixels": int(np.any(diff > 0, axis=2).sum())}


def render(project, work, platform):
    program = read_object(project.path / "tests/render.json")
    target = work / "captures" / platform
    result = execute(project, platform, work / platform / "bin", program, target, timeout=120, render=True)
    require(result["ok"], result["errors"])
    host.released(result["released"])
    captures = {c["name"]: c["sha256"] for c in result["captures"]}
    require(set(captures) == set(MODES), "Missing fixture images")
    base = pixels((target / "glb.png").read_bytes())
    require(base.shape == (720, 1280, 3) and base.std() > 12, "Empty image")
    diffs = {}
    for mode in MODES[1:]:
        out = pixels((target / f"{mode}.png").read_bytes())
        delta = difference(base, out)
        diffs[mode] = delta
        if mode in ("external", "embedded"):
            require(delta["changedPixels"] == 0, f"{platform} {mode} conversion changed {delta}")
        else:
            require(delta["changedPixels"] > 100, f"{platform} {mode} had no visible effect {delta}")
    return {
        "host": result["host"], "assertions": len(result["assertions"]), "released": result["released"],
        "hashes": captures, "differenceFromGLB": diffs, "browser": result.get("browser"),
    }


def reloads(player, source):
    # Web may acknowledge input before the first draw. Compare live GPU
    # objects after allocating the same render targets as the failed reloads.
    before = player.send({"op": "pause", "value": True}, {"op": "tap", "key": "1"},
                         {"op": "capture", "name": "warmup"})["final"]
    generation = before["generation"]
    require(before["frame"] == 2 and before["state"]["lit"] == 1, "Invalid initial session")
    baseline = host.capture(player, "baseline")
    errors = {}
    for i, (path, invalid) in enumerate((
            ("game.json", b"{"), ("scenes/main.json", b'{"name":"bad"}'),
            ("assets/icons.png", b"invalid image"), ("assets/courier.glb", b"bad model"),
            ("engine/shaders/world.frag", b"invalid lighting code"),
    )):
        reply = player.patch(path, invalid)
        require(not reply["ok"] and reply["errors"], f"Invalid {path} accepted")
        errors[path] = reply["errors"][0][:180]
        state = reply["final"]
        for key in ("frame", "generation", "state", "paused"):
            require(state[key] == before[key], f"Failed reload changed {key}")
        for key in ("count", "bytes"):
            require(state["resources"][key] == before["resources"][key], f"Resource count changed: {path}")
        live, original = (v["resources"]["gpu"]["objects"] for v in (state, before))
        require(live == original, f"GPU object count after rejecting {path}: {original} -> {live}")
        require(host.capture(player, f"retained{i}") == baseline, f"Visual state lost after {path}")

    def edit(name, payload):
        nonlocal generation
        response = player.patch(name, payload)
        require(response["ok"], f"{name} reload failed: {response['errors']}")
        generation += 1
        state = response["final"]
        require(state["generation"] == generation and state["frame"] == 0 and state["paused"], "Bad reload")
        return state

    cfg = read_object(source / "game.json")
    cfg["config"]["glow"] = 0.67
    changed = edit("game.json", json.dumps(cfg).encode())
    require(abs(changed["config"]["glow"] - .67) < 1e-5, "Config reload")
    after = pixels(host.capture(player, "fresh"))
    effects = {}
    shader = (source / "engine/shaders/sky.frag").read_bytes()
    edits = [
        ("scene", "scenes/main.json", (source / "scenes/material.json").read_bytes()),
        ("texture", "assets/icons.png", (ROOT / "tests/fixtures/media/ui/wave.png").read_bytes()),
        ("shader", "engine/shaders/sky.frag", shader.replace(b"vec4(color,1.0)", b"vec4(color.bgr,1.0)")),
    ]
    for label, path, new in edits:
        edit(path, new)
        current = pixels(host.capture(player, label))
        effects[label] = difference(after, current)
        require(effects[label]["changedPixels"] > 100, f"{label} replacement had no visible effect")
        after = current
    for _, path, _ in reversed(edits):
        edit(path, (source / path).read_bytes())
    fresh = host.capture(player, "restored")
    require(difference(pixels(fresh), pixels(host.capture(player, "recheck")))["changedPixels"] == 0,
            "Paused captures varied")
    require(player.send({"op": "tap", "key": "1"})["final"]["frame"] == 2, "Input after recovery")
    require(host.capture(player, "restored_play") == baseline, "Restored GPU output differs")
    return {"expectedFailures": errors, "acceptedEdits": generation - before["generation"],
            "visibleChanges": effects, "retainedFrame": before["frame"],
            "retainedSHA256": hashlib.sha256(baseline).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--screens", type=Path, help="keep verified renderer PNGs beside the report")
    args = parser.parse_args()
    work = args.work.resolve()
    project = Project.load(str(work / "showroom"))
    results = {}
    for platform in ("windows", "web"):
        results[platform] = render(project, work, platform)
        print(platform, results[platform]["differenceFromGLB"], flush=True)
    cross = {}
    for name in MODES:
        a, b = [pixels((work / "captures" / p / (name + ".png")).read_bytes()) for p in ("windows", "web")]
        cross[name] = difference(a, b)
        require(cross[name]["meanRGB"] < 3, f"Cross-platform drift in {name}")
    windows = work / "windows/bin"
    with tempfile.TemporaryDirectory(prefix="reload-", dir=scratch_dir()) as temp:
        copy = Path(temp) / "player"
        shutil.copytree(windows, copy)
        with host.native(copy / "showroom.exe") as player:
            results["windows"]["reload"] = reloads(player, windows / "data")
        results["windows"]["afterReload"] = player.released
    with host.browser(work / "web/bin") as player:
        results["web"]["reload"] = reloads(player, windows / "data")
    results["web"]["afterReload"] = player.released
    if args.screens:
        for platform, result in results.items():
            target = args.screens / platform
            target.mkdir(parents=True, exist_ok=True)
            for mode, digest in result["hashes"].items():
                source = work / "captures" / platform / (mode + ".png")
                saved = target / source.name
                if source.resolve() != saved.resolve():
                    shutil.copyfile(source, saved)
                require(hashlib.sha256(saved.read_bytes()).hexdigest() == digest, saved.name)
    summary = {"ok": True, "platforms": results, "crossPlatform": cross}
    write_json(args.report or work / "report.json", summary)
    print("Cross-platform rendering, input after failed reloads and resource release passed.")


if __name__ == "__main__":
    main()
