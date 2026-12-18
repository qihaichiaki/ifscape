"""Run both playable script projects on actual players before and after a rule edit."""
import argparse
import io
from pathlib import Path
import shutil
import tempfile
from time import perf_counter
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from PIL import Image, ImageChops
from tests.support.host import ROOT, require
from tests.regression.data_reload import mean_rgb, patch
from tests.support.package_support import PLATFORMS, VERSION, now
from tests.integration.scripting import RULES, digest, send, snapshot, step
from toolchain.inspection.compare import differences
from toolchain.projects.project import scratch_dir, write_json


def controls(game, player, folder, label):
    sky = game == "skyway"
    key = "RIGHT" if sky else "1"
    state = send(player, {"op": "key", "key": key, "down": True}, step(36 if sky else 1))
    marks = {}
    def mark(s):
        marks[str(s["frame"])] = {k: s[k] for k in ("scene", "frame", "state", "seed", "input")}
        marks[str(s["frame"])]["positions"] = {
            k: s["entities"][k]["position"] for k in (["pilot"] if sky else ["lotus1", "lotus5"])}
    mark(state)
    for n in ([18, 1, 7] if sky else [23]):
        state = send(player, step(n))
        mark(state)
    image = host.capture(player, label) if label == "restored" else snapshot(player, folder, label)
    captured = perf_counter()
    if sky:
        # The later delivery is an additional assertion, outside edit-to-PNG timing.
        mark(send(player, step(8)))
    return marks, image, captured


def exercise(game, platform, base, out, runs):
    out.mkdir(parents=True, exist_ok=True)
    src = (ROOT / "examples" / game / RULES).read_bytes()
    sky = game == "skyway"
    replacement = ((b"boostTicks = 75", b"boostTicks = 18") if sky else
                   (b"source == 1 and target == 5 then return true", b"source == 1 and target == 5 then return false"))
    require(src.count(replacement[0]) == 1, "Rule fixture changed")
    edit = src.replace(*replacement)
    with tempfile.TemporaryDirectory(prefix="playable-", dir=scratch_dir()) as tmp:
        binary = Path(tmp) / "bin"
        shutil.copytree(base / game / platform / "bin", binary)
        def inventory():
            return {f.name: (digest(f.read_bytes()), f.stat().st_mtime_ns) for f in binary.iterdir()
                    if f.suffix in (".exe", ".js", ".wasm")}
        code = inventory()
        require(bool(code), "Missing player")
        with (host.native(binary / (game + ".exe")) if platform == "windows" else host.browser(binary)) as player:
            init = send(player, {"op": "pause", "value": True})
            require(init["version"] == VERSION and init["script"]["files"][RULES] == digest(src),
                    "Unexpected game or version")
            opening = snapshot(player, out, "opening")
            before, a, _ = controls(game, player, out, "before")
            samples = []
            for index in range(runs):
                start = perf_counter()
                reply = patch(player, {RULES: edit})
                elapsed = 1000 * (perf_counter()-start)
                require(reply["ok"] and reply["reload"]["accepted"] and reply["reload"]["reusedGraphics"],
                        reply["errors"])
                fresh = reply["final"]
                require(fresh["frame"] == 0 and fresh["script"]["files"][RULES] == digest(edit),
                        "Stale gameplay dependency")
                after, b, captured = controls(game, player, out, "after")
                samples.append(dict(reloadMs=reply["reload"]["elapsedMs"], roundTripMs=elapsed,
                                    editToPngMs=1000*(captured-start)))
                require(patch(player, {RULES: src})["ok"], "Restoring source failed")
                again, r, _ = controls(game, player, out, "restored")
                diff = differences(before, again, 0, 4)
                restore_delta = mean_rgb(a, r)
                # Some native drivers round a few antialiased UI edge samples
                # differently, even on a repeated capture of the paused frame.
                with Image.open(io.BytesIO(a)) as left, Image.open(io.BytesIO(r)) as right:
                    rgb = ImageChops.difference(left.convert("RGB"), right.convert("RGB"))
                    maximum = max(high for _, high in rgb.getextrema())
                samples[-1].update(restoredMeanRgb=restore_delta, restoredMaxChannel=maximum)
                if not diff["ok"] or maximum > 1 or restore_delta > .0001:
                    (out / "mismatch.png").write_bytes(r)
                    raise AssertionError((game, platform, index, diff, restore_delta, maximum))
            delta = mean_rgb(a, b)
            require(delta > .001, "No visible result")
            if sky:
                require(before["54"]["positions"] == after["54"]["positions"] and
                        before["55"]["positions"] != after["55"]["positions"], "Wrong acceleration boundary")
                require(before["36"]["state"]["entities"]["wind1"]["ready"] is False, "Wind ring missed")
                require(before["54"]["state"]["delivered"] == after["54"]["state"]["delivered"] == 0,
                        "Early delivery")
                require([seq[f]["state"]["delivered"] for seq in (before, after) for f in ("62", "70")]
                        == [1, 1, 0, 1], "Unexpected delivery")
                require([seq["70"]["state"]["gold"] for seq in (before, after)] == [1, 0], "Wrong stamp")
                require([seq["70"]["state"]["entities"]["cape"]["frame"] for seq in (before, after)]
                        == [62, 70], "Wrong first delivery tick")
            else:
                require([(seq["1"]["state"]["board"], seq["1"]["state"]["lastPulse"])
                         for seq in (before, after)] == [(22, 19), (6, 3)], "Wrong propagation")
        require(code == inventory(), "Changed program")
        return {"ok": True, "code": {k: v[0] for k, v in code.items()}, "released": player.released,
                "samples": samples, "before": before, "after": after, "meanRgb": delta,
                "rules": [digest(src), digest(edit)], "dependencies": init["script"]["files"],
                "png": {k+".png": digest(v) for k, v in (("opening",opening),("before",a),("after",b))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    require(args.runs > 0 and not args.reports.resolve().is_relative_to(args.build.resolve()), "Check options")
    report = {"version": VERSION, "startedUtc": now(), "games": {}}
    for game in ("skyway", "tidal"):
        results = report["games"][game] = {}
        for platform in PLATFORMS:
            entry = results[platform] = exercise(game, platform, args.build, args.reports/game/platform, args.runs)
            print(game, platform, entry["meanRgb"], entry["samples"][0], flush=True)
        for key in ("before", "after", "dependencies"):
            diff = differences(results["windows"][key], results["web"][key], 0, 4)
            require(diff["ok"], diff)
        results["parity"] = True
    report.update(ok=True, finishedUtc=now())
    write_json(args.reports / "examples.json", report)


if __name__ == "__main__":
    main()
