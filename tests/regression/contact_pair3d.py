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
        ):
            scene = stage(height, scale, gap, dx, slope)
            scene["entities"][-1]["position"][0] += offset
            write_json(project / "scenes/main.json", scene)
            options = dict(rate=rate, allow=allow, slope=slope, softness=softness)
            write_json(
                project / "game.json",
                dict(
                    id="paired",
                    title="Pair",
                    width=960,
                    height=540,
                    seed=807,
                    scene="scenes/main.json",
                    script="assets/scripts/probe.lua",
                    config=options,
                ),
            )
            profile = dict(loop=False, clips=[dict(clip="Interact")], events=[dict(phase=22 / 60, name="pass")])
            if remap:
                profile["sync"] = [0, 0.44]
                profile["events"][0]["phase"] = 0.44
                profile["clips"][0]["sync"] = [0, 22 / 60]
            write_json(project / "assets/take.motion.json", profile)
            replay = project / "tests/transfer.json"
            write_json(replay, {"steps": [{"op": "advance", "frames": math.ceil(270 / rate)}]})
            folder = reports / name
            report = folder / "report.json"
            shots = ["--render", "--capture-at", "116,130,138,146,168"] if render and name in ("flat", "up") else []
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
                "/state/transfers",
                *shots,
            )
            r = measure(read(report)["final"], reachable and allow and not offset, rate, offset)
            require(r["before"] > 0.07 and (reachable or r["after"] > 0.05), (name, r))
            results[name] = r

        route("flat")
        route("remapped", remap=True)
        route("up", height=0.18, scale=0.91, slope=9)
        route("tangent", height=0.18, scale=0.91, slope=9, softness=0)
        route("down", height=-0.20, scale=1.11, slope=-13)
        route("short", height=-0.06, scale=0.90, gap=1.21, dx=-0.26, slope=11)
        route("far", height=0.16, gap=2.1, reachable=False)
        route("denied", allow=False)
        route("misplaced", offset=0.025)
        route("20hz", rate=3)
        route("24hz", rate=2.5)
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
