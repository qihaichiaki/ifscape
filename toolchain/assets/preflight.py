"""Inspect a portable GLB and its gameplay contract before publishing it."""

from __future__ import annotations

import argparse
from collections import Counter
import math
import mmap
from pathlib import Path

from toolchain.projects.project import Problem, read_object
from toolchain.workspace.workspace import guard

from .models import _metadata
from .materials import EXTENSIONS, extension_problems
from .preflight_data import Streams, objects, ref, require


def register(actions):
    parser = actions.add_parser("preflight", help="Check a self-contained GLB, rig, clips and budgets",
                                allow_abbrev=False)
    parser.add_argument("file", type=Path)
    parser.add_argument("--recipe", type=Path, help="Blender recipe or standalone model requirements")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def recipe(file: Path) -> dict:
    return requirements(file, read_object(guard(file)))


def requirements(file: Path, spec: dict) -> dict:
    def valid(condition, path, message):
        if not condition:
            raise Problem("invalid_recipe", message, file=str(file), path=path)

    def fields(value, path, supported):
        valid(isinstance(value, dict), path, "Expected an object")
        for key in value:
            valid(key in supported, f"{path}/{key}", f"Unknown recipe field {key!r}")

    def name(key):
        return isinstance(key, str) and key.strip() and "\0" not in key

    fields(
        spec,
        "",
        {"source", "output", "collection", "animations", "clips", "sockets", "materials", "budget", "fbx", "copyright"},
    )
    for key in ("source", "output", "collection", "copyright"):
        if key in spec:
            valid(name(spec[key]), "/" + key, "Expected a non-empty name")
    mode = spec.get("animations", "actions")
    valid(mode in ("actions", "tracks", "none"), "/animations", "Choose actions, tracks or none")
    is_fbx = spec.get("source", "").lower().endswith(".fbx")
    if "fbx" in spec or is_fbx:
        valid(is_fbx, "/source", "FBX options require a .fbx source")
        valid("collection" not in spec, "/collection", "FBX imports the complete file. Omit collection.")
        valid(mode != "tracks", "/animations", "Choose actions or none for FBX")
        options = spec.get("fbx", {})
        fields(options, "/fbx", {"scale", "up", "forward", "textures", "rename", "motionOnly"})
        motion = options.get("motionOnly", False)
        valid(type(motion) is bool, "/fbx/motionOnly", "Expected a boolean")
        if motion:
            valid(mode == "actions", "/animations", "A motion library requires actions")
            valid(
                not options.get("textures") and not spec.get("materials"),
                "/fbx/motionOnly",
                "Motion-only FBX files contain no materials or textures",
            )
        scale = options.get("scale", 1)
        valid(
            type(scale) in (int, float) and 0.001 <= scale <= 1000,
            "/fbx/scale",
            "Choose a scale multiplier between 0.001 and 1000",
        )
        axes = ("X", "Y", "Z", "-X", "-Y", "-Z")
        if "up" in options or "forward" in options:
            valid(
                options.get("up") in axes
                and options.get("forward") in axes
                and options["up"][-1] != options["forward"][-1],
                "/fbx",
                "Supply both up and forward on different axes, e.g. Y and -Z",
            )
        for field in ("textures", "rename"):
            pairs = options.get(field, {})
            valid(
                isinstance(pairs, dict) and all(name(k) and name(v) for k, v in pairs.items()),
                "/fbx/" + field,
                "Expected a map of non-empty names",
            )
        valid(not options.get("rename") or mode != "none", "/fbx/rename", "Static imports cannot rename actions")
        valid(
            len({k.casefold() for k in options.get("textures", {})}) == len(options.get("textures", {})),
            "/fbx/textures",
            "FBX texture names must be unique, ignoring case",
        )
    for key in ("sockets", "materials"):
        names = spec.get(key, [])
        valid(isinstance(names, list) and all(map(name, names)) and len(names) == len(set(names)),
              "/" + key, "Expected an array of unique names")
    limits = spec.get("budget", {})
    fields(limits, "/budget", {"triangles", "draws", "joints", "bytes"})
    for key, value in limits.items():
        valid(type(value) is int and value >= 0, "/budget/" + key, "Expected a non-negative integer")
    clips = spec.get("clips", {})
    valid(isinstance(clips, dict), "/clips", "Expected clips keyed by animation name")
    valid(not clips or mode != "none", "/animations", "Static recipes cannot require clips")
    for key, rule in clips.items():
        path = "/clips/" + key
        valid(name(key), path, "Expected an animation name")
        fields(rule, path, {"duration", "loop"})
        duration = rule.get("duration", 0)
        valid(type(duration) in (int, float) and 0 <= duration < math.inf,
              path + "/duration", "Duration is a non-negative number in seconds")
        valid(type(rule.get("loop", False)) is bool, path + "/loop", "Expected a boolean")
    return spec


