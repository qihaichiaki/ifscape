"""Run the public test plan once. Export only portable evidence from the isolated run."""

import argparse
from dataclasses import replace
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.evidence import QUALITY, require
from scripts.studio_evidence import CONTROL_CAPTURES, check_controls, register_captures
from tests.__main__ import execute
from tests.catalog import checks, plan, select
from tests.support.git import revision
from toolchain.build.identity import identify, fingerprint
from toolchain.build.package import sha256, inventory
from toolchain.projects.project import ROOT, VERSION, Project, read_object, write_json
from toolchain.workspace.locations import protect_generated


def tasks(work, logs, jobs):
    catalog = {check.name: check for check in checks(work, logs, jobs)}
    selected, _, _ = select(catalog, ("unit", *QUALITY))
    for check in plan(catalog, selected):
        yield replace(check, args=("--require-all",)) if check.unit else check


def portable(row):
    require(row["ok"] and not row.get("skipped") and not row.get("failed"), f"Incomplete check: {row['id']}")
    result = {key: row[key] for key in ("id", "needs", "source", "seconds", "ok", "exitCode")}
    if row["needs"] == "python":
        require(row["tests"] > 0, "No tests in " + row["id"])
        result.update(tests=row["tests"], skipped=row["skipped"], failed=row["failed"])
    if row["id"] == "tooling":
        require(row["artOnly"], "CLI tests would run twice")
        result["artOnly"] = True
    return dict(result, logSha256=sha256(Path(row["log"])))


def collect(logs, reports, head, rows):
    # Never publish logs, user paths, feedback packets or full private working trees.
    reports.mkdir(parents=True)
    projects = {}
    for name in ("basic3d", "2d"):
        project = Project.load(str(ROOT / "templates" / name))
        projects[name] = {"id": project.id, "identity": fingerprint(identify(project))}
    for step in CONTROL_CAPTURES:
        shutil.copytree(logs / step, reports / "studio" / step)
        register_captures(reports / "studio", step, head)
    check_controls(reports / "studio", projects, head)
    for name in ("templates", "preview", "audio_changes"):
        shutil.copytree(logs / name, reports / name)
    for name in QUALITY:
        if name.startswith("replay."):
            shutil.copyfile(logs / name / "parity.json", reports / (name + ".json"))
    core = read_object(logs / "core.log")
    require(core["ok"] and core["coreTestsRun"] and core["project"] == "starter2d", "Core tests did not run")
    report = {
        "version": VERSION, "revision": head, "controls": projects,
        "core": {k: core[k] for k in ("coreTestsRun", "platform", "profile", "project")},
        "checks": [portable(row) for row in rows],
        "files": inventory(reports),
    }
    write_json(reports / "suite.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    work, logs = args.work / "run", args.work / "logs"
    protect_generated(args.work, args.reports)
    head = revision("HEAD")
    rows = execute(list(tasks(work, logs, args.jobs)), work, logs, quiet=False)
    failed = [row["id"] for row in rows if not row["ok"] or row.get("skipped")]
    require(not failed, f"Failed or skipped checks: {failed}")
    collect(logs, args.reports / "quality", head, rows)


if __name__ == "__main__":
    main()
