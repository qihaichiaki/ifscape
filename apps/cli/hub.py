"""Project selection shared by Ifscape Hub and its local CLI.

The workspace index is a read-only snapshot. Only explicit opens and creates
reach the short local history, which is never a source of project metadata.
"""
from __future__ import annotations

import argparse
import base64
from pathlib import Path
import shutil
import subprocess
import sys

from apps.cli import create
from toolchain.workspace import locations, workspace, recent as history
from toolchain.workspace.diagnostics import TARGETS
from toolchain.projects.project import (
    BUNDLED_EXAMPLES,
    PROJECT_NOTICES,
    TEMPLATE_REQUIREMENTS,
    TEMPLATES,
    ROOT,
    VERSION,
    WINDOWS_RENDERERS,
    Problem,
    Project,
    check_folder_name,
    projects,
    read_object,
)


def register(command):
    hub = command("hub", "Find workspaces, inspect storage and manage the local project list")
    actions = hub.add_subparsers(dest="action", required=True)

    def add(action, help):
        parser = actions.add_parser(action, help=help, description=help, allow_abbrev=False)
        parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        return parser

    for kind, label in (("list", "Read the workspace without measuring disk usage"),
                        ("space", "Measure each file once and explain storage ownership")):
        p = add(kind, label)
        p.add_argument("--project", help="filter by project id, copy id or full path")
        p.add_argument("--root", help="one-time workspace selection, retaining local exclusions")
    add("settings", "Show Hub scope, installation and paths, without scanning")
    add("templates", "List installed starters, scripting languages, tests and compiler-free targets")
    player = add("player", "Read player settings by path or preview changes before --apply TOKEN")
    player.add_argument("path", help="selected game folder or game.json, never looked up by ID")
    player.add_argument("--title", help="window and product title, leaves the save ID and folder unchanged")
    player.add_argument("--width", type=int, help="design width in pixels")
    player.add_argument("--height", type=int, help="design height in pixels")
    player.add_argument("--pixel-art", choices=("on", "off"), help="pixel art sampling")
    player.add_argument("--fullscreen", choices=("on", "off"), help="enable the F11 fullscreen shortcut")
    player.add_argument("--screenshots", choices=("on", "off"), help="enable the F10 screenshot shortcut")
    player.add_argument("--renderer", choices=WINDOWS_RENDERERS, help="Windows renderer")
    player.add_argument("--textures", choices=("source", "bc7"), help="Windows standalone texture policy")
    player.add_argument("--icon", help="fit PNG, JPEG or ICO artwork into assets/icon.ico")
    player.add_argument("--cover", help="crop PNG or JPEG artwork to a 16:9 library cover")
    player.add_argument("--images", action="store_true", help="include small PNG previews in the response")
    player.add_argument("--undo", metavar="RECEIPT", help="preview restoring the verified originals of one save")
    player.add_argument("--expect", metavar="REVISION", help="require the exact revision shown when opening")
    player.add_argument("--apply", metavar="TOKEN", help="commit only the exact preview, repeating its arguments")
    doctor = add("doctor", "Check Web, Windows, Studio and art dependencies without scanning projects")
    doctor.add_argument("--require", choices=TARGETS, help="exit nonzero if this workflow lacks a required tool")
    export = add("export", "Build and export a player into a fresh folder, preserving earlier exports")
    export.add_argument("project", help="trusted game folder, game.json or ID")
    export.add_argument("--platform", "-p", choices=("windows", "web"), default="windows")
    export.add_argument("--dest", help="parent directory, defaults to the configured dist folder")
    export.add_argument("--zip-only", action="store_true", help="write the ZIP and manifest without an expanded copy")
    export.add_argument("--dev", action="store_true", help="enable playtest feedback with session-only saves")
    export.add_argument("--jobs", "-j", type=int)
    export.add_argument("--preview", action="store_true", help="show player notes, project and output without building")
    export.add_argument("--expect", help="require the project copy, title and player notes shown in --preview")
    add("verify", "Verify key installed files and Studio against the local SHA-256 receipts")
    live = add("live", "Check Windows live players without sending commands or opening a game")
    live.add_argument("--project", help="filter by project id, copy id or full path")
    live.add_argument("--build-dir", help="only examine one Windows build directory")
    check = add("budget", "Read verified Web and Windows live process costs without changing any limits")
    check.add_argument("--project", help="filter by project id, copy id or full path")
    check.add_argument("--memory-mib", type=int, metavar="N", help="compare this snapshot with N MiB")
    library_path = add("set-library", "Set the default parent for new projects, without moving any files")
    library_path.add_argument("path")
    library_path.add_argument("--revision", required=True, type=int)
    add("library", "Dashboard including recent projects and bundled examples")
    add("cover", "Read the optional PNG of a selected project").add_argument("path")
    start = add("create", "Create one project and add it to recent projects")
    start.add_argument("title", help="display name and new folder name, including Unicode")
    start.add_argument("--parent", help="existing or new parent folder, defaults to the game library")
    create.options(start, hub=True)
    add("remember", "Validate project identity and add its current path to recents").add_argument("path")
    add("forget", "Remove a recent location only; leave every file intact").add_argument("path")


