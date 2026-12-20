"""Project one stroke across the full-resolution terrain tiles it actually hits.

Index the scene's cached asset bounds, not its triangles. Resolve local XZ
against the generated lattice and read two triangles and a mask at one cell.
"""

from array import array
from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
from math import acos, degrees, hypot, isqrt
import re
import sys

from toolchain.assets.preflight_data import ref
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem
from . import collision_mesh
from .document import require
from .transforms import pose

MAX_TILES = 4096
MAX_TILE_BYTES = 2 * 1024**2
MAX_READ_BYTES = 96 * 1024**2
MAX_CACHE = 128


def check(ok):
    require(ok, "请选择由地形工具生成的完整近景 GLB。请检查顶点、索引和材质权重图。", "invalid_terrain_tile")


def view(doc, data, i):
    entry = ref(doc["bufferViews"], i, "bufferViews")
    start = collision_mesh.integer(entry.get("byteOffset", 0))
    size = collision_mesh.integer(entry["byteLength"], 1)
    check(entry["buffer"] == 0 and start + size <= len(data) and "byteStride" not in entry)
    return data[start : start + size]


@lru_cache(maxsize=5)
def diagonals(side):
    from toolchain.assets.terrain_mesh import cells

    # A triangle spanning both 00 and 11 uses the descending diagonal.
    face = cells(side)[:, :, 0, :]
    return (face.max(axis=2) - face.min(axis=2) == side + 2).tobytes()


class Grid:
    center_y = None

    @classmethod
    def draft(cls, s, pair):
        """Unserialized near tile, using the same local float grid and RGB8 mask as tile_models."""
        from toolchain.assets.terrain import tile_region, tile_center

        region = tile_region(s, *pair)
        height = s.height[region]
        center = tile_center(s, *pair, float(height.min()), float(height.max()))
        grid = cls.__new__(cls)
        grid.center_y = center[1]
        grid.main = diagonals(s.tile)
        grid.x = (s.x[region[1]] - center[0]).tolist()
        grid.z = (s.z[region[0]] - center[2]).tolist()
        grid.y = array("f", (height - center[1]).tobytes())
        grid.rgb = s.weights[region].tobytes()
        return grid

    def __init__(self, raw, file):
        # A pre-generated scene can be painted without ever invoking terrain.plan.
        if str(TOOLS / "python") not in sys.path:
            sys.path.insert(0, str(TOOLS / "python"))
        try:
            import numpy as np
            from PIL import Image
            from toolchain.assets.terrain_mesh import hierarchy
        except ImportError as exc:
            raise Problem("missing_tools", "地形图层散布需要 NumPy 与 Pillow。") from exc
        doc, data = collision_mesh.metadata(raw, file["path"])
        meta = file["ground"]
        side = meta["side"]
        edge = side + 1
        self.main = diagonals(side)
        part = doc["meshes"][0]["primitives"][0]
        check(
            data is not None
            and len(doc["nodes"]) == 1
            and doc["nodes"][0]["mesh"] == 0
            and not {"translation", "rotation", "scale", "matrix", "skin"} & doc["nodes"][0].keys()
            and part.get("mode", 4) == 4
            and not part.get("targets")
        )

        def read(i, kind, width, count):
            item = ref(doc["accessors"], i, "accessors")
            check(
                item["componentType"] == kind
                and item["count"] == count
                and item.get("byteOffset", 0) == 0
                and "sparse" not in item
                and item["type"] == {1: "SCALAR", 2: "VEC2", 3: "VEC3"}[width]
            )
            payload = view(doc, data, item["bufferView"])
            return np.frombuffer(payload, dtype="<u2" if kind == 5123 else "<f4").reshape(count, width)

        points = read(part["attributes"]["POSITION"], 5126, 3, edge**2)
        check(np.isfinite(points).all() and [points.min(axis=0).tolist(), points.max(axis=0).tolist()] == file["box"])
        points = points.reshape(edge, edge, 3)
        x, z = points[0, :, 0], points[:, 0, 2]
        check(
            (np.diff(x) > 0).all()
            and (np.diff(z) > 0).all()
            and (points[:, :, 0] == x).all()
            and (points[:, :, 2] == z[:, None]).all()
        )
        uv = read(part["attributes"]["TEXCOORD_0"], 5126, 2, edge**2).reshape(edge, edge, 2)
        seq = np.arange(edge, dtype=np.float32) / side
        check((uv[:, :, 0] == seq).all() and (uv[:, :, 1] == seq[:, None]).all())
        indices = read(part["indices"], 5123, 1, 6 * side**2)
        check(np.array_equal(indices.reshape(-1, 3), hierarchy(side)[-1]))
        self.x, self.z = x.tolist(), z.tolist()
        self.y = array("f", points[:, :, 1].tobytes())
        material = ref(doc["materials"], part["material"], "materials")
        check(material["extras"]["ifscapeGround"].get("layers", []) == meta["layers"])
        control = ref(doc["textures"], material["occlusionTexture"]["index"], "textures")
        image = ref(doc["images"], control["source"], "images")
        png = view(doc, data, image["bufferView"])
        try:
            with Image.open(BytesIO(png)) as raster:
                check(raster.format == "PNG" and raster.mode == "RGB" and raster.size == (edge, edge))
                self.rgb = raster.tobytes()
        except (Image.DecompressionBombError, OSError) as exc:
            raise Problem("invalid_terrain_tile", "地形权重图损坏，请重新生成。", file=file["path"]) from exc

    def weight(self, k, edge, u, v, layer):
        # Texture samples are centred on lattice vertices. As in terrain.plan,
        # return the authored coverage before micro-relief height blending.
        rgb = self.rgb
        a, b, c, d = 3 * k, 3 * (k + 1), 3 * (k + edge), 3 * (k + edge + 1)
        r, g, h = (
            ((1 - u) * rgb[a + i] + u * rgb[b + i]) * (1 - v) + ((1 - u) * rgb[c + i] + u * rgb[d + i]) * v
            for i in range(3)
        )
        total = r + g + h
        return (max(0, 255 - total), r, g, h)[layer] / max(total, 255)

    def sample(self, x, z, layer):
        if not (self.x[0] <= x <= self.x[-1] and self.z[0] <= z <= self.z[-1]):
            return None
        edge = len(self.x)
        i = min(bisect_right(self.x, x) - 1, edge - 2)
        j = min(bisect_right(self.z, z) - 1, edge - 2)
        dx, dz = self.x[i + 1] - self.x[i], self.z[j + 1] - self.z[j]
        u, v = (x - self.x[i]) / dx, (z - self.z[j]) / dz
        k = j * edge + i
        a, b, c, d = self.y[k], self.y[k + 1], self.y[k + edge], self.y[k + edge + 1]
        if self.main[j * (edge - 1) + i]:
            du, dv = (b - a, d - b) if u >= v else (d - c, c - a)
        elif u + v <= 1:
            du, dv = b - a, c - a
        else:
            du, dv, a = d - c, d - b, b + c - d
        return a + u * du + v * dv, du / dx, dv / dz, self.weight(k, edge, u, v, layer) if layer is not None else 1.0


