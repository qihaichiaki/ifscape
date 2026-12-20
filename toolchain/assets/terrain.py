"""Plan and publish portable, separately streamable heightfield geometry."""

from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
import sys

from toolchain.paths import TOOLS
from toolchain.projects.partition import check_partition
from toolchain.projects.prefabs import PrefabLibrary
from toolchain.projects.project import Problem, Project, parse_object
from toolchain.projects.validate import Check
from toolchain.workspace.workspace import policy
from .partition import groups
from .prefab import scene_file
from .publish import publish as install


def register(actions):
    p = actions.add_parser(
        "terrain", allow_abbrev=False, help="Plan a heightfield or bake seam-matched GLB terrain tiles into a new scene"
    )
    p.add_argument("project", nargs="?", help="project path or name")
    p.add_argument("--recipe", required=True, help="project-relative terrain JSON, e.g. art/ridge/terrain.json")
    p.add_argument("--scene", help="optionally add to a copy of an existing scenes/*.json")
    p.add_argument("--out", help="new scenes/<name> and assets/terrain/<name>, omit for planning only")
    p.add_argument("--preview", help="write a new PNG overview with +X right, +Z down")
    p.add_argument(
        "--at",
        type=float,
        nargs=2,
        metavar=("X", "Z"),
        action="append",
        help="sample world height, normal and layer mix, repeatable",
    )
    p.add_argument("--full", action="store_true", help="report each tile, including far tessellation bounds")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _path(project, name):
    if (
        not isinstance(name, str)
        or any(c in name for c in ":\\\0")
        or any(
            not p
            or p.startswith(".")
            or p.endswith((" ", "."))
            or os.path.isreserved(p)
            or p.casefold() in {"feedback", "userdata", "__pycache__"}
            for p in name.split("/")
        )
    ):
        raise Problem("bad_terrain", "Expected a canonical project-relative path.", file=name)
    file = policy().guard_project(project.path / name)
    if not file.is_relative_to(project.path) or file.relative_to(project.path).as_posix() != name:
        raise Problem("bad_terrain", "Unexpected terrain path.", file=name)
    return file


def _read_recipe(file):
    if file.suffix != ".json" or not file.is_file() or file.stat().st_size > 2 * 1024 * 1024:
        raise Problem("bad_terrain", "Expected a JSON recipe of at most 2 MiB.", file=str(file))
    return parse_object(file.read_bytes(), str(file))


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _outputs(project, out):
    if not isinstance(out, str) or out.count("/") != 1 or not out.startswith("scenes/"):
        raise Problem("bad_output", "Choose a new scenes/<name> directory.")
    assets = "assets/terrain/" + out[7:]
    for name in (assets, out, origin_file(out)):
        if len(name.encode("utf-8", "replace")) > 190:
            raise Problem("bad_output", "Shorten the terrain output directory name.")
        path = _path(project, name)
        if path.exists() or path.is_symlink():
            raise Problem("exists", "Use a new terrain destination.", file=name)
    return assets


def _content(data):
    return len(data), sha256(data).hexdigest()


def tile_region(surface, x, z):
    side = surface.tile
    return slice(z * side, (z + 1) * side + 1), slice(x * side, (x + 1) * side + 1)


def origin_file(out):
    return f"art/terrain/{out[7:]}.origin.json"


