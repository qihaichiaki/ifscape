"""Select image sources for Windows. No derived file is ever written into a project."""

from __future__ import annotations

import base64
from collections import Counter
from functools import cache
import hashlib
import io
from pathlib import Path
import struct
import sys

from toolchain.build.content import ordered_map, sha256
from toolchain.projects.project import Problem
from toolchain.workspace import workspace
from .models import _metadata


@cache
def _numpy_distribution():
    # A warm build or a --no-build receipt check never needs the encoder.
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("numpy")
    except PackageNotFoundError:
        # Source workspaces may provide an importable module without wheel metadata.
        import numpy

        return numpy.__version__


def _checked_numpy_version():
    expected = _numpy_distribution()
    if "numpy" in sys.modules:
        import numpy

        if numpy.__version__ != expected:
            raise Problem(
                "cook_environment",
                f"NumPy {numpy.__version__} does not match installed metadata {expected}. "
                "Check the Python environment or restore the workbench.",
            )
    return expected


def recipe() -> str:
    # Pillow is used for decoding; the block encoder and mip rules are ours.
    import PIL

    return f"bc7-2-pillow-{PIL.__version__}-numpy-{_checked_numpy_version()}"


def _project_file(project, logical: str, *, rules=None) -> Path:
    name = Path(logical)
    if not logical.startswith("assets/") or name.as_posix() != logical or ".." in name.parts or ":" in logical:
        raise Problem("cook_source", "Expected a project asset.", source=logical)
    path = project.path / name
    if (rules or workspace.policy()).guard_project(path) != path:
        raise Problem("cook_source", "Texture input must be a regular project file.", source=logical)
    return path


def _image_source(model, index, row, doc, bin_range):
    # URI images on disk are handled by their own resource inventory entry.
    # Only decode data actually living inside this model. External .bin buffer
    # views can always be loaded by the standard glTF path.
    if not isinstance(row, dict):
        raise ValueError(f"Expected image object at {index}")
    uri = row.get("uri", "")
    if uri:
        if not isinstance(uri, str) or not uri.startswith("data:"):
            return None
        head, separator, data = uri.partition(",")
        if not separator or not head.endswith(";base64"):
            return None
        return base64.b64decode(data, validate=True)
    view = row.get("bufferView")
    if bin_range is None or type(view) is not int or not 0 <= view < len(doc.get("bufferViews", [])):
        return None
    record = doc["bufferViews"][view]
    if record.get("buffer") != 0 or not doc.get("buffers") or "uri" in doc["buffers"][0]:
        return None
    begin, size = record.get("byteOffset", 0), record.get("byteLength")
    offset, limit = bin_range
    if type(begin) is not int or type(size) is not int or begin < 0 or size <= 0 or begin + size > limit:
        raise ValueError(f"Image {index} exceeds the binary buffer")
    with model.open("rb") as stream:
        stream.seek(offset + begin)
        value = stream.read(size)
        if len(value) != size:
            raise ValueError(f"Short read on image {index}")
        return value


def _images(path, selected=None):
    doc, binary = _metadata(path)
    bin_range = None
    if binary is not None:
        # _metadata validated the GLB version, chunk sizes and boundaries.
        with path.open("rb") as stream:
            stream.seek(12)
            while header := stream.read(8):
                length, kind = struct.unpack("<I4s", header)
                if kind == b"BIN\0":
                    bin_range = (stream.tell(), length)
                    break
                stream.seek(length, 1)
    for i, row in enumerate(doc.get("images", [])):
        if selected is not None and i != selected:
            continue
        content = _image_source(path, i, row, doc, bin_range)
        if content is not None:
            yield i, content


def _eligible(im):
    return (
        im.format in ("PNG", "JPEG")
        and im.mode in ("RGB", "RGBA", "L", "LA", "P")
        and min(im.size) >= 4
        and max(im.size) <= 8192
        and im.width * im.height >= 128 * 128
        and not getattr(im, "is_animated", False)
    )


def plan(project, resources: dict[str, str]) -> dict[str, str]:
    return _scan(project, resources)


def plan_files(project, files: dict[str, Path]):
    """Hash the actual staging inputs once, before inspecting their image metadata."""
    resources = dict(ordered_map(lambda item: (item[0], sha256(item[1])), list(files.items())))
    return resources, _scan(project, resources, files)


def _scan(project, resources, measured=None):
    from PIL import Image

    # Retain every path check, but load local ownership and exclusion rules
    # once for this pass. Never carry them across builds or workspaces.
    rules = workspace.policy()
    counts = Counter(resources.values())
    aliases = {}
    result = {}
    for logical, digest in sorted(resources.items()):
        if not logical.startswith("assets/"):
            continue
        ext = Path(logical).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".glb", ".gltf"):
            continue
        path = _project_file(project, logical, rules=rules)
        try:
            model = ext in (".glb", ".gltf")
            key = (ext if model else "image", digest)
            # Reuse only a hash just measured from this exact input. A
            # supplied inventory still needs a read of every duplicate.
            if measured is not None and measured[logical] != path:
                raise ValueError("Texture path differs from the staged input.")
            if measured is None and counts[digest] > 1 and sha256(path) != digest:
                raise ValueError("Duplicate source changed after planning. Build again.")
            if key not in aliases:
                rows = []
                if model:
                    for i, data in _images(path):
                        with Image.open(io.BytesIO(data)) as im:
                            if _eligible(im):
                                rows.append((f"#{i}", hashlib.sha256(data).hexdigest()))
                else:
                    with Image.open(path) as im:
                        if _eligible(im):
                            rows.append(("", digest))
                aliases[key] = rows
            for suffix, value in aliases[key]:
                result[logical + suffix] = value
        except (
            ValueError,
            OSError,
            TypeError,
            KeyError,
            IndexError,
            struct.error,
            Image.DecompressionBombError,
        ) as exc:
            raise Problem("cook_source", f"Cannot inspect textures in {logical}: {exc}", source=logical) from exc
    return result


def encode(project, logical: str, digest: str) -> bytes | None:
    from PIL import Image
    from .bc7 import dds

    _checked_numpy_version()  # bc7 has now imported the actual NumPy module.
    try:
        name, marker, tail = logical.rpartition("#")
        if marker and tail.isascii() and tail.isdecimal() and Path(name).suffix.lower() in (".glb", ".gltf"):
            path = _project_file(project, name)
            data = next((value for _, value in _images(path, int(tail))), None)
        else:
            data = _project_file(project, logical).read_bytes()
        if data is None or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Texture changed after planning. Build again.")
        with Image.open(io.BytesIO(data)) as im:
            if not _eligible(im):
                raise ValueError("Unsupported texture size or mode")
            return dds(im, guard_quality=True)
    except (ValueError, OSError, TypeError, KeyError, IndexError, struct.error, Image.DecompressionBombError) as exc:
        raise Problem("cook_source", f"Cannot encode {logical}: {exc}", source=logical) from exc
