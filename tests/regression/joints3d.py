"""Native drive, ownership and replay across duplicated and recycled joint assemblies."""

import argparse
from pathlib import Path
import sys
import math

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

SCRIPT = """
return {
    update=function(c)
        local f=c.frame
        if f==1 then
            c.joint3D("east/pivot",{motor={speed=-60}})
        elseif f==31 then
            c.impulse3D("west/arm",{0,500,0})
            c.stream3D({{2,0,0}})
            assert(c.joint3D("west/pivot")==nil)
            assert(c.joint3D("east/pivot").active)
        elseif f==41 then
            c.joint3D("east/pivot",{motor={speed=0}})
        elseif f==61 then
            c.stream3D()
            assert(not c.joint3D("west/pivot").active)
        elseif f==91 then
            c.joint3D("west/pivot",{motor=false,limits=false})
            c.angularImpulse3D("west/arm",{0,0,-.06})
        elseif f==111 then
            c.joint3D("east/pivot",false)
            c.impulse3D("east/arm",{0,1,0})
        end
    end,
    afterPhysics=function(c)
        for _,name in ipairs(c.cells3D().active) do
            local j=c.joint3D(name.."/pivot")
            if j then
                assert(j.active and not j.broken and j.b==name.."/arm")
                local p=c.worldPoint(j.b,{-.5,0,0})
                local e=((p[1]-j.anchor[1])^2+(p[2]-j.anchor[2])^2+(p[3]-j.anchor[3])^2)^.5
                c.state.error=math.max(c.state.error or 0,e)
            end
        end
    end
}
"""


def fixture(root):
    lua = root / "assets/scripts/main.lua"
    lua.parent.mkdir(parents=True, exist_ok=True)
    lua.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="assembly",
            title="Joint assemblies",
            width=896,
            height=480,
            script="assets/scripts/main.lua",
            scene="scenes/main.json",
        ),
    )

    def block(key, p, size, color, **kw):
        return dict(
            id=key, position=p, scale=size, mesh=dict(model="@cube", color=color, roughness=0.32, metallic=0.48), **kw
        )

    cells = [
        dict(id=key, origin=[x, 0, 0], scene="scenes/lift.json", size=[2, 2, 2])
        for key, x in (("west", -2), ("east", 2))
    ]
    write_json(
        root / "scenes/main.json",
        dict(
            name="Assembly",
            solver3d=dict(velocityIterations=18, positionIterations=3),
            camera3d=dict(eye=[1.6, 3.1, 8], target=[0.35, 1.1, 0], fov=31),
            environment=dict(
                ambient="#b9c9ea", ground="#8796a5", direction=[-0.28, 1, 0.6], horizon="#ffdcb3", shadowSize=11
            ),
            partition=dict(follow="observer", loadDistance=1.2, keepDistance=1.8, cells=cells),
            entities=[dict(id="observer"), block("deck", [0, -0.12, 0], [18, 0.24, 16], "#354256")],
        ),
    )
    anchor = [-0.6, 1.4, 0]
    arm = [1.8, 0.19, 0.42]
    parts = [
        block("base", [0, 0.075, 0], [3, 0.15, 1.3], "#587589"),
        block("post", [-0.6, 0.8, -0.28], [0.37, 1.4, 0.32], "#597e8a", body3d=dict(size=[0.37, 1.4, 0.32])),
        block(
            "arm",
            [0.3, 1.4, 0],
            arm,
            "#e28e49",
            body3d=dict(type="dynamic", gravity=False, lockRotation=False, size=arm, density=4),
        ),
        dict(
            id="pin",
            position=[-0.6, 1.4, 0.15],
            scale=[0.36] * 3,
            mesh=dict(model="@sphere", color="#fce0a2", metallic=0.8),
        ),
        block("tip", [0.405, 0, 0], [0.13, 1.55, 1.16], "#122537", parent="arm"),
    ]
    write_json(
        root / "scenes/lift.json",
        dict(
            name="Lever",
            entities=parts,
            joints3d=[
                dict(
                    id="pivot",
                    type="hinge",
                    a="post",
                    b="arm",
                    anchor=anchor,
                    axis=[0, 0, 1],
                    limits=[-55, 55],
                    motor=dict(speed=60, maxForce=120),
                )
            ],
        ),
    )
    return Project.load(str(root))


def run(work, reports, jobs):
    project = fixture(work / "game")
    check = validate(project)
    require(check["ok"], check["issues"][:5])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    steps = []
    last = 0
    for tick in (1, 30, 31, 45, 60, 61, 90, 110, 130):
        steps.append(dict(op="advance", frames=tick - last))
        last = tick
        steps.append(dict(op="snapshot", name=str(tick)))
        if tick in (30, 45, 90, 130):
            steps.append(dict(op="capture", gameOnly=True, name=f"t{tick}"))

    def run_once(name):
        report = execute(project, "windows", binary, dict(steps=steps), reports / name, render=True, timeout=90)
        write_json(reports / name / "play.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        states = {}
        for snap in report["snapshots"]:
            state = snap["state"]
            tick = state["frame"]
            joints = state["joints3d"]
            expected = {}
            if tick <= 30:
                expected["west/pivot"] = tick
            elif tick >= 61:
                expected["west/pivot"] = tick - 60 if tick <= 90 else None
            if tick < 111:
                expected["east/pivot"] = -min(tick, 40)
            require(joints.keys() == expected.keys(), (tick, joints))
            require(state["state"]["error"] < 0.001, (tick, state["state"]))
            for key, degrees in expected.items():
                j = joints[key]
                require(math.dist(j["worldAnchor"], j["worldAnchorB"]) < 0.001 and j["worldAxis"] == [0, 0, 1], j)
                require(degrees is None or math.isclose(j["angle"], degrees, abs_tol=0.02), (tick, key, degrees, j))
            if tick >= 110:
                require("motor" not in joints["west/pivot"] and "limits" not in joints["west/pivot"], joints)
            states[tick] = (joints, state["entities"])
        print("Peak hinge drift (m)", report["final"]["state"]["error"], flush=True)
        return states

    require(run_once("first") == run_once("second"), "changed world under identical input")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
