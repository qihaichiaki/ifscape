"""Static project diagnostics. Game code is never imported or executed here."""

from __future__ import annotations

import math
from pathlib import Path
import re
import struct

from toolchain.assets.models import DependencySizes, check_model
from toolchain.assets.model_bindings import Bindings
from toolchain.assets.iblfile import inspect_probe
from toolchain.assets.irradiance import inspect_field
from toolchain.assets.instances import inspect_instances
from toolchain.assets.look import inspect_look
from toolchain.assets.materials import MAPS, problems as material_problems, source_path as material_path
from toolchain.projects.project import WINDOWS_RENDERERS, Problem, Project, read_object
from toolchain.projects.prefabs import PrefabLibrary, flatten, instance, merge as merge, pointer
from toolchain.projects.soundbank import check_sound_bank
from toolchain.projects.acoustics import AcousticCheck
from toolchain.projects.partition import check_partition
from toolchain.inspection.replay import validate_replay
from toolchain.workspace.workspace import policy, redirected

COLOR = re.compile(r"#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")


def number(value):
    return type(value) in (int, float) and -3.4e38 <= value <= 3.4e38


def vector(value, size):
    return isinstance(value, list) and len(value) == size and all(map(number, value))


SIMPLE_MESH = frozenset(
    "model color texture castShadow receiveShadow unlit doubleSided metallic roughness emissive "
    "lodModel lodDistance cullDistance fadeDistance nearFade nearFadeHeight cutaway".split()
)


