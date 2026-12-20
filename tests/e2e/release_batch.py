"""Exercise the current engine, then verify a relocatable offline delivery.

Use new staging paths. Partial runs must continue with the next step on the same commit.
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts import devkit
from scripts.evidence import STEPS, report_files
from scripts.export import SOURCE, STUDIO
from scripts.release import projects
from tests.support.git import git, revision
from tests.support.host import ROOT, require
from tests.support.workspace import isolated_home
from toolchain.build.package import inventory, sha256
from toolchain.build import web_sdk
from toolchain.build.toolchain import SDK_VERSION, environment
from toolchain.paths import DEPENDENCIES
from toolchain.projects.project import Problem, STARTER_FILES, VERSION, read_object, write_json
from toolchain.workspace.locations import linked, overlap, protect_generated


DEFAULT_KIT = DEPENDENCIES / f"Ifscape-DevKit-{SDK_VERSION}-win64-py314.zip"
WORK_NAMES = {"batch.json", "local", "logs", "temp", "quality", "render", "build", "installed", "layouts"}


def commands(args):
    work, dest, reports = args.work, args.dest, args.reports
    jobs = ["--jobs", args.jobs]
    export = ["--dest", dest, "--kit", args.kit]
    output = ["--reports", reports]
    source = dest / (SOURCE + ".zip")
    studio = dest / (STUDIO + ".zip")
    isolated = ["tests/support/isolated_desktop.py", "--timeout", 240]
    install = work / "installed/Ifscape"
    players = ["tests/e2e/current_players.py", "--dist", dest]
    return {
        "quality": ["tests/e2e/quality.py", "--work", work / "quality", *output, *jobs],
        "fixture": ["tests/visual/fixture.py", work / "render", *jobs],
        "render": ["tests/visual/check.py", work / "render", "--report", reports / "renderer/verification.json",
                   "--screens", reports / "renderer/screens"],
        "players": ["scripts/release.py", "--work", work / "build", "--dest", dest, *output, *jobs],
        "retail-windows": [*isolated, *players, "-p", "windows", "--reports", reports / "retail-windows"],
        "retail-web": [*players, "-p", "web", "--reports", reports / "retail-web"],
        "source": ["scripts/export.py", "--source-only", "--dest", dest],
        "offline": ["tests/e2e/offline.py", "--kit", args.kit, "--source", source, "--dist", dest,
                    "--studio", studio, *output, *jobs],
        "workbench": ["apps/hub/package.py", "--source", source, "--studio", studio, "--dest", install],
        "desktop": [*isolated, "tests/e2e/installed.py", install, "--scratch", work / "temp", *output],
        "report": ["scripts/review.py", *output],
        "review": ["tests/e2e/review.py", *output, "--screens", work / "layouts"],
        "export": ["scripts/export.py", *export, *output],
        "verify": ["scripts/export.py", "--verify-only", *export],
    }


def check_locations(args):
    job, dest, reports = args.work, args.dest, args.reports
    for path in (job, dest, reports, args.kit):
        require(path.is_absolute() and path.resolve() == path and not linked(path), f"Redirected path: {path}")
    require(not overlap(job, ROOT) and not overlap(dest, ROOT), "Choose --work and --dest outside the repository")
    require(not job.is_relative_to(dest) and not any(dest.is_relative_to(job / name) for name in WORK_NAMES),
            "Keep --dest separate from batch inputs and step output directories")
    require(not overlap(job, reports) and not overlap(dest, reports), "Keep --reports separate from --work and --dest")
    local = ROOT / ".local/reports/local"
    require(not overlap(reports, ROOT) or (reports != local and reports.is_relative_to(local)),
            "Use --reports .local/reports/local/<batch> or a directory outside the repository")
    for target in (job, dest, reports):
        require(not overlap(target, args.kit), f"Output overlaps the DevKit: {target}")
    protect_generated(job, dest, reports)


def check_source(head):
    require(revision("HEAD") == head and not git("status", "--porcelain", "--untracked-files=normal"),
            "Use a clean checkout and the same revision throughout the batch")


def check_inputs(args):
    from apps.hub.package import python_packages
    from tests.e2e.quality import tasks
    from toolchain.sessions.web import browser_path

    web_sdk.source()
    needed = [args.kit, ROOT / "apps/studio/build.py", ROOT / "licenses/README.md"]
    needed.extend(ROOT / name for name in STARTER_FILES)
    for step in commands(args).values():
        needed.extend(ROOT / part for part in step if isinstance(part, str) and part.endswith(".py"))
    missing = [str(path) for path in dict.fromkeys(needed) if not path.is_file() or path.resolve() != path]
    hint = "" if args.kit.exists() else f'. To create the DevKit, run python scripts/devkit.py prepare "{args.kit}"'
    require(not missing, "Missing or redirected current inputs: " + ", ".join(missing) + hint)
    devkit.compatible()
    python_packages(devkit.LOCK)
    browser_path()
    for platform in ("windows", "web"):
        environment(platform)
    list(projects())
    list(tasks(args.work / "quality/run", args.work / "quality/logs", args.jobs))
    devkit.verify(args.kit)
    return sha256(args.kit)


def outputs(path):
    return inventory(path) if path.is_dir() else {}


def prepare(args, head, *, check_only=False):
    """Bind partial runs to a clean checkout and unchanged evidence."""
    check_locations(args)
    check_source(head)
    signature = check_inputs(args)
    job, dest, reports = args.work, args.dest, args.reports
    inputs = {"version": VERSION, "revision": head, "jobs": args.jobs, "kit": str(args.kit),
              "kitSha256": signature, "dest": str(dest), "reports": str(reports)}
    names = list(commands(args))
    require(args.start in names, "Choose a valid batch step")
    path = job / "batch.json"
    if path.exists():
        require(not linked(path) and path.is_file(), "Invalid batch receipt")
        require(not any(linked(job / name) for name in WORK_NAMES), "Redirected batch output")
        record = read_object(path)
        require(record.get("inputs") == inputs, "Different inputs or revision. Choose a new batch.")
        require(
            record.get("reports") == outputs(reports) and record.get("dest") == outputs(dest), "Earlier results changed"
        )
    else:
        require(all(not p.exists() or p.is_dir() and not any(p.iterdir()) for p in (job, dest, reports)),
                "Use empty initial locations")
        record = {"inputs": inputs, "steps": [], "reports": {}, "dest": {}}
    # Resolve log names only from the known command order, never from
    # unvalidated receipt text. Check every previous step before appending.
    rows = record.get("steps")
    expected = names[: names.index(args.start)]
    require(
        isinstance(rows, list)
        and all(isinstance(row, dict) for row in rows)
        and [row.get("id") for row in rows] == expected,
        "Continue at the next step or choose new locations for a fresh run",
    )
    for name, row in zip(expected, rows):
        log = job / "logs" / (name + ".log")
        require(
            row.get("exitCode") == 0 and not linked(log) and log.is_file() and sha256(log) == row.get("logSha256"),
            "Changed or failed step log: " + name,
        )
    if not check_only and not path.exists():
        job.mkdir(parents=True, exist_ok=True)
        (job / "logs").mkdir()
        (job / "temp").mkdir()
        isolated_home(job / "local")
        write_json(path, record)
    return record


def run(args, steps, selected, head):
    record = prepare(args, head)
    job = args.work
    temp = job / "temp"
    env = dict(os.environ, IFSCAPE_HOME=str(job / "local"), IFSCAPE_EMSDK=str(web_sdk.source()), TMP=str(temp),
               TEMP=str(temp), TMPDIR=str(temp), PYTHONUTF8="1", PYTHONUNBUFFERED="1",
               PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    for name in ("IFSCAPE_HUB_CONFIG", "EMSDK", "EM_CACHE", "EM_CONFIG", "PYTHONHOME", "PYTHONPATH"):
        env.pop(name, None)
    for name in selected:
        start = time.monotonic()
        log = job / "logs" / (name + ".log")
        print(f"[{list(steps).index(name)+1}/{len(steps)}] {name}  {log}", flush=True)
        with log.open("xb") as output:
            status = subprocess.run([sys.executable, "-B", *map(str, steps[name])],
                                    env=env, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
        if status.returncode:
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 3000))
                print(stream.read().decode("utf-8", errors="replace"), file=sys.stderr)
            raise SystemExit(f"Failed at {name}. See {log}")
        check_source(head)
        previous = record["reports"]
        files = report_files(args.reports)
        require(all(files.get(k) == v for k, v in previous.items()), f"An earlier report changed at {name}")
        added = {k: v for k, v in files.items() if k not in previous}
        seconds = round(time.monotonic() - start, 3)
        record["steps"].append({"id": name, "seconds": seconds, "exitCode": status.returncode,
                                "logSha256": sha256(log), "files": added})
        if name == "review":
            require("verification.json" not in files, "Unexpected verification receipt")
            write_json(args.reports / "verification.json", {"version": VERSION, "revision": head, "steps": record["steps"]})
            files = report_files(args.reports)
        record.update(reports=files, dest=outputs(args.dest))
        write_json(job / "batch.json", record)
        print(f"  passed in {seconds:.1f} s", flush=True)
    if selected[-1] != "verify":
        print("Partial run. Continue with --start", list(steps)[list(steps).index(selected[-1]) + 1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("work", "dest", "reports"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--kit", type=Path, default=DEFAULT_KIT)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    parser.add_argument("--start", default=STEPS[0])
    parser.add_argument("--end", default="verify")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="show plan without reading an SDK or starting a batch")
    mode.add_argument("--check", action="store_true", help="read-only preflight including current tool and archive checks")
    args = parser.parse_args()
    for name in ("work", "dest", "reports"):
        if not getattr(args, name):
            if not args.list:
                parser.error("provide --work, --dest and --reports, or use --list for an example")
            setattr(args, name, ROOT.parent / "ifscape-batch" / name)
    for key, path in vars(args).items():
        if isinstance(path, Path):
            setattr(args, key, path.absolute())
    require(args.jobs > 0, "Use a positive job count")
    steps = commands(args)
    names = list(steps)
    require(names == [*STEPS, "export", "verify"], "Release command and evidence plans differ")
    if args.start not in names or args.end not in names or names.index(args.start) > names.index(args.end):
        parser.error("Choose --start and --end in order from " + " ".join(names))
    selected = names[names.index(args.start):names.index(args.end) + 1]
    if args.list:
        check_locations(args)
        for name in selected:
            print(name, subprocess.list2cmdline([sys.executable, "-B", *map(str, steps[name])]))
    elif args.check:
        prepare(args, revision("HEAD"), check_only=True)
        print("Current sources, dependencies, DevKit and output locations checked. No batch started.")
    else:
        run(args, steps, selected, revision("HEAD"))


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, Problem, RuntimeError, KeyError, ValueError, zipfile.BadZipFile) as error:
        sys.exit(str(error))
