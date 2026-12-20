"""Local, repeatable distribution archives with an inventory of SHA-256 hashes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time
import zipfile
import zlib

from toolchain.build.content import ordered_map, sha256
from toolchain.build.documents import Documents, changed as documents_changed
from toolchain.projects.project import (
    ROOT,
    VERSION,
    Problem,
    Project,
    parse_object,
    read_object,
    write_json,
)


def is_link(path: Path) -> bool:
    return path.is_symlink() or bool(
        getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inventory(folder: Path, *, installed=False) -> dict[str, dict]:
    paths = []
    if not folder.is_dir() or is_link(folder):
        raise Problem("not_directory", f"Expected a regular directory: {folder}")

    def visit(parent):
        # Do not traverse a junction before checking its own directory entry.
        found = False
        with os.scandir(parent) as entries:
            for entry in entries:
                found = True
                source = Path(entry.path)
                # Win32 directory listings do not supply the hard-link count.
                info = source.lstat()
                if (
                    stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise Problem("linked_asset", f"Refusing to package a link or junction: {source}")
                if stat.S_ISDIR(info.st_mode):
                    visit(source)
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                    raise Problem("linked_asset", f"Unexpected package input: {source}")
                else:
                    paths.append(source)
        if installed and not found and parent != folder:
            raise Problem("changed_package", f"Unmanaged directory in the previous player: {parent}")

    visit(folder)

    def describe(source):
        return source.relative_to(folder).as_posix(), {"bytes": source.stat().st_size, "sha256": sha256(source)}

    return dict(ordered_map(describe, sorted(paths)))


_DIRECTORY = "ifscape.directory/1"


def _destination(path, directory_only):
    if not directory_only:
        return path.resolve()
    from toolchain.workspace.workspace import direct_policy

    return direct_policy().guard(path)


def _idle(folder, owner):
    """A mapped Windows image refuses a write-capable handle. No bytes are written."""
    program = folder / f"{owner}.exe"
    try:
        info = program.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or is_link(program):
            raise Problem("changed_package", "The previous player must be an ordinary file.", file=str(program))
        if os.name == "nt":
            with program.open("r+b", buffering=0):
                pass
    except FileNotFoundError as exc:
        raise Problem(
            "changed_package", "The previous player is missing. Choose a new --dest.", file=str(program)
        ) from exc
    except OSError as exc:
        raise Problem(
            "player_busy",
            "Close the player or choose a different --dest. The program is busy or read-only.",
            file=str(program),
        ) from exc


def _present(targets):
    existing = []
    for path in targets:
        if path.is_symlink() or (path.exists() and is_link(path)):
            raise Problem("linked_output", f"Refusing to replace a link or junction: {path}")
        if path.exists():
            existing.append(path)
    return existing


def _claim(targets, owner, platform, profile, directory_only=False):
    """Pin the previous publication before building a potentially large ZIP."""
    existing = _present(targets)
    if not existing:
        return existing, {}, None
    folder, archive, manifest = targets
    if manifest in existing and (not manifest.is_file() or manifest.lstat().st_nlink != 1):
        raise Problem("changed_package", "Expected an ordinary package manifest. Choose a different --dest.")
    raw = manifest.read_bytes() if manifest.is_file() else b""
    previous = parse_object(raw, str(manifest)) if raw else {}
    if (
        previous.get("profile") != profile
        or previous.get("project") != owner
        or previous.get("platform") != platform
        or (previous.get("format") == _DIRECTORY) != directory_only
        or (directory_only and existing != [folder, manifest])
        or (folder in existing and not folder.is_dir())
        or (archive in existing and not archive.is_file())
    ):
        raise Problem("changed_package", f"Existing package in {folder.parent} is unmanaged or modified. Use --dest.")
    if directory_only:
        _idle(folder, owner)
    return existing, previous, hashlib.sha256(raw).hexdigest()


def _place(source, target):
    """Never merge into an existing directory or replace a late file on Windows."""

    def vacant():
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)

    vacant()
    if os.name != "nt" and source.is_file():
        os.link(source, target)
        source.unlink()
    else:
        from toolchain.workspace.locations import retry_sharing

        def retry():
            from toolchain.workspace.workspace import guard

            guard(source)
            guard(target.parent)
            vacant()

        retry_sharing(lambda: source.rename(target), recheck=retry)


def _install(stage, targets, claim, info, zip_only, recheck):
    from toolchain.workspace.locations import protect_generated

    folder, archive, manifest = targets
    directory_only = info.get("format") == _DIRECTORY
    existing, previous, receipt = claim
    # The directory is both a cross-workbench claim and a recovery location.
    # It must outlive the temporary tree if another writer prevents rollback.
    backup = folder.with_name(f".{folder.name}.ifscape-install")
    protect_generated(backup)
    try:
        backup.mkdir()
    except FileExistsError as exc:
        raise Problem(
            "package_busy",
            "Another export or interrupted installation owns this destination. Wait for it or use a new --dest.",
            directory=str(backup),
        ) from exc
    moved, installed = [], []
    try:
        if existing != _present(targets):
            raise Problem("changed_package", f"Package targets changed during export. Use --dest: {folder.parent}")
        if directory_only and folder in existing:
            _idle(folder, info["project"])
        # Move the old set together before hashing it. An edit during ZIP creation
        # must survive, and a rename must never fall back to a cross-volume copy.
        for path in reversed(existing):
            try:
                _place(path, backup / path.name)
            except PermissionError as exc:
                if not directory_only:
                    raise
                raise Problem(
                    "player_busy",
                    "Close the player and other programs using this directory, or choose a different --dest.",
                    file=str(path),
                ) from exc
            moved.append(path)
        old = {path: backup / path.name for path in moved}
        if moved and (
            len(_present(old.values())) != len(moved)
            or sha256(old[manifest]) != receipt
            or (archive in old and sha256(old[archive]) != previous.get("sha256"))
            or (folder in old and inventory(old[folder], installed=True) != previous.get("files"))
        ):
            raise Problem("changed_package", f"Existing package changed. Use a new --dest: {folder.parent}")
        if directory_only and folder in old:
            _idle(old[folder], info["project"])
        if recheck:
            recheck()
        outputs = (folder, manifest) if directory_only else targets[1:] if zip_only else targets
        for target in outputs:
            _place(stage / target.name, target)
            installed.append(target)
    except BaseException as error:
        try:
            # Do not roll back over edits made to a partially installed copy.
            if (folder in installed and inventory(folder, installed=True) != info["files"]) or (
                archive in installed and sha256(archive) != info["sha256"]
            ):
                raise FileExistsError("Installed output was edited")
            for target in reversed(installed):
                _place(target, stage / target.name)
            for target in reversed(moved):
                _place(backup / target.name, target)
            backup.rmdir()
        except (OSError, Problem) as blocked:
            raise Problem(
                "package_recovery",
                f"An edit blocked rollback. Review previous files in {backup}.",
                directory=str(backup),
            ) from blocked
        if isinstance(error, FileExistsError):
            raise Problem("changed_package", f"Concurrent output in {folder.parent}. Use a new --dest.") from error
        raise
    # Only the just-verified old publication is disposable.
    try:
        for target in moved:
            path = backup / target.name
            if target == folder:
                shutil.rmtree(path)
            else:
                path.unlink()
        backup.rmdir()
    except OSError as exc:
        raise Problem(
            "package_cleanup",
            f"Installed {folder if directory_only else archive}. Previous files remain in {backup}.",
            directory=str(backup),
            archive=str(archive),
        ) from exc


_COMPRESSED_MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".dds", ".ogg", ".opus", ".mp3", ".flac", ".mp4", ".webm"}


def _ms(start):
    return round((time.perf_counter() - start) * 1000, 2)


_BLOCK = 256 * 1024
_IN_MEMORY = 8 * 1024 * 1024


def _blocks(stream, name, expected):
    digest = hashlib.sha256()
    size = 0
    while block := stream.read(_BLOCK):
        size += len(block)
        if size > expected["bytes"]:
            break
        digest.update(block)
        yield block
    if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
        raise Problem("stale_build", f"File changed while creating the archive: {name}")


def _deflate(name, path, expected):
    # Match ZipFile.open()'s stream, including input block boundaries.
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    data = io.BytesIO()
    crc = 0
    with path.open("rb") as stream:
        for block in _blocks(stream, name, expected):
            crc = zlib.crc32(block, crc)
            data.write(compressor.compress(block))
    data.write(compressor.flush())
    return data.getvalue(), crc


def _compressed_member(release, output, entry, data, crc):
    # ZipFile has no precompressed input mode. Let it place the bytes, then
    # update its central-directory record and regenerate the same-size local
    # header with ZipInfo. Only bounded, non-ZIP64 members take this path.
    size = entry.file_size
    release.writestr(entry, data, compress_type=zipfile.ZIP_STORED)
    info = release.getinfo(entry.filename)
    info.compress_type, info.file_size, info.CRC = zipfile.ZIP_DEFLATED, size, crc
    header = info.FileHeader()
    end = output.tell()
    if info.header_offset + len(header) + len(data) != end:
        raise Problem("invalid_archive", f"Unexpected local header for {entry.filename}")
    output.seek(info.header_offset)
    output.write(header)
    output.seek(end)


def _archive(source: Path, archive: Path, files: dict, direct: dict) -> dict:
    started = time.perf_counter()
    stored = 0
    stored_bytes = 0

    def path_for(name):
        return direct[name][0] if name in direct else source / name

    work = {
        name: item["bytes"]
        for name, item in files.items()
        if 64 * 1024 <= item["bytes"] <= _IN_MEMORY and path_for(name).suffix.lower() not in _COMPRESSED_MEDIA
    }
    if sum(work.values()) - max(work.values(), default=0) < 1024 * 1024:
        work.clear()
    # Two workers and a bounded queue. zipfile keeps ownership of ordering,
    # directory offsets and ZIP64, including streams larger than the RAM budget.
    with (
        archive.open("w+b") as output,
        zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as release,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        pending = pool.map(lambda name: _deflate(name, path_for(name), files[name]), work, buffersize=2)
        for name, expected in files.items():
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.file_size = expected["bytes"]
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            if name in work:
                _compressed_member(release, output, entry, *next(pending))
                continue
            path = path_for(name)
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
                    for block in _blocks(stream, name, expected):
                        member.write(block)
    written = _ms(started)
    started = time.perf_counter()
    with zipfile.ZipFile(archive) as release:
        bad = release.testzip()
        if bad is not None:
            raise Problem("invalid_archive", f"CRC check failed for {bad}")
    return {
        "zipMs": written,
        "crcMs": _ms(started),
        "storedFiles": stored,
        "storedBytes": stored_bytes,
        "parallelFiles": len(work),
        "parallelBytes": sum(work.values()),
    }


def _payload(project, platform, binary, profile):
    """Select only source-backed files. Never discover package contents by walking bin/."""
    from toolchain.build import identity, lua_players

    directory = binary.parent
    if binary.resolve() != binary.absolute():
        raise Problem("linked_asset", f"Unexpected build directory: {binary}")
    marker = read_object(directory / ".ifscape-source.json")
    receipt = read_object(directory / ".ifscape-identity.json")
    if ((directory / ".ifscape-incomplete").exists() or marker.get("project") != str(project.path)
            or marker.get("platform") != platform or marker.get("id") != project.id
            or marker.get("dev", False) is not (profile == "dev")
            or marker.get("release", False) is not (profile == "release") or receipt.get("profile") != profile):
        raise Problem("wrong_build", "Package requires a complete matching build for this game and profile.")
    inputs = {}
    versions = identity.identify(project, inputs=inputs)
    if (receipt.get("versions") != versions
            or receipt.get("program") != identity.player_hashes(project, directory, platform)):
        raise Problem("stale_build", "Player or sources changed since the build. Rebuild before packaging.")
    lua_players.check_receipt(project, directory, platform, profile, receipt, inputs, versions, publishing=True)
    files = dict(receipt["program"])
    if platform == "windows":
        files.update(identity.windows_files(project, versions, receipt, profile))
    return files, identity.fingerprint(versions), versions["resources"]


def package(
    project: Project,
    platform: str,
    binary: Path,
    dest: Path,
    *,
    dev=False,
    test_host=False,
    zip_only=False,
    directory_only=False,
    expected_documents=None,
    imports=None,
) -> dict:
    started = time.perf_counter()
    if dev and test_host:
        raise Problem("usage", "Choose one player profile.")
    if directory_only and (platform != "windows" or zip_only):
        raise Problem("usage", "--directory-only is for Windows and cannot be combined with --zip-only.")
    profile = "dev" if dev else "test" if test_host else "release"
    dest = _destination(dest, directory_only)
    stem = f"{project.id}-dev-{platform}" if dev else f"{project.id}-{platform}"
    if project.path.is_relative_to(dest / stem):
        raise Problem("overlap", "Release output must not overlap project inputs.")
    documents = Documents(project, ROOT / "licenses")
    if expected_documents and expected_documents != documents.revision:
        raise documents_changed()
    files, digest, resources = _payload(project, platform, binary, profile)
    review = None
    if imports:
        from toolchain.assets.import_audit import ImportAudit

        review = imports if isinstance(imports, ImportAudit) else ImportAudit(project, imports, resources=resources)
        if review.project.path != project.path:
            raise Problem("changed_imports", "Select the import sets from the project being packaged.")
        review.require(resources=resources)
    inputs_ms = _ms(started)

    def recheck():
        if review:
            review.verify()
        documents.verify()

    def notices(tree):
        documents.prepare(tree)
        title = project.game["title"]
        boot = (
            f"收到 ZIP 时先完整解压。启动 {project.id}.exe，保留旁边的 data 目录。"
            if platform == "windows"
            else "请通过静态 HTTP 服务打开 index.html。首次点击或按键后启用声音。"
        )
        label = {"dev": "共创体验版", "release": "正式游戏", "test": "仅供本地自动化测试"}[profile]
        text = f"# {title} · {label}\n\n{boot}\n"
        if documents.play:
            text += "\n" + documents.play + "\n"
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

    result = publish(
        project.id,
        platform,
        binary,
        dest,
        stem,
        notices,
        recheck=recheck,
        payload=files,
        profile=profile,
        identity=digest,
        import_proof=review.proof if review else None,
        zip_only=zip_only,
        directory_only=directory_only,
    )
    result["documents"] = documents.summary()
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
        try:
            info = source.lstat()
        except FileNotFoundError as exc:
            raise Problem("stale_build", f"Missing package input: {name}. Rebuild without --no-build.") from exc
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink > 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or source.resolve() != source
        ):
            raise Problem("linked_asset", f"Unexpected package input: {name}")
        return name, (source, {"bytes": info.st_size, "sha256": payload[name]})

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
    recheck=None,
    payload=None,
    profile=None,
    identity=None,
    zip_only=False,
    directory_only=False,
    import_proof=None,
) -> dict:
    """Install a complete local distribution only if earlier output is unchanged."""
    started = time.perf_counter()
    dest, binary = _destination(dest, directory_only), binary.resolve()
    if directory_only and (platform != "windows" or zip_only or not owner or Path(owner).name != owner or ":" in owner):
        raise Problem("usage", "Use directory-only output with one Windows player.")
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
    targets = (folder, archive, manifest)
    claim = _claim(targets, owner, platform, profile, directory_only)
    inputs = _payload_files(binary, payload)
    if directory_only and f"{owner}.exe" not in inputs:
        raise Problem("stale_build", f"Missing Windows player: {owner}.exe")
    work = {"prepareMs": _ms(started), "copyMs": 0.0}
    # Staging on the destination volume keeps all installation renames atomic.
    with tempfile.TemporaryDirectory(prefix=".ifscape-package-", dir=dest) as temp:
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
        if not directory_only:
            work.update(_archive(tree, stage / archive.name, files, inputs if zip_only else {}))
        install_start = time.perf_counter()
        info = {"project": owner, "platform": platform, "files": files}
        if directory_only:
            from toolchain.build.identity import fingerprint

            info.update(format=_DIRECTORY, directorySha256=fingerprint(files), directoryBytes=work["sourceBytes"])
        else:
            info.update(sha256=sha256(stage / archive.name), bytes=(stage / archive.name).stat().st_size)
        if profile:
            info.update(profile=profile, version=VERSION, identity=identity)
        if import_proof:
            info["imports"] = import_proof
        write_json(stage / manifest.name, info)
        _install(stage, targets, claim, info, zip_only, recheck)
    work.update(installMs=_ms(install_start), packageMs=_ms(started))
    return {
        **info,
        "directory": None if zip_only else str(folder),
        "archive": None if directory_only else str(archive),
        "manifest": str(manifest),
        "files": len(files),
        "zipOnly": zip_only,
        **({"directoryOnly": True} if directory_only else {}),
        "work": work,
    }