class Check:
    def __init__(self, project: Project):
        self.project = project
        self.rules = policy()
        self.file = "game.json"
        self.issues = []
        self.sound_banks = []
        self.acoustic_scenes = []
        self.partitions = []
        self.node_selections = {}
        self.instance_selections = {}
        self.bindings = None
        self._scene_references = None
        self._scene_meshes = None
        self.asset_names = None
        self.material_documents = {}
        self._valid_materials = set()

    def issue(self, path: str, message: str):
        self.issues.append({"file": self.file, "path": path, "message": message})

    def reference(self, path: str, name, prefix="assets/"):
        # Only share a path diagnostic inside this scene. Each bad occurrence
        # still points to its own property. Reads (models, audio, partitions)
        # retain their own guard immediately before opening the input.
        refs = self._scene_references
        if refs is not None and prefix == "assets/" and isinstance(name, str):
            if name not in refs:
                refs[name] = self._reference_problem(name, prefix)
            problem = refs[name]
        else:
            problem = self._reference_problem(name, prefix)
        if problem:
            self.issue(path, problem)

    def _reference_problem(self, name, prefix):
        if not isinstance(name, str) or not name.startswith(prefix) or any(c in name for c in "\\:\0"):
            return f"expected a project-relative {prefix} path"
        if any(part.startswith(".") or part == "__pycache__" for part in name.split("/")):
            return f"missing, non-canonical or out-of-project path {name!r}"
        # Studio already scanned the exact spelling of every mounted asset.
        # validate() checks that set against a separate guarded disk walk.
        # Readers still guard each actual read (audio, partitions, models).
        if prefix == "assets/" and self.asset_names is not None and name in self.asset_names:
            return
        try:
            target = self.rules.guard(self.project.path / name).resolve()
        except (OSError, Problem):
            return "inaccessible or redirected project reference"
        if (not target.is_relative_to(self.project.path) or not target.is_file()
                or target.relative_to(self.project.path).as_posix() != name):
            return f"missing, non-canonical or out-of-project path {name!r}"

    def inputs(self, folder):
        def blocked():
            self.file = folder
            self.issue("", "inaccessible, protected or redirected project input")

        for name, item, _ in self.rules.project_files(self.project.path / folder, hidden=True, blocked=blocked):
            if folder == "assets" or item.match("*.json"):
                yield name, item

    def fields(self, path: str, obj: dict, *, vectors=None, numbers="", flags="", colors=""):
        for key, size in (vectors or {}).items():
            if key in obj and not vector(obj[key], size):
                self.issue(path + "/" + key, f"expected a vector of {size} finite numbers")
        for key in numbers.split():
            if key in obj and not number(obj[key]):
                self.issue(path + "/" + key, "expected a finite number")
        for key in flags.split():
            if key in obj and not isinstance(obj[key], bool):
                self.issue(path + "/" + key, "expected a boolean")
        for key in colors.split():
            if key in obj and not (vector(obj[key], 4) or (isinstance(obj[key], str) and COLOR.fullmatch(obj[key]))):
                self.issue(path + "/" + key, "expected #RRGGBB, #RRGGBBAA or a numeric RGBA vector")

    def obj(self, path: str, obj: dict, key: str) -> dict:
        if isinstance(obj.get(key, {}), dict):
            return obj.get(key, {})
        self.issue(path + "/" + key, "expected an object")
        return {}

    def ranges(self, path, obj, *, positive="", nonnegative="", unit=""):
        for names, valid, expected in (
            (positive, lambda v: v > 0, "positive"),
            (nonnegative, lambda v: v >= 0, "nonnegative"),
            (unit, lambda v: 0 <= v <= 1, "in [0, 1]"),
        ):
            for key in names.split():
                if number(obj.get(key)) and not valid(obj[key]):
                    self.issue(path + "/" + key, "expected a number " + expected)

    def animation_layers(self, path, layers, model):
        if not isinstance(layers, list) or len(layers) > 8 or (layers and model in ("@cube", "@sphere")):
            self.issue(path, "expected up to 8 animation layers on a glTF model")
            return
        allowed = {"animation", "root", "exclude", "time", "speed", "weight", "loop", "modelSpaceRotation",
                   "additive", "reference", "referenceTime"}
        for i, layer in enumerate(layers):
            loc = f"{path}/{i}"
            if not isinstance(layer, dict):
                self.issue(loc, "expected an animation layer")
                continue
            for key in layer.keys() - allowed:
                self.issue(loc + "/" + key, "unknown animation layer field")
            self.fields(loc, layer, numbers="time speed weight referenceTime", flags="loop modelSpaceRotation additive")
            self.ranges(loc, layer, unit="weight")
            if not isinstance(layer.get("animation"), str) or not layer["animation"]:
                self.issue(loc + "/animation", "expected an animation clip name")
            for key in ("root", "reference"):
                if not isinstance(layer.get(key, ""), str):
                    self.issue(loc + "/" + key, "expected a name")
            if layer.get("modelSpaceRotation") and (not layer.get("root") or layer.get("additive")):
                self.issue(loc + "/modelSpaceRotation", "requires a non-additive layer with a root")
            if layer.get("reference") and not layer.get("additive"):
                self.issue(loc + "/reference", "requires an additive layer")
            if layer.get("referenceTime") and not layer.get("reference"):
                self.issue(loc + "/referenceTime", "requires a reference clip")
            exclude = layer.get("exclude", [])
            if (not isinstance(exclude, list) or len(exclude) > 32 or
                    any(not isinstance(key, str) or not key or key == layer.get("root") for key in exclude)
                    or len(set(exclude)) != len(exclude)):
                self.issue(loc + "/exclude", "expected up to 32 distinct branches below the layer root")

    def morphs(self, path, items, model):
        if not isinstance(items, list) or (items and model in ("@cube", "@sphere")):
            self.issue(path, "expected an array of morph overrides on a glTF model")
            return
        used = set()
        for i, entry in enumerate(items):
            loc = f"{path}/{i}"
            if not isinstance(entry, dict):
                self.issue(loc, "expected a morph override")
                continue
            for key in entry.keys() - {"node", "target", "weight"}:
                self.issue(loc + "/" + key, "unknown morph override field")
            self.fields(loc, entry, numbers="weight")
            channel = entry.get("node"), entry.get("target")
            if not all(isinstance(name, str) and name for name in channel):
                self.issue(loc, "expected a morph node and target name")
            elif channel in used:
                self.issue(loc, "duplicate morph override")
            else:
                used.add(channel)

    def constraints(self, path, items, model):
        if not isinstance(items, list) or len(items) > 16 or (items and model in ("@cube", "@sphere")):
            self.issue(path, "expected up to 16 pose constraints on a glTF model")
            return
        allowed = {
            "type",
            "node",
            "root",
            "joint",
            "target",
            "weight",
            "axis",
            "limit",
            "pole",
            "softness",
            "offset",
            "preserveRotation",
        }
        for i, item in enumerate(items):
            loc = f"{path}/{i}"
            if not isinstance(item, dict):
                self.issue(loc, "expected a pose constraint")
                continue
            for key in item.keys() - allowed:
                self.issue(loc + "/" + key, "unknown pose constraint field")
            if item.get("type", "aim") not in ("aim", "reach", "rotate"):
                self.issue(loc + "/type", "expected aim, reach or rotate")
            if not isinstance(item.get("node"), str) or not item["node"]:
                self.issue(loc + "/node", "expected a glTF node name")
            root, joint = item.get("root", ""), item.get("joint", "")
            if not isinstance(root, str) or not isinstance(joint, str):
                self.issue(loc, "expected glTF node names for reach root and joint")
            elif (root or joint) and (
                item.get("type") != "reach"
                or not root
                or not joint
                or root == joint
                or item.get("node") in (root, joint)
            ):
                self.issue(loc, "only reach accepts a distinct root and joint pair")
            self.fields(loc, item, vectors={"target": 3, "axis": 3, "offset": 3}, numbers="weight limit softness",
                        flags="preserveRotation")
            self.ranges(loc, item, unit="weight", nonnegative="limit softness")
            if number(item.get("limit")) and item["limit"] > 180:
                self.issue(loc + "/limit", "maximum angle is 180 degrees")
            if item.get("pole") is not None and not vector(item["pole"], 3):
                self.issue(loc + "/pole", "expected a model-space point or null")
            if item.get("type", "aim") == "aim" and vector(item.get("axis"), 3) and math.hypot(*item["axis"]) <= 1e-6:
                self.issue(loc + "/axis", "expected a nonzero local direction")
            if vector(item.get("offset"), 3) and any(item["offset"]) and not item.get("preserveRotation", True):
                self.issue(loc + "/offset", "a contact offset requires preserveRotation")

    def player(self):
        game = self.project.game
        if not isinstance(game.get("title"), str) or not game["title"].strip():
            self.issue("/title", "expected a nonempty title")
        for key in ("width", "height"):
            if type(game.get(key)) is not int or not 1 <= game[key] <= 16384:
                self.issue("/" + key, "expected an integer in 1..16384")
        if type(game.get("pixelArt", False)) is not bool:
            self.issue("/pixelArt", "expected a boolean")
        self.fields(
            "/player", self.obj("", game, "player"),
            flags="fullscreen screenshots relativeMouse smooth3D windowsMicrosoftSignedOnly",
        )
        if (
            isinstance(game.get("player"), dict)
            and game["player"].get("windowsRenderer", "auto") not in WINDOWS_RENDERERS
        ):
            self.issue("/player/windowsRenderer", "expected one of " + ", ".join(WINDOWS_RENDERERS))
        if isinstance(game.get("player"), dict) and game["player"].get("windowsTextures", "source") not in (
            "source",
            "bc7",
        ):
            self.issue("/player/windowsTextures", "expected source or bc7")

    def manifest(self):
        game = self.project.game
        self.player()
        if type(game.get("seed", 1)) is not int or not 0 <= game.get("seed", 1) <= 2**32 - 1:
            self.issue("/seed", "expected uint32")
        self.obj("", game, "config")
        if isinstance(game.get("scene"), str) and not game["scene"].endswith(".json"):
            self.issue("/scene", "expected a .json scene")
        self.reference("/scene", game.get("scene"), "scenes/")
        if isinstance(game.get("preload", []), list):
            for i, name in enumerate(game.get("preload", [])):
                self.reference(f"/preload/{i}", name)
        else:
            self.issue("/preload", "expected an array")
        if "script" in game:
            script = game["script"]
            self.reference("/script", script, "assets/scripts/")
            if not isinstance(script, str) or not script.endswith(".lua"):
                self.issue("/script", "expected a .lua entry")
        elif not any((self.project.path / "src").rglob("*.cpp")):
            self.issue("", "missing src/*.cpp game code or a Lua script entry")

    def entity(self, path: str, obj: dict):
        self.fields(path, obj, vectors={"position": 3, "rotation": 3, "scale": 3}, flags="visible")
        node = obj.get("parentNode", "")
        if not isinstance(node, str) or "\0" in node or node == "*":
            self.issue(path + "/parentNode", "expected a unique glTF node name or #index")
        self.obj(path, obj, "properties")
        if "body2d" in obj and "body3d" in obj:
            self.issue(path, "an entity can only have one physics body")
        for key, size, shapes in (
            ("body2d", 2, ("box", "circle")),
            ("body3d", 3, ("box", "sphere", "capsule", "mesh")),
        ):
            if key not in obj:
                continue
            if obj.get("parent"):
                self.issue(path + "/parent", "physics bodies must be root entities")
            body = self.obj(path, obj, key)
            where = path + "/" + key
            self.fields(where, body, vectors={"size": size, "velocity": size, "offset": size},
                        flags="sensor lockRotation gravity", numbers="density friction restitution gravityScale")
            if body.get("type", "static") not in ("static", "dynamic", "kinematic"):
                self.issue(where + "/type", "expected static, dynamic or kinematic")
            if body.get("shape", "box") not in shapes:
                self.issue(where + "/shape", "expected " + ", ".join(shapes))
            if vector(body.get("size"), size) and any(n <= 0 for n in body["size"]):
                self.issue(where + "/size", "body size must be positive")
            dimensions = body.get("size", [1, 1, 1])
            if (
                size == 3
                and body.get("shape") == "capsule"
                and vector(dimensions, 3)
                and dimensions[1] <= dimensions[0]
            ):
                self.issue(where + "/size", "capsule height must exceed its diameter")
            if size == 3:
                self.fields(
                    where,
                    body,
                    vectors={"localOffset": 3, "angularVelocity": 3},
                    numbers="linearDamping angularDamping",
                )
                self.ranges(where, body, nonnegative="linearDamping angularDamping")
                spin = body.get("angularVelocity")
                if (
                    vector(spin, 3)
                    and any(spin)
                    and (body.get("lockRotation", True) or body.get("type", "static") == "static")
                ):
                    self.issue(where + "/angularVelocity", "requires a non-static body with lockRotation=false")
                if body.get("shape") == "mesh":
                    self.mesh_collider(path, obj, body)
                elif body.get("model", "") != "":
                    self.issue(where + "/model", "body3d.model requires shape mesh")
                if body.get("shape") != "mesh" and body.get("nodes", {}) != {}:
                    self.issue(where + "/nodes", "body3d.nodes requires shape mesh")
                for field in ("category", "mask"):
                    if field in body and (type(body[field]) is not int or not 0 <= body[field] <= 65535):
                        self.issue(where + "/" + field, "expected an unsigned 16-bit integer")
            if (number(body.get("density")) and body["density"] <= 0
                    or number(body.get("friction")) and body["friction"] < 0
                    or number(body.get("restitution")) and not 0 <= body["restitution"] <= 1):
                self.issue(where, "expected density > 0, friction >= 0 and restitution in [0, 1]")
        if "sprite" in obj:
            sprite = self.obj(path, obj, "sprite")
            self.fields(
                path + "/sprite",
                sprite,
                vectors={"size": 2, "anchor": 2},
                flags="loop flipX flipY",
                numbers="fps time flash",
                colors="color",
            )
            if number(sprite.get("flash")) and not 0 <= sprite["flash"] <= 1:
                self.issue(path + "/sprite/flash", "flash must be in [0, 1]")
            if sprite.get("texture") != "" and "texture" in sprite:
                self.reference(path + "/sprite/texture", sprite["texture"])
            for key in ("first", "frame", "columns", "rows", "frames", "layer"):
                if key in sprite and (
                    type(sprite[key]) is not int
                    or (key != "layer" and sprite[key] < int(key in ("columns", "rows", "frames")))
                ):
                    self.issue(path + "/sprite/" + key, "invalid atlas integer or layer")
            if all(type(sprite.get(k, 0)) is int for k in ("first", "frames", "rows", "columns")):
                if sprite.get("first", 0) + sprite.get("frames", 1) > sprite.get("rows", 1) * sprite.get("columns", 1):
                    self.issue(path + "/sprite/frames", "animation exceeds atlas bounds")
                if type(sprite.get("frame")) is int and sprite["frame"] >= sprite.get("frames", 1):
                    self.issue(path + "/sprite/frame", "frame index exceeds animation length")
            if vector(sprite.get("size"), 2) and min(sprite["size"]) <= 0:
                self.issue(path + "/sprite/size", "sprite size must be positive")
            if number(sprite.get("fps")) and sprite["fps"] < 0:
                self.issue(path + "/sprite/fps", "fps cannot be negative")
        if "light" in obj:
            light = self.obj(path, obj, "light")
            self.fields(
                path + "/light",
                light,
                numbers="intensity range cone softness scatter sourceRadius",
                colors="color",
                flags="shadows",
            )
            self.ranges(
                path + "/light", light, nonnegative="intensity scatter sourceRadius", positive="range", unit="softness"
            )
            if number(light.get("cone")) and not 0 <= light["cone"] < 90:
                self.issue(path + "/light/cone", "expected 0 for a point light or a half-angle below 90 degrees")
            if light.get("shadows") or light.get("cookie"):
                cone, reach = light.get("cone", 0), light.get("range", 8)
                if number(cone) and 0 < cone < 0.1 or number(reach) and reach < 0.01:
                    self.issue(path + "/light", "use a point or spot cone >= 0.1 degrees and range >= 0.01")
                if light.get("cookie") and cone == 0:
                    self.issue(path + "/light/cookie", "a light cookie requires a spotlight")
            cookie = light.get("cookie", "")
            if cookie != "":
                if (
                    not isinstance(cookie, str)
                    or not cookie.lower().endswith((".png", ".jpg", ".jpeg"))
                    or len(cookie.encode("utf-8", "replace")) > 240
                    or any(part.endswith((".", " ")) for part in cookie.split("/"))
                ):
                    self.issue(path + "/light/cookie", "expected a PNG or JPEG light cookie under assets/")
                else:
                    self.reference(path + "/light/cookie", cookie)
            priority = light.get("priority", 0)
            if type(priority) is not int or not -32768 <= priority <= 32767:
                self.issue(path + "/light/priority", "expected an integer in -32768..32767")
        if "particles3d" in obj:
            layers = self.obj(path, obj, "particles3d")
            if len(layers) > 64:
                self.issue(path + "/particles3d", "expected up to 64 named particle layers")
            for name, layer in layers.items():
                loc = path + "/particles3d/" + name.replace("~", "~0").replace("/", "~1")
                if not name or len(name.encode("utf-8")) > 128 or not isinstance(layer, dict):
                    self.issue(loc, "expected a particle layer object with a name of 1..128 bytes")
                else:
                    self.particle_fields(loc, layer)
        if "decal" in obj:
            decal = self.obj(path, obj, "decal")
            loc = path + "/decal"
            self.fields(loc, decal, colors="color", numbers="paint normalScale emissive metallic roughness angle fade")
            self.ranges(loc, decal, unit="paint", positive="angle")
            for key, limit in (("angle", 180), ("fade", 0.5), ("emissive", 128), ("normalScale", 8)):
                if number(decal.get(key)) and not 0 <= decal[key] <= limit:
                    self.issue(f"{loc}/{key}", f"expected a value in [0, {limit}]")
            for key in ("metallic", "roughness"):
                if number(decal.get(key)) and decal[key] != -1 and not 0 <= decal[key] <= 1:
                    self.issue(f"{loc}/{key}", "expected -1 or a value in [0, 1]")
            for key, name in (
                ("texture", decal.get("texture", "")),
                ("normalMap", decal.get("normalMap", "")),
                ("orm", decal.get("orm", "")),
            ):
                if name == "":
                    continue
                if not isinstance(name, str) or not name.lower().endswith((".png", ".jpg", ".jpeg")):
                    self.issue(f"{loc}/{key}", "expected a PNG or JPEG decal image under assets/")
                else:
                    self.reference(f"{loc}/{key}", name)
            priority = decal.get("priority", 0)
            if type(priority) is not int or not -32768 <= priority <= 32767:
                self.issue(loc + "/priority", "expected an integer in -32768..32767")
            mask = decal.get("mask", 1)
            if type(mask) is not int or not 0 <= mask <= 65535:
                self.issue(loc + "/mask", "expected an integer in 0..65535")
        if "probe" in obj:
            probe = self.obj(path, obj, "probe")
            self.fields(path + "/probe", probe, vectors={"size": 3}, numbers="intensity fade", flags="projected")
            self.ranges(path + "/probe", probe, nonnegative="intensity fade")
            if vector(probe.get("size"), 3) and min(probe["size"]) <= 0:
                self.issue(path + "/probe/size", "expected a positive probe box")
            priority = probe.get("priority", 0)
            if type(priority) is not int or not -32768 <= priority <= 32767:
                self.issue(path + "/probe/priority", "expected an integer in -32768..32767")
            self.probe_file(path + "/probe/map", probe.get("map"))
        if "mesh" in obj:
            mesh = self.obj(path, obj, "mesh")
            self.mesh_fields(path, mesh)
            if self.bindings and (
                "animation" in mesh
                or "blendAnimation" in mesh
                or "layers" in mesh
                or "constraints" in mesh
                or "occluders" in mesh
                or "properties" in obj
            ):
                self.bindings.entity(self.file, path, mesh, obj)

    def material_source(self, name):
        # A draft may supply a candidate document before it exists on disk.
        # Always check the portable name before consulting either source.
        if not material_path(name):
            raise ValueError("expected a project-relative assets/*.material.json source")
        if name not in self.material_documents:
            file = self.rules.guard(self.project.path / name).resolve()
            if (
                not file.is_relative_to(self.project.path)
                or not file.is_file()
                or file.relative_to(self.project.path).as_posix() != name
            ):
                raise ValueError(f"missing or non-canonical material {name!r}")
            self.material_documents[name] = read_object(file)
        return self.material_documents[name]

    def material_fields(self, path, settings, *, library=False):
        for key, message in material_problems(settings, library=library):
            self.issue(path + "/" + pointer(key), message)
        if not isinstance(settings, dict):
            return
        for key in MAPS:
            if settings.get(key):
                self.reference(path + "/" + key, settings[key])
        name = settings.get("source")
        if library or not material_path(name) or name in self._valid_materials:
            return
        try:
            base = self.material_source(name)
        except (ValueError, Problem, OSError) as exc:
            self.issue(path + "/source", str(exc))
            return
        # Studio also validates individual scenes without walking assets.
        before = len(self.issues)
        for key, message in material_problems(base, library=True):
            self.issue(path + "/source", f"{name}#/{pointer(key)}: {message}")
        if isinstance(base, dict):
            for key in MAPS:
                if base.get(key):
                    self.reference(path + "/source", base[key])
            if len(self.issues) == before:
                self._valid_materials.add(name)

    def cloth(self, path, mesh):
        loc = path + "/cloth"
        if mesh["cloth"] is False:
            return
        options = self.obj(path, mesh, "cloth")
        if mesh.get("model") in ("@cube", "@sphere") or any(
            mesh.get(k)
            for k in (
                "animation",
                "blendAnimation",
                "layers",
                "constraints",
                "morphs",
                "instances",
                "lodModel",
                "nodes",
            )
        ):
            self.issue(loc, "cloth requires one static glTF surface")
        limits = {
            "band": (0, 1),
            "density": (0.005, 100),
            "stretch": (0, 1),
            "strainLimit": (0, 1),
            "bend": (0, 1e7),
            "drag": (0, 50),
            "gravity": (-10, 10),
            "damping": (0, 100),
            "windScale": (0, 100),
            "gust": (0, 2),
            "friction": (0, 1),
            "thickness": (0, 1),
            "teleport": (0, 10000),
        }
        limits["follow"] = (0, 1)
        proxy = options.get("proxy", "")
        if proxy != "":
            if not isinstance(proxy, str) or not proxy.endswith((".glb", ".gltf")):
                self.issue(loc + "/proxy", "expected a glTF proxy")
            else:
                self.reference(loc + "/proxy", proxy)
        for key in (
            options.keys()
            - limits.keys()
            - {"floor", "pin", "substeps", "iterations", "wind", "capsules", "proxy", "hulls", "worldMask"}
        ):
            self.issue(loc + "/" + pointer(key), "unknown cloth field")
        if options.get("pin", "top") not in ("left", "right", "bottom", "top", "back", "front"):
            self.issue(loc + "/pin", "unknown pin edge")
        for key, (lo, hi) in limits.items():
            if key not in options:
                continue
            v = options[key]
            if not number(v) or not lo <= v <= hi or (key == "band" and v == hi) or (key == "teleport" and v == lo):
                self.issue(loc + "/" + key, "cloth parameter out of range")
        self.fields(loc, options, vectors={"wind": 3}, numbers="floor")
        wind = options.get("wind")
        if vector(wind, 3) and sum(x * x for x in wind) > 200**2:
            self.issue(loc + "/wind", "wind speed exceeds 200 m/s")
        counts = options.get("substeps", 4), options.get("iterations", 3)
        if any(type(x) is not int or not 1 <= x <= 16 for x in counts) or counts[0] * counts[1] > 64:
            self.issue(loc, "expected 1..16 substeps and iterations, product <=64")
        hulls = options.get("hulls", [])
        mask = options.get("worldMask", 0)
        if type(mask) is not int or not 0 <= mask <= 65535:
            self.issue(loc + "/worldMask", "expected a 16-bit collision category mask")
        if not isinstance(hulls, list) or len(hulls) > 16:
            self.issue(loc + "/hulls", "expected up to 16 cloth hulls")
        else:
            for i, group in enumerate(hulls):
                if (
                    not isinstance(group, list)
                    or not 1 <= len(group) <= 16
                    or not all(
                        isinstance(key, str) and 0 < len(key.encode("utf-8")) <= 4096 and "\0" not in key
                        for key in group
                    )
                    or len(set(group)) != len(group)
                ):
                    self.issue(f"{loc}/hulls/{i}", "expected 1..16 distinct parent joints")
        caps = options.get("capsules", [])
        if not isinstance(caps, list) or len(caps) > 32:
            self.issue(loc + "/capsules", "expected up to 32 cloth capsules")
            return
        for i, cap in enumerate(caps):
            at = f"{loc}/capsules/{i}"
            if (
                not isinstance(cap, dict)
                or not {"a", "radius"} <= cap.keys()
                or cap.keys() - {"a", "b", "nodeA", "nodeB", "radius"}
            ):
                self.issue(at, "expected capsule with a, radius and optional b, nodeA, nodeB")
                continue
            self.fields(at, cap, vectors={"a": 3, "b": 3})
            if not number(cap["radius"]) or not 0 < cap["radius"] <= 100:
                self.issue(at + "/radius", "expected a radius in (0,100]")
            for key in ("nodeA", "nodeB"):
                name = cap.get(key, "")
                if not isinstance(name, str) or name == "*" or "\0" in name:
                    self.issue(at + "/" + key, "expected a glTF node name or #index")

    def particle_fields(self, path, layer):
        self.fields(
            path,
            layer,
            vectors={"box": 3, "velocity": 3, "variation": 3, "acceleration": 3, "sway": 3},
            numbers="start duration rate burst life lifeSpread speed drag frequency size endSize sizeSpread rotation spin stretch glow fadeIn fadeOut softDistance frameRate seed columns rows frames",
            flags="prewarm randomRotation",
            colors="color endColor",
        )
        self.ranges(path, layer, unit="fadeIn fadeOut lifeSpread sizeSpread", positive="life")
        for key in ("box", "velocity", "variation", "acceleration", "sway"):
            value = layer.get(key)
            if vector(value, 3) and (max(map(abs, value)) > 100000 or (key in ("box", "variation") and min(value) < 0)):
                self.issue(path + "/" + key, "expected absolute values up to 100000, nonnegative for box and variation")
        for key in ("color", "endColor"):
            value = layer.get(key)
            if vector(value, 4) and not 0 <= min(value) <= max(value) <= 1:
                self.issue(path + "/" + key, "expected RGBA in [0,1]")
        for key, limit in (
            ("start", 1e9),
            ("duration", 1e9),
            ("life", 120),
            ("rate", 1048576),
            ("drag", 1000),
            ("speed", 100000),
            ("size", 10000),
            ("endSize", 10000),
            ("frequency", 1000),
            ("rotation", 1e6),
            ("spin", 1e6),
            ("stretch", 120),
            ("glow", 1024),
            ("softDistance", 10000),
            ("frameRate", 1000),
        ):
            low = -limit if key in ("rotation", "spin", "start") else 0
            if number(layer.get(key)) and not low <= layer[key] <= limit:
                self.issue(path + "/" + key, f"expected a number in [{low:g},{limit:g}]")
        for key, low, high in (
            ("seed", -2147483648, 2147483647),
            ("burst", 0, 1048576),
            ("frames", 0, 65536),
            ("columns", 1, 256),
            ("rows", 1, 256),
        ):
            if key in layer and (type(layer[key]) is not int or not low <= layer[key] <= high):
                self.issue(path + "/" + key, f"expected an integer in [{low},{high}]")
        timing = (layer.get("rate", 0), layer.get("life", 1), layer.get("duration", 0), layer.get("burst", 0))
        if all(number(v) and 0 <= v <= 1e9 for v in timing):
            rate, life, duration, burst = timing
            span = life if layer.get("prewarm") or not duration else min(life, duration)
            if math.ceil(rate * span) + burst > 1048576:
                self.issue(path, "expected at most 1048576 live candidates in one layer")
        texture = layer.get("texture", "")
        if texture != "":
            if not isinstance(texture, str) or not texture.lower().endswith((".png", ".jpg", ".jpeg")):
                self.issue(path + "/texture", "expected a PNG or JPEG particle texture under assets/")
            else:
                self.reference(path + "/texture", texture)
        sheet = (layer.get("columns", 1), layer.get("rows", 1), layer.get("frames", 0), layer.get("frameRate", 0))
        if all(number(v) for v in sheet):
            columns, rows, frames, _ = sheet
            if frames > columns * rows:
                self.issue(path + "/frames", "frame count exceeds particle sheet dimensions")
            if sheet != (1, 1, 0, 0) and not texture:
                self.issue(path + "/texture", "animated particles need a texture")

    def mesh_fields(self, path, mesh):
        # Reuse only successful checks of flat render settings in this scene.
        # Nested assets, node selection and placement streams always need the
        # full pass. Include types so a numeric 1 can never pass for True.
        cache = self._scene_meshes
        signature = None
        if (
            cache is not None
            and mesh.keys() <= SIMPLE_MESH
            and all(type(value) in (str, int, float, bool) for value in mesh.values())
        ):
            signature = tuple((key, type(value), value) for key, value in mesh.items())
            if signature in cache:
                return
        before = len(self.issues)
        where = path + "/mesh"
        mask = mesh.get("decalMask", 1)
        if type(mask) is not int or not 0 <= mask <= 65535:
            self.issue(where + "/decalMask", "expected an integer in 0..65535")
        self.fields(
            where,
            mesh,
            flags="castShadow receiveShadow loop unlit doubleSided blendLoop cutaway",
            numbers="metallic roughness emissive time speed blendWeight blendTime blendSpeed "
            "fadeSeconds lodDistance cullDistance fadeDistance nearFade nearFadeHeight",
            colors="color",
        )
        self.ranges(
            where, mesh, nonnegative="fadeSeconds lodDistance cullDistance fadeDistance nearFade nearFadeHeight",
            unit="blendWeight",
        )
        if mesh.get("nearFadeHeight") and mesh.get("instances"):
            self.issue(where + "/nearFadeHeight", "axis fade requires an individual mesh")
        anchor = mesh.get("nearFadeNode", "")
        if not isinstance(anchor, str) or anchor == "*" or "\0" in anchor:
            self.issue(where + "/nearFadeNode", "expected a glTF node name or #index")
        elif anchor:
            if not mesh.get("nearFadeHeight"):
                self.issue(where + "/nearFadeNode", "a fade anchor requires nearFadeHeight")
            self.nodes(where + "/nearFadeNode", {anchor: True}, mesh.get("model"), mesh.get("lodModel"))
        self.animation_layers(where + "/layers", mesh.get("layers", []), mesh.get("model"))
        if "morphs" in mesh:
            self.morphs(where + "/morphs", mesh["morphs"], mesh.get("model"))
        if "nodes" in mesh:
            self.nodes(where + "/nodes", mesh["nodes"], mesh.get("model"), mesh.get("lodModel"))
        if mesh.get("instances", "") != "":
            self.instances(where, mesh)
        if "cloth" in mesh:
            self.cloth(where, mesh)
        self.constraints(where + "/constraints", mesh.get("constraints", []), mesh.get("model"))
        volumes = mesh.get("occluders", [])
        if not isinstance(volumes, list) or len(volumes) > 64:
            self.issue(where + "/occluders", "expected an array of up to 64 indirect shadow capsules")
        else:
            for i, capsule in enumerate(volumes):
                loc = f"{where}/occluders/{i}"
                if not isinstance(capsule, dict):
                    self.issue(loc, "expected an indirect shadow capsule")
                    continue
                self.fields(loc, capsule, vectors={"a": 3, "b": 3}, numbers="radius strength")
                self.ranges(loc, capsule, positive="radius", unit="strength")
                for key in ("nodeA", "nodeB"):
                    node = capsule.get(key, "")
                    if not isinstance(node, str) or node == "*" or "\0" in node:
                        self.issue(loc + "/" + key, "expected a glTF node name or #index")
                    elif node:
                        # Indirect shadow capsules follow only the primary
                        # pose and are disabled when a separate LOD takes over.
                        self.nodes(loc + "/" + key, {node: True}, mesh.get("model"))
        for slot, settings in self.obj(where, mesh, "materials").items():
            sub = where + "/materials/" + pointer(slot)
            if not slot:
                self.issue(sub, "missing material name")
            self.material_fields(sub, settings)
        for key in ("animation", "blendAnimation", "lodModel"):
            if key in mesh and not isinstance(mesh[key], str):
                self.issue(where + "/" + key, "expected a string")
        if not mesh.get("blendAnimation") and (mesh.get("fadeSeconds") or mesh.get("blendWeight")):
            self.issue(where + "/blendAnimation", "expected a target clip for blending")
        for key in ("model", "lodModel"):
            if key == "lodModel" and not mesh.get(key):
                continue
            if mesh.get(key) not in ("@cube", "@sphere"):
                self.reference(where + "/" + key, mesh.get(key))
        lod, cull = mesh.get("lodDistance", 0), mesh.get("cullDistance", 0)
        if number(lod) and number(cull) and (bool(mesh.get("lodModel")) != (lod > 0) or 0 < cull <= lod):
            self.issue(where, "pair lodModel with a positive lodDistance below any cullDistance")
        if mesh.get("texture") != "" and "texture" in mesh:
            self.reference(path + "/mesh/texture", mesh["texture"])
        if signature is not None and before == len(self.issues) and len(cache) < 256:
            cache.add(signature)

    def view(self, data):
        flat = self.obj("", data, "camera2d")
        self.fields("/camera2d", flat, vectors={"center": 2}, numbers="zoom")
        if number(flat.get("zoom")) and flat["zoom"] <= 0:
            self.issue("/camera2d/zoom", "zoom must be positive")
        camera = self.obj("", data, "camera3d")
        self.fields(
            "/camera3d",
            camera,
            vectors={"eye": 3, "target": 3, "up": 3},
            numbers="fov height near far focus focusRadius aperture shutter",
            flags="ortho",
        )
        for field, limit in (("focus", 1_000_000), ("focusRadius", 1_000_000), ("aperture", 256), ("shutter", 360)):
            if number(camera.get(field)) and not 0 <= camera[field] <= limit:
                self.issue("/camera3d/" + field, f"expected 0..{limit}")
        near, far = camera.get("near", .1), camera.get("far", 150)
        if (number(near) and number(far) and not 0 < near < far
                or number(camera.get("fov")) and not 0 < camera["fov"] < 179
                or number(camera.get("height")) and camera["height"] <= 0):
            self.issue("/camera3d", "invalid projection. Use 0 < near < far, 0 < fov < 179, height > 0")
        eye, target, up = camera.get("eye", [0, 4, 8]), camera.get("target", [0, 1, 0]), camera.get("up", [0, 1, 0])
        if all(vector(v, 3) for v in (eye, target, up)):
            a, b, c = (t - e for t, e in zip(target, eye))
            x, y, z = up
            if math.hypot(b*z-c*y, c*x-a*z, a*y-b*x) <= 1e-6:
                self.issue("/camera3d", "view direction and up vector must span a plane")
        if "ocean" in data:
            ocean = self.obj("", data, "ocean")
            self.fields("/ocean", ocean, colors="deep shallow foam",
                        numbers="height waveHeight waveScale speed clarity foamWidth reflection waveBands")
            self.ranges("/ocean", ocean, positive="waveScale clarity", nonnegative="waveHeight foamWidth",
                        unit="reflection waveBands")
            pools = ocean.get("pools", [])
            if not isinstance(pools, list) or len(pools) > 8:
                self.issue("/ocean/pools", "expected up to 8 water pools")
            else:
                for i, pool in enumerate(pools):
                    path = f"/ocean/pools/{i}"
                    if not isinstance(pool, dict):
                        self.issue(path, "expected a water pool")
                        continue
                    if not vector(pool.get("center"), 3):
                        self.issue(path + "/center", "expected a 3D center")
                    if not vector(pool.get("radii"), 2) or min(pool["radii"]) <= 0:
                        self.issue(path + "/radii", "expected positive X and Z radii")
                    self.fields(path, pool, numbers="waveHeight waveScale clarity foamWidth")
                    self.ranges(path, pool, positive="waveScale clarity", nonnegative="waveHeight foamWidth")
        env = self.obj("", data, "environment")
        self.fields(
            "/environment",
            env,
            vectors={"direction": 3, "wind": 2, "mirrorPoint": 3, "mirrorNormal": 3},
            colors="sky horizon ground sun ambient mistColor cloudShade",
            numbers="intensity fogStart fogEnd shadowSize exposure bloom bloomThreshold vignette saturation "
            "ambientOcclusion occlusionRadius clouds cloudScale cloudSpeed cloudBands rampPhase stars shafts haze sunSize "
            "shadowSoftness moon nebula aurora iblIntensity iblRotation iblBackground mirrorScale "
            "mistDensity mistHeight mistHalfHeight mistSun temporalSharpness renderScale clusterPixels contrast warmth tint lookStrength "
            "irradianceIntensity irradianceBlend irradianceBias windGust "
            "reflections reflectionDistance reflectionThickness reflectionRoughness",
            flags="shadows fxaa shadowCache temporalAA occlusionCulling horizonOcclusion adaptiveRays filmic",
        )
        self.ranges(
            "/environment",
            env,
            positive="occlusionRadius cloudScale sunSize reflectionDistance reflectionThickness",
            nonnegative="intensity bloom bloomThreshold saturation stars shafts haze nebula aurora iblIntensity "
            "mistDensity",
            unit="vignette ambientOcclusion clouds cloudBands rampPhase shadowSoftness moon iblBackground mirrorScale mistSun "
            "temporalSharpness lookStrength irradianceBlend reflections windGust",
        )
        for field, low, high in (
            ("warmth", -1, 1),
            ("tint", -1, 1),
            ("contrast", 0.25, 2),
            ("renderScale", 0.5, 1),
            ("clusterPixels", 0, 16),
            ("irradianceIntensity", 0, 64),
            ("irradianceBias", 0, 0.5),
            ("reflectionRoughness", 0.1, 1),
        ):
            if number(env.get(field)) and not low <= env[field] <= high:
                self.issue("/environment/" + field, f"expected {low} to {high}")
        air = env.get("atmosphere")
        if air is not None and air is not False:
            path = "/environment/atmosphere"
            if not isinstance(air, dict):
                self.issue(path, "expected atmosphere settings or false")
            else:
                bounds = dict(
                    seaLevel=(-1e6, 1e6),
                    scale=(0.01, 1000),
                    rayleigh=(0, 8),
                    mie=(0, 64),
                    ozone=(0, 8),
                    anisotropy=(0, 0.95),
                    multipleScattering=(0, 2),
                    skyLight=(0, 16),
                )
                for key, value in air.items():
                    if key not in bounds:
                        self.issue(path + "/" + key, "unknown atmosphere setting")
                    else:
                        a, b = bounds[key]
                        if not number(value) or not a <= value <= b:
                            self.issue(path + "/" + key, f"expected {a} to {b}")
        meter = env.get("autoExposure")
        if meter is not None and meter is not False:
            path = "/environment/autoExposure"
            if not isinstance(meter, dict):
                self.issue(path, "expected autoExposure settings or false")
            else:
                bounds = dict(
                    minEV=(-12, 12),
                    maxEV=(-12, 12),
                    low=(0, 1),
                    high=(0, 1),
                    center=(0, 1),
                    toDark=(0, 60),
                    toLight=(0, 60),
                )
                for key, value in meter.items():
                    if key not in bounds:
                        self.issue(path + "/" + key, "unknown autoExposure setting")
                    else:
                        a, b = bounds[key]
                        if not number(value) or not a <= value <= b:
                            self.issue(path + "/" + key, f"expected {a} to {b}")
                low, high = meter.get("low", 0.1), meter.get("high", 0.9)
                if number(low) and number(high) and high - low < 0.0099999:
                    self.issue(path, "expected high to exceed low by at least 0.01")
                lo, hi = meter.get("minEV", -4), meter.get("maxEV", 4)
                if number(lo) and number(hi) and lo > hi:
                    self.issue(path, "minEV must be at most maxEV")
        caustics = env.get("caustics")
        if caustics is not None and caustics is not False:
            path = "/environment/caustics"
            if not isinstance(caustics, dict):
                self.issue(path, "expected a caustics region or false")
            else:
                at = caustics.get("at")
                if not vector(at, 3) or max(map(abs, at)) > 1e5:
                    self.issue(path + "/at", "expected three coordinates within 100000 metres of the origin")
                radius = caustics.get("radius")
                if not number(radius) or not 0.01 <= radius <= 1000:
                    self.issue(path + "/radius", "expected 0.01 to 1000 metres")
                resolution = caustics.get("resolution", 256)
                if not isinstance(resolution, int) or resolution not in (64, 128, 256, 512, 1024):
                    self.issue(path + "/resolution", "expected 64, 128, 256, 512 or 1024")
                blend = caustics.get("blend", 1)
                if not number(blend) or not 0 <= blend <= 1:
                    self.issue(path + "/blend", "expected 0 to 1")
        gi = env.get("diffuseGI")
        if gi is not None and gi is not False:
            from toolchain.assets.irradiance import check_grid

            path = "/environment/diffuseGI"
            if not isinstance(gi, dict) or not all(vector(gi.get(key), 3) for key in ("at", "grid", "spacing")):
                self.issue(path, "expected at, grid and spacing with three numbers each")
            else:
                try:
                    check_grid(gi["grid"], gi["at"], gi["spacing"])
                except ValueError as exc:
                    self.issue(path, str(exc))
                value = gi.get("response", 0.18)
                if not number(value) or not 0 <= value <= 2:
                    self.issue(path + "/response", "expected 0 to 2 seconds")
                if gi.get("scroll", "fixed") not in ("fixed", "xz", "xyz"):
                    self.issue(path + "/scroll", "expected fixed, xz or xyz")
                period = gi.get("period", 1)
                if type(period) is not int or not 1 <= period <= 8:
                    self.issue(path + "/period", "expected 1 to 8 renders")
        volume = env.get("irradiance", "")
        if volume != "":
            if (
                not isinstance(volume, str)
                or not volume.endswith(".irradiance")
                or len(volume.encode("utf-8", "replace")) > 240
            ):
                self.issue("/environment/irradiance", "expected an assets/*.irradiance volume")
            else:
                self.reference("/environment/irradiance", volume)
        look = env.get("look", "")
        if look != "":
            if not isinstance(look, str) or not look.endswith(".look") or len(look.encode("utf-8", "replace")) > 240:
                self.issue("/environment/look", "expected an assets/*.look color volume")
            else:
                self.reference("/environment/look", look)
        if number(env.get("mistHalfHeight")) and env["mistHalfHeight"] < .001:
            self.issue("/environment/mistHalfHeight", "expected at least 0.001 metres")
        if vector(env.get("mirrorNormal"), 3) and math.hypot(*env["mirrorNormal"]) <= 1.e-6:
            self.issue("/environment/mirrorNormal", "expected a nonzero plane normal")
        if env.get("ibl", "") != "":
            self.probe_file("/environment/ibl", env["ibl"])
        count = env.get("shadowCascades", 1)
        samples = env.get("samples", 1)
        if type(samples) is not int or samples not in (1, 2, 4):
            self.issue("/environment/samples", "expected an integer of 1, 2 or 4")
        if type(count) is not int or count not in (1, 2, 3):
            self.issue("/environment/shadowCascades", "expected an integer from 1 to 3")
        points = env.get("pointShadowLimit", 4)
        if type(points) is not int or not 0 <= points <= 8:
            self.issue("/environment/pointShadowLimit", "expected an integer from 0 to 8")
        if number(env.get("exposure")) and not -12 <= env["exposure"] <= 12:
            self.issue("/environment/exposure", "expected -12 to 12 stops")
        start, end = env.get("fogStart", 28), env.get("fogEnd", 85)
        if (number(start) and number(end) and end <= start
                or vector(env.get("direction"), 3) and math.hypot(*env["direction"]) <= 1e-6
                or number(env.get("shadowSize")) and env["shadowSize"] <= 0):
            self.issue("/environment", "invalid fog range, sun direction or shadow size")

    def has_partition(self, name: str) -> bool:
        return "partition" in read_object(self.project.path / name)

    def scene(self, data: dict, *, library: PrefabLibrary | None = None):
        self._scene_references = {}
        self._scene_meshes = set()
        try:
            self._scene(data, library)
        finally:
            self._scene_references = None
            self._scene_meshes = None

    def _scene(self, data, library):
        if not isinstance(data.get("name"), str) or not data.get("name"):
            self.issue("/name", "expected a scene name")
        self.fields("", data, vectors={"gravity2d": 2, "gravity3d": 3})
        for key, value in self.obj("", data, "solver3d").items():
            if key == "substeps":
                if type(value) is not int or not 1 <= value <= 8:
                    self.issue("/solver3d/substeps", "expected 1..8 substeps")
            elif key not in ("velocityIterations", "positionIterations"):
                self.issue("/solver3d/" + pointer(key), "unknown solver parameter")
            elif type(value) is not int or not 1 <= value <= 64:
                self.issue("/solver3d/" + key, "expected 1..64 iterations")
        self.obj("", data, "properties")
        self.view(data)
        if library is None:
            library = PrefabLibrary(self.project)
        prefabs = {}
        sounds = AcousticCheck(self)
        for key, prefab in self.obj("", data, "prefabs").items():
            path = "/prefabs/" + pointer(key)
            try:
                prefabs.update(library.resolve({key: prefab}))
            except Problem as exc:
                self.issue(path, str(exc))
                continue
            self.prefab(path, prefabs[key], sounds)
        if not isinstance(data.get("entities"), list):
            self.issue("/entities", "expected an array")
            return
        parents, locations, bodies = {}, {}, {}
        models, links = {}, []
        for i, item in enumerate(data["entities"]):
            path = f"/entities/{i}"
            if not isinstance(item, dict):
                self.issue(path, "expected an object")
                continue
            try:
                row = instance(prefabs, item)
            except Problem as exc:
                self.issue(path + "/prefab", str(exc))
                # Still diagnose independent root fields even if the link is broken.
                row = {k: v for k, v in item.items() if k != "children"}
            for suffix, part in flatten(row) if "children" in row else (("", row),):
                where = path + suffix
                self.entity(where, part)
                sounds.component(where, part)
                name = part.get("id")
                parent = part.get("parent", "")
                if not isinstance(name, str) or not name or name in parents:
                    self.issue(where + "/id", "expected a unique nonempty id")
                    continue
                if not isinstance(parent, str):
                    self.issue(where + "/parent", "expected a parent id")
                    parent = ""
                parents[name], locations[name] = parent, where
                if "mesh" in part:
                    models[name] = part["mesh"]
                if part.get("parentNode"):
                    links.append((where, part, parent))
                if "joints3d" in data and not parent and isinstance(part.get("body3d"), dict):
                    bodies[name] = part["body3d"]
        for where, part, parent in links:
            self.attachment(where, part, models.get(parent))
        if "joints3d" in data:
            from toolchain.projects.joints3d import check_joints

            check_joints(self, data["joints3d"], bodies)
        if "partition" in data:
            check_partition(self, data["partition"], locations)
        if sounds.emitters or sounds.zones:
            self.acoustic_scenes.append(sounds.summary())
        checked = set()
        for name in parents:
            chain = set()
            while name and name not in checked:
                if name in chain:
                    self.issue(locations[name] + "/parent", f"parent cycle through {name!r}")
                    break
                chain.add(name)
                if parents[name] and parents[name] not in parents:
                    self.issue(locations[name] + "/parent", f"unknown parent {parents[name]!r}")
                    break
                name = parents[name]
            checked.update(chain)

    def prefab(self, path, tree, sounds):
        # Check reusable assets even before an instance is placed. Descendants
        # may use sockets on the root or on an earlier nested mesh.
        templates = {}
        for suffix, part in flatten(tree):
            self.entity(path + suffix, part)
            sounds.component(path + suffix, part, prefab=True)
            if suffix and part.get("parentNode") and isinstance(part["parent"], str):
                self.attachment(path + suffix, part, templates.get(part["parent"]))
            if isinstance(part.get("id", ""), str):
                templates[part.get("id", "")] = part.get("mesh")

    def attachment(self, path, obj, mesh):
        node = obj["parentNode"]
        if not isinstance(node, str) or "\0" in node or node == "*":
            return
        path += "/parentNode"
        if not isinstance(mesh, dict) or mesh.get("instances"):
            self.issue(path, "parentNode requires a parent with one glTF model")
            return
        # A socket always uses the primary rig, even when a distant LOD
        # replaces visual geometry or the attached node itself is hidden.
        self.nodes(path, {node: True}, mesh.get("model"))

    def nodes(self, path, rules, model, lod=None, *, collision=False):
        if not isinstance(rules, dict) or any(
            not key or "\0" in key or type(flag) is not bool for key, flag in rules.items()
        ):
            self.issue(path, "expected a dictionary of glTF node names or #indices and booleans")
            return
        if not rules and not collision:
            return
        if lod and lod != model and any(key.startswith("#") for key in rules):
            self.issue(path, "use shared node names across glTF LOD models")
            return
        for name in (model, lod) if lod else (model,):
            if not isinstance(name, str) or not name.endswith((".glb", ".gltf")):
                self.issue(path, "node rules require a glTF model")
                continue
            key = tuple(sorted(rules.items())), collision
            self.node_selections.setdefault(name, {}).setdefault(key, self.file + "#" + path)
            if self.bindings and self.bindings.targets and name in self.bindings.targets:
                for node in rules:
                    if node != "*":
                        self.bindings.add(name, self.file, path, "node", node)

    def instances(self, path, mesh, *, planned=False):
        field = path + "/instances"
        file = mesh.get("instances")
        if not isinstance(file, str) or not file.endswith(".instances") or len(file.encode("utf8", "replace")) > 240:
            self.issue(field, "expected an assets/*.instances placement file")
        elif not planned:
            self.reference(field, file)
        if any(
            mesh.get(key) for key in ("animation", "blendAnimation", "layers", "constraints", "morphs", "occluders")
        ):
            self.issue(field, "placements require a static mesh without animation or occluder capsules")
        materials = mesh.get("materials")
        for surface in (mesh, *(materials.values() if isinstance(materials, dict) else ())):
            color = surface.get("color") if isinstance(surface, dict) else None
            if isinstance(surface, dict) and "source" in surface and "color" not in surface:
                try:
                    color = self.material_source(surface["source"]).get("color")
                except (ValueError, Problem, OSError) as exc:
                    self.issue(field, str(exc))
            if (vector(color, 4) and color[3] != 1) or (
                isinstance(color, str) and len(color.lstrip("#")) == 8 and color[-2:].lower() != "ff"
            ):
                self.issue(field, "placements require opaque mesh and material tints")
                break
        rules = mesh.get("nodes", {})
        if isinstance(rules, dict) and all(type(flag) is bool for flag in rules.values()):
            for name in (mesh.get("model"), mesh.get("lodModel")):
                if not name or name in ("@sphere", "@cube"):
                    continue
                if isinstance(name, str) and name.endswith((".glb", ".gltf")):
                    self.instance_selections.setdefault(name, {}).setdefault(
                        tuple(sorted(rules.items())), self.file + "#" + field
                    )
                else:
                    self.issue(field, "placements require an @cube, @sphere or glTF model")

    def mesh_collider(self, path, obj, body):
        where = path + "/body3d"
        if body.get("type", "static") != "static":
            self.issue(where + "/type", "mesh colliders must be static")
        scale = obj.get("scale")
        if vector(scale, 3) and any(not 1.0e-6 <= abs(x) <= 1.0e5 for x in scale):
            self.issue(path + "/scale", "expected absolute mesh scale in 0.000001..100000")
        name = body.get("model", "")
        rules = body.get("nodes", {})
        if isinstance(name, str) and name.startswith("@") and len(name) > 1:
            if rules != {}:
                self.issue(where + "/nodes", "node rules require a glTF collision model")
            return  # a game-created mesh, checked at runtime
        if name == "" and isinstance(obj.get("mesh"), dict):
            if obj["mesh"].get("instances"):
                self.issue(where + "/model", "placements require an explicit collision proxy")
                return
            name = obj["mesh"].get("model")
            if rules == {}:
                rules = obj["mesh"].get("nodes", {})
        if (
            not isinstance(name, str)
            or not name.endswith((".gltf", ".glb"))
            or len(name.encode("utf-8", "replace")) > 240
        ):
            self.issue(where + "/model", "expected a static glTF model in body3d.model or mesh.model")
            return
        if body.get("model"):
            self.reference(where + "/model", name)
        self.nodes(where + "/nodes", rules, name, collision=True)

    def probe_file(self, path, name):
        if not isinstance(name, str) or not name.endswith(".ibl") or len(name.encode("utf-8", "replace")) > 240:
            self.issue(path, "expected a baked assets/*.ibl probe")
            return
        self.reference(path, name)

    def asset(self, file: Path, *, size: int, dependencies=None):
        if not size or size > 512 * 1024 * 1024:
            self.issue("", "empty asset or asset exceeds 512 MiB")
            return
        ext = file.suffix.lower()
        if file.name.endswith(".material.json"):
            try:
                self.material_fields("", self.material_source(self.file), library=True)
            except ValueError as exc:
                self.issue("", str(exc))
            return
        if file.name.endswith(".prefab.json"):
            source = PrefabLibrary(self.project)
            tree = source.resolve({"asset": {"source": self.file}})["asset"]
            self.prefab("", tree, AcousticCheck(self))
            return
        if file.name.endswith(".sound.json"):
            self.sound_banks.append(check_sound_bank(self, file))
            return
        readers = {".look": inspect_look, ".instances": inspect_instances, ".irradiance": inspect_field}
        if ext in readers:
            try:
                readers[ext](file)
            except (ValueError, OSError) as exc:
                self.issue("", str(exc))
            return
        if ext == ".ibl":
            try:
                inspect_probe(file)
            except (ValueError, OSError) as exc:
                self.issue("", str(exc))
            return
        if ext in (".gltf", ".glb"):
            check_model(
                file,
                self.project.path / "assets",
                self.issue,
                selections=self.node_selections.get(self.file),
                placements=self.instance_selections.get(self.file),
                dependencies=dependencies,
                bindings=(lambda data: self.bindings.inspect(self.file, data))
                if self.bindings and self.file in self.bindings.refs
                else None,
            )
            return
        if ext not in (".png", ".wav", ".ogg"):
            return
        with file.open("rb") as stream:
            header = stream.read(58)
        if ext == ".png" and (len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n")
                              or not all(struct.unpack(">II", header[16:24]))):
            self.issue("", "invalid PNG header")
        if ext == ".wav" and (header[:4] != b"RIFF" or header[8:12] != b"WAVE"):
            self.issue("", "invalid WAV header")
        if ext == ".ogg":
            # The identification packet occupies the entire first page.
            # The player checks every page's length and checksum on load.
            if (size <= 58 or header[:6] != b"OggS\x00\x02" or
                    header[26:39] != b"\x01\x1e\x01vorbis\x00\x00\x00\x00"):
                self.issue("", "expected an Ogg Vorbis stream")
            elif header[39] not in (1, 2) or not 8000 <= int.from_bytes(header[40:44], "little") <= 48000:
                self.issue("", "expected mono or stereo Vorbis at 8–48 kHz")


