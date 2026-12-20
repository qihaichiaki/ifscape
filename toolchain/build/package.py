"""Local, repeatable distribution archives with an inventory of SHA-256 hashes."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import stat
import tempfile
import time
import zipfile
import zlib

from toolchain.build.content import ordered_map, sha256
from toolchain.projects.project import (
    PROJECT_NOTICES,
    ROOT,
    VERSION,
    Problem,
    Project,
    read_object,
    scratch_dir,
    write_json,
)


def is_link(path: Path) -> bool:
    return path.is_symlink() or bool(
        getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inventory(folder: Path) -> dict[str, dict]:
    paths = []
    if not folder.is_dir() or is_link(folder):
        raise Problem("not_directory", f"Expected a regular directory: {folder}")
    for source in sorted(folder.rglob("*")):
        if is_link(source):
            raise Problem("linked_asset", f"Refusing to package a link or junction: {source}")
        if source.is_file():
            paths.append(source)

    def describe(source):
        return source.relative_to(folder).as_posix(), {"bytes": source.stat().st_size, "sha256": sha256(source)}

    return dict(ordered_map(describe, paths))


def _can_replace(folder: Path, archive: Path, manifest: Path, owner: str, platform: str, profile=None) -> None:
    """Protect other projects and local edits without a destructive --force switch."""
    for path in (folder, archive, manifest):
        if path.is_symlink() or (path.exists() and is_link(path)):
            raise Problem("linked_output", f"Refusing to replace a link or junction: {path}")
    if not (folder.exists() or archive.exists() or manifest.exists()):
        return
    previous = read_object(manifest) if manifest.is_file() else {}
    if (previous.get("profile") != profile or previous.get("project") != owner
            or previous.get("platform") != platform
            or (archive.exists() and sha256(archive) != previous.get("sha256"))
            or (folder.exists() and inventory(folder) != previous.get("files"))):
        raise Problem("changed_package", f"Existing package in {folder.parent} is unmanaged or modified. Use --dest.")


_COMPRESSED_MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".ogg", ".opus", ".mp3", ".flac", ".mp4", ".webm"}


def _ms(start):
    return round((time.perf_counter() - start) * 1000, 2)


def _archive(source: Path, archive: Path, files: dict, direct: dict) -> dict:
    started = time.perf_counter()
    stored = 0
    stored_bytes = 0
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as release:
        for name, expected in files.items():
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.file_size = expected["bytes"]
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            path = direct[name][0] if name in direct else source / name
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                # Avoid spending a full Deflate pass on already compressed
                # textures and audio. Leave small icons and compressible data alone.
                if entry.file_size >= 32 * 1024 and path.suffix.lower() in _COMPRESSED_MEDIA:
                    sample = stream.read(8192)
                    if len(zlib.compress(sample, 3)) * 100 >= len(sample) * 98:
                        entry.compress_type = zipfile.ZIP_STORED
                        stored += 1
                        stored_bytes += entry.file_size
                    stream.seek(0)
                with release.open(entry, "w") as member:
                    while block := stream.read(256 * 1024):
                        digest.update(block)
                        member.write(block)
            if entry.file_size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
                raise Problem("stale_build", f"File changed while creating the archive: {name}")
    written = _ms(started)
    started = time.perf_counter()
    with zipfile.ZipFile(archive) as release:
        bad = release.testzip()
        if bad is not None:
            raise Problem("invalid_archive", f"CRC check failed for {bad}")
    return {"zipMs": written, "crcMs": _ms(started), "storedFiles": stored, "storedBytes": stored_bytes}


def _payload(project, platform, binary, profile):
    """Select only source-backed files. Never discover package contents by walking bin/."""
    from toolchain.build import identity
    directory = binary.parent
    marker = read_object(directory / ".ifscape-source.json")
    receipt = read_object(directory / ".ifscape-identity.json")
    if ((directory / ".ifscape-incomplete").exists() or marker.get("project") != str(project.path)
            or marker.get("platform") != platform or marker.get("id") != project.id
            or marker.get("dev", False) is not (profile == "dev")
            or marker.get("release", False) is not (profile == "release") or receipt.get("profile") != profile):
        raise Problem("wrong_build", "Package requires a complete matching build for this game and profile.")
    versions = identity.identify(project)
    if (receipt.get("versions") != versions
            or receipt.get("program") != identity.player_hashes(project, directory, platform)):
        raise Problem("stale_build", "Player or sources changed since the build. Rebuild before packaging.")
    files = dict(receipt["program"])
    if platform == "windows":
        data = {"data/" + name: sha for part in ("resources", "scripts") for name, sha in versions[part].items()}
        generated = {"data/engine/font.json", "data/engine/font.png"}
        if profile == "dev":
            generated.update({"data/engine/playtest.json", "data/engine/playtest/font.json",
                              "data/engine/playtest/font.png"})
        staged = receipt.get("files", {})
        if (set(staged) != data.keys() | generated or receipt.get("data") != identity.fingerprint(staged)
                or any(staged[name] != value for name, value in data.items())):
            raise Problem("stale_build", "Incomplete resource inventory. Rebuild before packaging.")
        files.update(staged)
    return files, identity.fingerprint(versions)


def package(
    project: Project, platform: str, binary: Path, dest: Path, *, dev=False, test_host=False, zip_only=False
) -> dict:
    started = time.perf_counter()
    if dev and test_host:
        raise Problem("usage", "Choose one player profile.")
    profile = "dev" if dev else "test" if test_host else "release"
    dest = dest.resolve()
    stem = f"{project.id}-dev-{platform}" if dev else f"{project.id}-{platform}"
    if project.path.is_relative_to(dest / stem):
        raise Problem("overlap", "Release output must not overlap project inputs.")
    licenses = ROOT / "licenses"
    if not inventory(licenses):
        raise Problem("no_licenses", f"No license notices found in {licenses}.")
    files, digest = _payload(project, platform, binary, profile)
    inputs_ms = _ms(started)

    def notices(tree):
        shutil.copytree(licenses, tree / "LICENSES")
        # Project READMEs often contain private build paths and developer notes.
        # PLAY.md and NOTICE.txt are explicit, player-facing additions.
        play = project.path / "PLAY.md"
        title = project.game["title"]
        boot = (f"完整解压后启动 {project.id}.exe，保留旁边的 data 目录。" if platform == "windows"
                else "请通过静态 HTTP 服务打开 index.html。首次点击或按键后启用声音。")
        label = {"dev": "共创体验版", "release": "正式游戏", "test": "仅供本地自动化测试"}[profile]
        text = f"# {title} · {label}\n\n{boot}\n"
        if play.is_file() and not is_link(play):
            text += "\n" + play.read_text(encoding="utf-8").strip() + "\n"
        if dev:
            text += "\n按 F8 留言，使用方法见 PLAYTEST.md。此版本的游戏存档只保留在本局内存。\n"
            location = (
                "在 userdata/feedback 中查找反馈。关联引擎时可用 paths get feedback 查询位置。"
                if platform == "windows"
                else "请检查浏览器的下载记录。"
            )
            (tree / "PLAYTEST.md").write_text(
                f"# {title} · 反馈与复验\n\n"
                "1. 在想调整的时刻按 F8，选中对象或画出标记，写下你的想法。\n"
                f"2. 点「保存反馈并继续」。{location}\n"
                "3. 将 .iffeedback.json 文件交给开发者。分享前请检查其中的画面、操作和游戏状态。\n"
                "4. 收到修改版后，按 F8 选择「打开反馈包」，对照原画面并继续试玩。\n",
                encoding="utf-8",
                newline="\n",
            )
        (tree / "README.md").write_text(text, encoding="utf-8", newline="\n")
        for name in PROJECT_NOTICES:
            source = project.path / name
            if source.is_file() and not is_link(source):
                shutil.copyfile(source, tree / name)

    result = publish(
        project.id,
        platform,
        binary,
        dest,
        stem,
        notices,
        payload=files,
        profile=profile,
        identity=digest,
        zip_only=zip_only,
    )
    result["work"].update(inputsMs=inputs_ms, packageMs=_ms(started))
    return result


def _payload_files(binary, payload):
    # Preflight the complete destination set before any workers can write.
    # A receipt with two spellings of the same Windows file must not race.
    names, seen = [], set()
    if payload is None:
        payload = {name: file["sha256"] for name, file in inventory(binary).items()}
    for name in payload:
        path = Path(name)
        if path.name.lower() in (".ifscape-engine.json", ".ifscape.local.json"):
            continue
        if (
            not path.name
            or path.anchor
            or path.as_posix() != name
            or "\\" in name
            or ":" in name
            or any(p.endswith((" ", ".")) for p in path.parts)
            or name.casefold() in seen
        ):
            raise Problem("bad_package", f"Invalid or duplicate package path: {name}")
        names.append(name)
        seen.add(name.casefold())

    def describe(name):
        source = binary / name
        if not source.resolve().is_relative_to(binary) or is_link(source):
            raise Problem("linked_asset", f"Unexpected package input: {name}")
        return name, (source, {"bytes": source.stat().st_size, "sha256": payload[name]})

    return dict(ordered_map(describe, names))


def _copy_payload(tree, inputs):
    for parent in {Path(name).parent for name in inputs}:
        (tree / parent).mkdir(parents=True, exist_ok=True)

    def copy(name):
        shutil.copyfile(inputs[name][0], tree / name)

    ordered_map(copy, list(inputs))


def _members(tree, inputs, zip_only):
    files = inventory(tree)
    if zip_only:
        # Only generated notices and launcher instructions exist under tree.
        # Read each player file once, directly into the ZIP, with its build digest.
        reserved = {name.casefold() for name in files}
        for name, (_, expected) in inputs.items():
            if name.casefold() in reserved:
                raise Problem("bad_package", f"Player file collides with package documentation: {name}")
            files[name] = expected
        return {name: files[name] for name in sorted(files, key=Path)}
    for name, (_, expected) in inputs.items():
        if files.get(name) != expected:
            raise Problem("stale_build", f"File changed since staging: {name}")
    return files


def publish(
    owner: str,
    platform: str,
    binary: Path,
    dest: Path,
    stem: str,
    prepare=None,
    *,
    payload=None,
    profile=None,
    identity=None,
    zip_only=False,
) -> dict:
    """Install a complete local distribution only if earlier output is unchanged."""
    started = time.perf_counter()
    dest, binary = dest.resolve(), binary.resolve()
    if not stem or Path(stem).name != stem or stem in {".", ".."}:
        raise Problem("bad_package", "Expected a single directory name.")
    folder, archive, manifest = (dest / (stem + ext) for ext in ("", ".zip", ".manifest.json"))
    if dest.is_relative_to(binary) or binary.is_relative_to(folder):
        raise Problem("overlap", "Release output must not overlap build inputs.")
    from toolchain.workspace.locations import protect_generated
    protect_generated(folder, archive, manifest)
    dest.mkdir(parents=True, exist_ok=True)
    if zip_only and folder.exists():
        raise Problem("changed_package", "A loose copy already exists. Choose a new --dest for --zip-only.")
    _can_replace(folder, archive, manifest, owner, platform, profile)
    inputs = _payload_files(binary, payload)
    work = {"prepareMs": _ms(started), "copyMs": 0.0}
    # Build in a private location first. Only replace artifacts with a matching inventory.
    with tempfile.TemporaryDirectory(prefix="ifscape-package-", dir=scratch_dir()) as temp:
        stage = Path(temp)
        tree = stage / stem
        tree.mkdir()
        if not zip_only:
            copy_start = time.perf_counter()
            _copy_payload(tree, inputs)
            work["copyMs"] = _ms(copy_start)
        inventory_start = time.perf_counter()
        if prepare:
            prepare(tree)
        files = _members(tree, inputs, zip_only)
        work.update(inventoryMs=_ms(inventory_start), sourceBytes=sum(item["bytes"] for item in files.values()))
        work.update(_archive(tree, stage / archive.name, files, inputs if zip_only else {}))
        install_start = time.perf_counter()
        info = {
            "project": owner, "platform": platform, "files": files,
            "sha256": sha256(stage / archive.name), "bytes": (stage / archive.name).stat().st_size,
        }
        if profile:
            info.update(profile=profile, version=VERSION, identity=identity)
        write_json(stage / manifest.name, info)
        backup = stage / "previous"
        backup.mkdir()
        installed = []
        try:
            for target in (archive, manifest) if zip_only else (folder, archive, manifest):
                if target.exists():
                    shutil.move(target, backup / target.name)
                shutil.move(stage / target.name, target)
                installed.append(target)
        except OSError:
            for target in reversed(installed):
                shutil.move(target, stage / target.name)
            for target in backup.iterdir():
                shutil.move(target, dest / target.name)
            raise
    work.update(installMs=_ms(install_start), packageMs=_ms(started))
    return {
        **info,
        "directory": None if zip_only else str(folder),
        "archive": str(archive),
        "manifest": str(manifest),
        "files": len(files),
        "zipOnly": zip_only,
        "work": work,
    }
