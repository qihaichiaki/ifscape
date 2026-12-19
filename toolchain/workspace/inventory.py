"""Read-only workspace discovery. Size accounting is opt-in, not a heartbeat."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import time

from toolchain.workspace import locations
from toolchain.projects.project import Problem, Project, check_id, read_object
from toolchain.workspace.workspace import Policy, _alias, _recorded_path, redirected


PRIVATE = {"userdata", "feedback", "saves", ".ifscape-sessions"}
WEB = {"index.html", "game.js", "game.data", "game.wasm"}
RECEIPT = ".manifest.json"
LAUNCHERS = {"ifscape.exe", "ifscape.cli.exe"}
SKIP = {".git", ".local", ".cache", ".tools", ".deps", "__pycache__", "node_modules"}


def _text(value, default=""):
    return value if isinstance(value, str) and value.strip() else default


def _row(path):
    return {"title": path.name or str(path), "path": str(path)}


def private(path):
    name = path.name.lower()
    return (name in PRIVATE or name.endswith((".iffeedback", ".iffeedback.json"))
            or name.startswith(".ifscape.local.json") or (name.startswith("save-") and name.endswith(".json")))


def protected_location(path, roots):
    return (any(part.lower() in PRIVATE for part in path.parts)
            or any(path.is_relative_to(root) for root in roots))


class Inventory:
    """Resolve metadata first so output ownership does not depend on walk order."""

    def __init__(self, policy: Policy, root: Path, *, allow_missing=False):
        self.policy = policy
        self.root = root
        # The implicit games/ folder appears only when the first project is created.
        self.empty_library = allow_missing and not root.exists()
        self.groups = {key: {} for key in ("games", "installs", "materials", "others")}
        self.issues = {}
        self.protected = set(policy.installed_protection())
        self.generated = {}
        self.releases = {}
        self.web_files = {}
        self.launchers = {}
        self.top = []

    def note(self, path, code, message):
        if self.policy.excluded(path):
            return
        self.issues[path, code] = {"path": str(path), "code": code, "message": message}

    def entries(self, path, *, measure=False):
        """Yield only immediate ordinary children. Never probe an excluded child."""
        if self.empty_library:
            return
        try:
            # A queued directory may have been replaced since its parent was
            # listed. Recheck the whole chain before descending.
            self.policy.guard(path)
            with os.scandir(path) as children:
                for child in children:
                    item = path / child.name
                    if self.policy.excluded(item) or (os.name == "nt" and child.name.endswith((" ", "."))):
                        continue
                    try:
                        info = child.stat(follow_symlinks=False)
                        # On Windows DirEntry has no link count. Fetch one before
                        # attributing file bytes. Metadata readers also recheck.
                        if measure and stat.S_ISREG(info.st_mode) and not info.st_nlink:
                            info = item.lstat()
                    except OSError:
                        self.note(item, "unavailable", "未能读取文件信息。请检查权限后刷新。")
                        continue
                    if redirected(info):
                        self.note(item, "linked_path", "跳过链接或联接，未计入。")
                    elif stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode):
                        yield item, info
        except Problem:
            self.note(path, "linked_path", "路径已改变，已跳过。请核对原目录后刷新。")
        except OSError:
            self.note(path, "unavailable", "无法列出目录。请检查位置或权限后刷新。")

    def hidden(self, path):
        return protected_location(path, self.protected)

    def read(self, path):
        """Read designated public markers only. Never run a launcher or old script."""
        if self.hidden(path):
            return {}
        try:
            self.policy.guard(path)
            return read_object(path)
        except (OSError, Problem):
            self.note(path, "unreadable_metadata", "无法核对登记信息。请检查原件后刷新。")
            return {}

    def local_paths(self, file):
        try:
            config = locations.read_settings(file, guard=self.policy.guard)
        except Problem as exc:
            # Preserve diagnostics for malformed legacy metadata in other installations.
            if exc.code != "invalid_json" or file == locations.settings():
                raise
            self.note(file, "unreadable_metadata", "无法核对登记信息。请检查原件后刷新。")
            return
        if config is None:
            return
        paths, old = config.get("paths", {}), config.get("protected", [])
        # One damaged entry must not invalidate all later protected roots.
        if not isinstance(paths, dict) or not isinstance(old, list):
            self.note(file, "bad_paths", "无法核对自定义目录，保留原件。")
            paths = paths if isinstance(paths, dict) else {}
            old = old if isinstance(old, list) else []
        for key, raw in [*paths.items(), *((None, path) for path in old)]:
            if key not in (None, "data", *locations.PERSISTENT, *locations.GENERATED):
                continue
            try:
                path = _recorded_path(raw)
            except (ValueError, Problem):
                self.note(file, "bad_paths", "无法核对自定义目录，保留原件。")
                continue
            if self.policy.excluded(path):
                continue
            if key in (None, "data", *locations.PERSISTENT):
                self.protected.add(path)
            elif path.is_relative_to(self.root):
                self.generated[path] = key

    def current_paths(self):
        # The selected installation's own marker is a known input even if its
        # parent happens to be named "saves". Only discovery skips such trees.
        local = locations.settings()
        if not self.policy.excluded(local):
            self.local_paths(local)

    def collect(self):
        # Collect names first. An installation or a player later in directory
        # order may designate an earlier sibling as private data.
        self.current_paths()
        pending = [self.root]
        installs, games, manifests, players = {}, {}, [], set()
        settings = set()
        while pending:
            path = pending.pop()
            if self.hidden(path):
                continue
            if path in self.policy.materials:
                self.groups["materials"][path] = _row(path)
                continue
            files, folders = {}, {}
            for item, info in self.entries(path):
                (folders if stat.S_ISDIR(info.st_mode) else files)[item.name.lower()] = item
                if path == self.root:
                    self.top.append(item)
            player = "data" in folders and any(name.endswith(".exe") for name in files)
            # A game may itself export ifscape.exe. Conversely an interrupted
            # install can still contain the engine's examples without launchers.
            app = ((not player and bool(LAUNCHERS.intersection(files))) or
                   ("engine" in folders and ("runtime" in folders or "package.json" in files)))
            if ".ifscape.local.json" in files and (app or player or path == self.root):
                settings.add(files[".ifscape.local.json"])
            skip = set(SKIP)
            if app:
                installs[path] = files
                skip.update(("engine", "runtime", "build", "reports", "reviews"))
            elif player or WEB <= files.keys():
                players.add(path)
                if WEB <= files.keys():
                    self.web_files[path] = files
                skip.update(("data", "licenses"))
            elif "game.json" in files and not self.staged_payload(path):
                games[path] = files
                skip.update(("assets", "art", "src", "tests", "scenes", "build", "reports", "reviews"))
            if ".ifscape-source.json" in files or ".ifscape-engine" in files:
                continue
            manifests.extend(item for name, item in files.items() if name.endswith(RECEIPT))
            pending.extend(folder for name, folder in folders.items() if name not in skip)

        settings.discard(locations.settings())
        for file in sorted(settings, key=lambda p: (len(p.parts), p)):
            if not self.hidden(file):
                self.local_paths(file)
        return installs, games, manifests, players

    @staticmethod
    def staged_payload(path):
        if path.name.lower() != "data":
            return False
        # A user may legitimately name a project Data. Use the export/build
        # layout, in addition to the executable check in the parent directory.
        parent = path.parent.name.lower()
        return parent in ("bin", "staging") or parent.endswith("-windows")

    def discover(self):
        if self.policy.root and self.root != self.policy.root:
            # Narrowing --root must not forget protections declared by a
            # sibling workbench outside the smaller selection.
            self.protected.update(self.policy.protected())
        installs, games, manifests, players = self.collect()
        # An ad hoc --root may reveal custom data markers for the first time.
        if self.protected and _alias(self.root):
            raise Problem("linked_path", "此范围含个人数据。请使用本机完整路径。")
        if self.root == self.policy.root:
            self.policy._protected = frozenset(self.protected)
        for path in self.policy.materials:
            if self.hidden(path):
                self.groups["materials"].pop(path, None)
            elif path.is_relative_to(self.root) and not self.policy.excluded(path):
                try:
                    if self.policy.guard(path).is_dir():
                        self.groups["materials"][path] = _row(path)
                    else:
                        self.note(path, "missing_material", "配置的创作资料目录不可用。请核对位置。")
                except (OSError, Problem):
                    self.note(path, "linked_path", "创作资料路径已改变，请重新核对。")
        for path, files in installs.items():
            if not self.hidden(path):
                self.install(path, files)
        for path, files in games.items():
            if not self.hidden(path):
                self.game(path, files)
        for path in sorted(manifests):
            if not self.hidden(path):
                self.release(path)
        for path in players - self.releases.keys():
            if not self.hidden(path):
                self.note(path, "missing_manifest", "缺少匹配的发行清单。保留原件，不自动启动。")
        for path, row in self.groups["games"].items():
            choices = {site["path"] for site in row["webs"]}
            selected = str(self.policy.sites.get(path, ""))
            if selected:
                if selected in choices:
                    row["web"] = selected
                else:
                    self.note(path, "missing_site", "原先选择的网页试玩不可用，请重新选择。")
            elif len(choices) == 1:
                row["web"] = next(iter(choices))
        known = [path for group in self.groups.values() for path in group]
        if self.root not in known:
            for item in self.top:
                if not (self.hidden(item) or private(item) or any(path.is_relative_to(item) for path in known)):
                    self.groups["others"][item] = _row(item)

    def install(self, path, files):
        doc = self.read(files["package.json"]) if "package.json" in files else {}
        version, commit = _text(doc.get("version")), _text(doc.get("revision"))
        ready = version and commit and LAUNCHERS <= files.keys()
        if not ready:
            self.note(path, "incomplete_install", "工作包清单或启动器不全。请核对安装来源。")
        self.groups["installs"][path] = {
            **_row(path), "version": version, "commit": commit, "emsdk": _text(doc.get("emsdk")),
            "python": _text(doc.get("python")), "current": path == locations.home(),
            "status": "ready" if ready else "incomplete", "uses": [],
        }
        self.launchers[path] = doc.get("sha256", {})

    def game(self, path, files):
        config = self.read(files["game.json"])
        try:
            check_id(config.get("id"))
        except Problem:
            self.note(path, "invalid_game", "工程文件不完整。请核对 game.json 后刷新。")
            return
        try:
            self.policy.guard_inputs(path, config, protected=self.protected)
        except (OSError, Problem):
            self.note(path, "unavailable_input", "工程输入目录受保护、含重定向或无法读取。请核对工程位置。")
            return
        project = Project(path, config)
        row = {**_row(path), "id": project.id, "copy": project.copy_id, "title": _text(config.get("title"), path.name),
               "scene": _text(config.get("scene")), "cover": None, "port": self.policy.ports.get(path, 0),
               "web": None, "webs": [], "outputs": []}
        self.groups["games"][path] = row
        if "cover.png" in files and not self.hidden(files["cover.png"]):
            try:
                cover = self.policy.guard(files["cover.png"])
                if cover.stat().st_size <= 16 * 1024 * 1024:
                    row["cover"] = str(cover)
            except (OSError, Problem):
                self.note(path, "bad_cover", "已跳过不可读取的工程封面。")

    def release(self, file):
        stem = file.name[:-len(RECEIPT)]
        if stem in ("", ".", "..") or (os.name == "nt" and stem.endswith((" ", "."))):
            self.note(file, "invalid_manifest", "清单未标明有效的发行目录。")
            return
        directory = file.with_name(stem)
        if self.policy.excluded(directory) or self.hidden(directory):
            return
        doc = self.read(file)
        if (doc.get("platform") not in ("web", "windows") or not isinstance(doc.get("files"), dict)
                or not doc["files"]):
            self.note(file, "invalid_manifest", "无法识别此发行清单。请保留原件。")
            return
        row = next((self.groups["games"][p] for p in file.parents if p in self.groups["games"]), None)
        if not row or row["id"] != doc.get("project"):
            self.note(file, "unconfirmed_owner", "清单缺少匹配的本地工程路径，未按 ID 归并。")
            return
        self.releases[directory] = doc
        details = {"path": str(directory), "manifest": str(file), "version": _text(doc.get("version")),
                   "platform": doc["platform"], "profile": _text(doc.get("profile", "legacy"), "unknown"),
                   "identity": _text(doc.get("identity"))}
        row["outputs"].append(details)
        if (doc["platform"] == "web" and doc.get("profile", "release") == "release"
                and directory in self.web_files and WEB <= doc["files"].keys()):
            try:
                for name in WEB:
                    item = self.policy.guard(self.web_files[directory][name])
                    entry = doc["files"][name]
                    if not isinstance(entry, dict) or item.stat().st_size != entry.get("bytes"):
                        raise ValueError
            except (OSError, Problem, ValueError):
                self.note(directory, "changed_site", "网页文件有变化，请核对清单或重新导出。")
                return
            row["webs"].append(details)

    def result(self, space, project):
        started = time.perf_counter()
        selector = str(project) if project is not None else None
        if selector and (Path(selector).is_absolute() or any(s in selector for s in ("/", "\\"))):
            target = self.policy.guard(selector)
            selector = str(target.parent if target.name.lower() == "game.json" else target)
        if not self.empty_library and not self.root.is_dir():
            raise Problem("missing_workspace", "工作区目录不可用，请检查路径或选择其他位置。", root=str(self.root))
        self.discover()
        result = {"root": str(self.root), "space": space}
        if space:
            from toolchain.workspace.storage import measure
            result.update(measure(self))
        for name, group in self.groups.items():
            result[name] = [group[path] for path in sorted(group)]
        if selector is not None:
            matches = [row for row in result["games"] if selector in (row["id"], row["copy"])
                       or Path(selector) == Path(row["path"])]
            if not matches:
                raise Problem("no_project", "此范围内未找到工程。请刷新后核对工程目录或副本编号。")
            result.update(games=matches, filter=selector)
            if space:
                # Shared installations and workspace totals are left unchanged.
                result["selection"] = {key: sum(row[key] for row in matches)
                                       for key in ("files", "bytes", "estimatedBytes")}
        result["issues"] = []
        for key in sorted(self.issues):
            item = self.issues[key]
            if self.hidden(key[0]) or private(key[0]):
                item["path"] = str(self.root)
            result["issues"].append(item)
        result["complete"] = all(code not in ("unavailable", "linked_path") for _, code in self.issues)
        result["elapsedMs"] = round((time.perf_counter() - started) * 1000)
        return result
