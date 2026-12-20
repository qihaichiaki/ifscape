"""A small two-material slope shared by standalone Studio checks."""

import struct

from toolchain.projects.project import write_json


def ramp(assets):
    # Interleaved XYZ positions with padding. The active child and the
    # test entity each mirror X. Their signs cancel in world space.
    points = [(-8, 0, -3), (-8, 0, 3), (0, 0, 3), (0, 0, -3), (8, 2, 3), (8, 2, -3)]
    vertices = b"".join(struct.pack("<3fI", *p, i) for i, p in enumerate(points))
    binary = vertices + struct.pack("<12H", 0, 1, 2, 0, 2, 3, 3, 2, 4, 3, 4, 5)
    (assets / "slope grid.bin").write_bytes(binary)
    doc = {
        "asset": {"version": "2.0"},
        "scene": 1,
        "scenes": [{"nodes": [0]}, {"nodes": [2]}],
        "nodes": [
            {"mesh": 0, "translation": [0, 14, 0]},
            {"mesh": 0, "scale": [-1, 1, 1], "translation": [0, -2, 0]},
            {"children": [1], "translation": [0, 2, 0]},
        ],
        "buffers": [{"byteLength": len(binary), "uri": "slope%20grid.bin"}],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(vertices), "byteStride": 16},
            {"buffer": 0, "byteOffset": len(vertices), "byteLength": 24},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 6, "type": "VEC3", "min": [-8, 0, -3], "max": [8, 2, 3]},
            *[
                {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR", "byteOffset": offset}
                for offset in (0, 12)
            ],
        ],
        "meshes": [{"primitives": [{"indices": i + 1, "attributes": {"POSITION": 0}, "material": i} for i in (0, 1)]}],
        "materials": [{"name": "Slate"}, {"name": "青铜"}],
    }
    write_json(assets / "road.gltf", doc)
    return doc
