"""Headless scene document shared by the browser and command-line clients."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
from typing import Any

from toolchain.assets.materials import problems as material_problems
from toolchain.build.identity import fingerprint
from toolchain.workspace.locations import linked
from toolchain.projects.project import Project, Problem, parse_object
from toolchain.projects.validate import Check, merge, vector
from . import writeback
from .transforms import world_fields, to_local

ZERO = [0, 0, 0]
DEFAULTS = {"position": ZERO, "rotation": ZERO, "scale": [1, 1, 1], "visible": True}
CAMERAS = {"camera2d": {"center": [640, 360], "zoom": 1},
           "camera3d": {"eye": [0, 4, 8], "target": [0, 1, 0], "up": [0, 1, 0], "fov": 55,
                        "height": 12, "near": .1, "far": 150, "ortho": False}}
# Scene defaults mirror the renderer for offline edits, too. A field that
# was absent in the source stays absent until its value actually changes.
ENVIRONMENT = {
    "sky": "#73abe1",
    "horizon": "#fff3de",
    "ground": "#afbad2",
    "sun": "#fff1d6",
    "ambient": "#b6cae5",
    "direction": [-0.5, 0.85, 0.45],
    "intensity": 2.2,
    "fogStart": 28,
    "fogEnd": 85,
    "shadowSize": 34,
    "shadows": True,
    "shadowCascades": 1,
    "shadowSoftness": 0,
    "exposure": 0,
    "bloom": 0.1,
    "bloomThreshold": 1,
    "vignette": 0.08,
    "saturation": 1,
    "ambientOcclusion": 0.55,
    "occlusionRadius": 0.65,
    "samples": 1,
    "fxaa": True,
    "clouds": 0,
    "cloudScale": 1,
    "cloudSpeed": 1,
    "stars": 0,
    "moon": 0,
    "nebula": 0,
    "aurora": 0,
    "shafts": 0,
    "haze": 0,
    "sunSize": 1,
    "wind": [1, 0],
}
OCEAN = {
    "deep": "#0d526b",
    "shallow": "#22bfb9",
    "foam": "#dff9ff",
    "height": 0,
    "waveHeight": 0.24,
    "waveScale": 1,
    "speed": 1,
    "clarity": 5,
    "foamWidth": 1.4,
    "reflection": 1,
}
LIGHT = {"color": "#ffffff", "intensity": 10, "range": 8, "cone": 0, "softness": 0.3}


def require(ok, message, code="invalid_edit", **info):
    if not ok:
        raise Problem(code, message, **info)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def split(path):
    require(isinstance(path, str) and path.startswith("/") and len(path) <= 1024, "需要 JSON Pointer。")
    return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")]


def valid_value(value, original):
    if isinstance(original, bool):
        return isinstance(value, bool)
    if isinstance(original, (float, int)):
        return type(value) in (int, float) and abs(value) <= 1e9
    if isinstance(original, list):
        return vector(value, len(original)) and all(abs(x) <= 1e9 for x in value)
    return isinstance(original, str) and isinstance(value, str) and len(value) <= 4096 and "\0" not in value


def material_slot(fields):
    return len(fields) == 5 and fields[0] == "entities" and fields[2:4] == ["mesh", "materials"]


def check_value(path, value, original):
    if material_slot(split(path)):
        if value is not None:
            for field, reason in material_problems(value):
                raise Problem("invalid_edit", reason, path=path, field=field)
    else:
        require(valid_value(value, original), "请检查数据类型和长度。", path=path)


@dataclass
class Action:
    label: str
    before: dict
    after: dict
    actor: str


class Document:
    def __init__(self, project: Project):
        self.project = project
        self.scene = project.game.get("scene")
        require(isinstance(self.scene, str) and self.scene.startswith("scenes/") and self.scene.endswith(".json"),
                "启动场景路径无效。", "bad_scene")
        self.files = {"game.json": project.path / "game.json", self.scene: project.path / self.scene}
        self.undo: list[Action] = []
        self.redo: list[Action] = []
        self.overrides: dict[str, Any] = {}
        self.saved_changes = []
        self.persisted = {}
        self.read()

    def read(self):
        for file in self.files.values():
            require(file.resolve().is_relative_to(self.project.path) and file.is_file() and not linked(file)
                    and file.stat().st_nlink == 1, "请选择独立工程副本。", "invalid_source", file=file.name)
        self.raw = {name: path.read_bytes() for name, path in self.files.items()}
        self.source = {name: parse_object(data, name) for name, data in self.raw.items()}
        self.first = self.source
        self.first_raw = self.raw
        self.hashes = {name: sha(data) for name, data in self.raw.items()}
        self.baseline = fingerprint(self.hashes)
        self.check(self.source)
        # No structural edits. All versions share the same stable ID-to-row map.
        self.indices = {e["id"]: i for i, e in enumerate(self.source[self.scene]["entities"])}
        self.replace({})

    def check(self, docs):
        check = Check(self.project)
        check.file = self.scene
        check.scene(docs[self.scene])
        require(not check.issues, "场景校验未通过。", "invalid_scene", issues=check.issues[:8])

    @staticmethod
    def expanded(scene):
        prefabs = scene.get("prefabs", {})
        return {obj["id"]: merge(prefabs.get(obj.get("prefab"), {}), obj) for obj in scene["entities"]}

    def fields(self, docs):
        scene = docs[self.scene]
        view = {name: merge(value, scene.get(name, {})) for name, value in CAMERAS.items()}
        if "center" not in scene.get("camera2d", {}):
            view["camera2d"]["center"] = [docs["game.json"][k] / 2 for k in ("width", "height")]
        objects = {key: {**DEFAULTS, **item} for key, item in self.expanded(scene).items()}
        for entity in objects.values():
            if "light" in entity:
                entity["light"] = {**LIGHT, **entity["light"]}
        three = "ocean" in scene or any("mesh" in e or "light" in e for e in objects.values())
        return {
            **view,
            "entities": objects,
            "config": docs["game.json"].get("config", {}),
            "environment": {**(ENVIRONMENT if three else {}), **scene.get("environment", {})},
            **({"ocean": {**OCEAN, **scene["ocean"]}} if "ocean" in scene else {}),
        }

    def target(self, path, docs, *, write=False):
        """Pointers use entity IDs, never array positions. Expand for reading, write to the instance."""
        fields = split(path)
        category = fields[0]
        scene = docs[self.scene]
        if category == "entities" and len(fields) in (3, 4, 5):
            key, name = fields[1], fields[-1]
            require(key in self.indices, "该对象由运行时生成，无法写回场景。", "generated_entity", id=key)
            obj = scene["entities"][self.indices[key]]
            prefab = scene.get("prefabs", {}).get(obj.get("prefab"), {})
            if len(fields) == 3 and name in DEFAULTS:
                return obj, name, obj.get(name, prefab.get(name, DEFAULTS[name])), self.scene
            if len(fields) == 4 and fields[2] == "light" and name in LIGHT:
                active = merge(prefab, obj).get("light")
                require(isinstance(active, dict), "只能调整已有的灯光。", path=path)
                dest = obj.setdefault("light", {}) if write else obj.get("light", {})
                return dest, name, active.get(name, LIGHT[name]), self.scene
            if material_slot(fields):
                mesh = merge(prefab, obj).get("mesh")
                require(isinstance(mesh, dict) and name and "\0" not in name, "请选择模型与材质名。", path=path)
                dest = None
                if write:
                    local = obj.setdefault("mesh", {})
                    if local.setdefault("materials", {}) is None:
                        # A null instance dictionary masks every slot. Keep
                        # the masks for names outside this edit.
                        inherited = prefab.get("mesh", {}).get("materials", {})
                        local["materials"] = {k: None for k in inherited}
                    dest = local["materials"]
                return dest, name, mesh.get("materials", {}).get(name), self.scene
        if category == "config" and len(fields) >= 2:
            obj = docs["game.json"].get("config", {})
            for name in fields[1:-1]:
                require(isinstance(obj, dict) and name in obj, "找不到配置项。")
                obj = obj[name]
            require(isinstance(obj, dict) and fields[-1] in obj, "只可修改已有参数。")
            return obj, fields[-1], obj[fields[-1]], "game.json"
        sections = {**CAMERAS, "environment": ENVIRONMENT}
        if "ocean" in scene:
            sections["ocean"] = OCEAN
        if category in sections and len(fields) == 2 and fields[1] in sections[category]:
            obj = scene.setdefault(category, {}) if write else scene.get(category, {})
            default = sections[category][fields[1]]
            if category == "camera2d" and fields[1] == "center":
                default = [docs["game.json"][k] / 2 for k in ("width", "height")]
            return obj, fields[1], obj.get(fields[1], default), self.scene
        if category == "environment" and len(fields) == 2 and fields[1] in scene.get(category, {}):
            obj = scene[category]
            return obj, fields[1], obj[fields[1]], self.scene
        raise Problem("read_only", "脚本状态、动态对象和生成资源只读。请修改来源。", path=path)

    def material(self, scene, fields, slots, value):
        """Keep inherited settings inherited. Null masks only apply to prefab instances."""
        obj = scene["entities"][self.indices[fields[1]]]
        name = fields[-1]
        prefab = scene.get("prefabs", {}).get(obj.get("prefab"), {})
        inherited = prefab.get("mesh", {}).get("materials", {}).get(name)
        if value is None:
            if inherited is None:
                slots.pop(name, None)
            else:
                slots[name] = None
        elif inherited is None:
            slots[name] = deepcopy(value)
        else:
            original = slots.get(name) or {}
            delta = {k: deepcopy(v) for k, v in value.items() if v != inherited.get(k) or v == original.get(k)}
            delta.update({k: None for k in inherited if k not in value})
            if delta:
                slots[name] = delta
            else:
                slots.pop(name, None)
        if not slots:
            obj["mesh"].pop("materials")
            if not obj["mesh"]:
                obj.pop("mesh")

    def materialize(self, overrides):
        docs = deepcopy(self.first)
        for path, value in {**self.persisted, **overrides}.items():
            if value == self.target(path, self.first)[2]:
                continue
            obj, key, original, _ = self.target(path, docs, write=True)
            check_value(path, value, original)
            fields = split(path)
            if material_slot(fields):
                self.material(docs[self.scene], fields, obj, value)
                continue
            if key == "scale" and path.startswith("/entities/"):
                require(all(abs(v) >= 1e-6 for v in value), "缩放不能为零。", path=path)
            obj[key] = deepcopy(value)
        self.check(docs)
        return docs

    def replace(self, changes):
        docs = self.materialize(changes)
        self.overrides = changes
        self.docs = docs
        self.current = self.fields(docs)
        self.content = fingerprint(docs)

    def edit(self, args, actor, *, recovery=False):
        rows = args.get("changes", [args])
        require(isinstance(rows, list) and rows and (recovery or len(rows) <= 128), "一次操作需要 1 到 128 个改动。")
        after = dict(self.overrides)
        for change in rows:
            require(isinstance(change, dict), "无效修改。")
            path = change.get("path")
            _, _, old, _ = self.target(path, self.source)
            if change.get("restore") is True:
                after.pop(path, None)
                continue
            require("value" in change, "缺少新值。", path=path)
            value = change["value"]
            check_value(path, value, old)
            space = change.get("space", args.get("space", "local"))
            require(space in ("world", "local"), "坐标系无效。")
            if space == "world":
                fields = split(path)
                require(len(fields) == 3 and fields[0] == "entities" and fields[2] in ("position", "rotation", "scale"),
                        "只有变换支持世界坐标。")
                entities = self.fields(self.materialize(after))["entities"]
                value = [round(x, 8) for x in to_local(entities, fields[1], fields[2], value)]
            if value == old:
                after.pop(path, None)
            else:
                after[path] = deepcopy(value)
        label = args.get("label", rows[0]["path"])
        self.record(after, label, actor)

    def record(self, after, label, actor):
        require(isinstance(label, str) and len(label) <= 256, "修改名称过长。")
        if after != self.overrides:
            before = self.overrides
            self.replace(after)
            self.undo.append(Action(label, before, after, actor))
            del self.undo[:-128]
            self.redo.clear()

    def travel(self, reverse):
        actions, other = (self.undo, self.redo) if reverse else (self.redo, self.undo)
        require(bool(actions), "没有可撤销或重做的修改。", "empty_history")
        self.replace(actions[-1].before if reverse else actions[-1].after)
        other.append(actions.pop())

    def diff(self):
        result = []
        for path, value in self.overrides.items():
            _, _, old, file = self.target(path, self.source)
            result.append({"path": path, "file": file, "before": old, "value": value})
        return result

    def preview(self):
        return {name: writeback.patched(raw, self.first[name], self.docs[name])
                for name, raw in self.first_raw.items()}

    def save(self, stamp, actor, studio_folder):
        after = self.preview()
        identity, receipt = writeback.commit(self, stamp, after, actor, studio_folder)
        # Rebase undo and redo onto the new disk revision. Going back across
        # a save restores inherited values as inherited, without flattening.
        def rebase(data):
            result = {}
            for path in data.keys() | self.overrides.keys():
                old = self.target(path, self.source)[2]
                value = data.get(path, old)
                if value != self.overrides.get(path, old):
                    result[path] = value
            return result

        for action in (*self.undo, *self.redo):
            action.before, action.after = rebase(action.before), rebase(action.after)
        self.persisted.update(self.overrides)
        self.saved_changes = receipt["changes"]
        self.raw = after
        self.hashes = {k: sha(b) for k, b in after.items()}
        self.source = self.docs
        self.baseline = fingerprint(self.hashes)
        self.replace({})
        return identity, receipt

    def packet(self):
        source = self.fields(self.source)
        return {"source": source, "values": self.current,
                "world": world_fields(self.current["entities"]), "originalWorld": world_fields(source["entities"]),
                "files": self.docs, "hashes": self.hashes, "content": self.content, "changes": self.diff(),
                "history": [{"label": a.label, "actor": a.actor} for a in self.undo],
                "redo": len(self.redo), "saved": self.saved_changes}
