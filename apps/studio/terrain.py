"""Terrain authoring over project-local sources. The asset compiler owns all generation."""

from base64 import b64encode
from itertools import chain
from math import isfinite
import os
from pathlib import PurePosixPath
import re
import struct

from toolchain.build.identity import digest, fingerprint, identify
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations
from toolchain.workspace.workspace import guard_project, policy

from . import resources, track_assets, writeback
from .document import require

RECIPE_BYTES = 2 * 1024 * 1024
MAX_POINTS = 128


def describe():
    return {
        "sources": {"op": "terrain.sources", "args": {"query": "", "limit": 48}},
        "shared": {
            "op": "terrain.strokes",
            "args": ["samples?", "proposal?", "contacts?"],
            "requires": "Windows Studio brush",
        },
        "propose": {
            "op": "terrain.propose",
            "args": ["basis", "append|strokes", "label?", "supersede?"],
            "requires": "Windows Studio brush",
        },
        "open": {"op": "terrain.sources", "args": {"file": "art/valley/terrain.json"}},
        "plan": {
            "op": "terrain.plan",
            "args": ["recipe", "value?", "source?", "out?", "scene?", "samples?", "preview?", "keep?"],
        },
        "create": {"op": "terrain.create", "args": ["recipe", "value?", "source?", "out", "scene?", "ticket"]},
        "sculpt": {
            "op": "terrain.sculpt",
            "args": [
                "scene?",
                "recipe?",
                "out?",
                "strokes",
                "samples?",
                "preview?",
                "keep?",
                "draft?",
                "contacts?",
                "follow?",
                "replant?",
            ],
            "contacts": {"query": "", "start": 0, "limit": 64},
            "follow": "Up to 128 static roots, preserve their height above the new surface",
            "replant": "Choose up to 16 IDs with groves.items[].canReplant. Re-evaluates their scatter recipes and may move or replace sites.",
            "tools": ["raise", "lower", "flatten", "smooth", "paint", "erase"],
            "stroke": {
                "tool": "raise",
                "radius": 4,
                "points": [[0, 0], [1, 0]],
                "amount": 1,
                "strength": 0.7,
                "hardness": 0.4,
            },
        },
        "view": {
            "op": "terrain.view",
            "host": "windows",
            "args": [
                "scene?",
                "recipe?",
                "strokes?",
                "follow?",
                "replant?",
                "camera3d?",
                "point?",
                "trace?",
                "radius?",
                "original?",
                "copy?",
                "replace?",
                "picking?",
                "draft?",
                "ticket?",
                "release?",
            ],
            "placement": "For a partitioned terrain, use copy from plan with scatter.target=<cell>/surface. New objects live in the host.",
        },
        "derive": {
            "op": "terrain.derive",
            "args": ["scene?", "recipe?", "out", "strokes", "ticket", "draft?", "follow?", "replant?"],
        },
        "space": "world",
        "sample": {"op": "terrain.sample", "args": {"ticket": "from terrain.plan with keep=true", "samples": [[0, 0]]}},
        "maxSamples": MAX_POINTS,
    }


def path_for(project, name, *, recipe=False):
    require(
        isinstance(name, str)
        and name.startswith("art/" if recipe else ("assets/", "art/"))
        and (name.endswith(".json") if recipe else name.lower().endswith(".png"))
        and len(name.encode("utf-8")) <= 240
        and not any(c in name for c in ":\\\x00")
        and all(
            part
            and part.isprintable()
            and not part.startswith(".")
            and not part.endswith((" ", "."))
            and not os.path.isreserved(part)
            and part.casefold() not in {"feedback", "userdata", "__pycache__"}
            for part in name.split("/")
        ),
        "请填写工程中的 art/*.json 配方或 art/、assets/ 下的 PNG 文件。",
        "bad_terrain_path",
    )
    guard_project(project.path / name)
    # Match the spelling and reject aliases before reading a recipe or publishing.
    return track_assets.target(project, name, "terrain")


