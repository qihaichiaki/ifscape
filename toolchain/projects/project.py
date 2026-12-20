"""Shared file, project and build-path conventions for the CLI."""

from __future__ import annotations

from bisect import bisect_right
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import tempfile
from dataclasses import dataclass

from toolchain.paths import EXAMPLES, ROOT

VERSION = re.search(r"project\(Ifscape VERSION ([0-9.]+)", (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")).group(1)
DIST = ROOT / "dist" / f"v{VERSION}"
WINDOWS_RENDERERS = ("auto", "d3d12", "gl43")
ID = re.compile(r"[a-z][a-z0-9_]{0,47}")
RESERVED = re.compile(r"con|prn|aux|nul|com\d|lpt\d", re.I)
# Only reviewed learning projects may be copied by name or bundled in a kit.
BUNDLED_EXAMPLES = ("minnow", "skyway")
PROJECT_NOTICES = ("NOTICE.txt", "LICENSE", "LICENSE.txt", "LICENSE.md")
CREDITS = re.compile(
    r"(?:authors|attribution|copying|credits|licences?|licenses?|notices?|third[-_ ]party(?:[-_ ]notices)?)(?:\.(?:md|txt))?",
    re.I,
)
TEMPLATE_STEMS = {
    "basic2d": "scene2d",
    "basic3d": "scene3d",
    "2d": "stars",
    "3d": "lights",
    "lua": "pulse",
    "platformer": "platform",
    "thirdperson": "courier",
    "locomotion": "mover",
    "optics": "orrery",
}
TEMPLATE_REQUIREMENTS = {
    "optics": {"platform": "windows", "windowsRenderer": "d3d12", "discreteGPU": True, "dxr": "1.1"},
}
TEMPLATES = (*TEMPLATE_STEMS, *BUNDLED_EXAMPLES)
# Full inventories come from Git. Fail even before assembly if an entry
# point or the artist's source and license information was left out.
STARTER_FILES = (
    *(f"templates/{name}/game.json" for name in TEMPLATE_STEMS),
    *(f"examples/{name}/game.json" for name in BUNDLED_EXAMPLES),
    "templates/locomotion/NOTICE.txt",
    "templates/locomotion/art/SOURCE.md",
    "templates/optics/README.md",
    "templates/optics/PLAY.md",
    "templates/optics/cover.png",
    "templates/optics/art/rebuild.py",
)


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
    from toolchain.workspace.locations import location, writable
    base = location("temp")
    if base.name.casefold() == "temp" and base.parent.name.casefold() == "codex":
        base = base / "Ifscape" / "cli"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Problem("scratch_directory", "Cannot create the temporary directory.",
                      path=str(base), reason=str(exc)) from exc
    if os.name == "nt":
        ready, reason = writable(base)
        if not ready:
            raise Problem("scratch_directory", "Choose a writable temporary directory with paths or TMPDIR.",
                          path=str(base), reason=reason)
    return base


def check_id(name: str) -> str:
    if not isinstance(name, str) or not ID.fullmatch(name) or RESERVED.fullmatch(name):
        raise Problem("invalid_id", "Use [a-z][a-z0-9_]{0,47} and avoid Windows device names.", id=name)
    return name


def check_folder_name(value: str) -> str:
    """The Hub title is a single portable directory name, never a path."""
    if (not value.strip() or value != value.strip() or value.endswith(".")
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)",
                            value.split(".")[0].rstrip())
            or len(value.encode("utf-16-le")) > 2 * 120):
        raise Problem("invalid_name", "请输入 1 至 120 字符的工程名，避开设备名、路径符号、首尾空格和末尾句点。")
    return value


def _library():
    from toolchain.workspace.locations import game_library

    return game_library()


# GB2312's first-level characters are ordered by sound. Use their initials
# only as a filename hint (polyphonic characters need not match pronunciation).
_INITIALS = "abcdefghjklmnopqrstwxyz"
_BOUNDARIES = tuple(c.encode("gb2312") for c in "啊芭擦搭蛾发噶哈击喀垃妈拿哦啪期然撒塌挖昔压匝")


