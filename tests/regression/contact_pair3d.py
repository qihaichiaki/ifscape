"""Measure actual hands, soles and prop poses across a native, synchronized handoff."""

import argparse
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.cli.test_actor import MODEL, split_pivots, variant
from tests.support.cli import cli
from tests.support.host import require
from toolchain.paths import ROOT
from toolchain.projects.project import write_json

SOURCE = ROOT / "templates/locomotion"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def setup(project):
    for sub in ("assets/models", "assets/scripts", "tests", "scenes"):
        (project / sub).mkdir(parents=True, exist_ok=True)
    for asset in ("assets/models/actor.glb", "assets/scripts/handoff.lua"):
        shutil.copy2(SOURCE / asset, project / asset)
    shutil.copy2(ROOT / "tests/fixtures/motion/handoff.lua", project / "assets/scripts/probe.lua")
    write_json(
        project / "assets/give.motion.json",
        {"loop": False, "clips": [{"clip": "Counter_Give"}], "events": [{"name": "pass", "phase": 69 / 131}]},
    )


def stage(height, scale, gap, dx, slope):
    env = read(SOURCE / "scenes/main.json")["environment"]
    env.update(shadowSize=6, shadowCascades=1)
    camera = dict(eye=[3.3, 1.62, 0.47], target=[-0.12, 1.05, 0.70], fov=43)
    entities = []
    for role, x, y, z, size, yaw, color in (
        ("seller", 0, 0, 0, 1, 0, "#ef974f"),
        ("buyer", dx, height, gap, scale, 180, "#69b6db"),
    ):
        actor = read(SOURCE / "assets/actor.prefab.json")
        actor["properties"]["locomotion"] = {"feet": actor["properties"]["locomotion"]["feet"]}
        actor["mesh"]["materials"]["M_Main"]["color"] = color
        actor["mesh"].pop("nearFade", None)
        actor.update(id=role, position=[x, y, z], scale=[size] * 3, rotation=[0, yaw, 0])
        entities.append(actor)
        # Rotate about the top-face point under the actor, not the center of the box.
        angle = slope if role == "buyer" else 0
        a = math.radians(angle)
        floor = [0.275 * math.sin(a), y - 0.275 * math.cos(a) - x * math.tan(a), z]
        extent = [8, 0.55, gap]
        entities.append(
            dict(
                id=role + "Floor",
                position=floor,
                scale=extent,
                rotation=[0, 0, angle],
                mesh=dict(model="@cube", color="#a4aca9"),
                body3d=dict(size=extent),
            )
        )
    entities.append(
        dict(
            id="cargo",
            parent="seller",
            parentNode="hand_r",
            position=[-0.078, 0.116, 0],
            scale=[0.125] * 3,
            mesh=dict(model="@sphere", color="#f6cc46", roughness=0.35, metallic=0.27),
        )
    )
    return dict(name="paired", environment=env, camera3d=camera, entities=entities)


def delta(a, b):
    return [x - y for x, y in zip(a, b)]


