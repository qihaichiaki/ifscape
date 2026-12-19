"""Run Studio, test-host and standalone release checks in a disposable, explicitly named batch.

See docs/development/testing.md. No package or report is promoted to a final directory here.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require
from tests.support.workspace import isolated_home
from tests.performance import iteration_report
from toolchain.build.package import inventory, sha256
from toolchain.build.identity import fingerprint, identify
from toolchain.inspection.replay import capture_name
from toolchain.workspace.locations import overlap
from toolchain.projects.project import Problem, Project, VERSION, read_object, write_json
from scripts.evidence import LEGACY
from scripts.studio_evidence import CONTROL_CAPTURES, DEV, PLAYERS_030, STEPS, TESTS, check_controls, register_captures


def commands(args, revision):
    job, dest, reports = args.work, args.dest, args.reports
    dist, games, studio = job / "hosts", job / "games", reports / "studio"
    examples = ["--skyway", games/"skyway", "--ash", games/"ash"]
    handoff = ["--work", job/"handoff", "--reports", studio/"motion"]
    build, external = job / "build", games / "lumenrelay"
    jobs = ["--jobs", args.jobs]
    flight = ["--project", games/"ash", "--build-dir", build/"ash/web-dev", *jobs]
    common = ["--dist", dist, "--reports", reports]
    release = ["--work", build, "--dest", dist, "--reports", reports, *jobs]
    players = ["--work", build, "--dest", dest, "--reports", reports, *jobs]
    export = ["--dest", dest, "--reports", reports, "--kit", args.kit]
    source = dest / f"Ifscape-v{VERSION}-Source.zip"
    return {
        "build": ["scripts/release.py", "build", "--fresh", *release],
        "acceptance": ["tests/integration/acceptance.py", *common],
        "examples": ["scripts/release.py", "examples", "--fresh", *release],
        "packages": ["tests/integration/script_packages.py", "--dist", dist, "--reports", reports/"examples"],
        "compatibility": ["tests/integration/compatibility.py", "--project", external, "--review", args.review,
                          "--work", build/"lumenrelay", *jobs, *common],
        "players": ["scripts/release.py", "players", "--fresh", "--lumen", external, "--hosts", dist, *players],
        "retail": ["tests/e2e/retail.py", "--dist", dest, "--hosts", dist, "--projects", games,
                   "--previous", args.previous, "--reports", reports],
        "edges": ["tests/regression/package_edges.py", "--project", ROOT/"examples/skyway", "--build", build/"skyway",
                  "--hosts", build/"skyway", "--reports", reports],
        "collect": ["scripts/release.py", "collect", *players],
        "showcase": ["tests/e2e/showcase.py", "--dist", dest, "--reports", reports],
        "paths": ["tests/integration/path_players.py", "--bin", build/"skyway/windows-dev/bin", "--web", build/"skyway/web-dev/bin",
                  "--old", args.previous, "--project", ROOT/"examples/skyway", "--report", studio/"paths.json"],
        "upgrade030": ["tests/compatibility/upgrade_studio.py", "--previous", args.studio_previous, "--hosts", dist,
                       "--dist", dest, "--reports", studio/"v030", *jobs],
        "baseline": ["tests/compatibility/studio_baseline.py", "--hosts", dist, "--projects", games, "--previous", args.previous,
                     "--kit", args.kit, "--reports", studio, *jobs],
        "legacy020": ["tests/compatibility/legacy_inputs.py", "--old", args.previous, "--previous", "0.2.0", *common],
        "legacy": ["tests/compatibility/legacy_inputs.py", "--old", args.old, *common],
        "inputs": ["tests/regression/input_edges.py", *common],
        "recording": ["tests/integration/recording.py", *common],
        "realtime": ["tests/integration/realtime.py", *common],
        "playtest": ["tests/integration/playtest.py", "--work", job/"proposals", "--reports", reports/"beta",
                     "--dist", dist, *jobs],
        "boundaries": ["tests/integration/playtest_boundaries.py", "--dist", dist, "--reports", reports/"beta"],
        "alpha": ["tests/integration/scripting.py", "--work", job/"script", "--reports", reports/"alpha",
                  "--runs", 5, "--cycles", 50, "--frames", 3000, *jobs],
        "rules": ["tests/integration/script_examples.py", "--build", build, "--reports", reports/"alpha/examples", "--runs", 5],
        "experiments": ["tests/performance/experiments.py", "--build", build, "--reports", reports, "--runs", 3,
                        "--allow-rounding"],
        "data": ["tests/regression/data_reload.py", "--build", build, "--reports", reports/"data", "--cycles", 20, "--runs", 5],
        "parity": ["tests/compatibility/upgrade_parity.py", "--old", args.previous, "--lumen-old", args.previous, "--lumen", external,
                   "--previous", "0.2.0", "--review", args.review, *common],
        "upgrade": ["tests/compatibility/upgrade_build.py", "--project", external, "--previous", "0.2.0", "--reports", reports, *jobs],
        "tooling": ["tests/integration/tooling.py", "--reports", reports],
        "templates": ["tests/cli/integration.py", "--out", job/"templates", "--summary-dir", reports/"templates", *jobs],
        "tutorial": ["tests/integration/tutorial.py", "--reports", reports/"tutorial", *jobs],
        "runtime": ["tests/regression/runtime_edges.py", "--work", job/"runtime", "--reports", reports/"runtime", *jobs],
        "fixture": ["tests/visual/fixture.py", job/"render", *jobs],
        "render": ["tests/visual/check.py", job/"render", "--report", reports/"renderer/verification.json",
                   "--screens", reports/"renderer/screenshots"],
        "live": ["tests/integration/live_cycle.py", "--build", build, "--reports", reports],
        "cache": ["tests/regression/build_cache.py", "--reports", reports/"build-checks", *jobs],
        "identity": ["tests/regression/build_identity.py", "--work", job/"identity", "--reports", reports/"build-checks", *jobs],
        "iteration": ["tests/performance/iteration.py", "--ref", revision, "--daily", "--runs", 3,
                      "--out", reports/"iteration/current.json", *jobs],
        "benchmark": ["tests/performance/benchmark.py", "--lumen", external, "--runs", 3, *common],
        "repeat": ["tests/regression/repeatability.py", "--runs", 10, *common],
        "soak": ["tests/performance/soak.py", "--lumen", "--progress", job/"progress", "--seconds", args.seconds,
                 "--interval", args.interval, *common],
        "documents": ["-m", "unittest", "discover", "-s", "apps/studio/tests", "-v"],
        "shell": ["apps/studio/tests/shell.py", "--project", games/"skyway", "--reports", studio/"shell",
                  *(["--desktop"] if args.desktop else [])],
        "observe": ["apps/studio/tests/input_observe.py", "--project", games/"skyway", "--reports", studio/"input"],
        "sessions": ["apps/studio/tests/sessions.py", games/"ash", games/"ashold", "--reports", studio/"sessions"],
        "locations": ["apps/studio/tests/location_switch.py", "--project", ROOT/"examples/skyway",
                      "--build-dir", build/"skyway/web-dev", "--reports", studio/"locations", *jobs],
        "navigation": ["apps/studio/tests/navigation.py", *flight, "--reports", studio/"navigation"],
        "shortcuts": ["apps/studio/tests/shortcut_panel.py", *flight, "--reports", studio/"shortcuts"],
        "editing": ["apps/studio/tests/editing.py", *examples, "--work", job/"editing", "--reports", studio/"editing"],
        "interval": ["apps/studio/tests/interval.py", *examples, "--work", job/"interval", "--reports", studio/"interval"],
        "seek": ["apps/studio/tests/seek.py", *examples, "--work", job/"seek", "--reports", studio, "--runs", 5],
        "handoff": ["apps/studio/tests/handoff.py", *examples, *handoff],
        "compare": ["apps/studio/tests/compare.py", *handoff],
        "perform": ["apps/studio/tests/performance.py", *handoff, "--runs", 5, "--cycles", 3],
        "playgrounds": ["apps/studio/examples.py", *examples, *handoff, "--dest", job/"playgrounds"],
        "launch": ["apps/studio/tests/launch.py", "--examples", job/"playgrounds", "--reports", studio],
        "source": ["scripts/export.py", "--source-only", "--dest", dest],
        "offline": ["tests/e2e/offline.py", "--kit", args.kit, "--source", source, "--dist", dest,
                    "--studio", dest/f"Ifscape-v{VERSION}-Studio.zip", "--reports", reports, *jobs],
        "report": ["scripts/cocreation.py", "--reports", reports],
        "gallery": ["scripts/review.py", "--reports", reports],
        "studio": ["scripts/studio_report.py", "--reports", reports],
        "review": ["tests/e2e/review.py", "--reports", reports, "--screens", job/"layouts"],
        "export": ["scripts/export.py", *export],
        "verify": ["scripts/export.py", "--verify-only", *export],
    }


# Keep legacy <work>/dist layouts usable while protecting every step's own directory.
WORK_NAMES = {
    "batch.json",
    "local",
    "logs",
    "temp",
    "games",
    "hosts",
    "build",
    "editing",
    "handoff",
    "identity",
    "interval",
    "layouts",
    "playgrounds",
    "progress",
    "proposals",
    "render",
    "runtime",
    "script",
    "seek",
    "templates",
}


def check_locations(args):
    """Validate resolved paths even for --list, without creating a batch."""
    job, dest, reports = args.work, args.dest, args.reports
    require(not overlap(job, ROOT) and not overlap(dest, ROOT), "Choose --work and --dest outside the repository")
    require(
        not job.is_relative_to(dest) and not any(dest.is_relative_to(job / name) for name in WORK_NAMES),
        "Keep --dest separate from batch inputs and step output directories",
    )
    require(not overlap(job, reports) and not overlap(dest, reports), "Keep --reports separate from --work and --dest")
    require(
        not overlap(reports, ROOT) or reports.is_relative_to(ROOT / ".local/reports/local"),
        "Use --reports .local/reports/local/<batch> or a directory outside the repository",
    )
    for target in (job, dest, reports):
        for source in (args.project, args.ash, args.ash_old, args.review, args.old, args.previous, args.studio_previous,
                       args.iteration, args.kit, ROOT/"dist", ROOT/".local/reviews"):
            require(not overlap(source, target), f"Output overlaps an existing source or delivery: {target}")


def check_projects(sources):
    """Match the requirements of integration/compatibility.py and Studio's sessions test."""
    project = Project.load(str(sources["lumenrelay"]))
    require(project.id == "lumenrelay", "Use the LumenRelay project for --project")
    current, previous = (Project.load(str(sources[key])) for key in ("ash", "ashold"))
    require(
        current.id == previous.id and current.copy_id != previous.copy_id,
        "Use two distinct copies of the same game ID for --ash and --ash-old",
    )


