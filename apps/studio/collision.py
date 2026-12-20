"""Body3D inspection and draft-only fit plans shared by Studio and local CLI clients."""

from math import hypot

from .document import BODY, body_fields, check_value, entity_path, require
from .transforms import UNITS, mul, pose, rotation

SHAPES = ("box", "sphere", "capsule", "mesh")
UNIT = [[-0.5] * 3, [0.5] * 3]


def center(entity, body):
    local = mul(rotation(entity["rotation"]), body.get("localOffset", BODY["localOffset"]))
    return [round(a + b + c, 8) for a, b, c in zip(entity["position"], body.get("offset", BODY["offset"]), local)]


def fits(entities, key, children, boxes):
    """Measure rest-pose meshes in the root body's frame, with scale applied exactly once."""
    scale = entities[key]["scale"]
    axes = [[n * k for n in axis] for axis, k in zip(UNITS, scale)]
    cache = {key: ([0, 0, 0], axes, UNITS)}
    pending = [key]
    count, lo, hi = 0, [float("inf")] * 3, [float("-inf")] * 3
    while pending:
        child = pending.pop()
        pending.extend(children.get(child, ()))
        model = entities[child].get("mesh", {}).get("model")
        if not model:
            continue
        box = UNIT if model in ("@cube", "@sphere") else boxes.get(model)
        if not box:
            return {"error": f"{child} 的模型没有可用边界。"}
        count += 1
        origin, axes, _ = pose(entities, child, cache)
        middle = mul(axes, [(a + b) * 0.5 for a, b in zip(*box)])
        half = [(b - a) * 0.5 for a, b in zip(*box)]
        for i, row in enumerate(zip(*axes)):
            extent = hypot(*row) * 0.5 if model == "@sphere" else sum(abs(a * b) for a, b in zip(row, half))
            p = origin[i] + middle[i]
            lo[i] = min(lo[i], p - extent)
            hi[i] = max(hi[i], p + extent)
    if not count:
        return {"error": "对象和子层级中没有可贴合的模型。"}
    size = [max(0.001, round(b - a, 7)) for a, b in zip(lo, hi)]
    pivot = [round((a + b) * 0.5, 7) for a, b in zip(lo, hi)]
    # A sphere and a Y capsule match the widest axis, not all box corners.
    diameter = max(size[0], size[2])
    # A weapon or an outstretched arm can dominate the horizontal bounds.
    # Offer a separate, editable starting point for upright actors.
    shoulder = round(size[1] * 0.36, 7)
    stance = [0 if i != 1 and lo[i] <= 0 <= hi[i] else pivot[i] for i in range(3)]
    return {
        "models": count,
        "localOffset": pivot,
        "box": size,
        "sphere": [max(size)] * 3,
        "capsule": [diameter, max(size[1], round(diameter * 1.001 + 0.001, 7)), diameter],
        "character": {"shape": "capsule", "size": [shoulder, size[1], shoulder], "localOffset": stance},
    }


def plan(item, args):
    key, body, path = item["id"], item["body3d"], item["path"]
    require("blocked" not in item, item.get("blocked", ""), "invalid_collider", id=key)
    if args.get("remove"):
        result = None
    elif args.get("inherit"):
        result = item.get("inherited")
    else:
        result = dict(body or {})
        if shape := args.get("fit"):
            fit = item["fit"]
            result["offset"] = [0, 0, 0]
            if shape == "mesh":
                # A surface already occupies its authored position; a box
                # fit's centre would incorrectly displace the mesh.
                result.update(shape="mesh", type="static", localOffset=[0, 0, 0])
                if any(result.get("angularVelocity", [])):
                    result["angularVelocity"] = [0, 0, 0]
                result.pop("model", None)
            elif shape not in fit:
                require(False, fit.get("error", "无法贴合。"), "missing_bounds", id=key)
            elif shape == "character":
                result.update(fit[shape])
            else:
                result.update(shape=shape, size=fit[shape], localOffset=fit["localOffset"])
        result.update(args.get("set", {}))
        primitive = result.get("shape") != "mesh" and "model" not in args.get("set", {})
        if primitive or result.get("model") == "":
            result.pop("model", None)
    check_value(path, result, body)
    if result != body:
        return {"path": path, "value": result}


