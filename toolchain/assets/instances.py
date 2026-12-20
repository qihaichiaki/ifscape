"""Offline spatial packing for repeated static meshes. No project code or 3D tools are run."""

from __future__ import annotations

import argparse
from operator import itemgetter
from pathlib import Path
import re
import struct
import sys

MAGIC = b"IFSCINS1"
HEADER = struct.Struct("<8sII")
RECORD = struct.Struct("<9f4B")
LIMIT = 1 << 20
MIN_SCALE = struct.unpack("<f", struct.pack("<f", 1e-4))[0]
RGB = re.compile("#?[0-9a-fA-F]{6}")


def register(actions):
    p = actions.add_parser(
        "instances", help="Bake static placements to a clustered .instances file, or inspect it", allow_abbrev=False
    )
    p.add_argument("file", type=Path, help="JSON document with an instances array, or a compiled .instances file")
    p.add_argument("-o", "--out", type=Path, help="new .instances asset under assets/")
    p.add_argument("--cluster-size", type=int, help="placements per culling cluster, 8..512 (default 64)")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _dimensions(count, size):
    if not 1 <= count <= LIMIT:
        raise ValueError(f"Expected 1..{LIMIT} placements")
    if type(size) is not int or not 8 <= size <= 512:
        raise ValueError("Expected an integer cluster size of 8..512")


def _pack(index, row):
    if not isinstance(row, dict) or row.keys() - {"position", "rotation", "scale", "color"}:
        raise ValueError(f"instances/{index}: expected position, rotation, scale and/or color")

    def vector(key, default, low, high):
        xyz = row.get(key, (default,) * 3)
        if (
            not isinstance(xyz, (list, tuple))
            or len(xyz) != 3
            or not all(type(x) in (int, float) and low <= x <= high for x in xyz)
        ):
            raise ValueError(f"instances/{index}/{key}: expected three numbers in [{low}, {high}]")
        return xyz

    color = row.get("color", "#ffffff")
    if not isinstance(color, str) or not RGB.fullmatch(color):
        raise ValueError(f"instances/{index}/color: expected #RRGGBB")
    return RECORD.pack(
        *vector("position", 0, -1e7, 1e7),
        *vector("rotation", 0, -1e6, 1e6),
        *vector("scale", 1, 1e-4, 1e4),
        *bytes.fromhex(color.lstrip("#")),
        255,
    )


