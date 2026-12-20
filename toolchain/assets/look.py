"""Compile a pure 3D IRIDAS/Adobe .cube into the engine's bounded, binary16 RGB volume."""

from __future__ import annotations

import math
from pathlib import Path
import re
import struct

MAGIC = b"IFLOOK01"
HEADER = struct.Struct("<8sII6f")
TEXEL = struct.Struct("<4e")
SPACES = ("srgb", "linear")
LIMIT = 32 * 1024 * 1024
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")


def _bounds(low, high):
    if not all(math.isfinite(x) and abs(x) <= 65504 for x in (*low, *high)):
        raise ValueError("Non-finite or out-of-range look domain")
    if not all(b - a >= 1e-6 for a, b in zip(low, high)):
        raise ValueError("Each DOMAIN_MAX component must exceed DOMAIN_MIN by at least 1e-6")


def inspect_look(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(HEADER.size)
        if len(raw) != HEADER.size:
            raise ValueError("Truncated look header")
        magic, edge, space, *bounds = HEADER.unpack(raw)
        if magic != MAGIC or not 2 <= edge <= 65 or space >= len(SPACES):
            raise ValueError("Invalid Ifscape color volume")
        _bounds(bounds[:3], bounds[3:])
        size = HEADER.size + edge**3 * TEXEL.size
        if path.stat().st_size != size:
            raise ValueError(f"Look size mismatch, expected {size} bytes")
        while block := stream.read(128 * 1024):
            if re.search(rb"[\x7c-\x7f\xfc-\xff]", block[1::2]):
                raise ValueError("Non-finite color in look")
    return dict(edge=edge, space=SPACES[space], minimum=bounds[:3], maximum=bounds[3:], bytes=size)


def compile_cube(file: Path, space: str) -> bytes:
    if file.suffix.lower() != ".cube":
        raise ValueError("Expected a 3D .cube file")
    if file.stat().st_size > LIMIT:
        raise ValueError("Color cube exceeds 32 MiB")
    edge = 0
    low, high = (0.0,) * 3, (1.0,) * 3
    seen = set()
    rows = bytearray()
    with file.open("rt", encoding="utf-8-sig") as source:
        for line, raw in enumerate(source, 1):
            if len(raw) > 8192:
                raise ValueError(f"Line {line} exceeds 8192 characters")
            parts = raw.partition("#")[0].split()
            if not parts:
                continue
            key = parts[0]
            if key in ("TITLE", "LUT_3D_SIZE", "DOMAIN_MIN", "DOMAIN_MAX"):
                if key in seen or rows:
                    raise ValueError(f"Line {line}: duplicate or misplaced {key}")
                seen.add(key)
                if key == "TITLE":
                    continue
                if key == "LUT_3D_SIZE":
                    if len(parts) != 2 or not re.fullmatch("[0-9]{1,3}", parts[1]) or not 2 <= int(parts[1]) <= 65:
                        raise ValueError(f"Line {line}: LUT_3D_SIZE must be 2..65")
                    edge = int(parts[1])
                    continue
                parts = parts[1:]
            elif not edge:
                raise ValueError(f"Line {line}: expected LUT_3D_SIZE, only pure 3D .cube files are supported")
            if len(parts) != 3 or not all(NUMBER.fullmatch(value) for value in parts):
                raise ValueError(f"Line {line}: expected three decimal numbers")
            rgb = tuple(map(float, parts))
            if not all(math.isfinite(value) and abs(value) <= 65504 for value in rgb):
                raise ValueError(f"Line {line}: expected finite values within binary16 range")
            if key == "DOMAIN_MIN":
                low = rgb
            elif key == "DOMAIN_MAX":
                high = rgb
            else:
                # IRIDAS order is red fastest, then green, then blue. This
                # is also the pixel order of one 3D texture upload.
                if len(rows) >= edge**3 * TEXEL.size:
                    raise ValueError(f"Line {line}: too many samples")
                rows.extend(TEXEL.pack(*rgb, 1.0))
    if not edge or len(rows) != edge**3 * TEXEL.size:
        raise ValueError(f"Expected LUT_3D_SIZE and {edge**3} RGB samples, got {len(rows) // TEXEL.size}")
    header = HEADER.pack(MAGIC, edge, SPACES.index(space), *low, *high)
    bounds = HEADER.unpack(header)[3:]
    _bounds(bounds[:3], bounds[3:])
    return header + rows


def dispatch(args):
    from toolchain.build.package import sha256
    from toolchain.projects.project import Problem

    out = args.out.resolve()
    if out.suffix != ".look" or not any(folder.name == "assets" for folder in out.parents):
        raise Problem("bad_look", "Specify a new file like <project>/assets/color/camera.look.")
    if out.exists():
        raise Problem("exists", f"Choose a new file for the color look: {out}")
    try:
        volume = compile_cube(args.file, args.space)
    except (OSError, ValueError) as exc:
        raise Problem("bad_look", str(exc)) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        stream.write(volume)
    return {"file": str(out), "sha256": sha256(out), **inspect_look(out)}
