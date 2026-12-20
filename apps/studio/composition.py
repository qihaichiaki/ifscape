"""Stable, reversible set dressing shared by Studio and CLI clients."""

from collections import ChainMap
from copy import deepcopy
from pathlib import PurePosixPath
import re

from toolchain.projects.prefabs import flatten, instance, source_path
from . import arrays, joint_transform, scatter
from .document import ANIMATION, LIGHT, require, valid_value, ZERO
from .instances import External
from .transforms import pose, rotation, mul

LIMIT = 64
VISUAL = ("mesh", "light", "probe", "decal", "rotation", "scale")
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


def describe():
    return {
        "preview": "plan",
        "apply": "compose",
        "limits": {
            "sceneRows": arrays.MAX_ROWS,
            "nodes": arrays.MAX_NODES,
            "points": arrays.MAX_POINTS,
            "brushStrokes": scatter.MAX_STROKES,
            "brushPoints": scatter.MAX_POINTS,
        },
        "pivot": "ids[-1]",
        "space": "world",
        "decal": {
            "source": "decal:assets/seal.png",
            "op": "placeInView",
            "requires": "d3d12",
            "apply": "Pass the returned add to compose to retain the hit mask and normal.",
        },
        "motion": {
            "source": "Model GLB/glTF. Get exact clip names and poses via motion {model, settings, tick}.",
            "fields": list(ANIMATION),
            "preview": "Use the returned pose as motion on catalog.preview or plan.add, then compose.add.",
        },
        "attachments": {
            "add": [{"source": "prefab:mantle", "parent": "actor", "parentNode": "spine_03"}],
            "space": "local to the final animated node, including scale",
            "grip": "Optional point [x,y,z] in prop coordinates. Position now targets this point in socket space, default [0,0,0].",
            "preview": "Use catalog.preview for the prefab mount offset and motion for exact node names.",
            "apply": "Pass add to plan and then compose. Omit local transforms to inherit prefab defaults.",
        },
        "terrainBrush": {
            "target": "<tile-id>",
            "surface": "terrain",
            "layer": "<name>",
            "minWeight": 0.5,
            "invertLayer": False,
            "center": [0, 0],
            "radius": 8,
            "seed": 7,
            "count": 12,
            "spacing": 1.25,
        },
        "instanceDraft": {
            "op": "plan",
            "options": {"instances": {"clusterSize": 64}},
            "source": "/instanceDraft/source",
            "bake": {
                "op": "instances.bake",
                "args": ["copy", "instances", "ticket"],
                "ticket": "/instanceDraft/ticket",
            },
            "redraw": {"op": "instances.read", "args": {"id": "<group>"}},
        },
        "examples": [
            {
                "add": [
                    {
                        "id": "courier",
                        "source": "assets/models/courier.glb",
                        "motion": {"animation": "wave", "time": 0.15, "loop": False},
                    }
                ]
            },
            {
                "copy": {
                    "ids": ["<id>"],
                    "grid": {"columns": 8, "rows": 4, "columnStep": [2, 0, 0], "rowStep": [0, 0.3, 2]},
                }
            },
            {"copy": {"ids": ["<id>"], "path": {"points": [[0, 0, 8], [6, 0, 8]], "spacing": 2, "align": True}}},
            {
                "copy": {
                    "ids": ["<id>"],
                    "scatter": {
                        "target": "<ground>",
                        "surface": "model",
                        "strokes": [[[0, 0], [4, 6]]],
                        "radius": 4,
                        "seed": 7,
                        "count": 20,
                        "spacing": 1.5,
                        "maxSlope": 35,
                        "minHeight": 0,
                        "anchor": "base",
                        "scale": [0.8, 1.2],
                        "yaw": [0, 360],
                        "align": True,
                        "strict": False,
                    },
                }
            },
        ],
    }


def visual(entity):
    fields = ["id", "parent", "parentNode", "position", "rotation", "scale"]
    if entity.get("visible", True):
        fields.extend(["mesh", "light", "probe", "decal"])
    return {name: entity[name] for name in fields if name in entity}


