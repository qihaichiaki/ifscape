"""Prepare disposable trusted-project copies without bundled builds, saves or prior feedback."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from browser import cli, require, write_json
from tools.cli import locations
from tools.cli.identity import identify
from tools.cli.project import Project, read_object


def copy_game(source, dest):
    source = Project.load(str(source))
    locations.protect_generated(dest)
    require(not dest.exists() and not locations.linked(dest), "Choose a new working copy directory")
    dest.mkdir(parents=True)
    for name in ("game.json", "assets", "scenes", "src", "tests"):
        path = source.path / name
        if path.exists():
            require(not locations.linked(path), path.name)
            if path.is_dir():
                require(not any(map(locations.linked, path.rglob("*"))), "Use a self-contained source copy")
                shutil.copytree(path, dest / name)
            else:
                shutil.copy2(path, dest / name)
    copy = Project.load(str(dest))
    require(identify(source) == identify(copy), "Content changed when copying the game")
    return copy


def prepare(source, work, name):
    root = work / name
    metadata = root / "fixture.json"
    if metadata.is_file():
        project = Project.load(str(root / "game"))
        original = Project.load(str(source))
        require(read_object(metadata) == {"copy": project.copy_id, "source": original.copy_id}
                and identify(original) == identify(project), "Use a fresh test directory for a new source version")
        return project
    require(not root.exists(), "Choose a new test directory")
    project = copy_game(source, root / "game")
    write_json(metadata, {"copy": project.copy_id, "source": Project.load(str(source)).copy_id})
    return project


def build_web(project, work, reuse=False):
    folder = work / "build" / project.workspace / "web-dev"
    cli("build", project.path, "-p", "web", "--dev", "--build-dir", folder,
        *(["--no-build"] if reuse else ["-j", 10]))
    return folder


def arguments(title):
    parser = argparse.ArgumentParser(description=title)
    parser.add_argument("--work", type=Path, required=True, help="New task-specific scratch directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--skyway", type=Path, required=True)
    parser.add_argument("--ash", type=Path, required=True)
    parser.add_argument("--reuse", action="store_true")
    return parser


if __name__ == "__main__":
    args = arguments(__doc__).parse_args()
    for game in ("skyway", "ash"):
        project = prepare(getattr(args, game), args.work, game)
        print(build_web(project, args.work, args.reuse), flush=True)
