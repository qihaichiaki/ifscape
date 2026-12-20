"""Read the authored surface behind a pick without changing the model or its instances."""

import struct

from toolchain.assets.preflight_data import objects, ref
from toolchain.projects.prefabs import pointer
from toolchain.projects.project import Problem
from .collision_mesh import Source
from .bounds import material_layers
from .document import require
from .textures import image_ref


def describe():
    return {
        "op": "materials",
        "args": {"id": "sword", "file": "assets/sword.glb", "slot": "steel", "nodeIndex": 2},
        "usage": "从拾取结果传 id 与 surface 的 usedModel、material、nodeIndex。只传 id 可先列出槽位。"
        "detail.maps 含原始 model 与当前草稿 current 贴图引用，detail.path 用于 edit。"
        "同名覆盖会同时修改近远模型的同名材质。多个同名槽可传 materialIndex 查明各自底图。",
        "textures": {
            "op": "textures",
            "args": {"items": [{"file": "assets/sword.glb", "image": 0}, {"file": "assets/rust.png"}], "size": 128},
            "usage": "按顺序读取贴图引用，返回尺寸和 PNG 预览。长边 48 到 512，默认 128。每页最多 12 张，总上限 512² 像素。"
            "channel 默认为 rgba，传 r、g、b 或 a 查看单通道。传 stamp 锁定资源版本。",
        },
    }


def surface(source, slot, args):
    doc = source.doc
    materials, meshes = objects(doc, "materials"), objects(doc, "meshes")
    node = args.get("nodeIndex")
    if node is not None:
        n = ref(objects(doc, "nodes"), node, "nodes")
        require("mesh" in n, "此节点没有网格。", "unknown_surface")
        meshes = [ref(meshes, n["mesh"], "meshes")]
    # A draw identifies the node and material name, not a primitive index.
    # Never report just one base image as definitive if several slots match.
    matches = {}
    for mesh in meshes:
        for part in objects(mesh, "primitives"):
            index = part.get("material")
            row = ref(materials, index, "materials") if index is not None else {}
            if (row.get("name") or "*") == slot:
                matches.setdefault(index, []).append("TEXCOORD_0" in part.get("attributes", {}))
    chosen = args.get("materialIndex", next(iter(matches), None))
    if "materialIndex" in args:
        require(
            (chosen is None or type(chosen) is int) and chosen in matches, "材质编号与选中表面不符。", "unknown_surface"
        )
    require(matches or (node is None and slot == "*"), "此模型节点没有选中的材质。", "unknown_surface")
    uv = matches.get(chosen, [])
    row = materials[chosen] if chosen is not None else {}
    return row, {
        "materialIndex": chosen,
        "materialIndices": list(matches),
        "primitives": len(uv),
        "uvPrimitives": sum(uv),
        "nodeIndex": node,
    }


def texture(source, item):
    t = ref(objects(source.doc, "textures"), item["index"], "textures")
    return image_ref(source, t["source"])


