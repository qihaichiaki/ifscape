"""Decode the optional native surface pass into compact queries and an offline, pixel-addressable view."""

from __future__ import annotations

import base64
from collections import Counter
import json
from pathlib import Path
import sys
import zlib

from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, read_object

# Native readback uses each plane's copy footprint, including driver padding.
# Only the useful texels leave the private run folder.
LAYOUT = (("<u4", 2), ("<f4", 2), *(("<f2", 4),) * 5, ("<f4", 2))
RECORD = "ifscape.surfaces/2"
CHANNELS = ("direct", "indirect", "emission")
SIDE = 256


def _require(condition):
    if not condition:
        raise Problem("bad_surfaces", "Missing or corrupt GPU surface planes. Rebuild the Windows dev player.")


def _read(item, temp, points):
    import numpy as np

    path = temp / (item["name"] + ".surface")
    meta = temp / (item["name"] + ".surface.json")
    _require(path.is_file() and meta.is_file() and not path.is_symlink() and not meta.is_symlink())
    info = read_object(meta)
    _require(info.get("schema") == RECORD and isinstance(info.get("draws"), list))
    target = (item["width"], item["height"])
    raster = (info.get("camera") or {}).get("rasterSize", target)
    _require(len(raster) == 2 and all(type(n) is int and 0 < n <= s for n, s in zip(raster, target)))
    w, h = (2 * points, 2) if points else raster
    _require(0 < w <= 16384 and 0 < h <= 16384 and w * h <= 9 * 1024 * 1024)
    if info.get("planes") == []:
        _require(not info["draws"] and path.stat().st_size == 0)
        return info, []
    _require(isinstance(info.get("planes"), list) and len(info["planes"]) == len(LAYOUT))
    _require(path.stat().st_size <= 64 * w * h + 8 * (512 + h * 256))
    raw = path.read_bytes()
    offset = 0
    data = []
    for (kind, count), plane in zip(LAYOUT, info["planes"]):
        size = np.dtype(kind).itemsize
        stride = (w * count * size + 255) & ~255
        _require(plane == [offset, stride] and offset + h * stride <= len(raw))
        a = np.ndarray((h, w, count), dtype=kind, buffer=raw, offset=offset, strides=(stride, count * size, size))
        data.append(a)
        offset = (offset + h * stride + 511) & ~511
    _require(len(raw) == offset and isinstance(info.get("camera"), dict))
    if not points and tuple(raster) != target:
        # Each output pixel reports the nearest actual sample from the
        # current raster, never an interpolation of unrelated draw IDs.
        _require(target[0] * target[1] <= 9 * 1024 * 1024)
        x, y = (
            np.clip(np.floor((np.arange(dst) + 0.5) * src / dst + jitter).astype(np.int32), 0, src - 1)
            for src, dst, jitter in zip(raster, target, info["camera"]["jitter"])
        )
        data = [plane[y[:, None], x] for plane in data]
        keys, counts = np.unique(data[0][:, :, 0], return_counts=True)
        coverage = dict(zip(keys, counts))
        info["draws"] = [dict(row, pixels=int(coverage[row["id"]])) for row in info["draws"] if row["id"] in coverage]
    return info, data


def _rounded(v):
    import math

    return [round(float(value), 6) if math.isfinite(value) else None for value in v]


