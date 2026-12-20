"""Local Hub scope. Check lexical exclusions *before* probing or resolving paths."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cached_property
import os
from pathlib import Path
import re
import stat

from toolchain.workspace import locations
from toolchain.projects.project import Problem, parse_object


def _absolute(value, *, local_setting=False):
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip() or "\0" in str(value):
        raise Problem("invalid_path", "请选择有效的文件或文件夹。")
    path = Path(value)
    if local_setting and not path.is_absolute():
        raise Problem("workspace_config", "工作区设置中的目录须使用绝对路径。")
    # resolve()/realpath() would already have followed junctions or entered
    # an excluded child here. GetFullPathName / normpath are lexical only.
    try:
        return Path(os.path.abspath(path.expanduser()))
    except (RuntimeError, ValueError) as exc:
        raise Problem("invalid_path", "无法识别路径，请使用完整目录。") from exc


def _recorded_path(value):
    """Normalize equivalent Windows drive spellings without probing old data."""
    path = _absolute(value, local_setting=True)
    if os.name == "nt" and path.drive.startswith(("\\\\?\\", "\\\\.\\")):
        raw = str(path)[4:]
        if raw[:4].upper() == "UNC\\":
            raw = "\\\\" + raw[4:]
        if Path(raw).is_absolute():
            return _absolute(raw, local_setting=True)
    return path


def _alias_part(part):
    return part.endswith((" ", ".")) or ":" in part or re.search(r"~\d+(?:\.[^.]*)?$", part)


def _alias(path):
    if os.name != "nt":
        return False
    # A DOS short name or a device/UNC namespace could otherwise bypass an
    # exclusion before we have an opportunity to inspect a directory entry.
    if path.drive.startswith("\\\\") or any(_alias_part(part) for part in path.parts[1:]):
        return True
    # A SUBST drive is not marked as a junction. Query the DOS namespace
    # rather than opening its root, which could itself be an excluded child.
    import ctypes
    target = ctypes.create_unicode_buffer(4096)
    if ctypes.windll.kernel32.QueryDosDeviceW(path.drive, target, len(target)):
        return target.value.lower().startswith(("\\??\\", "\\device\\mup\\", "\\device\\lanmanredirector\\"))
    return False


def redirected(info):
    return (stat.S_ISLNK(info.st_mode) or
            bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) or
            (stat.S_ISREG(info.st_mode) and info.st_nlink > 1))


def _unlinked(path):
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except (FileNotFoundError, NotADirectoryError):
            break  # new project or missing entry, no descendants to inspect
        if redirected(info):
            raise Problem("linked_path", "请直接选择原目录，不经过链接、联接或重定向。")
    return path


@dataclass
class Policy:
    file: Path
    root: Path | None
    exclude: tuple[Path, ...]
    materials: tuple[Path, ...]
    ports: dict[Path, int]
    sites: dict[Path, Path]
    _installed: Policy | None = field(default=None, repr=False, compare=False)
    _protected: frozenset[Path] | None = field(default=None, init=False, repr=False)

    @cached_property
    def _prefixes(self):
        # Include a separator so "old" cannot accidentally hide "old-backup".
        # Avoid allocating every Path.parent of every file in an SDK.
        return tuple(os.path.normcase(str(p)).rstrip(os.sep) + os.sep for p in self.exclude)

    def excluded(self, path):
        return bool(self.exclude) and (os.path.normcase(str(path)) + os.sep).startswith(self._prefixes)

    def guard(self, value, *, project=False):
        path = _absolute(value)
        if self.excluded(path):
            raise Problem("excluded", "此位置已从工作区排除。请选择其他目录。")
        # An alternate spelling would also bypass a custom data root. Keep
        # legacy unconfigured network libraries usable when there is no scope.
        if (self.exclude or project) and _alias(path) and (self.exclude or self.protected()):
            raise Problem("linked_path", "请使用本机完整路径，避开别名、短路径或网络映射。")
        return _unlinked(path)

    def selection(self, root=None):
        if root is None:
            root = self.root or locations._config()["paths"].get("games")
        implicit = root is None
        return self.guard(locations.default_games() if implicit else root, project=True), implicit

    def selected(self, root=None):
        return self.selection(root)[0]

    def installed_protection(self):
        """An override changes the view, not data ownership in the original workspace."""
        return self._installed.protected() if self._installed else frozenset()

    def protected(self):
        """Load only location markers, at most once per request, never process-wide."""
        if self._protected is None:
            from toolchain.workspace.inventory import Inventory
            if self.root and not self.excluded(self.root) and self.guard(self.root).is_dir():
                index = Inventory(self, self.root)
                index.collect()
            else:
                index = Inventory(self, locations.home())
                index.current_paths()
            self._protected = frozenset(index.protected)
        return self._protected

    def guard_project(self, value):
        from toolchain.workspace.inventory import protected_location
        path = self.guard(value, project=True)
        if protected_location(path, self.protected()):
            raise Problem("protected_path", "请在存档、反馈与个人设置目录以外选择工程。")
        return path

    def project_files(self, root, *, hidden=False, blocked=None):
        """Yield relative name, path and metadata under one project input.

        Recheck the full chain before listing each directory. For names
        returned by that listing, only the immediate child is new. Apply
        lexical exclusions and private roots before probing that child.
        """
        from toolchain.workspace.inventory import protected_location

        pending = [(root, root.name)]
        while pending:
            folder, prefix = pending.pop()
            try:
                folder = self.guard_project(folder)
                if not folder.is_dir():
                    if blocked and folder.exists():
                        blocked()
                    continue
                private = self.protected()
                aliases = os.name == "nt" and bool(self.exclude or private)
                for path in folder.iterdir():
                    part = path.name
                    if not hidden and (part.startswith(".") or part == "__pycache__"):
                        continue
                    if self.excluded(path) or (aliases and _alias_part(part)) or protected_location(path, private):
                        if blocked:
                            blocked()
                        continue
                    try:
                        # DirEntry.stat on Windows can report a zero link
                        # count. Use the file itself to detect hard links.
                        info = path.lstat()
                    except OSError:
                        if blocked:
                            blocked()
                        continue
                    if redirected(info):
                        if blocked:
                            blocked()
                        continue
                    name = prefix + "/" + part
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((path, name))
                    elif stat.S_ISREG(info.st_mode):
                        yield name, path, info
            except (OSError, Problem):
                if blocked:
                    blocked()

    def guard_inputs(self, folder, game, *, protected=None):
        """Before Studio or validation can read a scene, check the input boundaries.

        Do not reject unrelated retained data such as a sibling userdata/
        or nested exports. Keep catalog discovery independent of asset count.
        """
        private = self.protected() if protected is None else protected
        if not self.exclude and not private:
            return
        inputs = ("assets", "scenes", "src", "tests")
        for roots, code in ((self.exclude, "excluded"), (private, "protected_path")):
            for root in roots:
                if root.is_relative_to(folder):
                    parts = root.relative_to(folder).parts
                    if not parts or parts[0].lower() in inputs:
                        raise Problem(code, "工程输入范围与排除项或个人数据重叠。请核对工程目录。")
        for name in inputs:
            self.guard(folder / name)
        scene = game.get("scene")
        if isinstance(scene, str) and scene.startswith("scenes/"):
            from toolchain.workspace.inventory import protected_location
            entry = self.guard(folder / scene, project=True)
            if protected_location(entry, private):
                raise Problem("protected_path", "启动场景位于个人数据目录。请核对场景路径。")


def _read_policy(path):
    def setting(raw):
        value = _absolute(raw, local_setting=True)
        if _alias(value):
            raise Problem("workspace_config", "工作区设置须使用本机完整路径。")
        return value

    try:
        doc = parse_object(path.read_text(encoding="utf-8-sig"), str(path))
        if (not isinstance(doc.get("exclude"), list) or not isinstance(doc.get("materials", []), list)
                or not isinstance(doc.get("ports", {}), dict) or not isinstance(doc.get("sites", {}), dict)
                or any(type(port) is not int or not 1 <= port <= 65535 for port in doc.get("ports", {}).values())):
            raise ValueError("invalid local policy")
        return Policy(path, setting(doc["root"]), tuple(map(setting, doc["exclude"])),
                      tuple(map(setting, doc.get("materials", []))),
                      {setting(p): port for p, port in doc.get("ports", {}).items()},
                      {setting(p): setting(site) for p, site in doc.get("sites", {}).items()})
    except (OSError, Problem, ValueError, KeyError) as exc:
        # Never silently fall back to an unrestricted scan after a bad edit.
        raise Problem("workspace_config", "工作区设置无法读取。请修复 root、exclude 和路径设置后重试。",
                      file=str(path)) from exc


def policy(*, config=None) -> Policy:
    """The local install's exclusions remain a floor for process overrides."""
    local = _unlinked(locations.home() / "userdata/hub/workspace.json")
    installed = _read_policy(local) if local.exists() else Policy(local, None, (), (), {}, {})
    override = config if config is not None else os.environ.get("IFSCAPE_HUB_CONFIG")
    if override is None:
        return installed
    # An override in an excluded subtree must fail before even an lstat there.
    path = installed.guard(_absolute(override, local_setting=True))
    if path == local and installed.root is not None:
        return installed
    requested = _read_policy(path)
    if config is not None:
        # The packager explicitly selects a file to copy. Do not export the
        # developer checkout's machine-local paths to another installation.
        return requested
    excluded = tuple(dict.fromkeys((*installed.exclude, *requested.exclude)))
    # Load neighboring installations' data markers lazily, only if the
    # override actually changes which locations discovery can inspect.
    base = None
    if installed.root and (installed.root != requested.root or installed.materials != requested.materials):
        base = replace(installed, exclude=excluded)
    return replace(requested, exclude=excluded, _installed=base)


