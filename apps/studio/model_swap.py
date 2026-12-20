"""Preview a batch of mesh substitutions on the authored pose and keep one reversible edit."""

from math import hypot, isclose, isfinite
from types import SimpleNamespace

from toolchain.build.identity import fingerprint
from toolchain.projects.prefabs import pointer
from toolchain.projects.project import Problem
from . import collision
from .composition import UNIT_BOX, LIMIT
from .document import BODY, ZERO, body_fields, entity_path, require
from .transforms import mul, pose, to_local

CHOICES = {
    "anchor": ("base", "origin", "center"),
    "fit": ("height", "bounds", "scale"),
    "collision": ("preserve", "follow", "fit"),
    "materials": ("keep", "clear"),
    "motion": ("keep", "detach"),
}
STOP = {"animation": "", "blendAnimation": "", "blendWeight": 0, "fadeSeconds": 0}


def describe():
    return {
        "preview": {"op": "plan", "args": {"replace": {"ids": ["<entity>"], "source": "<model>"}}},
        "apply": {
            "op": "compose",
            "args": {"replace": "<same options>", "planHash": "<reviewed planHash>", "acceptWarnings": True},
        },
        "choices": CHOICES,
        "limit": LIMIT,
    }


def vector_equal(a, b):
    return all(isclose(u, v, rel_tol=1e-10, abs_tol=1e-9) for u, v in zip(a, b))


def dimensions(box):
    return [hi - lo for lo, hi in zip(*box)]


def measure(model, box, position, axes, anchor):
    """Conservative world extents, including mirrored or sheared prefab descendants."""
    middle = mul(axes, [(lo + hi) * 0.5 for lo, hi in zip(*box)])
    center = [u + v for u, v in zip(position, middle)]
    size = [
        hypot(*row) if model == "@sphere" else sum(abs(u * v) for u, v in zip(row, dimensions(box)))
        for row in zip(*axes)
    ]
    point = list(position) if anchor == "origin" else center.copy()
    if anchor == "base":
        point[1] -= size[1] * 0.5
    return dict(model=model, origin=position, center=center, size=size, anchor=point)


def fit_transform(context, key, old, new):
    entity = context.entities[key]
    position, axes, _ = pose(context.entities, key, context.cache)
    before = measure(old, context.boxes[old], position, axes, context.options.anchor)
    factors = [1] * 3
    if context.options.fit == "height":
        height = measure(new, context.boxes[new], position, axes, "origin")["size"][1]
        require(min(before["size"][1], height) > 1e-9, "模型没有可用的高度。请改选保留缩放。", "empty_height")
        factors = [before["size"][1] / height] * 3
    elif context.options.fit == "bounds":
        a, b = dimensions(context.boxes[old]), dimensions(context.boxes[new])
        require(min(*a, *b) > 1e-9, "平面或线状模型无法按三轴拟合。请改选保留缩放。", "flat_model")
        factors = [u / v for u, v in zip(a, b)]
    scale = [s * f for s, f in zip(entity["scale"], factors)]
    require(all(isfinite(s) and 1e-6 <= abs(s) <= 1e9 for s in scale), "拟合后的缩放超出可用范围。", "invalid_scale")
    if vector_equal(scale, entity["scale"]):
        scale = entity["scale"]
    else:
        axes = [[component * f for component in axis] for axis, f in zip(axes, factors)]
    next_view = measure(new, context.boxes[new], position, axes, context.options.anchor)
    desired = [p + u - v for p, u, v in zip(position, before["anchor"], next_view["anchor"])]
    if vector_equal(position, desired):
        desired, local = position, entity["position"]
    else:
        local = to_local(context.entities, key, "position", desired, context.cache)
    after = measure(new, context.boxes[new], desired, axes, context.options.anchor)
    return before, after, dict(position=local, rotation=entity["rotation"], scale=scale)


