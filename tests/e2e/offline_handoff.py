"""Cross-host feedback check, run by tests/e2e/offline.py in the isolated Source tree."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require
from tests.support.package_support import extract
from tests.support.feedback_player import client, editor, probe
from toolchain.projects.project import Project, write_json


# Verify distinct kinds of selection. The 2D gate carries script state and no texture.
# The C++ lamp has a built-in model and its state is represented by a bit in the whole scene.
CASES = {
    "tests/fixtures/motion": {
        "key": "RIGHT",
        "steps": 62,
        "entity": "wind1",
        "point": [344, 360],
        "state": {"gold": 1},
        "binding": ({"uses": 1, "inside": False}, []),
        "note": "第一道门的提示音很清楚。\n请保留加速。",
    },
    "templates/3d": {
        "key": "2",
        "steps": 24,
        "entity": "lamp2",
        "point": [640, 333],
        "state": {"lit": 2, "solved": False},
        "binding": (None, ["@sphere"]),
        "note": "中间的灯已经点亮。\n请核对两侧的明暗。",
    },
}


def cli(*args):
    process = subprocess.run([sys.executable, "-S", "ifscape.py", "--json", *map(str, args)],
                             cwd=ROOT, capture_output=True, timeout=180, encoding="utf-8")
    require(process.returncode == 0, process.stderr[-3000:] + process.stdout[-3000:])
    data = json.loads(process.stdout)
    require(data["ok"], data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--dist", type=Path, required=True)
    args = parser.parse_args()
    temp, dist = args.work.resolve(), args.dist.resolve()
    require(not (ROOT / ".git").exists(), "Use the newly restored Source checkout")
    exercise(temp, dist)


def exercise(temp, dist):
    results = {}
    for path, game in CASES.items():
        project = Project.load(str(ROOT / path))
        for origin, target in (("windows", "web"), ("web", "windows")):
            key = project.id + "-dev-" + origin
            folder = temp / "handoff" / key
            folder.mkdir(parents=True)
            archive = extract(dist, key, folder / "player")
            with client(folder / "player", origin, project, folder) as d:
                state = probe(d, game["steps"], game["key"])
                require(all(state["state"][k] == v for k, v in game["state"].items()), "Input did not change play")
                packet, data = editor(d, game, folder, state)
            store = folder / "reviewer"
            cli("feedback", "import", packet, "--store", store)
            item = cli("feedback", "show", data["id"], "--select", "/note", "--select", "/selection/id",
                       "--store", store)
            require(item["selected"] == {"/note": game["note"], "/selection/id": game["entity"]}, key)
            checked = cli(
                "feedback",
                "replay",
                data["id"],
                "--project",
                project.path,
                "-p",
                target,
                "--no-build",
                "--store",
                store,
            )
            require(checked["reproduced"] and checked["originalVerified"] and checked["comparison"]["ok"]
                    and checked["frame"] == checked["ticks"] == game["steps"], key)
            results[key] = {
                "selected": game["entity"],
                "marks": len(data["marks"]),
                "sha256": archive["sha256"],
                "engineSha256": data["versions"]["engineSha256"],
                "target": target,
                "frame": checked["frame"],
                "comparison": checked["comparison"],
            }
            print("Clean-source feedback replay:", key, "->", target, flush=True)
    write_json(temp / "handoff.json", results)


if __name__ == "__main__":
    main()
