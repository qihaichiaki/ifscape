"""Build and package Ifscape's games locally, or assemble the verified showcase."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain.build.toolchain import ROOT, cmake
from toolchain.build.package import inventory, package, publish, sha256
from toolchain.workspace.locations import location, protect_generated
from toolchain.projects.project import VERSION, Problem, Project, build, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate

GAMES = ("tide", "vale")
PLATFORMS = ("windows", "web")
ART = ROOT / "scripts/showcase"


def summary(info):
    return {k: info[k] for k in ("project", "platform", "files", "bytes", "sha256")}


def ready(path):
    return not path.exists() or not any(path.iterdir())


def revision():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def build_examples(args):
    """Produce automation and co-creation builds for the regression suite."""
    projects = [Project.load(str(ROOT / "examples" / name)) for name in ("skyway", "tidal")]
    report = {"version": VERSION, "revision": revision(), "packages": {}, "validation": {}}
    for game in projects:
        result = validate(game)
        if not result["ok"]:
            raise Problem("validation", game.id, issues=result["issues"])
        report["validation"][game.id] = result
        if args.fresh and not ready(args.work / game.id):
            raise Problem("nonempty", "Use --work without existing example build directories.")
    for game in projects:
        for host in PLATFORMS:
            for dev in (False, True):
                location = args.work / game.id / (host + ("-dev" if dev else ""))
                stem = game.id + ("-dev-" if dev else "-") + host
                empty = ready(location)
                print("Building", stem, flush=True)
                start = time.perf_counter()
                binary = build(game, host, location, clean=False, no_build=False, quiet=True, jobs=args.jobs, dev=dev)
                seconds = round(time.perf_counter() - start, 3)
                archive = package(game, host, binary, args.dest, dev=dev, test_host=not dev)
                report["packages"][stem] = {**summary(archive), "dev": dev, "emptyBuildDirectory": empty,
                                            "buildSeconds": seconds}
    report.update(ok=True, finishedUtc=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    write_json(args.reports / "examples/build.json", report)


def build_games(args):
    """Record actual build conditions. --fresh refuses a nonempty target."""
    if args.fresh and not ready(args.work):
        raise Problem("nonempty", "Use --work with a new or empty build directory for a fresh build.")
    report = {"version": VERSION, "builds": [], "launcher": {}, "revision": revision()}
    for name in GAMES:
        game = Project.load(str(ROOT / "examples" / name))
        review = validate(game)
        if not review["ok"]:
            raise Problem("validation", name, issues=review["issues"])
        for platform in PLATFORMS:
            location = args.work / game.id / platform
            empty = ready(location)
            print(f"Building {game.id} / {platform} ...", flush=True)
            start = time.perf_counter()
            binary = build(game, platform, location, clean=False, no_build=False, quiet=True, jobs=args.jobs,
                           tests=platform == "windows")
            seconds = round(time.perf_counter() - start, 3)
            entry = {**summary(package(game, platform, binary, args.dest, test_host=True)),
                     "emptyBuildDirectory": empty, "buildSeconds": seconds, "validation": review}
            if platform == "windows":
                result = subprocess.run([str(location / "core_tests.exe")], capture_output=True, check=True)
                entry["core"] = json.loads(result.stdout)
                if not entry["core"]["ok"]:
                    raise Problem("core", "Core tests failed.")
                entry["coreDiagnostics"] = result.stderr.decode("utf-8", "replace").splitlines()
            report["builds"].append(entry)
            print(f"  {seconds}s  {entry['bytes']} bytes  {entry['sha256'][:12]}", flush=True)
    directory = args.work / "launcher"
    empty = ready(directory)
    cmake(directory, "windows", ["-DIFSCAPE_LAUNCHER_ONLY=ON"], args.jobs)
    launcher = directory / "Ifscape.exe"
    report["launcher"] = {"emptyBuildDirectory": empty, "sha256": sha256(launcher), "bytes": launcher.stat().st_size}
    report["finishedUtc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(args.reports / "build.json", report)


def build_players(args):
    """Keep the ten automation ZIPs local. Release builds share only their input identities."""
    if args.lumen is None or args.hosts is None or args.dest == args.hosts:
        raise Problem("usage", "Use --lumen <copy> --hosts <test ZIPs> and a separate --dest.")
    projects = [Project.load(str(ROOT / "examples" / k)) for k in (*GAMES, "skyway", "tidal")]
    projects.append(Project.load(str(args.lumen)))
    if projects[-1].id != "lumenrelay":
        raise Problem("wrong_project", "Expected an independent LumenRelay copy.")
    record = {"version": VERSION, "revision": revision(), "packages": {}, "hosts": {}, "hostPrograms": {}}
    for game in projects:
        for host in PLATFORMS:
            stem = game.id + "-" + host
            location = args.work / game.id / (host + "-release")
            if args.fresh and not ready(location):
                raise Problem("nonempty", f"Use a fresh release build for {stem}.")
            manifest = read_object(args.hosts / (stem + ".manifest.json"))
            if (manifest["profile"] != "test" or manifest["version"] != VERSION or
                    sha256(args.hosts / (stem + ".zip")) != manifest["sha256"]):
                raise Problem("changed_package", f"Expected a matching test host for {stem}.")
            record["hosts"][stem] = manifest["sha256"]
            targets = [game.id + ".exe"] if host == "windows" else ["game.js", "game.wasm"]
            record["hostPrograms"][stem] = {k: manifest["files"][k]["sha256"] for k in targets}
            print("Building release", stem, flush=True)
            started, empty = time.perf_counter(), ready(location)
            binary = build(game, host, location, clean=False, no_build=False, quiet=True, jobs=args.jobs, release=True)
            item = package(game, host, binary, args.dest)
            if item["identity"] != manifest["identity"]:
                raise Problem("stale_build", f"Test and release builds must share the same inputs for {stem}.")
            record["packages"][stem] = {**summary(item), "profile": item["profile"], "identity": item["identity"],
                "manifestSha256": sha256(Path(item["manifest"])), "emptyBuildDirectory": empty,
                "buildSeconds": round(time.perf_counter() - started, 3)}
            if game.id in ("skyway", "tidal"):
                name = game.id + "-dev-" + host
                dev = package(game, host, args.work / game.id / (host + "-dev") / "bin", args.dest, dev=True)
                if dev["identity"] != item["identity"] or dev["sha256"] != sha256(args.hosts / (name + ".zip")):
                    raise Problem("changed_package", f"Development bytes differ from {name}.")
                record["packages"][name] = {**summary(dev), "profile": dev["profile"], "identity": dev["identity"],
                                               "manifestSha256": sha256(Path(dev["manifest"]))}
    write_json(args.reports / "players.json", {**record, "ok": True})


def collect(args):
    """Use the two real frame captures checked during the acceptance run as cover art."""
    checks = read_object(args.reports / "games.json")
    retail = read_object(args.reports / "retail.json")
    if not checks["ok"] or not retail["ok"]:
        raise Problem("unverified", "Finish tests/integration/acceptance.py before packaging the showcase.")
    albums = []
    for platform in PLATFORMS:
        with tempfile.TemporaryDirectory(prefix="showcase-", dir=scratch_dir()) as temp:
            root = Path(temp)
            (root / "covers").mkdir()
            for game in GAMES:
                stem = f"{game}-{platform}"
                package_folder = args.dest / stem
                manifest = read_object(args.dest / (stem + ".manifest.json"))
                data = checks["packages"][stem]
                verified = retail["packages"][stem]
                if (manifest["files"] != inventory(package_folder) or manifest["profile"] != "release" or
                        verified["hostSha256"] != data["sha256"] or verified["sha256"] != manifest["sha256"] or
                        sha256(args.dest / (stem + ".zip")) != manifest["sha256"]):
                    raise Problem("changed_package", f"Rerun acceptance for {stem}.")
                shutil.copytree(package_folder, root / game)
                cover = args.reports / "screenshots" / platform / (game + "_vista.png")
                if sha256(cover) != data["captures"][cover.stem]["sha256"]:
                    raise Problem("capture", f"Cover differs from the tested frame: {cover}")
                shutil.copyfile(cover, root / "covers" / cover.name)
            shutil.copyfile(ART / "PLAY.md", root / "PLAY.md")
            if platform == "windows":
                exe = args.work / "launcher/Ifscape.exe"
                if sha256(exe) != read_object(args.reports / "build.json")["launcher"]["sha256"]:
                    raise Problem("changed_launcher", "Rebuild the launcher.")
                shutil.copyfile(exe, root / "Ifscape.exe")
            else:
                page = (ART / "index.html").read_text(encoding="utf-8")
                (root / "index.html").write_text(page.replace("@VERSION@", VERSION), encoding="utf-8", newline="\n")
            stem = f"Ifscape-v{VERSION}-{platform.capitalize()}"
            record = publish("ifscape", platform, root, args.dest, stem)
            albums.append({**summary(record), "archive": stem + ".zip"})
            print(record["archive"], flush=True)
    write_json(args.reports / "bundles.json", {"version": VERSION, "releases": albums})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "examples", "players", "collect"))
    parser.add_argument("--work", type=Path, default=location("build") / f"release-{VERSION}")
    parser.add_argument("--dest", type=Path, help="Separate host directory for build/examples, release directory for players/collect")
    parser.add_argument("--hosts", type=Path, help="Verified directory of automation and co-creation ZIPs")
    parser.add_argument("--lumen", type=Path, help="External LumenRelay source copy")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--reports", type=Path, default=location("reports") / "local/release")
    parser.add_argument("--fresh", action="store_true", help="require an empty work directory")
    args = parser.parse_args()
    if not args.dest:
        args.dest = (location("dist") / ("v" + VERSION) if args.action in ("players", "collect")
                     else location("build") / "test-hosts")
    for key in ("work", "dest", "reports"):
        setattr(args, key, getattr(args, key).resolve())
    protect_generated(args.work, args.dest, args.reports)
    if args.jobs < 1:
        parser.error("expected a positive job count")
    if args.action == "build":
        build_games(args)
    elif args.action == "examples":
        build_examples(args)
    elif args.action == "players":
        if args.hosts:
            args.hosts = args.hosts.resolve()
        build_players(args)
    else:
        collect(args)


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        print(json.dumps({"ok": False, "message": str(e), "code": e.code, **e.details}, ensure_ascii=True),
              file=sys.stderr)
        raise SystemExit(1)
