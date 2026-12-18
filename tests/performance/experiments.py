"""Two non-delivery probes using disposable copies of the ordinary Skyway players.

python -B tests/performance/experiments.py --build .local/build --reports .local/reports/local/probes --runs 3
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import shutil
from statistics import median
import tempfile
from time import perf_counter
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import require
from tests.regression.data_reload import mean_rgb, patch, simulation
from tests.support.package_support import PLATFORMS, VERSION, now
from toolchain.inspection.compare import OBSERVATIONS, pixels
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.sessions.web import serve
from PIL import Image, ImageChops

GAME = host.ROOT / "examples/skyway"
MAIN, RULES = "assets/scripts/main.lua", "assets/scripts/rules.lua"
SEED = 1709
TARGETS = (36, 62, 71, 107, 371)
MAX_ROUNDING_MEAN = .0001


def encoded(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def rgba(png):
    with Image.open(io.BytesIO(png)) as image:
        require(image.format == "PNG" and image.size == (1280, 720), "Unexpected framebuffer")
        return digest(image.convert("RGBA").tobytes())


def stamp(state):
    s = state["state"]
    return {"frame": state["frame"], "generation": state["generation"],
            "pilot": state["entities"]["pilot"]["position"][:2],
            "keys": state["input"]["keys"], "delivered": s["delivered"],
            "gold": s["gold"], "boost": s["boost"], "stateSha256": digest(encoded(s))}


class Evidence:
    """Keep exact observed files once, even when multiple comparisons are byte-identical."""

    def __init__(self, root, platform, name):
        self.root = root
        self.folder = root / "experiments" / platform / name
        self.folder.mkdir(parents=True, exist_ok=True)
        self.files = {}
        self.comparisons = []

    def store(self, filename, data):
        key = digest(data)
        if key not in self.files:
            path = self.folder / filename
            path.write_bytes(data)
            self.files[key] = {"file": path.relative_to(self.root).as_posix(),
                               "bytes": len(data), "sha256": key}
        return self.files[key]

    def save(self, name, state, png=None):
        result = {**stamp(state), "simulation": self.store(name + ".json", encoded(simulation(state)))}
        if png is not None:
            result["png"] = {**self.store(name + ".png", png), "rgbaSha256": rgba(png)}
        return result

    def compare_frames(self, label, a, b):
        left, right = a["png"], b["png"]
        exact = left["rgbaSha256"] == right["rgbaSha256"]
        check = {"label": label, "exactRGBA": exact, "first": left["file"], "second": right["file"],
                 "changedPixels": 0, "meanRGB": 0, "maxChannel": 0, "sameAlpha": True}
        self.comparisons.append(check)
        if not exact:
            x, y = self.root / left["file"], self.root / right["file"]
            delta = pixels(x, y, MAX_ROUNDING_MEAN)
            with Image.open(x) as first, Image.open(y) as second:
                planes = [image.convert("RGBA").getchannel("A") for image in (first, second)]
                check["sameAlpha"] = ImageChops.difference(*planes).getbbox() is None
            check.update({k: delta[k] for k in ("changedPixels", "meanRGB", "maxChannel", "bounds")})
            require(check["sameAlpha"] and delta["ok"] and delta["maxChannel"] <= 1,
                    f"More than edge rounding in {label}: {check}")
        return exact


@contextmanager
def second_web(root, peer):
    # Nesting two sync_playwright() contexts is invalid. Each player still has
    # its own HTTP origin, browser context, WebGL context, Wasm module and FS.
    with serve(root) as url:
        context = peer.page.context.browser.new_context(viewport={"width": 1280, "height": 720})
        errors = []
        try:
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            start = perf_counter()
            page.goto(url + "?test=1", wait_until="domcontentloaded")
            ready = page.wait_for_function("window.ifscapeError || !!window.ifscape").json_value()
            require(ready is True, f"Second Web player failed to start: {ready}")
            client = host.Web(page)
            client.startup = 1000 * (perf_counter() - start)
            yield client
            client.close()
            require(not errors, f"Second Web player errors: {errors}")
        finally:
            context.close()


@contextmanager
def player(build, platform, peer=None):
    with tempfile.TemporaryDirectory(prefix=f"skyway-probe-{platform}-", dir=scratch_dir()) as folder:
        tree = Path(folder) / "player"
        shutil.copytree(build / "skyway" / platform / "bin", tree)
        if platform == "windows":
            session = host.native(tree / "skyway.exe")
        else:
            session = host.browser(tree) if peer is None else second_web(tree, peer)
        with session as client:
            start = control(client, {"op": "pause", "value": True})["final"]
            require(start["frame"] == 0 and start["version"] == VERSION, "Wrong build or startup frame")
            for path in (MAIN, RULES, "assets/scripts/panel.lua"):
                require(start["script"]["files"][path] == digest((GAME / path).read_bytes()),
                        f"Source differs from player at {path}")
            yield client


def checked(reply):
    require(reply["ok"] and not reply["errors"], reply.get("errors"))
    state = reply["final"]
    require(state["paused"] and state["seed"] == SEED and not state["errors"],
            f"Unexpected session at frame {state['frame']}: {state['errors']}")
    return reply


def control(client, *steps):
    return checked(client.send(*steps))


def reload_file(client, path, data):
    reply = checked(patch(client, {path: data}, "reloadData"))
    state, info = reply["final"], reply["reload"]
    require(info["accepted"] and info["op"] == "reloadData" and state["frame"] == 0,
            "reloadData did not replace the old session at frame zero")
    require(state["script"]["files"][path] == digest(data), "Wrong active script hash")
    return reply


def timing(samples):
    return {"samplesMs": samples, "medianMs": {
        name: round(median(item[name] for item in samples), 3) for name in samples[0]}}


def ms(end, start):
    return round(1000 * (end - start), 3)


def key(name, down=True):
    return {"op": "key", "key": name, "down": down}


def step(frames):
    return {"op": "step", "frames": frames}


# Boundaries are cumulative ticks. The new segment's input arrives immediately
# before the next tick. Holding RIGHT and then DOWN makes the repeated frame 36
# distinguishable after R resets the scene on cumulative tick 71.
SEGMENTS = ((70, [key("RIGHT")]), (71, [key("RIGHT", False), key("R")]),
            (107, [key("R", False), key("DOWN")]),
            (371, [key("DOWN", False), key("RIGHT")]))


def interval(start, end):
    steps, left = [], 0
    for right, inputs in SEGMENTS:
        length = min(right, end) - max(left, start)
        if length > 0:
            if start <= left:
                steps.extend(inputs)
            steps.append(step(length))
        left = right
    return steps


def set_state(state):
    # The live protocol writes individual /state/... values, never /entities.
    def pointer(name):
        return "/state/" + name.replace("~", "~0").replace("/", "~1")
    return [{"op": "set", "path": pointer(name), "value": value} for name, value in state["state"].items()]


def hidden_local(client, evidence):
    # A test-only closure records a key unused by Skyway. Its first observable
    # effect occurs one tick after both histories have identical public state.
    original = (GAME / MAIN).read_bytes()
    marker = b"local function update(ctx, dt)"
    require(original.count(marker) == 1, "Update the closure probe for this Skyway revision")
    probe = original.replace(marker, b"""local privateTick = 0
