"""Reproducible out-of-source player build. Invoked by the CLI or directly."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from toolchain.build.toolchain import ROOT, cmake, cmake_plan, environment
from toolchain.build.locks import BuildBusy, build_lock
from toolchain.projects.project import Project, Problem, VERSION, read_object, scratch_dir, write_json
from toolchain.build import identity, textures
from toolchain.build.content import ordered_map, sha256
from toolchain.workspace import locations
from toolchain.build.font_atlas import bake


def own_build_dir(project, build: Path, platform: str, clean: bool, dev=False, release=False):
    locations.protect_generated(build)
    marker = build / ".ifscape-source.json"
    identity = {"project": str(project.path), "id":project.id, "platform":platform}
    if dev:
        identity["dev"] = True
    if release:
        identity["release"] = True
    if (build == ROOT or build in ROOT.parents or build == project.path or build in project.path.parents
            or build.is_relative_to(project.path / "assets") or build.is_relative_to(project.path / "scenes")
            or build.is_relative_to(project.path / "src") or (build / ".git").exists()):
        raise ValueError(f"Build directory overlaps source: {build}")
    if build.exists() and any(build.iterdir()):
        if not marker.is_file() or json.loads(marker.read_bytes()) != identity:
            raise ValueError(f"Unmarked or different project at {build}. Select an empty --build-dir.")
        if clean:
            # Only the caller-selected, resolved, matching generated directory may be removed.
            locations.check_tree(build)
            shutil.rmtree(build)
    build.mkdir(parents=True,exist_ok=True)
    if not marker.exists():
        write_json(marker,identity)


def write_changed(path: Path, data: str):
    encoded = data.encode("utf-8")
    if not path.exists() or path.read_bytes() != encoded:
        path.write_bytes(encoded)


def needs_reconfigure(build: Path):
    """Only called after checking project/platform ownership and taking the build lock."""
    cache = build / "CMakeCache.txt"
    if not cache.is_file():
        return False
    stamp = build / ".ifscape-version"
    if not stamp.is_file() or stamp.read_text(encoding="utf-8").strip() != VERSION:
        return True
    for line in cache.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("CMAKE_HOME_DIRECTORY:INTERNAL="):
            return Path(line.split("=", 1)[1]).resolve() != ROOT
    return True


def check_output(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Linked build output: {path}")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise ValueError(f"Hard-linked build output: {path}")
    return info


def replace_output(path, *chunks):
    """Publish a complete generated file, leaving the old bytes in place on failure."""
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.writelines(chunks)
        check_output(path)
        locations.retry_sharing(lambda: pending.replace(path), recheck=lambda: check_output(path))
    finally:
        pending.unlink(missing_ok=True)


def resources(root: Path, prefix: str, *, code=False):
    if not root.is_dir():
        return
    # Walk each component once. A link needs canonical-path verification;
    # ordinary children of an already checked parent do not.
    base = root.resolve()
    if not base.is_relative_to(root.parent.resolve()):
        raise ValueError(f"External resource root: {root}")
    stack = [(root, prefix)]
    while stack:
        folder, parent = stack.pop()
        with os.scandir(folder) as entries:
            for item in entries:
                if (item.name.startswith(".") and not code) or item.name in (".git", "__pycache__"):
                    continue
                if item.name.lower().endswith((".iffeedback", ".iffeedback.json")) or (
                        prefix in ("assets", "scenes") and item.name.lower() in ("feedback", "userdata") and item.is_dir()):
                    raise ValueError(f"Move personal playtest feedback outside project resources: {item.path}")
                name = parent + "/" + item.name
                info = item.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    if item.is_dir() or not Path(item.path).resolve().is_relative_to(base):
                        raise ValueError(f"Linked directory or external resource link: {item.path}")
                if item.is_dir():
                    stack.append((item.path, name))
                elif item.is_file():
                    yield name, Path(item.path)


def _move_candidates(data, mapping, sizes, obsolete, retired):
    """Use size and extension only to suggest a rename. sync() still hashes both files."""
    buckets = {}
    for name in sorted(obsolete, reverse=True):
        if name.startswith("assets/"):
            key = (Path(name).suffix.lower(), obsolete[name])
            buckets.setdefault(key, []).append(name)
    if not buckets:
        return {}
    # File/directory conversions and case-only changes keep the usual prune
    # order. Do not create a parent that might still be retired below.
    blocked = set(retired) | {data / name for name in obsolete}
    moved, groups = {}, {}
    for name, source in mapping.items():
        if name in sizes or not name.startswith("assets/"):
            continue
        key = (source.suffix.lower(), source.stat().st_size)
        choices = buckets.get(key)
        if not choices:
            continue
        target = data / name
        if target in blocked or any(parent in blocked for parent in target.parents):
            continue
        original = choices.pop()
        groups.setdefault(((data / original).parent, target.parent), []).append((original, name))
    # Moving one complete leaf folder avoids hundreds of contending writes
    # to the same directory index. Never carry along an unclaimed child.
    for (old, target), pairs in groups.items():
        if old.resolve() != old or target.resolve() != target:
            raise ValueError(f"Unexpected directory while moving staged assets: {old} -> {target}")
        if (
            len(pairs) > 1
            and old in retired
            and not check_output(target)
            and all(Path(a).name == Path(b).name for a, b in pairs)
            and {p.name for p in old.iterdir()} == {Path(a).name for a, _ in pairs}
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            old.rename(target)
            retired.remove(old)
        else:
            target.mkdir(parents=True, exist_ok=True)
            for original, name in pairs:
                src, dest = data / original, data / name
                info = check_output(src)
                if not info or not stat.S_ISREG(info.st_mode) or check_output(dest):
                    raise ValueError(f"Unexpected staged asset: {src} -> {dest}")
                src.rename(dest)
        for original, name in pairs:
            moved[name] = sizes[name] = obsolete.pop(original)
    return moved


def prune(data: Path, files: set[str], mapping):
    # WindowsPath equality folds case, but Emscripten preserves the spelling
    # of each directory entry. Remove stale names *before* copying new ones.
    directories = set()
    for name in files:
        parent = name.rpartition("/")[0]
        while parent and parent not in directories:
            directories.add(parent)
            parent = parent.rpartition("/")[0]
    retired, obsolete, sizes = [], {}, {}

    def visit(folder: Path, prefix: str):
        for path in folder.iterdir():
            info = check_output(path)
            name = prefix + path.name
            if info is None:
                continue
            if stat.S_ISDIR(info.st_mode):
                visit(path, name + "/")
                if name not in directories:
                    retired.append(path)
            elif name not in files:
                obsolete[name] = info.st_size
            else:
                sizes[name] = info.st_size

    if data.is_dir():
        visit(data, "")
    removed = list(obsolete)
    moved = _move_candidates(data, mapping, sizes, obsolete, retired) if obsolete else {}
    for name in obsolete:
        (data / name).unlink()
    for path in retired:
        path.rmdir()
    return removed, sizes, moved


def web_data(data: Path, binary: Path, entries: list, work: dict, existing=None):
    """Content-indexed read-only archive. No binding to the Wasm link command."""
    target = binary / "game.data"
    stamp = binary.parent / "data.sha256"
    check_output(target)
    check_output(stamp)
    ordered = sorted(entries)
    header = json.dumps(ordered, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(header) > 64 * 1024 * 1024:
        raise ValueError("The Web bundle index exceeds 64 MiB. Split the asset library.")
    index = hashlib.sha256(header).hexdigest()
    if stamp.is_file() and target.is_file():
        saved = stamp.read_bytes().splitlines()
        if len(saved) == 2 and saved[0] == index.encode():
            actual = existing if existing is not None else sha256(target)
            if saved[1] == actual.encode():
                return actual
    with tempfile.NamedTemporaryFile(dir=binary.parent, delete=False) as stream:
        pending = Path(stream.name)
    try:
        with pending.open("wb") as stream:
            prefix = b"IFSRES1\n" + struct.pack("<I", len(header)) + header
            stream.write(prefix)
            archive = hashlib.sha256(prefix)
            buffer = memoryview(bytearray(256 * 1024))
            for name, size, expected in ordered:
                digest = hashlib.sha256()
                remaining = size
                with open(data / name, "rb", buffering=0) as source:
                    while count := source.readinto(buffer):
                        part = buffer[:count]
                        remaining -= count
                        stream.write(part)
                        digest.update(part)
                        archive.update(part)
                if remaining or digest.hexdigest() != expected:
                    raise ValueError(f"Staged resource changed while packing: {name}. Build again.")
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    actual = archive.hexdigest()
    write_changed(stamp, index + "\n" + actual + "\n")
    work["dataPacked"] = True
    return actual


def web_shell(project, release):
    """The shipped player receives only the static bundle and DOM input."""
    root = ROOT / "engine/web"
    html_source = (root / "index.html").read_text(encoding="utf-8")
    html_source = html_source.replace("@BUNDLE@", (root / "bundle.js").read_text(encoding="utf-8").rstrip())
    entry = "player.js" if release else "host.js"
    html_source = html_source.replace("@LAUNCH@", (root / entry).read_text(encoding="utf-8").rstrip())
    html_source = html_source.replace("@SCRIPT_TYPE@", ' type="module"' if release else "")
    html_source = html_source.replace("@ON_ERROR@", "" if release else " window.ifscapeError=String(message);")
    loader = """  <script src="game.js" onerror="fail('请在 HTTP 服务器中打开完整的 Web 发布目录。')"></script>"""
    html_source = html_source.replace("@LOADER@", "" if release else loader)
    for key in ("width", "height"):
        name = key.upper()
        size = str(int(project.game[key]))
        html_source = html_source.replace(f"@TEST_{name}@", "" if release else f"testing?{size}:")
        html_source = html_source.replace(f"@{name}@", size)
    return html_source.replace("@TITLE@", html.escape(project.game["title"]))


def stage(
    project, build: Path, platform: str, *, dev=False, release=False, receipt=None, sequence: Path | None = None, jobs=2
):
    binary = build / "bin"
    check_output(binary)
    binary.mkdir(exist_ok=True)
    data = (binary if platform=="windows" else build / "staging") / "data"
    check_output(data.parent)
    check_output(data)
    if not data.resolve().is_relative_to(build):
        raise ValueError("Invalid data directory")
    locations.protect_generated(*(project.path / name for name in ("assets", "scenes", "src")))
    mapping = {"game.json":project.path/"game.json"}
    for root, prefix in [(project.path/"assets","assets"),(project.path/"scenes","scenes"),
                         (ROOT/"engine/shaders","engine/shaders")]:
        paths = resources(root, prefix)
        if sequence is not None and prefix == "assets":
            # Only Studio's isolated candidate can supply one unpublished asset.
            # Use the usual sort, hash ledger, glyph cache and Web packer for the preview.
            folder = {".sequence": "sequences", ".input": "inputs", ".instances": "instances"}.get(sequence.parent.name)
            if not dev or platform not in ("windows", "web") or release:
                raise ValueError("A Studio candidate requires a development player")
            if sequence.is_relative_to(build / ".material"):
                from toolchain.assets.relocate_paths import asset

                relative = sequence.relative_to(build / ".material")
                name = asset("assets/" + relative.as_posix())
                if (
                    not name.endswith(".material.json")
                    or sequence.resolve() != build.resolve() / ".material" / relative
                ):
                    raise ValueError("Invalid Studio material candidate")
                path = build
                for part in (".material", *relative.parts):
                    path = path / part
                    if locations.linked(path):
                        raise ValueError("Studio material candidates cannot use linked paths")
            elif (
                not sequence.name.endswith(".instances" if folder == "instances" else ".json")
                or sequence.name.startswith(".")
                or ":" in sequence.name
                or "\\" in sequence.name
                or not folder
                or sequence.resolve().parent != build.resolve() / sequence.parent.name
                or locations.linked(sequence)
            ):
                raise ValueError("Invalid Studio track candidate")
            else:
                name = f"assets/{folder}/" + sequence.name
            paths = dict(paths)
            if folder == "instances" and name in paths:
                raise ValueError("Studio placement streams are immutable")
            if any(k != name and k.casefold() == name.casefold() for k in paths):
                raise ValueError("Studio track path differs in case")
            paths[name] = sequence
            paths = paths.items()
        mapping.update(sorted(paths))
    generated = {"engine/font.png", "engine/font.json"}
    if dev:
        generated.update({"engine/playtest.json", "engine/playtest/font.png", "engine/playtest/font.json"})
    mode = textures.setting(project.game)
    selection = None
    if platform == "windows" and not dev and mode == "bc7":
        # A model may contain several embedded images. Resolve their hashes
        # before pruning, then check the plan against the bytes actually staged.
        started = time.perf_counter()
        sources = {k: path for k, path in mapping.items() if not k.lower().endswith(".lua")}
        selection, original = textures.plan_files(project, sources)
        plan_ms = round((time.perf_counter() - started) * 1000, 2)
    mounted = mapping.keys() | generated
    if selection:
        mounted.update(selection.files())
    removed, sizes, moved = prune(data, mounted, mapping)
    changed, entries = [], []
    work = {"files": len(mounted), "removed": len(removed), "deleted": removed[:20], "dataPacked": False}

    def sync(entry):
        rel, source = entry
        dest = data / rel
        # prune() verified every existing parent and file. Check content even when
        # a replacement preserved size, timestamp and Windows' case-insensitive key.
        digest = sha256(source)
        if rel in sizes and sha256(dest) == digest:
            return [rel, sizes[rel], digest], False
        if rel not in sizes:
            dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        if sha256(dest) != digest:
            raise ValueError(f"Source changed during staging: {rel}. Build again.")
        return [rel, dest.stat().st_size, digest], True

    # Verify the old bundle concurrently with the input files. It never
    # participates in the parallel writes, which are confined to staging/.
    target = binary / "game.data"
    prior = None
    if platform == "web" and check_output(target) and not removed and len(sizes) == work["files"]:
        with ThreadPoolExecutor(max_workers=1) as bundle:
            pending = bundle.submit(sha256, target)
            scanned = ordered_map(sync, list(mapping.items()))
            prior = pending.result()
    else:
        scanned = ordered_map(sync, list(mapping.items()))
    for entry, copied in scanned:
        entries.append(entry)
        if copied:
            changed.append(entry[0])
            moved.pop(entry[0], None)
    work.update(moved=len(moved), movedBytes=sum(moved.values()))
    if platform == "windows" and not dev and textures.setting(read_object(data / "game.json")) != mode:
        raise Problem("source_changed", "game.json /player/windowsTextures changed while building. Build again.")
    if selection:
        for name, _, digest in entries:
            if name in original and digest != original[name]:
                raise Problem(
                    "source_changed", f"Resource changed during BC7 planning: {name}. Build again.", file=name
                )
    cache = build / ".ifscape-glyphs"
    check_output(cache)
    if dev or receipt is not None:
        source_hashes = {k: h for k, _, h in entries}
        inputs = {}
        versions = identity.identify(project, source_hashes, inputs=inputs)
        if dev:
            write_changed(data / "engine/playtest.json", identity.encode(versions).decode("utf-8"))
    if selection:
        work["textures"], derived, discarded = textures.generate(project, data, selection, jobs)
        work["textures"]["planMs"] = plan_ms
        entries.extend(derived)
        removed.extend(discarded)
        work.update(removed=len(removed), deleted=removed[:20], files=len(entries) + len(generated))
    # Adding controls must not move game glyphs inside the texture. Even tiny
    # UV changes can change text coverage in a saved, otherwise identical PNG.
    bake(project.path, data/"engine", cache, mapping, work)
    if dev:
        sources = ROOT / "engine/src/playtest"
        controls_cache = build / ".ifscape-panel-glyphs"
        check_output(controls_cache)
        controls = {"playtest/" + f.name: f for f in sources.glob("*.cpp")}
        work["panel"] = {}
        bake(sources, data/"engine/playtest", controls_cache, controls, work["panel"])
    work.update(copied=len(changed), updated=changed[:20])
    for name in generated:
        target = data / name
        entries.append([name, target.stat().st_size, sha256(target)])
    if receipt is not None:
        receipt.update(versions=versions, files=entries, inputs=inputs)
    if platform=="web":
        check_output(binary/"index.html")
        write_changed(binary/"index.html", web_shell(project, release))
        archive = web_data(data, binary, entries, work, prior)
        if receipt is not None:
            receipt["bundle"] = archive
    return work


def ninja_outputs(directory: Path):
    log = directory / ".ninja_log"
    if not log.is_file():
        return {}
    result = {}
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        fields = line.split("\t")
        if len(fields) == 5:
            result[fields[3].replace("\\", "/")] = (fields[2], fields[4])
    return result


def compile_targets(directory, platform, definitions, jobs, prepared, fresh, log, checkpoint=None):
    before = ninja_outputs(directory)
    start = time.perf_counter()
    try:
        configured = cmake(
            directory, platform, definitions, jobs, fresh=fresh, prepared=prepared, incremental=True, log=log
        )
    except subprocess.CalledProcessError as error:
        if checkpoint and platform == "windows":
            from toolchain.build.retry import remember

            dxc = prepared[0].get("IFSCAPE_DXC") if prepared else None
            error.compiler_retry = remember(error, directory, *checkpoint, dxc=dxc)
        raise
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    changed = [name for name, key in ninja_outputs(directory).items() if before.get(name) != key]
    objects = sorted(k for k in changed if k.endswith((".obj", ".o", ".res")))
    return {"ms": elapsed, "configured": configured or "build.ninja" in changed,
            "compiled": len(objects), "objects": objects[:20],
            "libraries": sorted(Path(p).name for p in changed if p.endswith((".lib", ".a"))),
            "links": sorted(Path(p).name for p in changed if p.endswith((".exe", "game.js")))}


def _engine_options(dev, release, key):
    return [
        "-DIFSCAPE_EXPORT_ENGINE=ON",
        "-DIFSCAPE_PROJECT=",
        "-DIFSCAPE_TESTS=OFF",
        "-DIFSCAPE_RECOVERY=" + key,
        "-DIFSCAPE_RELEASE=" + ("ON" if release else "OFF"),
        "-DIFSCAPE_DEV=" + ("ON" if dev else "OFF"),
    ]


def _matches_active_engine(directory, platform, prepared, dev, release, engine_inputs):
    """Only used while another project holds this engine for reading."""
    try:
        for name in (
            ".ifscape-engine",
            ".ifscape-version",
            "CMakeCache.txt",
            "IfscapeTargets.cmake",
            "build.ninja",
            ".ifscape-inputs.json",
            ".ifscape-config",
        ):
            if not check_output(directory / name):
                return False
        if check_output(directory / ".ifscape-compiling") or needs_reconfigure(directory):
            return False
        ledger = read_object(directory / ".ifscape-inputs.json")
        if ledger["sources"] != engine_inputs:
            return False
        options = _engine_options(dev, release, ledger["key"])
        _, _, signature = cmake_plan(directory, platform, options, prepared)
        return (directory / ".ifscape-config").read_text(encoding="ascii") == signature
    except (OSError, TypeError, KeyError, ValueError, Problem):
        return False


def _verify_engine(engine_inputs):
    if identity.engine_inputs(ROOT) != engine_inputs:
        raise Problem("stale_build", "等待或编译期间引擎源码已变化。请保存修改后重试。")


def engine_build(directory, platform, jobs, prepared, log, dev, release, engine_inputs):
    marker = directory / ".ifscape-engine"
    if directory.is_dir() and any(directory.iterdir()) and not marker.is_file():
        raise ValueError(f"Unmanaged engine cache: {directory}")
    directory.mkdir(parents=True, exist_ok=True)
    write_changed(marker, platform + "\n")
    key = identity.begin_compile(None, directory, engine_inputs)
    refresh = needs_reconfigure(directory) or ((directory / "CMakeCache.txt").exists()
                                                and not (directory / "IfscapeTargets.cmake").exists())
    result = compile_targets(
        directory,
        platform,
        _engine_options(dev, release, key),
        jobs,
        prepared,
        refresh,
        log,
        (None, engine_inputs, key),
    )
    if result["compiled"] or result["configured"] or result["libraries"]:
        _verify_engine(engine_inputs)
    write_changed(directory / ".ifscape-version", VERSION + "\n")
    identity.record_inputs(directory, engine_inputs, key, bool(result["compiled"]))
    return result


@contextmanager
def _shared_engine(directory, platform, jobs, prepared, log, dev, release, inputs):
    """Serialize Ninja writers. Pin a successful cache until all of its games have finished linking."""
    locations.protect_generated(directory)
    engine_inputs = {k: v for k, v in inputs.items() if not k.startswith("project/")}
    readers = directory / ".ifscape-linkers"
    with ExitStack() as lifetime:
        # The outer lock serializes admission, including the handoff from writer to
        # reader. A waiting writer bars new readers but never delays existing links.
        with build_lock(directory, wait=True) as waited:
            check_output(directory.parent)
            check_output(directory)
            with ExitStack() as writer:
                reuse = False
                try:
                    writer.enter_context(build_lock(readers))
                except BuildBusy:
                    reuse = _matches_active_engine(directory, platform, prepared, dev, release, engine_inputs)
                    if not reuse:
                        waited += writer.enter_context(build_lock(readers, wait=True))
                if waited:
                    _verify_engine(engine_inputs)
                if reuse:
                    result = dict(ms=0, configured=False, compiled=0, objects=[], libraries=[], links=[])
                else:
                    result = engine_build(directory, platform, jobs, prepared, log, dev, release, engine_inputs)
            lifetime.enter_context(build_lock(readers, shared=True))
        result.update(waitMs=waited, reused=reuse)
        yield result


def compile_player(project, build, platform, jobs, tests, clean, log, dev, release, receipt, work):
    # Explicit batch paths and --clean get a self-contained build. The ordinary
    # daily cache is shared only within one engine checkout and target platform.
    isolated = build / ".ifscape-isolated"
    if clean:
        write_changed(isolated, "clean\n")
    shared = build == project.build_dir(platform, None, dev, release) and not isolated.exists()
    engine = locations.location("build") / ".engine" / (platform + ("-dev" if dev else "-release" if release else "")) if shared else None
    start = time.perf_counter()
    if shared and platform == "windows":
        from toolchain.workspace.workspace import guard

        # Tool discovery belongs to this installation, independent of the
        # game and build profile. Never seed it from an old project cache.
        cache = guard(locations.location("cache") / "toolchains/vcvars-x64.json")
        locations.protect_generated(cache)
    else:
        cache = build / ".ifscape-vc.json"
    check_output(cache)
    try:
        prepared = environment(platform, cache=cache)
    except (OSError, ValueError, RuntimeError, Problem, subprocess.SubprocessError) as exc:
        if ROOT.name.casefold() != "engine" or not (ROOT.parent / "Ifscape.Cli.exe").is_file():
            raise
        from toolchain.build.lua_players import script_only

        if tests:
            reason = "build --tests 需要编译引擎单元测试。运行游戏回放请使用 test。"
        elif script_only(project, receipt["inputs"]):
            reason = "当前工作包未提供该平台的 Lua 播放器，请选择包含对应播放器的工作包或准备编译工具。"
        else:
            reason = "此工程需要 C++ 编译工具，无法直接使用 Lua 播放器。"
        raise Problem(
            "missing_build_tools",
            reason,
            reason=str(exc),
            remedy=f"运行 Ifscape.Cli.exe hub doctor --require {platform}-cpp 查看缺少的工具。",
        ) from exc
    work["environmentMs"] = round((time.perf_counter() - start) * 1000, 2)
    if platform == "windows":
        from toolchain.build import windows_resources

        work["playerResourceWritten"] = windows_resources.stage(project, build, receipt["versions"])
    cache_access = (
        _shared_engine(engine, platform, jobs, prepared, log, dev, release, receipt["inputs"])
        if shared
        else nullcontext()
    )
    with cache_access as engine_work:
        if shared:
            work["engine"] = engine_work
        key = identity.begin_compile(project, build, receipt["inputs"], platform)
        definitions = [
            "-DIFSCAPE_RECOVERY=" + key,
            "-DIFSCAPE_PROJECT=" + project.path.as_posix(),
            "-DIFSCAPE_PROBE_ONLY=OFF", "-DIFSCAPE_EXPORT_ENGINE=OFF",
            "-DIFSCAPE_DEV=" + ("ON" if dev else "OFF"),
            "-DIFSCAPE_RELEASE=" + ("ON" if release else "OFF"),
            "-DIFSCAPE_ENGINE_CACHE=" + (engine.as_posix() if engine else ""),
            "-DIFSCAPE_TESTS=" + ("ON" if tests else "OFF"),
        ]
        if platform == "windows":
            definitions.append("-DIFSCAPE_STAGED_RESOURCE=ON")
        work["targets"] = compile_targets(
            build,
            platform,
            definitions,
            jobs,
            prepared,
            needs_reconfigure(build),
            log,
            (project, receipt["inputs"], key),
        )
    rebuilt = bool(work["targets"]["links"] or work["targets"]["compiled"] or work.get("engine", {}).get("compiled"))
    return key, rebuilt


def build_player(project, build, platform, jobs, tests, clean, log, dev, release):
    from toolchain.build import lua_players

    pending = build / ".ifscape-incomplete"
    pending.write_text(f"pid={os.getpid()}\n", encoding="ascii")
    start = time.perf_counter()
    receipt = {}
    work = {
        "resources": stage(project, build, platform, dev=dev, release=release, receipt=receipt, jobs=jobs),
        "dev": dev,
        "release": release,
    }
    work["stageMs"] = round((time.perf_counter() - start) * 1000, 2)
    profile = "release" if release else "dev" if dev else "test"
    player = None if tests else lua_players.stage_player(project, build, platform, profile, receipt, work)
    if player:
        key, rebuilt = None, False
    else:
        key, rebuilt = compile_player(project, build, platform, jobs, tests, clean, log, dev, release, receipt, work)
    engine = work.get("engine", {})
    if (
        player or rebuilt or engine.get("waitMs") or engine.get("reused") or "textures" in work["resources"]
    ) and identity.identify(project) != receipt["versions"]:
        raise ValueError("Project or engine changed while building. Build again.")
    identity.record(project, build, platform, **receipt, key=key, rebuilt=rebuilt, profile=profile, lua_player=player)
    # A failing test must leave the player incomplete but the compiler's
    # inputs are known. Keep its ledger so a one-line fix stays incremental.
    if tests:
        subprocess.run([str(build / "core_tests.exe")], check=True, stdout=log, stderr=subprocess.STDOUT)
        if identity.identify(project) != receipt["versions"]:
            raise ValueError("Project or engine changed while testing. Build again.")
    if platform == "windows":
        # Local association is outside bin, never a build input or a ZIP member.
        write_changed(build / ".ifscape-engine.json", identity.encode({"home": str(locations.home())}).decode())
    write_json(build / ".ifscape-work.json", work)
    write_changed(build / ".ifscape-version", VERSION + "\n")
    pending.unlink()


def build_project(project, build, platform, *, jobs=None, tests=False, clean=False, quiet=False, dev=False, release=False):
    if release and (dev or tests):
        raise Problem("usage", "A release build cannot include development tools or tests.")
    # The Python CLI stays in one process. Only child tools write to this
    # private, automatically closed file, keeping --json to a single line.
    output = tempfile.TemporaryFile(dir=scratch_dir()) if quiet else nullcontext(sys.stderr)
    with output as log:
        try:
            with build_lock(build):
                own_build_dir(project, build, platform, clean, dev, release)
                build_player(project, build, platform, jobs or min(8, os.cpu_count() or 4),
                             tests and platform == "windows", clean, log, dev, release)
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, KeyError) as exc:
            detail = ""
            if quiet:
                log.seek(max(0, log.seek(0, os.SEEK_END) - 16000))
                detail = log.read().decode("utf-8", "replace")[-8000:]
            retry = {}
            if getattr(exc, "compiler_retry", False):
                retry = {
                    "compilerRetry": True,
                    "remedy": "请修复源码或着色器编译错误后直接重试。保留现有构建目录可复用已完成的编译结果。",
                }
            message, diagnostics = str(exc), {}
            if isinstance(exc, subprocess.CalledProcessError):
                from toolchain.build.diagnostics import summarize

                message, diagnostics = summarize(project, exc, log if quiet else None)
            raise Problem("build_failed", message, **diagnostics, log=detail, **retry) from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",required=True)
    parser.add_argument("--platform",choices=("windows","web"),default="windows")
    parser.add_argument("--build-dir")
    parser.add_argument("--jobs",type=int,default=min(8,os.cpu_count() or 4))
    parser.add_argument("--clean",action="store_true")
    parser.add_argument("--tests",action="store_true",help="Also compile and run native tests")
    args = parser.parse_args()
    project = Project.load(args.project)
    build = project.build_dir(args.platform,args.build_dir)
    build_project(project, build, args.platform, jobs=args.jobs, tests=args.tests, clean=args.clean)
    print(json.dumps({"ok":True,"id":project.id,"platform":args.platform,"bin":str(build/"bin")}))


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,Problem,subprocess.CalledProcessError,KeyError) as error:
        print(f"Ifscape build failed: {error}",file=sys.stderr)
        sys.exit(1)