def check_frames(audit: Path):
    """Check the archived inputs before starting any builds or players."""
    frames = read_object(audit / "results.json").get("frames")
    require(
        isinstance(frames, dict)
        and len(frames) == 12
        and all(map(capture_name, frames))
        and len({name.casefold() for name in frames}) == len(frames),
        f"Expected 12 distinct reference frames in {audit / 'results.json'}",
    )
    for name, reference in frames.items():
        for platform, key in (("windows", "native"), ("web", "web")):
            image = audit / platform / (name + ".png")
            require(image.is_file(), f"Missing reference image: {image}")
            require(
                isinstance(reference, dict) and sha256(image) == reference.get(key),
                f"Reference image does not match results.json: {image}",
            )


def check_inputs(args, sources):
    """Catch missing inputs up front. Each consumer still verifies the original bytes."""
    files = [folder / "game.json" for folder in sources.values()]
    files.extend(
        (
            ROOT / "apps/studio/examples.py",
            args.kit,
            args.review / "lumen/results.json",
            args.review / "release/tide-double.json",
            args.review / "release/vale-double.json",
            args.iteration / "comparison.json",
            args.old / "Ifscape-v0.1.1-Review.zip",
            args.previous / "Ifscape-v0.2.0-Review.zip",
            args.previous / "Ifscape-v0.2.0-Source.zip",
            args.studio_previous / "SHA256SUMS.txt",
        )
    )
    for name in ("replayed.json", "native-input.json", "visual.json"):
        files.append(args.review / "lumen" / name)
    # Use the same original player sets as the upgrade and recording checks.
    components = [f"Ifscape-v0.3.0-{kind}" for kind in ("Source", "Studio", "Review")]
    for directory, stems in (
        (args.old, LEGACY["0.1.1"]),
        (args.previous, TESTS | DEV),
        (args.studio_previous, (*PLAYERS_030, *components)),
    ):
        for stem in sorted(stems):
            files.extend(directory / (stem + suffix) for suffix in (".zip", ".manifest.json"))
    missing = [str(path) for path in files if not path.is_file()]
    require(not missing, "Missing release inputs:\n" + "\n".join(missing))
    check_frames(args.review / "lumen")
    check_projects(sources)


