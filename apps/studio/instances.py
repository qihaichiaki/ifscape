"""Map runtime entity identities back to sparse rows in one editable scene."""

from dataclasses import dataclass
from hashlib import sha256

from toolchain.projects.prefabs import flatten, instance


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
        self.definitions = scene.get("prefabs", {})
        self.templates = library.resolve(self.definitions)
        self.hashes = {name: sha256(value).hexdigest() for name, value in library.files.items()}
        # Kept across removals so an undo can address the same original member.
        self.members: dict[str, Member] = {}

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
