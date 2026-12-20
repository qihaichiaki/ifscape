"""Headless scene document shared by the browser and command-line clients."""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import dataclass
import hashlib
from typing import Any

from toolchain.assets.materials import problems as material_problems
from toolchain.assets.model_nodes import Layout
from toolchain.assets.models import _metadata
from toolchain.build.identity import fingerprint, identify
from toolchain.workspace.locations import linked
from toolchain.projects.project import Project, Problem, parse_object
from toolchain.projects.prefabs import PrefabLibrary, flatten, pointer, source_path
from toolchain.projects.validate import COLOR, Check, merge, vector
from . import joint_transform, writeback
from .bounds import model_info
from .instances import External, Instances
from .partitions import SceneIndex
from .transforms import local_batch, world_fields

ZERO = [0, 0, 0]
DEFAULTS = {"position": ZERO, "rotation": ZERO, "scale": [1, 1, 1], "visible": True}
CAMERAS = {
    "camera2d": {"center": [640, 360], "zoom": 1},
    "camera3d": {
        "eye": [0, 4, 8],
        "target": [0, 1, 0],
        "up": [0, 1, 0],
        "fov": 55,
        "height": 12,
        "near": 0.1,
        "far": 150,
        "ortho": False,
        "focus": 0,
        "aperture": 0,
        "focusRadius": 0,
        "shutter": 0,
    },
}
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
    "shadowCache": True,
    "shadowCascades": 1,
    "shadowSoftness": 0,
    "pointShadowLimit": 4,
    "exposure": 0,
    "filmic": False,
    "warmth": 0,
    "tint": 0,
    "contrast": 1,
    "look": "",
    "lookStrength": 1,
    "bloom": 0.1,
    "bloomThreshold": 1,
    "vignette": 0.08,
    "saturation": 1,
    "ambientOcclusion": 0.55,
    "horizonOcclusion": False,
    "adaptiveRays": False,
    "occlusionRadius": 0.65,
    "samples": 1,
    "fxaa": True,
    "renderScale": 1.0,
    "temporalAA": False,
    "temporalSharpness": 0.18,
    "clouds": 0,
    "cloudBands": 0,
    "rampPhase": 0,
    "cloudShade": [0.64, 0.76, 0.96, 1],
    "cloudScale": 1,
    "cloudSpeed": 1,
    "stars": 0,
    "moon": 0,
    "nebula": 0,
    "aurora": 0,
    "shafts": 0,
    "haze": 0,
    "mistColor": "#a8b6cf",
    "mistDensity": 0,
    "mistHeight": 0,
    "mistHalfHeight": 6,
    "mistSun": 0.12,
    "sunSize": 1,
    "wind": [1, 0],
    "ibl": "",
    "iblIntensity": 1,
    "iblRotation": 0,
    "iblBackground": 0,
    "irradiance": "",
    "diffuseGI": False,
    "caustics": False,
    "atmosphere": False,
    "irradianceIntensity": 1,
    "irradianceBlend": 1,
    "irradianceBias": 0.06,
    "mirrorPoint": [0, 0, 0],
    "mirrorNormal": [0, 1, 0],
    "mirrorScale": 0,
    "reflections": 0,
    "reflectionDistance": 35,
    "reflectionThickness": 0.15,
    "reflectionRoughness": 0.56,
}
OCEAN = {
    "deep": "#0d526b",
    "shallow": "#22bfb9",
    "foam": "#dff9ff",
    "height": 0,
    "waveHeight": 0.24,
    "waveScale": 1,
    "waveBands": 0,
    "speed": 1,
    "clarity": 5,
    "foamWidth": 1.4,
    "reflection": 1,
}
LIGHT = {
    "color": "#ffffff",
    "intensity": 10,
    "range": 8,
    "cone": 0,
    "softness": 0.3,
    "shadows": False,
    "cookie": "",
    "priority": 0,
    "scatter": 0,
    "sourceRadius": 0,
}
PROBE = {"map": "", "size": [10, 10, 10], "intensity": 1, "fade": 1, "projected": True, "priority": 0}
VOLUMES = {"light": LIGHT, "probe": PROBE}
ANIMATION = {
    "animation": "",
    "time": 0,
    "speed": 1,
    "loop": True,
    "blendAnimation": "",
    "blendTime": 0,
    "blendSpeed": 1,
    "blendLoop": True,
    "blendWeight": 0,
    "fadeSeconds": 0,
}
COMPONENTS = {**VOLUMES, "mesh": ANIMATION}
BODY = {
    "type": "static",
    "shape": "box",
    "model": "",
    "size": [1, 1, 1],
    "offset": ZERO,
    "localOffset": ZERO,
    "velocity": ZERO,
    "angularVelocity": ZERO,
    "linearDamping": 0,
    "angularDamping": 0,
    "friction": 0.2,
    "restitution": 0,
    "density": 1,
    "lockRotation": True,
    "gravity": True,
    "sensor": False,
    "category": 1,
    "mask": 65535,
}


def require(ok, message, code="invalid_edit", **info):
    if not ok:
        raise Problem(code, message, **info)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def split(path):
    require(isinstance(path, str) and path.startswith("/") and len(path) <= 1024, "需要 JSON Pointer。")
    return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")]


