"""Compare paired before/after test reports, including every intermediate snapshot."""
import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require, released
from toolchain.inspection.compare import differences, OBSERVATIONS
from toolchain.projects.project import VERSION, read_object, write_json

IGNORE = {*OBSERVATIONS, "generation", "version"}


def simulated(data):
    return {key: value for key, value in data.items() if key not in IGNORE}


def compare(before, after, *, original="0.2.0", tolerance=0):
    require(before["version"] == original and after["version"] == VERSION, "Wrong version pair")
    for doc in (before, after):
        require(doc["ok"] and not doc["errors"] and doc["final"]["version"] == doc["version"], "Bad test run")
        released(doc["released"])
    require(before["assertions"] == after["assertions"], "Assertions changed")
    def observations(doc):
        return [{"name": s["name"], "frame": s["frame"], "state": simulated(s["state"])}
                for s in doc["snapshots"]] + [{"name": "final", "state": simulated(doc["final"])}]

    result = differences(observations(before), observations(after), tolerance, 4)
    require(result["ok"], result)
    summary = {
        "values": result["compared"],
        "checkpoints": len(after["snapshots"]) + 1,
        "assertions": len(after["assertions"]),
        "frame": after["final"]["frame"],
    }
    if tolerance:
        summary.update(maxAbsoluteDelta=result["maxAbsoluteDelta"], maxPath=result["maxPath"])
    return summary


def batch(folder, names):
    pairs = {}
    for project in names:
        for target in ("windows", "web"):
            base = folder / project / target
            inputs = {p.name for p in (base / "before-cases").glob("*.json")}
            require(inputs and inputs == {p.name for p in (base / "after-cases").glob("*.json")},
                    f"Missing or extra cases for {project}/{target}")
            for name in sorted(inputs):
                key = "/".join([project, target, name])
                try:
                    pairs[key] = compare(*(read_object(base / (label + "-cases") / name)
                                           for label in ("before", "after")))
                except AssertionError as error:
                    raise AssertionError(key, *error.args) from error
    totals = {k: sum(row[k] for row in pairs.values()) for k in ("assertions", "checkpoints", "values")}
    return {"ok": True, "original": "0.2.0", "version": VERSION, "ignored": sorted(IGNORE),
            "pairs": len(pairs), **totals, "changed": 0, "cases": pairs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--project", action="append")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    result = batch(args.folder, args.project or ("tide", "vale", "lumenrelay", "skyway", "tidal", "ash", "ashold"))
    write_json(args.report, result)
    print({k: v for k, v in result.items() if k != "cases"})
