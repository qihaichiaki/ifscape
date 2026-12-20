"""A native brush frame for generated terrain under a partition host."""

from dataclasses import dataclass, field

from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem
from . import composition, instance_assets
from .document import require


@dataclass
class Placement:
    hidden: list
    visuals: list = field(default_factory=list)
    count: int = 0
    stream: bytes | None = None


def placement(draft, args):
    """Cache a single verified batch while the author pans, orbits or samples the view."""
    require(
        set(args)
        <= {"copy", "scene", "recipe", "camera3d", "environment", "point", "keep", "draft", "replace", "picking"},
        "散布预览请仅提供配方与镜头。",
    )
    session = draft.grid.session
    doc = session.doc
    spec = args["copy"]
    require(
        draft.grid.partitioned
        and isinstance(spec, dict)
        and set(spec) == {"ids", "scatter"}
        and isinstance(spec["scatter"], dict)
        and spec["scatter"].get("surface") == "terrain",
        "请选择分区地形和一份散布配方。",
        "invalid_surface",
    )
    replace = args.get("replace")
    if "replace" in args:
        require(
            isinstance(replace, str) and (doc.rows.get(replace, {}).get("mesh") or {}).get("instances"),
            "原实例组已变化。",
            "stale_preview",
        )
    result = Placement([replace] if replace else [])
    require(type(args.get("picking", False)) is bool, "请指定是否仅选取地表。")
    target = spec["scatter"].get("target")
    require(isinstance(target, str) and target in draft.grid.ids, "请选择地形内的分区来源。", "invalid_surface")
    if args.get("picking") or "point" in args:
        return result
    key = fingerprint([spec, replace])
    if draft.batch and draft.batch[0] == key:
        return draft.batch[1]
    plan = composition.plan(session, dict(copy=spec), preview=True, terrain=draft.grid)
    if plan["additions"]:
        candidate = doc.materialize(
            doc.composed(plan["additions"], plan["removals"], plan["declarations"], plan.get("jointAdditions"))
        )
        try:
            data, payload = instance_assets.compiled(session, plan, {})
        except Problem as exc:
            if exc.code not in ("bad_instances", "unsupported_instance_group", "scatter_shortfall"):
                raise
            # Keep complete multi-node prefab samples and reserve room for
            # terrain under the shared native visual-addition limit.
            composition.preview(doc, candidate, plan, limit=32)
            result.visuals = plan["visuals"]
            result.count = len(result.visuals)
        else:
            result.stream = payload
            result.visuals = [dict(mesh=data["mesh"])]
            result.count = data["count"]
    draft.batch = key, result
    return result
