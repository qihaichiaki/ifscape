"""Read authored objects without switching rooms or materializing a full world packet."""

from itertools import islice

from toolchain.assets.materials import MAPS
from toolchain.build.identity import fingerprint
from .document import ANIMATION, DEFAULTS, VOLUMES, body_fields, entity_path, require
from .scenes import source_address
from .transforms import world_field

COMPONENTS = ("mesh", "light", "probe", "body3d", "sprite", "body2d")
FILTERS = ("scene", "cell", "id", "parent", "component", "query", "selected", "detail", "limit")


def describe():
    return {
        "scope": "authored",
        "filters": list(FILTERS),
        "components": [*COMPONENTS, "prefab"],
        "search": {"query": "arch", "component": "mesh", "limit": 24},
        "inspect": {"id": "arch/lamp"},
        "page": {"max": 100, "cursor": "Repeat the filters with cursor set to the previous next object."},
        "edit": "Use scene, revision and item.path + /position. A cell edits the shared source scene.",
    }


def scope(doc):
    return "draft" if doc.overrides else "saved"


def resolve(session, args):
    doc = session.library.get(args.get("scene", session.doc.scene))
    key, name = args.get("id"), args.get("cell")
    for label in ("id", "cell"):
        if label in args:
            require(isinstance(args[label], str) and args[label], "请指定对象或分区 ID。", "bad_request")
    cells = doc.docs[doc.scene].get("partition", {}).get("cells", [])
    if key and not name and key not in doc.current["entities"]:
        prefix, _, local = key.partition("/")
        if local and any(row["id"] == prefix for row in cells):
            name, key = prefix, local
    if not name:
        return doc, key, None
    row = next((row for row in cells if row["id"] == name), None)
    require(row, "请核对分区 ID 和宿主场景。", "unknown_cell", cell=name, scene=doc.scene)
    cell = {
        "host": doc.scene,
        "scope": scope(doc),
        "content": doc.content,
        "id": name,
        "origin": row.get("origin", [0, 0, 0]),
        "uses": sum(other["scene"] == row["scene"] for other in cells),
    }
    return session.library.get(row["scene"]), key, cell


def label(row):
    name = row.get("properties", {}).get("name")
    return name if isinstance(name, str) and name else row["id"]


def matches(terms, row, member, slots):
    mesh = row.get("mesh", {})
    model, lod = mesh.get("model"), mesh.get("lodModel")
    materials = mesh.get("materials", {})
    parts = [
        row["id"],
        label(row),
        model,
        lod,
        slots.get(model),
        slots.get(lod),
        mesh.get("instances"),
        mesh.get("texture"),
        row.get("sprite", {}).get("texture"),
    ]
    if member:
        parts.extend((member.name, member.file))
    for name, value in materials.items():
        parts.append(name)
        if value:
            parts.extend(value.get(k) for k in MAPS)
    if "light" in row:
        parts.extend(("灯光 light", row["light"].get("cookie")))
    if "probe" in row:
        parts.extend(("探针 probe", row["probe"].get("map")))
    if "body3d" in row:
        body = row["body3d"]
        parts.extend(
            (
                "触发区 sensor" if body.get("sensor") else "阻挡 solid",
                body.get("shape", "box"),
                body.get("type", "static"),
                body.get("model"),
            )
        )
    text = " ".join(part for part in parts if part).casefold()
    return all(term in text for term in terms)


def editable(doc, row, member):
    """Show effective values only for channels accepted by Document.edit."""
    result = {key: row[key] for key in DEFAULTS}
    for kind, defaults in VOLUMES.items():
        if kind in row:
            result[kind] = {key: row[kind][key] for key in defaults}
    if doc.three and "body2d" not in row and not (member and member.path):
        result["body3d"] = body_fields(row)
    if "mesh" in row:
        mesh = row["mesh"]
        result["mesh"] = {"materials": mesh.get("materials", {})}
        if not mesh.get("model", "@").startswith("@"):
            result["mesh"].update({key: mesh.get(key, value) for key, value in ANIMATION.items()})
    return result


