"""Read a small glTF header once for framing and material discovery.

The live renderer remains authoritative for picking, including LOD.
"""

from __future__ import annotations

import json
from math import hypot, isqrt

from toolchain.assets.materials import EXTENSIONS, problems
from toolchain.assets.models import local_model_path
from toolchain.projects.validate import vector
from .transforms import UNITS, matrix, mul


def local(node):
    if "matrix" in node:
        m = node["matrix"]
        if not vector(m, 16):
            raise ValueError("invalid node matrix")
        return m[12:15], [m[i : i + 3] for i in (0, 4, 8)]
    translation = node.get("translation", [0, 0, 0])
    scale = node.get("scale", [1, 1, 1])
    q = node.get("rotation", [0, 0, 0, 1])
    if not vector(translation, 3) or not vector(scale, 3) or not vector(q, 4) or not (length := hypot(*q)):
        raise ValueError("invalid node transform")
    x, y, z, w = (v / length for v in q)
    axes = [
        [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
        [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
        [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)],
    ]
    return translation, [[v * s for v in axis] for axis, s in zip(axes, scale)]


def model_box(doc):
    """Bound the selected glTF scene, including transformed and repeated nodes."""
    nodes = doc["nodes"]
    if doc.get("scenes"):
        roots = doc["scenes"][doc.get("scene", 0)].get("nodes", [])
    else:
        children = {i for node in nodes for i in node.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]
    pending = [(i, [0, 0, 0], UNITS) for i in roots]
    seen, meshes = set(), {}
    lo, hi = [float("inf")] * 3, [-float("inf")] * 3
    while pending:
        i, origin, axes = pending.pop()
        if i in seen:
            return None
        seen.add(i)
        node = nodes[i]
        point, basis = local(node)
        point = [a + b for a, b in zip(origin, mul(axes, point))]
        basis = matrix(axes, basis)
        pending.extend((child, point, basis) for child in node.get("children", []))
        if "mesh" not in node:
            continue
        mesh = node["mesh"]
        if mesh not in meshes:
            access = [doc["accessors"][p["attributes"]["POSITION"]] for p in doc["meshes"][mesh]["primitives"]]
            corners = [a[key] for a in access for key in ("min", "max")]
            if not corners or not all(vector(p, 3) for p in corners):
                return None
            meshes[mesh] = [list(map(min, zip(*corners))), list(map(max, zip(*corners)))]
        # Skinned vertices are transformed by joint palettes in the renderer,
        # without another mesh-node transform. Use the accessor bind bounds.
        if "skin" in node:
            point, basis = [0, 0, 0], UNITS
        low, high = meshes[mesh]
        for k in range(3):
            a = b = point[k]
            for axis, left, right in zip(basis, low, high):
                x, y = axis[k] * left, axis[k] * right
                a += min(x, y)
                b += max(x, y)
            lo[k], hi[k] = min(lo[k], a), max(hi[k], b)
    return [lo, hi] if vector(lo, 3) and vector(hi, 3) else None


def material_layers(item):
    """Keep KHR factor defaults in one place for the catalog and the picked surface."""
    ext = item.get("extensions", {})
    paint = ext.get("KHR_materials_clearcoat", {})
    satin = ext.get("KHR_materials_anisotropy", {})
    fiber = ext.get("KHR_materials_sheen", {})
    ior = ext.get("KHR_materials_ior", {})
    glass = ext.get("KHR_materials_transmission", {})
    volume = ext.get("KHR_materials_volume", {})
    values = {
        "clearcoat": paint.get("clearcoatFactor", 0),
        "clearcoatRoughness": paint.get("clearcoatRoughnessFactor", 0),
        "clearcoatNormalScale": paint.get("clearcoatNormalTexture", {}).get("scale", 1),
        "anisotropy": satin.get("anisotropyStrength", 0),
        "anisotropyRotation": satin.get("anisotropyRotation", 0),
        "sheenColor": fiber.get("sheenColorFactor", [0, 0, 0]),
        "sheenRoughness": fiber.get("sheenRoughnessFactor", 0),
        "ior": ior.get("ior", 1.5),
        "refraction": glass.get("transmissionFactor", 0),
        "thickness": volume.get("thicknessFactor", 0),
        "attenuationColor": volume.get("attenuationColor", [1, 1, 1]),
        "attenuationDistance": volume.get("attenuationDistance", 0),
    }
    refs = {
        "clearcoatMap": (paint.get("clearcoatTexture"), "r"),
        "clearcoatRoughnessMap": (paint.get("clearcoatRoughnessTexture"), "g"),
        "clearcoatNormal": (paint.get("clearcoatNormalTexture"), "rgb"),
        "anisotropyMap": (satin.get("anisotropyTexture"), "rgb"),
        "sheenColorMap": (fiber.get("sheenColorTexture"), "rgb"),
        "sheenRoughnessMap": (fiber.get("sheenRoughnessTexture"), "a"),
        # DXR measures the path between real surfaces, not glTF's thicknessTexture approximation.
        "refractionMap": (glass.get("transmissionTexture"), "r"),
    }
    return values, refs


def model_info(file, *, root=None):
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
        # Keep the full track and socket hierarchy in the Web player. Only
        # names are needed here for search and safe source edits.
        result["clips"] = list(dict.fromkeys(a.get("name", str(i)) for i, a in enumerate(doc.get("animations", []))))
        primitives = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
        if root is not None:
            references = []
            for key in ("buffers", "images"):
                for item in doc.get(key, []):
                    uri = item.get("uri")
                    if uri and not uri.startswith("data:"):
                        path = local_model_path(file, root / "assets", uri)
                        references.append(path.relative_to(root).as_posix())
            if references:
                result["dependencies"] = list(dict.fromkeys(references))
        accessors = doc.get("accessors", [])
        triangles = 0
        for part in primitives:
            index = part["indices"] if "indices" in part else part["attributes"]["POSITION"]
            count = accessors[index]["count"]
            mode = part.get("mode", 4)
            triangles += count // 3 if mode == 4 else max(0, count - 2) if mode in (5, 6) else 0
        result["geometry"] = {
            "triangles": triangles,
            "joints": len({index for skin in doc.get("skins", []) for index in skin.get("joints", [])}),
        }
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
            if "occlusionTexture" in item:
                maps.append("occlusion")
            additional = {}
            if any(key in item.get("extensions", {}) for key in EXTENSIONS):
                additional, refs = material_layers(item)
                maps.extend(key for key, (view, _) in refs.items() if view is not None)
            if "KHR_materials_unlit" in item.get("extensions", {}):
                additional["unlit"] = True
            if item.get("alphaMode", "OPAQUE") != "OPAQUE":
                additional["alphaMode"] = item["alphaMode"]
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
                    **additional,
                    **({"ifscape": settings} if settings and not any(problems(settings, embedded=True)) else {}),
                }
            )
        result["box"] = model_box(doc)
        if (
            file.suffix.lower() == ".glb"
            and not file.stem.endswith("_far")
            and doc.get("asset", {}).get("generator") == "Ifscape terrain"
            and len(primitives) == 1
        ):
            part = primitives[0]
            extra = doc["materials"][part["material"]]["extras"]["ifscapeGround"]
            layers = extra.get("layers", [])
            vertex_count = doc["accessors"][part["attributes"]["POSITION"]]["count"]
            side = isqrt(vertex_count) - 1
            if (
                side in (8, 16, 32, 64, 128)
                and vertex_count == (side + 1) ** 2
                and doc["accessors"][part["indices"]]["count"] == 6 * side**2
                and isinstance(layers, list)
                and len(layers) <= 4
                and all(isinstance(v, str) and 1 <= len(v) <= 64 for v in layers)
                and len(set(layers)) == len(layers)
            ):
                result["ground"] = {"side": side, "layers": layers}
    except (ValueError, KeyError, IndexError, OSError, TypeError, AttributeError, RecursionError, OverflowError):
        pass
    return result