def receipt(recipe, value, inputs, assets):
    """Bind an authoring recipe to generated media without shipping source paths."""
    stable = json.dumps([value, inputs], allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return {
        "format": "ifscape.terrain-source/1",
        "recipe": recipe,
        "source": sha256(stable).hexdigest(),
        "media": assets,
    }


def tile_center(s, x, z, lo, hi):
    y = round((lo + hi) * 0.5 / s.qy) * s.qy if s.qy else 0.0
    return [float(s.x[x * s.tile + s.tile // 2]), y, float(s.z[z * s.tile + s.tile // 2])]


def tile_models(s, x, z, *, coarse=None):
    """Shared exact near geometry for one-tile drafts and final publication."""
    from .terrain_mesh import hierarchy, pack, project
    from .terrain_surface import encode

    region = tile_region(s, x, z)
    original = s.height[region]
    lo, hi = float(original.min()), float(original.max())
    center = tile_center(s, x, z, lo, hi)
    axes = s.x[region[1]] - center[0], s.z[region[0]] - center[2]
    heights = original - center[1]
    normal = s.normal[region]
    weights = encode(s.weights[region])
    material = s.material(x * s.tile, z * s.tile)
    target = project(heights, normal, coarse) if coarse is not None and s.lod["fade"] > 0 else None
    near = pack(heights, normal, hierarchy(s.tile)[-1], axes, material, weights, level=target)
    far = pack(heights, normal, coarse, axes, material, weights) if coarse is not None else None
    return center, near, far


class Plan:
    def __init__(self, project, recipe, value, scene, out, samples, full):
        from .terrain_surface import Landscape

        self.project = project
        self.recipe = recipe
        self.value = deepcopy(value)
        self.out = out
        self.assets = _outputs(project, out) if out is not None else None
        source = _path(project, recipe)
        if source.suffix != ".json":
            raise Problem("bad_terrain", "Use a .json terrain recipe.")
        surface = self.landscape = Landscape(project, source, self.value)
        self.inputs = surface.inputs.copy()
        self.minimum = float(surface.height.min())
        self.maximum = float(surface.height.max())
        self.nx = surface.cols // surface.tile
        self.nz = surface.rows // surface.tile
        self.main, names = self._base(scene)
        if surface.partition is not None:
            if "partition" in self.main:
                raise Problem("bad_terrain", "Choose a base without an existing partition.")
            check = Check(project)
            check_partition(check, dict(surface.partition, cells=[]), dict.fromkeys(names, "/entities"))
            if check.issues:
                raise Problem("bad_terrain", "Invalid terrain partition.", issues=check.issues)
            if scene is None:
                self._streaming_camera(surface.partition.get("loadDistance", 32))
        records = []
        bound = 0.0
        near = far = 0
        per_tile = 2 * surface.tile * surface.tile
        occupied = set()
        if "partition" in self.main:
            occupied = {row["id"] for row in self.main["partition"]["cells"]}
        for x, z, name, area in self._tiles():
            if name in names or name in occupied or (surface.partition is not None and name in self.prefixes):
                raise Problem("bad_terrain", "Reserved terrain ID is in use. Choose another id.", entity=name)
            heights = surface.height[area]
            reduced, error = self._coarse(heights)
            count = len(reduced) if reduced is not None else per_tile
            near += per_tile
            far += count
            bound = max(bound, error)
            record = dict(
                id=name,
                tile=[x, z],
                triangles=per_tile,
                lodTriangles=count,
                lodError=error,
                minimum=float(heights.min()),
                maximum=float(heights.max()),
            )
            records.append(record)
        self.records = records
        self.report = dict(
            schema="ifscape.terrain/1",
            action="terrain",
            project=project.id,
            recipe=recipe,
            scene=scene,
            entry=out + "/main.json" if out else None,
            preview=True,
            origin=surface.origin,
            size=surface.size,
            step=surface.step,
            span=surface.span,
            resolution=[surface.cols + 1, surface.rows + 1],
            bits=surface.bits,
            units=[surface.qx, surface.qy, surface.qz],
            tile=surface.tile,
            tiles=[self.nx, self.nz],
            tileCount=len(records),
            layers=[dict(name=name, coverage=c) for name, c in zip(surface.layers, surface.coverage)],
            minimum=self.minimum,
            maximum=self.maximum,
            collision=surface.collision,
            triangles=near,
            lodTriangles=far,
            lodError=bound,
            partition=surface.partition is not None,
            inputs=[
                dict(file=path, bytes=length, sha256=digest) for path, (length, digest) in sorted(self.inputs.items())
            ],
            samples=[self.sample(*point) for point in samples],
        )
        if full:
            self.report["detail"] = records

    def _base(self, scene):
        self.prefixes = set()
        if scene is not None:
            name, data = scene_file(self.project, scene)
            raw = _path(self.project, name).read_bytes()
            if parse_object(raw, name) != data:
                raise Problem("source_conflict", "Scene changed while planning.", file=name)
            self.inputs[name] = _content(raw)
            library = PrefabLibrary(self.project)
            check = Check(self.project)
            check.file = name
            check.scene(data, library=library)
            if check.issues:
                raise Problem("invalid_scene", "Repair the base scene before adding terrain.", issues=check.issues[:24])
            nodes, _, _ = groups(data, library)
            self.inputs.update({k: _content(v) for k, v in library.files.items()})
            self.prefixes = {k.partition("/")[0] for k in nodes}
            return data, set(nodes)
        s = self.landscape
        w, _, d = s.size
        x, _, z = s.origin
        center = [x + 0.5 * w, (self.minimum + self.maximum) * 0.5, z + 0.5 * d]
        span = max(w, d, self.maximum - self.minimum, 1)
        eye = [center[0], self.maximum + 0.32 * span, center[2] + 0.68 * span]
        camera = dict(eye=eye, target=center, near=max(0.025, span / 5000), far=span * 4, fov=56)
        env = dict(
            fogStart=span * 0.65,
            fogEnd=span * 2.2,
            shadowSize=max(8, span * 0.32),
            shadowCascades=2,
            samples=4,
            filmic=True,
            horizonOcclusion=True,
            ambientOcclusion=0.75,
            temporalAA=True,
        )
        return dict(name=s.identifier, entities=[], camera3d=camera, environment=env), set()

    def _streaming_camera(self, distance):
        from .terrain_view import camera

        game = self.project.game
        width, height = game.get("width", 1280), game.get("height", 720)
        if any(type(v) is not int or not 1 <= v <= 65536 for v in (width, height)):
            raise Problem("bad_terrain", "Repair game.json width and height before framing the terrain.")
        aspect = width / height
        self.main["camera3d"] = camera(self.landscape, distance, aspect)
        if distance > 0:
            self.main["environment"].update(
                fogStart=distance * 0.68,
                fogEnd=distance,
                shadowSize=max(4, min(distance * 0.55, max(self.landscape.size))),
            )

    def _tiles(self):
        s = self.landscape
        for z in range(self.nz):
            for x in range(self.nx):
                yield x, z, f"{s.identifier}_{x}_{z}", tile_region(s, x, z)

    def _coarse(self, height):
        if not self.landscape.lod:
            return None, 0.0
        from .terrain_mesh import simplify

        lod = self.landscape.lod
        return simplify(height, lod["error"], lod["step"])

    def preview(self):
        return self.landscape.preview()

    def sample(self, x, z):
        return self.landscape.sample(x, z)

    def _files(self):
        s = self.landscape
        main = deepcopy(self.main)
        if s.partition is not None:
            main["partition"] = dict(s.partition, cells=[])
        media = {}
        for name, data in s.textures():
            media[name] = sha256(data).hexdigest()
            yield self.assets + "/" + name, data
        for (x, z, label, region), record in zip(self._tiles(), self.records):
            lo, hi = record["minimum"], record["maximum"]
            model = self.assets + f"/{x}_{z}.glb"
            mesh = dict(model=model)
            coarse = None
            if s.lod and record["lodTriangles"] < record["triangles"]:
                coarse, _ = self._coarse(s.height[region])
            center, near_data, far_data = tile_models(s, x, z, coarse=coarse)
            media[f"{x}_{z}.glb"] = sha256(near_data).hexdigest()
            yield model, near_data
            if far_data is not None:
                far = self.assets + f"/{x}_{z}_far.glb"
                mesh.update(lodModel=far, lodDistance=s.lod["distance"], fadeDistance=s.lod["fade"])
                media[f"{x}_{z}_far.glb"] = sha256(far_data).hexdigest()
                yield far, far_data
            entity = dict(id=label, position=center, mesh=mesh)
            if s.collision:
                entity["body3d"] = dict(shape="mesh", category=s.category)
            if s.partition is None:
                main["entities"].append(entity)
            else:
                path = self.out + f"/{x}_{z}.json"
                main["partition"]["cells"].append(
                    dict(
                        id=label,
                        scene=path,
                        size=[s.span[0], max(0.01, hi - lo), s.span[1]],
                        center=[center[0], 0.5 * (lo + hi), center[2]],
                    )
                )
                entity["id"] = "surface"
                yield path, _json(dict(name=label, entities=[entity]))
        yield origin_file(self.out), _json(receipt(self.recipe, self.value, s.inputs, media))
        yield self.out + "/main.json", _json(main)

    def _verify(self, write_recipe):
        _outputs(self.project, self.out)
        file = _path(self.project, self.recipe)
        if write_recipe:
            if not self.recipe.startswith("art/") or file.exists() or file.is_symlink():
                raise Problem("bad_output", "Store a new terrain recipe under art/.", file=self.recipe)
        elif _json(_read_recipe(file)) != _json(self.value):
            raise Problem("source_conflict", "Terrain recipe changed.", file=self.recipe)
        for name, stamp in self.inputs.items():
            path = _path(self.project, name)
            if not path.is_file() or path.stat().st_size != stamp[0] or _content(path.read_bytes()) != stamp:
                raise Problem("source_conflict", "Terrain source changed after planning.", file=name)


def plan(project, recipe, value, *, scene=None, out=None, samples=(), full=False):
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        return Plan(project, recipe, value, scene, out, samples, full)
    except ImportError as exc:
        raise Problem("missing_tools", "Terrain compilation requires NumPy and Pillow.") from exc
    except (ValueError, OSError, OverflowError) as exc:
        raise Problem("bad_terrain", str(exc)) from exc


def publish(prepared, *, write_recipe=False):
    files = []
    size = 0

    def stream():
        nonlocal size
        if write_recipe:
            raw = _json(prepared.value)
            if len(raw) > 2 * 1024 * 1024:
                raise Problem("bad_terrain", "Recipe exceeds 2 MiB.")
            files.append(prepared.recipe)
            size += len(raw)
            yield prepared.recipe, raw
        for name, data in prepared._files():
            files.append(name)
            size += len(data)
            yield name, data

    def check():
        prepared._verify(write_recipe)

    check()
    install(prepared.project, stream(), check=check)
    return {**prepared.report, "preview": False, "files": files, "bytes": size}


def dispatch(args):
    project = Project.load(args.project)
    source = _path(project, args.recipe)
    value = _read_recipe(source)
    preview = policy().guard_project(os.path.expanduser(args.preview)) if args.preview else None
    if preview and (preview.suffix.lower() != ".png" or preview.exists() or preview.is_symlink()):
        raise Problem("bad_output", "Choose a new PNG path.", file=str(preview))
    prepared = plan(project, args.recipe, value, scene=args.scene, out=args.out, samples=args.at or (), full=args.full)
    if (
        preview
        and args.out
        and any(preview.is_relative_to(project.path / name) for name in (args.out, prepared.assets))
    ):
        raise Problem("bad_output", "Place previews outside both generated directories.")
    if preview:
        image = prepared.preview()
    result = publish(prepared) if args.out else dict(prepared.report)
    if not args.full and "files" in result:
        result["fileCount"] = len(result.pop("files"))
    if preview:
        preview.parent.mkdir(parents=True, exist_ok=True)
        with preview.open("xb") as file:
            file.write(image)
        result["image"] = str(preview)
    return result
