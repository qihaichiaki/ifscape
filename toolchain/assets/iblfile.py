"""The fixed little-endian header is shared by validation and the offline probe baker."""
import math
import re
import struct

HEADER = struct.Struct("<8sIII27f")
MAGIC = b"IFIBL001"
LUT = 64
SIZES = (16, 32, 64, 128, 256, 512)


def inspect_probe(path):
    with path.open("rb") as stream:
        raw = stream.read(HEADER.size)
    if len(raw) != HEADER.size:
        raise ValueError("Truncated light probe header")
    magic, edge, levels, lut, *sh = HEADER.unpack(raw)
    if (magic != MAGIC or edge not in SIZES or levels != edge.bit_length() or lut != LUT
            or not all(math.isfinite(v) and abs(v) <= 1.e6 for v in sh)):
        raise ValueError("Invalid Ifscape light probe header")
    # RG16F split-sum coefficients, then six RGBA16F faces per mip level.
    size = HEADER.size + lut*lut*4 + 6*8*sum((edge >> i)**2 for i in range(levels))
    if size != path.stat().st_size:
        raise ValueError(f"Light probe size mismatch, expected {size} bytes")
    # Reject negative and non-finite binary16 values just as the runtime
    # does. Keep validation independent of the optional NumPy toolchain.
    with path.open("rb") as stream:
        stream.seek(HEADER.size)
        while block := stream.read(1024*1024):
            if re.search(rb"[\x7c-\xff]", block[1::2]):
                raise ValueError("Invalid light probe radiance")
    return {"size": edge, "levels": levels, "bytes": size, "average": sh[:3]}
