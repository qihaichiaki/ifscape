"""Ask the held player for opaque surface contributions and the same draw's final color."""

from toolchain.inspection.surfaces import RECORD, point_samples
from toolchain.projects.prefabs import pointer
from . import material_compare, thumbnails
from .document import check_value, require
from .paused_view import FRAME_ARGS, prepare, hash_rgb

LIMIT = 16


def describe():
    return {
        "op": "pixel",
        "args": {"point": [640, 360], "view": "game"},
        "views": {"game": "实际游戏镜头，含游戏 HUD。", "scene": "布景镜头与当前隔离设置，隐藏游戏 HUD。"},
        "preview": "另传 camera3d、hidden、timeOffset、caustics 或材质 changes 进入不含游戏 HUD 的临时观察。"
        "changes 与 material.compare 相同。compare:true 另返回同机位、同帧的原材质 before.samples。"
        "传入 caustics 时，比较基准为相同材质下的直透光。可用 sun 对象同时试调 direction、intensity、shadows。",
        "searchSun": "传 point、caustics、searchSun:{degrees:6}，以现场或 sun.direction 为中心试原方向和周围 6 个方向。"
        "角度 0.5～20 度。暂停画面绘制 8～10 次，比较该点和邻点的直接光聚焦增量。只返回建议，复测含直透基线。",
        "sampling": "以逻辑画面左上角为原点，传整数 point 或 pixels 数组，最多 16 点。需暂停 D3D12 开发播放器。",
        "layers": "finalRGB 对应含后期的成片。表面仅含不透明与镂空网格，透明层、粒子、水面、天空和界面可能遮盖它。",
        "source": "命中草稿网格时，source.inspect 含 materials 请求，source.path 用于 edit。",
        "guard": ["stamp", "content", "scene", "generation", "frame", "ticks"],
    }


def supported(host):
    descriptor = (host or {}).get("pixels") or {}
    return (
        isinstance(descriptor, dict)
        and descriptor.get("schema") == RECORD
        and descriptor.get("packing") == "point-planes"
        and descriptor.get("limit") == LIMIT
        and descriptor.get("coordinates") == "game"
        and isinstance(descriptor.get("views"), list)
        and all(view in descriptor["views"] for view in ("gameOnly", "scene", "preview"))
    )


def address(session, frame, draw, extras=None):
    """A GPU instance ID is not an edit address. Bind only to the current draft's matching mesh."""
    name = draw.get("entity")
    key = draw.get("material") or "*"
    path = draw.get("model")
    scene = frame.report["scene"]
    result = {"scene": scene, "entity": name, "slot": key, "editable": False, "origin": "runtime"}
    if not name:
        return result
    live = frame.entities.get(name, {})
    cell = live.get("cell")
    if not cell and extras:
        prefix, _, entity = name.partition("/")
        if entity and prefix in extras:
            data = extras[prefix]
            cell = {"id": prefix, "scene": data["scene"], "origin": data["origin"], "entity": entity, "preview": True}
    if cell:
        result.update(origin="partition", cell=cell)
        return result
    if scene != session.doc.scene:
        result["origin"] = "other_scene"
        return result
    draft = session.doc.current["entities"].get(name, {}).get("mesh")
    mesh = live.get("mesh")
    if (
        not draft
        or not mesh
        or mesh.get("model") != draft.get("model")
        or path not in (draft.get("model"), draft.get("lodModel"))
    ):
        return result
    overrides = draft.get("materials", {})
    source = key if key in overrides else "*" if "*" in overrides else None
    slot = overrides.get(source, {})
    result.update(
        origin="slot" if source == key else "wildcard" if source else "model",
        editable=True,
        path=f"/entities/{pointer(name)}/mesh/materials/{pointer(key)}",
    )
    details = {"id": name, "slot": key, "file": path, "stamp": frame.report["stamp"]}
    if draw.get("nodeIndex") is not None and path.startswith("assets/"):
        details["nodeIndex"] = draw["nodeIndex"]
    result["inspect"] = {"op": "materials", "args": details}
    if source:
        result["fromSlot"] = source
    if slot.get("source"):
        result["library"] = slot["source"]
    return result