def _pixel(x, y, info, data, draws, size, index=None, *, packed=False):
    import numpy as np

    p = {"pixel": [x, y], "hit": False}
    if not data:
        return p
    at = (y, x)
    camera = info["camera"]
    jx, jy = camera["jitter"]
    w, h = size
    if "rasterSize" in camera:
        rw, rh = camera["rasterSize"]
        x = min(rw - 1, max(0, int((x + 0.5) * rw / w + jx)))
        y = min(rh - 1, max(0, int((y + 0.5) * rh / h + jy)))
        w, h = rw, rh
        p.update(rasterPixel=[x, y], rasterSize=[w, h])
    if index is not None:
        at = (0, index) if packed else (y % 2, index * 2 + x % 2)
    sid, placement = map(int, data[0][at])
    if sid == 0:
        return p
    _require(sid in draws)
    depth, decal = map(float, data[1][at])
    if decal:
        _require(decal.is_integer() and 0 < decal <= 16777216)
        source = info.get("decals", {}).get(str(int(decal)))
        _require(isinstance(source, dict) and isinstance(source.get("entity"), str))
        p["decal"] = source
    point = np.asarray(camera["inverseVP"]) @ [2 * (x + 0.5 - jx) / w - 1, 1 - 2 * (y + 0.5 - jy) / h, depth, 1]
    base, normal, direct, indirect, emission, uv = [v[at].astype("f4") for v in data[2:]]
    p.update(
        hit=True,
        surface=draws[sid],
        position=_rounded(point[:3] / point[3]),
        uv=_rounded(uv),
        normal=_rounded(normal[:3]),
        albedo=_rounded(base[:3]),
        metallic=_rounded(base[3:])[0],
        roughness=_rounded(normal[3:])[0],
        sunVisibility=None if direct[3] < 0 else _rounded(direct[3:])[0],
        ambientVisibility=_rounded(indirect[3:])[0],
        cloudVisibility=_rounded(emission[3:])[0],
        direct=_rounded(direct[:3]),
        indirect=_rounded(indirect[:3]),
        emission=_rounded(emission[:3]),
        beforeFog=_rounded((direct + indirect + emission)[:3]),
    )
    if placement:
        p["instance"] = placement - 1
    return p


def point_samples(packet, points, image):
    """Decode a live, plane-major stream using the same pixel math as offline study."""
    _tools()
    import numpy as np

    _require(isinstance(packet, dict) and packet.get("schema") == RECORD)
    _require((packet.get("width"), packet.get("height")) == image.size and packet.get("pixels") == points)
    _require(
        1 <= len(points) <= 16 and type(packet.get("readbackBytes")) is int and packet["readbackBytes"] in (0, 4096)
    )
    raw = packet.get("packed")
    _require(isinstance(raw, list) and len(raw) <= 16 * 64 and all(type(v) is int and 0 <= v <= 255 for v in raw))
    _require(isinstance(packet.get("draws"), list))
    try:
        rows = {row["id"]: row for row in packet["draws"]}
        _require(len(rows) == len(packet["draws"]) and 0 not in rows)
        data = []
        if packet["readbackBytes"]:
            _require(isinstance(packet.get("camera"), dict))
            packed = bytes(raw)
            offset = 0
            for kind, count in LAYOUT:
                values = np.frombuffer(packed, dtype=kind, offset=offset, count=count * len(points))
                data.append(values.reshape(1, len(points), count))
                offset += values.nbytes
            _require(offset == len(packed))
        else:
            _require(not rows and not raw)
        samples = []
        for i, (x, y) in enumerate(points):
            _require(0 <= x < image.width and 0 <= y < image.height)
            item = _pixel(x, y, packet, data, rows, image.size, i, packed=True)
            item["finalRGB"] = list(image.getpixel((x, y))[:3])
            samples.append(item)
        return samples
    except (ValueError, TypeError, IndexError, KeyError, OverflowError) as exc:
        raise Problem("bad_surfaces", "Invalid surface data in the player response.") from exc


