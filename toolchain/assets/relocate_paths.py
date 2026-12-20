"""A content snapshot and strict project boundaries for an asset relocation."""

from __future__ import annotations

from pathlib import Path
import re
import stat

from toolchain.build.content import sha256
from toolchain.projects.project import Problem, check_folder_name, read_object
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy


def portable(name):
    if not isinstance(name, str) or not name:
        raise Problem("bad_path", "Expected a project-relative path.")
    for part in name.split("/"):
        if (
            part.startswith(".")
            or part.casefold() in {"feedback", "userdata", "__pycache__"}
            or part.lower().endswith((".iffeedback", ".iffeedback.json"))
            or re.search(r"~\d+(?:\.[^.]*)?$", part)
        ):
            raise Problem("bad_path", "Choose ordinary project filenames without aliases or hidden parts.", file=name)
        try:
            check_folder_name(part)
        except Problem as exc:
            raise Problem("bad_path", "Choose portable path components without reserved names.", file=name) from exc
    return name


def asset(name):
    if not portable(name).startswith("assets/") or len(name.encode("utf-8")) > 240:
        raise Problem("bad_path", "Use a path under assets/ of at most 240 UTF-8 bytes.", file=name)
    if name.casefold() == "assets/icon.ico" or name.lower().endswith(".lua"):
        raise Problem("reserved_asset", "Keep the Windows icon and Lua modules at their designated paths.", file=name)
    return name


def extension(name):
    for suffix in (
        ".prefab.json",
        ".material.json",
        ".sound.json",
        ".sprite.json",
        ".graph.json",
        ".motion.json",
        ".terrain.json",
        ".ragdoll.json",
    ):
        if name.endswith(suffix):
            return suffix
    return Path(name).suffix


def pair(source, target):
    if asset(source).casefold() == asset(target).casefold() or extension(source) != extension(target):
        raise Problem("bad_path", "Choose a distinct name with the same asset extension.", file=source, to=target)


def conflict(name):
    return Problem("source_conflict", "Project input changed. Review the file and preview again.", file=name)


class Inputs:
    """One revision. Never use a timestamp as evidence of content or a remembered path to reopen a file."""

    def __init__(self, project):
        self.project = project
        self.rules = policy()
        self.sizes = {}
        self.hashes = {}
        self._scan()

    def __iter__(self):
        return iter(self.hashes)

    def path(self, name):
        path = self.rules.guard_project(self.project.path / name)
        if not path.is_relative_to(self.project.path) or path.relative_to(self.project.path).as_posix() != name:
            raise Problem("bad_path", "Expected a canonical path within the project.", file=name)
        return path

    def checked(self, name, *, writable=False, absent=False):
        path = self.path(portable(name))
        real = path.resolve()
        if not real.is_relative_to(self.project.path) or real.relative_to(self.project.path).as_posix() != name:
            raise Problem("bad_path", "Path was redirected or differs in case.", file=name)
        if absent:
            if path.exists():
                raise Problem("exists", "Move destination must be unused.", file=name)
            if not next(parent for parent in path.parents if parent.exists()).is_dir():
                raise Problem("bad_path", "An existing file blocks the destination folder.", file=name)
        elif not path.is_file():
            raise conflict(name)
        elif writable and not path.stat().st_mode & stat.S_IWRITE:
            raise Problem("read_only", "A source file is read-only.", file=name)
        return path

    def _scan(self):
        root = self.project.path
        folders = ("assets", "scenes", "src", "tests", "art")
        locations.protect_generated(*(root / folder for folder in folders))
        names = ["game.json"]
        for folder in folders:

            def blocked():
                raise Problem("unsafe_input", "Inaccessible, linked or protected input.", folder=folder)

            for name, path, _ in self.rules.project_files(root / folder, blocked=blocked):
                if folder not in ("art", "tests") or path.suffix.lower() == ".json":
                    names.append(name)
        for name in sorted(names):
            file = self.path(name)
            self.sizes[name] = file.stat().st_size
            self.hashes[name] = sha256(file)
        if read_object(self.path("game.json")) != self.project.game:
            raise conflict("game.json")

    def moves(self, source, target):
        directory = source.endswith("/") or target.endswith("/")
        source, target = asset(source.removesuffix("/")), asset(target.removesuffix("/"))
        if source in self.hashes:
            if directory:
                raise Problem("bad_path", "Provide the complete destination filename for a single asset.", file=target)
            result = {source: target}
        else:
            start = source + "/"
            if (target.casefold() + "/").startswith(start.casefold()):
                raise Problem("bad_path", "Choose a location outside the original folder.", file=target)
            result = {k: target + k[len(source) :] for k in self if k.startswith(start)}
        if not result:
            raise Problem("missing_asset", "Select a mounted asset or folder with exact case.", file=source)
        self.verify_moves(result)
        return result

    def verify_moves(self, moves):
        used = {name.casefold() for name in self}
        for source, target in moves.items():
            pair(source, target)
            self.checked(source, writable=True)
            if target.casefold() in used:
                raise Problem("exists", "Move would collide with another project file.", file=target)
            self.checked(target, absent=True)
            used.add(target.casefold())
