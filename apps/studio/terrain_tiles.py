"""Match the generated grid in a scene and publish a separate editable revision."""

from copy import deepcopy
from pathlib import PurePosixPath
import sys

from toolchain.assets import terrain as compiler
from toolchain.assets.publish import publish as install
from toolchain.build.identity import digest
from toolchain.paths import TOOLS
from toolchain.projects.project import parse_object
from . import terrain, writeback
from .collision_mesh import mounted_bytes, MAX_BYTES
from .document import require


def tile_geometry(s, x, z):
    from toolchain.assets.terrain_mesh import simplify

    coarse = None
    if s.lod:
        reduced, _ = simplify(s.height[compiler.tile_region(s, x, z)], s.lod["error"], s.lod["step"])
        if reduced is not None and len(reduced) < 2 * s.tile * s.tile:
            coarse = reduced
    return compiler.tile_models(s, x, z, coarse=coarse)


def mismatch(condition, name):
    require(condition, "场景中的地块与源配方不符，请检查或重新生成。", "terrain_mismatch", file=name)


def output_paths(project, out):
    assets = compiler._outputs(project, out)
    folder = "art/terrain/" + out[7:]
    path = compiler._path(project, folder)
    require(not path.exists() and not path.is_symlink(), "另存目录已有内容，请换一个场景名。", "exists", file=folder)
    return assets, folder


def mounted_scene(session, name):
    path = compiler._path(session.project, name)
    known = session.versions["resources"].get(name)
    require(known and path.is_file() and path.stat().st_size <= 8 * 1024**2, "分区源场景不可用。", file=name)
    raw = path.read_bytes()
    require(digest(raw) == known, "分区源场景有外部修改，请刷新。", "source_conflict", file=name)
    return parse_object(raw, name)