def settings(*, diagnose=True):
    main = locations.home()
    receipt = workspace.guard(main / "package.json")
    runtime = read_object(receipt) if receipt.is_file() else {}
    result = {
        **workspace.scope(),
        "library": str(locations.game_library()),
        "home": str(main),
        "version": VERSION,
        "revision": runtime.get("revision"),
        "settingsRevision": locations._config()["revision"],
        "python": sys.version.split()[0],
        "emsdk": runtime.get("emsdk"),
        "sdkMode": runtime.get("sdkMode"),
        "luaPlayers": runtime.get("luaPlayers", []),
    }
    if diagnose:
        if runtime.get("sdkMode") == "lua":
            result["tools"] = {"webMode": "lua", "web": None}
            return result
        from toolchain.build import toolchain
        try:
            env, _ = toolchain.environment("web")
            result["tools"] = {key: shutil.which(key, path=env["PATH"]) for key in ("cmake", "ninja")}
            result["tools"]["web"] = env["EMSDK"]
            result["tools"]["webMode"] = env["IFSCAPE_SDK_MODE"]
            result["emsdk"] = result["emsdk"] or toolchain.SDK_VERSION
        except (OSError, ValueError, RuntimeError, Problem, subprocess.SubprocessError) as exc:
            result["tools"] = {"error": str(exc)}
    return result


def templates():
    """Inspect only curated engine inputs. Never enumerate a user library for discovery."""
    from toolchain.build import lua_players
    from toolchain.build.build import resources
    from toolchain.projects.validate import Check

    players = []
    digest = lua_players.installed()
    if digest:
        _, files = lua_players.verify(ROOT.parent / lua_players.INDEX, ROOT, digest=digest)
        players = [p for p in lua_players.PROGRAMS if any(name.startswith(p + "/") for name in files)]
    # guard_project discovers storage owners throughout the workspace. These
    # fixed engine paths need only the local exclusion and redirection checks.
    guard = workspace.policy().guard
    rows = []
    for name in TEMPLATES:
        study = name in BUNDLED_EXAMPLES
        folder = ROOT / ("examples" if study else "templates") / name
        game = Project(folder, read_object(guard(folder / "game.json")))
        inputs = [key for key, _ in resources(guard(folder / "src"), "project/src", code=True)]
        check = Check(game)
        check.manifest()
        if check.issues:
            raise Problem("invalid_template", "工程起点的配置或入口无效。", template=name, issues=check.issues)
        scene = game.game["scene"]
        content = read_object(guard(folder / scene))
        script = lua_players.script_only(game, inputs)
        tests = guard(folder / "tests")
        requirements = TEMPLATE_REQUIREMENTS.get(name, {})
        platforms = [p for p in players if p == requirements.get("platform", p)]
        rows.append(
            {
                "template": name,
                "kind": "study" if study else "scene" if name in ("basic2d", "basic3d") else "game",
                "title": game.game["title"],
                "path": str(folder),
                "dimension": "3d" if "camera3d" in content else "2d",
                "language": "lua" if script else "cpp",
                "entry": game.game["script"] if script else "src",
                "scene": scene,
                "tests": [p.name for p in sorted(tests.glob("*.json")) if guard(p).is_file()],
                "guide": "README.md" if guard(folder / "README.md").is_file() else None,
                "play": "PLAY.md" if guard(folder / "PLAY.md").is_file() else None,
                "cover": "cover.png" if guard(folder / "cover.png").is_file() else None,
                "notices": [n for n in PROJECT_NOTICES if guard(folder / n).is_file()],
                "compilerFree": platforms if script else [],
                "requirements": requirements,
            }
        )
    return {
        "templates": rows,
        "newDefault": "basic3d" if players else "2d",
        "hubDefault": "basic3d" if players else "basic2d",
    }


