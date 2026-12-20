"""Extract planar root motion into standard glTF animation extras."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, scratch_dir
from toolchain.workspace.workspace import guard

FIELD = "ifscapeRootMotion"
KEY_LIMIT = 16384


def register(actions):
    parser = actions.add_parser("root-motion", allow_abbrev=False, help="Separate planar displacement from a GLB pose")
    parser.add_argument("source", type=Path, help="Self-contained animated GLB")
    parser.add_argument("--root", required=True, help="Unique name of the motion root")
    parser.add_argument("--clip", action="append", help="Clip to convert, repeat for more (default all clips)")
    parser.add_argument("--yaw", action="store_true", help="Also extract turning around model Y")
    parser.add_argument(
        "--origin",
        choices=("first", "bind"),
        default="first",
        help="Keep the root's initial XZ, or center each clip at the bind origin",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="Separate GLB with in-place clips and root trajectories"
    )
    parser.add_argument("--replace", metavar="SHA256", help="Only replace a derived GLB matching this previous digest")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def check(data, path, issue):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        issue(path, "expected ifscapeRootMotion version 1")
        return
    if not isinstance(data.get("node"), str) or not data["node"]:
        issue(path + "/node", "expected a motion root name")
    rows = data.get("keys")
    if not isinstance(rows, list) or not 2 <= len(rows) <= KEY_LIMIT:
        issue(path + "/keys", f"expected 2..{KEY_LIMIT} root motion keys")
        return
    previous = -1
    for i, row in enumerate(rows):
        if (
            not isinstance(row, list)
            or len(row) != 4
            or not all(type(v) in (float, int) and abs(v) <= 1e9 for v in row)
        ):
            issue(f"{path}/keys/{i}", "expected bounded [phase, x, z, yawDegrees]")
            return
        if not previous < row[0] <= 1:
            issue(f"{path}/keys/{i}/0", "root motion phases must increase through one cycle")
            return
        previous = row[0]
    if rows[0] != [0, 0, 0, 0] or previous != 1:
        issue(path + "/keys", "root motion must start at the identity at phase zero and end at phase one")


def dispatch(args):
    from . import preflight
    from .blender import _check_destination, _publish

    source, output = guard(args.source), guard(args.out)
    if not source.is_file():
        raise Problem("missing_source", "Root motion input is missing.", file=str(source))
    if source.suffix.lower() != ".glb" or output.suffix.lower() != ".glb":
        raise Problem("bad_model", "Use self-contained GLB files for both input and output.")
    if source == output or (output.exists() and output.samefile(source)):
        raise Problem("original", "Write a separate GLB. The motion source is read-only.")
    if not args.root or args.clip and len(set(args.clip)) != len(args.clip):
        raise Problem("root_motion", "Choose a motion root and unique clip names.")
    _check_destination(output, args.replace)
    digest = sha256(source)
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .root_bake import bake
    except ImportError as exc:
        raise Problem("missing_tools", "Extracting root motion requires the NumPy art tools.") from exc
    with tempfile.TemporaryDirectory(prefix="ifscape-root-", dir=scratch_dir()) as tmp:
        staged = Path(tmp) / "in-place.glb"
        try:
            offsets = bake(source, staged, args.root, args.clip, args.yaw, args.origin)
            result = preflight.inspect(staged)
        except Problem as exc:
            exc.details.update(file=str(source))
            raise
        if sha256(guard(source)) != digest:
            raise Problem("changed", "The motion source changed during generation. Run again.")
        _publish(staged, output, args.replace)
    return {
        **result,
        "file": str(output),
        "source": str(source),
        "sourceSha256": digest,
        "origin": args.origin,
        "startOffsets": offsets,
    }