def entity_path(key):
    return "/entities/" + key.replace("~", "~0").replace("/", "~1")


def stage3d(scene, entities):
    # A scene under construction may only have a camera or a prefab.
    # Purely scripted and unqualified empty scenes retain the 2D default.
    env = scene.get("environment", {})
    if isinstance(env.get("atmosphere"), dict) or any(
        env.get(k) for k in ("ibl", "irradiance", "diffuseGI", "caustics")
    ):
        return True
    return any(k in scene for k in ("camera3d", "ocean", "gravity3d", "partition")) or any(
        any(key in e for key in ("mesh", "probe", "light", "body3d", "decal", "particles3d"))
        for e in (*entities.values(), *scene.get("prefabs", {}).values())
    )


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


def body_slot(fields):
    return len(fields) == 3 and fields[0] == "entities" and fields[2] == "body3d"


def cloth_colliders(fields):
    return fields[0] == "entities" and fields[2:-1] == ["mesh", "cloth"] and fields[-1] in ("capsules", "hulls")


def body_fields(row):
    data = row.get("body3d")
    return {k: v for k, v in data.items() if k in BODY} if data is not None else None


def check_flags(value, equivalent, path):
    """Python considers True == 1 and False == 0 even inside JSON arrays."""
    if value is equivalent:
        return
    if isinstance(value, dict):
        for key, part in value.items():
            check_flags(part, equivalent[key], path + "/" + pointer(key))
    elif isinstance(value, list):
        for index, part in enumerate(value):
            check_flags(part, equivalent[index], f"{path}/{index}")
    else:
        require(isinstance(value, bool) == isinstance(equivalent, bool), "请区分开关和数值。", path=path)


def check_value(path, value, original):
    fields = split(path)
    if fields == ["environment", "renderScale"]:
        require(type(value) in (int, float) and 0.5 <= value <= 1, "渲染比例须为 0.5 到 1 之间的数值。", path=path)
    elif fields == ["environment", "caustics"]:
        from .caustics import validate

        validate(value)
    elif fields == ["environment", "atmosphere"]:
        # Check.view validates the sparse member names and numeric ranges.
        require(
            value is False or value is None or isinstance(value, dict),
            "物理大气需要参数对象，关闭请用 false。",
            path=path,
        )
    elif (
        len(fields) == 2
        and fields[0] == "environment"
        and fields[1] in ("sun", "ground", "sky", "horizon", "ambient", "mistColor")
    ):
        require(
            vector(value, 4) or isinstance(value, str) and COLOR.fullmatch(value),
            "请用十六进制颜色或 RGBA 数组。",
            path=path,
        )
    elif fields == ["environment", "diffuseGI"]:
        require(
            value is None
            or value is False
            or isinstance(value, dict)
            and value.keys() <= {"grid", "at", "spacing", "response", "scroll", "period"},
            "实时光场需要 at、grid、spacing，可选 response、scroll 和 period，关闭请用 false。",
            path=path,
        )
        if isinstance(value, dict):
            require(
                value.get("scroll", "fixed") in ("fixed", "xz", "xyz"),
                "光场跟随方式须为 fixed、xz 或 xyz。",
                path=path + "/scroll",
            )
            period = value.get("period", 1)
            require(type(period) is int and 1 <= period <= 8, "光场轮换周期须为 1～8 的整数。", path=path + "/period")
    elif fields == ["partition"]:
        require(value is None or isinstance(value, dict), "请提供分区对象或 null。", path=path)
    elif fields == ["joints3d"]:
        require(
            value is None or isinstance(value, list) and all(isinstance(v, dict) for v in value),
            "请提供三维关节数组或 null。",
            path=path,
        )
    elif cloth_colliders(fields) and fields[-1] == "hulls":
        require(
            isinstance(value, list) and len(value) <= 16 and all(isinstance(group, list) for group in value),
            "请提供 0～16 组蒙皮凸体。",
            path=path,
        )
    elif cloth_colliders(fields):
        require(
            isinstance(value, list) and len(value) <= 32 and all(isinstance(item, dict) for item in value),
            "请提供 0～32 个碰撞胶囊。",
            path=path,
        )
    elif body_slot(fields):
        if value is None:
            return
        require(isinstance(value, dict) and value.keys() <= BODY.keys(), "请提供三维刚体属性或 null。", path=path)
        for k, v in value.items():
            require(
                valid_value(v, BODY[k]) and (k not in ("mask", "category") or type(v) is int),
                "请检查刚体属性类型和数值。",
                path=path,
                field=k,
            )
    elif material_slot(fields):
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
    selection: tuple[list[str], list[str]] | None = None


@dataclass(frozen=True)
class Addition:
    row: dict
    # A saved removal undone just before a restart must not silently put
    # the restored row at the end of the file on journal recovery.
    before_id: str | None = None


