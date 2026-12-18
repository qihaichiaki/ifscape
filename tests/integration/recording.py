"""Record an actual browser play session and native player input. Replay each on the other host."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import shutil
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, GAMES, VERSION, extract, game, now, run
from tests.integration.acceptance import STATE_FIELDS, compare
from toolchain.projects.project import scratch_dir, read_object, write_json
from toolchain.inspection.replay import validate_replay
from PIL import Image
import numpy as np


def record_native(name, binary, path):
    key = "D" if name == "tide" else "W"
    with host.native(binary / (name + ".exe"), record=path) as player:
        report = player.send(
            {"op": "tap", "key": "ENTER"}, {"op": "key", "key": key, "down": True},
            {"op": "step", "frames": 45}, {"op": "tap", "key": "SPACE"},
            {"op": "step", "frames": 25}, {"op": "clear"},
            {"op": "mouse", "x": 420, "y": 300, "button": "RIGHT", "down": True},
            {"op": "mouse", "x": 490, "y": 355, "button": "RIGHT", "down": False, "wheel": .5},
            {"op": "step", "frames": 21}, {"op": "tap", "key": "TAB"},
        )
        require(report["ok"] and report["final"]["state"]["phase"] == "playing", report["errors"])
        frame = host.capture(player, "native_trace")
    return report["final"], frame


def record_web(name, binary, path):
    with host.browser(binary, test=False, route="?record=1") as player:
        page = player.page
        page.keyboard.press("Enter")
        page.wait_for_function("ifscape.inspect().state.phase==='playing'")
        key = "d" if name == "tide" else "w"
        page.keyboard.down(key)
        begin = page.evaluate("ifscape.inspect().frame")
        page.wait_for_function("f => ifscape.inspect().frame>f+15", arg=begin)
        page.keyboard.down("Space")
        page.mouse.move(410, 410)
        page.mouse.down(button="right")
        page.mouse.move(511, 354, steps=9)
        page.mouse.up(button="right")
        page.mouse.wheel(0, 120)
        page.keyboard.up("Space")
        page.keyboard.up(key)
        page.keyboard.press("Tab")
        page.wait_for_function("!ifscape.inspect().state.hud")
        final = player.send({"op": "pause", "value": True})["final"]
        frame = host.capture(player, "web_trace")
        with page.expect_download() as files:
            page.keyboard.press("F9")
        files.value.save_as(str(path))
        require(not page.evaluate("Object.keys(localStorage).length"), "Recording polluted player saves")
    return final, frame


def cross(name, project, folder, target, path, pair, temp):
    state, snapshot = pair
    script = read_object(path)
    validate_replay(project, script, "recording")
    require(script["recordedTicks"] == state["frame"] and script["recordedWith"] == VERSION, script)
    script["steps"].append({"op": "capture", "name": "played"})
    result = run(project, target, folder, script, temp, True)
    final = result["final"]
    # Debug pause only gates the real-time clock. It is not gameplay input.
    def selected(j):
        return {"play": {key: j[key] for key in STATE_FIELDS if key != "paused"}}
    stats = compare(selected(state), selected(final), .0001)
    shot = (temp / "played.png").read_bytes()

    def rgb(data):
        with Image.open(io.BytesIO(data)) as image:
            return np.array(image.convert("RGB"), dtype=np.int16)
    diff = float(np.abs(rgb(snapshot) - rgb(shot)).mean())
    require(diff < 3, f"Playback image differs for {name}, {diff}")
    return {"ticks": script["recordedTicks"], "operations": len(script["steps"]) - 1,
            "scriptSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "script": path.name, "bytes": path.stat().st_size, "state": stats,
            "meanRGB": round(diff, 6), "originalSHA256": hashlib.sha256(snapshot).hexdigest(),
            "replaySHA256": hashlib.sha256(shot).hexdigest(), "released": result["released"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--build", type=Path, help="development builds instead of release archives")
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    args = parser.parse_args()
    traces = args.reports.resolve() / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    # --build is useful for iteration, but has no release archive to attest.
    summary = {"version": VERSION, "startedUtc": now(), "packages": {}, "results": {}}
    with tempfile.TemporaryDirectory(prefix="recordings-", dir=scratch_dir()) as location:
        tmp = Path(location)
        for name in GAMES:
            project = game(name)
            bins = {}
            for platform in ("windows", "web"):
                if args.build:
                    bins[platform] = (args.build / name / platform / "bin").resolve()
                else:
                    stem = f"{name}-{platform}"
                    bins[platform] = tmp / stem
                    summary["packages"][stem] = extract(args.dist, stem, bins[platform])
            for source, target, recorder in (("windows", "web", record_native), ("web", "windows", record_web)):
                path = tmp / f"{name}-{source}.json"
                actual = recorder(name, bins[source], path)
                report = cross(name, project, bins[target], target, path, actual, tmp)
                shutil.copyfile(path, traces / path.name)
                summary["results"][path.stem] = report
                print(path.name, report["ticks"], "ticks,", report["meanRGB"], "mean RGB delta", flush=True)
        # Verify the Web bridge for replay payloads larger than a typical C stack allocation.
        with host.browser(bins["web"]) as player:
            result = player.page.evaluate("""() => {
                const steps=Array.from({length:20000},(_,i)=>({op:'mouse',x:i%1100,y:i%700}));
                steps.push({op:'assert',path:'/input/mouse',eq:[19999%1100,19999%700]});
                const data=ifscape.run({steps});
                return {ok:data.ok, bytes:JSON.stringify({steps}).length, assertion:data.assertions[0]};
            }""")
            require(result["ok"] and result["bytes"] > 500000, result)
            summary["largeRequest"] = result
    summary.update(ok=True, finishedUtc=now())
    write_json(args.reports / "recording.json", summary)


if __name__ == "__main__":
    main()