class Pixels:
    def __init__(self, session, frame, reply, points, mode, image, before=None):
        self.report = {**frame.report, "capture": mode, "layer": "opaque-mask"}
        self.points, self.image, self.reply, self.size = points, image, reply, frame.size
        if "cells" in reply:
            self.report["cells"] = reply["cells"]
        extras = reply.get("cells", {}).get("extra")
        self.addresses = {row["id"]: address(session, frame, row, extras) for row in reply["surfaces"]["draws"]}
        self.before = before
        self._samples = None

    def samples(self):
        if self._samples is None:
            # A local transfer is already immutable RGBA. Avoid copying or
            # converting the whole frame to read only a handful of pixels.
            from PIL import Image

            data = self.reply["image"]
            frame = (
                Image.frombuffer("RGBA", self.size, data, "raw", "RGBA", 0, 1)
                if isinstance(data, bytes)
                else thumbnails.frame(self.reply, self.size)
            )
            samples = point_samples(self.reply["surfaces"], self.points, frame)
            for row in samples:
                if row["hit"]:
                    row["source"] = self.addresses[row["surface"]["id"]]
            self._samples = samples
            if self.image != "frame":
                del self.reply["image"]
        return self._samples

    def render(self):
        # Decode outside the session lock. The PNG and the private mapping
        # both correspond to this one draw, even if the player has resumed.
        packet = self.reply["surfaces"]
        result = {
            **self.report,
            "width": self.size[0],
            "height": self.size[1],
            "samples": self.samples(),
            "readbackBytes": packet["readbackBytes"],
            "jitter": packet.get("camera", {}).get("jitter"),
        }
        if self.before is not None:
            result["before"] = self.before.render()
        if "caustics" in result:
            result["causticsStats"] = self.reply.get("lighting", {}).get("caustics")
        if self.image == "frame":
            frame = thumbnails.frame(self.reply, self.size)
            result.update(
                image="frame",
                imageWidth=frame.width,
                imageHeight=frame.height,
                rgbSha256=hash_rgb(frame),
                png=thumbnails.encode(frame),
            )
        return result


def sample(session, args):
    require(
        args.keys() <= FRAME_ARGS | {"point", "pixels", "changes", "compare", "caustics", "sun", "searchSun"},
        "像素取样中有未知参数。",
    )
    require(
        "searchSun" not in args or ("point" in args and isinstance(args.get("caustics"), dict)),
        "请指定单个受光点 point 和开启的日光焦散区域 caustics。",
    )
    sun = args.get("sun", {})
    require(
        ("sun" not in args or "caustics" in args)
        and isinstance(sun, dict)
        and sun.keys() <= {"direction", "intensity", "shadows", "sun", "sunSize", "shadowSoftness"},
        "日光焦散试算仅可同时指定主方向光参数。",
    )
    for key, value in sun.items():
        check_value("/environment/" + key, value, session.doc.current["environment"][key])
    compare = args.get("compare", False)
    require(
        type(compare) is bool and (not compare or "changes" in args or "caustics" in args),
        "复测需要指定材质 changes 或日光焦散 caustics。",
    )
    require(("point" in args) != ("pixels" in args), "请用 point 指定一点，或用 pixels 传入多点。")
    points = [args["point"]] if "point" in args else args["pixels"]
    require(isinstance(points, list) and 1 <= len(points) <= LIMIT, "请传入 1～16 个像素位置。")
    image = args.get("image", "none")
    require(image in ("none", "frame"), "请选择 none 或 frame。")
    frame = prepare(session, args, allow_game_scene=True)
    require(
        all(
            isinstance(p, list) and len(p) == 2 and all(type(x) is int and 0 <= x < n for x, n in zip(p, frame.size))
            for p in points
        ),
        "请提供画面内的整数像素坐标，左上角为 [0,0]。",
        "bad_pixel",
        size=frame.size,
    )
    trial = bool(args.keys() & {"changes", "camera3d", "hidden", "timeOffset", "caustics"})
    mode = "preview" if trial else "gameOnly" if frame.report["view"] == "game" else "scene"
    require(
        mode == "gameOnly" or frame.report["scene"] == session.doc.scene,
        "请先打开当前画面的场景源文件。",
        "wrong_scene",
    )
    query = {} if mode == "gameOnly" else dict(frame.query)
    before = None
    if "changes" in args:
        query["previews"] = material_compare.proposal(session, args["changes"], frame.entities)
        if compare and "caustics" not in args:
            original = frame.draw(frame.query, pixels=points)
            before = Pixels(session, frame, original, points, mode, "none")
        frame.report["changes"] = args["changes"]
    if "caustics" in args:
        from .caustics import validate

        zone = args["caustics"]
        validate(zone)
        query["lightingStats"] = True
        if "searchSun" in args:
            from .sun_search import choose

            require(zone.get("blend", 1) > 0, "请先提高聚焦比例。")

            def capture(axis, focus, patch):
                lighting = {**sun, "direction": axis}
                area = zone if focus else False
                result = frame.draw({**query, "environment": {**lighting, "caustics": area}}, pixels=patch)
                active = (result.get("lighting", {}).get("caustics") or {}).get("enabled")
                require(active is focus, "日光焦散未按设置生效，请核对日光阴影、投影和折射材质。", "no_caustics")
                candidate = Pixels(session, frame, result, patch, mode, image if focus else "none")
                candidate.report.update(sun=lighting, caustics=area)
                return candidate

            direction = sun.get("direction", frame.environment.get("direction"))
            return choose(args["searchSun"], direction, points[0], frame.size, capture)
        if sun:
            frame.report["sun"] = sun
        if compare:
            original = frame.draw({**query, "environment": {**sun, "caustics": False}}, pixels=points)
            frame.report["caustics"] = False
            before = Pixels(session, frame, original, points, mode, "none")
        query["environment"] = {**sun, "caustics": zone}
        frame.report["caustics"] = zone
    reply = frame.draw(query, pixels=points, game=mode == "gameOnly")
    return Pixels(session, frame, reply, points, mode, image, before)
