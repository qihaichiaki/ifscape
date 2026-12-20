"""Create and inspect a separate level of detail for a static or skinned GLB."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import struct
import sys
import tempfile

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, scratch_dir
from toolchain.workspace.workspace import guard

from . import preflight
from .models import _metadata
from .preflight_data import Streams, require


def register(actions):
    parser = actions.add_parser(
        "lod", allow_abbrev=False, help="Reduce GLB geometry while retaining skin, clips and seams"
    )
    parser.add_argument("source", type=Path, help="Self-contained .glb with indexed triangles")
    parser.add_argument(
        "--ratio", type=float, default=0.5, help="Desired fraction of triangles per primitive (default 0.5)"
    )
    parser.add_argument(
        "--error", type=float, default=0.008, help="Quadric error limit relative to local extent (default 0.008)"
    )
    parser.add_argument(
        "--max-deviation", type=float, help="Reject if a mesh-local surface sample exceeds this distance"
    )
    parser.add_argument("--clip", action="append", default=[], help="Check animated geometry. Repeat for other clips")
    parser.add_argument("--samples", type=int, help="Poses per clip, including the endpoints (default 5)")
    parser.add_argument(
        "--max-pose-deviation", type=float, help="Reject if an animated sample exceeds this model-space distance"
    )
    parser.add_argument("--out", type=Path, help="New .glb for this level, omit to preview")
    parser.add_argument("--replace", metavar="SHA256", help="Only replace a derived GLB matching this previous digest")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _generate(source, staged, args):
    import numpy as np
    from .lod_error import measure
    from .lod_glb import geometry, write
    from .lod_reduce import simplify

    doc, size = _metadata(source)
    for mesh in doc["meshes"]:
        for p in mesh["primitives"]:
            extras = p.get("extras")
            require(
                not isinstance(extras, dict) or "ifscapeClusters" not in extras,
                "/meshes",
                "Build a distance LOD from the original GLB before baking cluster data.",
            )
    streams = Streams(doc, source.read_bytes())
    require(
        streams.start == 28 + struct.unpack_from("<I", streams.data, 12)[0]
        and streams.start + size == len(streams.data),
        "/buffers",
        "Export a standard GLB with JSON and BIN chunks only",
    )
    for i, view in enumerate(streams.views):
        extensions = view.get("extensions", {})
        require(
            isinstance(extensions, dict)
            and not {"EXT_meshopt_compression", "KHR_meshopt_compression"}.intersection(extensions),
            f"/bufferViews/{i}",
            "Export without mesh compression",
        )
    edits = []
    details = []
    poses = None
    if args.clip:
        from .lod_pose import PoseChecks

        poses = PoseChecks(source, streams, args)
    for mesh_index, mesh in enumerate(doc["meshes"]):
        for index, primitive in enumerate(mesh["primitives"]):
            path = f"/meshes/{mesh_index}/primitives/{index}"
            attrs, morphs, source_faces, fields, indices = geometry(streams, primitive, path)
            faces, mapping, stats = simplify(attrs, source_faces, morphs, args.ratio, args.error)
            metrics = measure(attrs["POSITION"], source_faces, faces, mapping)
            if args.max_deviation is not None and metrics["samplePeak"] > args.max_deviation:
                raise Problem(
                    "lod_deviation",
                    "Surface samples exceed --max-deviation. Raise --ratio or lower --error.",
                    path=path,
                    limit=args.max_deviation,
                    **metrics,
                )
            if poses:
                poses.visit(mesh_index, index, primitive, attrs, morphs, source_faces, faces, mapping)
            count = len(attrs["POSITION"])
            retained = count
            if len(faces) < len(source_faces):
                rows, renumbered = np.unique(faces.ravel(), return_inverse=True)
                retained = len(rows)
                edits.extend((group, name, array[rows]) for group, name, array in fields)
                # Unindexed triangles have no interior edges and cannot reach this branch.
                edits.append((primitive, "indices", renumbered.reshape(-1, 1).astype(indices.dtype)))
            details.append(
                dict(
                    mesh=mesh_index,
                    primitive=index,
                    sourceTriangles=len(source_faces),
                    triangles=len(faces),
                    sourceVertices=count,
                    vertices=retained,
                    ratio=len(faces) / len(source_faces),
                    goalReached=len(faces) <= stats["targetTriangles"] and len(faces) < len(source_faces),
                    **stats,
                    **metrics,
                )
            )
    clips = poses.reports() if poses else []
    write(streams, edits, staged)
    totals = {
        k: sum(d[k] for d in details)
        for k in ("sourceTriangles", "triangles", "sourceVertices", "vertices", "sampleCount")
    }
    return dict(
        **totals,
        primitives=details,
        clips=clips,
        requestedRatio=args.ratio,
        errorLimit=args.error,
        ratio=totals["triangles"] / totals["sourceTriangles"],
        goalReached=all(d["goalReached"] for d in details),
        samplePeak=max(d["samplePeak"] for d in details),
        sampleRms=math.sqrt(sum(d["sampleRms"] ** 2 * d["sampleCount"] for d in details) / totals["sampleCount"]),
    )


def dispatch(args):
    from .blender import _check_destination, _publish

    source = guard(args.source)
    output = guard(args.out) if args.out else None
    if not source.is_file() or source.suffix.lower() != ".glb" or output and output.suffix.lower() != ".glb":
        raise Problem("bad_model", "Use self-contained GLB files for both input and output.")
    if output and (output == source or output.exists() and output.samefile(source)):
        raise Problem("original", "Write a separate GLB. The detail source is read-only.")
    if args.replace is not None and not output:
        raise Problem("lod_output", "Choose --out before --replace.")
    if not 0 < args.ratio < 1 or not 0 <= args.error <= 1:
        raise Problem("lod_parameters", "Use a ratio strictly between 0 and 1 and an error from 0 to 1.")
    if args.max_deviation is not None and (not math.isfinite(args.max_deviation) or args.max_deviation < 0):
        raise Problem("lod_parameters", "Use a finite nonnegative --max-deviation.")
    if not args.clip and (args.max_pose_deviation is not None or args.samples is not None):
        raise Problem("lod_parameters", "Use --clip for animation-space checks.")
    if args.max_pose_deviation is not None and (
        not math.isfinite(args.max_pose_deviation) or args.max_pose_deviation < 0
    ):
        raise Problem("lod_parameters", "Use a finite nonnegative --max-pose-deviation.")
    if len(set(args.clip)) != len(args.clip) or args.samples is not None and not 2 <= args.samples <= 256:
        raise Problem("lod_parameters", "Choose unique --clip names and 2..256 --samples.")
    if output:
        _check_destination(output, args.replace)
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    digest = sha256(source)
    before = preflight.inspect(source)
    with tempfile.TemporaryDirectory(prefix="ifscape-lod-", dir=scratch_dir()) as tmp:
        staged = Path(tmp) / "level.glb"
        try:
            result = _generate(source, staged, args)
            after = preflight.inspect(staged)
        except ImportError as exc:
            raise Problem("missing_tools", "Geometry reduction requires the NumPy art tools.") from exc
        except Problem as exc:
            exc.details.update(file=str(source))
            raise
        if sha256(guard(source)) != digest:
            raise Problem("changed", "The source changed during reduction. Run again.")
        warnings = list(after["warnings"])
        if not result["goalReached"]:
            warnings.append(dict(message="Protected geometry or error limits prevented one or more primitive targets."))
        result.update(
            source=str(source),
            sourceSha256=digest,
            sourceBytes=source.stat().st_size,
            sha256=sha256(staged),
            bytes=staged.stat().st_size,
            sourceSceneTriangles=before["triangles"],
            sceneTriangles=after["triangles"],
            warnings=warnings,
        )
        if output:
            _publish(staged, output, args.replace)
            result["file"] = str(output)
    return result
