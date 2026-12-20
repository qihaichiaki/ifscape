"""Find and run Ifscape developer checks. With no arguments run the Python suites."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

from tests.catalog import checks, find, plan, select
from tests.support.git import changes, revision
from tests.support.workspace import isolated_home
from toolchain.paths import LOCAL, ROOT
from toolchain.projects.project import read_object, write_json
from toolchain.workspace.locations import linked


def describe(check):
    row = {"id": check.name, "needs": check.needs, "source": check.source}
    if check.name == "tooling":
        row["artOnly"] = "--art-only" in check.args
    return row


def run(check, work, reports, env):
    start = time.monotonic()
    log = reports / (check.name + ".log")
    row = dict(describe(check), log=str(log))
    if check.unit:
        receipt = work / (check.name + ".json")
        module = ".".join(Path(check.source).with_suffix("").parts)
        args = ("-m", "tests.support.unit", module, receipt, *check.args)
    else:
        args = (check.source, *check.args)
    command = [sys.executable, "-B", *map(str, args)]
    with log.open("xb") as output:
        result = subprocess.run(command, env=env, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    passed = result.returncode == 0
    row["exitCode"] = result.returncode
    if check.unit:
        if receipt.is_file():
            row.update(read_object(receipt))
        else:
            passed = False
    else:
        row["command"] = command
    row.update(seconds=round(time.monotonic() - start, 3), ok=passed)
    if not passed:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 2400))
            row["error"] = stream.read().decode("utf-8", "replace")
    return row


def execute(tasks, work, reports, quiet):
    # Own both directories. Never inherit a personal library or Hub policy.
    for parent in (work.parent.parent, work.parent, reports.parent):
        if linked(parent):
            raise ValueError(f"Refusing redirected test directory: {parent}")
    work.mkdir(parents=True)
    reports.mkdir(parents=True)
    home, temp = work / "home", work / "tmp"
    temp.mkdir()
    isolated_home(home)
    env = dict(
        os.environ,
        IFSCAPE_HOME=str(home),
        TMPDIR=str(temp),
        TMP=str(temp),
        TEMP=str(temp),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        PYTHONUNBUFFERED="1",
    )
    env.pop("IFSCAPE_HUB_CONFIG", None)
    results = []
    if not quiet:
        print("Logs", reports, flush=True)
    for task in tasks:
        if not quiet:
            print(task.name, end="  ", flush=True)
        row = run(task, work, reports, env)
        results.append(row)
        if not quiet:
            print("ok" if row["ok"] else "FAILED", f"({row['seconds']}s)", flush=True)
            if not row["ok"]:
                print(row["error"], file=sys.stderr)
            for skip in row.get("skipped", []):
                print("  skipped", skip["case"], skip["reason"])
    return results


def evaluate(args):
    tag = "check-" + uuid.uuid4().hex[:10]
    root = Path(os.environ.get("IFSCAPE_TEST_ROOT") or LOCAL).absolute()
    work, reports = root / "temp" / tag, root / "reports" / tag
    base = revision(args.changed) if args.changed is not None else None
    catalog = {item.name: item for item in checks(work, reports, args.jobs, base or "HEAD")}
    if args.find is not None:
        matches = list(find(catalog, args.find))
        if not args.json:
            for row in matches:
                location = row["source"] + (f":{row['line']}" if row["line"] else "")
                print(", ".join(row["checks"]) or "-", location, row["about"])
                for case in row["cases"]:
                    print("  ", case)
        return {"ok": True, "matches": matches}

    scope = changes(base) if base else None
    files = scope.files if scope else [Path(os.path.abspath(p)).relative_to(ROOT).as_posix() for p in args.files or ()]
    selected, suggested, unmatched = select(catalog, args.checks, files)
    if args.list and not (args.checks or args.files or base):
        selected = set(catalog)
    tasks = list(plan(catalog, selected))
    split = scope.split if scope else []
    result = dict(
        ok=True,
        base=base,
        files=files,
        suggested=sorted(suggested),
        unmatched=unmatched,
        testTarget="worktree",
        unverifiedStaged=split,
    )
    if split:
        result["warning"] = "Tests use the working tree. Staged versions differ and are not tested."
        if not args.json:
            print(result["warning"], *split, sep="\n", file=sys.stderr)
    if args.list:
        result["checks"] = [describe(task) for task in tasks]
        if not args.json:
            for task in tasks:
                print(f"{task.name:30} {task.needs:10} {task.source}")
    else:
        rows = execute(tasks, work, reports, args.json)
        tests = sum(row.get("tests", 0) for row in rows)
        skipped = sum(len(row.get("skipped", [])) for row in rows)
        ran = tests > skipped or any(not task.unit for task in tasks)
        passed = ran and all(row["ok"] for row in rows)
        ok = passed and not split
        seconds = round(sum(row["seconds"] for row in rows), 3)
        result.update(
            ok=ok,
            checksPassed=passed,
            checks=rows,
            tests=tests,
            skipped=skipped,
            seconds=seconds,
            report=str(reports / "summary.json"),
        )
        if passed and not args.keep and work.resolve() == work and not linked(work):
            try:
                shutil.rmtree(work)
            except OSError as error:
                result["cleanupError"] = str(error)
        if work.exists():
            result["work"] = str(work)
        write_json(reports / "summary.json", result)
        if not args.json:
            status = "Passed" if ok else "Incomplete" if passed else "Failed"
            print(status, f"(worktree, {len(rows)} checks, {tests} unit tests, {skipped} skipped, {seconds}s)")
            print("Report", result["report"])
            if "work" in result:
                print("Kept", result["work"], result.get("cleanupError", ""))
    if not args.json and unmatched:
        print("No specific mapping, included all Python suites:", *unmatched)
    if not args.json and suggested:
        print("Additional checks, not run: python -B -m tests", *sorted(suggested))
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        if "--json" in sys.argv:
            raise ValueError(message)
        super().error(message)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("checks", nargs="*", help="check IDs or unit groups, e.g. cli.locations studio core")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="show checks and requirements without writing")
    mode.add_argument(
        "--find", metavar="TEXT", help="search source text, file names, check IDs and cases without running"
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--for", dest="files", nargs="+", metavar="PATH", help="select fast checks by changed path")
    scope.add_argument("--changed", nargs="?", const="HEAD", metavar="REF", help="select by Git diff, default HEAD")
    parser.add_argument("--jobs", "-j", type=int, default=4, help="parallel compiler jobs per build")
    parser.add_argument("--json", action="store_true", help="print one JSON document")
    parser.add_argument("--keep", action="store_true", help="retain temporary work after success")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.find is not None and (not args.find.strip() or args.files or args.changed is not None or args.checks):
        parser.error("Use --find TEXT separately")
    result = evaluate(args)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    if "--json" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        if "--json" in sys.argv:
            print(json.dumps({"ok": False, "error": str(error)}))
        else:
            print(error, file=sys.stderr)
        sys.exit(2)
