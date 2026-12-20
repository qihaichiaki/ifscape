"""Prepare disposable trusted-project copies without bundled builds, saves or prior feedback."""
from __future__ import annotations

import argparse
from pathlib import Path

from browser import cli, require, write_json
from apps.studio.examples import copy_game
from toolchain.build.identity import identify
from toolchain.projects.project import Project, read_object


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


def build_web(project, work, reuse=False, *, jobs=10):
    folder = work / "build" / project.workspace / "web-dev"
    cli(
        "build", project.path, "-p", "web", "--dev", "--build-dir", folder, *(["--no-build"] if reuse else ["-j", jobs])
    )
    return folder


def build_player(project, work, target, *, jobs):
    if target == "web":
        return build_web(project, work, jobs=jobs)
    # Leave room for MSVC's generated object paths under nested worktrees.
    folder = work / ("windows-" + project.copy_id)
    cli("build", project.path, "-p", "windows", "--dev", "--build-dir", folder, "-j", jobs)
    return folder


def require_placements(state, count):
    """One authored stream, possibly drawn through several primitives and LODs."""
    stage = state["runtime"]["resources"]["gpu"]["stage"]
    values = stage["placements"]
    if "placementStreams" in stage:
        # Direct3D counts candidate slots per primitive, then GPU-visible slots.
        candidates = stage["placementCandidates"]
        require(stage["placementStreams"] == 1 and candidates >= count and candidates % count == 0, stage)
        require(0 < values <= candidates and stage["visibleDraws"] > 0, stage)
    else:
        require(values["count"] == count and values["gpuBytes"] == count * 64 and values["draws"] > 0, values)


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