def preview(doc, candidate, plan, *, limit=LIMIT):
    """Fit complete groups across the draft in the observer's 64-node budget."""
    rows = plan["additions"]
    if "pattern" in plan:
        # Each copy repeats the same source rows. Sample before expanding
        # prefab children and applying defaults, after full scene validation.
        del plan["additions"]
        pattern = plan["pattern"]
        count = pattern["copies"]
        width = pattern["nodes"] // count
        stride = len(rows) // count
        limit -= int(pattern.get("surface", {}).get("kind") == "collider")
        groups = min(count, limit // width)
        if groups < count:
            picks = arrays.samples(plan["sites"], groups) if groups else [0]
            rows = [row for i in picks for row in rows[i * stride : (i + 1) * stride]]
    # Existing parents are already in the player. Keep their references,
    # without re-expanding every object in a large scene for a small preview.
    scene = {**candidate[doc.scene], "entities": rows}
    objects = doc.fields({**candidate, doc.scene: scene})["entities"]
    keys = list(objects)
    plan["visualCount"] = plan.get("pattern", {}).get("nodes", len(keys))
    if len(keys) > limit:
        # One oversized group can reference a parent listed after its child.
        # Retain the ancestors before truncating so the preview remains legal.
        inside = set(keys)
        order = {}

        def include(key):
            if key in inside and key not in order:
                include(objects[key].get("parent"))
                order[key] = None

        for key in keys:
            include(key)
            if len(order) >= limit:
                break
        keys = list(order)[:limit]
    plan["visuals"] = [visual(objects[key]) for key in keys]
    plan["bodies"] = {key: objects[key]["body3d"] for key in keys if "body3d" in objects[key]}


def vector(value, name):
    require(valid_value(value, ZERO), "请提供三维向量。", field=name)
    if name == "scale":
        require(all(abs(v) >= 1e-6 for v in value), "缩放不能为零。")
    return value


def grip_offset(values, defaults):
    """Store the model origin placing an arbitrary handle point at the requested socket offset."""
    grip = vector(values["grip"], "grip")
    target = vector(values.get("position", ZERO), "position")
    rot = vector(values.get("rotation", defaults.get("rotation", ZERO)), "rotation")
    scale = vector(values.get("scale", defaults.get("scale", [1, 1, 1])), "scale")
    delta = mul(rotation(rot), [x * s for x, s in zip(grip, scale)])
    return vector([x - y for x, y in zip(target, delta)], "position")


def prefab_entry(name, file, template, models):
    row = {"prefab": name}
    if template.get("parent"):
        row["parent"] = ""
    if template.get("parentNode"):
        row["parentNode"] = ""
    if template.get("visible") is False:
        row["visible"] = True
    # A blank root produces stable relative IDs and parent references.
    parts = flatten(instance({name: template}, {**row, "id": ""}))
    _, root = next(parts)
    model = root.get("mesh", {}).get("model")
    box = UNIT_BOX if model in ("@cube", "@sphere") else models.get(model, {}).get("box")
    entry = {
        "source": "prefab:" + name,
        "label": name,
        "kind": "prefab",
        "row": row,
        "box": box,
        "visual": {k: root[k] for k in VISUAL if k in root},
        "attachment": {
            "position": root.get("position", ZERO),
            "node": template.get("parentNode", ""),
            "rigid": bool(root.get("body3d") or root.get("body2d")),
        },
    }
    if file:
        entry["file"] = file
    if template.get("children"):
        members = []
        for count, (_, child) in enumerate(parts, 1):
            if count < LIMIT:
                members.append(visual(child))
        entry.update(members=members, memberCount=count)
    return entry


def catalog(doc, files):
    """Discover file names cheaply. Read external hierarchies on demand."""
    models = {f["path"]: f for f in files if f["type"] in ("glb", "gltf") and f["path"].startswith("assets/")}
    book = {}

    def add(source, label, kind, row):
        visual = {k: row[k] for k in VISUAL if k in row}
        if kind == "light":
            visual["light"] = {**LIGHT, **row["light"]}
        model = row.get("mesh", {}).get("model")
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
    declared = doc.docs[doc.scene].get("prefabs", {})
    used = dict.fromkeys(declared)
    linked = set()
    for name, definition in declared.items():
        item = doc.instances.templates[name]
        file = definition.get("source")
        if not name or not (file or any(k in item for k in ("mesh", "light", "probe", "children"))):
            continue
        linked.add(file)
        book["prefab:" + name] = prefab_entry(name, file, item, models)
    # Preserve a key during an undo/redo even if another file with the same
    # basename appeared in a different folder between resource reloads.
    reserved = {
        definition["source"]: name
        for name, definition in doc.instances.definitions.items()
        if name in doc.instances.dependencies
    }
    used.update(dict.fromkeys(reserved.values()))
    for file in sorted(f["path"] for f in files if source_path(f["path"]) and f["path"] not in linked):
        name = reserved.get(file) or new_id(used, PurePosixPath(file).name.removesuffix(".prefab.json"))
        source = "prefab:" + name
        book[source] = {
            "source": source,
            "label": name,
            "kind": "prefab",
            "file": file,
            "visual": {},
            "box": None,
            "pending": True,
        }
    for path in models:
        add(path, PurePosixPath(path).name, "model", {"mesh": {"model": path}})
    for item in files:
        if "probe" in item:
            path = item["path"]
            add(path, PurePosixPath(path).name, "probe", {"probe": {"map": path, "size": [8, 4, 8]}})
    return book


def resolve(session, source, *, include=False):
    book = session.catalog
    if isinstance(source, str) and source.startswith("decal:"):
        from PIL import Image

        texture = source.removeprefix("decal:")
        require(
            texture.startswith("assets/")
            and texture.lower().endswith((".png", ".jpg", ".jpeg"))
            and any(row["path"] == texture for row in session.files),
            "请使用已载入工程的 PNG 或 JPEG 图片。",
            "unknown_asset",
            source=source,
        )
        try:
            with Image.open(session.project.path / texture) as image:
                w, h = image.size
        except (OSError, ValueError, Image.DecompressionBombError):
            require(False, "无法读取贴花图片。", "invalid_asset", source=source)
        span = max(w, h)
        row = {"decal": {"texture": texture}, "scale": [w / span, h / span, 0.12]}
        return dict(source=source, label=PurePosixPath(texture).stem, kind="decal", row=row, visual=row, box=None)
    if source_path(source):
        matches = [entry["source"] for entry in book.values() if entry.get("file") == source]
        require(
            len(matches) <= 1, "此文件对应多种预制件，请指定目录中的名称。", "ambiguous_prefab", alternatives=matches
        )
        if matches:
            source = matches[0]
    require(isinstance(source, str) and source in book, "请从布景目录选择来源。", "unknown_asset", source=source)
    entry = book[source]
    if not entry.get("pending"):
        return entry
    name, file = entry["label"], entry["file"]
    asset = External(session.project, name, file, session.versions)
    if include:
        session.doc.instances.include(asset)
    return prefab_entry(name, file, asset.template, {item["path"]: item for item in session.files})


def listing(session, args):
    offset, limit, query = args.get("offset", 0), args.get("limit", 40), args.get("query", "")
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, "请检查分页范围。")
    require(isinstance(query, str), "请提供筛选关键字。")
    terms = query.casefold().split()
    files = {f["path"]: f for f in session.files}
    items, total = [], 0
    for entry in session.catalog.values():
        model = entry.get("visual", {}).get("mesh", {}).get("model", "")
        file = files.get(model, {})
        if terms:
            names = [entry.get(k, "") for k in ("source", "label", "kind", "file")]
            names.extend([model, *file.get("clips", ())])
            names.extend(m.get("name", "") for m in file.get("materials", ()))
            if file.get("clips"):
                names.append("动画 动作 animated")
            if file.get("geometry", {}).get("joints"):
                names.append("角色 蒙皮 骨骼 skinned")
            if file.get("ground"):
                names.append("地形 terrain")
            text = " ".join(str(word) for word in names).casefold()
            if not all(word in text for word in terms):
                continue
        total += 1
        if not offset < total <= offset + limit:
            continue
        row = {
            k: entry[k] for k in ("source", "kind", "label", "box", "file", "memberCount", "attachment") if k in entry
        }
        if entry["kind"] == "prefab":
            row["registered"] = entry["label"] in session.doc.docs[session.doc.scene].get("prefabs", {})
        if file:
            row.update(
                model=model,
                bytes=file["bytes"],
                geometry=file.get("geometry", {}),
                clips=file.get("clips", [])[:32],
                materials=[m.get("name", "") for m in file.get("materials", [])[:32]],
            )
        items.append(row)
    return {
        "revision": session.revision,
        "scene": session.doc.scene,
        "total": total,
        "items": items,
    }


