"""Inspect and edit the presentation of one explicitly selected project."""

from __future__ import annotations

from toolchain.build.identity import digest, fingerprint
from toolchain.projects import player_images
from toolchain.projects.json_patch import patched
from toolchain.projects.player_store import COVER, FILES, GAME, ICON, Snapshot, conflict, hashes, read
from toolchain.projects.project import ROOT, WINDOWS_RENDERERS, Problem, Project, parse_object
from toolchain.projects.validate import Check

# Read by the Hub rather than duplicating renderer policy in the executable.
RENDERERS = {
    "auto": ("自动", "当前优先使用 OpenGL 4.3，无法创建窗口时尝试 OpenGL 3.3。"),
    "gl33": ("OpenGL 3.3", "兼容路径。使用原始纹理，设备不支持时启动会报错。"),
    "gl43": ("OpenGL 4.3", "需要支持 OpenGL 4.3 的设备和驱动，无法启动时不自动切换。"),
    "d3d12": ("Direct3D 12 · 开发中", "开发中的独立路径，部分效果仍有差异。需要兼容的设备，失败时不自动切换。"),
}
TEXTURES = {
    "source": ("原始纹理", "直接使用美术原图。"),
    "bc7": ("预处理 BC7", "Windows 测试版与正式版会额外烘焙符合条件的贴图并保留原图。导出体积会增加。"),
}
LABELS = {
    "title": "作品名",
    "width": "设计宽度",
    "height": "设计高度",
    "pixelArt": "像素画采样",
    "fullscreen": "F11 全屏切换",
    "screenshots": "F10 截图",
    "windowsRenderer": "Windows 渲染器",
    "windowsTextures": "Windows 纹理",
}
OPTIONS = {"fullscreen": False, "screenshots": False, "windowsRenderer": "auto", "windowsTextures": "source"}
ART = {ICON: "程序图标", COVER: "工程封面"}


def _values(game):
    values = {key: game.get(key) for key in ("title", "width", "height")}
    values["pixelArt"] = game.get("pixelArt", False)
    for key, default in OPTIONS.items():
        values[key] = game.get("player", {}).get(key, default)
    return values


def _edited(source, args):
    changes = {
        "title": args.title,
        "width": args.width,
        "height": args.height,
        "pixelArt": args.pixel_art,
        "fullscreen": args.fullscreen,
        "screenshots": args.screenshots,
        "windowsRenderer": args.renderer,
        "windowsTextures": args.textures,
    }
    paths = {ICON: args.icon, COVER: args.cover}
    if args.undo is not None:
        if any(value is not None for value in (*changes.values(), *paths.values())):
            raise Problem("usage", "撤销时不能同时编辑其他字段。")
        return source.restore(args.undo), {}
    original = source.project.game
    current = _values(original)
    game = dict(original)
    player = dict(game.get("player", {}))
    for key, value in changes.items():
        if value is None:
            continue
        if key in ("pixelArt", "fullscreen", "screenshots"):
            value = value == "on"
        if key == "title" and (not value.strip() or any(ord(c) < 32 for c in value)):
            raise Problem("invalid_title", "请填写单行作品名，不使用控制字符。")
        if value != current[key]:
            if key in OPTIONS:
                player[key] = value
                game["player"] = player
            else:
                game[key] = value
    result = dict(source.before)
    if game != original:
        result[GAME] = patched(source.before[GAME], original, game)
    images = {}
    for name, path in paths.items():
        if path is None:
            continue
        file = source.rules.guard_project(path)
        if file == source.root / name and source.before[name] is not None:
            continue
        if any(file == source.root / other and paths[other] is not None for other in ART if other != name):
            raise Problem("art_conflict", "所选原图也是本次将更换的文件，请保留原图后分开设置。", file=str(file))
        contents = read(file)
        result[name] = player_images.prepare(name, contents)
        images[name] = {"path": str(file), "sha256": digest(contents)}
    return result, images


def _changes(original, current, before, after):
    result = [
        {"field": k, "label": label, "before": original[k], "after": current[k]}
        for k, label in LABELS.items()
        if original[k] != current[k]
    ]
    for name, label in ART.items():
        if before[name] != after[name]:
            result.append(
                {
                    "field": name,
                    "label": label,
                    "before": digest(before[name]) if before[name] is not None else None,
                    "after": digest(after[name]) if after[name] is not None else None,
                }
            )
    return result


def _validate(game):
    check = Check(game)
    check.player()
    if check.issues:
        issue = check.issues[0]
        msg = "请填写 1 到 16384 之间的整数。" if issue["path"] in ("/width", "/height") else issue["message"]
        raise Problem("invalid_player", f"game.json {issue['path']} · {msg}", issues=check.issues)


def settings(args):
    source = Snapshot(args.path)
    if args.expect is not None and args.expect != source.revision:
        raise conflict()
    if not isinstance(source.project.game.get("player", {}), dict):
        raise Problem("invalid_player", "请将 game.json 的 player 修复为对象后再编辑。")
    result, images = _edited(source, args)
    current = Project(source.root, parse_object(result[GAME], GAME))
    if current.id != source.project.id:
        raise Problem("wrong_project", "更改设置不能切换工程或存档 ID。")
    _validate(current)
    values = _values(current.game)
    changes = _changes(_values(source.project.game), values, source.before, result)
    files = [name for name in FILES if source.before[name] != result[name]]
    editable = not any(source.root.is_relative_to(ROOT / k) for k in ("templates", "examples"))
    if files and not editable:
        raise Problem("bundled_project", "内置模板和学习工程只供查看，请先从此新建独立工程。")
    token = (
        fingerprint({"revision": source.revision, "after": hashes(result), "art": images, "undo": args.undo})
        if files
        else None
    )
    if args.apply is not None and args.apply != token:
        raise conflict()
    details = {
        **source.owner,
        "path": str(source.root),
        "editable": editable,
        "revision": source.revision,
        "values": values,
        "changes": changes,
        "files": files,
        "images": images,
        "icon": player_images.description(ICON, result[ICON], images=args.images),
        "cover": player_images.description(COVER, result[COVER], images=args.images),
        "renderers": [{"id": key, "label": RENDERERS[key][0], "note": RENDERERS[key][1]} for key in WINDOWS_RENDERERS],
        "textures": [{"id": key, "label": label, "note": note} for key, (label, note) in TEXTURES.items()],
    }
    if args.apply is None:
        return {**details, "preview": bool(files), "token": token, "lastReceipt": source.last()}
    saved = source.commit(result)
    return {
        **details,
        **saved,
        "preview": False,
        "applied": True,
        "lastReceipt": saved["receipt"],
        "revision": fingerprint({**source.owner, "files": hashes(result)}),
    }
