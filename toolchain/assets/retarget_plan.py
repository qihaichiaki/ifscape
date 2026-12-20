"""Prepare an editable retarget profile without modifying either GLB."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem
from toolchain.workspace.workspace import guard
from .retarget import name, valid


def register(actions):
    parser = actions.add_parser(
        "retarget-plan",
        allow_abbrev=False,
        help="Match skeletons and check motion coverage before baking a GLB library",
    )
    parser.add_argument("source", type=Path, help="Source rig or animation-only GLB")
    parser.add_argument("target", type=Path, help="Target character GLB")
    parser.add_argument("--root", help="Source motion root name or #index. Defaults to shared root or pelvis")
    parser.add_argument(
        "--map", metavar="SOURCE=TARGET", action="append", default=[], help="Pair by name or #index, repeatable"
    )
    parser.add_argument(
        "--omit", metavar="SOURCE", action="append", default=[], help="Leave a source helper unpaired, repeatable"
    )
    parser.add_argument("--clip", action="append", help="Source clip name, repeatable. Defaults to the entire library")
    parser.add_argument("--prefix", default="", help="Prefix for added clips to avoid name conflicts")
    parser.add_argument(
        "--plant", metavar="CLIP", action="append", help="Fit foot contacts on a selected straight stride, repeatable"
    )
    parser.add_argument(
        "--arm-clearance",
        metavar="CLIP",
        action="append",
        help="Fit forearm and palm clearance to the skinned target on a selected clip, repeatable",
    )
    parser.add_argument("--clearance", type=float, help="Low-foot tolerance for --plant in meters (default 0.011)")
    parser.add_argument(
        "--pace",
        choices=("auto", "support"),
        help="Fit --plant speed to low-foot motion (support) or retain authored travel (auto)",
    )
    parser.add_argument(
        "--soles",
        choices=("joints", "mesh"),
        help="Use joint pivots (default) or sample ankle and toe skin weights for --plant",
    )
    parser.add_argument("--out", type=Path, help="New retarget profile JSON. Omit for read-only inspection")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def dispatch(args):
    source, target = guard(args.source), guard(args.target)
    for p in (source, target):
        if not p.is_file():
            raise Problem("missing_source", "Retarget input is missing.", file=str(p))
        if p.suffix.lower() != ".glb":
            raise Problem("bad_model", "Retarget planning expects two self-contained GLBs.", file=str(p))
    output = guard(args.out) if args.out else None
    if output and (output.suffix.lower() != ".json" or output.exists() or output.is_symlink()):
        raise Problem("retarget_output", "Choose a new JSON path for the profile.", file=str(output))
    overrides = {}
    for value in args.map:
        key, _, joint = value.partition("=")
        valid(name(key) and name(joint) and key not in overrides, "/map", "Use --map SOURCE=TARGET once per joint")
        overrides[key] = joint
    for key in args.omit:
        valid(name(key) and key not in overrides, "/map", "Use either --map or --omit once per source joint")
        overrides[key] = None
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .retarget_analysis import analyze
    except ImportError as exc:
        raise Problem("missing_tools", "Retarget planning requires the NumPy art tools.") from exc

    digests = [sha256(source), sha256(target)]
    result = analyze(
        source,
        target,
        args.clip,
        args.prefix,
        args.root,
        overrides,
        args.plant,
        args.clearance,
        args.pace,
        args.soles,
        args.arm_clearance,
    )
    if [sha256(guard(p)) for p in (source, target)] != digests:
        raise Problem("changed", "A retarget input changed during analysis. Run again.")
    if output:
        encoded = json.dumps(result["profile"], ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        guard(output).parent.mkdir(parents=True, exist_ok=True)
        try:
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
        except FileExistsError as exc:
            raise Problem("retarget_output", "The profile destination already exists.", file=str(output)) from exc
        result.update(file=str(output), sha256=sha256(output))
    return {
        **result,
        "source": str(source),
        "target": str(target),
        "sourceSha256": digests[0],
        "targetSha256": digests[1],
    }