def reserved_ids(session):
    # A plan writes only to the first mapping. Include retired objects needed
    # for undo, prefab children and entities generated by the current player.
    return ChainMap({}, session.doc.origins, session.doc.instances.members, session.runtime.get("entities", {}))


def new_id(used, stem, explicit=None, *, counters=None):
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
        key = stem
        stem = re.sub(r"_\d{2,}$", "", stem)
        count = counters.get(stem, 1) if counters is not None else 1
        while key in used or key in reserved:
            count += 1
            key = f"{stem}_{count:02}"
        if counters is not None:
            counters[stem] = count
    used[key] = None
    return key


def opening_pose(session, entry, options):
    """Attach just the requested mesh fields. Catalog entries are shared by all placements."""
    require(entry.get("kind") == "model", "开局动作只能用于 GLB 或 glTF 模型。")
    require(
        isinstance(options, dict) and all(k in ANIMATION and valid_value(v, ANIMATION[k]) for k, v in options.items()),
        "请检查开局动作的字段和类型。",
    )
    require(
        0 <= options.get("blendWeight", 0) <= 1
        and options.get("fadeSeconds", 0) >= 0
        and (options.get("blendAnimation") or not (options.get("blendWeight") or options.get("fadeSeconds"))),
        "混合需要目标动作、0 到 1 的权重和非负的过渡时长。",
    )
    source = entry["source"]
    clips = next(file for file in session.files if file["path"] == source).get("clips")
    for key in ("animation", "blendAnimation"):
        clip = options.get(key)
        if clip:
            require(clips is not None, "无法核对该模型的动作列表，请先检查模型。", "unknown_clips", model=source)
            require(
                clip in clips, "模型没有该动作。", "missing_clip", model=source, clip=clip, field=key, clips=clips[:32]
            )
    values = {k: v for k, v in options.items() if v != ANIMATION[k]}
    mesh = {**entry["row"]["mesh"], **values}
    return {**entry, "row": {**entry["row"], "mesh": mesh}, "visual": {**entry["visual"], "mesh": mesh}}


