"""Stable, reversible set dressing shared by Studio and CLI clients."""

from copy import deepcopy
from pathlib import PurePosixPath
import re

from toolchain.projects.validate import merge
from .document import require, valid_value, ZERO
from .transforms import pose, to_local

LIMIT = 64
VISUAL = ("mesh", "light", "probe", "rotation", "scale")
SHAPES = {
    "@cube": ("方块", {"mesh": {"model": "@cube"}}),
    "@sphere": ("球体", {"mesh": {"model": "@sphere"}}),
    "@floor": ("地台", {"mesh": {"model": "@cube", "color": "#657986", "roughness": 0.86}, "scale": [10, 0.2, 10]}),
    "@point": ("点光源", {"light": {"color": "#ffdba3", "intensity": 12}}),
    "@spot": ("聚光灯", {"light": {"color": "#ffebca", "intensity": 36, "cone": 28}, "rotation": [-55, 0, 0]}),
}
UNIT_BOX = [[-0.5] * 3, [0.5] * 3]
ZONES = {
    "@blocker": ("阻挡盒", {"size": [2, 2, 0.25]}, "#72d6b780"),
    "@sensor": ("触发区", {"size": [2, 1.8, 2], "sensor": True}, "#ffbd6380"),
}


def visual(entity):
    fields = ["id", "parent", "position", "rotation", "scale"]
    if entity.get("visible", True):
        fields.extend(["mesh", "light", "probe"])
    return {name: entity[name] for name in fields if name in entity}


def vector(value, name):
    require(valid_value(value, ZERO), "请提供三维向量。", field=name)
    if name == "scale":
        require(all(abs(v) >= 1e-6 for v in value), "缩放不能为零。")
    return value


def catalog(doc, files):
    """Only offer registered 3D assets, visual prefabs and built-ins. Keep prefab links sparse."""
    models = {f["path"]: f for f in files if f["type"] in ("glb", "gltf") and f["path"].startswith("assets/")}
    book = {}

    def add(source, label, kind, row, prefab=None):
        base = merge(prefab or {}, row)
        visual = {k: base[k] for k in VISUAL if k in base}
        model = base.get("mesh", {}).get("model")
        box = UNIT_BOX if model in ("@cube", "@sphere") else models.get(model, {}).get("box")
        book[source] = {"source": source, "label": label, "kind": kind, "row": row, "visual": visual, "box": box}

    for key, (label, row) in SHAPES.items():
        add(key, label, "light" if "light" in row else "shape", row)
    for key, (label, body, color) in ZONES.items():
        add(key, label, "collider", {"body3d": body})
        # The temporary volume is visible during placement only. Its size is
        # stored on the body, never as an entity scale or an in-game mesh.
        book[key]["box"] = UNIT_BOX
        book[key]["visual"] = {"scale": body["size"], "mesh": {"model": "@cube", "color": color, "castShadow": False}}
    for name, item in doc.instances.templates.items():
        file = doc.instances.definitions[name].get("source")
        if not name or not (file or any(k in item for k in ("mesh", "light", "probe", "children"))):
            continue
        row = {"prefab": name}
        # A palette drop creates an independent, visible instance at the
        # cursor. Preserve all other inherited fields, including materials.
        if item.get("parent"):
            row["parent"] = ""
        if item.get("visible") is False:
            row["visible"] = True
        source = "prefab:" + name
        add(source, name, "prefab", row, item)
        if file:
            book[source]["file"] = file
        if item.get("children"):
            # Relative IDs preserve parentage even when a root name itself contains a slash.
            members = doc.instances.expand([{**row, "id": ""}])
            book[source]["memberCount"] = len(members) - 1
            book[source]["members"] = [visual(members[k]) for k in list(members)[1:LIMIT]]
    for path in models:
        add(path, PurePosixPath(path).name, "model", {"mesh": {"model": path}})
    for item in files:
        if "probe" in item:
            path = item["path"]
            add(path, PurePosixPath(path).name, "probe", {"probe": {"map": path, "size": [8, 4, 8]}})
    return book


def listing(session, args):
    offset, limit, query = args.get("offset", 0), args.get("limit", 40), args.get("query", "")
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, "请检查分页范围。")
    require(isinstance(query, str), "请提供筛选关键字。")
    terms = query.casefold().split()
    items = []
    for entry in session.catalog.values():
        text = " ".join(entry.get(k, "") for k in ("source", "label", "kind", "file")).casefold()
        if all(word in text for word in terms):
            items.append({k: entry[k] for k in ("source", "kind", "label", "box", "file", "memberCount") if k in entry})
    return {
        "revision": session.revision,
        "scene": session.doc.scene,
        "total": len(items),
        "items": items[offset : offset + limit],
    }


def new_id(used, stem, explicit=None):
    reserved = {"__proto__", "prototype", "constructor"}
    if explicit is not None:
        require(
            isinstance(explicit, str)
            and 0 < len(explicit) <= 128
            and explicit.strip() == explicit
            and explicit.isprintable()
            and explicit not in reserved,
            "请使用 1 到 128 个可见字符的 ID。",
        )
        require(explicit not in used, "此 ID 在当前会话已使用。", "duplicate_id", id=explicit)
        key = explicit
    else:
        stem = re.sub(r"[^\w.-]+", "_", stem).strip("_.-")[:96] or "object"
        key, count = stem, 1
        stem = re.sub(r"_\d{2,}$", "", stem)
        while key in used or key in reserved:
            count += 1
            key = f"{stem}_{count:02}"
    used.add(key)
    return key