def _statistics(rows, data, selected):
    import numpy as np

    # Compact visible ids before reductions. An object near the end of a
    # million-draw scene can occupy the only pixel in the view.
    ids = data[0][:, :, 0]
    unique, dense, counts = np.unique(ids.ravel(), return_inverse=True, return_counts=True)
    keys = [int(k) for k in unique]
    _require(set(keys) - {0} == set(rows))
    groups = {}
    coverage = Counter()
    for i, key in enumerate(keys):
        if not key:
            continue
        row = rows[key]
        _require(row["pixels"] == int(counts[i]))
        name = row.get("entity")
        if name is not None:
            groups.setdefault(name, []).append(i)
            coverage[name] += row["pixels"]
    luma = np.array([0.2126, 0.7152, 0.0722], dtype="f4")
    lights = {}
    for name, plane in zip(CHANNELS, data[4:7]):
        values = np.nan_to_num(plane[:, :, :3].astype("f4"), posinf=0, neginf=0)
        lights[name] = np.bincount(dense, weights=(values @ luma).ravel()) / counts
    for i, key in enumerate(keys):
        if key:
            rows[key]["meanLuminance"] = {name: round(float(col[i]), 6) for name, col in lights.items()}
    result = []
    for name in dict.fromkeys([*selected, *(k for k, _ in coverage.most_common(8))]):
        count = coverage[name]
        sample = {"entity": name, "pixels": count, "fraction": round(count / ids.size, 6)}
        if count:
            at = groups[name]
            sample["meanLuminance"] = {k: round(float(v[at] @ counts[at]) / count, 6) for k, v in lights.items()}
            mask = np.zeros(len(keys), dtype=bool)
            mask[at] = True
            mask = mask[dense].reshape(ids.shape)
            xs, ys = np.flatnonzero(mask.any(axis=0)), np.flatnonzero(mask.any(axis=1))
            sample["bounds"] = [int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)]
        result.append(sample)
    return result