class SceneCheck(Check):
    """Reuse verified partition summaries across draft edits."""

    def __init__(self, project, scene_index=None, *, pending_instance=None):
        super().__init__(project)
        self.scene_index = scene_index
        self.pending_instance = pending_instance
        self.rigs = {}
        self.has_colliders = False

    def attachment(self, path, obj, mesh):
        count = len(self.issues)
        super().attachment(path, obj, mesh)
        if count != len(self.issues) or not isinstance(obj["parentNode"], str) or obj["parentNode"] == "*":
            return
        if not isinstance(mesh, dict) or not isinstance(mesh.get("model"), str):
            return
        self.rig_node(path + "/parentNode", obj["parentNode"], mesh["model"])

    def rig_node(self, path, node, model):
        # The full project validator applies deferred node selections while
        # checking assets. A scene-only draft must validate its sockets too.
        try:
            if model not in self.rigs:
                count = len(self.issues)
                self.reference(path, model)
                if count != len(self.issues):
                    return
                file = self.rules.guard_project(self.project.path / model)
                self.rigs[model] = Layout(_metadata(file)[0])
            self.rigs[model].resolve(node)
        except (OSError, Problem) as error:
            self.issue(path, f"{model}: {error}")

    def cloth(self, path, mesh):
        super().cloth(path, mesh)
        data = mesh["cloth"]
        if path.startswith("/entities/") and isinstance(data, dict) and (data.get("capsules") or data.get("hulls")):
            self.has_colliders = True

    def collider_nodes(self, scene, library):
        # A cloth can use its parent's bones even if its own pivot is
        # attached to the parent root. Unplaced prefabs have no parent yet.
        if self.issues or not self.has_colliders:
            return
        entities = Instances(library, scene).expand(scene["entities"])
        for key, obj in entities.items():
            settings = (obj.get("mesh") or {}).get("cloth")
            if not settings:
                continue
            parent = entities.get(obj.get("parent"), {}).get("mesh") or {}
            model = parent.get("model")
            for i, group in enumerate(settings.get("hulls", [])):
                path = f"{entity_path(key)}/mesh/cloth/hulls/{i}"
                if not model or model.startswith("@") or parent.get("instances") or parent.get("cloth"):
                    self.issue(path, "蒙皮凸体需要带 glTF 角色模型的父对象。")
                    continue
                for k, node in enumerate(group):
                    self.rig_node(f"{path}/{k}", node, model)
            for i, cap in enumerate(settings.get("capsules", [])):
                for field in ("nodeA", "nodeB"):
                    if not (node := cap.get(field)):
                        continue
                    path = f"{entity_path(key)}/mesh/cloth/capsules/{i}/{field}"
                    if not model or model.startswith("@") or parent.get("instances"):
                        self.issue(path, "骨骼端点需要带 glTF 模型的父对象。")
                    else:
                        self.rig_node(path, node, model)

    def has_partition(self, name):
        if self.scene_index:
            return self.scene_index.get(name) is not None
        return super().has_partition(name)

    def reference(self, path, name, prefix="assets/"):
        if prefix == "scenes/" and self.scene_index and isinstance(name, str) and name in self.scene_index.cache:
            return
        super().reference(path, name, prefix)

    def instances(self, path, mesh, *, planned=False):
        proposed = self.pending_instance is not None and mesh.get("instances") == self.pending_instance
        super().instances(path, mesh, planned=planned or proposed)


