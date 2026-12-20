"""Compare sparse slot proposals on two draws of one held scene, without mounting an edit."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import tempfile

from toolchain.assets.materials import resolve
from toolchain.projects.prefabs import pointer
from toolchain.projects.project import Problem, scratch_dir
from toolchain.workspace import locations
from . import material_library, material_reader, thumbnails
from .document import material_slot, require, split

THRESHOLD = 2
FRAME_FIELDS = ("scene", "generation", "frame", "ticks", "seed")
FORMATS = ("none", "pair", "difference", "before", "after")


def describe():
    return {
        "op": "material.compare",
        "args": {"point": [640, 360], "patch": {"roughness": 0.24}, "view": "game", "image": "pair"},
        "targets": "用 point 取样，或传 id 和 slot，另可直接传 edit 的 changes 列表。patch 修改指定属性，null 还原该项。material 整体替换，null 删除槽。",
        "image": list(FORMATS),
        "sample": "需暂停当前原生播放器，或用 studio project --op material.compare 在独立隐藏播放器中试算。--out 另存新 PNG。",
        "guard": ["stamp", "content", "scene", "generation", "frame", "ticks"],
    }


def hidden_ids(view, entities):
    """Apply the scene observer's parent visibility, layer and solo rules."""
    if not (view["hidden"] or view["hiddenLayers"] or view["solo"]):
        return []
    hidden, layers = set(view["hidden"]), set(view["hiddenLayers"])
    solo = set(view["solo"]) & entities.keys()

    def parents(key):
        while key := entities.get(key, {}).get("parent"):
            yield key

    keep = set(solo)
    for key in solo:
        keep.update(parents(key))
    for key, entity in entities.items():
        if (entity.get("sprite") or {}).get("layer") in layers:
            hidden.add(key)
        if solo and key not in keep and not any(p in solo for p in parents(key)):
            hidden.add(key)
    return [key for key in entities if key in hidden or any(p in hidden for p in parents(key))]


def changed_pixels(before, after):
    """Compare display RGB bytes. Ignore sub-threshold drift only in coverage and bounds."""
    from PIL import ImageChops

    delta = ImageChops.difference(before, after)
    red, green, blue = delta.split()
    peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    count = sum(peak.histogram()[THRESHOLD + 1 :])
    box = peak.point([0 if x <= THRESHOLD else 255 for x in range(256)]).getbbox()
    area = before.width * before.height
    return delta, {
        "threshold": THRESHOLD,
        "pixels": count,
        "ratio": count / area,
        "bounds": [box[0], box[1], box[2] - box[0], box[3] - box[1]] if box else None,
        "maxChannel": peak.getextrema()[1],
        "meanAbsolute": sum((k % 256) * n for k, n in enumerate(delta.histogram())) / (area * 3),
    }


def hash_rgb(image):
    h = sha256()
    for y in range(0, image.height, 256):
        h.update(image.crop((0, y, image.width, min(image.height, y + 256))).tobytes())
    return h.hexdigest()


class Pair:
    """Frame acquisition is serialized with the player. Pixel processing runs outside the editor lock."""

    def __init__(self, size, before, after, mode, report):
        self.size, self.before, self.after, self.mode, self.report = size, before, after, mode, report

    def render(self):
        from PIL import Image

        a = thumbnails.frame(self.before, self.size)
        b = thumbnails.frame(self.after, self.size)
        delta, stats = changed_pixels(a, b)
        value = {
            **self.report,
            "width": a.width,
            "height": a.height,
            "difference": stats,
            "beforeSha256": hash_rgb(a),
            "afterSha256": hash_rgb(b),
        }
        if self.mode == "none":
            return value
        if self.mode == "pair":
            image = Image.new("RGB", (a.width * 2, a.height))
            image.paste(a)
            image.paste(b, (a.width, 0))
        elif self.mode == "difference":
            image = delta.point([0 if n <= THRESHOLD else min(255, n * 4) for n in range(256)] * 3)
        else:
            image = a if self.mode == "before" else b
        value.update(image=self.mode, imageWidth=image.width, imageHeight=image.height, png=thumbnails.encode(image))
        return value


