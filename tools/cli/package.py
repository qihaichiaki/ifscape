"""Local, repeatable distribution archives with an inventory of SHA-256 hashes."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

from .project import ROOT, Problem, Project, read_object, scratch_dir, write_json


def sha256(file: Path) -> str:
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def is_link(path: Path) -> bool:
    return path.is_symlink() or bool(
        getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inventory(folder: Path) -> dict[str, dict]:
    result = {}
    if not folder.is_dir() or is_link(folder):
        raise Problem("not_directory", f"Expected a regular directory: {folder}")
    for source in sorted(folder.rglob("*")):
        if is_link(source):
            raise Problem("linked_asset", f"Refusing to package a link or junction: {source}")
        if source.is_file():
            result[source.relative_to(folder).as_posix()] = {"bytes": source.stat().st_size, "sha256": sha256(source)}
    return result


def _can_replace(folder: Path, archive: Path, manifest: Path, owner: str, platform: str) -> None:
    """Protect other projects and local edits without a destructive --force switch."""
    for path in (folder, archive, manifest):
        if path.is_symlink() or (path.exists() and is_link(path)):
            raise Problem("linked_output", f"Refusing to replace a link or junction: {path}")
    if not (folder.exists() or archive.exists() or manifest.exists()):
        return
    previous = read_object(manifest) if manifest.is_file() else {}
    if (previous.get("project") != owner or previous.get("platform") != platform
            or (archive.exists() and sha256(archive) != previous.get("sha256"))
            or (folder.exists() and inventory(folder) != previous.get("files"))):
        raise Problem("changed_package", f"Existing package in {folder.parent} is unmanaged or modified. Use --dest.")


def _archive(source: Path, archive: Path, files: dict) -> None:
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as release:
        for name in files:
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            with (source / name).open("rb") as stream, release.open(entry, "w") as member:
                shutil.copyfileobj(stream, member)
    with zipfile.ZipFile(archive) as release:
        bad = release.testzip()
        if bad is not None:
            raise Problem("invalid_archive", f"CRC check failed for {bad}")


def package(project: Project, platform: str, binary: Path, dest: Path, *, dev=False) -> dict:
    dest = dest.resolve()
    stem = f"{project.id}-dev-{platform}" if dev else f"{project.id}-{platform}"
    if project.path.is_relative_to(dest / stem):
        raise Problem("overlap", "Release output must not overlap project inputs.")
    licenses = ROOT / "LICENSES"
    if not inventory(licenses):
        raise Problem("no_licenses", f"No license notices found in {licenses}.")

    def notices(tree):
        shutil.copytree(licenses, tree / "LICENSES", dirs_exist_ok=True)
        readme = project.path / "README.md"
        if readme.is_file() and not is_link(readme):
            shutil.copyfile(readme, tree / "README.md")
        if dev:
            shutil.copyfile(ROOT / "tools/showcase/PLAYTEST.md", tree / "PLAYTEST.md")

    return publish(project.id, platform, binary, dest, stem, notices)


def publish(owner: str, platform: str, binary: Path, dest: Path, stem: str, prepare=None) -> dict:
    """Install a complete local distribution only if earlier output is unchanged."""
    dest, binary = dest.resolve(), binary.resolve()
    if not stem or Path(stem).name != stem or stem in {".", ".."}:
        raise Problem("bad_package", "Expected a single directory name.")
    folder, archive, manifest = (dest / (stem + ext) for ext in ("", ".zip", ".manifest.json"))
    if dest.is_relative_to(binary) or binary.is_relative_to(folder):
        raise Problem("overlap", "Release output must not overlap build inputs.")
    from .locations import protect_generated
    protect_generated(folder, archive, manifest)
    dest.mkdir(parents=True, exist_ok=True)
    _can_replace(folder, archive, manifest, owner, platform)
    # Build in a private location first. Only replace artifacts with a matching inventory.
    with tempfile.TemporaryDirectory(prefix="ifscape-package-", dir=scratch_dir()) as temp:
        stage = Path(temp)
        tree = stage / stem
        for name in inventory(binary):
            if Path(name).name.lower() in (".ifscape-engine.json", ".ifscape.local.json"):
                continue
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(binary / name, target)
        if prepare:
            prepare(tree)
        files = inventory(tree)
        _archive(tree, stage / archive.name, files)
        info = {
            "project": owner, "platform": platform, "files": files,
            "sha256": sha256(stage / archive.name), "bytes": (stage / archive.name).stat().st_size,
        }
        write_json(stage / manifest.name, info)
        backup = stage / "previous"
        backup.mkdir()
        installed = []
        try:
            for target in (folder, archive, manifest):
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
    return {
        **info, "directory": str(folder), "archive": str(archive), "manifest": str(manifest), "files": len(files),
    }