class Document:
    def __init__(self, project: Project, scene=None, *, scene_index=None):
        self.project = project
        self.scene_index = scene_index
        self.scene = project.game.get("scene") if scene is None else scene
        require(
            isinstance(self.scene, str)
            and self.scene.startswith("scenes/")
            and self.scene.endswith(".json")
            and not any(ch in self.scene for ch in ("\\", ":", "\0"))
            and not any(part in ("", ".", "..") for part in self.scene.split("/")),
            "场景路径无效。",
            "bad_scene",
        )
        self.files = {"game.json": project.path / "game.json", self.scene: project.path / self.scene}
        self.undo: list[Action] = []
        self.redo: list[Action] = []
        self.overrides: dict[str, Any] = {}
        self.saved_changes = []
        self.sampler = None
        self.linked = ()
        self.persisted = {}
        self.read()

    def read(self):
        for file in self.files.values():
            require(
                file.resolve() == file and file.is_file() and not linked(file) and file.stat().st_nlink == 1,
                "请选择独立工程副本。",
                "invalid_source",
                file=file.name,
            )
        self.raw = {name: path.read_bytes() for name, path in self.files.items()}
        self.source = {name: parse_object(data, name) for name, data in self.raw.items()}
        self.first = self.source
        self.first_raw = self.raw
        self.hashes = {name: sha(data) for name, data in self.raw.items()}
        self.library = PrefabLibrary(self.project)
        self.check(self.source)
        self.instances = Instances(self.library, self.source[self.scene])
        self.baseline = fingerprint(self.source_hashes)
        # Histories reference immutable initial rows by ID. A newly introduced
        # ID keeps its creation defaults even across deletions, saves and undo.
        self.source_rows = self.index(self.source)
        self.row_offsets = writeback.RowOffsets(self.first_raw[self.scene]) if len(self.source_rows) >= 256 else None
        self.origins = dict(self.source_rows)
        self.initial_ids = tuple(self.source_rows)
        scene = self.source[self.scene]
        templates = (entity for row in self.instances.templates.values() for _, entity in flatten(row))
        self.three = stage3d(scene, self.expanded(scene)) or any(
            any(key in entity for key in ("mesh", "light", "probe", "body3d", "decal", "particles3d"))
            for entity in templates
        )
        # The bytes above have already been parsed and checked. As after a
        # save, the active document can share this immutable source until an
        # edit materializes a new version.
        self._install({}, self.source)

    @property
    def source_hashes(self):
        return {**self.hashes, **self.instances.hashes}

    def sources_match(self, versions):
        return all(versions["resources"].get(k) == v for k, v in self.source_hashes.items())

    def index(self, docs):
        return {obj["id"]: obj for obj in docs[self.scene]["entities"]}

    def fork(self, index):
        # Rows and action snapshots are immutable. Only the registries that
        # record() appends to must be private to a staged resource candidate.
        doc = copy(self)
        doc.origins, doc.undo, doc.redo = self.origins.copy(), self.undo.copy(), self.redo.copy()
        doc.instances = copy(self.instances)
        doc.instances.members = self.instances.members.copy()
        doc.instances.hashes = self.instances.hashes.copy()
        doc.scene_index = index
        return doc

    def check(self, docs, *, scene_index=None, verified_assets=None, library=None):
        index = scene_index or self.scene_index
        check = SceneCheck(self.project, index, pending_instance=getattr(self, "pending_instance", None))
        if pending := getattr(self, "pending_material", None):
            check.material_documents[pending[0]] = pending[1]
        check.asset_names = verified_assets
        check.file = self.scene
        check.scene(docs[self.scene], library=library or self.library)
        check.collider_nodes(docs[self.scene], library or self.library)
        require(not check.issues, "场景校验未通过。", "invalid_scene", issues=check.issues[:8])
        if "partition" in docs[self.scene] and "partition" not in self.source[self.scene]:
            (index or SceneIndex(self.project, identify(self.project))).check_root(self.scene)

    def expanded(self, scene, *, remember=False):
        view = self.instances.for_scene(scene)
        result = view.expand(scene["entities"], remember=remember)
        if remember:
            self.instances = view
        return result

    def fields(self, docs, *, remember=False):
        scene = docs[self.scene]
        view = {name: merge(value, scene.get(name, {})) for name, value in CAMERAS.items()}
        if "center" not in scene.get("camera2d", {}):
            view["camera2d"]["center"] = [docs["game.json"][k] / 2 for k in ("width", "height")]
        objects = {key: {**DEFAULTS, **item} for key, item in self.expanded(scene, remember=remember).items()}
        sockets = []
        for key, entity in objects.items():
            entity.pop("parentNodeFrame", None)
            if entity.get("parentNode"):
                sockets.append(key)
            for section, defaults in VOLUMES.items():
                if section in entity:
                    entity[section] = {**defaults, **entity[section]}
        if remember:
            self.linked = tuple(sockets)
        if self.sampler and sockets:
            self.sampler.fill(objects, sockets)
        three = self.three
        return {
            **view,
            "entities": objects,
            "config": docs["game.json"].get("config", {}),
            "environment": {**(ENVIRONMENT if three else {}), **scene.get("environment", {})},
            **({"ocean": {**OCEAN, **scene["ocean"]}} if "ocean" in scene else {}),
        }

    def target(self, path, docs, rows, *, write=False, instances=None):
        """Pointers use entity IDs, never array positions. Expand for reading, write to the instance."""
        fields = split(path)
        category = fields[0]
        scene = docs[self.scene]
        if fields in (["partition"], ["joints3d"]):
            require(self.three, "请选择三维场景。", path=path)
            return scene, category, scene.get(category), self.scene
        if category == "entities" and len(fields) in (3, 4, 5):
            key, name = fields[1], fields[-1]
            member = (instances or self.instances.for_scene(scene)).members.get(key)
            require(self.instances.owner(key) in rows, "该对象由运行时生成，无法写回场景。", "generated_entity", id=key)
            obj = member.local(rows, write=write) if member else rows[key]
            prefab = member.inherited if member else {}
            if len(fields) == 3 and name in ("parent", "parentNode") and not (member and member.path):
                return obj, name, obj.get(name, prefab.get(name, "")), self.scene
            if len(fields) == 3 and name in DEFAULTS:
                return obj, name, obj.get(name, prefab.get(name, DEFAULTS[name])), self.scene
            if body_slot(fields):
                require(not member or not member.path, "刚体只能挂在预制件根对象。", "prefab_member", id=key)
                require(self.three, "请选择三维场景。", path=path)
                return obj, name, body_fields(merge(prefab, obj)), self.scene
            section = fields[2]
            if cloth_colliders(fields):
                active = (merge(prefab, obj).get("mesh") or {}).get("cloth")
                require(isinstance(active, dict), "请选择启用布料的对象。", path=path)
                dest = obj.setdefault("mesh", {}).setdefault("cloth", {}) if write else None
                return dest, name, active.get(name, []), self.scene
            if fields[2:] == ["mesh", "model"]:
                active = merge(prefab, obj).get("mesh")
                require(isinstance(active, dict) and "model" in active, "请选择带模型的对象。", path=path)
                dest = obj.setdefault(section, {}) if write else obj.get(section, {})
                return dest, name, active[name], self.scene
            if fields[2:] == ["mesh", "instances"] and not member and (obj.get("mesh") or {}).get("instances"):
                return obj["mesh"], name, obj["mesh"][name], self.scene
            if len(fields) == 4 and name in COMPONENTS.get(section, {}):
                active = merge(prefab, obj).get(section)
                require(isinstance(active, dict), "只能调整已有组件。", path=path)
                dest = obj.setdefault(section, {}) if write else obj.get(section, {})
                return dest, name, active.get(name, COMPONENTS[section][name]), self.scene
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

    def material(self, rows, fields, slots, value, instances):
        """Keep inherited settings inherited. Null masks only apply to prefab instances."""
        name = fields[-1]
        member = instances.members.get(fields[1])
        obj = member.local(rows) if member else rows[fields[1]]
        prefab = member.inherited if member else {}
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

    def body(self, row, before, value):
        """Change only known fields. Keep custom metadata and unrelated prefab masks intact."""
        inherited = self.instances.templates.get(row.get("prefab"), {}).get("body3d")
        if value is None:
            if inherited is None:
                row.pop("body3d", None)
            else:
                row["body3d"] = None
            return
        local = row.get("body3d") or {}
        for name in BODY:
            if (before or {}).get(name) == value.get(name) and before is not None:
                continue
            if (inherited or {}).get(name) == value.get(name):
                local.pop(name, None)
            else:
                local[name] = deepcopy(value.get(name))
        if local or inherited is None:
            row["body3d"] = local
        else:
            row.pop("body3d", None)

    def materialize(self, patch, *, scene_index=None):
        # Unchanged authored rows are immutable. Preserve key order in the
        # surrounding documents and detach the owner of each edited leaf,
        # including an override nested inside a prefab instance.
        header = {k: [] if k == "entities" else v for k, v in self.first[self.scene].items()}
        docs = deepcopy({**self.first, self.scene: header})
        rows = self.index(self.first)
        writable = set()
        leaves = []
        insertions = {}
        # Construct the complete row set before touching a single field. A
        # prefab instance stays a sparse instance, including any null masks.
        for path, value in patch.items():
            fields = split(path)
            if len(fields) == 2 and fields[0] == "prefabs":
                definitions = docs[self.scene].setdefault("prefabs", {})
                if value is None:
                    definitions.pop(fields[1])
                else:
                    definitions[fields[1]] = deepcopy(value)
            elif len(fields) == 2 and fields[0] == "entities":
                key = fields[1]
                if value is None:
                    rows.pop(key)
                else:
                    rows[key] = deepcopy(value.row)
                    if value.before_id is not None:
                        insertions.setdefault(value.before_id, []).append(key)
            else:
                leaves.append((path, fields, value))
                if len(fields) > 2 and fields[0] == "entities":
                    writable.add(self.instances.owner(fields[1]))
        for key in writable:
            if key in rows:
                rows[key] = deepcopy(rows[key])
        if insertions:
            ordered = {}
            for key in self.initial_ids:
                for new in insertions.get(key, ()):
                    ordered[new] = rows.pop(new)
                if key in rows:
                    ordered[key] = rows.pop(key)
            rows = {**ordered, **rows}
        scene = docs[self.scene]
        scene["entities"] = list(rows.values())
        instances = self.instances.for_scene(scene)
        for path, fields, value in leaves:
            obj, key, original, _ = self.target(path, docs, rows, write=True, instances=instances)
            check_value(path, value, original)
            if fields in (["partition"], ["joints3d"]) and value is None:
                obj.pop(key, None)
                continue
            if fields[0] == "entities" and fields[2:] in (["parent"], ["parentNode"]) and not value:
                member = self.instances.members.get(fields[1])
                # A prefab can specify a parent at its root. Explicitly
                # mask that link when detaching, otherwise omit the key.
                if member and member.inherited.get(key):
                    obj[key] = ""
                else:
                    obj.pop(key, None)
                continue
            if material_slot(fields):
                self.material(rows, fields, obj, value, instances)
                continue
            if body_slot(fields):
                self.body(obj, original, value)
                continue
            if key == "scale" and path.startswith("/entities/"):
                require(all(abs(v) >= 1e-6 for v in value), "缩放不能为零。", path=path)
            obj[key] = deepcopy(value)
        self.check(docs, scene_index=scene_index)
        return docs

    def differences(self, patch, docs, rows):
        """One whole row per addition/removal. Keep leaf diffs for existing IDs."""
        saved = self.instances.for_scene(self.source[self.scene])
        missing = object()
        result = []
        anchors = None
        added = {}
        for path in {**patch, **self.persisted}:
            if patch.get(path, missing) == self.persisted.get(path, missing):
                continue
            fields = split(path)
            if fields[0] == "prefabs":
                result.append(
                    {
                        "path": path,
                        "file": self.scene,
                        "before": self.source[self.scene].get("prefabs", {}).get(fields[1]),
                        "value": docs[self.scene].get("prefabs", {}).get(fields[1]),
                    }
                )
                continue
            if fields[0] == "entities":
                key = fields[1]
                if len(fields) == 2:
                    if anchors is None:
                        before, _ = writeback.insertions(self.source_rows, rows)
                        anchors = {new: anchor for anchor, keys in before.items() for new in keys}
                    row = {
                        "path": path,
                        "file": self.scene,
                        "before": self.source_rows.get(key),
                        "value": rows.get(key),
                    }
                    if key in anchors:
                        row["beforeId"] = anchors[key]
                    if key in rows:
                        added[key] = row
                    else:
                        result.append(row)
                    continue
                owner = self.instances.owner(key)
                if owner not in rows or owner not in self.source_rows:
                    continue
            _, _, old, file = self.target(path, self.source, self.source_rows, instances=saved)
            value = self.target(path, docs, rows)[2]
            result.append({"path": path, "file": file, "before": old, "value": value})
        return [added[key] for key in rows if key in added] + result if added else result

    def replace(self, patch):
        if patch:
            docs = self.materialize(patch)
        else:
            # Undo still needs to check current dependencies.
            docs = self.first
            self.check(docs)
        self._install(patch, docs)

    def _install(self, patch, docs):
        rows = self.source_rows if docs is self.source else self.index(docs)
        current = self.fields(docs, remember=True)
        content = fingerprint(docs)
        changes = self.differences(patch, docs, rows)
        self.instances.track(docs[self.scene])
        for key in rows.keys() - self.origins.keys():
            self.origins[key] = patch[entity_path(key)].row
        self.patch = patch
        self.rows = rows
        self.changes = changes
        self.overrides = {r["path"]: r["value"] for r in changes}
        self.docs = docs
        self.current = current
        self.content = content

    def composed(self, additions, removals, declarations=None, joint_additions=None):
        """Accept validated placement rows or removals. Never replace a row in place."""
        after = dict(self.patch)
        for name, definition in (declarations or {}).items():
            after["/prefabs/" + pointer(name)] = definition
        for key in removals:
            if key not in self.rows and self.instances.owner(key) in removals:
                continue
            require(key in self.rows, "只能移除已有的场景对象。", "unknown_entity", id=key)
            root = entity_path(key)
            after = {
                path: value
                for path, value in after.items()
                if not (
                    path.startswith("/entities/")
                    and len(parts := split(path)) > 2
                    and self.instances.owner(parts[1]) == key
                )
            }
            if root in after:
                del after[root]  # Unmake an addition from this session.
            else:
                after[root] = None
        for row in additions:
            key = row.get("id")
            require(isinstance(key, str) and key, "场景对象缺少 ID。")
            root = entity_path(key)
            require(key not in self.origins and root not in after, "此 ID 已在使用。", "duplicate_id", id=key)
            after[root] = Addition(deepcopy(row))
        joints = self.docs[self.scene].get("joints3d", [])
        if joint_additions or removals and joints:
            excluded = set(removals)
            rows = [row for row in joints if row["a"] not in excluded and row["b"] not in excluded]
            rows.extend(deepcopy(joint_additions or []))
            if rows != joints:
                joint_transform.stage(self, after, rows)
        return after

    def edit(self, args, actor, *, recovery=False):
        rows = args.get("changes", [args])
        require(isinstance(rows, list) and rows and (recovery or len(rows) <= 128), "一次操作需要 1 到 128 个改动。")
        after = dict(self.patch)
        clips = {}
        bindings = self.instances
        # Journal entries are leaf diffs and need not be ordered by dependency.
        # Validate clips on the final model rather than on its saved predecessor.
        restored_models = (
            {
                row["path"]: row.get("value")
                for row in rows
                if isinstance(row, dict) and isinstance(row.get("path"), str) and row["path"].endswith("/mesh/model")
            }
            if recovery
            else {}
        )
        targets = {}
        transforms = {}
        if recovery:
            # A journal can contain leaf edits before the actor replacement.
            # Validate those edits against the restored source, not the saved rig.
            from . import actor_binding

            for change in rows:
                if not isinstance(change, dict) or change.get("path") != actor_binding.SLOT:
                    continue
                definition = change.get("value")
                if isinstance(definition, dict) and change.get("before") is not None:
                    require(set(definition) == {"source"}, "角色来源记录无效。")
                    item = actor_binding.candidate(self, definition["source"], restoring=True)
                    self.instances.alternate(item)
                    bindings = self.instances.for_scene({"prefabs": {"actor": definition}})
                    restored_models.setdefault("/entities/actor/mesh/model", item.template["mesh"]["model"])
        for change in rows:
            require(isinstance(change, dict), "无效修改。")
            path = change.get("path")
            fields = split(path)
            if not recovery and fields[0] == "entities" and fields[2:] in (["parent"], ["parentNode"]):
                raise Problem("read_only", "请通过 compose.reparent 挂接，保留当前世界姿态。", path=path)
            if not recovery and fields[0] == "entities" and fields[2:] == ["mesh", "instances"]:
                raise Problem("read_only", "请通过重绘散布组替换实例资源。", path=path)
            if not recovery and fields[0] == "entities" and fields[2:] == ["mesh", "model"]:
                raise Problem("read_only", "请先用 plan.replace 检查模型依赖，再通过 compose.replace 试换。", path=path)
            if "file" in change:
                expected = "game.json" if fields[0] == "config" else self.scene
                require(change["file"] == expected, "这条修改属于其他源文件。", "wrong_scene", file=expected)
            if recovery and len(fields) == 2 and fields[0] == "prefabs":
                key, definition = fields[1], change.get("value")
                before = self.source[self.scene].get("prefabs", {}).get(key)
                require(
                    "value" in change
                    and key
                    and path == "/prefabs/" + pointer(key)
                    and path not in after
                    and change.get("before") == before
                    and (
                        (before is None) != (definition is None)
                        or key == "actor"
                        and bindings is not self.instances
                        and definition is not None
                    )
                    and isinstance(definition or before, dict)
                    and set(definition or before) == {"source"}
                    and source_path((definition or before)["source"]),
                    "预制件恢复记录与当前场景不一致。",
                )
                if definition and before is None:
                    self.instances.include(External(self.project, key, definition["source"]))
                after[path] = definition
                continue
            if recovery and len(fields) == 2 and fields[0] == "entities":
                # The workspace journal stores whole newly-created rows. This
                # format is never accepted as an arbitrary public field edit.
                key, row = fields[1], change.get("value")
                require(
                    path == entity_path(key)
                    and "value" in change
                    and path not in after
                    and change.get("before") == self.source_rows.get(key)
                    and (
                        (row is None and key in self.source_rows)
                        or (isinstance(row, dict) and key not in self.origins and row.get("id") == key)
                    ),
                    "恢复记录与当前场景不一致。",
                )
                anchor = change.get("beforeId")
                require(anchor is None or isinstance(anchor, str) and anchor in self.source_rows, "恢复位置无效。")
                after[path] = None if row is None else Addition(deepcopy(row), anchor)
                continue
            if fields[0] == "entities" and len(fields) >= 2:
                require(
                    fields[1] in self.current["entities"], "该对象不在场景草稿中。", "generated_entity", id=fields[1]
                )
                if not recovery and len(fields) == 4 and fields[2] == "mesh" and fields[3] in ANIMATION:
                    # A substituted mesh can have clips even when the saved
                    # source was a primitive. Validate against the active draft.
                    mesh = self.current["entities"][fields[1]].get("mesh", {})
                    require(not mesh.get("model", "@").startswith("@"), "基本体没有动画。", path=path)
            _, _, old, _ = self.target(path, self.first, self.origins, instances=bindings)
            if len(fields) == 3 and fields[0] == "entities" and fields[2] in ("position", "rotation", "scale"):
                transforms[path] = (fields[1], fields[2], old)
            targets.pop(path, None)
            if change.get("restore") is True:
                if path in self.persisted:
                    after[path] = self.persisted[path]
                else:
                    after.pop(path, None)
                continue
            require("value" in change, "缺少新值。", path=path)
            value = change["value"]
            check_value(path, value, old)
            if fields in (["joints3d"], ["partition"]) or cloth_colliders(fields):
                # A no-op bypasses full validation. Check both the original
                # and staged values before comparing the patch below.
                for candidate in (old, self.patch.get(path)):
                    if value == candidate:
                        check_flags(value, candidate, path)
                        break
            if value and fields[0] == "entities" and fields[2:] in (["mesh", "animation"], ["mesh", "blendAnimation"]):
                mesh = self.current["entities"][fields[1]]["mesh"]
                model = restored_models.get(entity_path(fields[1]) + "/mesh/model", mesh["model"])
                require(isinstance(model, str) and not model.startswith("@"), "基本体没有动画。", path=path)
                for file in filter(None, (model, mesh.get("lodModel"))):
                    if file not in clips:
                        source = self.project.path / file
                        require(
                            source.resolve().is_relative_to(self.project.path) and not linked(source),
                            "无法安全读取动画。",
                            path=path,
                        )
                        clips[file] = model_info(source).get("clips")
                    # Extremely large headers are left to runtime validation.
                    if clips[file] is not None:
                        require(
                            value in clips[file], "模型没有该动作。", "missing_clip", path=path, model=file, clip=value
                        )
            space = change.get("space", args.get("space", "local"))
            require(space in ("world", "local"), "坐标系无效。")
            if space == "world":
                require(len(fields) == 3 and fields[0] == "entities" and fields[2] in ("position", "rotation", "scale"),
                        "只有变换支持世界坐标。")
                targets[path] = (fields[1], fields[2], value, old)
                continue
            if value == old:
                after.pop(path, None)
            else:
                after[path] = deepcopy(value)
        if targets:
            # A mixed local/world transaction needs one local snapshot.
            # A pure world batch reuses the immutable current draft.
            entities = (
                self.current["entities"] if after == self.patch else self.fields(self.materialize(after))["entities"]
            )
            for path, value in local_batch(entities, targets):
                if value == targets[path][3]:
                    after.pop(path, None)
                else:
                    after[path] = value
        # Restoring the journal and a caller explicitly editing the joint
        # list already carry exact authored anchors. Never move them twice.
        if not recovery and not any(row["path"] == "/joints3d" for row in rows):
            joint_transform.follow(self, transforms, after)
        self.record(after, args.get("label", rows[0]["path"]), actor)

    def record(self, after, label, actor):
        require(isinstance(label, str) and len(label) <= 256, "修改名称过长。")
        if after != self.patch:
            before = self.patch
            self.replace(after)
            self.undo.append(Action(label, before, after, actor))
            del self.undo[:-128]
            self.redo.clear()

    def travel(self, reverse):
        actions, other = (self.undo, self.redo) if reverse else (self.redo, self.undo)
        require(bool(actions), "没有可撤销或重做的修改。", "empty_history")
        self.replace(actions[-1].before if reverse else actions[-1].after)
        other.append(actions.pop())
        return other[-1]

    def diff(self):
        return self.changes

    def preview(self):
        if self.docs is self.source:
            return dict(self.raw)
        if self.docs is self.first:
            return dict(self.first_raw)
        return {
            name: raw
            if self.first[name] == self.docs[name]
            else writeback.patched(
                raw, self.first[name], self.docs[name], offsets=self.row_offsets if name == self.scene else None
            )
            for name, raw in self.first_raw.items()
        }

    def save(self, stamp, actor, studio_folder):
        after = self.preview()
        identity, receipt = writeback.commit(self, stamp, after, actor, studio_folder)
        # Histories stay relative to the initial bytes. Only move the saved
        # cursor so undo can restore original ordering, masks and formatting.
        self.persisted = self.patch
        self.saved_changes = receipt["changes"]
        self.raw = after
        self.hashes = {k: sha(b) for k, b in after.items()}
        self.source = self.docs
        self.source_rows = self.rows
        self.baseline = fingerprint(self.source_hashes)
        self.changes = []
        self.overrides = {}
        return identity, receipt

    def edit_packet(self, previous=None, *, native_view=False):
        """A field edit can reuse the previous source and instance index."""
        entities = self.current["entities"]
        changed = None
        values = self.current
        if previous is not None:
            if entities.keys() != previous.keys():
                return None
            rows = {key: row for key, row in entities.items() if previous[key] != row}
            fields = ("parent", "parentNode", "parentNodeFrame", "position", "rotation", "scale")
            changed = {
                key for key, row in rows.items() if any(row.get(name) != previous[key].get(name) for name in fields)
            }
            values = {**values, "entities": rows}
        files = self.docs
        if native_view:
            # Native preview writes from this document on the host. Only Web
            # needs the raw entity rows to patch the in-browser filesystem.
            scene = {k: v for k, v in files[self.scene].items() if k != "entities"}
            files = {**files, self.scene: scene}
        return {
            "values": values,
            "world": world_fields(entities, changed=changed, children_only=native_view),
            "files": files,
            **({"rawEntityCount": len(self.rows)} if native_view else {}),
            "content": self.content,
            "changes": self.diff(),
            "history": [{"label": a.label, "actor": a.actor} for a in self.undo],
            "redo": len(self.redo),
        }

    def original_world(self, saved, created, native_view):
        # A prop can outlive a draft group it was created under. Keep the
        # original anchor for inspector resets without reviving the parent
        # in the editable hierarchy, even after undo across a save.
        if not created:
            return world_fields(saved, children_only=native_view)
        rows = {**saved, **created}
        missing = {r["parent"] for r in created.values() if r.get("parent") and r["parent"] not in rows}
        helpers = set()
        while missing:
            key = missing.pop()
            original = self.origins[self.instances.owner(key)]
            for name, row in self.instances.expand([original]).items():
                if name not in rows:
                    rows[name] = {**DEFAULTS, **row}
                    helpers.add(name)
                    if row.get("parent") and row["parent"] not in rows:
                        missing.add(row["parent"])
                missing.discard(name)
        world = world_fields(rows, children_only=native_view)
        for key in helpers:
            world.pop(key, None)
        return world

    def packet(self, *, native_view=False, fields=None, prefix=""):
        if fields and not native_view and prefix not in fields:
            # Keep reads of one authored field independent of world size.
            # Unhandled fields still get the exact full document semantics.
            start = prefix + "/"
            wanted = {p[len(start) :].partition("/")[0] for p in fields if p.startswith(start)}
            direct = {
                "scene": self.scene,
                "values": self.current,
                "files": self.docs,
                "content": self.content,
                "prefabFiles": self.instances.hashes,
                "hashes": self.hashes,
                "saved": self.saved_changes,
            }
            if self.docs is self.source:
                direct["source"] = self.current
            if wanted <= direct.keys():
                return direct
        edit = self.edit_packet(native_view=native_view)
        pristine = self.docs is self.source
        source = self.current if pristine else self.fields(self.source)
        new = self.rows.keys() - self.source_rows.keys()
        created = {}
        if new:
            scene = {**self.source[self.scene], "entities": [self.origins[key] for key in new]}
            created = self.fields({**self.source, self.scene: scene})["entities"]
        return {
            "scene": self.scene,
            "source": source,
            "created": created,
            **edit,
            "instances": self.instances.summary(self.current["entities"]),
            "prefabFiles": self.instances.hashes,
            "originalWorld": edit["world"]
            if pristine
            else self.original_world(source["entities"], created, native_view),
            "hashes": self.hashes,
            "saved": self.saved_changes,
        }