def proposal(session, changes, entities):
    require(isinstance(changes, list) and 1 <= len(changes) <= 128, "请指定 1～128 个材质槽。")
    edits, library = {}, {}

    def read(name):
        if name not in library:
            library[name] = material_library.load(session, name)["material"]
        return library[name]

    for change in changes:
        require(isinstance(change, dict) and change.keys() == {"path", "value"}, "请传入完整的 path 和 value。")
        fields = split(change["path"])
        require(material_slot(fields), "只能试算材质槽。", "invalid_material_binding")
        key, slot = fields[1], fields[4]
        require(
            slot and change["path"] == f"/entities/{pointer(key)}/mesh/materials/{pointer(slot)}",
            "请使用规范的材质路径。",
            "invalid_material_binding",
        )
        mesh = session.doc.current["entities"].get(key, {}).get("mesh")
        require(mesh, "请选择当前场景的模型。", "unknown_entity", id=key)
        live = entities.get(key, {}).get("mesh")
        require(live and live.get("model") == mesh["model"], "现场已移除或替换此模型。", "stale_model", id=key)
        slots = edits.setdefault(key, {})
        require(slot not in slots, "同一个槽不能重复指定。", "invalid_material_binding", id=key, slot=slot)
        value = change["value"]
        if value is not None:
            try:
                material_library.checked(session, resolve(value, read))
            except ValueError as exc:
                raise Problem("invalid_material", str(exc), id=key, slot=slot) from exc
        slots[slot] = value
    return [{"id": key, "materials": values} for key, values in edits.items()]


def merge_slot(session, key, slot, pick, patch):
    require(isinstance(patch, dict) and patch, "请为 patch 提供要调整的属性。")
    mesh = session.doc.current["entities"].get(key, {}).get("mesh")
    require(mesh, "请选择当前场景的模型。", "unknown_entity", id=key)
    overrides = mesh.get("materials", {})
    base = overrides.get(slot, overrides.get("*"))
    if base is None:
        target = {"id": key, "slot": slot}
        if pick:
            target.update(file=pick["surface"]["usedModel"], nodeIndex=pick["surface"].get("nodeIndex"))
        base = material_reader.inspect(session, target)["detail"]["settings"]
    value = dict(base)
    for field, setting in patch.items():
        if setting is None:
            require(field in value, "只能清除已设置的属性。", "invalid_material", field=field)
            del value[field]
        else:
            value[field] = setting
    return value