def placements(items, session, used):
    require(isinstance(items, list) and 1 <= len(items) <= LIMIT, "一次放置 1 到 64 个对象。")
    additions, resolved = [], {}
    for item in items:
        require(
            isinstance(item, dict)
            and set(item)
            <= {
                "source",
                "id",
                "position",
                "rotation",
                "scale",
                "decalMask",
                "parent",
                "parentNode",
                "size",
                "light",
                "motion",
                "capsules",
                "hulls",
                "grip",
            },
            "放置参数无效。",
        )
        source = item.get("source")
        require(isinstance(source, str), "请从布景目录选择来源。", "unknown_asset", source=source)
        if source not in resolved:
            resolved[source] = resolve(session, source, include=True)
        entry = resolved[source]
        if "motion" in item:
            entry = opening_pose(session, entry, item["motion"])
        stem = entry["label"] if entry["kind"] == "prefab" else PurePosixPath(source.lstrip("@")).stem
        if entry["kind"] == "prefab" and item.get("parentNode") and isinstance(item.get("parent"), str):
            # Do not consume a bare prefab name such as 'mantle' that the
            # game script may use later for a dynamically spawned instance.
            stem = f"{item['parent']}_{stem}"
        key = new_id(used, stem, item.get("id"))
        row = {"id": key, **entry["row"]}
        if "decalMask" in item:
            mask = item["decalMask"]
            require(
                entry["kind"] == "decal" and type(mask) is int and 1 <= mask <= 65535,
                "贴花接收层需要 1 到 65535 的整数。",
            )
            row["decal"] = {**row["decal"], "mask": mask}
        colliders = {k: item[k] for k in ("capsules", "hulls") if k in item}
        if colliders:
            cloth = (entry.get("visual", {}).get("mesh") or {}).get("cloth")
            require(
                entry["kind"] == "prefab"
                and isinstance(cloth, dict)
                and all(isinstance(v, list) for v in colliders.values()),
                "仅布料预制件支持碰撞胶囊和蒙皮凸体列表。",
            )
            row["mesh"] = {"cloth": colliders}
        if "light" in item:
            options = item["light"]
            require(
                source in ("@spot", "@point")
                and isinstance(options, dict)
                and all(k in LIGHT and valid_value(v, LIGHT[k]) for k, v in options.items()),
                "仅内置灯具支持 light。请检查灯光字段名、类型与颜色字符串。",
            )
            row["light"] = {**row["light"], **options}
        if entry["kind"] == "collider":
            require(not item.get("parent") and "scale" not in item, "独立碰撞体不能有父级，请用 size 指定米数。")
            if "size" in item:
                row["body3d"] = {**row["body3d"], "size": vector(item["size"], "size")}
        else:
            require("size" not in item, "仅独立碰撞体可指定物理尺寸。")
        if "parent" in item:
            require(isinstance(item["parent"], str), "请指定父对象 ID。")
            row["parent"] = item["parent"]
        if "parentNode" in item:
            node = item["parentNode"]
            require(row.get("parent") and isinstance(node, str) and node, "请指定父级和 glTF 节点名或 #编号。")
            row["parentNode"] = node
        for field in ("position", "rotation", "scale"):
            if field in item:
                row[field] = vector(item[field], field)
        if "grip" in item:
            require(row.get("parentNode"), "请先指定挂点骨骼，再设置握点。")
            row["position"] = grip_offset(item, entry["visual"])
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
    content, children = getattr(doc, "_plan_children", (None, None))
    if content != doc.content:
        children = {}
        for key, row in objects.items():
            if parent := row.get("parent"):
                children.setdefault(parent, []).append(key)
        doc._plan_children = (doc.content, children)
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