class Placement:
    def __init__(self, file, origin, axes):
        self.file = file
        self.origin = origin
        (a, b, c), (d, e, f), (g, h, i) = axes
        determinant = a * i - c * g
        require(
            abs(d) + abs(f) <= 1e-12 and determinant and e,
            "跨块散布需地块保持直立。倾斜地块请单独以模型方式投影。",
            "invalid_surface",
        )
        self.inverse = (i / determinant, -g / determinant, -c / determinant, a / determinant)
        self.y = (b, e, h)
        lo, hi = file["box"]
        self.lo, self.hi = [], []
        for k, axis in enumerate(zip(*axes)):
            low = high = origin[k]
            for t, u, v in zip(axis, lo, hi):
                low += min(t * u, t * v)
                high += max(t * u, t * v)
            require(-1e9 <= low <= high <= 1e9, "地块超出世界范围。", "invalid_surface")
            self.lo.append(low)
            self.hi.append(high)

    def hit(self, x, z, index):
        x -= self.origin[0]
        z -= self.origin[2]
        a, b, c, d = self.inverse
        u, v = a * x + b * z, c * x + d * z
        grid = index.grid(self.file)
        value = grid.sample(u, v, index.layer)
        if value is None:
            return None
        y, du, dv, weight = value
        m, n, p = self.y
        center = self.origin[1] if grid.center_y is None else grid.center_y
        y = center + m * u + n * y + p * v
        du, dv = m + n * du, p + n * dv
        x, z = -(a * du + c * dv), -(b * du + d * dv)
        length = hypot(x, 1, z)
        return y, [x / length, 1 / length, z / length], degrees(acos(1 / length)), weight


