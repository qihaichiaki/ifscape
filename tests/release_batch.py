"""Run the v0.2.0 developer release checks in a disposable, explicitly named batch.

See docs/TESTING.md. No package or report is promoted to a final directory here.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time

from host import ROOT, require
from compatibility import IGNORE, files
import iteration_report
from tools.cli.package import inventory
from tools.cli.project import VERSION, read_object, write_json


def commands(args, revision):
    job, dist, reports = args.work, args.dest, args.reports
    build, external = job / "build", job / "LumenRelay"
    jobs = ["--jobs", args.jobs]
    common = ["--dist", dist, "--reports", reports]
    release = ["--work", build, "--dest", dist, "--reports", reports, *jobs]
    export = ["--dest", dist, "--reports", reports, "--kit", args.kit]
    source = dist / f"Ifscape-v{VERSION}-Source.zip"
    return {
        "build": ["tools/release.py", "build", "--fresh", *release],
        "acceptance": ["tests/acceptance.py", *common],
        "collect": ["tools/release.py", "collect", *release],
        "showcase": ["tests/showcase.py", *common],
        "examples": ["tools/release.py", "examples", "--fresh", *release],
        "packages": ["tests/script_packages.py", "--dist", dist, "--reports", reports/"examples"],
        "compatibility": ["tests/compatibility.py", "--project", external, "--review", args.review,
                          "--work", build/"lumenrelay", *jobs, *common],
        "legacy": ["tests/legacy_inputs.py", "--old", args.old, *common],
        "inputs": ["tests/input_edges.py", *common],
        "recording": ["tests/recording.py", *common],
        "realtime": ["tests/realtime.py", *common],
        "playtest": ["tests/playtest.py", "--work", job/"proposals", "--reports", reports/"beta",
                     "--dist", dist, *jobs],
        "boundaries": ["tests/playtest_boundaries.py", "--dist", dist, "--reports", reports/"beta"],
        "alpha": ["tests/scripting.py", "--work", job/"script", "--reports", reports/"alpha",
                  "--runs", 5, "--cycles", 50, "--frames", 3000, *jobs],
        "rules": ["tests/script_examples.py", "--build", build, "--reports", reports/"alpha/examples", "--runs", 5],
        "experiments": ["tests/experiments.py", "--build", build, "--reports", reports, "--runs", 3,
                        "--allow-rounding"],
        "data": ["tests/data_reload.py", "--build", build, "--reports", reports/"data", "--cycles", 20, "--runs", 5],
        "parity": ["tests/upgrade_parity.py", "--old", args.old, "--lumen-old", args.old, "--lumen", external,
                   "--previous", "0.1.1", "--review", args.review, *common],
        "upgrade": ["tests/upgrade_build.py", "--project", external, "--previous", "0.1.1", "--reports", reports, *jobs],
        "tooling": ["tests/tooling.py", "--reports", reports],
        "templates": ["tests/cli/integration.py", "--out", job/"templates", "--summary-dir", reports/"templates", *jobs],
        "tutorial": ["tests/tutorial.py", "--reports", reports/"tutorial", *jobs],
        "runtime": ["tests/runtime_edges.py", "--work", job/"runtime", "--reports", reports/"runtime", *jobs],
        "fixture": ["tests/render/fixture.py", job/"render", *jobs],
        "render": ["tests/render/check.py", job/"render", "--report", reports/"renderer/verification.json",
                   "--screens", reports/"renderer/screenshots"],
        "live": ["tests/live_cycle.py", "--build", build, "--reports", reports],
        "cache": ["tests/build_cache.py", "--reports", reports/"build-checks", *jobs],
        "identity": ["tests/build_identity.py", "--work", job/"identity", "--reports", reports/"build-checks", *jobs],
        "iteration": ["tests/iteration.py", "--ref", revision, "--daily", "--runs", 3,
                      "--out", reports/"iteration/current.json", *jobs],
        "benchmark": ["tests/benchmark.py", "--lumen", external, "--runs", 3, *common],
        "repeat": ["tests/repeatability.py", "--runs", 10, *common],
        "soak": ["tests/soak.py", "--lumen", "--progress", job/"progress", "--seconds", args.seconds,
                 "--interval", args.interval, *common],
        "source": ["tools/export.py", "--source-only", "--dest", dist],
        "offline": ["tests/offline.py", "--kit", args.kit, "--source", source, *jobs, *common],
        "report": ["tools/cocreation.py", "--reports", reports],
        "gallery": ["tools/review.py", "--reports", reports],
        "review": ["tests/review.py", "--reports", reports, "--screens", job/"layouts"],
        "export": ["tools/export.py", *export],
        "verify": ["tools/export.py", "--verify-only", *export],
    }


def prepare(args, revision):
    """Copy only the independent game's sources. Keep prior deliveries read-only."""
    job, dest, reports = args.work, args.dest, args.reports
    for target in (job, dest, reports):
        for source in (args.project, args.review, args.old, args.iteration, args.kit, ROOT/"dist", ROOT/"reviews"):
            require(not source.is_relative_to(target) and not target.is_relative_to(source),
                    f"Output overlaps an existing source or delivery: {target}")
    require(not job.is_relative_to(ROOT) and not dest.is_relative_to(ROOT)
            and not dest.is_relative_to(reports) and not reports.is_relative_to(dest)
            and not reports.is_relative_to(job) and not job.is_relative_to(reports),
            "Choose a separate work location outside the repository and a distinct report directory")
    require(not reports.is_relative_to(ROOT) or reports.is_relative_to(ROOT/"reports/local"),
            "Use reports/local for a new test batch")
    record = {"revision": revision, "dist": str(dest), "reports": str(reports), "jobs": args.jobs,
              "seconds": args.seconds, "interval": args.interval,
              "project": str(args.project), "old": str(args.old), "review": str(args.review),
              "kit": str(args.kit), "iteration": str(args.iteration)}
    receipt = job / "batch.json"
    if receipt.exists():
        require(read_object(receipt) == record, "Different inputs or revision. Choose a new batch.")
    else:
        require(all(not p.exists() or p.is_dir() and not any(p.iterdir()) for p in (job, dest, reports)),
                "Use empty initial locations")
        for p in (args.project, args.old, args.review, args.iteration):
            require(p.is_dir(), f"Missing input: {p}")
        require(args.kit.is_file(), f"Missing shared DevKit: {args.kit}")
        for p in args.project.rglob("*"):
            if not IGNORE.intersection(p.relative_to(args.project).parts):
                require(not p.is_symlink() and not p.is_junction(), f"Linked project entry: {p}")
        before = inventory(args.iteration)
        needed = {"comparison.json", "ITERATION.md", "daily.json", "before/small.json", "before/scale.json",
                  "after/small.json", "after/scale.json"}
        require(needed <= before.keys() and "current.json" not in before, "Expected complete v0.1.2 iteration reports")
        summary, _ = iteration_report.comparison(iteration_report.read(args.iteration/"before"),
                                                 iteration_report.read(args.iteration/"after"),
                                                 read_object(args.iteration/"daily.json"))
        require(summary == read_object(args.iteration/"comparison.json"), "Recreate the v0.1.2 comparison")
        shutil.copytree(args.project, job/"LumenRelay", ignore=shutil.ignore_patterns(*IGNORE))
        shutil.copytree(args.iteration, reports/"iteration")
        require(before == inventory(reports/"iteration"), "Changed iteration input")
        write_json(receipt, record)
    require(files(job/"LumenRelay") == files(args.project), "External copy differs from source")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("project", "work", "dest", "reports"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--old", type=Path, default=ROOT/"dist/v0.1.1")
    parser.add_argument("--kit", type=Path, default=ROOT/"dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip")
    parser.add_argument("--review", type=Path, default=ROOT/"reviews/Ifscape-v0.1.0-review")
    parser.add_argument("--iteration", type=Path, default=ROOT/"reports/v0.1.2/iteration")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--seconds", type=int, default=1200)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--start", default="build")
    parser.add_argument("--end", default="verify")
    parser.add_argument("--list", action="store_true", help="print the ordered commands without running them")
    args = parser.parse_args()
    for key, path in vars(args).items():
        if isinstance(path, Path):
            setattr(args, key, path.resolve())
    require(args.jobs > 0 and 1 <= args.interval <= args.seconds and not args.seconds % args.interval,
            "Use positive jobs and whole intervals")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    steps = commands(args, revision)
    names = list(steps)
    if args.start not in names or args.end not in names or names.index(args.start) > names.index(args.end):
        parser.error("Choose --start and --end in order from " + " ".join(names))
    selected = names[names.index(args.start):names.index(args.end)+1]
    if args.list:
        for name in selected:
            print(name, subprocess.list2cmdline([sys.executable, "-B", *map(str, steps[name])]))
        return
    def check_source():
        require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() == revision
                and not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
                "Use a clean checkout and the same revision throughout the batch")

    check_source()
    prepare(args, revision)
    logs = args.work/"logs"
    logs.mkdir(exist_ok=True)
    scratch = args.work/"temp"
    scratch.mkdir(exist_ok=True)
    env = dict(os.environ, TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch),
               PYTHONUTF8="1", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    for name in selected:
        start = time.perf_counter()
        log = logs / f"{name}-{time.time_ns()}.log"
        print(f"[{names.index(name)+1}/{len(names)}] {name}  {log.name}", flush=True)
        with log.open("xb") as output:
            status = subprocess.run([sys.executable, "-B", *map(str, steps[name])],
                                    env=env, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
        if status.returncode:
            print(log.read_text(encoding="utf-8", errors="replace")[-2000:], file=sys.stderr)
            raise SystemExit(f"Failed at {name}. See {log}")
        check_source()
        print("  passed in %.1f s" % (time.perf_counter()-start), flush=True)
    require(files(args.work/"LumenRelay") == files(args.project), "External project changed during the test")


if __name__ == "__main__":
    main()