def _remember(row, *, direct=False):
    # The project already exists, even if a locked personal history cannot be updated.
    try:
        if direct:
            history.record(Path(row["path"]), direct=True)
        else:
            history.record(Path(row["path"]))
    except (Problem, OSError) as exc:
        row["warning"] = f"工程已保留，最近列表未写入。{exc}"
    return row


def _row(game):
    path = game.path
    info = {"id": game.id, "copy": game.copy_id, "title": game.game.get("title") or path.name,
            "path": str(path), "scene": game.game.get("scene")}
    return _with_cover(info)


def _with_cover(info):
    try:
        cover = workspace.guard(Path(info["path"]) / "cover.png")
        if cover.is_file() and cover.stat().st_size <= 16 * 1024 * 1024:
            info["cover"] = str(cover)
    except (OSError, Problem):
        pass
    return info


def _cover(folder):
    # A selection can outlive the scan that discovered it. Don't let the
    # desktop reopen a cached file path after a policy or junction change.
    rules = workspace.policy()
    project = Project.load(str(rules.guard_project(folder)), rules=rules)
    file = rules.guard_project(project.path / "cover.png")
    with file.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
            raise Problem("invalid_cover", "工程封面需要使用 PNG。")
        width, height = int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")
        if not (0 < width <= 16384 and 0 < height <= 16384 and width * height <= 32 * 1024 * 1024):
            raise Problem("large_cover", "工程封面尺寸过大或无效，请缩小后重试。")
        stream.seek(0)
        data = stream.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise Problem("large_cover", "工程封面超过 16 MiB。")
    return {"png": base64.b64encode(data).decode("ascii"), "width": width, "height": height}


def library():
    data = settings(diagnose=False)
    issues = []
    rules = workspace.policy()
    try:
        snap = workspace.scan(rules=rules)
        issues.extend(snap["issues"])
        data["elapsedMs"] = snap["elapsedMs"]
    except (OSError, Problem) as exc:
        issues.append({"message": str(exc), "path": data["root"]})
        snap = {"games": []}
    indexed = {Path(g["path"]): g for g in snap["games"]}
    # Link only issues belonging to this copy. A damaged historic export
    # must not make a healthy sibling or the source project look unusable.
    for row in indexed.values():
        row["inWorkspace"] = True
    for issue in issues:
        if not issue.get("path"):
            continue
        origin = Path(issue["path"])
        for parent in (origin, *origin.parents):
            if parent in indexed:
                indexed[parent].setdefault("issues", []).append(issue)
                break
    try:
        recent = history.folders(history.history_file(), rules)
    except (OSError, Problem) as exc:
        recent = []
        issues.append({"message": str(exc)})
    # An explicit open may be outside the workspace. Never add such rows to
    # statistics. Re-read every descriptor and reapply current exclusions.
    for folder in recent:
        if folder not in indexed:
            try:
                indexed[folder] = _row(Project.load(str(folder), rules=rules))
            except (OSError, Problem) as exc:
                if isinstance(exc, Problem) and exc.code in ("excluded", "linked_path", "protected_path"):
                    continue
                indexed[folder] = {"title": folder.name, "path": str(folder), "error": str(exc)}
    for item in projects(rules=rules)["games"]:
        path = Path(item["path"])
        if path not in indexed:
            indexed[path] = item if "error" in item else _row(Project.load(str(path), rules=rules))
    for folder, row in indexed.items():
        row["sample"] = folder.parent == ROOT / "examples"
        row["recent"] = recent.index(folder) + 1 if folder in recent else None
    # Recently opened copies first, followed by games with a saved Web origin.
    data.update(games=sorted(indexed.values(), key=lambda row: (
        row["recent"] or 33, row.get("port") or 65536, row["path"].casefold())),
                issues=issues)
    return data


