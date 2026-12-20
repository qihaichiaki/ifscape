"""Read only FBX container metadata. Keep geometry, arrays and animation curves opaque.

FBX stores *absolute* end offsets (64-bit from 7.5). Rebuild those offsets while
replacing media paths with private names before Blender ever sees the file.
"""

from __future__ import annotations

from hashlib import sha256
import math
import mmap
import struct

from toolchain.projects.project import Problem


MAGIC = b"Kaydara FBX Binary  \0\x1a\0"
NUMBERS = {b"Y": "h", b"C": "?", b"I": "i", b"L": "q", b"F": "f", b"D": "d"}
PATHS = {b"filename", b"relativefilename", b"filepath", b"path", b"relpath", b"relativepath"}
MEDIA = {b"Texture", b"Video"}


def require(condition, message, **context):
    if not condition:
        raise Problem("invalid_fbx", message, **context)


def properties(data, start, stop, count):
    """Decode small scalar metadata only. Never decode FBX arrays or embedded files."""
    require(count <= 64, "Too many values in FBX metadata", offset=start)
    values = []
    for _ in range(count):
        last = start
        code = data[start : start + 1]
        start += 1
        if code == b"S":
            (size,) = struct.unpack_from("<I", data, start)
            start += 4
            require(size <= 65536 and start + size <= stop, "Invalid FBX metadata string", offset=last)
            value = data[start : start + size]
            start += size
        else:
            require(code in NUMBERS, "Unsupported FBX metadata type", offset=last)
            fmt = "<" + NUMBERS[code]
            (value,) = struct.unpack_from(fmt, data, start)
            start += struct.calcsize(fmt)
        values.append(value)
    require(values and start == stop, "Invalid FBX property length", offset=start)
    return values, last


def axis_settings(up, forward):
    # FBX stores the camera-facing direction, opposite the artist's forward.
    u, f = ("XYZ".index(value[-1]) for value in (up, forward))
    us = -1 if up.startswith("-") else 1
    fs = 1 if forward.startswith("-") else -1
    return {
        "UpAxis": u,
        "UpAxisSign": us,
        "FrontAxis": f,
        "FrontAxisSign": fs,
        "CoordAxis": 3 - u - f,
        "CoordAxisSign": us * fs * (1 if (f - u) % 3 == 1 else -1),
    }


def axes(settings):
    result = {}
    for field, name, factor in (("Up", "up", 1), ("Front", "forward", -1), ("Coord", "right", 1)):
        index, sign = settings.get(field + "Axis"), settings.get(field + "AxisSign")
        require(
            type(index) is int and index in range(3) and sign in (-1, 1),
            "Export the FBX with complete axis metadata",
            field=field,
        )
        result[name] = ("-" if sign * factor < 0 else "") + "XYZ"[index]
    require(len({v[-1] for v in result.values()}) == 3, "FBX coordinate axes must be distinct")
    return result


