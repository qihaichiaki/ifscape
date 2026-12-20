"""Inspect a character or create a switchable locomotion prefab beside its existing GLB."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Callable

from toolchain.build.package import sha256
from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Problem, Project, read_object
from toolchain.workspace.workspace import guard_project
from .ragdoll import pairs

GRAPH = ROOT / "templates/locomotion/assets/actor.graph.json"


def register(actions):
    p = actions.add_parser("actor", allow_abbrev=False, help="Fit a playable biped to a project GLB and its actions")
    p.add_argument("project", help="Project path or name")
    p.add_argument("model", help="Project-relative assets/*.glb with embedded textures and animations")
    p.add_argument("--idle", required=True, help="Stationary idle clip")
    p.add_argument("--clip", action="append", required=True, help="Forward walk/run cycle. Repeat for 2..63 speeds")
    p.add_argument("--jump", required=True, help="Airborne pose or airborne loop, without takeoff or landing")
    p.add_argument("--jab", help="Optional one-shot upper body attack")
    p.add_argument("--jab-root", help="Upper-body layer root by unique joint name or #index. Requires --jab")
    p.add_argument(
        "--rise", action="append", default=[], help="Get-up clip. Enables hit physics. Repeat for alternatives"
    )
    p.add_argument("--map", action="append", default=[], metavar="ROLE=JOINT", help="Resolve a joint name or #index")
    p.add_argument(
        "--axis", action="append", default=[], metavar="ROLE=X,Y,Z", help="Override a local bend axis for hits"
    )
    p.add_argument("--hide", action="append", default=[], metavar="NODE", help="Hide a glTF subtree, repeatable")
    p.add_argument("--clearance", type=float, default=0.011, help="Foot contact height tolerance in metres")
    p.add_argument("--out", help="New assets/ directory for generated JSON files. Omit to inspect without writing")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def asset(project, name, *, output=False):
    parts = name.split("/")
    if (
        len(parts) < 2
        or parts[0] != "assets"
        or any(
            not p
            or p.startswith(".")
            or p.endswith((" ", "."))
            or os.path.isreserved(p)
            or p.casefold() in {"userdata", "feedback", "__pycache__"}
            or any(c in p for c in '<>:"\\|?*\0')
            for p in parts
        )
        or len((name + ("/actor.ragdoll.json" if output else "")).encode("utf-8")) > 240
        or (not output and not name.endswith(".glb"))
    ):
        raise Problem("actor_path", "Use a portable project-relative assets/ path.", path=name)
    path = guard_project(project.path / name)
    if path.resolve().relative_to(project.path).as_posix() != name:
        raise Problem("actor_path", "Use the canonical project path, including case.", path=name)
    if output and (path.exists() or path.is_symlink()):
        raise Problem("exists", "Choose a new directory. Actor generation never updates existing files.", path=name)
    if not output and not path.is_file():
        raise Problem("missing_source", "Character GLB is missing.", path=name)
    return path


@dataclass(frozen=True)
class Draft:
    """The CLI and the Studio trial player publish exactly the bytes that were reviewed."""

    report: dict
    contents: dict[str, bytes]
    destination: Path | None
    check: Callable[[], None]

    def publish(self):
        if self.destination is None:
            raise Problem("actor_path", "Choose an output directory before publishing.")
        publish(self.destination, self.contents, self.check)
        return {**self.report, "written": True}


def publish(dest, contents, check):
    def create(folder):
        folder.mkdir()
        for name, value in contents.items():
            with (folder / name).open("xb") as stream:
                stream.write(value)

    try:
        guard_project(dest.parent).mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".ifscape-actor-") as temp:
                draft = Path(temp) / "draft"
                create(draft)
                check()
                draft.rename(dest)  # Atomic no-replace on Windows.
        else:
            check()
            create(dest)
    except FileExistsError as exc:
        raise Problem("exists", "Choose a new directory for the actor.", path=str(dest)) from exc


def prepare(project: Project, args) -> Draft:
    src = asset(project, args.model)
    folder = args.out if args.out is not None else f"assets/actors/{src.stem}"
    dest = asset(project, folder, output=True) if args.out is not None else None
    if not 2 <= len(args.clip) <= 63 or len(args.rise) > 16 or not 0 < args.clearance <= 1:
        raise Problem("actor_option", "Choose 2..63 cycles, up to 16 recoveries and a clearance in (0,1].")
    if args.axis and not args.rise:
        raise Problem("actor_option", "--axis requires a recovery clip supplied with --rise.")
    if args.jab_root is not None and not args.jab:
        raise Problem("actor_option", "--jab-root requires an upper-body action supplied with --jab.")
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .actor_fit import assemble
    except ImportError as exc:
        raise Problem("missing_tools", "Actor fitting requires the NumPy art tools.") from exc

    digest = sha256(src)
    graph = read_object(GRAPH)
    config = project.game.get("config")
    motion = config.get("motion") if isinstance(config, dict) else None
    controller = motion if isinstance(motion, dict) else {}
    files, evidence = assemble(args, src, folder, graph, pairs(args.map, "map"), pairs(args.axis, "axis"), controller)

    def check():
        if dest:
            asset(project, folder, output=True)
        if sha256(asset(project, args.model)) != digest:
            raise Problem("changed", "Character model changed during fitting. Run again.")

    check()
    report = {
        "schema": "ifscape.actor/1",
        "project": project.id,
        "source": args.model,
        "sourceSha256": digest,
        "written": False,
        "entry": f"{folder}/actor.prefab.json",
        "files": [f"{folder}/{key}" for key in files],
        "prefab": files["actor.prefab.json"],
        **evidence,
    }
    contents = {
        file: (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
        for file, data in files.items()
    }
    return Draft(report, contents, dest, check)


def dispatch(args):
    draft = prepare(Project.load(args.project), args)
    return draft.publish() if args.out is not None else draft.report
