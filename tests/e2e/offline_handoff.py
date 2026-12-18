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
from tests.integration.playtest import CASES, client, editor, probe
from toolchain.projects.project import Project, write_json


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
    results = {}
    for name, game in CASES.items():
        project = Project.load(str(ROOT / "examples" / name))
        for origin, target in (("windows", "web"), ("web", "windows")):
            key = name + "-dev-" + origin
            folder = temp / "handoff" / key
            folder.mkdir(parents=True)
            archive = extract(dist, key, folder / "player")
            with client(folder / "player", origin, project, folder) as d:
                state = probe(d, game["steps"], game["key"])
                packet, data = editor(d, game, folder, state)
            store = folder / "reviewer"
            cli("feedback", "import", packet, "--store", store)
            item = cli("feedback", "show", data["id"], "--select", "/note", "--select", "/selection/id",
                       "--store", store)
            require(item["selected"] == {"/note": game["note"], "/selection/id": game["entity"]}, key)
            checked = cli("feedback", "replay", data["id"], "--project", name, "-p", target, "--no-build",
                          "--store", store)
            require(checked["reproduced"] and checked["originalVerified"] and checked["comparison"]["ok"]
                    and checked["frame"] == checked["ticks"] == game["steps"], key)
            results[key] = {"sha256": archive["sha256"], "engineSha256": data["versions"]["engineSha256"],
                            "target": target, "frame": checked["frame"], "comparison": checked["comparison"]}
            print("Clean-source feedback replay:", key, "->", target, flush=True)
    write_json(temp / "handoff.json", results)


if __name__ == "__main__":
    main()