def budget(project=None, memory_mib=None):
    """One read-only comparison. Only the original session readers query processes."""
    from toolchain.sessions import live_status, sessions, windows_process
    if memory_mib is not None and (type(memory_mib) is not int or memory_mib <= 0):
        raise Problem("usage", "内存预算请输入正整数，单位为 MiB。")
    limit = memory_mib * 1024 * 1024 if memory_mib is not None else None
    known = {}
    unknown = 0
    for kind, reader, collection, active in (
            ("windows", live_status.snapshot, "live", {"running"}),
            ("web", sessions.snapshot, "sessions", sessions.ACTIVE)):
        try:
            rows = reader(project=project)[collection]
        except OSError:
            # An inaccessible registry is not evidence of an empty registry.
            unknown += 1
            continue
        for row in rows:
            state, reason = row.get("state"), row.get("reason")
            if state == "exited" or reason in ("foreign_install", "release_incomplete"):
                continue
            # Missing build files leave the player's presence uncertain, even
            # when the registration is stale. A proven exit is different.
            if state == "stale" and reason not in ("missing_source", "missing_project", "engine_changed", "missing_binary"):
                continue
            pid, created = row.get("pid"), row.get("created")
            if state not in active or type(pid) is not int or pid <= 0 or not isinstance(created, str) or not created:
                unknown += 1
                continue
            # Whitelist only public identifiers and counters. A repeated
            # observation can fill a missing sample, never add a second cost.
            key = pid, created
            if key not in known:
                fields = ("project", "title", "copy", "pid", "created", "state")
                known[key] = {"kind": kind, **{name: row.get(name) for name in fields}}
                if kind == "web" and row.get("owner"):
                    known[key]["owner"] = row["owner"]
            for name in ("workingSetBytes", "peakWorkingSetBytes", "cpuMs"):
                value = row.get(name)
                if known[key].get(name) is None:
                    known[key][name] = value if type(value) is int and value >= 0 else None
    processes = list(known.values())
    totals = windows_process.summary(processes, sessions.ACTIVE)
    if limit is None:
        status = "unlimited"
    elif totals["workingSetBytes"] > limit:
        status = "over"
    elif unknown or totals["running"] != totals["measured"]:
        status = "incomplete"
    else:
        status = "within"
    return dict(**totals, unknown=unknown, budgetBytes=limit, status=status, processes=processes)


def dispatch(args):
    if args.action == "player":
        from toolchain.projects.player_settings import settings as player_settings

        return player_settings(args)
    if args.action == "templates":
        return templates()
    if args.action == "export":
        from toolchain.workspace.game_export import export_game

        return export_game(args)
    if args.action == "settings":
        return settings()
    if args.action == "doctor":
        from toolchain.workspace.diagnostics import inspect_tools

        info = settings(diagnose=False)
        info.update(
            inspect_tools(
                installed=bool(info["revision"]), players=info["luaPlayers"], compact=info["sdkMode"] == "lua"
            )
        )
        if args.require:
            target = info["targets"][args.require]
            info.update(required=args.require, ok=target["ready"])
            if not target["ready"]:
                fixes = [check["remedy"] for check in info["checks"] if check["id"] in target["blockedBy"]]
                if args.require in ("studio", "studio-windows") and info["targets"]["studio-web"]["ready"]:
                    fixes.append("可用 studio open 工程目录 --target web 启动 Web 工作台。")
                info["error"] = {
                    "code": "missing_tools",
                    "message": "请检查未就绪的工具和修复指引。",
                    "remedy": "\n".join(dict.fromkeys(fixes)),
                    **target,
                }
        return info
    if args.action == "verify":
        from toolchain.workspace.installation import verify
        return verify()
    if args.action == "live":
        from toolchain.sessions.live_status import snapshot
        return snapshot(project=args.project, build_dir=args.build_dir)
    if args.action == "budget":
        return budget(args.project, args.memory_mib)
    if args.action == "set-library":
        path = workspace.guard_project(args.path)
        locations.protect_generated(path)
        return locations.change("games", str(path), revision=args.revision)
    if args.action == "library":
        return library()
    if args.action == "cover":
        return _cover(args.path)
    if args.action in ("list", "space"):
        return workspace.scan(root=args.root, project=args.project, space=args.action == "space")
    if args.action == "create":
        title = check_folder_name(args.title)
        parent = workspace.guard(args.parent) if args.parent is not None else locations.game_library()
        created = create.create(args, parent / title)
        if args.preview:
            return created
        return _remember(_with_cover(created), direct=args.source is not None)
    if args.action == "remember":
        return _remember(_row(Project.load(str(workspace.guard(args.path)))))
    folder = workspace.guard(args.path)
    history.record(folder, remove=True)
    return {"path": str(folder), "removedFromRecent": True}
