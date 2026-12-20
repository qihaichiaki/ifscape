"""Stress compiled source hierarchies and instance-local changes in both real players."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.cli.test_prefabs import pier
from tests.support.host import require
from toolchain.projects.project import build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute


SCRIPT = """
return {
    start=function(c)
        assert(c.entity('west/lamp/cap') and not c.entity('east/lamp/cap'))
        local p=c.worldPoint('west/lamp/cap',{0,0,0})
        assert(p[1]==-2 and p[2]==2.5 and c.light3D('east/lamp').intensity==8)
        c.create('arc','wharf',{position={0,0,0},children={lamp={light={intensity=16}}}})
        assert(c.light3D('arc/lamp').intensity==16 and c.light3D('west/lamp').intensity==8)
        c.state.photo=c.worldPoint('arc/lamp/cap',{0,0,0})
        c.state.count=0
    end,
    update=function(c)
        local id='s'..(c.frame%3)
        c.destroy(id)
        c.create(id,'wharf',{position={c.frame,0,0}})
        local p=c.worldPoint(id..'/lamp/cap',{0,0,0})
        assert(p[1]==c.frame and p[2]==2.5)
        c.state.count=c.state.count+1
        if c.frame==4 then
            c.destroy('west')
            assert(not c.entity('marker') and not c.entity('west/lamp/cap'))
        end
    end
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = pier(work / "ferry")
    (project.path / project.game["script"]).write_text(SCRIPT, encoding="utf8")
    check = validate(project)
    require(check["ok"], check["issues"])
    replay = {
        "steps": [
            {"op": "advance", "frames": 2},
            {"op": "capture", "name": "pier"},
            {"op": "advance", "frames": 64},
            {"op": "capture", "name": "modified"},
        ]
    }
    results = []
    for platform in ("windows", "web"):
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=args.jobs)
        record = execute(project, platform, binary, replay, reports / platform, render=True, timeout=90)
        write_json(reports / platform / "instances.json", record)
        require(record["ok"] and not any(record["released"].values()), record.get("errors"))
        state = record["final"]["state"]
        require(state["count"] == 66 and state["photo"] == [0, 2.5, 0], state)
        results.append(state)
        print(platform, state, flush=True)
    require(results[0] == results[1], results)


if __name__ == "__main__":
    main()