def copies(session, args, used, preview, *, terrain=None):
    doc = session.doc
    require(
        isinstance(args, dict)
        and (
            set(args) <= {"ids", "step", "count"} or set(args) in ({"ids", "grid"}, {"ids", "path"}, {"ids", "scatter"})
        ),
        "请单独指定直线步进、网格 grid、路线 path 或表面散布 scatter。",
    )
    objects = doc.current["entities"]
    ids, keys = branch(doc, args)
    rows = [key for key in keys if key in doc.rows]
    additions, selection = [], []
    cache, counters, details = {}, {}, {}
    if "grid" in args or "path" in args or "scatter" in args:
        if "scatter" in args:
            origin, sites, pattern, details["normals"] = scatter.generate(
                session, args["scatter"], ids, keys, rows, cache, terrain=terrain
            )
        else:
            origin = vector(pose(objects, ids[-1], cache)[0], "origin")
            spec, generate = (args["grid"], arrays.grid) if "grid" in args else (args["path"], arrays.path)
            sites, pattern = generate(spec, origin, len(rows), len(keys))
        count = len(sites)
        pattern.update(
            pivot=ids[-1],
            origin=origin,
            copies=count,
            sceneRows=count * len(rows),
            nodes=count * len(keys),
            selectLast=count * len(ids) > LIMIT,
        )
        details["pattern"] = pattern
        if preview or "scatter" in args:
            details["sites"] = [[round(v, 8) for v in site] for site, *_ in sites]
    else:
        count = args.get("count", 1)
        require(
            type(count) is int and 1 <= count and count * len(rows) <= LIMIT,
            "每批最多复制 64 个对象，包含子对象。",
            "too_many_entities",
            size=len(rows),
        )
        step = vector(args.get("step", ZERO), "step")
        origin = ZERO
        sites = [([n * d for d in step], 0) for n in range(1, count + 1)]
    joints = doc.docs[doc.scene].get("joints3d", [])
    selected = set(rows)
    links = [joint for joint in joints if joint["a"] in selected and joint["b"] in selected]
    joint_ids = {joint["id"]: None for joint in joints}
    joint_counters = {}
    for site, yaw, *extras in sites:
        mapping = {key: new_id(used, key, counters=counters) for key in rows}
        for key in keys:
            if key not in mapping:
                root = doc.instances.owner(key)
                mapping[key] = mapping[root] + key[len(root) :]
        for key in rows:
            row = {**doc.rows[key], "id": mapping[key]}
            parent = objects[key].get("parent")
            if parent in mapping:
                row["parent"] = mapping[parent]
            elif yaw or site != origin or extras:
                row.update(
                    arrays.place_root(objects, key, cache, origin, site, yaw, *extras, row=row if extras else None)
                )
            additions.append(row)
        if links:
            normal, factor = extras or (None, 1)
            turn = arrays.surface_turn(yaw, normal)
            for joint in links:
                row = joint_transform.remap(joint, origin, site, turn, factor)
                row.update(
                    id=new_id(joint_ids, joint["id"], counters=joint_counters),
                    a=mapping[joint["a"]],
                    b=mapping[joint["b"]],
                )
                details.setdefault("jointAdditions", []).append(deepcopy(row))
        selection.extend(mapping[key] for key in ids)
    if len(selection) > LIMIT:
        selection = selection[-len(ids) :]
    return additions, selection, details