class Layout:
    """Spatial data for one document revision, reusable between strokes."""

    def __init__(self, items, targets, faces):
        self.targets = frozenset(targets)
        self.faces = faces
        self.width = n = max(1, isqrt(len(items)))
        self.bins = [[] for _ in range(n * n)]
        self.lo = list(map(min, zip(*(t.lo for t in items))))
        self.hi = list(map(max, zip(*(t.hi for t in items))))
        require(all(self.hi[i] > self.lo[i] for i in (0, 2)), "地块范围无效。", "invalid_surface")
        self.dx, self.dz = (n / (self.hi[k] - self.lo[k]) for k in (0, 2))
        refs = 0
        for item in items:
            a, b = self.cell(item.lo[0], item.lo[2])
            c, d = self.cell(item.hi[0], item.hi[2])
            refs += (c - a + 1) * (d - b + 1)
            require(refs <= 65536, "重叠地块过多，请缩小目标范围。", "surface_limit")
            for j in range(b, d + 1):
                for i in range(a, c + 1):
                    self.bins[j * n + i].append(item)

    def cell(self, x, z):
        return min(int((x - self.lo[0]) * self.dx), self.width - 1), min(
            int((z - self.lo[2]) * self.dz), self.width - 1
        )


class Terrain:
    """Each touched GLB is verified once per plan, even with a cached layout."""

    def __init__(self, session, layout, info, layer, terrain=None):
        self.session = session
        self.layout = layout
        self.info = info
        self.layer = layer
        self.seen = {}
        self.remaining = MAX_READ_BYTES
        self.terrain = terrain

    def grid(self, file):
        path = file["path"]
        if path not in self.seen:
            self.remaining -= file["bytes"]
            require(self.remaining >= 0, "本次散布覆盖超过 96 MiB 的地形，请分次绘制。", "surface_limit")
            if self.terrain:
                self.seen[path] = Grid.draft(self.terrain.surface, self.terrain.models[path])
                self.info["loaded"] = len(self.seen)
                return self.seen[path]
            session = self.session
            if "cell" in file:
                from .terrain_tiles import mounted_scene

                mounted_scene(session, file["cell"])
            cache = getattr(session, "_terrain_grids", None)
            if cache is None:
                session._terrain_grids = cache = OrderedDict()
            raw = collision_mesh.mounted_bytes(session, path, MAX_TILE_BYTES)
            key = session.versions["resources"][path]
            # The mounted digest covers the generated GLB and its embedded mask.
            if key not in cache:
                cache[key] = collision_mesh.read_mesh(path, lambda: Grid(raw, file))
                if len(cache) > MAX_CACHE:
                    cache.popitem(last=False)
            cache.move_to_end(key)
            self.seen[path] = cache[key]
            self.info["loaded"] = len(self.seen)
        return self.seen[path]

    def projector(self):
        layout = self.layout
        remaining = 4000000

        def hit(x, z):
            nonlocal remaining
            if not (layout.lo[0] <= x <= layout.hi[0] and layout.lo[2] <= z <= layout.hi[2]):
                return None
            i, j = layout.cell(x, z)
            items = layout.bins[j * layout.width + i]
            remaining -= len(items)
            require(remaining >= 0, "地块重叠过多，请缩小目标范围。", "surface_limit")
            best = None
            for tile in items:
                if tile.lo[0] <= x <= tile.hi[0] and tile.lo[2] <= z <= tile.hi[2]:
                    point = tile.hit(x, z, self)
                    if point is not None and (best is None or point[0] > best[0]):
                        best = point
            return best

        return hit


def partition_surfaces(session, files, terrain):
    """Only generated cells qualify. Keep the authoring document rooted in its host."""
    from .terrain_tiles import mounted_scene

    doc = session.doc
    match = re.fullmatch(r"scenes/([^/]+)/main\.json", doc.scene)
    require(match, "请在地形宿主场景绘制。", "invalid_surface")
    folder = "assets/terrain/" + match[1] + "/"
    prefix = doc.scene.rsplit("/", 1)[0] + "/"
    previous, objects = getattr(doc, "_terrain_children", (None, None))
    stamp = (session.stamp, doc.content)
    if stamp == previous:
        return objects
    objects = {}
    for cell in doc.docs[doc.scene].get("partition", {}).get("cells", []):
        name = cell["scene"]
        if not name.startswith(prefix) or not re.fullmatch(r"[0-9]+_[0-9]+\.json", name[len(prefix) :]):
            continue
        model = folder + name[len(prefix) : -5] + ".glb"
        if model not in files:
            continue
        key = cell["id"] + "/surface"
        if terrain and key in terrain.ids:
            position = terrain.centers[terrain.ids[key]]
        else:
            child = mounted_scene(session, name)
            row = next((v for v in child["entities"] if v.get("id") == "surface"), {})
            position = row.get("position")
            mesh = row.get("mesh") or {}
            require(
                position
                and mesh.get("model") == model
                and not mesh.get("nodes")
                and not mesh.get("instances")
                and not row.get("prefab")
                and not row.get("parent")
                and row.get("visible", True)
                and row.get("rotation", [0] * 3) == [0] * 3
                and row.get("scale", [1] * 3) == [1] * 3
                and (row.get("body3d") or {}).get("type", "static") == "static",
                "分区来源的地表已被移动或替换，请核对地形。",
                "invalid_surface",
                file=name,
            )
        require(
            cell.get("origin", [0, 0, 0]) == [0, 0, 0],
            "地形分区已移动，请先核对生成位置。",
            "invalid_surface",
            id=cell["id"],
        )
        objects[key] = dict(
            id=key, mesh={"model": model}, position=position, rotation=[0] * 3, scale=[1] * 3, cell=name
        )
    doc._terrain_children = stamp, objects
    return objects