def check_bindings(mesh, source, files, options, issue):
    model = files.get(source, {})
    previous = files.get(mesh["model"], {})
    if mesh.get("instances"):
        issue("instances", "请重新烘焙实例组，单个模型试换不能调整每个实例。", True)
    names = [k for k in ("nodes", "morphs", "layers", "constraints", "occluders") if mesh.get(k)]
    if names:
        issue("bindings", "模型绑定须先核对后单独迁移。", True, fields=names)
    clips = {mesh[k] for k in ("animation", "blendAnimation") if mesh.get(k)}
    missing = sorted(clips - set(model.get("clips", ())))
    if clips and options.motion == "detach":
        issue("stop_motion", "将停止所选实例的开局动作与过渡。请核对脚本挂点及播放逻辑。", clips=sorted(clips))
    elif missing:
        issue("missing_clips", "新模型缺少已绑定动作。请先调整动作或明确选择停止开局动作。", True, clips=missing)
    elif clips or any(f.get("geometry", {}).get("joints") or f.get("clips") for f in (model, previous)):
        issue("rig", "请检查开局姿态、同名动作、骨骼和脚本挂点。不会改写动作名。")
    if mesh.get("lodModel"):
        issue("lod", "远景模型仍会沿用原绑定，请核对远近外观和尺寸。", file=mesh["lodModel"])
    slots = sorted(mesh.get("materials", {}))
    if slots:
        unseen = sorted(set(slots) - {"*"} - {m.get("name") for m in model.get("materials", [])})
        if options.materials == "clear":
            issue("clear_slots", "将清除此实例的材质槽覆盖，原始资产不变。", slots=slots)
        elif unseen:
            issue("missing_slots", "新模型没有对应的材质槽。请先调整覆盖或选择清除。", True, slots=unseen)
        else:
            issue("keep_slots", "沿用材质槽覆盖，可能遮住新模型自带的材质。", slots=slots)
    fields = [k for k in ("texture", "color", "metallic", "roughness", "emission") if k in mesh]
    if fields:
        issue("surface", "原对象的外观参数将继续影响新模型。", fields=fields)


def collider(ctx, key, entity, candidate, issue):
    body = body_fields(entity)
    if body is None:
        return
    mode = ctx.options.collision
    result = dict(body)
    shape = body.get("shape", "box")
    if mode == "preserve":
        if shape == "mesh":
            if entity["scale"] != candidate["scale"]:
                issue("mesh_scale", "网格碰撞随对象缩放。要保留原形请保留缩放，或改选随对象变化。", True)
            if not body.get("model"):
                result["model"] = entity["mesh"]["model"]
                issue("pin_mesh", "原模型将保留为独立碰撞代理。", file=result["model"])
        if entity["position"] != candidate["position"]:
            result["offset"] = [
                u + a - b for u, a, b in zip(body.get("offset", ZERO), entity["position"], candidate["position"])
            ]
            issue("offset", "改变世界偏移以保持原碰撞中心。请核对脚本对原点的依赖。")
    elif mode == "fit":
        if shape == "mesh":
            issue("mesh_fit", "三角网格不能按包围盒拟合，请改选保留或跟随。", True)
        else:
            fit = collision.fits({key: candidate}, key, {}, ctx.boxes)
            result.update(size=fit[shape], offset=ZERO, localOffset=fit["localOffset"])
            issue("resize", "碰撞体只贴合当前网格，未包含子物体。请检查接触与质量。")
    elif shape == "mesh":
        if not body.get("model") and candidate["mesh"]["model"].startswith("@"):
            issue("mesh_source", "基本体不能作为三角网格碰撞源。", True)
        if entity["body3d"].get("nodes") and not body.get("model"):
            issue("collision_nodes", "碰撞节点选择仍依赖原模型，请先设置独立代理。", True)
        issue("mesh_follow", "碰撞面随对象变化，独立代理仍使用原文件。")
    elif entity["position"] != candidate["position"]:
        issue("follow", "碰撞中心将随实体移动，原碰撞尺寸不变。")
    candidate["body3d"] = {**entity["body3d"], **result}
    return dict(
        before=collision.center(entity, body),
        after=collision.center(candidate, result),
        shape=shape,
        beforeSize=body.get("size", BODY["size"]),
        afterSize=result.get("size", BODY["size"]),
    )


