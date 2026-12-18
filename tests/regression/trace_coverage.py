"""Check trace coverage and escaped JSON Pointers through the public CLI on both players."""

import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, released, require
from tests.cli.integration import cli
from toolchain.projects.project import VERSION, read_object, write_json


GAME = ROOT / "tests/fixtures/platform2d"
JUMP = "/state/hero/jumped"
TYPO = "/state/hero/jump"
EVENT = "/events/0/type"
EXTRA = "/state/extra~1key~0"  # the actual state key is "extra/key~"


def check(platform, work, out, jobs):
    target = ["-p", platform, "--build-dir", work / platform]
    cli("build", GAME, *target, "-j", jobs)

    def inspect(name, script, paths, *options):
        file = out / f"{name}.json"
        flags = [part for path in paths for part in ("--trace", path)]
        result = cli("inspect", GAME, *target, "--no-build", "--headless", "--script", "-", "--report", file,
                     *flags, *options, "--select", JUMP, stdin=json.dumps(script))
        released(result["released"])
        trace = result["trace"]
        require(trace == read_object(file)["trace"], "Console and report differ")
        require(set(trace["coverage"]) == set(paths), trace)
        for stats in trace["coverage"].values():
            require(stats["seen"] + stats["missing"] == trace["sampled"], trace)
        return trace, result["selected"][JUMP]

    # Two momentarily different routes. The misspelled path alone looks
    # identical, while the correct field and the event show the jump on tick 7.
    for name in ("last", "late"):
        script = read_object(GAME / "tests" / (name + ".json"))
        trace, jumped = inspect(name, script, [JUMP, TYPO, EVENT], "--until", 7, "--trace-start", 4)
        require(jumped is (name == "last") and trace["sampled"] == 4, trace)
        require([r["tick"] for r in trace["rows"]] == ([4, 7] if jumped else [4]), trace)
        require(trace["coverage"][JUMP] == {"seen": 4, "missing": 0, "status": "complete"}, trace)
        absent = {"seen": 0, "missing": 4, "status": "neverFound"}
        require(trace["coverage"][TYPO] == absent and TYPO not in trace["rows"][0]["values"], trace)
        require(trace["coverage"][EVENT] == ({"seen": 1, "missing": 3, "status": "partial"} if jumped
                                             else absent), trace)
    pair = ["compare", out / "last.json", out / "late.json", "--raw"]
    cli(*pair, "--select", "/trace/coverage/~1state~1hero~1jump")
    delta = cli(*pair, "--select", "/trace/coverage/~1events~10~1type/seen", expected=1)
    require(delta["changed"] == 1, delta)

    # Null survives Lua round-tripping. A scene reset removes the optional
    # field again. Every sampled tick counts, including compacted equal rows.
    script = {"steps": [{"op": "advance", "frames": 2}, {"op": "set", "path": EXTRA, "value": None},
                        {"op": "advance", "frames": 2}, {"op": "reset"}, {"op": "advance", "frames": 2}]}
    mixed, _ = inspect("mixed", script, [EXTRA, "/input/keys"])
    require(mixed["coverage"][EXTRA] == {"seen": 2, "missing": 4, "status": "partial"}
            and mixed["coverage"]["/input/keys"] == {"seen": 6, "missing": 0, "status": "complete"}, mixed)
    require([r["tick"] for r in mixed["rows"]] == [1, 3, 5] and mixed["rows"][1]["values"][EXTRA] is None, mixed)
    empty, _ = inspect("empty", script, [JUMP], "--trace-start", 7)
    require(empty["sampled"] == 0 and empty["rows"] == []
            and empty["coverage"][JUMP] == {"seen": 0, "missing": 0, "status": "noSamples"}, empty)
    limited, _ = inspect("limited", script, [EXTRA], "--trace-start", 2, "--trace-every", 2, "--trace-limit", 1)
    require(limited["truncated"] and limited["ticks"] == 6 and limited["firstOmitted"] == 4
            and limited["coverage"][EXTRA] == {"seen": 1, "missing": 1, "status": "partial"}, limited)
    return {name: read_object(out / (name + ".json"))["trace"] for name in ("last", "late", "mixed", "empty", "limited")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    out = args.reports.resolve()
    out.mkdir(parents=True)
    traces = {p: check(p, args.work.resolve(), out / p, args.jobs) for p in ("windows", "web")}
    require(traces["windows"] == traces["web"], "Windows and Web traces differ")
    summary = {"ok": True, "version": VERSION, "platforms": list(traces), "cases": list(traces["windows"])}
    write_json(out / "coverage.json", summary)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
