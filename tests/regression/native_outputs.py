"""File preflight for directly invoked players, including aliases on Windows."""
from pathlib import Path
import os
import subprocess

from tests.support.host import require
from toolchain.projects.project import write_json, read_object


def replay_outputs(exe: Path, root: Path):
    result = {}
    for case in ("source", "linkedSource", "reportImage", "linkedImages", "linkedImageSource",
                 "directory", "distinct"):
        folder = root / case
        folder.mkdir(parents=True)
        script, report, images = folder / "play.json", folder / "report.json", folder
        first, last = folder / "menu.png", folder / "end.png"
        write_json(script, {"steps": [{"op": "capture", "name": "menu"},
                                      {"op": "tap", "key": "ENTER"}, {"op": "advance", "frames": 30},
                                      {"op": "capture", "name": "end"}]})
        if case == "source":
            report = script
        elif case == "linkedSource":
            os.link(script, report)
        elif case == "reportImage":
            report = folder / "MENU.PNG"
        elif case == "linkedImages":
            first.write_bytes(b"keep")
            os.link(first, last)
        elif case == "linkedImageSource":
            os.link(script, first)
        elif case == "directory":
            images = report / "screens"

        def contents():
            return {p.name: p.read_bytes() for p in folder.iterdir()}

        before = contents()
        process = subprocess.run([exe, "--script", script, "--out", images, "--report", report],
                                 cwd=folder, capture_output=True, timeout=45)
        details = result[case] = {"exitCode": process.returncode, "scriptPreserved": script.read_bytes() == before[script.name]}
        require(details["scriptPreserved"], "Replaced input script")
        if case == "distinct":
            data = read_object(report)
            require(not process.returncode and data["ok"], "Distinct paths rejected")
            require([i["frame"] for i in data["captures"]] == [0, 32], "Wrong frames")
            require(first.read_bytes() != last.read_bytes(), "Lost one of the captures")
            details["frames"] = [i["frame"] for i in data["captures"]]
        else:
            require(process.returncode == 2 and b"overlap" in process.stderr, (case, process.stderr[:500]))
            details["unchanged"] = contents() == before
            require(details["unchanged"], "Partial write on conflict")
    return result
