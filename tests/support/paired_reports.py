"""Compare existing Windows and Web test suites, including every simulation snapshot."""
import argparse
import json
import math
from pathlib import Path, PureWindowsPath
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from tests.integration.project_parity import compare, IGNORE
from toolchain.inspection.compare import differences
from toolchain.projects.project import VERSION, Problem, read_object
from toolchain.workspace.locations import protect_generated


def suite(path, platform):
    report = read_object(path)
    project = report["project"]
    require(report["ok"] and report["command"] == "test" and report["platform"] == platform,
            f"Expected a successful {platform} test report")
    require(report["failed"] == 0 and report["passed"] == len(report["cases"]) > 0, "Incomplete suite")
    # Reports can be moved with their sibling directory. Never follow a stored absolute path.
    folder = path.with_name(path.stem + "-cases")
    files = {p.name: p for p in folder.glob("*.json") if p.is_file()}
    selected = {}
    for summary in report["cases"]:
        name = PureWindowsPath(summary["report"]).name
        require(name in files and name not in selected, f"Missing or duplicate case {name}")
        require(summary["ok"] and not summary["errors"], f"Failed case {name}")
        case = read_object(files[name])
        require((case["project"], case["platform"], case["command"]) == (project, platform, "test"),
                f"Wrong report for {name}")
        require(case["script"] == summary["script"] and case["final"]["frame"] == summary["frame"]
                and len(case["assertions"]) == summary["assertionCount"]
                and case["released"] == summary["released"], f"Summary mismatch for {name}")
        require(all(step["ok"] is True for step in case["assertions"]), f"Failed assertion in {name}")
        for state in [case["final"], *(item["state"] for item in case["snapshots"])]:
            require({"scene", "frame", "entities", "state"} <= state.keys(), f"Incomplete state in {name}")
        require(name == ("stdin.json" if case["script"] == "-" else PureWindowsPath(case["script"]).name),
                f"Unexpected script name for {name}")
        selected[name] = case
    require(selected.keys() == files.keys(), f"Extra reports in {folder}")
    return project, selected


def paired(windows, web, *, tolerance=0):
    require(math.isfinite(tolerance) and tolerance >= 0, "Expected a finite, non-negative state tolerance")
    project, left = suite(windows, "windows")
    other, right = suite(web, "web")
    require(project == other, "Project IDs differ")
    require(left.keys() == right.keys(), f"Case sets differ: {sorted(left.keys() ^ right.keys())}")
    results = {}
    for name in sorted(left):
        try:
            require(differences(left[name]["assertions"], right[name]["assertions"], 0, 1)["ok"],
                    "Assertion results or types differ")
            results[name] = compare(left[name], right[name], original=VERSION, tolerance=tolerance)
        except AssertionError as error:
            raise AssertionError(name, *error.args) from error
    totals = {k: sum(row[k] for row in results.values()) for k in ("assertions", "checkpoints", "values")}
    return {
        "ok": True,
        "project": project,
        "version": VERSION,
        "ignored": sorted(IGNORE),
        "pairs": len(results),
        **totals,
        "changed": 0,
        "tolerance": tolerance,
        "maxAbsoluteDelta": max(case.get("maxAbsoluteDelta", 0) for case in results.values()),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("windows", type=Path)
    parser.add_argument("web", type=Path)
    parser.add_argument("--tolerance", type=float, default=0, help="absolute state tolerance, assertions always exact")
    parser.add_argument("--report", type=Path, help="New summary file outside the case directories")
    args = parser.parse_args()
    try:
        result = paired(args.windows, args.web, tolerance=args.tolerance)
        if args.report:
            path = args.report.absolute()
            protect_generated(path)
            for source in (args.windows, args.web):
                folder = source.with_name(source.stem + "-cases").resolve()
                require(not path.resolve().is_relative_to(folder), "Write outside the case directories")
            require(path.suffix.lower() == ".json", "Choose a new .json report")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(result, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
        print(json.dumps({k: v for k, v in result.items() if k != "cases"}, ensure_ascii=False))
    except (AssertionError, KeyError, OSError, Problem, TypeError, ValueError) as error:
        parser.exit(1, f"Comparison failed: {error}\n")


if __name__ == "__main__":
    main()
