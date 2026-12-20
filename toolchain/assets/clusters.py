"""Bake adaptive cluster LODs into a copy of a static GLB."""

from __future__ import annotations
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from toolchain.build.cluster_compiler import executable
from toolchain.build.content import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, scratch_dir
from toolchain.workspace.workspace import guard
from .models import _metadata
from .preflight_data import Streams, require

KEY = "ifscapeClusters"


def register(actions):
    p = actions.add_parser(
        "clusters", allow_abbrev=False, help="Build per-view static geometry levels in a separate GLB"
    )
    p.add_argument("source", type=Path, help="Self-contained .glb, indexed triangle meshes")
    p.add_argument("--min-triangles", type=int, default=1024, help="Ignore smaller primitives (default 1024)")
    p.add_argument("--out", type=Path, help="Write a new GLB. Omit to inspect the result without saving.")
    p.add_argument("--replace", metavar="SHA256", help="Only replace a derived GLB matching this previous digest")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def header(payload, nv, ni, path, *, size=None):
    size = len(payload) if size is None else size
    require(size >= 32 and len(payload) >= 32, path, "Incomplete cluster header")
    code, vertices, original, groups, clusters, indices, depth, _ = struct.unpack_from("<4s7I", payload)
    require(code == b"IFC1" and (nv, ni) == (vertices, original), path, "Cluster data does not match this primitive")
    require(
        0 < groups <= clusters
        and indices >= ni
        and indices % 3 == 0
        and depth <= 64
        and 3 * clusters <= indices <= ni * 8
        and 32 * (1 + groups + clusters) + indices // 3 + 17 <= size
        and 32 * (1 + groups + clusters) + indices * 4 < 2**32,
        path,
        "Invalid cluster payload length or counts",
    )
    return dict(groups=groups, clusters=clusters, levels=depth + 1, storedTriangles=indices // 3, bytes=size)


def check(streams, extras, nv, ni, path):
    if not isinstance(extras, dict) or KEY not in extras:
        return
    path += "/extras/" + KEY
    start, size, stride = streams.view(extras[KEY], path)
    require(not stride and not start % 4, path, "Expected aligned, tightly packed cluster data")
    # A traceback can outlive the mmap context. Copy just the fixed header
    # so a malformed GLB reports its location instead of a BufferError.
    header(streams.data[start : start + 32], nv, ni, path, size=size)


def _make(folder, tool, streams, prim, path):
    import numpy as np
    from .lod_glb import geometry

    attrs, _, faces, _, _ = geometry(streams, prim, path)
    count = len(attrs["POSITION"])
    require(
        0 < count <= 16000000 and faces.size <= 48000000,
        path,
        "Use no more than 16 million vertices or triangles per primitive",
    )
    vertices = np.zeros((count, 8), dtype="<f4")
    vertices[:, :3] = attrs["POSITION"]
    if "NORMAL" in attrs:
        vertices[:, 3:6] = attrs["NORMAL"]
    if "TEXCOORD_0" in attrs:
        vertices[:, 6:8] = attrs["TEXCOORD_0"]
    with (folder / "primitive.bin").open("wb") as f:
        f.write(struct.pack("<2I", count, faces.size))
        vertices.tofile(f)
        faces.astype("<u4", copy=False).tofile(f)
    result = subprocess.run([tool], cwd=folder, capture_output=True)
    if result.returncode:
        raise Problem(
            "cluster_failed",
            "Could not cluster this primitive.",
            path=path,
            detail=result.stderr.decode(errors="replace")[-500:],
        )
    payload = (folder / "hierarchy.bin").read_bytes()
    info = header(payload, count, faces.size, path)
    return payload, info


def _encode(staged, doc, binary):
    doc["buffers"][0]["byteLength"] = len(binary)
    raw = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")
    raw += b" " * (-len(raw) % 4)
    total = 28 + len(raw) + len(binary)
    require(total < 2**32, "/buffers", "Cluster GLB exceeds 4 GiB")
    with staged.open("xb") as f:
        f.write(struct.pack("<4sIII4s", b"glTF", 2, total, len(raw), b"JSON"))
        f.write(raw)
        f.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        f.write(binary)


def _generate(source, staged, limit):
    doc, size = _metadata(source)
    streams = Streams(doc, source.read_bytes())
    require(
        size
        and streams.start + size == len(streams.data)
        and streams.start == 28 + struct.unpack_from("<I", streams.data, 12)[0],
        "/buffers",
        "Export a GLB containing just JSON and binary chunks",
    )
    binary = bytearray(memoryview(streams.data)[streams.start :])
    skinned = {n.get("mesh") for n in doc["nodes"] if "skin" in n}
    details = []
    skipped = []
    tool = None
    for i, mesh in enumerate(doc["meshes"]):
        for j, p in enumerate(mesh["primitives"]):
            path = f"/meshes/{i}/primitives/{j}"
            extras = p.get("extras", {})
            require(
                isinstance(extras, dict) and KEY not in extras,
                path,
                "Use the original GLB with object extras and no baked clusters",
            )
            why = None
            if i in skinned or p.get("targets") or "JOINTS_0" in p["attributes"]:
                why = "deformed"
            elif "indices" not in p:
                why = "not indexed"
            elif "material" in p and doc["materials"][p["material"]].get("alphaMode") == "BLEND":
                why = "transparent"
            elif doc["accessors"][p["indices"]]["count"] < 3 * limit:
                why = "small"
            if why:
                skipped.append(dict(path=path, reason=why))
                continue
            tool = tool or executable()
            payload, info = _make(staged.parent, tool, streams, p, path)
            if info["levels"] == 1:
                skipped.append(dict(path=path, reason="no reduction after preserving seams"))
                continue
            p.setdefault("extras", {})[KEY] = len(doc["bufferViews"])
            doc["bufferViews"].append(dict(buffer=0, byteOffset=len(binary), byteLength=len(payload)))
            binary.extend(payload)
            binary.extend(b"\0" * (-len(binary) % 4))
            details.append(dict(path=path, sourceTriangles=doc["accessors"][p["indices"]]["count"] // 3, **info))
    if not details:
        raise Problem(
            "no_clusters",
            "No eligible primitives. Use an indexed static GLB with connected triangles.",
            skipped=skipped,
        )
    _encode(staged, doc, binary)
    return dict(
        primitives=details,
        skipped=skipped,
        clusters=sum(p["clusters"] for p in details),
        clusterBytes=sum(p["bytes"] for p in details),
    )


def dispatch(args):
    from . import preflight
    from .blender import _check_destination, _publish

    src = guard(args.source)
    dst = guard(args.out) if args.out else None
    if not src.is_file() or src.suffix.lower() != ".glb" or dst and dst.suffix.lower() != ".glb":
        raise Problem("bad_model", "Use a self-contained .glb and choose a separate .glb output.")
    if dst and (src == dst or dst.exists() and src.samefile(dst)):
        raise Problem("original", "Keep the input GLB and write a separate output.")
    if args.replace is not None and not dst:
        raise Problem("cluster_output", "Choose --out before --replace.")
    if not 128 <= args.min_triangles <= 16000000:
        raise Problem("cluster_parameters", "Use --min-triangles between 128 and 16000000.")
    if dst:
        _check_destination(dst, args.replace)
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    original = sha256(src)
    before = preflight.inspect(src)
    with tempfile.TemporaryDirectory(prefix="ifscape-clusters-", dir=scratch_dir()) as folder:
        staged = Path(folder) / "detailed.glb"
        try:
            result = _generate(src, staged, args.min_triangles)
            after = preflight.inspect(staged)
        except ImportError as exc:
            raise Problem("missing_tools", "Cluster generation needs the NumPy art tools.") from exc
        if before["triangles"] != after["triangles"] or sha256(guard(src)) != original:
            raise Problem("changed", "The source changed while building the cluster hierarchy. Run again.")
        result.update(
            source=str(src),
            sourceSha256=original,
            sourceBytes=src.stat().st_size,
            triangles=before["triangles"],
            bytes=staged.stat().st_size,
            sha256=sha256(staged),
            warnings=after["warnings"],
        )
        if dst:
            _publish(staged, dst, args.replace)
            result["file"] = str(dst)
    return result