class Stage:
    def __init__(self, data, options):
        require(
            data[: len(MAGIC)] == MAGIC, "Export a binary FBX 7.x file. ASCII FBX is not supported.", path="/source"
        )
        (self.version,) = struct.unpack_from("<I", data, len(MAGIC))
        require(7100 <= self.version < 8000, "Use binary FBX 7.1 or later in the 7.x series", version=self.version)
        self.header = struct.Struct("<QQQB" if self.version >= 7500 else "<IIIB")
        self.data = data
        self.out = None
        self.settings = {}
        self.copyright = ""
        self.override = axis_settings(options["up"], options["forward"]) if "up" in options else {}
        self.images = {}
        self.relative = {}
        self.bones = []
        self.meshes = 0
        self.takes = {}
        self.count = 0

    def reference(self, raw, key, media):
        # Only compare strings here. Neither an FBX absolute name nor a relative
        # name is ever passed to a filesystem API, even for a missing texture.
        path = raw.decode("utf-8").replace("\\", "/")
        name = path.rsplit("/", 1)[-1]
        if not name:
            return b""
        require(len(name) <= 255 and not any(ord(c) < 32 for c in name), "Invalid FBX image name")
        ext = name.rsplit(".", 1)[-1].lower()
        require(ext in ("png", "jpg", "jpeg"), "Use PNG or JPEG textures for FBX import", image=name)
        ident = name.casefold()
        if key.startswith(b"rel"):
            require(
                self.relative.setdefault(ident, path.casefold()) == path.casefold(),
                "Different FBX images share a filename. Rename one at source.",
                image=name,
            )
        require(media.setdefault("image", ident) == ident, "Conflicting filenames in one FBX image", image=name)
        entry = self.images.setdefault(ident, {"name": name, "file": f"map{len(self.images):04d}.{ext}"})
        return entry["file"].encode("ascii")

    def rewrite(self, path, start, stop, count, obj):
        key = path[-1]
        lower = key.lower()
        if path[-2:] == (b"MetaData", b"Copyright") and count:
            values, _ = properties(self.data, start, stop, count)
            require(len(values) == 1 and isinstance(values[0], bytes), "Invalid FBX copyright metadata")
            text = values[0].decode("utf-8")
            require("\0" not in text, "Invalid FBX copyright text")
            if text and self.copyright != text:
                self.copyright = self.copyright + "\n" + text if self.copyright else text
        if key in (b"Model", b"AnimationStack") and path[-2:] == (b"Objects", key):
            values, _ = properties(self.data, start, stop, count)
            require(len(values) >= 3 and isinstance(values[1], bytes), "Missing FBX object name")
            name = values[1].split(b"\0", 1)[0].decode("utf-8")
            if key == b"AnimationStack":
                require(name and name not in self.takes, "Give each FBX take a unique name", take=name)
                self.takes[name] = obj
            elif values[2] in (b"LimbNode", b"Root"):
                self.bones.append(name)
            elif values[2] == b"Mesh":
                self.meshes += 1
        if key == b"Content" and count and len(path) > 1 and path[-2] in MEDIA:
            (length,) = struct.unpack_from("<I", self.data, start + 1)
            require(
                self.data[start : start + 1] == b"R" and count == 1 and start + 5 + length == stop,
                "Invalid embedded FBX image",
            )
            if length:
                obj["embedded"] = sha256(memoryview(self.data)[start + 5 : stop]).hexdigest()
        if (
            key == b"P"
            and b"Properties70" in path
            and (path[0] == b"GlobalSettings" or len(path) > 1 and path[1] in (*MEDIA, b"AnimationStack"))
        ):
            props, last = properties(self.data, start, stop, count)
            require(isinstance(props[0], bytes), "Invalid FBX property name", offset=start)
            key = props[0].decode("utf-8")
            if path[0] == b"GlobalSettings":
                self.settings[key] = props[-1]
                if key in self.override:
                    require(self.data[last : last + 1] == b"I", "Expected integer FBX axis", field=key)
                    return self.data[start:last] + struct.pack("<ci", b"I", self.override[key])
            elif path[1] == b"AnimationStack" and key in ("LocalStart", "LocalStop"):
                obj[key] = props[-1]
            elif path[1] in MEDIA and props[0].lower() in PATHS:
                require(isinstance(props[-1], bytes), "Invalid FBX image property", field=key)
                alias = self.reference(props[-1], props[0].lower(), obj)
                return self.data[start:last] + struct.pack("<cI", b"S", len(alias)) + alias
        if lower in PATHS and count:
            props, _ = properties(self.data, start, stop, count)
            require(len(props) == 1 and isinstance(props[0], bytes), "Invalid FBX filename", offset=start)
            alias = self.reference(props[0], lower, obj) if len(path) > 1 and path[1] in MEDIA else b""
            return struct.pack("<cI", b"S", len(alias)) + alias
        return None

    def node(self, offset, limit, path, obj):
        header = self.header
        require(len(path) < 96 and offset + header.size <= limit, "Bad FBX node bounds", offset=offset)
        end, count, length, size = header.unpack_from(self.data, offset)
        if end == 0:
            require(not (count or length or size), "Invalid FBX node terminator", offset=offset)
            if self.out is not None:
                self.out.extend(bytes(header.size))
            return 0
        self.count += 1
        start = offset + header.size + size
        stop = start + length
        require(self.count <= 2_000_000 and size and stop <= end <= limit, "Invalid FBX node", offset=offset)
        key = self.data[start - size : start]
        require(
            key not in (b"Cache", b"Audio", b"AudioClip", b"Container", b"Reference"),
            "Bake external content into the FBX before import",
            node=key.decode("utf-8"),
        )
        parent = path
        path = (*path, key)
        if parent == (b"Objects",):
            obj = {}
        rewritten = self.rewrite(path, start, stop, count, obj)
        if self.out is not None:
            index = len(self.out)
            self.out.extend(self.data[offset:start])
            if rewritten is None:
                self.out.extend(memoryview(self.data)[start:stop])
            else:
                self.out.extend(rewritten)
                length = len(rewritten)
        while stop < end:
            following = self.node(stop, end, path, obj)
            if not following:
                require(stop + header.size == end, "Trailing data in FBX node", offset=stop)
                break
            stop = following
        if parent == (b"Objects",) and key in MEDIA:
            if key == b"Video" or "embedded" in obj:
                require("image" in obj, "Missing FBX video filename")
            if "embedded" in obj:
                item = self.images[obj["image"]]
                require(
                    item.setdefault("embedded", obj["embedded"]) == obj["embedded"],
                    "Different embedded FBX images share a filename",
                    image=item["name"],
                )
        if self.out is not None:
            header.pack_into(self.out, index, len(self.out), count, length, size)
        return end

    def write(self, target):
        # A read-only preview never allocates a second copy of the asset.
        if target is not None:
            self.out = bytearray(self.data[:27])
        offset = 27
        while following := self.node(offset, len(self.data), (), {}):
            offset = following
        unit = self.settings.get("UnitScaleFactor", 1.0)
        require(type(unit) in (int, float) and 0 < unit < math.inf, "Invalid FBX UnitScaleFactor")
        axes_before = axes(self.settings)
        if target is not None:
            self.out.extend(memoryview(self.data)[offset + self.header.size :])
            target.write_bytes(self.out)
        return {
            "version": self.version,
            "metersPerUnit": unit * 0.01,
            "copyright": self.copyright,
            "axes": axes_before,
            "importAxes": axes(self.override) if self.override else axes_before,
            "images": self.images,
            "bones": self.bones,
            "meshes": self.meshes,
            "takes": self.takes,
        }


def stage(source, target, options, expected):
    require(27 <= source.stat().st_size <= 512 * 1024**2, "Choose a binary FBX of at most 512 MiB")
    try:
        with source.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            staged = Stage(data, options).write(target)
            if sha256(data).hexdigest() != expected:
                raise Problem("changed", "The FBX changed during staging. Run again.", file=str(source))
            return staged
    except (struct.error, UnicodeDecodeError) as exc:
        raise Problem("invalid_fbx", "Invalid FBX metadata. Export a binary FBX with UTF-8 names.") from exc