def sample(session, args):
    require(session.native and session.doc.three, "请使用原生 3D 播放器。", "unsupported_host")
    host = session.native
    require(
        args.keys()
        <= {
            "id",
            "slot",
            "material",
            "patch",
            "changes",
            "point",
            "scene",
            "view",
            "camera3d",
            "hidden",
            "timeOffset",
            "stamp",
            "content",
            "generation",
            "ticks",
            "frame",
            "image",
        },
        "材质试算中有未知参数。",
    )
    require(args.get("stamp", session.stamp) == session.stamp, "素材已更新，请重新读取。", "source_conflict")
    require(args.get("content", session.doc.content) == session.doc.content, "场景草稿已改变。", "stale_frame")
    require(not session.pending_resources and not session.requests, "工程正忙，请稍后再取样。", "viewport_busy")
    require(host.content == session.doc.content, "请先载入当前场景草稿。", "preview_pending")
    state = host.status()
    require(state.get("paused") and not state.get("primed"), "请先暂停试玩，再比较同一帧的材质。", "not_paused")
    require(state["scene"] == session.doc.scene, "请打开当前画面的场景源文件。", "wrong_scene")
    identity = {key: state.get(key) for key in FRAME_FIELDS}
    for key in ("ticks", "generation", "frame"):
        if key in args:
            require(
                type(args[key]) is int and args[key] == identity[key],
                "场次或步数已改变。",
                "stale_frame",
                current=identity,
            )
    current = session.native_sample
    if current and current[1] == session.sample_scope() and current[2] == identity["ticks"]:
        world = current[3]
    else:
        world = session.runtime
    if not world.get("entities") or any(world.get(k) != identity[k] for k in ("scene", "generation", "frame")):
        world = host.inspect()
    entities = world["entities"]
    mode = args.get("image", "none")
    view = args.get("view", "game" if not session.args or session.view["mode"] == "game" else "scene")
    require(mode in FORMATS and view in ("game", "scene"), "请指定有效的取景方式与输出图。")
    camera = world.get("camera3d", session.editor_camera) if view == "game" else session.editor_camera
    if "camera3d" in args:
        require(isinstance(args["camera3d"], dict), "请提供 3D 取景参数。")
        camera = session.camera_value({**camera, **args["camera3d"]})
    hidden = args.get("hidden")
    if "hidden" not in args:
        hidden = hidden_ids(session.view, entities) if view == "scene" else []
    require(isinstance(hidden, list) and all(isinstance(k, str) for k in hidden), "请指定要隐藏的实体列表。")
    offset = args.get("timeOffset", 0)
    require(type(offset) in (int, float) and 0 <= offset <= 60, "动态预览时间应为 0～60 秒。")
    query = {"hidden": hidden, "timeOffset": offset}
    if view == "scene" or "camera3d" in args:
        query["camera3d"] = camera

    def draw(request):
        result = host.observe(request, raw="point" not in request)
        observed = result["session"]
        require(
            observed.get("paused") and all(observed.get(k) == value for k, value in identity.items()),
            "取样期间画面有变化，请重新比较。",
            "stale_frame",
        )
        return result

    size = tuple(session.doc.docs["game.json"][key] for key in ("width", "height"))
    pick = None
    if "changes" in args:
        require(not args.keys() & {"id", "slot", "point", "material", "patch"}, "请仅使用一种材质目标。")
        changes = args["changes"]
    else:
        require(("material" in args) != ("patch" in args), "请用 patch 修改属性，或提供完整的 material。")
        if "point" in args:
            point = args["point"]
            require(
                not args.keys() & {"id", "slot"}
                and isinstance(point, list)
                and len(point) == 2
                and all(type(p) in (int, float) and 0 <= p < d for p, d in zip(point, size)),
                "请提供画面内的一个像素位置。",
            )
            pick = draw({**query, "point": point, "image": False})["pick"]
            surface = pick.get("surface") or {}
            require(
                pick.get("id") and surface.get("kind") == "mesh" and isinstance(surface.get("material"), str),
                "此处没有命中可编辑模型的表面。",
                "unknown_surface",
                pick=pick,
            )
            key, slot = pick["id"], surface["material"] or "*"
        else:
            key, slot = args.get("id", session.selection), args.get("slot")
            require(
                isinstance(key, str) and key and isinstance(slot, str) and slot,
                "请提供模型 id 和材质槽名，通配使用 *。",
            )
        value = merge_slot(session, key, slot, pick, args["patch"]) if "patch" in args else args["material"]
        changes = [dict(path=f"/entities/{pointer(key)}/mesh/materials/{pointer(slot)}", value=value)]
    previews = proposal(session, changes, entities)
    before = draw(query)
    after = draw({**query, "previews": previews})
    report = dict(
        **identity,
        revision=session.revision,
        stamp=session.stamp,
        content=session.doc.content,
        view=view,
        camera3d=camera,
        timeOffset=offset,
        hidden=hidden,
        changes=changes,
    )
    if pick:
        report["pick"] = pick
    return Pair(size, before, after, mode, report)


def offline(session, request, args):
    """A CLI-only entry. Neither a scene nor a remote request can supply executable or build paths."""
    from . import resources
    from .hosts import for_target
    from .native import NativeHost
    from .session import project_host

    options = request.get("args", {})
    require(isinstance(options, dict), "请传入试算参数。")
    options = dict(options)
    recording = options.pop("recording", None)
    if isinstance(recording, dict) and "scene" in recording:
        options.setdefault("scene", recording["scene"])
    if options.get("scene", session.doc.scene) != session.doc.scene:
        session.open_scene({"scene": options["scene"]})
    require(session.doc.three, "请指定 3D 场景。", "wrong_scene")
    session.adapter = for_target("windows")
    host = NativeHost(session, session.adapter.process)
    if recording is not None:
        require(isinstance(recording, dict), "请传入纯输入录制。", "invalid_script")
        recording = host.validate({"scene": session.doc.scene, **recording})
    binary, versions = project_host(session.project, args)
    require(versions == session.versions, "构建期间项目有变动，请重新比较。", "source_conflict")
    session.binary = binary
    session.program = resources.program(binary, session.adapter.programs(session.project))
    with tempfile.TemporaryDirectory(prefix="studio-material-", dir=scratch_dir(), ignore_cleanup_errors=True) as temp:
        root = Path(temp).resolve()
        locations.protect_generated(root)
        require(not locations.overlap(root, session.project.path), "试算目录须独立于项目。", "protected_path")
        session.active_paths = {name: root / name for name in session.active_paths}
        session.native = host
        try:
            reply = host.mount(session, recording=recording, raw=True)
            session.runtime = reply["final"]
            result = session.request({**request, "args": options})
        finally:
            session.release_resources()
    return result.render()
