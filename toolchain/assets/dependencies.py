"""A read-only map of mounted project inputs, with evidence for each reference."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re

from toolchain.build.build import resources
from toolchain.projects.project import Problem, Project
from toolchain.workspace.locations import protect_generated
from .models import _metadata, local_model_path


@dataclass(frozen=True, slots=True, order=True)
class Reference:
    source: str
    at: str
    target: str
    kind: str

    def json(self):
        return {"from": self.source, "at": self.at, "to": self.target, "kind": self.kind}


# These are hints, not interpreters. Keep comments out of common literal matches.
_QUOTE = r"""(?P<quote>["'])(?P<text>(?:\\[^\n]|(?!\1)[^\\\n])*?)\1"""
_CPP = re.compile(r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|" + _QUOTE)
_LUA = re.compile(r"--\[\[[\s\S]*?(?:\]\]|\Z)|--[^\n]*|" + _QUOTE)
_REQUIRE = re.compile(r"\brequire\s*(?:\(\s*)?$")
_CODE = {".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".inl", ".inc"}
_PATH = ("assets/", "scenes/")


def _values(document):
    """Json pointers on the original file, including arbitrary gameplay config keys."""
    pending = [("", document)]
    while pending:
        path, node = pending.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                pending.append((path + "/" + key.replace("~", "~0").replace("/", "~1"), value))
        elif isinstance(node, list):
            for i, value in enumerate(node):
                pending.append((f"{path}/{i}", value))
        elif isinstance(node, str) and node.startswith(_PATH):
            yield path, node


def _prefab_kind(document, at, target):
    if at in ("/properties/locomotion/graph", "/properties/locomotion/ragdoll"):
        config = document["properties"]["locomotion"]
        suffix = "." + at.rpartition("/")[2] + ".json"
        if config.get("schema") == "ifscape.locomotion/1" and target.endswith(suffix):
            return "locomotion"
    return "prefab"


class Dependencies:
    def __init__(self, project: Project, *, inputs=None):
        self.project = project
        self.files = {}
        self.sizes = {}
        self.issues = []
        self.references: set[Reference] = set()
        self.prefixes: set[Reference] = set()
        self.forward = defaultdict(set)
        self.reverse = defaultdict(set)
        self.scenes = set()
        self.cells = defaultdict(set)
        self.code = set()
        self.shared = set()
        self.assets = set()
        self.uris = {}
        self.rules_root = project.path / "assets"
        self._scan(inputs)

    def _add(self, source, at, target, kind):
        edge = Reference(source, at, target, kind)
        if kind in {"literal", "data"} and target not in self.files:
            if target.endswith("/") or "." not in target.rpartition("/")[2] or "%" in target or "{" in target:
                self.prefixes.add(edge)
                return
        self.references.add(edge)
        self.forward[source].add(target)
        self.reverse[target].add(edge)
        if source == "game.json" and (at == "/script" or at.startswith("/preload/")):
            self.shared.add(target)

    def _scan(self, inputs):
        root = self.project.path
        protect_generated(*(root / folder for folder in ("assets", "scenes", "src")))
        self.files["game.json"] = root / "game.json"
        if inputs is None:
            for folder in ("assets", "scenes"):
                self.files.update(sorted(resources(root / folder, folder)))
        else:
            # A writer can supply a strictly checked snapshot. Never discover
            # a different tree while preparing its rewrite.
            self.files.update((name, root / name) for name in inputs if name.startswith(_PATH))
        self.assets = {name for name in self.files if name.startswith("assets/")}
        self.scenes = {name for name in self.files if name.startswith("scenes/") and name.endswith(".json")}
        self.sizes = (
            {name: file.stat().st_size for name, file in self.files.items()} if inputs is None else inputs.sizes
        )
        if "assets/icon.ico" in self.assets:
            self._add("game.json", "@windows.icon", "assets/icon.ico", "windows")
        for name, file in self.files.items():
            ext = file.suffix.lower()
            try:
                if ext in (".glb", ".gltf"):
                    if inputs is not None:
                        inputs.path(name)
                    self._model(name, file)
                elif ext in (".json", ".lua"):
                    if self.sizes[name] > 32 * 1024 * 1024:
                        self._issue(name, "", "Skipped text larger than 32 MiB")
                        continue
                    if inputs is not None:
                        inputs.path(name)
                    if ext == ".lua":
                        self._script(name, file, lua=True)
                    else:
                        doc = self.project.game if name == "game.json" else json.loads(file.read_bytes())
                        for at, target in _values(doc):
                            if name == "game.json" and (at in ("/script", "/scene") or at.startswith("/preload/")):
                                kind = "manifest"
                            elif name in self.scenes:
                                kind = "scene"
                                if re.fullmatch(r"/partition/cells/[0-9]+/scene", at) and target.startswith("scenes/"):
                                    kind = "cell"
                                    self.cells[name].add(target)
                            elif name.endswith(".sound.json"):
                                kind = "soundBank"
                            elif name.endswith(".prefab.json"):
                                kind = _prefab_kind(doc, at, target)
                            elif name.endswith(".material.json"):
                                kind = "material"
                            else:
                                kind = "data"
                            self._add(name, at, target, kind)
            except (ValueError, Problem, RecursionError) as exc:
                self._issue(name, "", str(exc))
        code = (
            resources(root / "src", "src", code=True)
            if inputs is None
            else ((name, inputs.path(name)) for name in inputs if name.startswith("src/"))
        )
        for name, file in sorted(code):
            if file.suffix.lower() in _CODE and not any(p.startswith(".") for p in name.split("/")):
                self.code.add(name)
                if file.stat().st_size <= 32 * 1024 * 1024:
                    self._script(name, file, lua=False)
                else:
                    self._issue(name, "", "Skipped source larger than 32 MiB")

    def _issue(self, name, path, message):
        self.issues.append({"file": name, "at": path, "message": message})

    def _model(self, name: str, file: Path):
        doc, _ = _metadata(file)
        for section in ("buffers", "images"):
            items = doc.get(section, [])
            if not isinstance(items, list):
                self._issue(name, "/" + section, "Expected an array")
                continue
            for i, row in enumerate(items):
                if not isinstance(row, dict) or "uri" not in row:
                    continue
                uri = row["uri"]
                if isinstance(uri, str) and uri.startswith("data:"):
                    continue
                path = f"/{section}/{i}/uri"
                try:
                    ref = local_model_path(file, self.rules_root, uri)
                except ValueError as exc:
                    self._issue(name, path, str(exc))
                    continue
                self.uris[name, path] = uri
                self._add(name, path, ref.relative_to(self.project.path).as_posix(), "gltf")

    def _script(self, name, file, *, lua):
        entry = self.project.game.get("script")
        folder = entry.rpartition("/")[0] if isinstance(entry, str) else ""
        text = file.read_text("utf-8", errors="replace")
        last, line = 0, 1
        for match in (_LUA if lua else _CPP).finditer(text):
            value = match["text"]
            if not value:
                continue
            line += text.count("\n", last, match.start())
            last = match.start()
            if value.startswith(_PATH):
                self._add(name, f"L{line}", value, "literal")
            elif (
                lua
                and folder
                and _REQUIRE.search(text[max(0, last - 80) : last])
                and re.fullmatch(r"[A-Za-z_0-9]+(?:\.[A-Za-z_0-9]+)*", value)
            ):
                self._add(name, f"L{line}", folder + "/" + value.replace(".", "/") + ".lua", "module")

    def reachable(self, roots, *, cross_scenes=True):
        """Count a shared buffer only once. Never follow a string to disk."""
        visited, pending = set(), list(roots)
        while pending:
            source = pending.pop()
            if source in visited:
                continue
            visited.add(source)
            for target in self.forward.get(source, ()):
                if cross_scenes or target not in self.scenes:
                    pending.append(target)
        return self.assets.intersection(visited)
