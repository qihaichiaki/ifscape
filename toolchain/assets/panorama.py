"""Read a 2:1 latitude-longitude environment into linear RGB for baking."""
from pathlib import Path
import re

import numpy as np


def _dimensions(w, h):
    if w < 4 or w != 2*h or w > 8192:
        raise ValueError("Expected a 2:1 equirectangular panorama up to 8192 x 4096")


def _exact(stream, n):
    data = stream.read(n)
    if len(data) != n:
        raise ValueError("Truncated Radiance picture")
    return data


def _scanline(stream, width, line):
    first = _exact(stream, 4)
    if width < 8 or first[:2] != b"\x02\x02" or first[2] & 128:
        pixels = np.frombuffer(first + _exact(stream, width*4-4), dtype=np.uint8).reshape(width, 4)
        if np.any((pixels[:, :3] == 1).all(axis=1)):
            raise ValueError("Old Radiance run encoding is unsupported. Re-export as modern RGBE.")
        line[:] = pixels
        return
    if int.from_bytes(first[2:], "big") != width:
        raise ValueError("Radiance scanline width mismatch")
    for channel in range(4):
        i = 0
        while i < width:
            count = _exact(stream, 1)[0]
            n = count-128 if count > 128 else count
            if not n or n > width-i:
                raise ValueError("Invalid Radiance run length")
            if count > 128:
                line[i:i+n, channel] = _exact(stream, 1)[0]
            else:
                line[i:i+n, channel] = np.frombuffer(_exact(stream, n), dtype=np.uint8)
            i += n


def _radiance(stream):
    # Standard RGBE scan order. Keep the photographic exposure in the file,
    # so an explicit --exposure applies equally to HDR and sRGB sources.
    header = []
    while stream.tell() < 65536:
        line = stream.readline(8192)
        if not line or not line.endswith(b"\n"):
            raise ValueError("Truncated Radiance header")
        if not line.strip():
            break
        header.append(line.strip())
    if (not header or header[0] not in (b"#?RADIANCE", b"#?RGBE") or
            b"FORMAT=32-bit_rle_rgbe" not in header):
        raise ValueError("Expected Radiance RGBE format")
    dims = re.fullmatch(rb"-Y\s+(\d{1,5})\s+\+X\s+(\d{1,5})", stream.readline(128).strip())
    if not dims:
        raise ValueError("Expected Radiance orientation -Y height +X width")
    h, w = map(int, dims.groups())
    _dimensions(w, h)
    image = np.empty((h, w, 3), np.float32)
    line = np.empty((w, 4), np.uint8)
    for row in image:
        _scanline(stream, w, line)
        exponent = line[:, 3].astype(np.int32)
        factor = np.ldexp(np.float32(1), exponent-136)
        factor[exponent == 0] = 0
        row[:] = (line[:, :3].astype(np.float32)+.5)*factor[:, None]
    return image


def load(path: Path):
    if path.suffix.lower() == ".hdr":
        with path.open("rb") as stream:
            return _radiance(stream)
    from PIL import Image
    with Image.open(path) as image:
        _dimensions(*image.size)
        if image.format not in ("PNG", "JPEG"):
            raise ValueError("Expected Radiance .hdr, PNG or JPEG")
        data = np.asarray(image.convert("RGB"))
    srgb = np.arange(256, dtype=np.float32)/255
    lut = np.where(srgb <= .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)
    return lut[data]
