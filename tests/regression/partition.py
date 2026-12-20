"""Exercise streaming, hysteresis, explicit sources, script signals and physics across platforms."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute


SCRIPT = """
local function probe(c,x,id)
    local h=c.raycast({x,5,0},{0,-1,0},12)
    assert((h and h.id or false)==id,"stale collider at "..x.." frame "..c.frame)
end
return {
    start=function(c)
        local st=c.cells3D()
        assert(st.frame==0 and st.active[1]=="wharf.0" and st.entered[1]=="wharf.0")
        c.set("wharf.0/arch",{properties={touched=true}})
        c.state.anchor=42
    end,
    update=function(c)
        local f=c.frame
        local x=({8,10,12,16,24,24,24,24,24,24,0,0})[f]
        if not x then return end
        c.set("train",{position={x,0,0}})
        c.camera3D({eye={x,3,6},target={x,0.45,0}})
        if f==6 then
            c.stream3D({{0,0,0},{24,0,0}},{"wharf.2"})
            probe(c,48,"wharf.2/arch")
        elseif f==8 then
            c.stream3D({{72,0,0}})
            probe(c,0,false)
            probe(c,72,"wharf.3/arch")
        elseif f==9 then
            c.stream3D()
            probe(c,72,false)
        elseif f==12 then
            c.stream3D({{24*4095,0,0}})
            probe(c,24*4095,"wharf.4095/arch")
            c.stream3D()
        end
    end,
    afterPhysics=function(c)
        local f=c.frame
        local st=c.cells3D()
        assert(st.frame==f and c.state.anchor==42)
        if f<3 then assert(c.entity("wharf.0/arch").properties.touched) end
        if f==3 then assert(not c.entity("wharf.0/arch")) end
        if f==11 then assert(not c.entity("wharf.0/arch").properties.touched) end
        local used={}
        for _,name in ipairs(st.active) do
            local n=st.instances[name].origin[1]/24
            used[n]=name.."/arch"
            local p=c.worldPoint(name.."/arch/lantern",{0,0,0})
            assert(p[1]==n*24 and p[2]==1.5 and p[3]==0)
        end
        for i=0,3 do probe(c,i*24,used[i] or false) end
    end
}
"""


def fixture(root, count=4096):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="shipping",
            title="Cell streaming",
            width=448,
            height=288,
            script="assets/scripts/main.lua",
            scene="scenes/main.json",
        ),
    )
    template = dict(
        position=[0, 0.5, 0],
        mesh=dict(model="@cube", color="#ca884f"),
        body3d=dict(type="static", shape="box", size=[1, 1, 1]),
        properties=dict(touched=False),
        children=dict(
            lantern=dict(
                position=[0, 1, 0], scale=[0.4, 0.4, 0.4], mesh=dict(model="@cube", unlit=True, color="#23ecd0")
            )
        ),
    )
    write_json(root / "assets/arch.prefab.json", template)
    for sub in ("arch", "gate"):
        write_json(
            root / f"scenes/{sub}.json",
            dict(
                name=sub,
                prefabs=dict(bridge=dict(source="assets/arch.prefab.json")),
                entities=[
                    dict(id="arch", prefab="bridge"),
                    dict(id="label", parent="arch/lantern", position=[0.1, 0, 0]),
                    dict(id="zone", acousticZone=dict(size=[2, 3, 4], fade=0.5)),
                ],
            ),
        )
    camera = dict(eye=[0, 3, 6], target=[0, 0.45, 0], near=0.1, far=80)
    cells = [
        dict(
            id=f"wharf.{i}",
            scene="scenes/gate.json" if i % 2 else "scenes/arch.json",
            origin=[24 * i, 0, 0],
            size=[10, 2, 10],
        )
        for i in range(count)
    ]
    partition = dict(follow="anchor", loadDistance=3, keepDistance=6, prepareDistance=14, cells=cells)
    write_json(
        root / "scenes/main.json",
        dict(
            name="channels",
            camera3d=camera,
            environment=dict(shadows=False, bloom=0, ambientOcclusion=0),
            partition=partition,
            entities=[dict(id="train"), dict(id="anchor", parent="train")],
        ),
    )
    return Project.load(str(root))


def run(work, reports, jobs, platforms):
    project = fixture(work / "game")
    check = validate(project)
    require(check["ok"], check["issues"][:4])
    require(check["partitions"][0]["cells"] == 4096 and check["partitions"][0]["sources"] == 2, check)
    steps = []
    for f in range(13):
        if f:
            steps.append(dict(op="advance", frames=1))
        if f in (0, 3, 5, 11):
            steps.append(dict(op="capture", name=f"f{f}", gameOnly=True))
        steps.append(dict(op="snapshot", name=str(f)))
    expected = [[0], [0], [0], [], [1], [1], [0, 1, 2], [0, 1, 2], [3], [1], [1], [0], [0]]
    for platform in platforms:
        target = reports / platform
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=jobs)
        report = execute(project, platform, binary, dict(steps=steps), target, render=True, timeout=120)
        write_json(target / "stream.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        old = set()
        most = 0
        for f, shot in enumerate(report["snapshots"]):
            s = shot["state"]
            part = s["partition"]
            stats = s["resources"]["partition"]
            most = max(most, stats["checked"])
            require(stats["threaded"] == (platform == "windows") and stats["errors"] == 0, stats)
            names = {f"wharf.{i}" for i in expected[f]}
            require(part["frame"] == f and part["active"] == sorted(names), part)
            require(part["entered"] == sorted(names - old) and part["left"] == sorted(old - names), part)
            require(
                s["performance"]["bodies"] == len(names) and len(s["entities"]) == len(names) * 4 + 2, s["performance"]
            )
            for key in names:
                node = s["entities"][key + "/arch/lantern"]
                require(
                    node["cell"] == dict(id=key, entity="arch/lantern", scene=part["instances"][key]["scene"]), node
                )
            old = names
        require(most <= 40, most)
        images = [shot["sha256"] for shot in report["captures"]]
        require(images[0] == images[-1] and images[0] != images[1], "return did not restore geometry")
        print(platform, "checked at most", most, "of 4096 cells", report["final"]["resources"]["partition"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--platform", choices=("windows", "web"))
    args = p.parse_args()
    run(
        args.work.resolve(), args.reports.resolve(), args.jobs, [args.platform] if args.platform else ("windows", "web")
    )