def _short_name(title: str) -> str:
    def hint(c):
        if c.isascii():
            return c.lower() if c.isalnum() else " "
        data = c.encode("gb2312", "ignore")
        if _BOUNDARIES[0] <= data <= b"\xd7\xf9":
            return _INITIALS[bisect_right(_BOUNDARIES, data) - 1]
        return " "
    return "_".join("".join(map(hint, title)).split())[:14].strip("_")


def _descriptors(folder: Path, rules):
    """Listing via glob('*/game.json') would already follow links and exclusions."""
    if not rules.guard_project(folder).is_dir():
        return
    for child in sorted(folder.iterdir()):
        try:
            file = rules.guard_project(child / "game.json")
            if file.is_file():
                yield file
        except (OSError, Problem):
            continue


@dataclass(frozen=True)
class Project:
    path: Path
    game: dict

    @property
    def id(self) -> str:
        return self.game["id"]

    @staticmethod
    def locate(arg: str | None, *, rules=None) -> Path:
        from toolchain.workspace.workspace import policy
        rules = rules or policy()
        path = rules.guard_project(arg or ".")
        if arg and ID.fullmatch(arg):
            library = _library()
            matches = []
            for candidate in dict.fromkeys((path, EXAMPLES / arg, library / arg)):
                if rules.guard_project(candidate / "game.json").is_file():
                    matches.append(candidate)
            # Hub folders can use a human title, even when the ID matches a bundled example.
            for file in _descriptors(library, rules):
                try:
                    if file.parent not in matches and read_object(file).get("id") == arg:
                        matches.append(file.parent)
                except Problem:
                    continue
            if len(matches) > 1:
                raise Problem("ambiguous_project", "此名称或 ID 对应多个工程，请使用完整目录。", paths=list(map(str, matches)))
            path = matches[0] if matches else library / arg
        if path.name.lower() == "game.json" and path.is_file():
            path = path.parent
        rules.guard_project(path / "game.json")
        return path

    @classmethod
    def load(cls, arg: str | None, *, rules=None) -> Project:
        from toolchain.workspace.workspace import policy
        rules = rules or policy()
        path = cls.locate(arg, rules=rules)
        if not (path / "game.json").is_file():
            raise Problem("no_project", f"Missing {path / 'game.json'}. Use a project path or an id from 'ifscape list'.")
        game = read_object(path / "game.json")
        check_id(game.get("id"))
        rules.guard_inputs(path, game)
        return cls(path, game)

    @property
    def copy_id(self):
        return hashlib.sha256(os.fsencode(os.path.normcase(str(self.path)))).hexdigest()[:12]

    @property
    def workspace(self):
        return self.id if self.path == EXAMPLES / self.id else self.id + "-" + self.copy_id

    def build_dir(self, platform: str, override: str | None, dev=False, release=False) -> Path:
        variant = platform + ("-dev" if dev else "-release" if release else "")
        from toolchain.workspace.locations import location
        from toolchain.workspace.workspace import guard
        return guard(override if override else location("build") / self.workspace / variant)

    def script(self, name: str) -> Path:
        from toolchain.workspace.workspace import guard
        file = Path(name).expanduser()
        for path in (file, self.path / file, self.path / "tests" / file):
            guarded = guard(path)
            if guarded.is_file():
                return guarded
        raise Problem("no_script", f"Replay script not found: {name}")