def _srgb(linear):
    import numpy as np

    x = np.clip(linear, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def _images(dest, camera, data, rows, decals):
    import numpy as np
    from PIL import Image

    ids, z, base, normal, direct, indirect, emission, _ = data
    absent = ids[:, :, 0] == 0
    layers = {}

    def save(name, rgb):
        pixels = np.nan_to_num(np.clip(rgb, 0, 1) * 255 + 0.5).astype("u1")
        pixels[absent] = [9, 13, 19]
        file = name + ".png"
        Image.fromarray(pixels).save(dest / file, compress_level=1)
        layers[name] = file

    def display(values):
        c = np.clip(values, 0, 65504)
        return _srgb(c / (1 + c))

    save("albedo", _srgb(base[:, :, :3].astype("f4")))
    save("normal", normal[:, :, :3].astype("f4") * 0.5 + 0.5)
    save("material", np.stack((indirect[:, :, 3], normal[:, :, 3], base[:, :, 3]), axis=2).astype("f4"))
    sun = direct[:, :, 3:4].astype("f4")
    save("sun", np.where(sun < 0, np.array([0.14, 0.21, 0.30], dtype="f4"), sun))
    total = np.zeros((*absent.shape, 3), dtype="f4")
    for name, layer in zip(CHANNELS, (direct, indirect, emission)):
        rgb = layer[:, :, :3].astype("f4")
        total += rgb
        save(name, display(rgb))
    save("beforeFog", display(total))
    near, far = camera["clip"]
    z = z[:, :, :1]
    eye = far + (near - far) * z if camera["ortho"] else near * far / (near + (far - near) * z)
    depth = 1 - np.log(np.maximum(near, eye) / near) / np.log(far / near)
    save("depth", np.repeat(depth, 3, axis=2))
    # Stable, legible false colours across camera cuts and culling changes.
    keys, dense = np.unique(ids[:, :, 0].ravel(), return_inverse=True)
    colors = np.zeros((len(keys), 3), dtype="f4")
    for i, k in enumerate(keys):
        if k:
            row = rows[int(k)]
            code = zlib.crc32(row.get("entity", row["model"]).encode("utf8"))
            colors[i] = [(54 + ((code >> n) & 255) * 0.75) / 255 for n in (0, 8, 16)]
    save("entity", colors[dense].reshape(*absent.shape, 3))
    if decals:
        keys, dense = np.unique(data[1][:, :, 1].ravel(), return_inverse=True)
        colors = np.full((len(keys), 3), 0.09, dtype="f4")
        for i, k in enumerate(keys):
            if k:
                name = decals[str(int(k))]["entity"]
                code = zlib.crc32(name.encode("utf8"))
                colors[i] = [(54 + ((code >> n) & 255) * 0.75) / 255 for n in (0, 8, 16)]
        save("decal", colors[dense].reshape(*absent.shape, 3))
    return layers


def _script(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )


def _save_data(folder, data):
    # Decode only the tile under the cursor, with all original bits. A
    # local script per tile also works on file: without an HTTP service.
    import numpy as np

    if not data:
        return
    h, w = data[0].shape[:2]
    (folder / "tiles").mkdir()
    for y in range(0, h, SIDE):
        for x in range(0, w, SIDE):
            key = y // SIDE * ((w + SIDE - 1) // SIDE) + x // SIDE
            # Byte shuffle is reversible, including depth and half-floats.
            buf = b"".join(layer[y : y + SIDE, x : x + SIDE].view("u1").transpose(2, 0, 1).tobytes() for layer in data)
            content = base64.b64encode(zlib.compress(buf, 1))
            (folder / "tiles" / f"{key}.js").write_bytes(b"receive(" + str(key).encode() + b',"' + content + b'");\n')


def _tools():
    local = str(TOOLS / "python")
    if local not in sys.path:
        sys.path.insert(0, local)
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise Problem(
            "missing_surface_tools", "Install NumPy and Pillow using python scripts/bootstrap.py --python."
        ) from exc
    return np, Image


def recorder(out, request, selected):
    np, Image = _tools()
    layers_requested = request["layers"]
    pixels = request["pixels"]
    if layers_requested:
        template = Path(__file__).with_name("surfaces.html").read_text(encoding="utf8")

    def record(item, temp):
        info, data = _read(item, temp, 0 if layers_requested else len(pixels))
        rows = {row["id"]: row for row in info["draws"]}
        _require(len(rows) == len(info["draws"]) and 0 not in rows)
        size = (item["width"], item["height"])
        samples = [
            _pixel(x, y, info, data, rows, size, None if layers_requested else i) for i, (x, y) in enumerate(pixels)
        ]
        with Image.open(item["file"]) as original:
            for sample in samples:
                sample["finalRGB"] = list(original.getpixel(tuple(sample["pixel"]))[:3])
        length = (temp / (item["name"] + ".surface")).stat().st_size
        if not layers_requested:
            return dict(samples=samples, readbackBytes=length)
        path = f"layers/{item['name']}/"
        dest = out / path
        dest.mkdir(parents=True)
        visible = sum(row["pixels"] for row in rows.values())
        invalid = sum(int(layer.size - np.count_nonzero(np.isfinite(layer))) for layer in data[1:])
        entities = _statistics(rows, data, selected) if rows else []
        decals = info.get("decals", {})
        layers = _images(dest, info["camera"], data, rows, decals) if rows else {}
        manifest = dict(
            schema=RECORD,
            tile=SIDE,
            size=[item["width"], item["height"]],
            camera=info.get("camera"),
            tick=item["tick"],
            frame=item["frame"],
            original=f"../../frames/{item['name']}.png",
            layers=layers,
            covered=visible,
            draws=list(rows.values()),
            decals=decals,
            samples=samples,
            nonFinite=invalid,
        )
        packed = _script(manifest)
        (dest / "catalog.json").write_text(packed + "\n", encoding="utf8")
        _save_data(dest, data if rows else [])
        (dest / "index.html").write_text(template.replace("%%SURFACES%%", packed), encoding="utf8")
        return dict(
            page=path + "index.html",
            readbackBytes=length,
            catalog=path + "catalog.json",
            covered=visible,
            draws=len(rows),
            nonFinite=invalid,
            entities=entities,
            samples=samples,
            layers={k: path + v for k, v in layers.items()},
        )

    return record
