"""Build reusable Lua hosts on a developer machine, never on a creator's first launch."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from toolchain.build import identity, lua_players
from toolchain.build.build import build_lock, build_project
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, Project, ROOT, new_project, read_object, write_json
from toolchain.workspace import locations, workspace


def _project(folder):
    source = folder / "source"
    if not source.exists():
        new_project(str(source), "basic3d", "ifscape_lua", "Ifscape Lua")
    project = Project.load(str(source))
    if (
        project.id != "ifscape_lua"
        or not project.game.get("script")
        or (source / "src").exists()
        or (source / "assets/icon.ico").exists()
    ):
        raise ValueError(f"Unexpected Lua host project. Choose a fresh --work directory: {source}")
    return project


def _assemble(folder, work, platform, jobs):
    meta = lua_players.describe(ROOT)
    project = _project(work)
    files = {}
    for target, programs in lua_players.PROGRAMS.items():
        if platform not in ("all", target):
            continue
        for profile in lua_players.PROFILES:
            print(f"Building {target} {profile}", flush=True)
            directory = work / f"{target}-{profile}"
            build_project(project, directory, target, jobs=jobs, dev=profile == "dev", release=profile == "release")
            receipt = read_object(directory / ".ifscape-identity.json")
            if (
                receipt["versions"]["engineSha256"] != meta["engineSha256"]
                or "luaPlayer" in receipt
                or receipt["profile"] != profile
                or receipt["versions"]["codeSha256"] != identity.fingerprint({})
            ):
                raise ValueError(f"Unexpected Lua host identity in {directory}")
            for name in programs:
                source = project.id + ".exe" if target == "windows" else name
                key = f"{target}/{profile}/{name}"
                path = folder / key
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(directory / "bin" / source, path)
                files[key] = receipt["program"][source]
    write_json(folder / "index.json", {**meta, "platform": platform, "files": files})
    lua_players.verify(folder / "index.json", ROOT)


def generate(dest, work, platform, jobs):
    if sys.platform != "win32" or lua_players.installed() is not None or jobs < 1:
        raise ValueError("Use a Windows source checkout and a positive --jobs value.")
    guard = workspace.policy().guard_project
    dest, work = guard(dest), guard(work)
    locations.protect_generated(dest, work)
    if (
        dest.exists()
        or locations.overlap(dest, work)
        or any(locations.linked(p) for base in (dest, work) for p in (base, *base.parents))
    ):
        raise ValueError("Choose a new destination and a separate, unlinked build cache.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with build_lock(work), tempfile.TemporaryDirectory(prefix=".players-", dir=dest.parent) as tmp:
        folder = Path(tmp) / "players"
        _assemble(folder, work, platform, jobs)
        folder.rename(dest)
    print(f"Verified {dest} (index SHA-256 {sha256(dest / 'index.json')})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, required=True, help="new directory of verified players")
    parser.add_argument("--work", type=Path, help="reusable build cache, defaults to build/.lua-players")
    parser.add_argument("--platform", choices=("windows", "web", "all"), default="all")
    parser.add_argument("-j", "--jobs", type=int, default=3)
    args = parser.parse_args()
    try:
        generate(args.dest, args.work or locations.location("build") / ".lua-players", args.platform, args.jobs)
    except (OSError, ValueError, Problem) as exc:
        parser.exit(1, f"Lua host build failed: {exc}\n")


if __name__ == "__main__":
    main()
