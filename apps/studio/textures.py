"""Small source-image previews from the current Studio resource snapshot."""

import base64
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
import struct
from threading import Lock
from types import SimpleNamespace

from toolchain.assets.models import local_model_path
from toolchain.assets.preflight_data import objects, ref
from toolchain.build.identity import digest
from toolchain.projects.project import Problem
from .collision_mesh import Source, mounted_bytes, MAX_BYTES
from .document import require

IMAGE = (".png", ".jpg", ".jpeg")
MODELS = (".glb", ".gltf")
MAX_PIXELS = 8192**2
CACHE_BYTES = 12 * 1024**2


def image_ref(source, index):
    row = ref(objects(source.doc, "images"), index, "images")
    uri = row.get("uri", "")
    if uri and not uri.startswith("data:"):
        root = source.session.project.path
        path = local_model_path(root / source.model, root / "assets", uri)
        return {"file": path.relative_to(root).as_posix()}
    return {"file": source.model, "image": index}


def embedded(source, index):
    image = ref(objects(source.doc, "images"), index, "images")
    if uri := image.get("uri"):
        head, _, payload = uri.partition(",")
        require(head.startswith("data:") and head.endswith(";base64"), "请直接预览外部贴图。", "invalid_texture")
        return base64.b64decode(payload, validate=True)
    view = ref(source.views, image["bufferView"], "bufferViews")
    data = source.buffer(view["buffer"])
    start, size = view.get("byteOffset", 0), view["byteLength"]
    require(
        type(start) is int and type(size) is int and start >= 0 and size > 0 and start + size <= len(data),
        "内嵌贴图范围超出缓冲区。",
        "invalid_texture",
    )
    return data[start : start + size]


def preview(data, edge, channel):
    from PIL import Image

    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
            require(image.width * image.height <= MAX_PIXELS, "贴图超过 6,711 万像素。", "texture_limit")
            row = {"width": image.width, "height": image.height, "format": image.format, "bytes": len(data)}
            # Split packed data before alpha-aware filtering. An invisible
            # texel can still carry valid roughness and metal information.
            if channel != "rgba":
                image = image.convert("RGBA").getchannel(channel.upper())
            image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            out = BytesIO()
            if channel == "rgba":
                image = image.convert("RGBA")
            image.save(out, format="PNG", compress_level=2)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise Problem("invalid_texture", "无法解码，请检查 PNG 或 JPEG 文件。") from exc
    return {
        **row,
        "sha256": digest(data),
        "preview": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii"),
    }


class Thumbnails:
    """One decoder per Studio project, no full-size images held between requests."""

    def __init__(self):
        self.lock = Lock()
        self.items = OrderedDict()
        self.bytes = 0

    def read(self, page, item):
        name, index = item["file"], item.get("image")
        versions = page.mounted.versions["resources"]
        key = (name, index, page.edge, page.channel)
        prior = self.items.get(key)
        if prior is not None and all(versions.get(k) == v for k, v in prior[0].items()):
            self.items.move_to_end(key)
            return prior[1]
        if index is None:
            data = mounted_bytes(page.mounted, name, MAX_BYTES)
            sources = {name: versions[name]}
        else:
            if page.source is None or page.source.model != name:
                page.source = None
                page.source = Source(page.mounted, name)
            data = embedded(page.source, index)
            sources = dict(page.source.files)
        row = preview(data, page.edge, page.channel)
        if prior:
            self.bytes -= len(prior[1]["preview"])
        self.items[key] = (sources, row)
        self.items.move_to_end(key)
        self.bytes += len(row["preview"])
        while self.bytes > CACHE_BYTES or len(self.items) > 256:
            self.bytes -= len(self.items.popitem(last=False)[1][1]["preview"])
        return row


class TexturePage:
    """Validate under the session lock. Decode outside it so saving and picking stay responsive."""

    def __init__(self, session, args):
        self.edge, self.items = args.get("size", 128), args.get("items")
        self.channel = args.get("channel", "rgba")
        require(self.channel in ("rgba", "r", "g", "b", "a"), "预览通道为 rgba、r、g、b 或 a。", "invalid_texture")
        require(
            args.get("stamp", session.stamp) == session.stamp, "素材已更新，请重新获取贴图引用。", "source_conflict"
        )
        require(type(self.edge) is int and 48 <= self.edge <= 512, "贴图预览长边为 48 到 512 像素。", "texture_limit")
        limit = min(12, 512**2 // self.edge**2)
        require(
            isinstance(self.items, list) and 0 < len(self.items) <= limit,
            f"本次最多预览 {limit} 张贴图。",
            "texture_limit",
        )
        for item in self.items:
            require(isinstance(item, dict) and set(item) <= {"file", "image"}, "请提供贴图引用。", "invalid_texture")
            name = item.get("file")
            require(
                isinstance(name, str) and name.startswith("assets/") and name in session.versions["resources"],
                "请提供已挂载的工程贴图或模型。",
                "missing_resource",
            )
            suffix = Path(name).suffix.lower()
            require(
                (suffix in IMAGE and "image" not in item)
                or (suffix in MODELS and type(item.get("image")) is int and item["image"] >= 0),
                "请指定工程 PNG/JPEG 或模型内的图像编号。",
                "invalid_texture",
            )
        self.mounted = SimpleNamespace(versions=session.versions, project=session.project)
        self.cache = session.textures
        self.revision, self.stamp = session.revision, session.stamp
        self.source = None

    def render(self):
        result = []
        try:
            for item in self.items:
                try:
                    with self.cache.lock:
                        row = self.cache.read(self, item)
                except Problem as exc:
                    row = {"code": exc.code, "reason": str(exc)}
                except (
                    OSError,
                    TypeError,
                    KeyError,
                    IndexError,
                    AttributeError,
                    OverflowError,
                    ValueError,
                    struct.error,
                ):
                    row = {"code": "invalid_texture", "reason": "无法读取贴图，请检查模型与其图片来源。"}
                result.append({**item, **row})
        finally:
            self.source = None
        return {"revision": self.revision, "stamp": self.stamp, "channel": self.channel, "items": result}
