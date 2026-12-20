"""Compare pose matching with a distance-driven graph on the same Quaternius rig and accepted route."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.cli import cli
from tests.support.host import require
from toolchain.build.package import sha256
from toolchain.inspection.pose import summarize
from toolchain.paths import ROOT
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

SAMPLE = ROOT / "templates/locomotion"
ORIGINAL = "9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53"
ROUTES = ("walk", "jog", "starts", "brake", "turn", "redirect", "spin", "strafe")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fixture(root, source):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "tests/fixtures/motion/matching.lua", assets / "scripts/main.lua")
    shutil.copyfile(SAMPLE / "NOTICE.txt", root / "NOTICE.txt")
    shutil.copyfile(SAMPLE / "assets/actor.graph.json", assets / "actor.graph.json")
    gait = read(SAMPLE / "assets/gait.motion.json")
    if source:
        require(
            sha256(source) == ORIGINAL, "Expected the CC0 UAL1_RM.glb identified in templates/locomotion/art/SOURCE.md"
        )
        profile = read(SAMPLE / "art/ual1.motion-index.json")
        aliases = dict(Walk="Walk_Loop", Jog="Jog_Fwd_Loop", Sprint="Sprint_Loop")
        for clip in gait["clips"]:
            clip["clip"] = aliases.get(clip["clip"], clip["clip"])
        extract = [item["clip"] for item in profile["clips"]]
    else:
        source = SAMPLE / "assets/models/actor.glb"
        profile = read(SAMPLE / "art/motion-index.json")
        extract = [item["clip"] for item in profile["clips"] if "velocity" not in item]

    write_json(root / "art/motion-index.json", profile)
    write_json(assets / "gait.motion.json", gait)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        model = Path(temp) / "motion.glb"
        index = Path(temp) / "moves.match.json"
        options = [item for name in extract for item in ("--clip", name)]
        cli("asset", "root-motion", source, "--root", "root", "--origin", "bind", "--yaw", *options, "--out", model)
        report = cli("asset", "motion-index", model, "--profile", root / "art/motion-index.json", "--out", index)
        shutil.copyfile(model, assets / model.name)
        shutil.copyfile(index, assets / index.name)
    write_json(
        root / "game.json",
        dict(
            id="matchprobe",
            title="Graph and motion matching",
            width=1152,
            height=432,
            scene="scenes/main.json",
            script="assets/scripts/main.lua",
        ),
    )
    actors = [
        dict(id=key, mesh=dict(model="assets/motion.glb", color=color, roughness=0.58))
        for key, color in (("graph", "#ffe7b9"), ("match", "#a3f7f6"), ("adjusted", "#a9e3ff"), ("locked", "#ffca99"))
    ]
    floor = dict(
        id="ground",
        position=[0, -0.08, 0],
        scale=[160, 0.16, 160],
        body3d={"size": [160, 0.16, 160]},
        mesh=dict(model="@cube", color="#5e7287", roughness=0.89),
    )
    environment = read(SAMPLE / "scenes/main.json")["environment"]
    environment.update(shadowSize=8, temporalAA=False, shadowCascades=1)
    camera = dict(eye=[0.6, 1.45, 4.3], target=[0, 0.94, 0], fov=34)
    write_json(
        root / "scenes/main.json",
        dict(
            name="matching",
            entities=[*actors, floor],
            camera3d=camera,
            environment=environment,
            prefabs=dict(probe=dict(mesh=dict(model="assets/motion.glb"))),
        ),
    )
    return Project.load(str(root)), report


def metrics(stats):
    count = stats["contacts"]
    require(count > 0, stats)
    values = sorted(stats["samples"])
    require(len(values) == count, stats["peak"])
    return dict(
        contacts=count,
        near=stats["near"],
        lowMm=round(stats["low"] * 1000, 3),
        p95=round(values[math.ceil(count * 0.95) - 1], 3),
        p99=round(values[math.ceil(count * 0.99) - 1], 3),
        slipMm=round(stats["slide"] / count, 3),
        peakMm=round(stats["peak"], 3),
        peakTick=stats["tick"],
        peakSide=stats["side"],
        velocityError=round(stats["root"] / 480, 4),
        turnError=round(stats["turn"] / 480, 3),
        turnFrames=stats["turning"],
        stalled=stats["stalled"],
        longestHold=stats["longest"],
        shinRms=round(math.sqrt(stats["knee"] / 958), 3),
        shinPeak=round(stats["angle"], 3),
    )


def measure(project, binary, directory, render, incline=None):
    steps = []
    if incline:
        steps.append(dict(op="key", key=incline, down=True))
    for route in ROUTES:
        offset = {"starts": 52, "brake": 85, "redirect": 130}.get(route, 82)
        steps.append(dict(op="advance", frames=offset))
        if render:
            steps.append(dict(op="capture", name=route, gameOnly=True))
        steps.extend((dict(op="advance", frames=480 - offset), dict(op="snapshot", name=route)))
    result = execute(project, "windows", binary, dict(steps=steps), directory, render=render, timeout=180)
    write_json(directory / "run.json", result)
    require(result["ok"] and not any(result["released"].values()), result.get("errors"))
    if render:
        require(len({row["sha256"] for row in result["captures"]}) >= 4, "unexpectedly identical character poses")
    rows = {}
    for capture in result["snapshots"]:
        state = capture["state"]["state"]
        require(state["grade"] == {"U": 0.24, "D": -0.24, None: 0}[incline], state["grade"])
        route = state["route"]
        require(0 < state["queries"] < 480 and state["evaluated"] > 0 and state["pruned"] > 0, state)
        require(sum(state["clips"].values()) == 480, state)
        rows[route] = dict(
            graph=metrics(state["graph"]),
            match=metrics(state["match"]),
            adjusted=metrics(state["adjusted"]),
            locked=metrics(state["locked"]),
            clips=state["clips"],
            switches=state["switches"],
            changes=state["changes"],
            queries=state["queries"],
            evaluated=state["evaluated"],
            pruned=state["pruned"],
        )
    require(tuple(rows) == ROUTES, list(rows))
    return rows


def transfer(project, binary, reports):
    steps = [
        dict(op="key", key="H", down=True),
        dict(op="advance", frames=267),
        dict(op="capture", name="approach", gameOnly=True),
        dict(op="advance", frames=213),
        dict(op="snapshot", name="handoff"),
    ]
    directory = reports / "handoff"
    trace = dict(pose=dict(entity="adjusted", joints=["ball_l", "ball_r", "hand_r"]), end=65)
    run = execute(project, "windows", binary, dict(steps=steps, trace=trace), directory, render=True, timeout=90)
    require(run["ok"], run.get("errors"))
    changes = [row["pose"]["transition"] for row in run["trace"]["rows"] if "transition" in row["pose"]]
    fade = read(project.path / "assets/moves.match.json")["settings"]["fade"]
    require(len(changes) == 3 and changes[0]["duration"] == 0, changes)
    require(changes[1]["rule"] == "takeoff" and changes[1]["from"] == changes[0]["to"], changes)
    require(changes[2]["from"] == "Jump_Loop" and changes[2]["duration"] == fade, changes)
    write_json(directory / "transitions.json", changes)
    state = run["snapshots"][-1]["state"]["state"]
    lanes = {name: state[name] for name in ("graph", "match", "adjusted", "locked")}
    write_json(reports / "handoff.json", lanes)
    for row in lanes.values():
        require(row["count"] == 10 and 0 < row["foot"] < 120 and 0 < row["hand"] < 105, row)
        # A smooth first tick followed by the same discontinuity a few
        # ticks later still fails the whole-window threshold.
        require(row["peak"] < 1.15 * lanes["graph"]["peak"], row)
    require(lanes["adjusted"]["land"] < 45 and lanes["locked"]["low"] > -1, lanes)


def walking(project, binary, reports, incline=None, label="walking"):
    slow = label == "creep"
    reverse = label == "reverse"
    native = label == "native"
    steps = [dict(op="key", key="W", down=True), dict(op="advance", frames=480), dict(op="snapshot", name=label)]
    if slow or reverse:
        steps.insert(0, dict(op="key", key="S" if slow else "R", down=True))
    if native:
        steps.insert(0, dict(op="key", key="N", down=True))
    if incline:
        steps.insert(0, dict(op="key", key=incline, down=True))
    feet = read(SAMPLE / "assets/actor.prefab.json")["properties"]["locomotion"]["feet"]
    probes = {
        foot["toe"]: {
            key: dict(node=foot["toe"] if key == "tip" else foot["ankle"], offset=foot[key])
            for key in ("ball", "heel", "tip")
        }
        for foot in feet
    }
    trace = dict(pose=dict(entity="locked", joints=[], probes=probes))
    run = execute(project, "windows", binary, dict(steps=steps, trace=trace), reports / label, render=False, timeout=90)
    require(run["ok"], run.get("errors"))
    observed = summarize({**run["trace"], **trace})
    markers = observed["markers"]
    write_json(reports / label / "markers.json", markers)
    require(observed["observed"] == 480 and len(markers) >= 2 and all(e["name"] == "step" for e in markers), markers)
    require(not slow or all(e["tick"] > 240 for e in markers), markers)
    if reverse:
        require(any(e["eventPhase"] == 0.495327 for e in markers), markers)
    require(observed["markerNear"] == len(markers) and all(e["floor"] == "ground" for e in markers), markers)
    state = run["snapshots"][0]["state"]["state"]
    steps = state["locked"]["steps"]
    write_json(reports / label / "steps.json", steps)
    require([(e["tick"], e["tag"]) for e in steps] == [(e["tick"], e["tag"]) for e in markers], steps)
    for step, marker in zip(steps, markers):
        hit = step.get("contact", {})
        require(hit.get("id") == "ground" and hit["probe"] in ("ball", "tip", "heel"), step)
        require(abs(hit["gap"]) < 0.035 and abs(hit["sole"][1] - hit["point"][1] - hit["gap"]) < 1e-5, step)
        observed = marker["contact"]
        require(observed["probe"] == hit["probe"] and math.dist(observed["point"], hit["point"]) < 1e-4, marker)
    summary = {}
    for key, mode in zip(("match", "adjusted", "locked"), ("default", "observed", "grounded")):
        row = state[key]
        flow = {name: row[name] for name in ("moving", "delay", "frozen", "stationary", "switches")}
        summary[mode] = {**metrics(row), **flow, "minSoleMm": round(row["sink"], 3), "maxSoleMm": round(row["lift"], 3)}
        if reverse or native:
            summary[mode].update(
                flips=row["flips"],
                spawnMm=round(row["spawn"], 3),
                minContactMm=round(row["minGap"], 3),
                maxContactMm=round(row["gap"], 3),
            )
            continue
        if slow:
            summary[mode].update({key: row[key] for key in ("short", "left", "right")})
            continue
        require(row["stationary"] == 80 and row["moving"] > 210 and row["delay"] <= 4, summary[mode])
        require(row["frozen"] <= 16 and 9 <= row["switches"] <= 15, summary[mode])
    write_json(reports / f"{label}.json", summary)
    if native:
        for row in summary.values():
            require(row["flips"] == 6 and row["moving"] == 420 and row["switches"] == 8, row)
            require(not row["delay"] and row["velocityError"] < 0.001 and row["shinPeak"] < 22, row)
        ground = summary["grounded"]
        require(ground["contacts"] > 190 and ground["peakMm"] < 15 and ground["p95"] < 3, ground)
        require(ground["minContactMm"] > -1, ground)
        return
    if reverse:
        for row in summary.values():
            require(row["flips"] == 6 and row["switches"] == 2 and row["velocityError"] < 0.0001, row)
            require(row["stationary"] == 20 and row["frozen"] <= 4 and not row["delay"], row)
        ground = summary["grounded"]
        require(ground["contacts"] > 440 and ground["peakMm"] < 4 and ground["shinPeak"] < 14, ground)
        require(ground["minSoleMm"] > -1 and ground["maxSoleMm"] < (36 if incline else 10), ground)
        require(ground["minContactMm"] > -1 and ground["maxContactMm"] < 16 and abs(ground["spawnMm"]) < 4, ground)
        return
    if slow:
        for row in summary.values():
            require(row["moving"] > 300 and row["stationary"] == 60 and row["delay"] <= 4 and row["short"] == 268, row)
            require(row["switches"] == 5 and row["frozen"] <= 8 and row["velocityError"] < 0.004, row)
            if not incline:
                require(row["peakMm"] < 4 and min(row["left"], row["right"]) > 80, row)
        ground = summary["grounded"]
        require(ground["contacts"] > 600 and ground["peakMm"] < 3 and min(ground["left"], ground["right"]) > 80, ground)
        require(ground["minSoleMm"] > -1 and ground["maxSoleMm"] < 25 and ground["shinPeak"] < 18, ground)
        return
    if not incline:
        for row in summary.values():
            require(row["peakMm"] < 30 and row["contacts"] > 520 and row["shinPeak"] < 23, row)
    ground = summary["grounded"]
    clearance = 25 if incline else 15
    require(ground["peakMm"] < 8 and ground["minSoleMm"] > -1 and ground["maxSoleMm"] < clearance, ground)


def benchmark(project, binary, reports):
    timings = {}
    for mode in ("graph", "match", "adjusted", "graphFK", "matchFK", "adjustedFK", "lockedFK"):
        keys = ["B"]
        if not mode.startswith("graph"):
            keys.append("M")
        if mode.startswith(("adjusted", "locked")):
            keys.append("A")
        if mode.startswith("locked"):
            keys.append("L")
        if mode.endswith("FK"):
            keys.append("K")
        steps = [dict(op="key", key=key, down=True) for key in keys]
        steps.append(dict(op="benchmark", frames=480, warmup=60, render=False))
        destination = reports / mode
        result = execute(project, "windows", binary, dict(steps=steps), destination, render=False, timeout=180)
        write_json(destination / "run.json", result)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        state = result["final"]["state"]
        require(len(state["actors"]) == 128 and (state["probe"] > 0) == mode.endswith("FK"), state)
        timings[mode] = result["benchmark"]
        print(mode, "128 actors p50/p95 (ms)", round(timings[mode]["p50Ms"], 3), round(timings[mode]["p95Ms"], 3))
    write_json(reports / "timing.json", timings)


def sweep(project, binary, reports):
    # Same controller path across animation cadences. Pool individual
    # support samples, not per-take quantiles or samples across frame rates.
    summary = {}
    for hz, keys in ((60, "V"), (30, "VT"), (20, "VY")):
        steps = [dict(op="key", key=key, down=True) for key in keys]
        for n in range(39):
            steps.extend((dict(op="advance", frames=480), dict(op="snapshot", name=f"take{n}")))
        output = reports / f"sweep-{hz}"
        result = execute(project, "windows", binary, dict(steps=steps), output, render=False, timeout=180)
        require(result["ok"] and len(result["snapshots"]) == 39, result.get("errors"))
        write_json(output / "run.json", result)
        modes = ("match", "adjusted", "locked") if hz == 60 else ("match", "adjusted")
        rows = summary[str(hz)] = {}
        for offset, route in enumerate(ROUTES[3:6]):
            records = [step["state"]["state"] for step in result["snapshots"][offset::3]]
            group = rows[route] = {}
            for i, state in enumerate(records):
                require(state["variant"] == 4 * i and state["route"] == route and state["stride"] == 60 // hz, route)
            for mode in modes:
                slips = sorted(x for record in records for x in record[mode]["samples"])
                maximum = max(records, key=lambda r: r[mode]["peak"])
                group[mode] = dict(
                    samples=len(slips),
                    p95=round(slips[math.ceil(len(slips) * 0.95) - 1], 3),
                    p99=round(slips[math.ceil(len(slips) * 0.99) - 1], 3),
                    peakMm=round(slips[-1], 3),
                    variant=maximum["variant"],
                    tick=maximum[mode]["tick"],
                    side=maximum[mode]["side"],
                )
            print(hz, route, "p99/peak (mm)", *(f"{r['p99']}/{r['peakMm']}" for r in group.values()))
            raw = group["match"]
            for mode in modes[1:]:
                pose = group[mode]
                require(pose["samples"] > 0.85 * raw["samples"], group)
                require(all(pose[k] < raw[k] for k in ("p95", "p99", "peakMm")), group)
        write_json(reports / "sweep.json", summary)


def run(work, reports, jobs, source, timing, slopes=False, variants=False):
    project, index = fixture(work / "project", source)
    check = validate(project)
    require(check["ok"], check["issues"][:6])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    rows = measure(project, binary, reports / "headless", False)
    rendered = measure(project, binary, reports / "render", True)
    require(rows == rendered, "displaying poses must not change any matching decisions or measurements")
    walking(project, binary, reports)
    walking(project, binary, reports, label="creep")
    walking(project, binary, reports, label="reverse")
    transfer(project, binary, reports)
    write_json(
        reports / "comparison.json",
        dict(model=index["sourceSha256"], samples=index["samples"], clips=index["clips"], routes=rows),
    )
    for route, row in rows.items():
        print(
            route,
            "mean slip (mm) graph",
            row["graph"]["slipMm"],
            "match",
            row["match"]["slipMm"],
            "adjusted",
            row["adjusted"]["slipMm"],
            "locked",
            row["locked"]["slipMm"],
            "queries",
            row["queries"],
            "switches",
            row["switches"],
            flush=True,
        )
    require({"Turn90_L", "Turn90_R"}.issubset(rows["turn"]["clips"]), rows["turn"])
    turn = rows["turn"]["match"]
    require(turn["turnFrames"] == 329 and turn["stalled"] <= 5 and turn["longestHold"] <= 2, turn)
    require(turn["turnError"] < 2 and rows["turn"]["locked"]["peakMm"] < 17, rows["turn"])
    spin = rows["spin"]
    repeats = [change for change in spin["changes"] if change["reason"] == "repeat"]
    require(7 <= len(repeats) <= 9 and all(30 < item["tick"] < 430 for item in repeats), spin)
    require(spin["match"]["turnFrames"] == 400 and spin["match"]["stalled"] < 5, spin)
    require(spin["match"]["turnError"] < 2 and spin["locked"]["peakMm"] < 17, spin)
    require(rows["brake"]["switches"] >= 6, rows["brake"])
    require(rows["walk"]["switches"] <= 3 and rows["jog"]["switches"] <= 4, rows)
    # The small fixture has no lateral or backward footage. Checking its
    # strafe against the rich library's targets would reward hovering feet.
    for scenario in ROUTES if source else ROUTES[:-1]:
        row = rows[scenario]
        raw, adjusted, locked = row["match"], row["adjusted"], row["locked"]
        for pose in (adjusted, locked):
            require(pose["velocityError"] == raw["velocityError"] and pose["turnError"] == raw["turnError"], pose)
            require(pose["near"] >= 0.85 * raw["near"] and pose["contacts"] >= 0.7 * raw["contacts"], pose)
            require(pose["p95"] < raw["p95"] and pose["peakMm"] < raw["peakMm"], pose)
            require(pose["shinPeak"] <= raw["shinPeak"] + 2, pose)
        require(0 < locked["lowMm"] < 20, locked)
        if scenario in ("brake", "redirect"):
            require(locked["p95"] < 2 and locked["peakMm"] < 16 and adjusted["peakMm"] < 35, row)
    if source:
        walking(project, binary, reports, label="native")
        for scenario in ROUTES:
            pair = rows[scenario]
            require(pair["match"]["slipMm"] < pair["graph"]["slipMm"], pair)
        require(rows["starts"]["match"]["shinPeak"] < rows["starts"]["graph"]["shinPeak"], rows["starts"])
    if slopes:
        for label, key in (("up", "U"), ("down", "D")):
            walking(project, binary, reports / label, key)
            walking(project, binary, reports / label, key, "creep")
            walking(project, binary, reports / label, key, "reverse")
            tilted = measure(project, binary, reports / label, True, key)
            write_json(reports / label / "comparison.json", tilted)
            for route in ("walk", "jog", "brake", "turn", "redirect"):
                raw, fitted = tilted[route]["adjusted"], tilted[route]["locked"]
                print(label, route, "low (mm)", raw["lowMm"], fitted["lowMm"], "p95", raw["p95"], fitted["p95"])
                require(fitted["p95"] < raw["p95"] and 0 < fitted["lowMm"] < 20, fitted)
                require(fitted["contacts"] > 0.7 * rows[route]["locked"]["contacts"], fitted)
    if variants:
        sweep(project, binary, reports)
    if timing:
        benchmark(project, binary, reports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--benchmark", action="store_true", help="Measure synchronized Lua updates for 128 actors")
    parser.add_argument("--slopes", action="store_true", help="Repeat on +/-24% ramps with foot tilt and ground locks")
    parser.add_argument("--sweep", action="store_true", help="Sweep 13 stop phases and turn rates at 60/30/20 Hz")
    parser.add_argument("--source", type=Path, help="Optional original Quaternius UAL1_RM.glb for 13 clips")
    args = parser.parse_args()
    run(
        args.work.resolve(),
        args.reports.resolve(),
        args.jobs,
        args.source.resolve() if args.source else None,
        args.benchmark,
        args.slopes,
        args.sweep,
    )
