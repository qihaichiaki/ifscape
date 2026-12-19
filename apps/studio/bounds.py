"""Read a small glTF header once for framing and material discovery.

The live renderer remains authoritative for picking, including LOD.
"""

from __future__ import annotations

import json
from toolchain.assets.materials import problems
from toolchain.projects.validate import vector


def model_info(file):
    result = {"box": None, "materials": []}
    try:
        limit = 8 * 1024**2
        if file.suffix.lower() == ".glb":
            with file.open("rb") as stream:
                header = stream.read(20)
                size = int.from_bytes(header[12:16], "little")
                if header[:4] != b"glTF" or header[16:] != b"JSON" or not 0 < size <= limit:
                    return result
                doc = json.loads(stream.read(size))
        else:
            if file.stat().st_size > limit:
                return result
            doc = json.loads(file.read_bytes())
        primitives = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
        indexes = {p.get("material") for p in primitives}
        uv = {p.get("material") for p in primitives if "TEXCOORD_0" in p.get("attributes", {})}
        for i, item in enumerate(doc.get("materials", [])):
            if i not in indexes:
                continue
            pbr = item.get("pbrMetallicRoughness", {})
            maps = [
                name
                for name, source, key in (
                    ("albedo", pbr, "baseColorTexture"),
                    ("normal", item, "normalTexture"),
                    ("orm", pbr, "metallicRoughnessTexture"),
                    ("emissionMap", item, "emissiveTexture"),
                )
                if key in source
            ]
            extras = item.get("extras")
            settings = extras.get("ifscape") if isinstance(extras, dict) else None
            result["materials"].append(
                {
                    "name": item.get("name", ""),
                    "uv": i in uv,
                    "maps": maps,
                    "metallic": pbr.get("metallicFactor", 1),
                    "roughness": pbr.get("roughnessFactor", 1),
                    "normalScale": item.get("normalTexture", {}).get("scale", 1),
                    "occlusion": item.get("occlusionTexture", {}).get("strength", 1),
                    **({"ifscape": settings} if settings and not any(problems(settings, embedded=True)) else {}),
                }
            )
        # A node transform would require evaluating the hierarchy. Fall back
        # to the picked point or pivot in that case.
        if any(any(k in n for k in ("translation", "scale", "rotation", "matrix", "children"))
               for n in doc["nodes"] if "mesh" in n or "children" in n and "name" not in n):
            return result
        access = [doc["accessors"][p["attributes"]["POSITION"]] for p in primitives]
        corners = [a[key] for a in access for key in ("min", "max")]
        if corners and all(vector(p, 3) for p in corners):
            result["box"] = [list(map(min, zip(*corners))), list(map(max, zip(*corners)))]
    except (ValueError, KeyError, IndexError, OSError, TypeError, AttributeError, RecursionError):
        pass
    return result
