"""Free-running Vale route, tested against the fixed-step host and actual player pixels."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, native, require
from tests.support.package_support import extract
from toolchain.build.package import sha256
from toolchain.projects.project import VERSION, read_object, scratch_dir, write_json
import numpy as np
from PIL import Image

HOLDS = (84, 240, 480, 240, 240, 162)
STAGES = ("tide", "maple", "snow", "gate")
MELODY = [3, 1, 2]
ACCENTS = [(255, 147, 76), (224, 171, 255), (81, 228, 207)]


def route():
    """Stop inside each interaction radius, short of the solid bell pillars."""
    steps = []

    def hold(key, frames=3, rest=6):
        steps.extend([{"op": "key", "key": key, "down": True}, {"op": "advance", "frames": frames},
                      {"op": "key", "key": key, "down": False}, {"op": "advance", "frames": rest}])

    hold("ENTER")
    for index, (key, frames) in enumerate(zip("WDADWS", HOLDS)):
        hold(key, frames, rest=21)
        stage = {1: "tide", 2: "maple", 4: "snow", 5: "gate"}.get(index)
        if stage:
            hold("E")
            steps.extend([{"op": "assert", "path": "/state/order", "eq": MELODY[:STAGES.index(stage)+1]},
                          {"op": "assert", "path": "/state/phase", "eq": "echo" if stage == "gate" else "playing"}])
            steps.append({"op": "capture", "name": "reference-"+stage})
    for key in MELODY:
        hold(str(key))
    return steps


def perturbed(steps, offsets):
    """Change the last held segment before each movement key-up. Preserve the original input order."""
    commands = [{"op": "reset"}]
    releases = []
    for step in steps:
        if step.get("name") == "end":
            break
        if step["op"] == "advance":
            commands.append({"op": "step", "frames": step["frames"]})
        elif step["op"] in ("key", "tap", "mouse"):
            if step["op"] == "key" and not step["down"] and step["key"] in ("W", "A", "S", "D"):
                require(commands[-1]["op"] == "step", "Expected a movement hold")
                commands[-1]["frames"] += offsets[len(releases)]
                releases.append(step["key"])
            commands.append(step)
    require(releases == list("WDADWS"), "Movement groups changed")
    return commands


def check_timing(exe, baseline):
    """Run the same timing perturbations on both routes. Never use them on a retail build."""
    samples = [[d, 0, 0, 0, 0, 0] for d in range(-9, 10)]
    samples += [[1, -1, 1, 0, -1, 1], [-1, 1, 0, -1, 1, -1], [0, 1, -1, 1, -1, 0], [0, -1, 1, -1, 1, 0]]
    result = {"host": "test", "baselineSha256": sha256(baseline), "runs": len(samples)}
    with native(exe) as player:
        for label, steps in (("fixed", read_object(baseline)["steps"]), ("live", route())):
            cases = []
            for offsets in samples:
                reply = player.send(*perturbed(steps, offsets))
                require(reply["ok"], reply.get("errors"))
                state = reply["final"]["state"]
                cases.append({"offsets": offsets, **{k: state[k] for k in ("phase", "order", "rescues", "near")}})
            result[label] = {"cases": cases, "won": sum(c["phase"] == "won" for c in cases)}
    return result


def measure(frame):
    """Recognize the HUD, gate and final panel using the game's 1280×720 design coordinates."""
    require(frame.shape == (720, 1280, 3), "Expected the normalized player frame")

    def count(x, y, tint, radius=12, tolerance=16):
        region = frame[y-radius:y+radius+1, x-radius:x+radius+1]
        return int(np.count_nonzero(np.max(np.abs(region.astype(np.int16)-tint), axis=2) <= tolerance))

    # The thin antialiased tick has about 27 aqua pixels, a bell has over
    # 120 accent pixels. A lit flag needs both the tick and loss of the bell.
    done = [count(x, 91, (138, 255, 224), tolerance=32) for x in (55, 140, 225)]
    bells = [count(x, 91, c) for x, c in zip((55, 140, 225), ACCENTS)]
    buttons = [count(x, 425, c, 22) for x, c in zip((455, 640, 825), ACCENTS)]
    top = [[count(x, 308, c) for c in ACCENTS] for x in (455, 606, 757)]
    finale = count(124, 146, (255, 207, 113), 35)
    view, lights, order = "unknown", [], []
    if finale >= 650:
        view = "won"
    elif min(buttons) >= 250:
        view = "gate"
        order = [row.index(max(row))+1 if max(row) >= 70 else 0 for row in top]
    elif all((d >= 10 and b < 30) or (b >= 60 and d < 10) for d, b in zip(done, bells)):
        view = "hud"
        lights = [key for key, n in enumerate(done, 1) if n >= 10]
    return {"view": view, "lights": lights, "order": order, "donePixels": done, "bellPixels": bells,
            "buttonPixels": buttons, "gatePixels": top, "finalPixels": finale}