def detail(session, mesh, names, args):
    file = args.get("file", names[0])
    require(file in names, "请指定当前对象的模型或远景模型。", "unknown_model")
    slot = args.get("slot") or "*"
    require(isinstance(args.get("slot"), str), "请提供材质名，未命名时使用 *。", "unknown_surface")
    source, row, info = None, {}, {"materialIndex": None, "materialIndices": []}
    if not file.startswith("@"):
        source = Source(session, file)
        row, info = surface(source, slot, args)
    else:
        require(slot == "*" and "materialIndex" not in args, "基础几何体请使用 *。", "unknown_surface")
    extras = row.get("extras") or {}
    ground = "ifscapeGround" in extras
    overrides = mesh.get("materials", {})
    if slot != "*" and slot in overrides:
        origin, settings = "slot", overrides[slot]
    elif "*" in overrides:
        origin, settings = "wildcard", overrides["*"]
    elif "ifscape" in extras:
        origin, settings = "extras", extras["ifscape"]
    else:
        origin, settings = "model", {}
    local = settings
    if "source" in local:
        from toolchain.assets.materials import resolve
        from . import material_library

        settings = resolve(local, lambda name: material_library.load(session, name)["material"])

    def via_slot(field):
        return origin if field in local else "shared"

    pbr = row.get("pbrMetallicRoughness", {})
    ext = row.get("extensions", {})
    strength = ext.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1)
    has_material = info["materialIndex"] is not None
    layer, refs = material_layers(row)
    base = {
        **layer,
        "color": pbr.get("baseColorFactor", [1] * 4),
        "emission": [v * strength for v in row.get("emissiveFactor", [0] * 3)],
        "metallic": pbr.get("metallicFactor", 1 if has_material else 0),
        "roughness": pbr.get("roughnessFactor", 1 if has_material else 0.85),
        "normalScale": row.get("normalTexture", {}).get("scale", 1),
        "occlusion": row.get("occlusionTexture", {}).get("strength", 1),
        "alphaMode": row.get("alphaMode", "OPAQUE"),
        "alphaCutoff": row.get("alphaCutoff", 0.5) if row.get("alphaMode") == "MASK" else 0,
        "doubleSided": row.get("doubleSided", False),
        "unlit": "KHR_materials_unlit" in ext,
    }
    maps = {}
    for field, key, texture_info, channels, space in (
        ("albedo", "albedo", pbr.get("baseColorTexture"), "rgba", "srgb"),
        ("normal", "normal", row.get("normalTexture"), "rgb", "linear"),
        ("orm", "orm", pbr.get("metallicRoughnessTexture"), "gb", "linear"),
        ("occlusion", "orm", row.get("occlusionTexture"), "rgb" if ground else "r", "linear"),
        ("emissionMap", "emissionMap", row.get("emissiveTexture"), "rgb", "srgb"),
        ("shadeMap", "shadeMap", None, "rgba", "linear"),
        ("shadeRamp", "shadeRamp", None, "rgba", "srgb"),
        ("matcapMap", "matcapMap", None, "rgb", "srgb"),
        *((k, k, view, channel, "srgb" if k == "sheenColorMap" else "linear") for k, (view, channel) in refs.items()),
    ):
        model = texture(source, texture_info) if texture_info is not None else None
        current, via = model, "model" if model else "constant"
        if ground and field == "occlusion":
            via = "terrain"
        elif settings.get(key):
            current, via = {"file": settings[key]}, via_slot(key)
        elif field == "albedo" and mesh.get("texture"):
            current, via = {"file": mesh["texture"]}, "mesh"
        maps[field] = {
            "model": model,
            "current": current,
            "via": via,
            "channels": channels,
            "space": space,
        }
    effective = {}
    for field in ("metallic", "roughness", "normalScale", "occlusion", *layer):
        value, via = base[field], "model"
        if field in ("metallic", "roughness") and mesh.get(field, -1) >= 0:
            value, via = mesh[field], "mesh"
        if (
            (field == "normalScale" and settings.get("normal"))
            or (field == "occlusion" and settings.get("orm"))
            or (field == "clearcoatNormalScale" and settings.get("clearcoatNormal"))
        ):
            value, via = 1, "map"
        if field == "anisotropyRotation":
            if field in settings:
                value, via = value + settings[field], via_slot(field)
        elif field in ("attenuationColor", "sheenColor"):
            if field in settings:
                value, via = settings[field], via_slot(field)
        elif settings.get(field, -1) >= 0:
            value, via = settings[field], via_slot(field)
        effective[field] = {"value": value, "via": via}
    return {
        **info,
        "file": file,
        "slot": slot,
        "origin": origin,
        "settings": local,
        "resolved": settings,
        "model": base,
        "maps": maps,
        "factors": effective,
        "terrain": ground,
        "mesh": {k: mesh[k] for k in ("texture", "color", "emissive", "metallic", "roughness") if k in mesh},
    }


def inspect(session, args):
    require(args.get("stamp", session.stamp) == session.stamp, "素材已更新，请重新取样。", "source_conflict")
    key = args.get("id", session.selection)
    require(isinstance(key, str), "请选择模型。")
    mesh = session.doc.current["entities"].get(key, {}).get("mesh")
    require(mesh is not None, "请选择带模型的场景对象。", "unknown_entity", id=key)
    names = [mesh[k] for k in ("model", "lodModel") if mesh.get(k)]
    surfaces = {path: [] for path in names}
    for item in session.files:
        if item["path"] in surfaces:
            surfaces[item["path"]] = item.get("materials", [])
    result = {
        "revision": session.revision,
        "stamp": session.stamp,
        "id": key,
        "scene": session.doc.scene,
        "model": mesh["model"],
        "path": f"/entities/{pointer(key)}/mesh/materials/",
        "surfaces": surfaces,
        "overrides": mesh.get("materials", {}),
    }
    if "slot" in args:
        try:
            record = detail(session, mesh, names, args)
        except (
            OSError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            ValueError,
            struct.error,
        ) as exc:
            raise Problem("invalid_material", "请检查模型材质和贴图引用。") from exc
        result["detail"] = {**record, "path": result["path"] + pointer(record["slot"])}
    return result
