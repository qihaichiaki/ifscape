"""Build both real player profiles for the current release exercises."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.evidence import PLATFORMS, require
from toolchain.build.identity import fingerprint, identify
from toolchain.build.package import package, sha256
from toolchain.projects.project import ROOT, VERSION, Problem, Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.workspace.locations import linked, overlap, protect_generated

# Stable roles in this exercise, independent of the projects in the user's library.
PROJECTS = {"motion_probe": "tests/fixtures/motion", "starter3d": "templates/3d"}
PROFILES = ("release", "dev")


def players():
    for name in PROJECTS:
        for host in PLATFORMS:
            for profile in PROFILES:
                stem = f"{name}-dev-{host}" if profile == "dev" else f"{name}-{host}"
                yield stem, name, host, profile


def projects():
    for name, relative in PROJECTS.items():
        path = ROOT / relative
        require(path.resolve() == path and path.is_dir(), f"Missing or redirected project: {relative}")
        game = Project.load(str(path))
        require(game.id == name and validate(game)["ok"], f"Invalid release exercise: {relative}")
        yield game


def build_players(work, dest, reports, jobs, revision):
    for path in (work, dest, reports):
        protect_generated(path)
        require(path.resolve() == path and not linked(path), f"Redirected output: {path}")
    require(
        not overlap(work, dest) and not overlap(work, reports) and not overlap(dest, reports),
        "Keep builds, distribution and reports separate",
    )
    require(not work.exists() and not (reports / "players.json").exists(), "Choose new work and player report paths")
    games = {p.id: p for p in projects()}
    identities = {k: fingerprint(identify(v)) for k, v in games.items()}
    result = {}
    work.mkdir(parents=True)
    for stem, name, host, profile in players():
        print("Building", stem, flush=True)
        started = time.perf_counter()
        game = games[name]
        dev = profile == "dev"
        binary = build(
            game, host, work / stem, clean=False, no_build=False, quiet=True, jobs=jobs, dev=dev, release=not dev
        )
        info = package(game, host, binary, dest, dev=dev)
        require(info["profile"] == profile and info["identity"] == identities[name], f"Changed inputs: {stem}")
        result[stem] = {k: info[k] for k in ("project", "platform", "profile", "identity", "sha256", "bytes")}
        result[stem].update(
            manifestSha256=sha256(Path(info["manifest"])), buildSeconds=round(time.perf_counter() - started, 3)
        )
    write_json(reports / "players.json", {"version": VERSION, "revision": revision, "packages": result})


def main():
    from scripts.export import git

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "dest", "reports"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    revision = git("rev-parse", "HEAD")
    require(args.jobs > 0 and not git("status", "--porcelain"), "Use a clean checkout and a positive job count")
    require(not args.dest.exists() or not any(args.dest.iterdir()), "Use a new or empty distribution directory")
    build_players(args.work.absolute(), args.dest.absolute(), args.reports.absolute(), args.jobs, revision)


if __name__ == "__main__":
    try:
        main()
    except (OSError, Problem, ValueError) as error:
        raise SystemExit(f"Player build failed: {error}") from error