class Grid:
    def __init__(self, session, recipe):
        if str(TOOLS / "python") not in sys.path:
            sys.path.insert(0, str(TOOLS / "python"))
        from toolchain.assets.terrain_edit import Editor
        from toolchain.assets.terrain_surface import Landscape

        self.session = session
        project = self.project = session.project
        scene = session.doc.scene
        require(
            scene.startswith("scenes/") and scene.endswith("/main.json") and scene.count("/") == 2,
            "请打开由地形工具生成的主场景。",
            "terrain_scene",
        )
        self.base = scene.rsplit("/", 1)[0]
        self.assets = "assets/terrain/" + self.base[7:] + "/"
        self.entry = scene
        self.source = session.doc.docs[scene]
        receipt = compiler.origin_file(self.base)
        marker = compiler._path(project, receipt)
        index = None
        self.stamp = None
        if marker.exists():
            index = compiler._read_recipe(marker)
            mismatch(
                index.get("format") == "ifscape.terrain-source/1" and isinstance(index.get("media"), dict), receipt
            )
            self.stamp = digest(compiler._json(index))
            if recipe:
                mismatch(index.get("recipe") == recipe, receipt)
            recipe = index.get("recipe")
        require(recipe, "这份地形没有来源回执，请手动选择原配方。", "need_recipe")
        self.recipe = recipe
        self.value, self.spec = terrain.read_recipe(project, recipe)
        self.surface = s = Landscape(project, terrain.path_for(project, recipe, recipe=True), self.value, editable=True)
        self.editor = Editor(s)
        self.signature = compiler.receipt(recipe, self.value, s.inputs, {})["source"]
        self.media = {}
        if index:
            require(
                self.signature == index.get("source"),
                "配方或原始图片有改动，请先基于新配方重新生成。",
                "source_conflict",
                file=recipe,
            )
            self.media = index["media"]
        else:
            # One-time proof for a pre-receipt terrain. A stale height map
            # must not silently become the source of a hand-edited scene.
            for name, raw in s.textures():
                self.media[name] = digest(raw)
        self.check_media("base.png")
        self.check_media("normal.png")
        self.check_media("surface.png")
        self.partitioned = s.partition is not None
        nx, nz = s.cols // s.tile, s.rows // s.tile
        self.tiles = [(x, z) for z in range(nz) for x in range(nx)]
        self.labels = {}
        self.ids = {}
        self.cells = {}
        self.meshes = {}
        self.models = {}
        self.ranges = {}
        self.centers = {}
        if self.partitioned:
            cells = self.source.get("partition", {}).get("cells", [])
            look = {row["id"]: row for row in cells}
        else:
            look = {row["id"]: row for row in self.source["entities"]}
        for x, z in self.tiles:
            label = f"{s.identifier}_{x}_{z}"
            self.labels[x, z] = label
            row = look.get(label)
            mismatch(row, label)
            if self.partitioned:
                path = self.base + f"/{x}_{z}.json"
                mismatch(row["scene"] == path and row.get("origin", [0, 0, 0]) == [0, 0, 0], path)
                self.cells[x, z] = path
                child = mounted_scene(session, path)
                row = next((v for v in child["entities"] if v["id"] == "surface"), None)
                mismatch(row, path)
                label += "/surface"
            self.ids[label] = (x, z)
            near, far = f"{x}_{z}.glb", f"{x}_{z}_far.glb"
            if not index:
                _, a, b = tile_geometry(s, x, z)
                self.media[near] = digest(a)
                if b:
                    self.media[far] = digest(b)
            self.check_media(near)
            if far in self.media:
                mismatch(s.lod, far)
                self.check_media(far)
            mesh = row.get("mesh", {})
            self.meshes[x, z] = {
                k: v for k, v in mesh.items() if k not in ("model", "lodModel", "lodDistance", "fadeDistance")
            }
            expected = self.assets + far if far in self.media else ""
            mismatch(mesh.get("model") == self.assets + near and mesh.get("lodModel", "") == expected, label)
            self.models[mesh["model"]] = (x, z)
            raw = s.height[compiler.tile_region(s, x, z)]
            center = compiler.tile_center(s, x, z, float(raw.min()), float(raw.max()))
            self.ranges[x, z] = float(raw.min()), float(raw.max())
            self.centers[x, z] = center
            mismatch(
                row.get("position") == center
                and not row.get("parent")
                and row.get("rotation", [0] * 3) == [0] * 3
                and row.get("scale", [1] * 3) == [1] * 3
                and not row.get("prefab")
                and row.get("visible", True),
                label,
            )
        self.indexed = index is not None
        from .terrain_contacts import Contacts
        from .terrain_groves import Groves

        self.contacts = Contacts(self)
        self.groves = Groves(self)

    def check_media(self, name):
        expected = self.media.get(name)
        path = self.assets + name
        mismatch(isinstance(expected, str) and self.session.versions["resources"].get(path) == expected, path)

    def verify(self):
        self.groves.verify()
        _, spec = terrain.read_recipe(self.project, self.recipe)
        require(spec == self.spec, "地形配方已在外部修改。", "source_conflict", file=self.recipe)
        if self.stamp:
            path = compiler._path(self.project, compiler.origin_file(self.base))
            require(
                self.stamp == digest(compiler._json(compiler._read_recipe(path))),
                "地形生成回执已变化。",
                "source_conflict",
            )
        for name, stamp in self.surface.inputs.items():
            path = compiler._path(self.project, name)
            require(
                path.is_file() and path.stat().st_size == stamp[0] and compiler._content(path.read_bytes()) == stamp,
                "地形源图有外部修改，请重新打开。",
                "source_conflict",
                file=name,
            )

    def recipe_files(self, folder):
        from toolchain.assets.terrain_surface import encode

        s = self.surface
        value = deepcopy(self.value)
        base = PurePosixPath(self.recipe).parent
        inputs = {}
        for layer in value.get("layers", []):
            for key in ("albedo", "normal", "orm", "relief", "mask"):
                path = layer.get(key)
                if not path or path.startswith("#"):
                    continue
                if not path.startswith(("art/", "assets/")):
                    path = layer[key] = (base / path).as_posix()
                inputs[path] = s.inputs[path]
        value["height"] = "height.png"
        files = {folder + "/height.png": encode(s.samples)}
        value.pop("paint", None)
        if s.paint[:, :, 3].any():
            value["paint"] = "paint.png"
            files[folder + "/paint.png"] = encode(s.paint)
        inputs.update((k, compiler._content(v)) for k, v in files.items())
        recipe = folder + "/terrain.json"
        files[recipe] = compiler._json(value)
        require(len(files[recipe]) <= terrain.RECIPE_BYTES, "派生配方超过 2 MiB。")
        return files, compiler.receipt(recipe, value, inputs, {})

    def outputs(self, out, assets, folder, strokes):
        sources, index = self.recipe_files(folder)
        yield from sources.items()
        replay = dict(scene=self.entry, recipe=self.recipe, strokes=strokes)
        if self.contacts.chosen:
            replay["follow"] = self.contacts.chosen
        if self.groves.chosen:
            replay["replant"] = self.groves.chosen
        yield folder + "/strokes.json", compiler._json(replay)
        media = index["media"]

        def emit(name, raw=None):
            if raw is None:
                raw = mounted_bytes(self.session, self.assets + name, MAX_BYTES)
            media[name] = digest(raw)
            return assets + "/" + name, raw

        for name in ("base.png", "normal.png", "surface.png"):
            yield emit(name)
        main = deepcopy(self.source)
        self.contacts.apply(main)
        yield from self.groves.outputs(main, out + "/main.json")
        if self.partitioned:
            look = {row["id"]: row for row in main["partition"]["cells"]}
        else:
            look = {row["id"]: row for row in main["entities"]}
        for x, z in self.tiles:
            label = self.labels[x, z]
            row = look[label]
            if self.partitioned:
                cell = row
                child = mounted_scene(self.session, self.cells[x, z])
                row = next(v for v in child["entities"] if v["id"] == "surface")
            mesh = row["mesh"]
            near, far = f"{x}_{z}.glb", f"{x}_{z}_far.glb"
            a = b = None
            has_lod = far in self.media
            if (x, z) in self.editor.dirty:
                s = self.surface
                center, a, b = tile_geometry(s, x, z)
                row["position"] = center
                has_lod = b is not None
                if self.partitioned:
                    heights = s.height[compiler.tile_region(s, x, z)]
                    lo, hi = float(heights.min()), float(heights.max())
                    cell.update(
                        size=[s.span[0], max(0.01, hi - lo), s.span[1]], center=[center[0], (lo + hi) * 0.5, center[2]]
                    )
            yield emit(near, a)
            mesh["model"] = assets + "/" + near
            if has_lod:
                yield emit(far, b)
                mesh["lodModel"] = assets + "/" + far
                mesh.setdefault("lodDistance", self.surface.lod["distance"])
                mesh.setdefault("fadeDistance", self.surface.lod["fade"])
            else:
                for k in ("lodModel", "lodDistance", "fadeDistance"):
                    mesh.pop(k, None)
            if self.partitioned:
                cell["scene"] = out + f"/{x}_{z}.json"
                yield cell["scene"], compiler._json(child)
        yield compiler.origin_file(out), compiler._json(index)
        yield out + "/main.json", compiler._json(main)

    def publish(self, out, *, strokes):
        def verify():
            self.verify()
            output_paths(self.project, out)
            writeback.check_version(self.project, self.session.stamp)

        assets, folder = output_paths(self.project, out)
        files = []

        def stream():
            for name, raw in self.outputs(out, assets, folder, strokes):
                files.append(name)
                yield name, raw

        verify()
        install(self.project, stream(), check=verify)
        return dict(files=files, entry=out + "/main.json", recipe=folder + "/terrain.json")