def placements(items, book, used):
    require(isinstance(items, list) and 1 <= len(items) <= LIMIT, "一次放置 1 到 64 个对象。")
    additions = []
    for item in items:
        require(
            isinstance(item, dict) and set(item) <= {"source", "id", "position", "rotation", "scale", "parent", "size"},
            "放置参数无效。",
        )
        source = item.get("source")
        require(isinstance(source, str) and source in book, "请从布景目录选择来源。", "unknown_asset", source=source)
        entry = book[source]
        stem = entry["label"] if entry["kind"] == "prefab" else PurePosixPath(source.lstrip("@")).stem
        key = new_id(used, stem, item.get("id"))
        row = {"id": key, **entry["row"]}
        if entry["kind"] == "collider":
            require(not item.get("parent") and "scale" not in item, "独立碰撞体不能有父级，请用 size 指定米数。")
            if "size" in item:
                row["body3d"] = {**row["body3d"], "size": vector(item["size"], "size")}
        else:
            require("size" not in item, "仅独立碰撞体可指定物理尺寸。")
        if "parent" in item:
            require(isinstance(item["parent"], str), "请指定父对象 ID。")
            row["parent"] = item["parent"]
        for field in ("position", "rotation", "scale"):
            if field in item:
                row[field] = vector(item[field], field)
        additions.append(row)
    return additions


def branch(doc, args):
    objects = doc.current["entities"]
    ids = args.get("ids")
    require(
        isinstance(ids, list)
        and 1 <= len(ids) <= LIMIT
        and all(isinstance(k, str) and k in objects for k in ids)
        and len(ids) == len(set(ids)),
        "请指定 1 到 64 个不同的场景对象 ID。",
        "unknown_entity",
    )
    children = {}
    for key, row in objects.items():
        children.setdefault(row.get("parent"), []).append(key)
    pending = list(ids)
    included = set()
    while pending:
        key = pending.pop()
        if key not in included:
            included.add(key)
            pending.extend(children.get(key, []))
    for key in ids:
        root = doc.instances.owner(key)
        require(root in included, f"请先选择预制件根对象 {root} 再整组操作。", "prefab_member", id=key, root=root)
    return ids, [key for key in objects if key in included]


def copies(doc, args, used):
    require(isinstance(args, dict) and set(args) <= {"ids", "step", "count"}, "复制参数无效。")
    objects = doc.current["entities"]
    ids, keys = branch(doc, args)
    rows = [key for key in keys if key in doc.rows]
    count = args.get("count", 1)
    require(
        type(count) is int and 1 <= count and count * len(rows) <= LIMIT,
        "每批最多复制 64 个对象，包含子对象。",
        "too_many_entities",
        size=len(rows),
    )
    step = vector(args.get("step", ZERO), "step")
    additions, selection = [], []
    cache = {}
    for n in range(1, count + 1):
        mapping = {key: new_id(used, key) for key in rows}
        for key in keys:
            if key not in mapping:
                root = doc.instances.owner(key)
                mapping[key] = mapping[root] + key[len(root) :]
        for key in rows:
            row = {**doc.rows[key], "id": mapping[key]}
            parent = objects[key].get("parent")
            if parent in mapping:
                row["parent"] = mapping[parent]
            elif any(step):
                origin = pose(objects, key, cache)[0]
                end = [p + n * d for p, d in zip(origin, step)]
                local = to_local(objects, key, "position", end)
                row["position"] = vector([round(v, 8) for v in local], "position")
            additions.append(row)
        selection.extend(mapping[key] for key in ids)
    return additions, selection


def plan(session, args):
    """Resolve all identities and references before touching the document."""
    require(session.dimension == "3d", "请在三维场景中布景。")
    require(args.get("scene", session.doc.scene) == session.doc.scene, "布景目标与当前场景不符。", "wrong_scene")
    require(set(args) - {"scene", "label"} in ({"add"}, {"copy"}, {"remove"}), "每批请指定一项 add、copy 或 remove。")
    used = (
        session.doc.origins.keys() | session.doc.instances.members.keys() | session.runtime.get("entities", {}).keys()
    )
    additions, removals, selected = [], [], []
    if "add" in args:
        additions = placements(args["add"], session.catalog, used)
        selected = [row["id"] for row in additions]
        label = f"放置 {len(additions)} 个对象"
    elif "copy" in args:
        additions, selected = copies(session.doc, args["copy"], used)
        label = f"复制 {len(additions)} 个对象"
    else:
        remove = args["remove"]
        require(isinstance(remove, dict) and set(remove) <= {"ids", "subtree"}, "移除参数无效。")
        ids, removals = branch(session.doc, remove)
        count = sum(key in session.doc.rows for key in removals)
        require(count <= LIMIT, "每批最多移除 64 个场景对象，包含子对象。", "too_many_entities", size=count)
        require(
            len(ids) == len(removals) or remove.get("subtree") is True,
            "还有未选中的子对象。请先核对移除范围。",
            "has_children",
            children=[key for key in removals if key not in ids],
        )
        label = f"移除 {len(removals)} 个对象"
    if any("prefab" in row for row in additions):
        # A generated child can alias a retired independent row even when
        # its new root ID is unused. Keep undo identities unambiguous.
        children = session.doc.instances.expand(additions).keys() - {row["id"] for row in additions}
        for key in children:
            require(key not in used, "预制件子对象 ID 已在使用。请更换实例 ID。", "duplicate_id", id=key)
    return {
        "revision": session.revision,
        "scene": session.doc.scene,
        "label": args.get("label", label),
        "additions": deepcopy(additions),
        "removals": removals,
        "selectedIds": selected,
    }