def _allocate_id(dest: Path, title: str, template: str, rules) -> str:
    """A short, file-safe stem for save directories and exported binaries."""
    from toolchain.workspace import workspace, locations, recent
    stem = _short_name(title)
    if not stem or not stem[0].isalpha():
        stem = TEMPLATE_STEMS.get(template, template) + ("_" + stem if stem else "")
    stem = stem[:17].rstrip("_")
    used = recent.known_ids(rules)
    for folder in {dest.parent, _library(), EXAMPLES}:
        for file in _descriptors(folder, rules):
            try:
                used.add(check_id(read_object(file).get("id")))
            except Problem:
                continue
    if rules.root and rules.selected().is_dir():
        used.update(row["id"] for row in workspace.scan(rules=rules)["games"])
    saves = locations.location("saves")
    for _ in range(24):
        candidate = f"{stem}_{secrets.token_hex(3)}"
        if candidate not in used and not workspace.guard(saves / candidate).exists():
            return check_id(candidate)
    raise Problem("id_conflict", "未能分配独立的存档 ID。请重试或显式指定 --id。")


def _destination(rules, target):
    dest = rules.guard_project(target)
    if any(item.is_relative_to(dest) for item in rules.exclude):
        raise Problem("excluded", "新工程会包含已排除的位置。请另选名称或目录。")
    return dest


def default_template(source_default):
    """Probe installation metadata only when creating a project without --template."""
    from toolchain.build.lua_players import installed

    return "basic3d" if installed() else source_default


def new_project(target: str, template: str | None, name: str | None, title: str | None, *, auto_id=False) -> dict:
    from toolchain.workspace import workspace, locations

    if template is None:
        template = default_template("2d")
    if template not in TEMPLATES:
        raise Problem("unknown_template", "请选择已安装的工程起点。", template=template, choices=TEMPLATES)
    check_folder_name(Path(target).name)
    rules = workspace.policy()
    short = ID.fullmatch(target)
    if short and rules.guard_project(EXAMPLES / target / "game.json").is_file():
        raise Problem("id_conflict", "内置示例已使用此名称。请选择其他名称，或用完整目录创建独立副本。", id=target)
    dest = _destination(rules, _library() / target if short else target)
    check_folder_name(dest.name)
    if title is not None and not title.strip():
        raise Problem("invalid_title", "The project title must not be empty.")
    if dest.exists() or dest.is_symlink():
        raise Problem("exists", "已存在同名文件夹或文件。请换名称或位置，或打开已有工程。", path=str(dest))
    locations.protect_generated(dest)
    if name is None and (auto_id or template in ("basic2d", "basic3d") or not ID.fullmatch(dest.name)):
        title = title or dest.name
        name = _allocate_id(dest, title, template, rules)
    name = check_id(name if name is not None else dest.name)
    source = (EXAMPLES if template in BUNDLED_EXAMPLES else ROOT / "templates") / template
    descriptor = rules.guard_project(source / "game.json")
    if not descriptor.is_file():
        code = "missing_example" if template in BUNDLED_EXAMPLES else "missing_template"
        raise Problem(code, "缺少工程起点，请校验安装。", template=template, file=str(descriptor))
    game = read_object(descriptor)
    game.update(id=name, title=title or name)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Windows rename is an atomic no-replace operation. A failed or
        # competing writer never publishes a partial descriptor.
        if os.name == "nt":
            with tempfile.TemporaryDirectory(prefix=".ifscape-new-", dir=dest.parent) as tmp:
                pending = Path(tmp) / "project"
                _populate(pending, source, game, rules)
                _publish(pending, dest)
        else:
            _populate(dest, source, game, rules)
    except FileExistsError as exc:
        if not dest.parent.is_dir():
            raise Problem("create_failed", "父目录被文件占用，请选择其他位置。", path=str(dest.parent)) from exc
        raise Problem("exists", "文件或文件夹已存在，请换名称或位置。", path=str(dest)) from exc
    except OSError as exc:
        raise Problem(
            "create_failed", "无法写入工程。请检查父目录权限、路径长度和磁盘空间。", path=str(dest), reason=str(exc)
        ) from exc
    return {"project": name, "id": name, "copy": Project(dest, game).copy_id,
            "path": str(dest), "template": template, "title": game["title"]}