def evaluate(ctx, key):
    old = ctx.entities[key]
    mesh = old.get("mesh")
    new = ctx.source

    def issue(code, message, error=False, **details):
        ctx.issues.append(dict(id=key, code=code, message=message, level="error" if error else "warning", **details))

    require(mesh and mesh.get("model"), "请选择直接带网格的对象。预制件可单独选中子节点。", "no_mesh")
    previous = mesh["model"]
    if previous == new:
        ctx.skipped.append(key)
        return
    require(ctx.boxes.get(previous), "原模型没有可用的绑定边界。", "missing_bounds")
    check_bindings(mesh, new, ctx.files, ctx.options, issue)
    before, after, transform = fit_transform(ctx, key, previous, new)
    if ctx.options.fit == "bounds" and not vector_equal(old["scale"], transform["scale"]):
        ratios = [a / b for a, b in zip(transform["scale"], old["scale"])]
        if not vector_equal(ratios, [ratios[0]] * 3):
            issue("stretch", "三轴独立拟合会改变模型比例。")
    candidate = {**old, **transform, "mesh": {**mesh, "model": new}}
    if ctx.options.motion == "detach":
        candidate["mesh"].update({k: v for k, v in STOP.items() if k in mesh})
    if ctx.options.materials == "clear":
        candidate["mesh"].pop("materials", None)
    body = collider(ctx, key, old, candidate, issue)
    if ctx.children.get(key) and (old["scale"] != candidate["scale"] or old["position"] != candidate["position"]):
        issue("children", "子对象会随父级变换，请核对位置。", count=ctx.children[key])
    if links := ctx.links.get(key):
        issue("joints", "关节世界锚点保留，需核对重心、轴与连接处。", joints=links)
    parent = old.get("parent")
    while parent:
        require(parent not in ctx.ids, "请分开试换父对象与其后代。", "nested_selection")
        if ctx.entities[parent].get("body3d") is not None:
            issue("parent_body", "父级碰撞体不会随子网格重新拟合。", parent=parent)
        parent = ctx.entities[parent].get("parent")
    row = dict(id=key, before=before, after=after, mesh=candidate["mesh"], **transform)
    if body:
        row["collision"] = body
        row["body3d"] = candidate["body3d"]
    ctx.items.append(row)
    base = entity_path(key)

    def put(field, value):
        path = base + "/" + field
        original = ctx.doc.target(path, ctx.doc.first, ctx.doc.origins)[2]
        if original == value:
            ctx.patch.pop(path, None)
        else:
            ctx.patch[path] = value

    put("mesh/model", new)
    for field in STOP:
        if candidate["mesh"].get(field) != mesh.get(field):
            put("mesh/" + field, candidate["mesh"][field])
    for field in ("position", "scale"):
        if candidate[field] != old[field]:
            put(field, candidate[field])
    if body and body_fields(old) != body_fields(candidate):
        put("body3d", body_fields(candidate))
    if ctx.options.materials == "clear":
        for slot in mesh.get("materials", {}):
            put("mesh/materials/" + pointer(slot), None)


