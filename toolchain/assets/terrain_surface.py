"""Validate a project-local height raster and compile four shared PBR tiles."""

from io import BytesIO
import hashlib
import math
import os
import re

import numpy as np
from PIL import Image

from toolchain.projects.partition import number
from toolchain.projects.project import Problem
from toolchain.workspace.workspace import policy
from .terrain_mesh import lattice, normals


def fail(where, message):
    raise Problem("bad_terrain", f"{where}: {message}", path=where)


def fields(value, where, allowed):
    if not isinstance(value, dict):
        fail(where, "expected an object")
    for key in value.keys() - set(allowed.split()):
        fail(where + "/" + key, "unknown field")
    return value


def scalar(value, where, lo, hi, *, integer=False):
    if not number(value) or not lo <= value <= hi or (integer and type(value) is not int):
        fail(where, f"expected {'an integer' if integer else 'a number'} in {lo}..{hi}")
    return value


def vector(value, where, lo, hi):
    if not isinstance(value, list) or len(value) != 3 or not all(number(x) and lo <= x <= hi for x in value):
        fail(where, f"expected three numbers in {lo}..{hi}")
    return value


def power(value, where, lo, hi):
    value = scalar(value, where, lo, hi, integer=True)
    if value & (value - 1):
        fail(where, f"expected a power of two in {lo}..{hi}")
    return value


def input_path(rules, root, folder, value, where):
    # Never follow alternate paths through project data or extracted saves.
    if (
        not isinstance(value, str)
        or any(c in value for c in ":\\\0")
        or any(
            not p
            or p.startswith(".")
            or p.endswith((" ", "."))
            or os.path.isreserved(p)
            or p.casefold() in {"feedback", "userdata", "__pycache__"}
            for p in value.split("/")
        )
    ):
        fail(where, "expected a canonical relative filename")
    if value.startswith(("art/", "assets/")):
        folder = root
    path = rules.guard_project(folder / value)
    if not path.is_relative_to(root) or not path.is_file() or path.relative_to(folder).as_posix() != value:
        fail(where, f"missing or non-canonical input {value!r}")
    return path


def encode(array):
    output = BytesIO()
    Image.fromarray(array).save(output, format="PNG", compress_level=3)
    return output.getvalue()


def _ramp(data, spec, where, lo, hi):
    bottom, top, fade = vector(spec, where, lo, hi)
    if top < bottom or fade < 0:
        fail(where, "expected [minimum, maximum, nonnegative feather]")
    if not fade:
        return ((data >= bottom) & (data <= top)).astype(np.float32)
    a = np.clip(np.minimum(data - bottom, top - data) / fade + 1, 0, 1)
    return a * a * (3 - 2 * a)


def overlay(mix, height, slope, i, item, mask):
    path = f"/layers/{i}"
    strength = np.ones_like(height)
    if "slope" in item:
        strength *= _ramp(slope, item["slope"], path + "/slope", 0, 90)
    if "elevation" in item:
        strength *= _ramp(height, item["elevation"], path + "/elevation", -100000, 100000)
    if mask is not None:
        strength *= mask
    mix *= 1 - strength[:, :, None]
    mix[:, :, i - 1] = strength


def painted(mix, rgba):
    # Straight RGBA doubles as a reversible artist layer. A fully transparent
    # texel always shows the slope/elevation rules, even after later sculpting.
    if rgba is not None:
        alpha = rgba[:, :, 3:4].astype("f") / 255
        mix *= 1 - alpha
        mix += rgba[:, :, :3] * (alpha / 255)
    return mix


