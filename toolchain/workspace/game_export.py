"""Local one-click exports for Hub users and agents, sharing the player packager."""

from __future__ import annotations

import secrets
import time

from toolchain.build.documents import Documents, changed
from toolchain.build.package import package
from toolchain.projects.project import Problem, Project, ROOT, build
from toolchain.workspace import locations, workspace


def _output(parent, game):
    rules = workspace.policy()
    target = rules.guard_project(parent)
    home = locations.home()
    if target.exists() and not target.is_dir():
        raise Problem("invalid_output", "导出位置被文件占用，请选择其他父目录。", path=str(target))
    if target.is_relative_to(game.path) or (
        ROOT == home / "Engine" and any(target.is_relative_to(p) for p in (ROOT, home / "Runtime"))
    ):
        raise Problem("invalid_output", "请在工程和引擎文件夹之外选择导出位置。", path=str(target))
    for folder in (target, *target.parents):
        if rules.guard(folder / "game.json").is_file():
            raise Problem("invalid_output", "导出位置位于已有游戏工程中，请另选目录。", path=str(folder))
    locations.protect_generated(target)
    return target


def _storage(game, platform, dev):
    if dev:
        feedback = "默认写入 userdata/feedback" if platform == "windows" else "保存到浏览器下载目录"
        return f"共创版启用 F8 反馈，反馈{feedback}。本局存档只保留在内存中。"
    if platform == "web":
        return f"正式版关闭开发接口。存档按站点和游戏 ID {game.id} 保存在浏览器本地，换端口会切换存档。"
    return f"正式版关闭开发接口。独立解压时默认存档在游戏旁的 userdata/saves/{game.id}，关联引擎时跟随其路径设置。"


def export_game(args):
    game = Project.load(args.project)
    owner = f"{game.id}/{game.copy_id}"
    if args.expect and args.expect != owner and not args.expect.startswith(owner + "/"):
        raise Problem("changed_project", "所选工程或存档 ID 已变动，请返回工程库重新确认。", actual=owner)
    if args.jobs is not None and args.jobs < 1:
        raise Problem("usage", "编译并发数需要为正整数。")
    platform, dev = args.platform, args.dev
    parent = _output(args.dest or locations.location("dist"), game)
    documents = Documents(game, ROOT / "licenses")
    key = f"{owner}/{documents.revision}"
    if args.expect and args.expect != key and not (args.preview and args.expect == owner):
        raise changed()
    details = {
        "project": game.id,
        "title": game.game.get("title") or game.path.name,
        "copy": game.copy_id,
        "source": str(game.path),
        "expected": key,
        "platform": platform,
        "profile": "dev" if dev else "release",
        "parent": str(parent),
        "storage": _storage(game, platform, dev),
        "preview": args.preview,
        "zipOnly": args.zip_only,
    }
    if args.preview:
        return {
            **details,
            "documents": documents.summary(),
            "storageOptions": {
                host: {"release": _storage(game, host, False), "dev": _storage(game, host, True)}
                for host in ("windows", "web")
            },
        }

    stage = "build"
    try:
        directory = game.build_dir(platform, None, dev=dev, release=not dev)
        start = time.perf_counter()
        binary = build(
            game, platform, directory, clean=False, no_build=False, quiet=True, jobs=args.jobs, dev=dev, release=not dev
        )
        build_ms = round((time.perf_counter() - start) * 1000, 2)
        stage = "package"
        # Reserve only after a successful build. A second click or another
        # project copy with the same save ID must never replace an old ZIP.
        name = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        folder = _output(parent, game) / name
        folder.mkdir(parents=True, exist_ok=False)
        result = package(
            game, platform, binary, folder, dev=dev, zip_only=args.zip_only, expected_documents=documents.revision
        )
        result["work"]["buildMs"] = build_ms
    except (Problem, OSError, ImportError) as exc:
        data = dict(exc.details) if isinstance(exc, Problem) else {}
        data.update(stage=stage, source=str(game.path), parent=str(parent))
        data.setdefault(
            "remedy",
            (
                f"请检查编译日志和工程文件，运行 Ifscape.Cli.exe hub doctor --require {platform} 核对工具。"
                if stage == "build"
                else "请核对导出位置、权限与可用空间，保留已导出的文件后重试。"
            ),
        )
        raise Problem(exc.code if isinstance(exc, Problem) else "export_failed", str(exc), **data) from exc
    return {**details, **result, "output": str(folder)}