def read_recipe(project, name):
    path = path_for(project, name, recipe=True)
    require(
        path.is_file() and path.stat().st_size <= RECIPE_BYTES,
        "配方须为 2 MiB 以内的 JSON 文件。",
        "invalid_terrain",
        file=name,
    )
    with path.open("rb") as stream:
        data = stream.read(RECIPE_BYTES + 1)
    require(len(data) <= RECIPE_BYTES, "配方过大。", "invalid_terrain", file=name)
    value = parse_object(data, name)
    require(isinstance(value.get("height"), str) and "size" in value, "请选择地形配方。", "invalid_terrain", file=name)
    return value, digest(data)


def header(path):
    # Inspect only the IHDR for discovery. The compiler validates and decodes
    # all chosen images before a plan can be confirmed.
    with path.open("rb") as stream:
        data = stream.read(26)
    if len(data) != 26 or not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        return None
    w, h, bits, color = struct.unpack(">IIBB", data[16:])
    return {"resolution": [w, h], "bits": bits, "gray": color == 0 and bits in (8, 16)}


def tile_for(image):
    w, h = image["resolution"]
    if not image["gray"] or min(w, h) <= 1 or max(w, h) > 4097:
        return None
    return next(
        (n for n in (64, 32, 16, 8) if (w - 1) % n == 0 and (h - 1) % n == 0 and (w - 1) * (h - 1) <= 4096 * n * n),
        None,
    )


def available(project, base, *, recipe=False):
    stem = base.removesuffix(".terrain.json") if recipe else base
    names = ["scenes", "assets/terrain", "art/terrain"]
    if recipe:
        names = [str(PurePosixPath(stem).parent)]
        stem = PurePosixPath(stem).name
    used = set()
    for name in names:
        folder = guard_project(project.path / name)
        if folder.is_dir():
            used.update(track_assets.folded(p.name) for p in folder.iterdir())
            if name == "art/terrain" and not recipe:
                used.update(track_assets.folded(p.name.removesuffix(".origin.json")) for p in folder.iterdir())
    i = 1
    while True:
        candidate = stem + ("" if i == 1 else f"_{i:02}") + (".terrain.json" if recipe else "")
        if track_assets.folded(candidate) not in used:
            return names[0] + "/" + candidate
        i += 1


def suggestion(project, file):
    source = PurePosixPath(file)
    name = source.stem.removesuffix(".terrain")
    if name.casefold() in {"terrain", "height", "heightmap"} and len(source.parts) > 2:
        name = source.parent.name
    name = re.sub(r"[^\w.-]+", "_", name).strip("_.-")[:55] or "terrain"
    if os.path.isreserved(name):
        name = "land_" + name
    folder = source.parent if source.parts[0] == "art" else PurePosixPath("art/terrain")
    return available(project, name), available(project, str(folder / (name + ".terrain.json")), recipe=True)


def open_source(session, name):
    require(isinstance(name, str), "请指定高度图或配方。")
    project = session.project
    if name.endswith(".json"):
        value, sha = read_recipe(project, name)
        out, alternate = suggestion(project, name)
        return {
            "recipe": name,
            "source": {"file": name, "sha256": sha},
            "value": value,
            "newRecipe": alternate,
            "out": out,
        }
    path = path_for(project, name)
    require(path.is_file(), "找不到高度图。", "missing_resource", file=name)
    image = header(path)
    require(image and image["gray"], "高度图需要单通道 8 位或 16 位灰度 PNG。", "invalid_height", file=name)
    w, h = image["resolution"]
    tile = tile_for(image)
    require(
        tile,
        "宽高不超过 4097，减一后均须能被 8 整除，最多 4096 块。建议 257 × 257。",
        "invalid_height",
        file=name,
    )
    value = {
        "height": name,
        "size": [w - 1, max(1, min(96, (min(w, h) - 1) / 8)), h - 1],
        "tile": tile,
        "layers": [{"name": "地表", "albedo": "#85935d", "repeat": 4, "roughness": 0.88}],
    }
    out, recipe = suggestion(project, name)
    return {"recipe": recipe, "out": out, "value": value, "image": image}