def mismatch(stage, sample):
    """A recognizable wrong stage is route drift. A missing/invalid panel is an image failure."""
    if sample["view"] == "unknown":
        return "image"
    if stage == "won":
        ok = sample["view"] == "won"
    elif stage == "gate":
        ok = sample["view"] == "gate" and sample["order"] == MELODY
    else:
        expected = sorted(MELODY[:STAGES.index(stage)+1])
        ok = sample["view"] == "hud" and sample["lights"] == expected
    return None if ok else "route"


def references(out, state):
    require(state["phase"] == "won" and state["order"] == MELODY and state["rescues"] == 0,
            "Test host did not complete the intended route")
    results = {}
    for stage in (*STAGES, "won"):
        path = out/("reference.png" if stage == "won" else "reference-"+stage+".png")
        with Image.open(path) as image:
            sample = measure(np.asarray(image.convert("RGB").resize((1280, 720))))
        require(not mismatch(stage, sample), ("Reference image", stage, sample))
        results[stage] = {"file": path.name, "sha256": sha256(path), **sample}
    return results


class Trial:
    """One player attempt. No retry or inserted key events after a failed checkpoint."""

    def __init__(self, player, out, capture, input_only):
        self.player, self.out, self.capture = player, out, capture
        self.record = player.record
        self.visual = not input_only
        self.record.update(coverage="full" if self.visual else "inputAndSaveOnly", stages={}, events=[])
        self.started = time.perf_counter()
        self.excluded = 0.
        self.before = None

    def mark(self, stage, kind):
        self.record["checking"] = {"stage": stage, "kind": kind}

    def ms(self):
        return round((time.perf_counter()-self.started)*1000, 3)

    def confirm(self, stage, image):
        sample = measure(image)
        self.record["stages"][stage].update(sample)
        issue = mismatch(stage, sample)
        if not issue:
            return
        self.mark(stage, issue)
        # One diagnostic frame records a delayed display without accepting it
        # as a replacement, or repeating the action.
        self.player.wait(.25)
        try:
            self.record["afterFailure"] = {"atMs": self.ms(), **measure(self.capture(
                self.player, self.out, "failure-after"))}
        except Exception as exc:
            self.record["afterFailure"] = {"atMs": self.ms(), "unavailable": type(exc).__name__}
        raise AssertionError(f"Vale {issue} failure at {stage}: {sample}")

    def failed(self, exc):
        check = self.record.pop("checking")
        failure = self.record["failure"] = {**check, "error": type(exc).__name__,
                                            "lastInputs": self.record["events"][-6:], "atMs": self.ms()}
        # If acquiring a frame itself failed (e.g. loss of foreground), do
        # not attempt a second capture. An earlier guarded frame is still useful.
        if self.before is not None:
            path = self.out/"failure-before.png"
            try:
                self.before.save(path)
                self.record.setdefault("captures", {})[path.name] = sha256(path)
            except OSError as error:
                failure["unavailable"] = type(error).__name__
        if check["kind"] == "image" and "afterFailure" not in self.record:
            self.record["afterFailure"] = {"atMs": self.ms(), "unavailable": type(exc).__name__}

    def play(self, steps):
        self.started = time.perf_counter()
        tick = 0
        pending = iter((*STAGES, "won"))
        stage = next(pending)
        self.mark(stage, "input")
        for step in steps:
            op = step["op"]
            if op == "advance":
                tick += step["frames"]
                continue
            if op not in ("key", "capture"):
                continue  # Assertions are exclusively for the test host.
            delay = self.started + self.excluded + tick/60 - time.perf_counter()
            if delay > 0:
                self.player.wait(delay)
            if op == "capture":
                require(step["name"] == "reference-"+stage, "Checkpoint order changed")
                if self.visual:
                    self.mark(stage, "image")
                    start = time.perf_counter()
                    self.record["stages"][stage]["atMs"] = self.ms()
                    frame = self.capture(self.player, self.out, stage)
                    self.confirm(stage, frame)
                    self.excluded += time.perf_counter()-start
                    self.record["stages"][stage]["confirmedMs"] = self.ms()
                self.before = None
                stage = next(pending)
                self.mark(stage, "input")
                continue
            if self.visual and step["down"] and (step["key"] == "E" or step["key"] == "2"):
                # All controls are up here. Preserve the pre-interaction image
                # in memory only. Never charge a capture to the next key hold.
                self.mark(stage, "image")
                self.record["stages"][stage] = {"beforeMs": self.ms()}
                start = time.perf_counter()
                self.before = self.player.image()
                self.excluded += time.perf_counter()-start
                self.mark(stage, "input")
            event = {"tick": tick, "actualMs": self.ms(), "captureMs": round(self.excluded*1000, 3), **step}
            self.record["events"].append(event)
            self.player.key(step["key"], step["down"])
            event["sentMs"] = self.ms()
        require(stage == "won", "Missing Vale stages")
        self.player.wait(max(.1, self.started + self.excluded + tick/60 - time.perf_counter()))

    def victory(self, image):
        self.mark("won", "image")
        self.record["stages"]["won"]["atMs"] = self.ms()
        self.confirm("won", image)
        self.record["stages"]["won"]["confirmedMs"] = self.ms()
        self.before = None