def validate(project: Project, *, mounted_assets=None) -> dict:
    check = Check(project)
    check.bindings = Bindings(project, check.rules)
    check.asset_names = mounted_assets
    remaining = set(mounted_assets) if mounted_assets is not None else None
    check.manifest()
    dependencies = DependencySizes()
    counts = {"scenes": 0, "tests": 0, "assets": 0}
    for folder in counts:
        # Resolve prefab bindings before checking their model and collision selections.
        for name, file in sorted(
            check.inputs(folder), key=lambda row: (row[1].suffix.lower() in (".glb", ".gltf"), row[1])
        ):
            if folder != "tests" and any(p.startswith(".") or p == "__pycache__" for p in name.split("/")):
                continue
            check.file = name
            counts[folder] += 1
            try:
                # The directory walk precedes sorting. A link may have been
                # substituted since then, including to another local file.
                info = file.lstat()
                if redirected(info) or (resolved := file.resolve()) != file:
                    check.issue("", "file outside project or redirected project input")
                    continue
                if folder == "assets":
                    if remaining is not None:
                        # Windows Path equality ignores case. The player data
                        # map and scene references use exact portable names.
                        if resolved.relative_to(project.path).as_posix() != name:
                            check.issue("", "non-canonical asset path during validation")
                            continue
                        if name not in remaining:
                            check.issue("", "new asset during validation, scan the project again")
                        else:
                            remaining.remove(name)
                    check.asset(file, size=info.st_size, dependencies=dependencies)
                elif folder == "scenes":
                    check.scene(read_object(file))
                else:
                    validate_replay(project, read_object(file), check.file)
            except Problem as exc:
                check.issue(exc.details.get("path", ""), str(exc))
            except (OSError, RecursionError) as exc:
                check.issue("", str(exc))
    if remaining:
        check.file = min(remaining)
        check.issue("", "missing or inaccessible asset during validation, scan the project again")
    for file in dependencies.changed(project.path / "assets"):
        check.file = file.relative_to(project.path).as_posix()
        check.issue("", "shared model dependency changed or became inaccessible during validation")
    check.issues.extend(check.bindings.issues)
    return {
        "ok": not check.issues,
        **counts,
        "issues": check.issues,
        **({"soundBanks": check.sound_banks} if check.sound_banks else {}),
        **({"partitions": check.partitions} if check.partitions else {}),
        **({"acousticScenes": check.acoustic_scenes} if check.acoustic_scenes else {}),
    }
