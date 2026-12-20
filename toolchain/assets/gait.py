"""Generate a reusable motion profile and keep contact diagnostics separate from runtime data."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem
from toolchain.workspace.workspace import guard


def register(actions):
    parser = actions.add_parser(
        "gait", allow_abbrev=False, help="Measure alternating foot contacts in GLB walk/run cycles"
    )
    parser.add_argument("source", type=Path, help="Self-contained GLB with in-place clips or baked root motion")
    parser.add_argument("--left", required=True, help="Left contact name or #index, usually a toe or ball joint")
    parser.add_argument("--right", required=True, help="Right contact name or #index")
    parser.add_argument("--clip", action="append", required=True, help="Single-stride loop, repeat for more speeds")
    parser.add_argument("--idle", help="Optional idle clip for zero speed")
    parser.add_argument(
        "--pace",
        choices=("auto", "support"),
        default="auto",
        help="Use authored travel when present (auto) or fit speed to the planted feet (support)",
    )
    parser.add_argument(
        "--clearance", type=float, default=0.011, help="Low-foot height tolerance in meters (default 0.011)"
    )
    parser.add_argument("--out", type=Path, help="New JSON motion profile. Omit to inspect only")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def dispatch(args):
    source = guard(args.source)
    if not source.is_file():
        raise Problem("missing_source", "Gait input is missing.", file=str(source))
    if source.suffix.lower() != ".glb":
        raise Problem("bad_model", "Use a self-contained GLB for gait analysis.")
    clips = [*args.clip, *([args.idle] if args.idle is not None else [])]
    feet = [args.left, args.right]
    if any(not name or len(name.encode("utf-8")) > 256 or "\0" in name for name in clips + feet):
        raise Problem("gait", "Choose node and clip names of 1..256 bytes.")
    if len(clips) > 64 or len(clips) != len(set(clips)) or args.left == args.right:
        raise Problem("gait", "Choose two different feet and up to 64 unique clips.")
    if not 0 < args.clearance <= 1:
        raise Problem("gait", "Choose a positive clearance of at most one meter.")
    output = guard(args.out) if args.out else None
    if output and (output.suffix.lower() != ".json" or output.exists() or output.is_symlink()):
        raise Problem("gait_output", "Choose a new JSON path for the motion profile.", file=str(output))
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .gait_analysis import analyze
    except ImportError as exc:
        raise Problem("missing_tools", "Gait analysis requires the NumPy art tools.") from exc
    digest = sha256(source)
    result = analyze(source, feet, args.clip, args.idle, args.clearance, args.pace)
    if sha256(guard(source)) != digest:
        raise Problem("changed", "The motion source changed during analysis. Run again.")
    if output:
        encoded = json.dumps(result["profile"], ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        guard(output).parent.mkdir(parents=True, exist_ok=True)
        try:
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
        except FileExistsError as exc:
            raise Problem("gait_output", "The profile destination already exists.", file=str(output)) from exc
        result.update(file=str(output), sha256=sha256(output))
    return {**result, "source": str(source), "sourceSha256": digest}
