"""Read live constraints or build an atomically applicable scene joint edit."""

from copy import deepcopy

from .document import body_fields, check_flags, entity_path, require


def describe():
    return {
        "read": {"op": "joints", "args": {"entity": "door"}},
        "live": {"op": "joints", "args": {"scope": "live", "id": "swing"}},
        "trial": {
            "op": "joints",
            "args": {
                "put": {
                    "id": "swing",
                    "type": "hinge",
                    "a": "post",
                    "b": "door",
                    "anchor": [0, 1, 0],
                    "axis": [0, 1, 0],
                    "limits": [-90, 90],
                }
            },
        },
        "replace": "Use replace=<old id> alongside a complete put. Optional unlock=true releases dynamic endpoints.",
        "remove": {"op": "joints", "args": {"remove": "swing"}},
        "apply": "Send changes to edit or transaction with the same base revision.",
    }


def trial(session, args):
    doc = session.doc
    terms = args.keys() - {"scene", "scope"}
    adding = "put" in args
    require(
        terms <= {"put", "replace", "unlock"} if adding else terms == {"remove"}, "请单独试算新增、替换或移除一个关节。"
    )
    current = doc.docs[doc.scene].get("joints3d", [])
    rows = list(current)
    old = args.get("replace" if adding else "remove")
    index = None
    if "replace" in args or not adding:
        require(isinstance(old, str) and old, "请提供原关节 ID。")
        index = next((i for i, row in enumerate(rows) if row["id"] == old), None)
        require(index is not None, "找不到原关节。", "unknown_joint", id=old)
    changes = []
    if adding:
        row = args["put"]
        require(
            isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k] for k in ("id", "a", "b", "type")),
            "请指定关节 ID、类型以及两端对象。",
        )
        require(type(args.get("unlock", False)) is bool, "unlock 必须是开关。")
        require(
            not any(i != index and item["id"] == row["id"] for i, item in enumerate(rows)),
            "关节 ID 已被使用。",
            "duplicate_joint",
            id=row["id"],
        )
        require(row["a"] != row["b"], "请连接两个不同的刚体。", "invalid_joint")
        pair = {row["a"], row["b"]}
        for i, item in enumerate(rows):
            if i != index and {item["a"], item["b"]} == pair:
                require(False, "两端已有其他关节。", "duplicate_pair", id=item["id"])
        dynamic = False
        for key in (row["a"], row["b"]):
            e = doc.current["entities"].get(key)
            body = body_fields(e) if e else None
            require(
                body is not None and not e.get("parent") and not body.get("sensor", False),
                "请选择本场景中带刚体的根对象，触发区不能连接。",
                "invalid_endpoint",
                id=key,
            )
            if body.get("type") == "dynamic":
                dynamic = True
                if body.get("lockRotation", True):
                    require(args.get("unlock"), "动态端需解除旋转锁。", "locked_body", id=key)
                    changes.append(dict(path=entity_path(key) + "/body3d", value={**body, "lockRotation": False}))
        require(dynamic, "至少有一端需要动态刚体，请先在碰撞体的动力学页设置。", "missing_dynamic")
        if index is None:
            rows.append(row)
        else:
            rows[index] = row
    else:
        rows.pop(index)
    if current != rows:
        changes.append({"path": "/joints3d", "value": rows or None})
    else:
        check_flags(rows, current, "/joints3d")
    if changes:
        # Run the same full scene validation as an edit, including references
        # and merged prefab overrides. Never stage a synthetic runtime entity.
        doc.materialize({**doc.patch, **{item["path"]: item["value"] for item in changes}})
    return {"revision": session.revision, "scene": doc.scene, "changes": deepcopy(changes)}


def listing(session, args):
    scope = args.get("scope", "draft")
    require(scope in ("draft", "live"), "请选择 draft 或 live。")
    if scope == "live":
        runtime = session.runtime
        require(
            runtime
            and runtime.get("scene") == session.route
            and runtime.get("content") == session.doc.content
            and not session.preview_error,
            "没有与草稿一致的现场。",
            "no_live_frame",
        )
        scene = runtime["scene"]
        time = {k: runtime.get(k) for k in ("frame", "ticks", "generation")}
        for key in ("ticks", "generation"):
            require(
                key not in args or type(args[key]) is int and args[key] == time[key],
                "现场时刻发生变化。",
                "wrong_tick",
                field=key,
            )
        rows = ({"id": key, **item} for key, item in runtime.get("joints3d", {}).items())
    else:
        doc = session.doc
        require(doc.three, "请选择三维场景。")
        scene = doc.scene
        require("ticks" not in args and "generation" not in args, "时刻检查仅适用于 live。")
        time = {}
        rows = doc.docs[scene].get("joints3d", [])
    require(args.get("scene", scene) == scene, "请核对目标场景。", "wrong_scene", scene=scene)
    if "remove" in args or "put" in args:
        require(scope == "draft", "只能编辑场景草稿里的关节。", "read_only")
        return trial(session, args)
    require(
        args.keys() <= {"scope", "scene", "id", "entity", "query", "limit", "offset", "ticks", "generation"},
        "请检查关节查询参数。",
    )
    offset, limit = args.get("offset", 0), args.get("limit", 32)
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 128, "请检查分页范围。")
    require(all(isinstance(args.get(k, ""), str) for k in ("query", "id", "entity")), "请使用字符串查询关节。")
    terms = args.get("query", "").casefold().split()
    items = []
    total = 0
    for row in rows:
        if "id" in args and args["id"] != row["id"]:
            continue
        if "entity" in args and args["entity"] not in (row["a"], row["b"]):
            continue
        if terms:
            text = " ".join(row[k] for k in ("id", "type", "a", "b")).casefold()
            if not all(term in text for term in terms):
                continue
        if offset <= total < offset + limit:
            items.append(deepcopy(row))
        total += 1
    return {"revision": session.revision, "scene": scene, "scope": scope, "items": items, "total": total, **time}