def _publish(pending: Path, dest: Path, *, recheck=None, direct=False):
    """Publish once, without overwriting a concurrent creator's project."""
    from toolchain.workspace import workspace, locations

    def check():
        _destination(workspace.direct_policy() if direct else workspace.policy(), dest)
        locations.protect_generated(dest)
        if recheck:
            recheck()

    check()
    locations.retry_sharing(lambda: pending.rename(dest), recheck=check)


def _populate(dest, source, game, rules):
    dest.mkdir()
    (dest / "assets").mkdir()
    # Independent Git checkouts should preserve the exact scripts and JSON
    # seen by the player, including on machines with core.autocrlf=true.
    (dest / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())

    # A starter can have local state after opening it. Only bring its
    # authored inputs along and check each child before entering a directory.
    def populate(folder):
        for file in folder.iterdir():
            if file.name in {".git", "__pycache__"} or file == source / "game.json":
                continue
            if folder == source and file.name not in {
                "assets",
                "scenes",
                "tests",
                "art",
                "src",
                "cover.png",
                "README.md",
                "PLAY.md",
                *PROJECT_NOTICES,
            }:
                continue
            rules.guard_project(file)
            if file.is_dir():
                populate(file)
            elif file.is_file():
                copy = dest / file.relative_to(source)
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(file.read_bytes())

    populate(source)
    write_json(dest / "game.json", game)


def projects(*, rules=None) -> dict:
    from toolchain.workspace.workspace import policy
    games = []
    rules = rules or policy()
    folders = {EXAMPLES, _library()}
    for file in sorted(file for folder in folders for file in _descriptors(folder, rules)):
        try:
            project = Project.load(str(file), rules=rules)
            tests = rules.guard(project.path / "tests")
            games.append({
                "id": project.id, "title": project.game.get("title"), "scene": project.game.get("scene"),
                "path": str(project.path), "copy": project.copy_id,
                "tests": [p.name for p in sorted(tests.glob("*.json")) if not rules.excluded(p)],
            })
        except Problem as exc:
            if exc.code in ("excluded", "linked_path", "protected_path"):
                continue
            games.append({"path": str(file.parent), "error": str(exc)})
    return {"games": games}


def owned_output(project, platform, directory, *, dev, release, existing_session=False) -> Path:
    """Check build ownership and layout. The consumer must verify the content before use."""
    marker = directory / ".ifscape-source.json"
    if not marker.is_file():
        raise Problem("missing_build", f"No build marker in {directory}. Run 'ifscape build' first.")
    source = read_object(marker)
    if (not isinstance(source.get("project"), str) or Path(source["project"]) != project.path
            or source.get("platform") != platform
            or source.get("id") != project.id or source.get("dev", False) is not dev):
        raise Problem("wrong_build", f"{directory} does not belong to this project and platform.")
    if existing_session and not source.get("release"):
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


def build(
    project: Project,
    platform: str,
    directory: Path,
    *,
    clean: bool,
    no_build: bool,
    quiet: bool,
    jobs: int | None = None,
    tests: bool = False,
    existing_session: bool = False,
    dev=False,
    release=False,
) -> Path:
    if not no_build:
        from toolchain.build.build import build_project

        build_project(
            project, directory, platform, jobs=jobs, clean=clean, tests=tests, quiet=quiet, dev=dev, release=release
        )
    folder = owned_output(
        project, platform, directory, dev=dev, release=release, existing_session=existing_session and no_build
    )
    if no_build and not (existing_session and not release):
        from toolchain.build.lua_players import check_existing

        profile = "release" if release else "dev" if dev else "test"
        if not check_existing(project, directory, platform, profile) and platform == "windows" and not dev:
            # A source-built host can also contain a stale cook, including a
            # previous opt-in subsequently removed from the project manifest.
            from toolchain.build import identity, textures

            if textures.setting(project.game) == "bc7" or (folder / "data" / textures.FOLDER).exists():
                identity.verify_build(project, directory, platform, identity.identify(project), profile=profile)
    return folder