def measure(final, expected, rate, offset):
    s = final["state"]
    require(
        s["done"] and s["crossings"] == 1 and s["transfers"] == int(expected),
        {k: v for k, v in s.items() if k != "rows"},
    )
    parcel = final["entities"]["cargo"]
    require(parcel["parent"] == ("buyer" if expected else "seller"), parcel)
    require(parcel["parentNode"] == ("hand_l" if expected else "hand_r"), parcel)
    rows = s["rows"]
    crossing = next(row for row in rows if row["time"] >= 0)
    require(0 <= crossing["time"] < rate / 60, crossing)
    # Preflight precedes the per-foot terrain correction.
    plan = s["approach"]
    require(not plan["limited"] and abs(plan["initialGap"] - crossing["miss"]) < 0.01, (plan, crossing))
    if expected:
        require(s["transfer"] == crossing["time"] and max(s["jump"], s["turn"]) < 1e-5, crossing)
        require(not crossing["limited"] and crossing["gap"] < 2e-5, crossing)
    if rate == 1:
        require(abs(s["give"] - 2.3) < 1e-5 and abs(s["take"] - 22 / 30) < 1e-5, crossing)
    require(max(abs(r["attach"] - offset) for r in rows) < 2e-5, crossing)
    hands = [r for r in rows if r["weight"] == 1]
    require(len(hands) >= 2 and max(abs(r["miss"] - r["gap"]) for r in hands) < 2e-5, hands)
    # World transform must stay continuous even for a rotationally symmetric prop.
    for axis in ("edge", "up"):
        basis = [delta(r[axis], r["item"]) for r in hands]
        require(max(math.dist(v, basis[0]) for v in basis) < 2e-5, basis)
    slide = 0
    for foot in zip(*(r["feet"] for r in hands)):
        slide = max(slide, max(math.dist(f[:2], foot[0][:2]) for f in foot))
        require(all(-0.004 < f[2] < 0.016 for f in foot), foot)
    require(slide < 0.001, slide)
    # A zero transform jump alone would miss a sudden change in velocity.
    bump = max(
        math.dist(delta(c["item"], b["item"]), delta(b["item"], a["item"]))
        for a, b, c in zip(rows, rows[1:], rows[2:])
        if abs(c["time"]) <= 0.04
    )
    return dict(
        before=crossing["raw"],
        after=crossing["gap"],
        residual=crossing["miss"],
        slide=slide,
        secondDifference=bump,
        transfer=s.get("transfer"),
    )


def play(project, folder, jobs, scene, script, config, frames, key, captures):
    write_json(project / "scenes/main.json", scene)
    write_json(
        project / "game.json",
        dict(
            id="paired",
            title="Pair",
            width=960,
            height=540,
            seed=807,
            scene="scenes/main.json",
            script=f"assets/scripts/{script}.lua",
            config=config,
        ),
    )
    replay = project / "tests/transfer.json"
    write_json(replay, {"steps": [{"op": "advance", "frames": frames}]})
    report = folder / "report.json"
    shots = ["--render", "--capture-at", captures] if captures else []
    cli(
        "inspect",
        project,
        "--platform",
        "windows",
        "-j",
        jobs,
        "--script",
        replay,
        "--out",
        folder,
        "--report",
        report,
        "--select",
        "/state/" + key,
        *shots,
    )
    return read(report)["final"]


def approaches(project, reports, jobs, render):
    shutil.copy2(SOURCE / "assets/gait.motion.json", project / "assets/gait.motion.json")
    shutil.copy2(ROOT / "tests/fixtures/motion/approach.lua", project / "assets/scripts/approach.lua")
    write_json(
        project / "assets/take.motion.json",
        dict(loop=False, clips=[dict(clip="Interact")], events=[dict(phase=22 / 60, name="pass")]),
    )
    actor = read(SOURCE / "assets/actor.prefab.json")
    actor.pop("properties")
    actor["mesh"].pop("nearFade", None)
    actor.update(id="buyer", position=[-1, 0, -1.9], rotation=[0, 52, 0])
    env = read(SOURCE / "scenes/main.json")["environment"]
    env.update(shadowSize=6, shadowCascades=1)
    camera = dict(eye=[2.8, 1.45, -2.25], target=[-0.42, 1.0, -0.65], fov=43)

    def box(name, position, size):
        return dict(
            id=name, position=position, scale=size, mesh=dict(model="@cube", color="#637388"), body3d=dict(size=size)
        )

    results = {}
    for name in ("natural", "nearest", "auto", "high", "blocked"):
        options = dict(choice="nearest" if name == "nearest" else "position")
        if name != "auto":
            options["yaw"] = 0
        y = 3 if name == "high" else 1.31
        entities = [
            actor,
            box("floor", [0, -0.25, -1], [8, 0.5, 5]),
            box("device", [0, 0.8, 0.15], [0.36, 1.6, 0.24]),
            dict(id="button", position=[0, y, 0], scale=[0.125] * 3, mesh=dict(model="@sphere", color="#f6cc46")),
        ]
        if name == "blocked":
            entities.append(box("barrier", [0, 0.6, -0.89], [3.5, 1.2, 0.1]))
        scene = dict(name="button", environment=env, camera3d=camera, entities=entities)
        captures = "112,113,118" if render and name in ("natural", "nearest", "auto") else None
        s = play(project, reports / name, jobs, scene, "approach", options, 285, "presses", captures)["state"]
        results[name] = s
        if name == "high":
            require(s["plan"]["limited"] and s["plan"]["shortfall"] > 0.8 and not s["travel"] and not s["presses"], s)
        elif name == "blocked":
            require(not s["plan"]["limited"] and s["wall"] == "barrier" and not s["presses"], s)
        else:
            predicted = s["plan"]["nearestCorrection" if name == "nearest" else "correction"]
            require(s["done"] and s["presses"] == 1 and s["gap"] < 0.002 and s["after"] < 0.0001, s)
            require(abs(s["before"] - predicted) < 0.003 and s["extension"] < 0.99, s)
    natural, near, auto = results["natural"], results["nearest"], results["auto"]
    require(near["travel"] < auto["travel"] < natural["travel"], results)
    require(max(auto["before"], natural["before"]) < 0.01 and near["before"] > 0.25, results)
    write_json(reports / "approaches.json", results)
    print(
        "Checked button approach using natural, shortest and automatic facing, plus a high target and a blocking wall"
    )