def guard(path) -> Path:
    return policy().guard(path)


def direct_policy() -> Policy:
    """A path-only operation must never enumerate a project library or its siblings.

    Preserve both local and override exclusions and the installation's current
    and historical personal paths. Discovery of other installations belongs
    to the Hub library, never to the act of copying a selected project.
    """
    rules = replace(policy(), root=None, _installed=None)
    paths = locations.resolve()
    rules._protected = rules.protected() | {
        locations.session_registry(),
        *(paths[k] for k in ("data", *locations.PERSISTENT)),
    }
    return rules


def guard_project(path) -> Path:
    return policy().guard_project(path)


def scope():
    settings = policy()
    return {"config": str(settings.file), "root": str(settings.selected()), "configured": settings.root is not None}


def scan(*, space=False, project=None, root=None, rules=None):
    from toolchain.workspace.inventory import Inventory
    settings = rules or policy()
    folder, implicit = settings.selection(root)
    return Inventory(settings, folder, allow_missing=implicit).result(space, project)


def playable(path):
    """Re-read the selected copy and its eligible exports, never the whole SDK."""
    settings = policy()
    folder = settings.guard_project(path)
    if folder.name.lower() == "game.json":
        folder = folder.parent
    settings.guard_project(folder / "game.json")
    from toolchain.workspace.inventory import Inventory
    result = Inventory(settings, folder).result(False, str(folder))
    return result["games"][0]
