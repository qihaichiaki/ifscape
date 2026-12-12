"""Shared file, project and build-path conventions for the CLI."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
from dataclasses import dataclass

ROOT = Path(__file__).resolve().parents[2]
VERSION = re.search(r"project\(Ifscape VERSION ([0-9.]+)", (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")).group(1)
DIST = ROOT / "dist" / f"v{VERSION}"
ID = re.compile(r"[a-z][a-z0-9_]{0,47}")
RESERVED = re.compile(r"con|prn|aux|nul|com\d|lpt\d", re.I)


class Problem(Exception):
    """An expected failure, with a short machine-readable error code."""

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError(f"expected a finite JSON number, found {value}")


def _finite(text):
    value = float(text)
    return value if math.isfinite(value) else _nonfinite(text)


def parse_object(text: str | bytes, source: str) -> dict:
    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        value = json.loads(text, object_pairs_hook=_unique,
                           parse_float=_finite, parse_constant=_nonfinite)
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        return value
    except (ValueError, RecursionError) as exc:
        raise Problem("invalid_json", f"{source}: {exc}", file=source) from exc


def read_object(path: Path) -> dict:
    try:
        return parse_object(path.read_bytes(), str(path))
    except OSError as exc:
        raise Problem("invalid_json", f"{path}: {exc}", file=str(path)) from exc


def write_json(path: Path, value: dict) -> None:
    output = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(output, encoding="utf-8", newline="\n")


def recording_path(name: str) -> str:
    path = Path(name).expanduser().absolute()
    if path.suffix.lower() != ".json" or path.exists() or path.is_symlink():
        raise Problem("recording_path", f"Choose a new JSON file for the recording: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def scratch_dir() -> Path:
    from .locations import location
    base = location("temp")
    if base.name.casefold() == "temp" and base.parent.name.casefold() == "codex":
        base = base / "Ifscape" / "cli"
    base.mkdir(parents=True, exist_ok=True)
    return base


def check_id(name: str) -> str:
    if not isinstance(name, str) or not ID.fullmatch(name) or RESERVED.fullmatch(name):
        raise Problem("invalid_id", "Use [a-z][a-z0-9_]{0,47} and avoid Windows device names.", id=name)
    return name


@dataclass(frozen=True)
class Project:
    path: Path
    game: dict

    @property
    def id(self) -> str:
        return self.game["id"]

    @staticmethod
    def locate(arg: str | None) -> Path:
        path = Path(arg or ".").expanduser()
        if arg and ID.fullmatch(arg) and not (path / "game.json").is_file():
            from .locations import location
            path = ROOT / "games" / arg
            if not (path / "game.json").is_file():
                path = location("games") / arg
        if path.name == "game.json" and path.is_file():
            path = path.parent
        return path.resolve()

    @classmethod
    def load(cls, arg: str | None) -> Project:
        path = cls.locate(arg)
        if not (path / "game.json").is_file():
            raise Problem("no_project", f"Missing {path / 'game.json'}. Use a project path or an id from 'ifscape list'.")
        game = read_object(path / "game.json")
        check_id(game.get("id"))
        return cls(path, game)

    @property
    def copy_id(self):
        return hashlib.sha256(os.fsencode(os.path.normcase(str(self.path)))).hexdigest()[:12]

    @property
    def workspace(self):
        return self.id if self.path == (ROOT / "games" / self.id).resolve() else self.id + "-" + self.copy_id

    def build_dir(self, platform: str, override: str | None, dev=False, release=False) -> Path:
        variant = platform + ("-dev" if dev else "-release" if release else "")
        from .locations import location
        return (Path(override).expanduser() if override else location("build") / self.workspace / variant).resolve()

    def script(self, name: str) -> Path:
        file = Path(name).expanduser()
        for path in (file, self.path / file, self.path / "tests" / file):
            if path.is_file():
                return path.resolve()
        raise Problem("no_script", f"Replay script not found: {name}")


def new_project(target: str, template: str, name: str | None, title: str | None) -> dict:
    from .locations import location
    dest = (location("games") / target if ID.fullmatch(target) else Path(target).expanduser()).absolute()
    name = check_id(name if name is not None else dest.name)
    if title is not None and not title.strip():
        raise Problem("invalid_title", "The project title must not be empty.")
    if dest.exists() or dest.is_symlink():
        raise Problem("exists", f"Choose a new project directory. Already exists: {dest}")
    source = ROOT / "templates" / template
    game = read_object(source / "game.json")
    game.update(id=name, title=title or name)
    dest.mkdir(parents=True)
    (dest / "assets").mkdir()
    # Independent Git checkouts should preserve the exact scripts and JSON
    # seen by the player, including on machines with core.autocrlf=true.
    (dest / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
    for file in source.rglob("*"):
        if not file.is_file() or file == source / "game.json" or "__pycache__" in file.parts:
            continue
        copy = dest / file.relative_to(source)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(file.read_bytes())
    write_json(dest / "game.json", game)
    return {"project": name, "path": str(dest.resolve()), "template": template, "title": game["title"]}


def projects() -> dict:
    games = []
    from .locations import location
    folders = {ROOT / "games", location("games")}
    for file in sorted(file for folder in folders for file in folder.glob("*/game.json")):
        try:
            project = Project.load(str(file))
            games.append({
                "id": project.id, "title": project.game.get("title"), "scene": project.game.get("scene"),
                "path": str(project.path), "copy": project.copy_id, "tests": [p.name for p in sorted((project.path / "tests").glob("*.json"))],
            })
        except Problem as exc:
            games.append({"path": str(file.parent), "error": str(exc)})
    return {"games": games}


def build(project: Project, platform: str, directory: Path, *, clean: bool, no_build: bool, quiet: bool,
          jobs: int | None = None, tests: bool = False, existing_session: bool = False, dev=False, release=False) -> Path:
    if not no_build:
        from tools.build import build_project
        build_project(project, directory, platform, jobs=jobs, clean=clean, tests=tests, quiet=quiet, dev=dev, release=release)
    marker = directory / ".ifscape-source.json"
    if not marker.is_file():
        raise Problem("missing_build", f"No build marker in {directory}. Run 'ifscape build' first.")
    source = read_object(marker)
    if (not isinstance(source.get("project"), str) or Path(source["project"]) != project.path
            or source.get("platform") != platform
            or source.get("id") != project.id or source.get("dev", False) is not dev):
        raise Problem("wrong_build", f"{directory} does not belong to this project and platform.")
    if existing_session and no_build and not source.get("release"):
        # An already running player only needs its original, owned mailbox.
        # A failed re-link or an interrupted build must not prevent shutdown.
        return directory / "bin"
    if (directory / ".ifscape-incomplete").exists():
        raise Problem("incomplete_build", f"Build in progress or interrupted at {directory}. Wait or rebuild first.")
    stamp = directory / ".ifscape-version"
    previous = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else None
    if previous != VERSION:
        raise Problem("stale_build", f"Build predates this engine. Build again without --no-build: {directory}",
                      expected=VERSION, found=previous)
    if source.get("release", False) is not release:
        raise Problem("wrong_build", "Choose a matching release, test or development build directory.")
    folder = directory / "bin"
    files = [project.id + ".exe", "data/game.json"] if platform == "windows" else [
        "index.html", "game.js", "game.wasm", "game.data",
    ]
    for file in files:
        if not (folder / file).is_file():
            raise Problem("missing_artifact", f"Build output missing: {folder / file}")
    return folder