def prepare(args, revision, *, check_only=False, full=True):
    """Copy only the independent game's sources. Keep prior deliveries read-only."""
    check_locations(args)
    job, dest, reports = args.work, args.dest, args.reports
    sources = {"ash": args.ash, "ashold": args.ash_old, "lumenrelay": args.project,
               **{name: ROOT / "examples"/name for name in ("skyway", "tidal", "tide", "vale")}}
    if full:
        check_inputs(args, sources)
    record = {"previous": str(args.previous), "studioPrevious": str(args.studio_previous),
              "ash": str(args.ash), "ashOld": str(args.ash_old), "revision": revision,
              "dist": str(dest), "reports": str(reports), "jobs": args.jobs,
              "seconds": args.seconds, "interval": args.interval, "desktop": args.desktop,
              "project": str(args.project), "old": str(args.old), "review": str(args.review),
              "kit": str(args.kit), "iteration": str(args.iteration)}
    receipt = job / "batch.json"
    if receipt.exists():
        require(read_object(receipt) == record, "Different inputs or revision. Choose a new batch.")
    else:
        require(all(not p.exists() or p.is_dir() and not any(p.iterdir()) for p in (job, dest, reports)),
                "Use empty initial locations")
        for path in (*sources.values(), args.old, args.previous, args.studio_previous, args.review, args.iteration):
            require(path.is_dir(), f"Missing input: {path}")
        require(args.kit.is_file(), f"Missing shared DevKit: {args.kit}")
        before = inventory(args.iteration)
        needed = {"comparison.json", "ITERATION.md", "daily.json", "before/small.json", "before/scale.json",
                  "after/small.json", "after/scale.json"}
        require(needed <= before.keys() and "current.json" not in before, "Expected complete v0.1.2 iteration reports")
        summary, _ = iteration_report.comparison(iteration_report.read(args.iteration/"before"),
                                                 iteration_report.read(args.iteration/"after"),
                                                 read_object(args.iteration/"daily.json"))
        require(summary == read_object(args.iteration/"comparison.json"), "Recreate the v0.1.2 comparison")
        if check_only:
            return
        from apps.studio.examples import copy_game

        for key, source in sources.items():
            copy_game(source, job/"games"/key, documents=True)
        shutil.copytree(args.iteration, reports/"iteration")
        require(before == inventory(reports/"iteration"), "Changed iteration input")
        write_json(receipt, record)
    for key, source in sources.items():
        require(identify(Project.load(str(job/"games"/key))) == identify(Project.load(str(source))),
                f"Game input changed: {key}")
    return inventory(job/"games")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("project", "ash", "ash-old", "work", "dest", "reports"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--previous", type=Path, default=ROOT/"dist/v0.2.0")
    parser.add_argument("--studio-previous", type=Path, default=ROOT/"dist/v0.3.0")
    parser.add_argument("--old", type=Path, default=ROOT/"dist/v0.1.1")
    parser.add_argument("--kit", type=Path, default=ROOT/"dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip")
    parser.add_argument("--review", type=Path, default=ROOT/".local/reviews/Ifscape-v0.1.0-review")
    parser.add_argument("--iteration", type=Path, default=ROOT/".local/reports/v0.1.2/iteration")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--seconds", type=int, default=1200)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--desktop", action="store_true", help="Also test real multi-display windows in Studio")
    parser.add_argument("--start", default="build")
    parser.add_argument("--end", default="verify")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="check directory layout and print ordered commands")
    mode.add_argument("--check", action="store_true", help="check batch paths and required inputs without writing")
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
        check_locations(args)
        for name in selected:
            print(name, subprocess.list2cmdline([sys.executable, "-B", *map(str, steps[name])]))
        return
    if args.check:
        prepare(args, revision, check_only=True)
        print("Batch paths, project IDs and input locations checked. Package integrity is verified during the run.")
        return

    def check_source():
        require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() == revision
                and not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
                "Use a clean checkout and the same revision throughout the batch")

    check_source()
    original = prepare(args, revision, full=selected == names)
    logs = args.work/"logs"
    logs.mkdir(exist_ok=True)
    scratch = args.work/"temp"
    scratch.mkdir(exist_ok=True)
    home = args.work / "local"
    if not home.exists() or not any(home.iterdir()):
        isolated_home(home)
    env = dict(
        os.environ,
        IFSCAPE_HOME=str(home),
        TEMP=str(scratch),
        TMP=str(scratch),
        TMPDIR=str(scratch),
        PYTHONUTF8="1",
        PYTHONUNBUFFERED="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    env.pop("IFSCAPE_HUB_CONFIG", None)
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
        if name in STEPS:
            register_captures(args.reports/"studio", name, revision)
        if name == "shortcuts" and CONTROL_CAPTURES.keys() <= set(selected):
            projects = {}
            for key in ("ash", "skyway"):
                project = Project.load(str(args.work/"games"/key))
                projects[key] = {"id": project.id, "identity": fingerprint(identify(project))}
            check_controls(args.reports/"studio", projects, revision)
    require(inventory(args.work/"games") == original, "Input copy changed during the test")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, Problem, ValueError) as error:
        sys.exit(str(error))
