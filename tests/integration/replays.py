"""Run a project's Windows and Web replay suites and compare every simulation checkpoint."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from tests.support.paired_reports import paired
from toolchain.projects.project import write_json
from toolchain.workspace.locations import protect_generated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--reports", type=Path, required=True, help="new directory for suites, frames and parity")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--tolerance", type=float, default=0, help="absolute state tolerance, assertions always exact")
    args = parser.parse_args()
    protect_generated(args.reports)
    args.reports.mkdir(parents=True)
    windows, web = (args.reports / platform / "tests.json" for platform in ("windows", "web"))
    for report in (windows, web):
        platform = report.parent.name
        suite = cli("test", args.project, "-p", platform, "--jobs", args.jobs, "--report", report)
        print(platform, suite["passed"], "replays", report, flush=True)
    result = paired(windows, web, tolerance=args.tolerance)
    write_json(args.reports / "parity.json", result)
    print({key: value for key, value in result.items() if key != "cases"})


if __name__ == "__main__":
    main()