local function update(ctx, dt)
    if ctx.frame == 1 then privateTick = ctx.held("SPACE") and 1 or 0 end
    if ctx.frame == 2 then ctx.state.probe = privateTick end""")
    reload_file(client, MAIN, probe)
    first = control(client, key("SPACE"), step(1), {"op": "clear"})["final"]
    a = evidence.save("local-a", first, host.capture(client, "local-a"))
    future_a = control(client, step(1))["final"]
    second = control(client, {"op": "reset"}, step(1), {"op": "clear"}, *set_state(first))["final"]
    b = evidence.save("local-b", second, host.capture(client, "local-b"))
    future_b = control(client, step(1))["final"]
    require(simulation(first) == simulation(second),
            "Control histories did not converge before the private local became observable")
    identical = evidence.compare_frames("private-state-control", a, b)
    require((future_a["state"]["probe"], future_b["state"]["probe"]) == (1, 0),
            "Expected distinct private closure histories")
    return {"fixtureOnly": True, "scriptSha256": digest(probe), "tick1": [a, b],
            "tick1SimulationAndPixelsEqual": identical, "sameNextInput": [step(1)],
            "tick2ProbeValues": [1, 0], "tick2": [evidence.save("local-next-a", future_a),
                                                  evidence.save("local-next-b", future_b)],
            "difference": "A held SPACE during tick 1. Both cleared input. Only the injected local remembers it."}


def rewind(client, evidence, runs):
    reference, rows = {}, {}
    start = 0
    for target in TARGETS:
        state = control(client, *interval(start, target))["final"]
        require(state["frame"] == (target if target < 71 else target - 71), "Scene-frame mapping changed")
        png = host.capture(client, f"forward-{target}")
        reference[target] = (state, png)
        rows[target] = {"forward": evidence.save(f"forward-{target}", state, png)}
        start = target
    require(rows[36]["forward"]["pilot"] == [296, 360] and rows[107]["forward"]["pilot"] == [152, 504]
            and rows[36]["forward"]["png"]["rgbaSha256"] != rows[107]["forward"]["png"]["rgbaSha256"],
            "Repeated scene frame 36 must identify two visibly different instants")

    # Seek backwards from a later scene by rebuilding independent input prefixes.
    for target in reversed(TARGETS):
        original, _ = reference[target]
        steps = interval(0, target)
        samples = []
        exact = 0
        for n in range(runs):
            begin = perf_counter()
            zero = control(client, {"op": "reset"})["final"]
            reset = perf_counter()
            rebuilt = control(client, *steps)["final"]
            replayed = perf_counter()
            label = f"rebuild-{target}-{n+1}"
            png = host.capture(client, label)
            captured = perf_counter()
            artifact = evidence.save(label, rebuilt, png)
            require(zero["frame"] == 0 and simulation(original) == simulation(rebuilt),
                    f"Simulation changed while replaying prefix {target}")
            exact += evidence.compare_frames(label, rows[target]["forward"], artifact)
            if n == 0:
                rows[target]["rebuilt"] = artifact
            samples.append({"reset": ms(reset, begin), "prefixReplay": ms(replayed, reset),
                            "resetToState": ms(replayed, begin), "capture": ms(captured, replayed),
                            "resetToPng": ms(captured, begin)})
        rows[target].update(**timing(samples), equalSimulations=runs, equalPixelFrames=exact,
                            prefixBytes=len(encoded(steps)))

    original, source_png = reference[62]
    pasted = control(client, {"op": "reset"}, *set_state(original))["final"]
    pasted_png = host.capture(client, "state-only")
    delta = mean_rgb(source_png, pasted_png)
    require(original["state"] == pasted["state"] and pasted["frame"] == 0 and
            original["entities"]["pilot"]["position"] != pasted["entities"]["pilot"]["position"] and
            original["input"]["keys"] != pasted["input"]["keys"] and delta > 0,
            "Expected public /state to omit the original world, frame, input and pixels")
    return {"arbitraryLosslessRestoreDemonstrated": False,
            "method": "Forward observations, then reset and replay each input prefix in descending tick order.",
            "inputs": interval(0, TARGETS[-1]), "targetsByCumulativeTick": rows,
            "repeatedFrame": {"sceneFrame": 36, "ticks": [36, 107], "resetTick": 71},
            "stateOnly": {"sourceTick": 62, "sameState": True, "sameSimulation": False,
                          "meanRGB": delta, "pasted": evidence.save("state-only", pasted, pasted_png)},
            "hiddenLocal": hidden_local(client, evidence)}


def gust():
    # Preserve the real replay's named observations. step works while paused.
    source = read_object(GAME / "tests/gust.json")
    require(source["seed"] == SEED, "Unexpected gust seed")
    steps = []
    for command in source["steps"]:
        op = command["op"]
        if op == "assert":
            continue
        require(op in ("key", "advance", "snapshot"), f"Unexpected gust command {op}")
        steps.append(step(command["frames"]) if op == "advance" else command)
    mark = next(i for i, command in enumerate(steps) if command.get("name") == "postmark")
    return steps[:mark+1], steps[mark+1:]


def marks(reply, boosted):
    states = {s["frame"]: s["state"] for s in reply["snapshots"]}
    expected = {35: 292, 36: 296, 37: 304, 54: 440,
                55: 448 if boosted else 444, 62: 504 if boosted else 472}
    for frame, x in expected.items():
        require(states[frame]["entities"]["pilot"]["position"][0] == x, f"Wrong pilot x at {frame}")
    require(states[36]["state"]["boost"] == (75 if boosted else 18), "Wrong gust duration")
    at_mark = reply["final"]
    require(at_mark["frame"] == 62 and at_mark["state"]["gold"] == int(boosted) and
            at_mark["state"]["delivered"] == int(boosted), "Unexpected delivery at tick 62")
    return {frame: stamp(states[frame]) for frame in expected}


def memory(state):
    perf = state["performance"]
    return {"kind": perf.get("memoryKind"), "bytes": perf.get("memoryBytes"),
            "textureBytesEstimate": state["resources"]["gpu"]["textureBytesEstimate"]}


def switch(old, candidate, evidence, runs):
    prefix, tail = gust()
    original = (GAME / RULES).read_bytes()
    require(original.count(b"boostTicks = 75") == 1, "Update the rule probe for this Skyway revision")
    changed = original.replace(b"boostTicks = 75", b"boostTicks = 18")
    before = control(old, *prefix)
    initial = before["final"]
    baseline = marks(before, True)
    old_png = host.capture(old, "a62")
    a = evidence.save("a62", initial, old_png)
    samples, replacements = [], []
    for n in range(runs):
        # Always measure an actual 75 -> 18 edit from the same original mark.
        if n:
            reload_file(candidate, RULES, original)
        mirror = control(candidate, *prefix)["final"]
        require(simulation(mirror) == simulation(initial), "Original instances differ before edit")
        if not n:
            b0 = evidence.save("b62-control", mirror, host.capture(candidate, "b62-control"))
            evidence.compare_frames("control-instances", a, b0)
        begin = perf_counter()
        replacement = reload_file(candidate, RULES, changed)
        replaced = perf_counter()
        after = control(candidate, *prefix)
        replayed = perf_counter()
        label = f"b62-run{n+1}"
        new_png = host.capture(candidate, label)
        captured = perf_counter()

        zero, info = replacement["final"], replacement["reload"]
        require(zero["generation"] == mirror["generation"] + 1 and not zero["input"]["keys"] and
                zero["entities"]["pilot"]["position"][0] == 152 and zero["state"]["gold"] == 0 and
                zero["state"]["entities"]["wind1"]["boostTicks"] == 18,
                "Expected a new scene and script, without the old frame, input or progress")
        current = after["final"]
        observations = marks(after, False)
        item = evidence.save(label, current, new_png)
        if not n:
            b = item
            revised = observations
            reset = evidence.save("b-reload-zero", zero)
            delta = mean_rgb(old_png, new_png)
            require(delta > 0 and a["stateSha256"] != b["stateSha256"], "Expected a visible rule change")
        require(item["simulation"]["sha256"] == b["simulation"]["sha256"], "Inconsistent repeated edits")
        if n:
            evidence.compare_frames(label, b, item)
        replacements.append({"op": info["op"], "mode": info["mode"], "reusedGraphics": info["reusedGraphics"],
                             "frameBefore": mirror["frame"], "frameAfter": zero["frame"],
                             "generationBefore": mirror["generation"], "generationAfter": zero["generation"]})
        samples.append({"engineReload": info["elapsedMs"], "patchRoundTrip": ms(replaced, begin),
                        "prefixReplay": ms(replayed, replaced), "patchToState": ms(replayed, begin),
                        "capture": ms(captured, replayed), "patchToPng": ms(captured, begin)})

    held = control(old, {"op": "inspect"})["final"]
    still = evidence.save("a62-held", held, host.capture(old, "a62-held"))
    require(simulation(held) == simulation(initial) and stamp(held) == stamp(initial),
            "The paused original changed while B was edited")
    evidence.compare_frames("paused-original", a, still)
    end_a, end_b = (control(client, *tail)["final"] for client in (old, candidate))
    require(all(state["frame"] == 70 and state["state"]["delivered"] == 1 for state in (end_a, end_b))
            and [end_a["state"]["gold"], end_b["state"]["gold"]] == [1, 0],
            "Expected gold and ordinary deliveries at tick 70")
    return {"inPlaceSwitchDemonstrated": False, "retainedOriginal": True,
            "method": "Two independent paused instances. Replace B at frame 62, then replay from zero.",
            "rule": {"file": RULES, "boostTicks": [75, 18], "sha256": [digest(original), digest(changed)]},
            "prefix": prefix, "tail": tail, "changes": replacements, **timing(samples),
            "startupMs": {"A": round(old.startup, 3), "B": round(candidate.startup, 3)},
            "memoryAt62": {"A": memory(held), "B": memory(current)},
            "marks": {"A": baseline, "B": revised}, "BbeforeEdit": b0, "BafterReload": reset,
            "at62": {"A": a, "B": b, "AafterBEdits": still, "meanRGB": delta},
            "at70": {"A": evidence.save("a70", end_a, host.capture(old, "a70")),
                     "B": evidence.save("b70", end_b, host.capture(candidate, "b70"))}}


def run(args, platform, name):
    evidence = Evidence(args.reports, platform, name)
    with player(args.build, platform) as a:
        if name == "rewind":
            result = rewind(a, evidence, args.runs)
            clients = [a]
        else:
            with player(args.build, platform, peer=a) as b:
                result = switch(a, b, evidence, args.runs)
            clients = [a, b]
        if platform == "web":
            result["browserVersion"] = a.version
    result.update(ok=True, released=[client.released for client in clients],
                  artifacts=list(evidence.files.values()), frameComparisons=evidence.comparisons)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=host.ROOT / ".local/build")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--allow-rounding", action="store_true",
                        help="Allow up to one RGB level and mean 0.0001 per frame. Still report exact comparisons.")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    args.build, args.reports = args.build.resolve(), args.reports.resolve()
    if any(args.reports.is_relative_to(args.build / "skyway" / p / "bin") for p in PLATFORMS):
        parser.error("Do not write experiment evidence into the original player folders")
    report = {
        "ok": False, "version": VERSION, "startedUtc": now(), "game": "skyway", "seed": SEED,
        "runs": args.runs, "platforms": {}, "errors": [],
        "scope": "Technical experiments only. ok records the outcome of the evidence checks.",
        "comparison": {"ignoredInspectFields": [*OBSERVATIONS, "generation"],
                       "pixels": "Exact RGBA counts are separate. meanRGB is per channel on 0..255. Alpha must match.",
                       "allowedMaxRGB": 1 if args.allow_rounding else 0,
                       "allowedMeanRGB": MAX_ROUNDING_MEAN if args.allow_rounding else 0,
                       "artifacts": "Paths relative to this report. Byte-identical observations share a file."},
        "timing": [
            "Wall time includes host control, player responses and any automatic drawing. One paused request per stage.",
            "Prefix replay uses fixed steps. A/B also collects named snapshots. PNG capture is a separate request.",
            "engineReload measures replacement inside the player. patchRoundTrip includes file or MEMFS changes.",
            "Startup, preparing the old mark, restoring the original rule and evidence processing are outside samples.",
            "Live command round trips can be dominated by polling and serialization, especially for short prefixes.",
            "Memory is per-instance Windows working set or Wasm heap capacity. Browser and GPU overhead are separate."],
        "limits": [
            "Sampled ticks, fixed content, no saves. Rebuilding requires the original scripts, assets, seed and input.",
            "Replay work grows with input history. Set operations cannot restore the world or private Lua locals.",
            "Visible equality does not certify physics internals, audio history, external writes or arbitrary snapshots.",
            "reloadData creates a fresh session. No migration or instantaneous in-place old/new switch was demonstrated.",
            "A/B uses two live players. On Web they share a browser process with separate contexts and origins."],
    }
    output = args.reports / "experiments.json"
    for platform in PLATFORMS:
        results = report["platforms"][platform] = {}
        for name in ("rewind", "switch"):
            try:
                entry = results[name] = run(args, platform, name)
                times = entry["targetsByCumulativeTick"][371] if name == "rewind" else entry
                print(platform, name, times["medianMs"], flush=True)
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                results[name] = {"ok": False, "error": message}
                report["errors"].append(f"{platform}/{name}: {message}")
                print(platform, name, message, flush=True)
            write_json(output, report)
    checks = [test for entries in report["platforms"].values() for result in entries.values()
              for test in result.get("frameComparisons", [])]
    report["comparedFrames"] = len(checks)
    report["exactFrames"] = sum(c["exactRGBA"] for c in checks)
    if not args.allow_rounding and report["exactFrames"] != len(checks):
        report["errors"].append("Not all decoded RGBA frames are identical. See frameComparisons.")
    print("Identical RGBA frames:", report["exactFrames"], "/", len(checks), flush=True)
    report.update(ok=not report["errors"], finishedUtc=now())
    write_json(output, report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
