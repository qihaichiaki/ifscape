"""Read cloth solver diagnostics and place its collision volumes in the held pose."""

from dataclasses import dataclass

from . import paused_view, thumbnails
from .document import entity_path, require
from .transforms import mul, pose


def describe():
    return {
        "op": "cloth.sample",
        "args": {"id": "cloak", "view": "game"},
        "target": "布料实体，或只挂一件布料的角色。暂停后传 ticks、generation、scene 可锁定现场。",
        "frame": "按冻结的实际姿势取样，不能传非零 timeOffset。离线可传 recording，image:true 返回同镜头干净 PNG。",
        "coordinates": "胶囊端点和 markers.position 为世界米，screen 为画面逻辑像素。inFrame 未测遮挡。",
        "stats": "stretch 为最大边相对伸长。pinOverlap 为固定点，overlap 为自由点。capsule 和 hull 从 0 起，-1 为地面。",
        "hulls": "传 hulls:true 读取当前蒙皮凸体的世界空间顶点，包含布料厚度。按 settings.hulls 顺序返回。",
        "edit": "有 path 时，将 authored 中的胶囊数组改好后用 edit 提交。修改后请重新运行到目标帧再检查。",
    }


@dataclass
class Sample:
    report: dict
    picture: dict | None

    def render(self):
        if self.picture is not None:
            size = self.report["width"], self.report["height"]
            image = thumbnails.frame(self.picture, size)
            self.report.update(
                image=True, imageWidth=image.width, imageHeight=image.height, png=thumbnails.encode(image)
            )
        return self.report


def select(entities, key):
    require(isinstance(key, str), "请指定布料或角色 id。")
    choices = [i for i, e in entities.items() if (e.get("mesh") or {}).get("cloth")]
    if key in choices:
        return key
    attached = [i for i in choices if not key or entities[i].get("parent") == key]
    require(len(attached) == 1, "请指定画面中的一件布料。", "cloth_target", choices=attached or choices)
    return attached[0]


def capsules(frame, key, settings):
    items = settings.get("capsules", [])
    if not items:
        return []
    bones = sorted({c[field] for c in items for field in ("nodeA", "nodeB") if c.get(field)})
    frames = {}
    if bones:
        parent = frame.entities[key].get("parent")
        require(parent in frame.entities, "布料骨骼的角色不在当前场景中。", "attachment_frame")
        motion = frame.draw({"onlyMotion": True, "motion": {"id": parent, "nodeFrames": bones}})["motion"]
        frames = motion["nodeFrames"]
    pivot, basis, _ = pose(frame.entities, key, {})

    def point(node, offset):
        axes, origin = (frames[node][:3], frames[node][3]) if node else (basis, pivot)
        return [a + b for a, b in zip(origin, mul(axes, offset))]

    result = []
    for index, c in enumerate(items):
        first = c.get("nodeA", "")
        second = c.get("nodeB", first)
        result.append(
            dict(
                index=index,
                nodeA=first,
                nodeB=second,
                radius=c["radius"],
                a=point(first, c["a"]),
                b=point(second, c.get("b", c["a"])),
            )
        )
    return result


def sample(session, args):
    from toolchain.inspection.study import _project

    require(args.keys() <= paused_view.FRAME_ARGS | {"id", "hulls"}, "布料检查中有未知参数。")
    require(type(args.get("hulls", False)) is bool, "hulls 应为布尔值。")
    require(type(args.get("image", False)) is bool, "image 应为布尔值。")
    require(args.get("timeOffset", 0) == 0, "请步进或定位到目标帧。动作预览不求解布料。")
    frame = paused_view.prepare(session, args, allow_game_scene=True)
    key = select(frame.entities, args.get("id", session.selection))
    entity = frame.entities[key]
    settings = entity["mesh"]["cloth"]
    stats = (frame.cloth or {}).get(key, {})
    volumes = capsules(frame, key, settings)

    def projection(point):
        xy, inside = _project(point, frame.report["camera3d"], frame.size)
        return dict(screen=xy, inFrame=inside)

    for item in volumes:
        item.update(projectedA=projection(item["a"]), projectedB=projection(item["b"]))
    markers = []
    for name in ("edgeCenter", "pinOverlap", "overlap"):
        if name in stats and (name != "edgeCenter" or stats.get("stretch", 0) > 0):
            position = stats[name] if name == "edgeCenter" else stats[name]["position"]
            markers.append(dict(kind=name, position=position, **projection(position)))
    report = dict(
        **frame.report,
        width=frame.size[0],
        height=frame.size[1],
        id=key,
        parent=entity.get("parent"),
        parentNode=entity.get("parentNode"),
        model=entity["mesh"]["model"],
        settings=settings,
        stats=stats,
        solved=bool(stats),
        markers=markers,
        capsules=volumes,
    )
    if args.get("hulls") and stats.get("hullSamples"):
        report["hulls"] = frame.draw({"clothHulls": key})["clothHulls"]
    if frame.report["scene"] == session.doc.scene:
        draft = session.doc.current["entities"].get(key, {})
        mesh = draft.get("mesh") or {}
        if (
            mesh.get("model") == report["model"]
            and isinstance(mesh.get("cloth"), dict)
            and all((draft.get(k) or "") == (entity.get(k) or "") for k in ("parent", "parentNode"))
        ):
            report["path"] = entity_path(key) + "/mesh/cloth/capsules"
            report["authored"] = mesh["cloth"].get("capsules", [])
    return Sample(report, frame.draw(frame.query) if args.get("image") else None)
