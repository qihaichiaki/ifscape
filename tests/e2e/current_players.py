"""Exercise current release ZIPs. Use isolated_desktop.py for native runs."""

import argparse
from pathlib import Path
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.e2e import retail, retail_route
from tests.support.host import ROOT, require
from tests.support.package_support import extract
from toolchain.build.identity import fingerprint, identify
from toolchain.projects.project import Project, VERSION, read_object, scratch_dir, write_json
from toolchain.workspace.locations import protect_generated


def lamps(dist, reports, host):
    project = Project.load(str(ROOT / "templates/3d"))
    stem = f"{project.id}-{host}"
    manifest = read_object(dist / (stem + ".manifest.json"))
    identity = fingerprint(identify(project))
    require(
        (manifest["project"], manifest["profile"], manifest["platform"], manifest["version"], manifest["identity"])
        == (project.id, "release", host, VERSION, identity),
        "Wrong lamp player or changed sources",
    )
    record = {"identity": identity, "project": project.id, "platform": host, "version": VERSION}
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="lamps-") as tmp:
        tree = Path(tmp)
        folder = tree / stem
        record["archive"] = extract(dist, stem, folder)
        record["boundary"] = retail.check_bytes(folder, project, host)
        context = retail.desktop if host == "windows" else retail.browser
        with context(project, folder, tree, record) as player:
            require(not player.read(), "Expected isolated storage")
            if host == "web":
                before = retail.capture(player, reports, "lamps")
            retail.tap(player, "2")
            player.wait(0.25)
            if host == "web":
                after = retail.capture(player, reports, "lit")
                change = abs(after[313:353, 620:660] - before[313:353, 620:660]).mean()
                require(change > 25, "No visible change at the centre lamp")
                record["lampDelta"] = float(change)
            for key in retail.SHORTCUTS:
                retail.tap(player, key)
            player.close()
            player.start()
            require(not player.read(), "Unexpected developer storage")
            if host == "web":
                fresh = retail.capture(player, reports, "unlit")
                require(
                    abs(fresh[313:353, 620:660] - before[313:353, 620:660]).mean() < 10,
                    "Reopening did not restore the unlit lamp",
                )
            record.update(reopened=True, key="2", shortcuts=list(retail.SHORTCUTS))
    return dict(record, ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-p", "--platform", choices=("windows", "web"), required=True)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    protect_generated(args.reports)
    args.reports.mkdir(parents=True)
    motion = Project.load(str(ROOT / "tests/fixtures/motion"))
    record = {"version": VERSION, "project": motion.id, "platform": args.platform}
    # The first run probes desktop isolation before any native player is launched.
    args.script, args.until = "save.json", 42
    args.expect = ["/progress/presses=1"]
    args.resume_key, args.resume_expect = "SPACE", ["/progress/presses=2"]
    retail_route.run(args, motion, record)
    write_json(args.reports / "motion.json", dict(record, ok=True))
    write_json(args.reports / "lamps.json", lamps(args.dist, args.reports, args.platform))
    print(f"{args.platform}: both ordinary players, real input, save, load and reopen verified")


if __name__ == "__main__":
    main()