def sources(session, args):
    """Discover only authoring images and named recipes, on demand."""
    if "file" in args:
        try:
            return {"revision": session.revision, **open_source(session, args["file"])}
        except OSError as exc:
            raise Problem("invalid_terrain", "无法读取地形素材。", file=args["file"]) from exc
    only = args.get("only", "sources")
    query, offset, limit = args.get("query", ""), args.get("offset", 0), args.get("limit", 48)
    require(only in ("sources", "images") and isinstance(query, str), "请选择地形来源或纹理。")
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, "请检查分页范围。")
    terms = query.casefold().split()
    rules = policy()
    art = rules.project_files(session.project.path / "art")
    assets = (f["path"] for f in session.files if f["type"] in ("png", "jpg", "jpeg"))
    images = (".png", ".jpg", ".jpeg") if only == "images" else (".png",)
    names = sorted(
        (
            name
            for name in chain((n for n, _, _ in art), assets)
            if (
                name.lower().endswith(images)
                or (only == "sources" and name.endswith(("/terrain.json", ".terrain.json")))
            )
            and all(t in name.casefold() for t in terms)
        ),
        key=lambda path: (not path.endswith(".json"), path),
    )
    items = []
    seen = 0
    for name in names:
        info = {}
        if name.lower().endswith(".png"):
            try:
                info = header(rules.guard_project(session.project.path / name))
            except (OSError, Problem):
                continue
            if not info or (only == "sources" and not tile_for(info)):
                continue
        if seen >= offset:
            items.append({"file": name, **info})
            if len(items) > limit:
                break
        seen += 1
    return {
        "revision": session.revision,
        "items": items[:limit],
        "next": offset + limit if len(items) > limit else None,
    }


def samples(plan, points):
    require(
        isinstance(points, list)
        and len(points) <= MAX_POINTS
        and all(
            isinstance(p, list)
            and len(p) == 2
            and all(type(n) in (int, float) and abs(n) <= 1e9 and isfinite(n) for n in p)
            for p in points
        ),
        "请提供最多 128 个世界坐标 [X,Z]。",
    )
    return [plan.sample(x, z) for x, z in points]


def sample(session, args):
    key, scope, plan = session.terrain_plan or (None, None, None)
    if args.get("release") is True:
        if key == args.get("ticket"):
            session.terrain_plan = None
        return {"revision": session.revision}
    require(
        plan is not None and key == args.get("ticket") and scope == (session.stamp, session.doc.content),
        "地形试算已过期，请重新预览。",
        "stale_preview",
    )
    return {"revision": session.revision, "samples": samples(plan, args.get("samples"))}


def guidance(value, problem):
    """Retain the compiler path and cause while suggesting a concrete fix."""
    path = problem.details.get("path", "")
    if path == "/height":
        return "请检查高度图路径与图片。使用单通道 8 位或 16 位灰度 PNG，宽、高各减一后均须能整除每块格数。"
    match = re.fullmatch(r"/layers/([0-3])(?:/(\w+))?", path)
    if not match:
        return None
    index = int(match[1])
    key = match[2]
    prefix = f"第 {index + 1} 层"
    if key == "mask":
        return (
            prefix + "遮罩需使用与高度图像素尺寸相同的单通道 8 位或 16 位灰度 PNG。请检查文件路径、尺寸与图片完整性。"
        )
    if key == "relief":
        return prefix + "表面起伏需要单通道 8 位或 16 位灰度 PNG。请检查文件路径与图片完整性。"
    if key in ("albedo", "normal", "orm"):
        return prefix + "请检查纹理路径和图片。使用 PNG、JPEG 或 #RRGGBB 基色。"
    if key is None and isinstance(value.get("layers"), list) and index < len(value["layers"]):
        layer = value["layers"][index]
        if isinstance(layer, dict) and "orm" in layer and "roughness" in layer:
            return prefix + "已指定 ORM 纹理，请清空常量粗糙度，或移除 ORM。"
    return None


