"""Match the engine's default-scene glTF subtree filters without loading geometry."""

from __future__ import annotations

from collections import defaultdict
import re

from toolchain.projects.project import Problem


def fail(message):
    raise Problem("model_node", message, path="/nodes")


def indexed(key):
    return re.fullmatch(r"#[0-9]+", key) is not None


class Layout:
    def __init__(self, data):
        nodes = self.nodes = data.get("nodes", [])
        if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
            fail("Expected a glTF node array")
        self.names = defaultdict(list)
        self.parent = [None] * len(nodes)
        for i, node in enumerate(nodes):
            name = node.get("name", "")
            if not isinstance(name, str):
                fail(f"Expected a string name for node #{i}")
            if name:
                self.names[name].append(i)
            children = node.get("children", [])
            if not isinstance(children, list):
                fail(f"Expected an array of children for node #{i}")
            for child in children:
                if type(child) is not int or not 0 <= child < len(nodes) or self.parent[child] is not None:
                    fail(f"Expected a tree of children under node #{i}")
                self.parent[child] = i
        scenes = data.get("scenes", [])
        if scenes:
            scene = data.get("scene", 0)
            if (
                not isinstance(scenes, list)
                or type(scene) is not int
                or not 0 <= scene < len(scenes)
                or not isinstance(scenes[scene], dict)
            ):
                fail("Expected a valid default glTF scene")
            roots = scenes[scene].get("nodes", [])
        else:
            roots = [i for i, p in enumerate(self.parent) if p is None]
        if not isinstance(roots, list) or any(
            type(i) is not int or not 0 <= i < len(nodes) or self.parent[i] is not None for i in roots
        ):
            fail("Expected root indices in the default glTF scene")
        self.order = list(roots)
        self.active = set()
        for i in self.order:
            if i in self.active:
                fail("Duplicate glTF node in the default scene")
            self.active.add(i)
            self.order.extend(nodes[i].get("children", []))
        if not scenes and len(self.order) != len(nodes):
            fail("Found a cycle in the glTF node hierarchy")

    def resolve(self, key):
        if indexed(key):
            digits = key[1:].lstrip("0") or "0"
            if len(digits) > 16:
                fail(f"glTF node index out of range {key!r}")
            i = int(digits)
        else:
            matches = self.names.get(key, [])
            if not matches:
                fail(f"Missing glTF node {key!r}")
            if len(matches) > 1:
                fail(f"Ambiguous glTF node {key!r}. Use #index")
            i = matches[0]
        if i not in self.active:
            fail(f"Node {key!r} is outside the default glTF scene")
        return i

    def select(self, rules):
        entries = {}
        for key, visible in rules.items():
            if key == "*":
                continue
            i = self.resolve(key)
            if i in entries:
                fail(f"Multiple visibility rules for glTF node {key!r}")
            entries[i] = visible
        default = rules.get("*", True)
        for i in self.order:
            entries.setdefault(i, entries.get(self.parent[i], default))
        return {i for i, visible in entries.items() if visible}

    def describe(self):
        counts = [int("mesh" in n) for n in self.nodes]
        for i in reversed(self.order):
            parent = self.parent[i]
            if parent is not None:
                counts[parent] += counts[i]
        details = []
        for i in self.order:
            node = self.nodes[i]
            name = node.get("name", "")
            unique = name and name != "*" and not name.startswith("#") and len(self.names[name]) == 1
            row = {
                "index": i,
                "name": name,
                "selector": name if unique else f"#{i}",
                "parent": self.parent[i],
                "subtreeMeshes": counts[i],
            }
            for key in ("mesh", "skin"):
                if key in node:
                    row[key] = node[key]
            details.append(row)
        return details