class Landscape:
    def __init__(self, project, source, recipe, *, editable=False):
        self.rules = policy()
        self.root = project.path
        self.folder = source.parent
        self.inputs = {}
        fields(recipe, "", "height paint size origin id tile atlas heightBlend layers lod partition collision category")
        self.tile = power(recipe.get("tile", 64), "/tile", 8, 128)
        self.atlas = power(recipe.get("atlas", 512), "/atlas", 64, 2048)
        self.height_blend = scalar(recipe.get("heightBlend", 0.25), "/heightBlend", 0, 1)
        self.identifier = recipe.get("id", "terrain")
        if not isinstance(self.identifier, str) or not re.fullmatch(r"[\w-]{1,48}", self.identifier):
            fail("/id", "expected a short name with letters, numbers, '-' or '_'")
        self.collision = recipe.get("collision", True)
        if type(self.collision) is not bool:
            fail("/collision", "expected true or false")
        self.category = scalar(recipe.get("category", 1), "/category", 1, 65535, integer=True)
        self.size = vector(recipe.get("size"), "/size", 0, 100000)
        width, amplitude, depth = self.size
        if not width or not depth:
            fail("/size", "expected nonzero X and Z extents")
        self.origin = vector(recipe.get("origin", [-width / 2, 0, -depth / 2]), "/origin", -100000, 100000)
        if any(a + b > 100000 for a, b in zip(self.origin, self.size)):
            fail("/origin", "all terrain coordinates must stay within +/-100000 metres")
        self.height, self.bits = self.gray(recipe.get("height"), "/height")
        self.rows, self.cols = (n - 1 for n in self.height.shape)
        if (
            min(self.cols, self.rows) < self.tile
            or self.cols % self.tile
            or self.rows % self.tile
            or (self.cols // self.tile) * (self.rows // self.tile) > 4096
        ):
            fail("/height", "use whole tiles plus one shared border pixel per axis, at most 4096 tiles")
        dx, dz = width / self.cols, depth / self.rows
        if min(dx, dz) < 0.001:
            fail("/size", "terrain samples must be at least 1 mm apart")
        self.step = [dx, dz]
        self.span = [dx * self.tile, dz * self.tile]
        if editable:
            self.samples = np.rint(self.height * 65535).astype("<u2")
            self.rulesets = []
        self.height *= amplitude
        self.height += self.origin[1]
        x, self.qx = lattice(np.linspace(self.origin[0], self.origin[0] + width, self.cols + 1))
        z, self.qz = lattice(np.linspace(self.origin[2], self.origin[2] + depth, self.rows + 1))
        if np.any(np.diff(x) <= 0) or np.any(np.diff(z) <= 0):
            fail("/origin", "terrain vertices coincide at this distance from the world origin")
        self.x = x
        self.z = z
        self.height, self.qy = lattice(self.height)
        self.normal = normals(self.height, x.astype(float), z.astype(float))
        slope = np.degrees(np.arccos(np.clip(self.normal[:, :, 1], 0, 1)))
        layers = recipe.get("layers", [{"name": "ground", "albedo": "#98a17e"}])
        if not isinstance(layers, list) or not 1 <= len(layers) <= 4:
            fail("/layers", "expected one to four materials")
        self.layers = []
        self.period = []
        self.channels = []
        # The first material fills any uncovered area. RGB stores weights
        # of layers 1..3. No alpha channel can be premultiplied by a decoder.
        mix = np.zeros((*self.height.shape, 3), np.float32)
        for i, item in enumerate(layers):
            path = f"/layers/{i}"
            fields(item, path, "name albedo normal orm roughness relief repeat mask slope elevation")
            name = item.get("name", f"layer{i}")
            if not isinstance(name, str) or not 1 <= len(name) <= 64 or "\0" in name or name in self.layers:
                fail(path + "/name", "expected a unique nonempty layer name")
            self.layers.append(name)
            self.period.append(scalar(item.get("repeat", 4), path + "/repeat", 0.025, 10000))
            self.channels.append(self.surface(item, path))
            if i == 0:
                if any(key in item for key in ("mask", "slope", "elevation")):
                    fail(path, "the first layer must cover the entire terrain")
                continue
            mask = None
            if "mask" in item:
                mask, _ = self.gray(item["mask"], path + "/mask")
                if mask.shape != self.height.shape:
                    fail(path + "/mask", "mask and height dimensions must match")
            overlay(mix, self.height, slope, i, item, mask)
            if editable:
                self.rulesets.append((item, mask))
        rgba = None
        if "paint" in recipe:
            rgba = self.load(recipe["paint"], "/paint", paint=True)
            if rgba.shape[:2] != self.height.shape:
                fail("/paint", "paint and height dimensions must match")
            if np.any(rgba[:, :, len(layers) - 1 : 3]) or np.any(rgba[:, :, :3].sum(axis=2, dtype=np.uint16) > 255):
                fail("/paint", "RGB weights must address existing layers and sum to at most 255")
            painted(mix, rgba)
        if editable:
            self.paint = rgba if rgba is not None else np.zeros((*self.height.shape, 4), np.uint8)
        self.coverage = [float(v) for v in mix.mean(axis=(0, 1), dtype=float)[: len(layers) - 1]]
        self.coverage.insert(0, max(0, 1 - sum(self.coverage)))
        self.weights = np.rint(mix * 255).astype("u1")
        self.lod = None
        if "lod" in recipe:
            lod = fields(recipe["lod"], "/lod", "distance fade step error")
            distance = scalar(lod.get("distance", max(self.span) * 2), "/lod/distance", 0.01, 1e6)
            self.lod = dict(
                distance=distance,
                fade=scalar(lod.get("fade", distance * 0.2), "/lod/fade", 0, distance),
                step=power(lod.get("step", min(8, self.tile)), "/lod/step", 1, self.tile),
                error=scalar(lod.get("error", 0.1), "/lod/error", 0, 10000),
            )
        self.partition = recipe.get("partition")
        if "partition" in recipe:
            fields(self.partition, "/partition", "follow loadDistance keepDistance prepareDistance prefetchMiB")

    def mix(self, region, *, snapshot=None):
        """Re-evaluate just the texels affected by an edit, using the compiler's rules."""
        height, normal, paint = (
            snapshot if snapshot is not None else (self.height[region], self.normal[region], self.paint[region])
        )
        slope = np.degrees(np.arccos(np.clip(normal[:, :, 1], 0, 1)))
        mix = np.zeros((*height.shape, 3), np.float32)
        for i, (item, mask) in enumerate(self.rulesets, 1):
            overlay(mix, height, slope, i, item, None if mask is None else mask[region])
        return np.rint(painted(mix, paint) * 255).astype("u1")

    def load(self, value, where, *, gray=False, paint=False):
        path = input_path(self.rules, self.root, self.folder, value, where)
        if path.stat().st_size > 128 * 1024 * 1024:
            fail(where, "image exceeds 128 MiB")
        try:
            raw = path.read_bytes()
            name = path.relative_to(self.root).as_posix()
            stamp = len(raw), hashlib.sha256(raw).hexdigest()
            if self.inputs.setdefault(name, stamp) != stamp:
                raise Problem("source_conflict", "Terrain source changed during planning.", file=name)
            with Image.open(BytesIO(raw)) as image:
                if image.format not in ("PNG", "JPEG") or max(image.size) > (4097 if gray or paint else 8192):
                    fail(where, "expected a PNG or JPEG within the supported dimensions")
                if paint:
                    if image.format != "PNG" or image.mode != "RGBA" or raw[24] != 8:
                        fail(where, "expected an 8-bit RGBA PNG")
                    return np.array(image, dtype=np.uint8)
                if gray:
                    if image.format != "PNG" or image.mode not in ("L", "I;16", "I", "I;16B"):
                        fail(where, "expected a single-channel 8 or 16 bit PNG")
                    bits = 8 if image.mode == "L" else 16
                    return np.array(image, dtype=np.float32) / ((1 << bits) - 1), bits
                return image.convert("RGB")
        except (OSError, Image.DecompressionBombError) as exc:
            fail(where, str(exc))

    def gray(self, value, where):
        return self.load(value, where, gray=True)

    def surface(self, layer, path):
        n = self.atlas
        gutter = n // 16
        inner = n - 2 * gutter

        def pixels(key, color):
            value = layer.get(key, color)
            if isinstance(value, str) and re.fullmatch("#[0-9A-Fa-f]{6}", value):
                rgb = np.frombuffer(bytes.fromhex(value[1:]), dtype="u1")
                return np.broadcast_to(rgb, (inner, inner, 3))
            image = self.load(value, path + "/" + key)
            return np.asarray(image.resize((inner, inner), Image.Resampling.LANCZOS))

        base = pixels("albedo", "#ffffff")
        bump = pixels("normal", "#8080ff")
        rough = scalar(layer.get("roughness", 0.83), path + "/roughness", 0, 1)
        if "orm" in layer and "roughness" in layer:
            fail(path, "choose an ORM texture or a constant roughness")
        surface = pixels("orm", f"#ff{round(rough * 255):02x}00")
        relief = np.full((inner, inner), 128, "u1")
        if "relief" in layer:
            h, _ = self.gray(layer["relief"], path + "/relief")
            relief = np.asarray(
                Image.fromarray(np.rint(h * 255).astype("u1")).resize((inner, inner), Image.Resampling.LANCZOS)
            )
        normal = np.dstack((bump, relief))
        return tuple(
            np.pad(a, ((gutter, gutter), (gutter, gutter), (0, 0)), mode="wrap") for a in (base, normal, surface)
        )

    def textures(self):
        for i, name in enumerate(("base", "normal", "surface")):
            images = [self.channels[k if k < len(self.channels) else 0][i] for k in range(4)]
            atlas = np.vstack((np.hstack(images[:2]), np.hstack(images[2:])))
            yield name + ".png", encode(atlas)

    def material(self, x, z):
        u, v = self.origin[0] + x * self.step[0], self.origin[2] + z * self.step[1]
        ground = dict(
            tiles=self.period, layers=self.layers, corner=[u, v], span=self.span, heightBlend=self.height_blend
        )
        return dict(
            name=self.identifier,
            extras=dict(ifscapeGround=ground),
            pbrMetallicRoughness=dict(
                baseColorTexture=dict(index=0),
                metallicRoughnessTexture=dict(index=2),
                metallicFactor=1,
                roughnessFactor=1,
            ),
            normalTexture=dict(index=1),
            occlusionTexture=dict(index=3),
        )

    def preview(self):
        """Orthographic diagnostic. Use average albedo to keep layer boundaries clear."""
        n = max(self.cols, self.rows)
        scale = min(1.0, 1024 / n)
        rows = np.linspace(0, self.rows, round(scale * self.rows) + 1).round().astype(int)
        cols = np.linspace(0, self.cols, round(scale * self.cols) + 1).round().astype(int)
        pixels = np.ix_(rows, cols)
        weights = self.weights[pixels].astype(np.float32) / 255.0
        rgb = np.zeros((*weights.shape[:2], 3), np.float32)
        for i, material in enumerate(self.channels):
            color = np.mean(material[0], axis=(0, 1), dtype=np.float32)
            factor = weights[:, :, i - 1] if i else np.maximum(0, 1 - weights.sum(axis=2))
            rgb += factor[:, :, None] * color
        shade = self.normal[pixels] @ np.array([-0.57, 0.68, -0.46], dtype=np.float32)
        return encode(np.rint(np.clip(rgb * (0.4 + 0.78 * np.maximum(shade[:, :, None], 0)), 0, 255)).astype("u1"))

    def sample(self, x, z):
        from .terrain_mesh import cells

        if not number(x) or not number(z):
            fail("/at", "expected finite world X and Z")
        u = (x - self.origin[0]) / self.step[0]
        v = (z - self.origin[2]) / self.step[1]
        if not -1.0e-8 <= u <= self.cols + 1.0e-8 or not -1.0e-8 <= v <= self.rows + 1.0e-8:
            fail("/at", "outside the terrain bounds")

        def index(axis, p):
            i = max(0, min(len(axis) - 2, int(np.searchsorted(axis, p)) - 1))
            return i + max(0.0, min(1.0, (p - float(axis[i])) / float(axis[i + 1] - axis[i])))

        u, v = index(self.x, x), index(self.z, z)
        i, j = min(int(u), self.cols - 1), min(int(v), self.rows - 1)
        fx, fz = u - i, v - j
        tx, tz = i // self.tile, j // self.tile
        for face in cells(self.tile)[j % self.tile, i % self.tile]:
            iz, ix = np.divmod(face, self.tile + 1)
            ix, iz = ix + tx * self.tile, iz + tz * self.tile
            w = np.linalg.solve(np.array([ix, iz, [1, 1, 1]], float), [u, v, 1])
            if min(w) >= -1.0e-8:
                break
        y = float(w @ self.height[iz, ix])
        normal = w @ self.normal[iz, ix]
        normal /= np.linalg.norm(normal)
        block = self.weights[j : j + 2, i : i + 2].astype(float)
        weights = block[0] * (1 - fz) + block[1] * fz
        weights = (weights[0] * (1 - fx) + weights[1] * fx) / 255
        mix = np.array([max(0.0, 1.0 - weights.sum()), *weights])[: len(self.layers)]
        return {
            "position": [x, y, z],
            "normal": normal.tolist(),
            "slope": math.degrees(math.acos(float(np.clip(normal[1], 0, 1)))),
            "layers": (mix / mix.sum()).tolist(),
            "tile": [tx, tz],
        }
