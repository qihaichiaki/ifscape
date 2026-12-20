"""Prepare an editable biped collision rig without changing the model or the game."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem
from toolchain.workspace.workspace import guard


def register(actions):
    p = actions.add_parser(
        "ragdoll",
        allow_abbrev=False,
        help="Fit a biped physics profile to a skinned character and measure hinge axes from motion",
    )
    p.add_argument("source", type=Path, help="Self-contained skinned GLB")
    p.add_argument(
        "--map",
        metavar="ROLE=JOINT",
        action="append",
        default=[],
        help="Name a joint explicitly, e.g. left.calf=LeftShin or pelvis=#12. Repeatable",
    )
    p.add_argument(
        "--axis",
        metavar="ROLE=X,Y,Z",
        action="append",
        default=[],
        help="Supply a local positive bend axis, e.g. left.lowerArm=0,0,-1. Repeatable",
    )
    p.add_argument("--clip", action="append", help="Measure a selected clip, repeatable. Defaults to all animations")
    p.add_argument("--mass", type=float, default=70.0, help="Total body mass in kg (default 70)")
    p.add_argument("--out", type=Path, help="New Ragdoll3D JSON profile. Omit for read-only assessment")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def pairs(values, option):
    result = {}
    for value in values:
        role, _, setting = value.partition("=")
        if not role or not setting or role in result:
            raise Problem("ragdoll_option", f"Use --{option} ROLE=VALUE once per role.", value=value)
        if option == "axis":
            try:
                axis = list(map(float, setting.split(",")))
            except ValueError:
                axis = []
            if len(axis) != 3 or not 1.0e-6 <= math.hypot(*axis) < math.inf:
                raise Problem("ragdoll_option", "Use three finite coordinates for a nonzero bend axis.", value=value)
            setting = axis
        result[role] = setting
    return result


def dispatch(args):
    source = guard(args.source)
    if not source.is_file():
        raise Problem("missing_source", "Missing character GLB.", file=str(source))
    if source.suffix.lower() != ".glb":
        raise Problem("bad_model", "Embed the skinned character and animations in a GLB.", file=str(source))
    output = guard(args.out) if args.out else None
    if output and (output.suffix.lower() != ".json" or output.exists() or output.is_symlink()):
        raise Problem("ragdoll_output", "Choose a new JSON path.", file=str(output))
    if not 1 <= args.mass <= 10000:
        raise Problem("ragdoll_option", "Expected total mass in 1..10000 kg.")
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .ragdoll_fit import analyze
    except ImportError as exc:
        raise Problem("missing_tools", "Fitting collision shapes requires the NumPy art tools.") from exc
    digest = sha256(source)
    result = analyze(source, args.clip, pairs(args.map, "map"), pairs(args.axis, "axis"), args.mass)
    if sha256(guard(source)) != digest:
        raise Problem("changed", "The character changed during fitting. Run again.")
    if output:
        encoded = json.dumps(result["profile"], ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        guard(output).parent.mkdir(parents=True, exist_ok=True)
        try:
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
        except FileExistsError as exc:
            raise Problem("ragdoll_output", "The profile destination already exists.", file=str(output)) from exc
        result.update(file=str(output), sha256=sha256(output))
    return {**result, "source": str(source), "sourceSha256": digest}