def plan(session, args, *, preview=False, terrain=None):
    """Resolve all identities and references before touching the document."""
    require(session.dimension == "3d", "请在三维场景中布景。")
    require(args.get("scene", session.doc.scene) == session.doc.scene, "布景目标与当前场景不符。", "wrong_scene")
    require(set(args) - {"scene", "label"} in ({"add"}, {"copy"}, {"remove"}), "每批请指定一项 add、copy 或 remove。")
    used = reserved_ids(session)
    additions, removals, selected = [], [], []
    details = {}
    if "add" in args:
        additions = placements(args["add"], session, used)
        selected = [row["id"] for row in additions]
        label = f"放置 {len(additions)} 个对象"
    elif "copy" in args:
        additions, selected, details = copies(session, args["copy"], used, preview, terrain=terrain)
        action = {"grid": "网格阵列", "path": "路线阵列", "scatter": "表面散布"}.get(
            details.get("pattern", {}).get("kind"), "复制"
        )
        label = f"{action} {len(additions)} 个对象"
    else:
        remove = args["remove"]
        require(
            isinstance(remove, dict)
            and set(remove) <= {"ids", "subtree", "joints"}
            and type(remove.get("joints", False)) is bool,
            "移除参数无效。",
        )
        ids, removals = branch(session.doc, remove)
        removed = set(removals)
        linked = [
            row["id"]
            for row in session.doc.docs[session.doc.scene].get("joints3d", [])
            if row["a"] in removed or row["b"] in removed
        ]
        if linked:
            details["jointRemovals"] = linked
        count = sum(key in session.doc.rows for key in removals)
        require(count <= LIMIT, "每批最多移除 64 个场景对象，包含子对象。", "too_many_entities", size=count)
        require(
            len(ids) == len(removals) or remove.get("subtree") is True,
            "还有未选中的子对象。请先核对移除范围。",
            "has_children",
            children=[key for key in removals if key not in ids],
        )
        label = f"移除 {len(removals)} 个对象"
    declarations = {}
    if any("prefab" in row for row in additions):
        registered = session.doc.docs[session.doc.scene].get("prefabs", {})
        for row in additions:
            name = row.get("prefab")
            if name and name not in registered:
                declarations[name] = session.doc.instances.definitions[name]
        # A generated child can alias a retired independent row even when
        # its new root ID is unused. Keep undo identities unambiguous.
        children = session.doc.instances.expand(additions).keys() - {row["id"] for row in additions}
        for key in children:
            require(key not in used, "预制件子对象 ID 已在使用。请更换实例 ID。", "duplicate_id", id=key)
    return {
        **details,
        "revision": session.revision,
        "scene": session.doc.scene,
        "label": args.get("label", label),
        "declarations": declarations,
        "additions": deepcopy(additions),
        "removals": removals,
        "selectedIds": selected,
    }