def notices(*values):
    """Keep whole, original notices. A second bake must not append the same block twice."""
    text = ""
    for block in values:
        if block is None:
            continue
        require(isinstance(block, str) and "\0" not in block, "/asset/copyright", "Expected glTF copyright text")
        if block and f"\n{block}\n" not in f"\n{text}\n":
            text = text + "\n" + block if text else block
    return text


class Audit:
    def __init__(self, data, streams, spec):
        self.doc = data
        self.streams = streams
        self.spec = spec
        self.nodes = objects(data, "nodes")
        self.meshes = objects(data, "meshes")
        self.skins = objects(data, "skins")
        self.materials = objects(data, "materials")
        self.issues = []
        self.warnings = []
        self.used_materials = set()
        self.missing_uv = set()
        self.missing_tangent = set()
        self.morphs = {}

    def issue(self, path, message, *, warning=False, **detail):
        bucket = self.warnings if warning else self.issues
        bucket.append({"path": path, "message": message, **detail})

    def graph(self):
        """Select the same scene and node instances as rendering/gltf.cpp."""
        parents = {}
        names = Counter()
        for i, node in enumerate(self.nodes):
            path = f"/nodes/{i}"
            name = node.get("name", "")
            require(isinstance(name, str), path + "/name", "Expected a node name")
            if name:
                names[name] += 1
                if names[name] == 2:
                    self.issue(path + "/name", "Duplicate node name. Sockets use the first match.",
                               node=name, warning=name not in self.spec.get("sockets", []))
            children = node.get("children", [])
            require(isinstance(children, list), path + "/children", "Expected node indices")
            for child in children:
                ref(self.nodes, child, path + "/children")
                require(child not in parents, path + "/children", "A node cannot have two parents")
                parents[child] = i
            if "matrix" in node and any(k in node for k in ("translation", "rotation", "scale")):
                self.issue(path, "Use either a matrix or TRS")
            for prop, length in (("translation", 3), ("rotation", 4), ("scale", 3), ("matrix", 16)):
                if prop in node:
                    v = node[prop]
                    require(isinstance(v, list) and len(v) == length and
                            all(type(x) in (int, float) and abs(x) < 3.403e38 for x in v),
                            path + "/" + prop, "Invalid transform")
                    if prop == "rotation" and math.hypot(*v) < 1e-8:
                        self.issue(path + "/rotation", "Zero quaternion")
        for name in self.spec.get("sockets", []):
            if not names[name]:
                self.issue("/nodes", "Missing socket. Export its bone or empty.", node=name)
        roots = {i for i in range(len(self.nodes)) if i not in parents}
        stack, seen = list(roots), 0
        while stack:
            i = stack.pop()
            seen += 1
            stack.extend(self.nodes[i].get("children", []))
        require(seen == len(self.nodes), "/nodes", "Cyclic node hierarchy")
        scenes = objects(self.doc, "scenes")
        if scenes:
            scene = ref(scenes, self.doc.get("scene", 0), "/scene")
            selected = scene.get("nodes", [])
            require(isinstance(selected, list) and all(type(i) is int and i in roots for i in selected)
                    and len(selected) == len(set(selected)), "/scenes", "Expected distinct root node indices")
            roots = selected
        stack, active = list(roots), set()
        while stack:
            i = stack.pop()
            active.add(i)
            stack.extend(self.nodes[i].get("children", []))
        self.morph_nodes(names)
        return active

    def morph_nodes(self, node_names):
        def label(name, index, counts):
            reserved = name.startswith("#") and name[1:].isascii() and name[1:].isdigit()
            return name if name and counts[name] == 1 and not reserved else f"#{index}"

        for i, node in enumerate(self.nodes):
            path = f"/nodes/{i}"
            if "mesh" not in node:
                require("weights" not in node, path, "Morph weights require a mesh")
                continue
            mesh = ref(self.meshes, node["mesh"], path + "/mesh")
            loc = f'/meshes/{node["mesh"]}'
            primitives = objects(mesh, "primitives", loc)
            counts = {len(objects(p, "targets", loc)) for p in primitives}
            require(len(counts) <= 1, loc, "Every primitive must carry the same ordered morph targets")
            count = next(iter(counts), 0)
            extras = mesh.get("extras")
            names = extras.get("targetNames") if isinstance(extras, dict) else None
            if names is not None:
                require(isinstance(names, list) and len(names) == count and all(isinstance(v, str) for v in names),
                        loc + "/extras/targetNames", "Expected one name per morph target")
            for owner, key in ((mesh, loc), (node, path)):
                if "weights" in owner:
                    values = owner["weights"]
                    require(count and isinstance(values, list) and len(values) == count and
                            all(type(x) in (int, float) and abs(x) < 3.403e38 for x in values),
                            key + "/weights", "Expected one finite weight per morph target")
            if not count:
                continue
            names = names or [""] * count
            duplicates = Counter(names)
            labels = [label(v, j, duplicates) for j, v in enumerate(names)]
            self.morphs[i] = {"node": label(node.get("name", ""), i, node_names), "index": i, "targets": labels,
                              "weights": node.get("weights", mesh.get("weights", [0.] * count))}

    def rig(self):
        names = []
        for i, skin in enumerate(self.skins):
            path, joints = f"/skins/{i}", skin["joints"]
            group = [ref(self.nodes, j, path + "/joints").get("name", str(j)) for j in joints]
            require(len(joints) == len(set(joints)), path + "/joints", "Duplicate joint index")
            if "skeleton" in skin:
                ref(self.nodes, skin["skeleton"], path + "/skeleton")
            if "inverseBindMatrices" in skin:
                rows = self.streams.rows(skin["inverseBindMatrices"], path + "/inverseBindMatrices", "MAT4")
                require(rows.count == len(joints), path, "Expected one inverse bind matrix per joint")
            names.append(group)
        return names

    def weights(self, attrs, path, size):
        for key in ("JOINTS_0", "WEIGHTS_0"):
            require(key in attrs, path, f"Skin is missing {key}")
        joints = self.streams.rows(attrs["JOINTS_0"], path + "/JOINTS_0", "VEC4", (5121, 5123))
        weights = self.streams.rows(attrs["WEIGHTS_0"], path + "/WEIGHTS_0", "VEC4", (5126, 5121, 5123))
        require(not joints.divisor and (weights.component == 5126 or weights.divisor), path,
                "Use raw joint indices and normalized weights")
        first = None
        for i, (indices, values) in enumerate(zip(joints, weights)):
            if max(indices) >= size:
                self.issue(path + "/JOINTS_0", "Joint outside the skin palette", vertex=i, joints=size)
                break
            total = sum(values)
            if min(values) < 0 or total <= 0:
                self.issue(path + "/WEIGHTS_0", "Assign non-negative weights with a positive sum", vertex=i)
                break
            if first is None and abs(total - 1) > .002:
                first = i
        if first is not None:
            self.issue(path + "/WEIGHTS_0", "Weights will be normalized on import", vertex=first, warning=True)

    def primitive(self, obj, path, size):
        attrs = obj["attributes"]
        if "material" in obj:
            ref(self.materials, obj["material"], path + "/material")
            if "TEXCOORD_0" not in attrs:
                self.missing_uv.add(obj["material"])
            if "TANGENT" not in attrs:
                self.missing_tangent.add(obj["material"])
        fields = {"POSITION": "VEC3", "NORMAL": "VEC3", "TANGENT": "VEC4",
                  "TEXCOORD_0": "VEC2", "COLOR_0": ("VEC3", "VEC4"),
                  "WEIGHTS_0": "VEC4", "JOINTS_0": "VEC4"}
        a = path + "/attributes"
        count = self.streams.rows(attrs["POSITION"], a + "/POSITION", "VEC3").count
        for j, target in enumerate(objects(obj, "targets", path)):
            loc = f"{path}/targets/{j}"
            # An unchanged primitive can leave this slot's attributes empty.
            for key, index in target.items():
                require(key in ("POSITION", "NORMAL", "TANGENT") and key in attrs, loc + "/" + key,
                        "Expected a position, normal or tangent delta with a matching base attribute")
                delta = self.streams.rows(index, loc + "/" + key, "VEC3", sparse=True)
                require(delta.count == count, loc + "/" + key, "Expected one delta per vertex")
        for key, index in attrs.items():
            if key not in fields:
                if key.startswith(("JOINTS_", "WEIGHTS_")):
                    self.issue(a + "/" + key, "Reduce each vertex to at most four joint influences")
                else:
                    self.issue(a + "/" + key, "Attribute is not sampled by Ifscape", warning=True)
                continue
            kinds = (5121, 5123, 5126) if key in ("TEXCOORD_0", "COLOR_0", "WEIGHTS_0", "JOINTS_0") else (5126,)
            rows = self.streams.rows(index, a + "/" + key, fields[key], kinds)
            require(rows.count == count, a + "/" + key, "Attribute count differs from POSITION")
            if key in ("TEXCOORD_0", "COLOR_0") and rows.component != 5126:
                require(rows.divisor, a + "/" + key, "Use normalized integer attributes")
        if size:
            self.weights(attrs, a, size)
        if "indices" in obj:
            rows = self.streams.rows(obj["indices"], path + "/indices", "SCALAR", (5121, 5123, 5125))
            require(not rows.divisor and all(x < count for x, in rows), path + "/indices", "Invalid vertex index")
            count = rows.count
        require(count % 3 == 0, path, "Triangle index count must be divisible by three")
        return count // 3

    def geometry(self, active):
        cache = {}
        draws, triangles = 0, 0
        for i, node in enumerate(self.nodes):
            size = 0
            if "skin" in node:
                size = len(ref(self.skins, node["skin"], f"/nodes/{i}/skin")["joints"])
                require("mesh" in node, f"/nodes/{i}", "A skinned node needs a mesh")
            if "mesh" not in node:
                continue
            index = node["mesh"]
            mesh = ref(self.meshes, index, f"/nodes/{i}/mesh")
            key = index, size
            if key not in cache:
                path = f"/meshes/{index}/primitives"
                cache[key] = sum(self.primitive(p, f"{path}/{j}", size) for j, p in enumerate(mesh["primitives"]))
            if i in active:
                self.used_materials.update(p["material"] for p in mesh["primitives"] if "material" in p)
                draws += len(mesh["primitives"])
                triangles += cache[key]
        require(draws, "/scenes", "No renderable mesh in the selected scene")
        return {"triangles": triangles, "draws": draws}

    def shading(self):
        images = objects(self.doc, "images")
        textures = objects(self.doc, "textures")
        for i, image in enumerate(images):
            start, n, _ = self.streams.view(image.get("bufferView"), f"/images/{i}/bufferView")
            header = self.streams.data[start:start + min(8, n)]
            if header != b"\x89PNG\r\n\x1a\n" and not header.startswith(b"\xff\xd8\xff"):
                self.issue(f"/images/{i}", "Embed a PNG or JPEG image")
        for i, texture in enumerate(textures):
            ref(images, texture.get("source"), f"/textures/{i}/source")
        slots = []
        for i, item in enumerate(self.materials):
            path = f"/materials/{i}"
            if i in self.used_materials:
                slot = item.get("name", "")
                require(isinstance(slot, str), path + "/name", "Expected a material name")
                slots.append(slot)
            pbr = item.get("pbrMetallicRoughness", {})
            require(isinstance(pbr, dict), path, "Invalid PBR settings")
            for sub, message in extension_problems(item, len(textures)):
                self.issue(path + sub, message)
            if isinstance(item.get("extensions"), dict):
                for extension, (_, fields) in EXTENSIONS.items():
                    group = item["extensions"].get(extension)
                    if not isinstance(group, dict):
                        continue
                    brush = extension == "KHR_materials_anisotropy" and group.get("anisotropyStrength", 0)
                    needs_frame = brush or "clearcoatNormalTexture" in group
                    if needs_frame and i in self.missing_tangent:
                        self.issue(
                            path + "/extensions/" + extension,
                            "Export TANGENT for a stable brush or coat normal direction",
                            warning=True,
                        )
                    if i in self.missing_uv and (
                        any(f in group for f in fields) or (needs_frame and i in self.missing_tangent)
                    ):
                        self.issue(
                            path + "/extensions/" + extension, "A textured primitive has no TEXCOORD_0", warning=True
                        )
            for group, keys in ((pbr, ("baseColorTexture", "metallicRoughnessTexture")),
                                (item, ("normalTexture", "occlusionTexture", "emissiveTexture"))):
                for key in keys:
                    if key not in group:
                        continue
                    binding = group[key]
                    require(isinstance(binding, dict), path + "/" + key, "Expected a texture binding")
                    ref(textures, binding.get("index"), path + "/" + key)
                    if i in self.missing_uv:
                        self.issue(path + "/" + key, "A textured primitive has no TEXCOORD_0", warning=True)
                    if binding.get("texCoord", 0) != 0:
                        self.issue(path + "/" + key, "Use the first UV set (TEXCOORD_0)")
        for name in self.spec.get("materials", []):
            if name not in slots:
                self.issue("/materials", "Missing material slot on the mesh", material=name)
        return slots

    def animation(self, clip, path, name, rule):
        samplers = objects(clip, "samplers", path)
        targets = set()
        duration = 0.
        worst = {"translation": 0., "rotationDegrees": 0., "scale": 0.}
        for i, channel in enumerate(objects(clip, "channels", path)):
            loc = f"{path}/channels/{i}"
            target = channel.get("target")
            require(isinstance(target, dict), loc, "Missing animation target")
            index, prop = target.get("node"), target.get("path")
            node = ref(self.nodes, index, loc + "/target/node")
            require(prop in ("translation", "rotation", "scale", "weights"), loc,
                    "Only node translation, rotation, scale and morph weights are animated")
            require("matrix" not in node, loc, "Bake the animated node as TRS")
            require((index, prop) not in targets, loc, "Duplicate animation channel")
            targets.add((index, prop))
            sampler = ref(samplers, channel.get("sampler"), loc + "/sampler")
            times = self.streams.rows(sampler.get("input"), loc + "/input", "SCALAR")
            width = 1
            if prop == "weights":
                require(index in self.morphs, loc, "Weight channel needs a node with morph targets")
                width = len(self.morphs[index]["targets"])
                values = self.streams.rows(sampler.get("output"), loc + "/output", "SCALAR",
                                           (5126, 5120, 5121, 5122, 5123), sparse=True)
                require(values.component == 5126 or values.divisor, loc, "Use float or normalized morph weights")
            else:
                values = self.streams.rows(sampler.get("output"), loc + "/output",
                                           "VEC4" if prop == "rotation" else "VEC3")
            interpolation = sampler.get("interpolation", "LINEAR")
            require(interpolation in ("STEP", "LINEAR", "CUBICSPLINE"), loc, "Invalid interpolation mode")
            cubic = interpolation == "CUBICSPLINE"
            require(values.count == times.count * width * (3 if cubic else 1), loc, "Animation channel length mismatch")
            last = -1.
            for t, in times:
                require(t >= 0 and t > last, loc, "Expected strictly increasing non-negative key times")
                last = t
            duration = max(duration, last)
            # In CUBICSPLINE each key is [incoming tangent, value, outgoing tangent].
            start, end = values[int(cubic)], values[values.count - 1 - int(cubic)]
            key, error, tolerance = prop, math.dist(start, end), .001
            if prop == "weights":
                first = int(cubic)*width
                last_key = values.count - first - width
                error = max(abs(values[first+k][0] - values[last_key+k][0]) for k in range(width))
                worst.setdefault(prop, 0.)
            if prop == "rotation":
                for j in range(int(cubic), values.count, 3 if cubic else 1):
                    require(abs(math.hypot(*values[j]) - 1) <= .002, loc, "Expected unit rotation quaternions")
                # q and -q encode the same rotation.
                dot = abs(sum(a*b for a, b in zip(start, end))) / (math.hypot(*start) * math.hypot(*end))
                key, error, tolerance = "rotationDegrees", math.degrees(2 * math.acos(min(1., dot))), .25
            worst[key] = max(worst[key], error)
            if rule.get("loop") and error > tolerance:
                self.issue(loc, "Loop endpoints differ", animation=name, node=node.get("name", index),
                           channel=key, delta=round(error, 6))
        require(targets, path, "Animation has no channels")
        if "duration" in rule and abs(rule["duration"] - duration) > .001:
            self.issue(path, "Unexpected clip duration in seconds", animation=name,
                       expected=rule["duration"], actual=duration)
        result = {
            "name": name,
            "duration": round(duration, 6),
            "channels": len(targets),
            "seam": {k: round(v, 6) for k, v in worst.items()},
        }
        extras = clip.get("extras")
        if isinstance(extras, dict) and "ifscapeRootMotion" in extras:
            root = extras["ifscapeRootMotion"]
            _, x, *height, z, yaw = root["keys"][-1]
            result["rootMotion"] = {
                "node": root["node"],
                "keys": len(root["keys"]),
                "translation": [x, height[0] if height else 0, z],
                "yaw": yaw,
            }
            if height:
                result["rootMotion"]["vertical"] = True
        return result

    def clips(self):
        names, clips = set(), []
        rules = self.spec.get("clips", {})
        for i, clip in enumerate(objects(self.doc, "animations")):
            name = clip.get("name", str(i))
            path = f"/animations/{i}"
            require(isinstance(name, str) and name, path, "Expected a nonempty animation name")
            if name in names:
                self.issue(path + "/name", "Duplicate clip name", animation=name)
            names.add(name)
            clips.append(self.animation(clip, path, name, rules.get(name, {})))
        for key in rules:
            if key not in names:
                self.issue("/animations", "Missing clip. Check actions and NLA tracks.", animation=key)
        if self.spec.get("animations") == "none" and clips:
            self.issue("/animations", "Expected a static model")
        return clips

    def run(self, report):
        copyright = notices(self.doc["asset"].get("copyright"))
        if copyright:
            report["copyright"] = copyright
        if notices(copyright, self.spec.get("copyright")) != copyright:
            self.issue("/asset/copyright", "Missing the copyright notice in the recipe")
        required = self.doc.get("extensionsRequired", [])
        used = self.doc.get("extensionsUsed", [])
        for group in (required, used):
            require(isinstance(group, list) and all(isinstance(s, str) for s in group),
                    "/extensionsUsed", "Expected an extension list")
        for ext in sorted(
            set(required + used) - {"KHR_materials_unlit", "KHR_materials_emissive_strength", *EXTENSIONS}
        ):
            critical = ext in required or ext in ("EXT_mesh_gpu_instancing", "EXT_meshopt_compression")
            self.issue("/extensionsUsed", "Unsupported glTF extension", warning=not critical, extension=ext)
        active = self.graph()
        if self.morphs:
            report["morphs"] = list(self.morphs.values())
        report["skinJoints"] = self.rig()
        if self.spec.get("fbx", {}).get("motionOnly"):
            require(
                not self.meshes and not self.materials and not report["images"],
                "/meshes",
                "Export a pure skeleton and takes for a motion library",
            )
            require(report["skinJoints"] and all(report["skinJoints"]), "/skins", "Expected a skeleton")
            require(report["animations"], "/animations", "Expected at least one skeletal animation")
            require(
                all(i in active for skin in self.skins for i in skin["joints"]),
                "/skins",
                "Motion library joints must belong to the active scene",
            )
            report.update(triangles=0, draws=0, assetKind="motionLibrary")
        else:
            report.update(self.geometry(active))
        report["materialSlots"] = self.shading()
        report["clips"] = self.clips()
        report["nodes"] = len(self.nodes)
        report["sockets"] = self.spec.get("sockets", [])
        report["warnings"] = self.warnings
        for key, maximum in self.spec.get("budget", {}).items():
            actual = max(report["joints"], default=0) if key == "joints" else report[key]
            if actual > maximum:
                self.issue("/budget/" + key, "Model exceeds budget", limit=maximum, actual=actual)
        if self.issues:
            raise Problem("preflight_failed", f"Found {len(self.issues)} model issues",
                          file=report["file"], issues=self.issues, warnings=self.warnings)
        return report


def inspect(file: Path, spec=None):
    from .art import describe

    file = guard(file)
    if file.suffix.lower() != ".glb" or not file.is_file():
        raise Problem("bad_model", "Preflight expects an existing .glb file.", file=str(file))
    doc, size = _metadata(file)
    buffers = objects(doc, "buffers")
    require(size and len(buffers) == 1 and "uri" not in buffers[0], "/buffers",
            "Export one self-contained binary GLB")
    for i, item in enumerate(objects(doc, "images")):
        require("uri" not in item, f"/images/{i}", "Embed images in the binary chunk")
    report = describe(file, motion_only=(spec or {}).get("fbx", {}).get("motionOnly", False))
    with file.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return Audit(doc, Streams(doc, data), spec or {}).run(report)


def dispatch(args):
    return inspect(args.file, recipe(args.recipe) if args.recipe else None)