def prepare(session, args, *, write=False):
    from toolchain.assets import terrain as compiler

    file = args.get("recipe")
    project = session.project
    path = path_for(project, file, recipe=True)
    source = args.get("source")
    if source is not None:
        require(isinstance(source, dict), "请提供来源配方路径与版本。")
        _, sha = read_recipe(project, source.get("file"))
        require(source.get("sha256") == sha, "来源配方已在外部改变。", "source_conflict", file=source.get("file"))
    current, sha = read_recipe(project, file) if path.exists() else (None, None)
    value = args.get("value", current)
    require(isinstance(value, dict), "请提供地形配方。")
    if current is not None:
        require(fingerprint(value) == fingerprint(current), "配方已存在，请将修改另存到新文件。", "exists", file=file)
        value = current
    scene = args.get("scene")
    if scene is not None:
        require(
            scene == session.doc.scene and not session.doc.overrides,
            "派生场景前请先保存当前草稿，或改为建立独立场景。",
            "unsaved",
        )
    out = args.get("out")
    if write:
        require(isinstance(out, str) and out, "请提供未占用的场景目录。", "bad_output")
    try:
        planned = compiler.plan(project, file, value, scene=scene, out=out)
    except Problem as exc:
        hint = guidance(value, exc) if exc.code == "bad_terrain" else None
        if not hint:
            raise
        raise Problem(exc.code, hint, diagnostic=str(exc), **exc.details) from exc
    report = planned.report
    ticket = fingerprint([session.stamp, session.doc.content, scene, out, file, value, sha, source, report["inputs"]])
    return planned, ticket, current is None


def forecast(session, args, actor):
    keep = args.get("keep", actor == "ui")
    require(type(keep) is bool and type(args.get("preview", False)) is bool, "请检查预览选项。")
    if keep:
        session.terrain_plan = None
    try:
        planned, ticket, new = prepare(session, args)
        result = {"revision": session.revision, "ticket": ticket, "writeRecipe": new, "report": planned.report}
        if args.get("samples") is not None:
            result["samples"] = samples(planned, args["samples"])
        if args.get("preview"):
            result["image"] = "data:image/png;base64," + b64encode(planned.preview()).decode("ascii")
        if keep:
            session.terrain_plan = (ticket, (session.stamp, session.doc.content), planned)
        return result
    except (OSError, ValueError) as exc:
        raise Problem("invalid_terrain", str(exc)) from exc


def create(session, args):
    from toolchain.assets import terrain as compiler

    require(not session.interval and not session.draft, "请先结束反馈回看。", "review_active")
    require(not session.requests, "请先完成当前播放操作。", "viewport_busy")
    require(isinstance(args.get("ticket"), str), "请先试算本次生成内容。", "stale_preview")
    session.terrain_plan = None
    folder = session.folder / "history" / session.project.copy_id
    try:
        with locations.lock(folder / "write.lock"):
            writeback.check_version(session.project, session.stamp)
            # Re-read every image, including art/ inputs outside the game pack.
            planned, ticket, new = prepare(session, args, write=True)
            require(ticket == args["ticket"], "地形来源或设置已变化，请重新试算。", "stale_preview")
            writeback.check_version(session.project, session.stamp)
            output = compiler.publish(planned, write_recipe=new)
    except (OSError, ValueError) as exc:
        raise Problem("invalid_terrain", str(exc)) from exc
    return created(session, output, args["recipe"], new)


def created(session, output, recipe, new=True):
    # A successful export is independent of a hot reload. Only offer automatic
    # remount when every change is an addition made by this exact operation.
    written = {f for f in output["files"] if f.startswith(("assets/", "scenes/"))}
    target = None
    try:
        versions = identify(session.project)
        scan = resources.scan(session, {}, versions)
        added = versions["resources"].keys() - session.versions["resources"].keys()
        if added == written and scan["total"] == len(added) and not scan.get("blocked") and not scan["resetHistory"]:
            target = scan["target"]
    except (OSError, Problem):
        pass
    return {
        "terrain": {
            "entry": output["entry"],
            "recipe": recipe,
            "newRecipe": new,
            "files": len(written),
            "target": target,
        }
    }
