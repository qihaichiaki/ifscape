"""Compare sparse slot proposals on two draws of one held scene, without mounting an edit."""

from __future__ import annotations

from toolchain.assets.materials import resolve
from toolchain.projects.prefabs import pointer
from toolchain.projects.project import Problem
from . import material_library, material_reader
from .document import material_slot, require, split
from .image_pair import FORMATS, Pair
from .paused_view import FRAME_ARGS, prepare


def describe():
    return {
        "op": "material.compare",
        "args": {"point": [640, 360], "patch": {"roughness": 0.24}, "view": "game", "image": "pair"},
        "targets": "用 point 取样，或传 id 和 slot，另可直接传 edit 的 changes 列表。patch 修改指定属性，null 还原该项。material 整体替换，null 删除槽。",
        "image": list(FORMATS),
        "sample": "需暂停当前原生播放器，或用 studio project --op material.compare 在独立隐藏播放器中试算。--out 另存新 PNG。",
        "guard": ["stamp", "content", "scene", "generation", "frame", "ticks"],
    }


def proposal(session, changes, entities):
    require(isinstance(changes, list) and 1 <= len(changes) <= 128, "请指定 1～128 个材质槽。")
    edits, library = {}, {}

    def read(name):
        if name not in library:
            library[name] = material_library.load(session, name)["material"]
        return library[name]

    for change in changes:
        require(isinstance(change, dict) and change.keys() == {"path", "value"}, "请传入完整的 path 和 value。")
        fields = split(change["path"])
        require(material_slot(fields), "只能试算材质槽。", "invalid_material_binding")
        key, slot = fields[1], fields[4]
        require(
            slot and change["path"] == f"/entities/{pointer(key)}/mesh/materials/{pointer(slot)}",
            "请使用规范的材质路径。",
            "invalid_material_binding",
        )
        mesh = session.doc.current["entities"].get(key, {}).get("mesh")
        require(mesh, "请选择当前场景的模型。", "unknown_entity", id=key)
        live = entities.get(key, {}).get("mesh")
        require(live and live.get("model") == mesh["model"], "现场已移除或替换此模型。", "stale_model", id=key)
        slots = edits.setdefault(key, {})
        require(slot not in slots, "同一个槽不能重复指定。", "invalid_material_binding", id=key, slot=slot)
        value = change["value"]
        if value is not None:
            try:
                material_library.checked(session, resolve(value, read))
            except ValueError as exc:
                raise Problem("invalid_material", str(exc), id=key, slot=slot) from exc
        slots[slot] = value
    return [{"id": key, "materials": values} for key, values in edits.items()]


def merge_slot(session, key, slot, pick, patch):
    require(isinstance(patch, dict) and patch, "请为 patch 提供要调整的属性。")
    mesh = session.doc.current["entities"].get(key, {}).get("mesh")
    require(mesh, "请选择当前场景的模型。", "unknown_entity", id=key)
    overrides = mesh.get("materials", {})
    base = overrides.get(slot, overrides.get("*"))
    if base is None:
        target = {"id": key, "slot": slot}
        if pick:
            target.update(file=pick["surface"]["usedModel"], nodeIndex=pick["surface"].get("nodeIndex"))
        base = material_reader.inspect(session, target)["detail"]["settings"]
    value = dict(base)
    for field, setting in patch.items():
        if setting is None:
            require(field in value, "只能清除已设置的属性。", "invalid_material", field=field)
            del value[field]
        else:
            value[field] = setting
    return value


def sample(session, args):
    require(
        args.keys() <= FRAME_ARGS | {"id", "slot", "material", "patch", "changes", "point"}, "材质试算中有未知参数。"
    )
    mode = args.get("image", "none")
    require(mode in FORMATS, "请指定有效的输出图。")
    frame = prepare(session, args)
    query, entities, draw, size = frame.query, frame.entities, frame.draw, frame.size
    pick = None
    if "changes" in args:
        require(not args.keys() & {"id", "slot", "point", "material", "patch"}, "请仅使用一种材质目标。")
        changes = args["changes"]
    else:
        require(("material" in args) != ("patch" in args), "请用 patch 修改属性，或提供完整的 material。")
        if "point" in args:
            point = args["point"]
            require(
                not args.keys() & {"id", "slot"}
                and isinstance(point, list)
                and len(point) == 2
                and all(type(p) in (int, float) and 0 <= p < d for p, d in zip(point, size)),
                "请提供画面内的一个像素位置。",
            )
            pick = draw({**query, "point": point, "image": False})["pick"]
            surface = pick.get("surface") or {}
            require(
                pick.get("id") and surface.get("kind") == "mesh" and isinstance(surface.get("material"), str),
                "此处没有命中可编辑模型的表面。",
                "unknown_surface",
                pick=pick,
            )
            key, slot = pick["id"], surface["material"] or "*"
        else:
            key, slot = args.get("id", session.selection), args.get("slot")
            require(
                isinstance(key, str) and key and isinstance(slot, str) and slot,
                "请提供模型 id 和材质槽名，通配使用 *。",
            )
        value = merge_slot(session, key, slot, pick, args["patch"]) if "patch" in args else args["material"]
        changes = [dict(path=f"/entities/{pointer(key)}/mesh/materials/{pointer(slot)}", value=value)]
    previews = proposal(session, changes, entities)
    before = draw(query)
    after = draw({**query, "previews": previews})
    report = dict(frame.report, changes=changes)
    if pick:
        report["pick"] = pick
    return Pair(size, before, after, mode, report)
