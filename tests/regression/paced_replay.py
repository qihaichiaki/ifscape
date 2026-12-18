"""Compare one paced interval with a fast replay on each real test host."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, released, require
from toolchain.inspection.compare import OBSERVATIONS
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.sessions.runner import execute


# The interval starts between the two halves of tap. A paused advance takes
# zero ticks, reset changes frame numbering, and the end bisects an advance.
SCRIPT = {
    "trace": {"paths": ["/state/jumpInput", "/events", "/frame"], "changes": False},
    "trackAudio": True, "trackSessions": True,
    "steps": [
        {"op":"tap","key":"SPACE"}, {"op":"pause","value":True},
        {"op":"advance","frames":100}, {"op":"step","frames":2},
        {"op":"assert","path":"/state/cues","eq":2}, {"op":"capture","name":"hop"},
        {"op":"pause","value":False}, {"op":"reset"},
        {"op":"advance","frames":40}, {"op":"assert","path":"/frame","eq":40},
        {"op":"tap","key":"X"}, {"op":"assert","path":"/frame","eq":42},
    ],
}


def comparable(record):
    return {key: record[key] for key in ("trace","assertions","sessionTicks","audioEvents")} | {
        "final": {k:v for k,v in record["final"].items() if k not in OBSERVATIONS},
        "capture": record["captures"][0]["sha256"],
    }


def check(project, binary, platform, folder):
    def run(name, script):
        report = execute(project, platform, binary, script, folder/name, render=True, timeout=35)
        write_json(folder/(name+".json"), report)
        released(report["released"])
        return report
    fast = run("fast", SCRIPT)
    timed = run("paced", dict(SCRIPT, pace={"start":2,"end":34}))
    for result in (fast,timed):
        require(result["ok"], result["errors"])
        require(result["trace"]["ticks"] == 46 and result["sessionTicks"] == [0,4], "tick accounting")
    require(comparable(fast) == comparable(timed), "pacing changed input, simulation, trace or pixels")
    details = timed["pace"]
    if platform == "windows":
        require(details["nativeStartupMs"] >= details["prepareMs"] > 0,
                "Missing window and device startup time")
    require(details["loads"] == [] and not details["loadsTruncated"], "preloaded atlas loaded again")
    require(details["maxDrawCalls"] >= details["meanDrawCalls"] > 0, "missing draw telemetry")
    require(details["deferredCaptures"] == 1 and not details["synchronousCaptures"] and
            details["deferredBytes"] == 320*180*4, "queued RGBA frame lost across reset")
    require(details["draws"] - details["repeatedFrames"] + details["unshownTicks"] == 33, details)
    require(details["elapsedMs"] >= 549 and details["p95Ms"] > 0, "missing frame intervals")
    if details["audio"]["activated"]:
        require(details["audio"]["monitorMuted"], "test sound was audible")
    invalid = run("short", {"steps":[{"op":"tap","key":"X"}], "pace":{"start":2,"end":3}})
    require(not invalid["ok"] and "pace ends beyond replay" in str(invalid["errors"]), invalid["errors"])
    wrong = run("tick_mismatch", {"trackSessions":True, "steps":[{"op":"tap","key":"D"},
                                  {"op":"snapshot","name":"miss","atTick":3}]})
    require(not wrong["ok"] and "sample did not reach" in str(wrong["errors"]), wrong["errors"])
    if platform == "windows":
        # This failure precedes activation of the reserved output.
        early = run("early", {"steps":[{"op":"advance","frames":1}], "pace":{"start":3,"end":4}})
        require(not early["ok"] and "pace starts beyond replay" in str(early["errors"])
                and not early["final"]["audio"]["activated"]
                and early["final"]["audio"]["mixedFrames"] == 0, "Unexpected audio on startup failure")
    return details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    project = Project.load(str(ROOT / "tests/fixtures/platform2d"))
    report = {"version": VERSION, "platforms": {}}
    for platform in ("windows","web"):
        binary = build(project, platform, args.work.resolve()/platform, clean=False,
                       no_build=False, quiet=True, jobs=args.jobs)
        report["platforms"][platform] = check(project, binary, platform, args.reports/platform)
    report["ok"] = True
    write_json(args.reports / "pacing.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