def run(work, reports, jobs, render):
    work.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        project = Path(tmp)
        setup(project)

        def route(
            name,
            *,
            height=0,
            scale=1,
            gap=1.34,
            dx=-0.16,
            slope=0,
            rate=1,
            softness=0.048,
            allow=True,
            reachable=True,
            remap=False,
            offset=0,
            helpers=False,
        ):
            scene = stage(height, scale, gap, dx, slope)
            if helpers:
                receiver = next(e for e in scene["entities"] if e["id"] == "buyer")
                receiver["mesh"]["model"] = "assets/models/receiver.glb"
                variant(MODEL, project / receiver["mesh"]["model"], split_pivots)
            scene["entities"][-1]["position"][0] += offset
            options = dict(rate=rate, allow=allow, slope=slope, softness=softness)
            profile = dict(loop=False, clips=[dict(clip="Interact")], events=[dict(phase=22 / 60, name="pass")])
            if remap:
                profile["sync"] = [0, 0.44]
                profile["events"][0]["phase"] = 0.44
                profile["clips"][0]["sync"] = [0, 22 / 60]
            write_json(project / "assets/take.motion.json", profile)
            shots = "116,130,138,146,168" if render and name in ("flat", "up") else None
            if render and helpers:
                shots = "138"
            final = play(
                project, reports / name, jobs, scene, "probe", options, math.ceil(270 / rate), "transfers", shots
            )
            r = measure(final, reachable and allow and not offset, rate, offset)
            require(r["before"] > 0.07 and (reachable or r["after"] > 0.05), (name, r))
            results[name] = r

        route("flat")
        route("remapped", remap=True)
        route("up", height=0.18, scale=0.91, slope=9)
        route("helpers", height=0.18, scale=0.91, slope=9, helpers=True)
        for key in ("before", "after", "residual", "slide", "secondDifference"):
            require(abs(results["up"][key] - results["helpers"][key]) < 0.00002, results)
        route("tangent", height=0.18, scale=0.91, slope=9, softness=0)
        route("down", height=-0.20, scale=1.11, slope=-13)
        route("short", height=-0.06, scale=0.90, gap=1.21, dx=-0.26, slope=11)
        route("far", height=0.16, gap=2.1, reachable=False)
        route("denied", allow=False)
        route("misplaced", offset=0.025)
        route("20hz", rate=3)
        route("24hz", rate=2.5)
        approaches(project, reports, jobs, render)
    require(results["up"]["secondDifference"] < 0.25 * results["tangent"]["secondDifference"], results)
    write_json(reports / "handoffs.json", results)
    print(
        f"Verified {len(results)} synchronized handoffs and refusals. Near-tangent change",
        results["tangent"]["secondDifference"],
        "->",
        results["up"]["secondDifference"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs, args.render)