def prepare(session, args, *, preview=False, committing=False):
    doc = session.doc
    spec = args.get("replace")
    require(
        session.dimension == "3d" and args.get("scene", doc.scene) == doc.scene, "请在当前三维场景试换。", "wrong_scene"
    )
    require(
        set(args) <= {"replace", "scene", "label", "planHash", "acceptWarnings"}
        and isinstance(spec, dict)
        and set(spec) <= {"ids", "source", *CHOICES},
        "请单独指定 replace 和试换选项。",
    )
    source = spec.get("source")
    ids = spec.get("ids")
    entities = doc.current["entities"]
    require(
        isinstance(ids, list)
        and 1 <= len(ids) <= LIMIT
        and all(isinstance(k, str) and k in entities for k in ids)
        and len(set(ids)) == len(ids),
        "请指定 1 到 64 个不同的场景对象。",
        "unknown_entity",
    )
    require(
        isinstance(source, str)
        and source in session.catalog
        and (session.catalog[source]["kind"] == "model" or source in ("@cube", "@sphere")),
        "请从模型库中选择目标。",
        "unknown_asset",
    )
    options = {k: spec.get(k, choices[0]) for k, choices in CHOICES.items()}
    for key, value in options.items():
        require(value in CHOICES[key], "无效的试换选项。", field=key)
    files = {f["path"]: f for f in session.files}
    boxes = {name: f.get("box") for name, f in files.items()}
    boxes.update({"@cube": UNIT_BOX, "@sphere": UNIT_BOX})
    require(boxes.get(source), "目标模型没有可用边界。", "missing_bounds")
    selected = set(ids)
    children, links = {}, {}
    for row in entities.values():
        if (parent := row.get("parent")) in selected:
            children[parent] = children.get(parent, 0) + 1
    for joint in doc.docs[doc.scene].get("joints3d", []):
        for key in (joint["a"], joint["b"]):
            if key in selected:
                links.setdefault(key, []).append(joint["id"])
    ctx = SimpleNamespace(
        entities=entities,
        cache={},
        doc=doc,
        source=source,
        files=files,
        boxes=boxes,
        ids=selected,
        links=links,
        children=children,
        patch=dict(doc.patch),
        options=SimpleNamespace(**options),
        items=[],
        issues=[],
        skipped=[],
    )
    for key in ids:
        try:
            evaluate(ctx, key)
        except Problem as exc:
            ctx.issues.append(dict(id=key, code=exc.code, level="error", message=str(exc)))
    if not ctx.items and not ctx.issues:
        ctx.issues.append(dict(code="same_model", level="error", message="所选对象已经使用此模型。"))
    # Document.record materializes and validates again when accepting a
    # plan. Do it explicitly only on the read-only preview path.
    candidate_content = None
    if not committing and not any(issue["level"] == "error" for issue in ctx.issues):
        try:
            documents = doc.materialize(ctx.patch)
            if not session.args:
                candidate_content = fingerprint(documents)
        except Problem as exc:
            ctx.issues.append(dict(code=exc.code, level="error", message=str(exc), details=exc.details))
    recipe = dict(ids=ids, source=source, **options)
    key = fingerprint([session.stamp, doc.scene, doc.content, recipe, ctx.items, ctx.issues])
    if not preview:
        # CLI consumers get dimensions, anchors and diagnostics without the
        # often much larger per-instance material maps used by the viewport.
        for row in ctx.items:
            row.pop("mesh")
            row.pop("body3d", None)
    return dict(
        revision=session.revision,
        scene=doc.scene,
        stamp=session.stamp,
        planHash=key,
        replace=recipe,
        items=ctx.items,
        skipped=ctx.skipped,
        issues=ctx.issues,
        canApply=not any(row["level"] == "error" for row in ctx.issues),
        **({"candidateContent": candidate_content} if candidate_content else {}),
    ), ctx.patch


def apply(session, args, actor):
    result, patch = prepare(session, args, committing=True)
    require(args.get("planHash") == result["planHash"], "试换方案已变化，请重新试算。", "stale_plan")
    require(result["canApply"], "试换中有未解决的绑定问题。", "unsafe_replacement", issues=result["issues"])
    require(
        not result["issues"] or args.get("acceptWarnings") is True,
        "请先核对试换风险。",
        "review_required",
        issues=result["issues"],
    )
    ids = [item["id"] for item in result["items"]]
    session.doc.record(patch, args.get("label", "试换模型 × " + str(len(ids))), actor)
    session.doc.undo[-1].selection = (session.selected_ids, ids)
    session.reconcile(ids)
    return dict(replaced=ids, skipped=result["skipped"], planHash=result["planHash"])
