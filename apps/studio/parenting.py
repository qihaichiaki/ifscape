"""Edit authored parent links without changing the world-space affine pose."""

from math import copysign, dist, hypot, isclose

from . import composition
from .document import ZERO, entity_path, require
from .transforms import angles, coordinates, determinant, dot, matrix, mul, node_pose, pose, rotation

ACTIONS = {"reparent", "group", "ungroup"}
TRS = ("position", "rotation", "scale")


def describe():
    return {
        "preview": "plan",
        "apply": "compose",
        "reparent": {"ids": ["glow"], "parent": "lantern"},
        "attach": {"reparent": {"ids": ["lantern"], "parent": "hero", "parentNode": "hand_r", "local": {}}},
        "socket": "Use a unique glTF name or #index. Omit local to preserve the authored world pose in Studio. "
        "Pass local TRS to snap to a node, or add with parent and parentNode. motion.nodeFrames samples live poses.",
        "detach": {"reparent": {"ids": ["glow"], "parent": ""}},
        "group": {"ids": ["lantern", "glow"], "id": "street", "pivot": "center"},
        "ungroup": {"id": "street"},
        "pose": "Preserve world transforms. Reject cycles, physics roots, prefab interiors and unrepresentable shear.",
        "pivot": "Center of selected root origins, last selected origin, or world [x,y,z].",
    }


def same_basis(a, b, precision=1e-10):
    return all(dist(u, v) <= precision * hypot(*v) for u, v in zip(a, b))


def basis(turn, scale):
    return [[n * k for n in column] for column, k in zip(rotation(turn), scale)]


def decompose(columns, previous, original, key, precision):
    # Many equivalent signed TRS representations exist. Preserve the authored
    # one whenever possible, especially when dropping back onto an old parent.
    for row in (original, previous):
        if same_basis(basis(row["rotation"], row["scale"]), columns):
            return row["rotation"], row["scale"]
    size = composition.vector([copysign(hypot(*v), k) for v, k in zip(columns, previous["scale"])], "scale")
    turn = [[n / k for n in v] for v, k in zip(columns, size)]
    if determinant(turn) < 0:
        # Changing handedness needs one extra reflection. Choose the column
        # that keeps the new orientation closest to the old local orientation.
        old = rotation(previous["rotation"])
        i = min(range(3), key=lambda n: dot(turn[n], old[n]))
        turn[i] = [-x for x in turn[i]]
        size[i] = -size[i]
    euler = angles(turn)
    require(
        same_basis(basis(euler, size), columns, precision),
        f"{key} 在新父级下需要剪切变换。请先改用等比缩放的父级，或连同原父级一起编组。",
        "sheared_transform",
        id=key,
    )
    return euler, size


def local_position(point, parent, axes, det):
    return composition.vector(coordinates(axes, [x - y for x, y in zip(point, parent)], det), "position")


def component(x, initial, current):
    # The sparse JSON writer preserves unchanged tokens. Match their numeric
    # representation so a fresh load computes the same content fingerprint.
    for n in (initial, current):
        if isclose(x, n, abs_tol=1e-12, rel_tol=1e-13):
            return n
    return int(x) if int(x) == x else x


def common_parent(entities, keys):
    def ancestors(key):
        chain = []
        while key := entities[key].get("parent"):
            chain.append(key)
        return reversed(chain)

    parent = ""
    for layer in zip(*(ancestors(k) for k in keys)):
        if len(set(layer)) != 1:
            break
        parent = layer[0]
    return parent


def new_group(session, params, ids, roots, cache):
    entities = session.doc.current["entities"]
    key = composition.new_id(composition.reserved_ids(session), "group", params.get("id"))
    parent = common_parent(entities, roots)
    origin, axes, _ = pose(entities, parent, cache)
    pivot = params.get("pivot", "center")
    if pivot == "center":
        points = [pose(entities, k, cache)[0] for k in roots]
        pivot = [round((min(v) + max(v)) / 2, 12) for v in zip(*points)]
    elif pivot == "last":
        pivot = pose(entities, ids[-1], cache)[0]
    else:
        composition.vector(pivot, "pivot")
    pos = local_position(pivot, origin, axes, determinant(axes))
    row = {"id": key}
    if parent:
        row["parent"] = parent
    if pos != ZERO:
        row["position"] = pos
    return row, pivot, axes


def release(doc, key):
    require(isinstance(key, str) and key in doc.rows, "请选择场景中的组。", "unknown_entity")
    raw = doc.rows[key]
    require(
        raw.keys() <= {"id", *TRS, "parent", "visible"} and raw.get("visible", True),
        "只能解散只含变换的空父级。要保留父对象及其组件，请将子对象拖出。",
        "not_group",
        id=key,
    )
    children = [k for k, row in doc.current["entities"].items() if row.get("parent") == key]
    require(children, "该对象没有子级。", "not_group", id=key)
    require(len(children) <= composition.LIMIT, "一次最多解散含 64 个直接子对象的组。请先分批拖出。")
    return children, raw.get("parent", "")