def layout_for(session, files, folder, targets, layers, cache, objects, partitioned):
    stamp = (session.stamp, session.doc.content, folder, frozenset(targets) if targets else None, partitioned)
    previous, layout = getattr(session.doc, "_terrain_layout", (None, None))
    if previous == stamp:
        return layout
    if targets is None:
        targets = [
            key
            for key, row in objects.items()
            if (path := row.get("mesh", {}).get("model")) in files and path.rpartition("/")[0] == folder
        ]
    require(len(targets) <= MAX_TILES, "最多选择 4096 块地形。", "surface_limit")
    items = []
    faces = 0
    for key in sorted(targets):
        row = objects.get(key, {})
        mesh = row.get("mesh", {})
        path = mesh.get("model")
        require(
            path in files
            and path.rpartition("/")[0] == folder
            and files[path]["ground"]["layers"] == layers
            and not mesh.get("nodes")
            and not mesh.get("instances")
            and (row.get("body3d") or {}).get("type", "static") == "static",
            "请选择同一目录中的静态地块。",
            "invalid_surface",
            id=key,
        )
        file = dict(files[path], cell=row["cell"]) if partitioned else files[path]
        origin, axes, _ = pose(objects, key, cache)
        items.append(Placement(file, origin, axes))
        faces += 2 * file["ground"]["side"] ** 2
    layout = Layout(items, targets, faces)
    session.doc._terrain_layout = stamp, layout
    return layout


def load(session, spec, keys, cache, *, terrain=None):
    objects = session.doc.current["entities"]
    files = {r["path"]: r for r in session.files if r.get("ground") and r.get("box")}
    primary = spec.get("target")
    partitioned = isinstance(primary, str) and primary.endswith("/surface") and primary not in objects
    if partitioned:
        objects = partition_surfaces(session, files, terrain)
    require(isinstance(primary, str) and primary in objects, "请选择当前场景中的一个近景地块。", "invalid_surface")
    model = objects[primary].get("mesh", {}).get("model")
    require(model in files, "请选择地形工具生成的近景地块。", "invalid_surface")
    folder = model.rpartition("/")[0]
    targets = spec.get("targets")
    if "targets" in spec:
        require(
            isinstance(targets, list)
            and 1 <= len(targets) <= MAX_TILES
            and all(isinstance(k, str) for k in targets)
            and len(set(targets)) == len(targets)
            and primary in targets,
            "targets 须列出不重复的地块 ID，且包含主地块。",
            "invalid_surface",
        )
    layers = files[model]["ground"]["layers"]
    layer = spec.get("layer")
    if "layer" in spec:
        require(isinstance(layer, str) and layer in layers, "请选择已有的地形图层。", "invalid_layer", layers=layers)
    else:
        require("minWeight" not in spec and "invertLayer" not in spec, "请指定材质图层后再设置权重。", "invalid_layer")
    layout = layout_for(session, files, folder, targets, layers, cache, objects, partitioned)
    if terrain:
        require(
            layout.targets.issubset(terrain.ids) and terrain.partitioned == partitioned,
            "此散布未完全落在当前可编辑的地形上。",
            "invalid_surface",
        )
    require(layout.targets.isdisjoint(keys), "复制的对象不能同时用作地块。", "invalid_surface")
    info = dict(
        kind="terrain",
        partitioned=partitioned,
        target=primary,
        model=model,
        folder=folder,
        tiles=len(layout.targets),
        box=[layout.lo.copy(), layout.hi.copy()],
        faces=layout.faces,
        layers=layers,
        loaded=0,
    )
    return Terrain(session, layout, info, layers.index(layer) if layer else None, terrain), info
