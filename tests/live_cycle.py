"""Repeat startup, recording, two-process live control and normal player exit on Windows."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import host
from host import ROOT, require
from package_support import VERSION, GAMES, now
from tools.cli.live import alive
from tools.cli.project import read_object, scratch_dir, write_json


def request(name, build, *options):
    call = [sys.executable, str(ROOT / "ifscape.py"), "live", name, "--json", "--build-dir", str(build),
            "--select", "/frame", "--select", "/state/phase", *map(str, options)]
    result = subprocess.run(call, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
    require(result.returncode == 0, result.stdout + result.stderr)
    value = json.loads(result.stdout)
    require(value["ok"], value)
    return value


def exercise(name, folder, temp, repeats):
    results = []
    for i in range(repeats):
        path = temp / f"{name}-{i}.json"
        opening = request(name, folder, "--start", "--hidden", "--paused", "--record", path, "--no-build")
        require(opening["selected"] == {"/frame": 0, "/state/phase": "menu"}, opening)
        steps = i + 2
        response = request(name, folder, "--op", '{"op":"tap","key":"ENTER"}',
                           "--op", json.dumps({"op": "step", "frames": i}), "--close")
        require(response["session"] == opening["session"] and response["pid"] == opening["pid"], response)
        require(response["selected"] == {"/frame": steps, "/state/phase": "playing"}, response)
        host.released(response["released"])
        require(not alive(response["pid"]), "Child still running when --close returned")
        recorded = read_object(path)
        require(recorded["recordedTicks"] == steps and recorded["recordedWith"] == VERSION, recorded)
        results.append({"ticks": recorded["recordedTicks"], "exitObserved": not alive(response["pid"]),
                        "released": response["released"]})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build", help="existing root with <game>/windows")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local/release")
    args = parser.parse_args()
    require(args.repeats > 0, "Expected a positive repeat count")
    result = {"version": VERSION, "startedUtc": now(), "games": {}}
    with tempfile.TemporaryDirectory(prefix="live-cycle-", dir=scratch_dir()) as folder:
        for name in GAMES:
            record = exercise(name, (args.build / name / "windows").resolve(), Path(folder), args.repeats)
            result["games"][name] = record
            print(name, len(record), "recorded clean exits", flush=True)
    result.update(ok=True, finishedUtc=now())
    write_json(args.reports / "live-cycles.json", result)


if __name__ == "__main__":
    main()