def diagnostic(args, work):
    """Use the same retail entry point in both schedules. Keep failures from both processes."""
    start = time.perf_counter()

    def run(platform):
        home = work/platform
        home.mkdir()
        env = dict(os.environ, IFSCAPE_HOME=str(home), TEMP=str(home), TMP=str(home), TMPDIR=str(home))
        options = ["--input-only"] if platform == "windows" else []
        if args.previous:
            options += ["--previous", str(args.previous)]
        command = [sys.executable, "-B", str(ROOT/"tests/e2e/retail.py"), "--projects", str(args.projects),
                   "--game", "vale", "--platform", platform, "--hosts", str(args.hosts),
                   "--dist", str(args.dist), "--reports", str(args.reports), *options]
        begin = time.perf_counter()
        process = subprocess.run(command, env=env)
        end = time.perf_counter()
        return {"startedMs": round((begin-start)*1000, 2), "endedMs": round((end-start)*1000, 2),
                "exitCode": process.returncode}

    workers = 2 if args.mode == "parallel" else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        platforms = ("windows", "web")
        spans = dict(zip(platforms, pool.map(run, platforms)))
    overlap = min(x["endedMs"] for x in spans.values()) - max(x["startedMs"] for x in spans.values())
    ok = all(x["exitCode"] == 0 for x in spans.values()) and (overlap > 0) == (workers == 2)
    write_json(args.reports/"schedule.json", {"version": VERSION, "mode": args.mode, "players": spans,
               "processOverlapMs": max(0, round(overlap, 2)), "ok": ok})
    require(ok, "Vale schedule or play failed. Inspect each platform's play.json before starting a new run.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("timing", "solo", "parallel"), required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--hosts", type=Path, required=True)
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--projects", type=Path, default=ROOT / "examples")
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    if args.mode != "timing" and not args.dist:
        parser.error("Provide --dist <release packages> to run the players")
    sources = [p.resolve() for p in (args.dist, args.hosts, args.projects, args.previous) if p]
    require(all(not args.reports.resolve().is_relative_to(source) for source in sources),
            "Diagnostic output must be separate from the games and packages")
    require(not args.reports.exists() or not any(args.reports.iterdir()), "Choose an empty diagnostic directory")
    with tempfile.TemporaryDirectory(prefix="vale-", dir=scratch_dir()) as temp:
        work = Path(temp)
        if args.mode == "timing":
            from tests.e2e.vale_evidence import check_vale_timing

            meta = read_object(args.hosts/"vale-windows.manifest.json")
            require(meta["project"] == "vale" and meta["platform"] == "windows"
                    and meta["version"] == VERSION and meta["profile"] == "test",
                    "Timing perturbations require the matching Windows test host")
            host = extract(args.hosts, "vale-windows", work)
            baseline = args.projects/"vale/tests/journey.json"
            result = {**check_timing(work/"vale.exe", baseline), "hostSha256": host["sha256"]}
            write_json(args.reports/"timing.json", result)
            check_vale_timing(result, sha256(baseline), host["sha256"])
        else:
            diagnostic(args, work)


if __name__ == "__main__":
    main()
