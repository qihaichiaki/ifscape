"""Verified, optional Windows/Web script players for an installed workbench."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import tempfile
import time

from toolchain.build import identity
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, ROOT, VERSION, parse_object, read_object, scratch_dir
from toolchain.workspace.locations import linked

INDEX = "Engine/.local/players/index.json"
ICON = "apps/hub/branding/ifscape.ico"
PROFILES = ("test", "dev", "release")
PROGRAMS = {"windows": ("player.exe",), "web": ("game.js", "game.wasm")}
FORMAT = "ifscape.lua-players/1"
REPAIR = "请运行 Ifscape.Cli.exe hub verify，在新目录完整解压同一版工作包。"


def _problem(message, **details):
    return Problem("invalid_lua_players", message, remedy=REPAIR, **details)


def _regular(path):
    if not path.is_file() or linked(path) or path.resolve() != path:
        raise _problem(f"缺少 Lua 播放器文件或遇到重定向。{path}", file=str(path))
    return path


def names(platform="all", profile=None):
    for target, programs in PROGRAMS.items():
        if platform != "all" and target != platform:
            continue
        for flavor in PROFILES:
            if not profile or flavor == profile:
                for name in programs:
                    yield f"{target}/{flavor}/{name}"


def describe(engine, engine_hash=None):
    return {
        "format": FORMAT,
        "version": VERSION,
        "engineSha256": engine_hash or identity.fingerprint(identity.engine_inputs(engine)),
        "iconSha256": sha256(_regular(engine / ICON)),
    }


def verify(index, engine, *, digest=None, engine_hash=None, platform="all", profile=None):
    """Never follow paths from a manifest. A build needs only its selected hosts."""
    data = _regular(index).read_bytes()
    actual = identity.digest(data)
    if digest is not None and actual != digest:
        raise _problem("工作包与 Lua 播放器清单不匹配。", file=str(index))
    doc = parse_object(data, str(index))
    files = doc.pop("files", None)
    coverage = doc.pop("platform", None)
    if doc != describe(engine, engine_hash):
        raise _problem("引擎源码或品牌图标与预编译 Lua 播放器不匹配。", file=str(index))
    if (
        coverage not in ("all", *PROGRAMS)
        or not isinstance(files, dict)
        or set(files) != set(names(coverage))
        or not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in files.values())
    ):
        raise _problem("Lua 播放器清单不完整。", file=str(index))
    for target, program in (("windows", "player.exe"), ("web", "game.wasm")):
        if coverage not in ("all", target):
            continue
        if len({files[f"{target}/{flavor}/{program}"] for flavor in PROFILES}) != len(PROFILES):
            raise _problem(f"{target} 的测试、共创与正式版 Lua 播放器必须分别构建。")
    selected = {}
    if coverage != "all" and platform not in ("all", coverage):
        return actual, selected
    for name in names(coverage if platform == "all" else platform, profile):
        source = _regular(index.parent / name)
        if not source.stat().st_size or sha256(source) != files[name]:
            raise _problem(f"Lua 播放器已损坏或被替换。{name}", file=str(source))
        selected[name] = files[name]
    return actual, selected


def installed():
    """A checkout always compiles. Only a receipt next to the installed CLI opts in."""
    home = ROOT.parent
    if ROOT.name.casefold() != "engine" or not (home / "Ifscape.Cli.exe").is_file():
        return None
    package = read_object(_regular(home / "package.json"))
    hashes = package.get("sha256")
    if not isinstance(hashes, dict):
        raise _problem("工作包安装清单不完整。")
    if (
        INDEX not in hashes
        and package.get("sdkMode") != "lua"
        and not package.get("luaPlayers")
        and not (home / INDEX).exists()
    ):
        return None
    if (
        package.get("version") != VERSION
        or not isinstance(hashes.get(INDEX), str)
        or not re.fullmatch("[0-9a-f]{64}", hashes[INDEX])
    ):
        raise _problem("工作包未登记当前版本的 Lua 播放器。")
    return hashes[INDEX]


def script_only(project, inputs):
    # Match engine/Player.cmake. A hybrid game can have both a script and
    # C++ translation units. Compiling it as a script would discard game code.
    return isinstance(project.game.get("script"), str) and not any(
        name.startswith("project/src/") and name.casefold().endswith(".cpp") for name in inputs
    )


def _select(project, inputs, versions, platform, profile):
    if not script_only(project, inputs):
        return None
    digest = installed()
    if not digest:
        return None
    index = ROOT.parent / INDEX
    _, programs = verify(
        index, ROOT, digest=digest, engine_hash=versions["engineSha256"], platform=platform, profile=profile
    )
    if not programs:
        return None
    descriptor = project.path / "game.json"
    raw = descriptor.read_bytes()
    if identity.digest(raw) != versions["resources"]["game.json"] or parse_object(raw, str(descriptor)) != project.game:
        raise Problem("stale_build", "构建期间 game.json 发生变化，请重试。")
    entry = project.game["script"]
    if not entry.startswith("assets/") or entry not in versions["scripts"]:
        raise Problem("missing_script", f"请核对 game.json 的 script 入口及文件名大小写。{entry}", script=entry)
    source = index.parent / platform / profile
    return digest, {
        (project.id + ".exe" if platform == "windows" else name): (
            source / name,
            programs[f"{platform}/{profile}/{name}"],
        )
        for name in PROGRAMS[platform]
    }


def _windows_key(project, versions, index, profile, program):
    from toolchain.build import windows_resources

    return identity.fingerprint(
        [
            index,
            profile,
            project.id,
            project.game["title"],
            versions["resources"].get("assets/icon.ico"),
            sha256(Path(windows_resources.__file__)),
            program,
        ]
    )


def _reusable(directory, key, name, digest):
    """Keep the running EXE intact on ordinary Lua, scene or material edits."""
    from toolchain.build.build import check_output

    receipt = directory / ".ifscape-identity.json"
    if not check_output(receipt):
        return False
    try:
        previous = read_object(receipt)
        host = previous["luaPlayer"]
        return host["windowsKey"] == key and host["program"][name] == previous["program"][name] == digest
    except (Problem, KeyError, TypeError):
        return False


def _prepare(pending, source, expected, platform, project, versions, data):
    """Always start from the verified player, including on a separate export machine."""
    shutil.copyfile(source, pending)
    if sha256(pending) != expected:
        raise _problem(f"复制期间 Lua 播放器发生变化。{source}")
    if platform == "windows":
        from toolchain.build.windows_resources import personalize

        custom = "assets/icon.ico"
        icon = data / custom if custom in versions["resources"] else None
        if icon and (icon.resolve() != icon or sha256(icon) != versions["resources"][custom]):
            raise Problem("stale_build", "游戏图标已更改，请去掉 --no-build 重新构建。")
        personalize(pending, project, icon, ROOT / ICON)
    return sha256(pending)


def stage_player(project, directory, platform, profile, receipt, work):
    """Assemble code only. stage() owns every per-game asset and Web shell."""
    from toolchain.build.build import check_output

    start = time.perf_counter()
    selected = _select(project, receipt["inputs"], receipt["versions"], platform, profile)
    if not selected:
        return None
    digest, programs = selected
    copied = []
    assembled = {}
    host = {"indexSha256": digest, "program": assembled}
    for name, (source, expected) in programs.items():
        dest = directory / "bin" / name
        previous = sha256(dest) if check_output(dest) else None
        if platform == "windows" and previous:
            key = _windows_key(project, receipt["versions"], digest, profile, previous)
            if _reusable(directory, key, name, previous):
                host["windowsKey"] = key
                assembled[name] = previous
                continue
        if platform == "web" and previous == expected:
            assembled[name] = expected
            continue
        with tempfile.TemporaryDirectory(prefix=".lua-", dir=directory) as tmp:
            pending = Path(tmp) / name
            assembled[name] = _prepare(
                pending, source, expected, platform, project, receipt["versions"], directory / "bin/data"
            )
            if platform == "windows":
                host["windowsKey"] = _windows_key(project, receipt["versions"], digest, profile, assembled[name])
            if previous == assembled[name]:
                continue
            check_output(dest)
            try:
                pending.replace(dest)
            except PermissionError as exc:
                raise Problem("busy_player", f"请先关闭正在运行的游戏，再重新构建。{dest}") from exc
        copied.append(name)
    work.update(
        environmentMs=0,
        luaPlayer={"indexSha256": digest, "platform": platform, "profile": profile, "copied": copied},
        targets={
            "ms": round((time.perf_counter() - start) * 1000, 2),
            "configured": False,
            "compiled": 0,
            "objects": [],
            "libraries": [],
            "links": [],
        },
    )
    return host


def _compiled(directory, inputs, program):
    # A script-only game can have a legitimate C++ build, e.g. --tests.
    # An older Ninja tree left beside a later Lua build is not sufficient.
    path = directory / ".ifscape-inputs.json"
    if not path.is_file() or linked(path) or path.resolve() != path:
        return False
    try:
        ledger = read_object(path)
    except (Problem, OSError):
        return False
    return ledger.get("sources") == inputs and ledger.get("program") == identity.compiled_program(program)


def check_receipt(project, directory, platform, profile, record, inputs, versions, *, publishing=False):
    """Check player provenance even when packaging directly, outside the CLI."""
    if "luaPlayer" not in record and "script" not in project.game:
        return False
    selected = _select(project, inputs, versions, platform, profile)
    if "luaPlayer" not in record and not selected:
        return False
    stale = Problem(
        "stale_build",
        "Lua 播放器、构建模式或程序记录与工作包不匹配。请去掉 --no-build 重新构建。",
        directory=str(directory),
        platform=platform,
        profile=profile,
    )
    program = record.get("program")
    if record.get("profile") != profile or not isinstance(program, dict):
        raise stale
    if "luaPlayer" not in record and _compiled(directory, inputs, program):
        return True
    host = record.get("luaPlayer")
    if not selected or not isinstance(host, dict):
        raise stale
    digest, programs = selected
    if (
        host.get("indexSha256") != digest
        or host.get("program") != identity.compiled_program(program)
        or host["program"].keys() != programs.keys()
    ):
        raise stale
    if platform == "web":
        if any(program[name] != expected for name, (_, expected) in programs.items()):
            raise stale
    else:
        name = project.id + ".exe"
        if host.get("windowsKey") != _windows_key(project, versions, digest, profile, program[name]):
            raise stale
        if publishing:
            # A receipt describes the local EXE. Independently reproduce the
            # expected release/dev/test EXE before admitting it to an archive.
            with tempfile.TemporaryDirectory(prefix=".lua-", dir=scratch_dir()) as tmp:
                actual = _prepare(
                    Path(tmp) / name, *programs[name], platform, project, versions, directory / "bin/data"
                )
            if actual != program[name]:
                raise Problem(
                    "stale_build",
                    "导出程序与工作包原始播放器不符。请在新构建目录重建，或用 --clean 重建当前目录。",
                    directory=str(directory),
                )
    return True


def check_existing(project, directory, platform, profile):
    """--no-build may not play a stale project or a development host as a release."""
    if not installed():
        return
    record = read_object(directory / ".ifscape-identity.json")
    if "luaPlayer" not in record and "script" not in project.game:
        return
    inputs = {}
    versions = identity.identify(project, inputs=inputs)
    if not check_receipt(project, directory, platform, profile, record, inputs, versions):
        return
    identity.verify_build(project, directory, platform, versions, profile=profile)
    return True