def listing(session, args):
    doc, runtime = session.doc, session.runtime
    require(
        args.keys()
        <= {
            "scene",
            "scope",
            "query",
            "ids",
            "offset",
            "limit",
            "only",
            "suggest",
            "set",
            "fit",
            "remove",
            "inherit",
            "generation",
            "ticks",
        },
        "不支持的碰撞体查询参数。",
    )
    scope = args.get("scope", "draft")
    require(scope in ("draft", "live"), "请选择 draft 或 live。")
    live = scope == "live"
    if live:
        require(
            runtime.get("scene") == session.route
            and runtime.get("content") == doc.content
            and not session.preview_error
            and isinstance(runtime.get("entities"), dict),
            "还没有与当前草稿匹配的运行现场。",
            "no_live_frame",
        )
        for k in ("ticks", "generation"):
            require(
                k not in args or type(args[k]) is int and args[k] == runtime.get(k),
                "运行时刻已改变。",
                "wrong_tick",
                field=k,
            )
    else:
        require(doc.three, "请选择三维场景。")
        require("ticks" not in args and "generation" not in args, "时刻检查仅适用于 live。")
    scene = runtime["scene"] if live else doc.scene
    require(args.get("scene", scene) == scene, "请核对当前场景。", "wrong_scene", scene=scene)
    entities = runtime["entities"] if live else doc.current["entities"]
    ids, query = args.get("ids"), args.get("query", "")
    offset, limit = args.get("offset", 0), args.get("limit", 64 if ids else 24)
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 64, "请检查分页范围。")
    require(isinstance(query, str) and len(query) <= 512, "请提供筛选关键字。")
    only = args.get("only", "all" if ids is not None else "body")
    require(only in ("body", "sensor", "solid", "all", "missing"), "请检查碰撞体筛选条件。")
    if ids is not None:
        require(
            isinstance(ids, list)
            and 1 <= len(ids) <= 64
            and all(isinstance(k, str) and k in entities for k in ids)
            and len(ids) == len(set(ids)),
            "请选择本场景中 1 到 64 个不同对象。",
            "unknown_entity",
        )
    require(all(type(args.get(k, False)) is bool for k in ("suggest", "remove", "inherit")), "需要布尔选项。")
    edit = "set" in args or "fit" in args
    editing = edit or args.get("remove") or args.get("inherit")
    suggest = args.get("suggest") or "fit" in args
    if suggest or editing:
        require(
            not live and ids is not None and not query and only == "all" and offset == 0 and limit >= len(ids),
            "请指定完整的开局场景 ID 列表。",
        )
    if editing:
        require(
            sum((edit, args.get("remove", False), args.get("inherit", False))) == 1,
            "一次只能选择设置、移除或恢复继承。",
        )
        require(
            "fit" not in args or args["fit"] in (*SHAPES, "character"),
            "请指定 box、sphere、capsule、mesh 或 character。",
        )
        require(isinstance(args.get("set", {}), dict), "set 必须是刚体属性对象。")
    children = {}
    if suggest:
        boxes = {f["path"]: f["box"] for f in session.files if "box" in f}
        for key, e in entities.items():
            if parent := e.get("parent"):
                children.setdefault(parent, []).append(key)
    terms = query.casefold().split()
    count, items = 0, []
    for key in ids if ids is not None else entities:
        entity = entities[key]
        body = body_fields(entity)
        sensor = body is not None and body.get("sensor", False)
        if only == "missing" and body is not None or only not in ("missing", "all") and body is None:
            continue
        if only == "sensor" and not sensor or only == "solid" and sensor:
            continue
        model = entity.get("mesh", {}).get("model", "")
        source = (body.get("model") or model) if body and body.get("shape") == "mesh" else ""
        prefab = entity.get("prefab", "")
        if terms:
            values = {**BODY, **body} if body is not None else {}
            kind = ("sensor 触发区" if sensor else "solid 阻挡") if body is not None else ""
            text = " ".join(
                [key, model, source, prefab, kind, values.get("type", ""), values.get("shape", "")]
            ).casefold()
            if not all(term in text for term in terms):
                continue
        count += 1
        if not offset < count <= offset + limit:
            continue
        item = {k: entity[k] for k in ("id", "position", "rotation", "scale", "parent", "prefab") if entity.get(k)}
        item["body3d"] = body
        if model:
            item["model"] = model
        if source:
            item["collisionModel"] = source
        if body is not None:
            item["center"] = center(entity, body)
        if not live:
            item["path"] = entity_path(key) + "/body3d"
            if prefab:
                item["inherited"] = body_fields(doc.instances.templates[prefab])
            if entity.get("parent"):
                item["blocked"] = "刚体只能挂在根对象。请选择父级。"
            elif "body2d" in entity:
                item["blocked"] = "此对象已有二维刚体。"
            elif body is not None and body.get("shape", "box") not in SHAPES:
                item["blocked"] = "此形状暂时只能查看。"
            elif source.startswith("@"):
                item["blocked"] = "程序生成的碰撞网格请在游戏代码中调整。"
            elif suggest:
                item["fit"] = fits(entities, key, children, boxes)
        items.append(item)
    result = {
        "revision": session.revision,
        "scope": scope,
        "scene": scene,
        "total": count,
        "items": items,
        "defaults": BODY,
    }
    if live:
        result.update({k: runtime.get(k) for k in ("frame", "generation", "ticks")})
        shown = {item["id"] for item in items}
        contacts = [r for r in runtime.get("contacts", []) if r["a"] in shown or r["b"] in shown]
        result.update(contacts=contacts[:64], contactCount=len(contacts))
    elif editing:
        changes = [change for item in items if (change := plan(item, args))]
        if changes:
            doc.materialize({**doc.patch, **{row["path"]: row["value"] for row in changes}})
        result["changes"] = changes
    return result
