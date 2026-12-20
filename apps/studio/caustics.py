"""Fit a sunlight volume in authored world space. No asset, scene or live player mutation."""

from math import ceil, dist, hypot
from toolchain.projects.validate import number, vector
from .document import require
from .transforms import pose

PATH = "/environment/caustics"
RESOLUTIONS = (64, 128, 256, 512, 1024)


def describe():
    return {
        "op": "lighting",
        "args": {"only": "caustics", "id": "glass", "receiver": [0, 0, 0], "resolution": 512},
        "fit": "传 id 以草稿模型的世界包围盒定位，或使用 pixel 返回的 glass 与 receiver 两个世界点。"
        "只查询当前状态可省略所有定位参数。changes 可直接交给 edit。",
        "aim": "有受光点时，sunDirection 是穿过玻璃中心指向该点的全局日光方向建议，不自动应用。",
        "test": "用 pixel 传 caustics、compare:true，在同一步读取直透和聚焦的光照与成片。可另传 sun.direction 试用日光方向。",
        "search": "用 pixel 传 point、caustics、searchSun:{degrees:6}，在附近 6 个方向中比较聚焦增量。可从 searchSun.changes 取回建议。",
    }


def point(value):
    return vector(value, 3) and max(map(abs, value)) <= 1e5


def validate(zone):
    if zone is False or zone is None:
        return
    require(
        isinstance(zone, dict) and zone.keys() <= {"at", "radius", "resolution", "blend"},
        "请使用 at、radius 和可选的 resolution、blend 定义日光焦散区域，关闭请用 false。",
        path=PATH,
    )
    require(point(zone.get("at")), "焦散球心需要三个坐标，每轴不超过正负 100000 米。", path=PATH + "/at")
    require(
        number(zone.get("radius")) and 0.01 <= zone["radius"] <= 1000,
        "焦散半径应为 0.01～1000 米。",
        path=PATH + "/radius",
    )
    level = zone.get("resolution", 256)
    require(
        type(level) is int and level in RESOLUTIONS, "请选择 64、128、256、512 或 1024。", path=PATH + "/resolution"
    )
    mix = zone.get("blend", 1)
    require(number(mix) and 0 <= mix <= 1, "焦散强度应为 0～1。", path=PATH + "/blend")


def glass_bound(session, key):
    from .composition import UNIT_BOX
    from .model_swap import measure

    entities = session.doc.current["entities"]
    require(isinstance(key, str) and key in entities, "请选择本场景的玻璃对象。", "unknown_entity", id=key)
    mesh = entities[key].get("mesh")
    require(mesh and not mesh.get("instances"), "请选择单个网格，或指定玻璃和受光点的世界坐标。", "unknown_model")
    name = mesh["model"]
    box = (
        UNIT_BOX
        if name in ("@cube", "@sphere")
        else next((f.get("box") for f in session.files if f["path"] == name), None)
    )
    require(box, "此网格没有可用的包围盒。可改用玻璃和受光点的世界坐标。", "unknown_model")
    pos, axes, _ = pose(entities, key, {})
    bounds = measure(name, box, pos, axes, "center")
    return {
        "id": key,
        "center": bounds["center"],
        "radius": hypot(*bounds["size"]) * 0.5,
        "castShadow": mesh.get("castShadow", True),
    }


def fit(center, radius, receiver):
    """Smallest enclosing sphere of an object sphere and a point, inside the 82% plateau."""
    if receiver is not None:
        distance = dist(center, receiver)
        if distance > radius:
            t = (distance - radius) / (2 * distance)
            center = [a + (b - a) * t for a, b in zip(center, receiver)]
            radius = (distance + radius) / 2
    return [round(v, 6) for v in center], max(0.01, ceil(radius / 0.8 * 10000) / 10000)


def plan(session, args):
    require(args.keys() <= {"only", "glass", "receiver", "id", "resolution", "blend"}, "焦散试算含未知参数。")
    doc = session.doc
    env = doc.current["environment"]
    zone = env["caustics"] or False
    query = {
        "revision": session.revision,
        "scene": doc.scene,
        "changes": [],
        "environment": {k: env[k] for k in ("direction", "shadows", "intensity", "caustics")},
    }
    state = session.runtime
    if state.get("scene") == doc.scene and state.get("content") == doc.content:
        stage = state.get("resources", {}).get("gpu", {}).get("stage", {})
        query["runtime"] = {"frame": state.get("frame"), "caustics": stage.get("caustics")}
    if len(args) > 1:
        for key in ("glass", "receiver"):
            require(key not in args or point(args[key]), "请提供有效的三维世界坐标。", field=key)
        glass = args.get("glass")
        receiver = args.get("receiver")
        if "id" in args:
            bounds = query["bounds"] = glass_bound(session, args["id"])
            center, radius = bounds["center"], bounds["radius"]
            if glass is not None:
                # Animated poses or script motion may not match the authored extent.
                require(
                    dist(center, glass) <= radius + 0.01,
                    "该点已离开草稿模型范围，请只用两个世界点定位。",
                    "moved_glass",
                )
        else:
            require(
                glass is not None and receiver is not None, "请指定玻璃对象 id，或提供 glass 与 receiver 两个世界点。"
            )
            center, radius = glass, 0
        if receiver is not None:
            distance = dist(center, receiver)
            if distance > 0.001:
                query["sunDirection"] = [round((v - w) / distance, 7) for v, w in zip(center, receiver)]
            else:
                require("id" in args, "玻璃与受光点过于接近，请另选受光点。", "coincident")
        at, size = fit(center, radius, receiver)
        old = zone or {}
        zone = {
            "at": at,
            "radius": size,
            "resolution": args.get("resolution", old.get("resolution", 256)),
            "blend": args.get("blend", old.get("blend", 1)),
        }
        validate(zone)
        if zone != old:
            query["changes"] = [dict(path=PATH, value=zone)]
    if zone:
        level = zone.get("resolution", 256)
        query.update(caustics=zone, fullRadius=zone["radius"] * 0.82, spacing=4 * zone["radius"] / level, rays=level**2)
    return query