def listing(session, args):
    require(args.keys() <= {*FILTERS, "cursor"}, "请核对 hierarchy 筛选条件。", "bad_request")
    limit, query = args.get("limit", 24), args.get("query", "")
    parent, component = args.get("parent"), args.get("component")
    selected, detail = args.get("selected", False), args.get("detail", "id" in args)
    require(type(limit) is int and 1 <= limit <= 100, "每页可读取 1 至 100 个对象。", "bad_request")
    require(isinstance(query, str) and len(query) <= 256, "查询文字最多 256 个字符。", "bad_request")
    require("parent" not in args or isinstance(parent, str), "根对象的 parent 为一个空字符串。", "bad_request")
    require("component" not in args or component in (*COMPONENTS, "prefab"), "请指定组件。", "bad_request")
    require(type(selected) is bool and type(detail) is bool, "selected 和 detail 需要布尔值。", "bad_request")
    doc, target, cell = resolve(session, args)
    entities = doc.current["entities"]
    require(
        target is None or target in entities,
        "找不到该场景对象。请用 source 核对分区或运行时来源。",
        "unknown_entity",
        id=target,
        scene=doc.scene,
    )
    require(not parent or parent in entities, "找不到父级对象。", "unknown_entity", id=parent, scene=doc.scene)
    identity = {
        "scene": doc.scene,
        "scope": scope(doc),
        "content": doc.content,
        "revision": session.revision,
        "copy": session.project.copy_id,
        "stamp": session.stamp,
        "editorScene": session.doc.scene,
        "liveScene": session.route if session.args else None,
        **({"cell": cell} if cell else {}),
    }
    filters = {k: v for k, v in args.items() if k != "cursor"}

    def cursor(offset):
        snapshot = fingerprint([1, session.id if session.args else None, identity, filters, offset])
        return {"offset": offset, "snapshot": snapshot}

    offset = 0
    if "cursor" in args:
        token = args["cursor"]
        offset = token.get("offset") if isinstance(token, dict) else None
        require(
            type(offset) is int and 0 < offset <= len(entities) and token == cursor(offset),
            "场景、修订号或筛选条件已变。移除 cursor 从第一页重新查询。",
            "stale_cursor",
            revision=session.revision,
        )

    prefix = cell["id"] + "/" if cell else ""
    active = cell["host"] if cell else doc.scene
    selection = set(session.selected_ids) if active == session.route else set()
    terms = query.casefold().split()
    keys = [target] if target else entities
    if terms or component or selected or parent is not None:
        members = doc.instances.members
        slots = (
            {
                file["path"]: " ".join(m["name"] for m in file["materials"])
                for file in session.files
                if file.get("materials")
            }
            if terms
            else {}
        )

        def include(key):
            row = entities[key]
            if selected and prefix + key not in selection:
                return False
            if parent is not None and (row.get("parent") or "") != parent:
                return False
            if component and not (key in members if component == "prefab" else component in row):
                return False
            return not terms or matches(terms, row, members.get(key), slots)

        keys = [key for key in keys if include(key)]
    page = list(islice(keys, offset, offset + limit))
    if detail:
        owners = {doc.instances.owner(key) for key in page}
        positions = {key: n for n, key in enumerate(doc.rows) if key in owners}
    items, cache = [], {}
    for key in page:
        row = entities[key]
        member = doc.instances.members.get(key)
        item = {
            "id": key,
            "name": label(row),
            "parent": row.get("parent") or "",
            "selected": prefix + key in selection,
            "path": entity_path(key),
            "components": [kind for kind in COMPONENTS if kind in row],
        }
        if cell:
            item["qualifiedId"] = prefix + key
        if member:
            item["instance"] = member.summary()
        if "mesh" in row:
            item["model"] = row["mesh"].get("model")
        if "sprite" in row:
            item["texture"] = row["sprite"].get("texture")
        if detail:
            item.update(source_address(doc, key, positions[doc.instances.owner(key)]))
            item["editable"] = editable(doc, row, member)
            world = world_field(entities, key, cache)
            item["world"] = {k: world[k] for k in ("position", "rotation", "scale", "unavailable") if k in world}
            if row.get("parentNode"):
                item["parentNode"] = row["parentNode"]
            if cell and "position" in world:
                item["hostPosition"] = [a + b for a, b in zip(cell["origin"], world["position"])]
        items.append(item)
    end = offset + len(items)
    return {
        **identity,
        "cells": len(doc.docs[doc.scene].get("partition", {}).get("cells", [])),
        "offset": offset,
        "total": len(keys),
        "items": items,
        "next": cursor(end) if end < len(keys) else None,
    }
