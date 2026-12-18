"""Approximate focus boxes only. Picking always uses the live renderer."""
from __future__ import annotations

import json
from toolchain.projects.validate import vector


def focus_box(file):
    try:
        if file.suffix.lower() == ".glb":
            with file.open("rb") as stream:
                header = stream.read(20)
                size = int.from_bytes(header[12:16], "little")
                if header[:4] != b"glTF" or header[16:] != b"JSON" or not 0 < size <= 8 * 1024 ** 2:
                    return None
                doc = json.loads(stream.read(size))
        else:
            doc = json.loads(file.read_bytes())
        # A node transform would require evaluating the hierarchy. Fall back
        # to the picked point or pivot in that case.
        if any(any(k in n for k in ("translation", "scale", "rotation", "matrix", "children"))
               for n in doc["nodes"] if "mesh" in n or "children" in n and "name" not in n):
            return None
        access = [doc["accessors"][p["attributes"]["POSITION"]]
                  for mesh in doc["meshes"] for p in mesh["primitives"]]
        corners = [a[key] for a in access for key in ("min", "max")]
        if corners and all(vector(p, 3) for p in corners):
            return [list(map(min, zip(*corners))), list(map(max, zip(*corners)))]
    except (ValueError, KeyError, IndexError, OSError, TypeError, RecursionError):
        pass
    return None