def compile_instances(rows, cluster_size=64, *, order=None) -> bytes:
    """Compile placements. If supplied, append each packed row's original index to order."""
    if not isinstance(rows, (list, tuple)):
        raise ValueError("Expected an array of placements")
    _dimensions(len(rows), cluster_size)
    packed = []
    for index, row in enumerate(rows):
        record = _pack(index, row)
        packed.append((*struct.unpack_from("<3f", record), index, record))
    out = bytearray(HEADER.pack(MAGIC, len(rows), cluster_size))

    def split(items):
        if len(items) <= cluster_size:
            for item in items:
                out.extend(item[-1])
                if order is not None:
                    order.append(item[-2])
            return

        # The widest local axis adapts to both winding paths and terrain.
        # Split on a cluster boundary so only the last leaf can be short.
        def span(axis):
            key = itemgetter(axis)
            return max(items, key=key)[axis] - min(items, key=key)[axis]

        items.sort(key=itemgetter(max(range(3), key=span)))
        middle = ((len(items) + cluster_size - 1) // cluster_size // 2) * cluster_size
        split(items[:middle])
        split(items[middle:])

    split(packed)
    return bytes(out)


def array_backend(count, *, cold=131072):
    """Keep CLI startup cold for small streams and support minimal installs."""
    if count < 8192 or (count < cold and "numpy" not in sys.modules):
        return None
    try:
        import numpy
    except (ImportError, OSError):
        return None
    return numpy


def _array_checks(np, block, first, lo, hi):
    # The last four bytes are RGBA, not a float. Preserve the first bad
    # packed index and the first signed zero at extrema, like the scalar path.
    rows = np.frombuffer(block, dtype="<f4").reshape(-1, RECORD.size // 4)[:, :9]
    minimum = np.asarray([-1e7] * 3 + [-1e6] * 3 + [MIN_SCALE] * 3, dtype="<f4")
    maximum = np.asarray([1e7] * 3 + [1e6] * 3 + [1e4] * 3, dtype="<f4")
    valid = ((minimum <= rows) & (rows <= maximum)).all(axis=1)
    valid &= np.frombuffer(block, dtype="u1")[RECORD.size - 1 :: RECORD.size] == 255
    if not valid.all():
        raise ValueError(f"Invalid .instances transform or color at packed index {first + int(valid.argmin())}")
    for j in range(3):
        axis = rows[:, j]
        lo[j] = min(lo[j], float(axis[axis.argmin()]))
        hi[j] = max(hi[j], float(axis[axis.argmax()]))


def inspect_instances(file: Path) -> dict:
    """Validate the full stream, reporting pivot bounds in the group's local space."""
    with file.open("rb") as stream:
        header = stream.read(HEADER.size)
        if len(header) != HEADER.size:
            raise ValueError("Truncated .instances header")
        magic, count, size = HEADER.unpack(header)
        if magic != MAGIC:
            raise ValueError("Unknown .instances format")
        _dimensions(count, size)
        if file.stat().st_size != HEADER.size + count * RECORD.size:
            raise ValueError("Unexpected .instances length")
        lo, hi = [1e7] * 3, [-1e7] * 3
        np = array_backend(count)
        chunk = 16384 if np is not None else 4096
        for first in range(0, count, chunk):
            length = min(count - first, chunk) * RECORD.size
            block = stream.read(length)
            if len(block) != length:
                raise ValueError("Truncated .instances records")
            if np is not None:
                _array_checks(np, block, first, lo, hi)
                continue
            for i, row in enumerate(RECORD.iter_unpack(block)):
                if (
                    not all(-1e7 <= x <= 1e7 for x in row[:3])
                    or not all(-1e6 <= x <= 1e6 for x in row[3:6])
                    or not all(MIN_SCALE <= x <= 1e4 for x in row[6:9])
                    or row[-1] != 255
                ):
                    raise ValueError(f"Invalid .instances transform or color at packed index {first + i}")
                for j in range(3):
                    if row[j] < lo[j]:
                        lo[j] = row[j]
                    if row[j] > hi[j]:
                        hi[j] = row[j]
    return {
        "count": count,
        "clusterSize": size,
        "clusters": (count + size - 1) // size,
        "minPosition": lo,
        "maxPosition": hi,
        "gpuBytes": count * 64,
    }


def dispatch(args):
    from toolchain.build.package import sha256
    from toolchain.projects.project import Problem, read_object
    from toolchain.workspace.workspace import guard

    source = guard(args.file).resolve()
    try:
        if args.out is None:
            if source.suffix != ".instances" or args.cluster_size is not None:
                raise Problem("usage", "To compile a JSON file use --out <project>/assets/field.instances.")
            out = source
        else:
            out = guard(args.out).resolve()
            if out.suffix != ".instances" or not any(folder.name == "assets" for folder in out.parents):
                raise Problem("bad_instances", "Specify a new file like <project>/assets/field.instances.")
            if out.exists():
                raise Problem("exists", f"Choose a new file for the placement stream: {out}")
            data = read_object(source)
            if set(data) != {"instances"}:
                raise ValueError("Expected a JSON object with an instances array")
            packed = compile_instances(data["instances"], args.cluster_size if args.cluster_size is not None else 64)
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as stream:
                stream.write(packed)
        return {"file": str(out), **inspect_instances(out), "sha256": sha256(out)}
    except (OSError, ValueError) as exc:
        raise Problem("bad_instances", str(exc)) from exc
