"""Map runtime entity identities back to sparse rows in one editable scene."""

from copy import copy
from dataclasses import dataclass, replace
from hashlib import sha256

from toolchain.projects.prefabs import PrefabLibrary, flatten, instance
from toolchain.projects.project import Problem


def file_hashes(library):
    return {name: sha256(value).hexdigest() for name, value in library.files.items()}


class External:
    """Resolve just one library file without making it a scene dependency."""

    def __init__(self, project, name, file, versions=None):
        self.name, self.file = name, file
        self.library = PrefabLibrary(project)
        self.definition = {"source": file}
        self.template = self.library.resolve({name: self.definition})[name]
        self.hashes = file_hashes(self.library)
        if versions:
            for key, digest in self.hashes.items():
                if versions["resources"].get(key) != digest:
                    raise Problem("source_conflict", "预制件已在外部修改，请先刷新资源。", file=key)


@dataclass(frozen=True)
class Member:
    """An authored instance or one of its children. IDs themselves may contain slashes."""

    root: str
    name: str
    path: str
    keys: tuple[str, ...]
    inherited: dict
    file: str | None

    def local(self, rows, *, write=False):
        row = rows[self.root]
        for key in self.keys:
            row = row.setdefault(key, {}) if write else row.get(key, {})
        return row

    def summary(self):
        result = {"root": self.root, "name": self.name, "path": self.path}
        if self.file:
            result["file"] = self.file
        return result


class Instances:
    """Only the project resolver reads external files. Never serialize expanded copies."""

    def __init__(self, library, scene):
        self.library = library
        self.definitions = dict(scene.get("prefabs", {}))
        self.templates = library.resolve(self.definitions)
        self.hashes = file_hashes(library)
        self.dependencies = {}
        self.variants = {}
        # Kept across removals so an undo can address the same original member.
        self.members: dict[str, Member] = {}

    def include(self, external):
        name = external.name
        if name in self.definitions and self.definitions[name] != external.definition:
            raise Problem("duplicate_prefab", "此名称已用于其他预制件。", name=name)
        self.definitions[name] = external.definition
        self.templates[name] = external.template
        self.dependencies[name] = external.hashes
        self.library.files.update(external.library.files)
        self.library.documents.update(external.library.documents)

    def alternate(self, external):
        """Keep both revisions available to the saved view, the draft and undo."""
        name = external.name
        original = self.definitions[name]
        if set(original) != {"source"} or any(t.get("children") for t in (self.templates[name], external.template)):
            raise Problem("prefab_shape", "只能切换不含子项的独立预制件。", name=name)
        for path, raw in external.library.files.items():
            if self.library.files.get(path, raw) != raw:
                raise Problem("source_conflict", "预制件已在外部修改，请先刷新资源。", file=path)
        choices = self.variants.setdefault(name, {original["source"]: self.templates[name]})
        choices[external.file] = external.template
        self.dependencies.setdefault(name, {}).update(external.hashes)
        self.library.files.update(external.library.files)
        self.library.documents.update(external.library.documents)

    def for_scene(self, scene):
        """Resolve the same sparse instance against a specific document revision."""
        if not self.variants:
            return self
        changed = {}
        for name, choices in self.variants.items():
            definition = scene.get("prefabs", {}).get(name)
            if definition is not None and definition != self.definitions[name]:
                if set(definition) != {"source"} or definition["source"] not in choices:
                    raise Problem("prefab_shape", "未登记的预制件来源。", name=name)
                changed[name] = definition
        if not changed:
            return self
        view = copy(self)
        view.definitions = {**self.definitions, **changed}
        view.templates = {**self.templates, **{k: self.variants[k][v["source"]] for k, v in changed.items()}}
        view.members = {
            key: replace(item, file=changed[item.name]["source"], inherited=view.templates[item.name])
            if item.name in changed
            else item
            for key, item in self.members.items()
        }
        return view

    def track(self, scene):
        # Retain dependencies after undo, so a changed source cannot silently
        # redefine a redo. Merely browsing the palette never adds one.
        for key in scene.get("prefabs", {}):
            self.hashes.update(self.dependencies.get(key, {}))

    def expand(self, rows, *, remember=False):
        result = {}
        for row in rows:
            name = row.get("prefab")
            for path, entity in flatten(instance(self.templates, row)):
                key = entity["id"]
                result[key] = entity
                if remember and name and key not in self.members:
                    keys = tuple(p.replace("~1", "/").replace("~0", "~") for p in path.split("/")[1:])
                    inherited = self.templates[name]
                    for part in keys:
                        inherited = inherited[part]
                    self.members[key] = Member(
                        row["id"], name, path, keys, inherited, self.definitions[name].get("source")
                    )
        return result

    def owner(self, key):
        link = self.members.get(key)
        return link.root if link else key

    def summary(self, entities):
        return {key: self.members[key].summary() for key in entities if key in self.members}