def stage(doc, patch, key, parent, origin, axes, det, cache, node, local):
    row = doc.current["entities"][key]
    require(
        not parent or "body3d" not in row and "body2d" not in row,
        f"{key} 带有物理组件，必须保留在场景根。可把外观和灯光挂到它下面。",
        "physics_root",
        id=key,
    )
    prefix = entity_path(key) + "/"
    old = {name: doc.target(prefix + name, doc.first, doc.origins)[2] for name in ("parent", "parentNode", *TRS)}
    # Runtime node columns are float32. Their roundoff should not be
    # mistaken for shear in an otherwise rigid animated bone.
    precision = 1e-5 if node or row.get("parentNode") else 1e-7
    if local is not None:
        pos, euler, size = (composition.vector(local.get(k, [1, 1, 1] if k == "scale" else ZERO), k) for k in TRS)
    else:
        point, frame, _ = pose(doc.current["entities"], key, cache)
        pos = local_position(point, origin, axes, det)
        cols = [coordinates(axes, column, det) for column in frame]
        euler, size = decompose(cols, row, old, key, precision)
    result = dict(id=key, before=row.get("parent", ""), parent=parent, position=pos, rotation=euler, scale=size)
    if node or row.get("parentNode"):
        result.update(parentNode=node, beforeNode=row.get("parentNode", ""))
    for name, value in old.items():
        path = prefix + name
        next_value = result.get(name, "")
        if name in TRS:
            result[name] = next_value = [component(x, a, b) for x, a, b in zip(next_value, value, row[name])]
        if value == next_value:
            patch.pop(path, None)
        else:
            patch[path] = next_value
    if local is not None:
        return result
    world = [v + o for v, o in zip(mul(axes, result["position"]), origin)]
    require(
        dist(point, world) <= 1e-7
        and same_basis(matrix(axes, basis(result["rotation"], result["scale"])), frame, precision),
        f"{key} 在新父级下精度不足，无法保持世界姿态。",
        "unstable_transform",
        id=key,
    )
    return result


def prepare(session, args):
    doc = session.doc
    require(doc.three, "请在三维场景中调整层级。")
    require(args.get("scene", doc.scene) == doc.scene, "目标与当前场景不符。", "wrong_scene")
    names = set(args) - {"scene", "label"}
    require(len(names) == 1 and names <= ACTIONS, "请单独指定 reparent、group 或 ungroup。")
    name = names.pop()
    params = args[name]
    options = {"reparent": {"ids", "parent", "parentNode", "local"}, "group": {"ids", "id", "pivot"}, "ungroup": {"id"}}
    require(isinstance(params, dict) and params.keys() <= options[name], "请检查层级操作参数。")
    entities = doc.current["entities"]
    additions, removals, cache = [], [], {}
    node = params.get("parentNode", "")
    local = params.get("local")
    require(isinstance(node, str) and (not node or params.get("parent")), "挂点需要指定父对象和节点。")
    require(
        "local" not in params or node and isinstance(local, dict) and local.keys() <= set(TRS),
        "local 仅用于挂点的局部 position、rotation 和 scale。",
    )
    if name == "ungroup":
        key = params.get("id")
        roots, parent = release(doc, key)
        removals.append(key)
        selected = roots
        origin, axes, _ = pose(entities, parent, cache)
        title = "解散组"
    else:
        ids, branch = composition.branch(doc, params)
        inside = set(branch)
        roots = [k for k in ids if entities[k].get("parent") not in inside]
        if name == "group":
            require(
                not any(entities[k].get("parentNode") for k in roots),
                "请连同角色编组，或先将道具从挂点摘下。",
                "attached_group",
            )
            row, origin, axes = new_group(session, params, ids, roots, cache)
            additions.append(row)
            parent = row["id"]
            selected = [parent]
            title = "编组"
        else:
            parent = params.get("parent")
            require(
                isinstance(parent, str) and (not parent or parent in entities),
                "请选择父对象，空字符串代表场景根。",
                "unknown_parent",
            )
            require(not parent or parent in doc.rows, "请挂到预制件根对象，内部层级由源文件决定。", "prefab_member")
            require(parent not in inside, "不能把对象挂到自己或后代上。", "parent_cycle")
            target = pose(entities, parent, cache)
            if node:
                mesh = entities[parent].get("mesh", {})
                require(
                    mesh.get("model", "").endswith((".glb", ".gltf")) and not mesh.get("instances"),
                    "挂点需要带独立 glTF 模型的父对象。",
                )
                if local is None:
                    columns = session.frames.resolve(session.frames.signature(mesh), [node])[node]
                    target = node_pose(target, columns)
            origin, axes, _ = target
            selected = ids
            title = "挂接到 " + node if node else "挂接到父对象" if parent else "移至场景根"
    det = determinant(axes)
    patch = doc.composed(additions, removals)
    moved = [
        stage(doc, patch, key, parent, origin, axes, det, cache, node, local)
        for key in roots
        if local is not None or entities[key].get("parent", "") != parent or entities[key].get("parentNode", "") != node
    ]
    require(moved and patch != doc.patch, "所选对象已经在此父级下。", "same_parent")
    return {
        "revision": session.revision,
        "scene": doc.scene,
        "label": args.get("label", title),
        "action": name,
        "selectedIds": selected,
        "moved": moved,
        "additions": additions,
        "removals": removals,
        "parent": parent,
        **({"parentNode": node} if node else {}),
        "parentPosition": origin,
    }, patch


def apply(session, args, actor):
    plan, patch = prepare(session, args)
    session.doc.record(patch, plan["label"], actor)
    session.doc.undo[-1].selection = (session.selected_ids, plan["selectedIds"])
    session.reconcile(plan["selectedIds"])
    return {
        "created": [r["id"] for r in plan["additions"]],
        "removed": plan["removals"],
        "parent": plan["parent"],
        "moved": plan["moved"],
    }
