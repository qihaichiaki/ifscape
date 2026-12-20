"""Static sound bank schema, project-safe media references and Web memory estimates."""

from __future__ import annotations

from pathlib import Path
import struct

from toolchain.projects.project import Problem, read_object

MIB = 1024 * 1024
WARM_BUDGET = 32 * MIB
POOL = {"files", "mode", "gain", "rate", "range", "panScale", "bus", "send", "cooldown"}
LAYER = {"file", "slot", "gain", "rate", "restart", "bus", "send"}


def _vorbis(stream, size):
    head = stream.read(58)
    if (len(head) != 58 or head[:6] != b"OggS\x00\x02" or
            head[26:39] != b"\x01\x1e\x01vorbis\x00\x00\x00\x00"):
        raise ValueError("expected an Ogg Vorbis stream")
    channels, rate = struct.unpack_from("<BI", head, 39)
    if channels not in (1, 2) or not 8000 <= rate <= 48000:
        raise ValueError("expected mono or stereo Vorbis at 8–48 kHz")
    # Bound I/O to one final Ogg page. Full checksums are verified by Sound.
    stream.seek(max(58, size - (27 + 255 + 255*255)))
    tail = stream.read(27 + 255 + 255*255)
    end = len(tail)
    while (i := tail.rfind(b"OggS\x00", 0, end)) >= 0:
        end = i
        if i + 27 > len(tail) or tail[i+14:i+18] != head[14:18] or not tail[i+5] & 4:
            continue
        table = i + 27 + tail[i+26]
        if table + sum(tail[i+27:table]) == len(tail):
            return channels, rate, int.from_bytes(tail[i+6:i+14], "little"), True
    raise ValueError("missing or incomplete final Vorbis page")


def _wave(stream, size):
    head = stream.read(12)
    end = int.from_bytes(head[4:8], "little") + 8
    if head[:4] != b"RIFF" or head[8:] != b"WAVE" or not 12 <= end <= size:
        raise ValueError("invalid or truncated WAV")
    fmt = data = None
    for _ in range(4096):
        if stream.tell() + 8 > end:
            break
        chunk, count = struct.unpack("<4sI", stream.read(8))
        offset = stream.tell() + count
        if offset > end:
            raise ValueError("truncated WAV chunk")
        if chunk == b"fmt ":
            if count < 16:
                raise ValueError("incomplete WAV format")
            fmt = struct.unpack("<HHIIHH", stream.read(16))
        elif chunk == b"data":
            data = count
        stream.seek(offset + count % 2)
    if not fmt or not data:
        raise ValueError("missing WAV format or sample data")
    codec, channels, rate, _, block, bits = fmt
    if not channels or not rate or not block:
        raise ValueError("invalid WAV format")
    if codec not in (1, 3, 65534):
        # Miniaudio also supports some compressed WAV variants. Do not
        # claim precise frame counts from a compressed block alignment.
        return channels, rate, None, False
    if block != channels * ((bits + 7) // 8) or data % block:
        raise ValueError("invalid WAV block alignment")
    frames = data // block
    paged = codec == 1 and bits == 16 and channels <= 2 and 8000 <= rate <= 48000 and frames >= rate*8
    return channels, rate, frames, paged


def _inspect(file: Path):
    vorbis = file.suffix.lower() == ".ogg"
    size = file.stat().st_size
    if size > (64 if vorbis else 128) * MIB:
        raise ValueError("audio source exceeds the player file size limit")
    with file.open("rb") as stream:
        channels, rate, frames, paged = (_vorbis if vorbis else _wave)(stream, size)
    result = {"bytes": size, "channels": channels, "rate": rate, "paged": paged}
    if frames is not None:
        # The 48 kHz WAV path also emits the last fractional source interval.
        output = frames if paged else (frames*48000 + rate - 1) // rate
        if not 1 <= output <= 16 * MIB:
            raise ValueError("empty audio or clip exceeds 16,777,216 frames")
        result.update(seconds=round(frames / rate, 6), webBufferBytes=8 * output)
    return result


def _text(value, limit):
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        return False
    try:
        return len(value.encode("utf8")) <= limit
    except UnicodeError:
        return False


def _asset(name, bank=False):
    if not _text(name, 240) or not name.startswith("assets/") or any(c in name for c in ':\\<>"|?*'):
        return False
    if any(not part or part.startswith(".") or part.endswith((".", " ")) or part == "__pycache__"
           for part in name.split("/")):
        return False
    return name.endswith(".sound.json") if bank else name.lower().endswith((".wav", ".ogg"))


def _complexity(item, depth=0):
    if depth > 16:
        return 65537
    if isinstance(item, dict):
        return 2 + len(item) + sum(_complexity(v, depth+1) for v in item.values())
    if isinstance(item, list):
        return 2 + sum(_complexity(v, depth+1) for v in item)
    return 1


def check_audio_file(check, path, name):
    """Use the same path policy and decoded-size estimate for every audio reference."""
    if not _asset(name):
        check.issue(path, "expected a canonical assets/*.wav or assets/*.ogg path of at most 240 UTF-8 bytes")
        return None
    before = len(check.issues)
    check.reference(path, name)
    if len(check.issues) != before:
        return None
    try:
        # Check protected project locations too, before probing a single byte.
        target = check.rules.guard_project(check.project.path / name)
        return _inspect(target)
    except (ValueError, OSError, Problem, struct.error) as exc:
        check.issue(path, f"{name}: {exc}")
        return None


class _Bank:
    def __init__(self, check):
        self.check = check
        self.issue = check.issue
        self.media = {}
        self.seen = set()
        self.refs = 0
        self.warnings = []

    def media_file(self, name, path):
        self.refs += 1
        if self.refs > 4096:
            if self.refs == 4097:
                self.issue(path, "sound bank exceeds 4096 media references")
            return
        if isinstance(name, str) and name in self.seen:
            return
        info = check_audio_file(self.check, path, name)
        if info is None:
            return
        self.seen.add(name)
        self.media[name] = info
        if "webBufferBytes" not in info:
            self.warnings.append({"file": name, "message": "compressed WAV size unknown until decode"})

    def group(self, value, path, limit):
        if not isinstance(value, dict) or len(value) > limit:
            self.issue(path, f"expected an object with up to {limit} entries")
            return
        for name, obj in sorted(value.items()):
            loc = path + "/" + name
            if not _text(name, 96) or "/" in name or "\\" in name:
                self.issue(path, "expected names of 1..96 UTF-8 bytes without slashes or controls")
                continue
            if not isinstance(obj, dict):
                self.issue(loc, "expected an object")
                continue
            yield name, obj, loc

    def fields(self, obj, path, valid):
        for key in sorted(obj.keys() - valid):
            self.issue(path + "/" + key, "unknown sound bank property")
        if "bus" in obj and obj["bus"] not in ("music", "effects", "dialogue", "ui"):
            self.issue(path + "/bus", "expected music, effects, dialogue or ui")

    def number(self, obj, path, key, low, high, *, pair=False, ordered=True, integer=False):
        if key not in obj:
            return
        value = obj[key]
        values = value if pair and isinstance(value, list) else [value]
        types = (int,) if integer else (int, float)
        if ((values is value and len(values) != 2) or
                any(type(v) not in types or not low <= v <= high for v in values)):
            expected = "integer" if integer else "number or pair" if pair else "number"
            self.issue(path + "/" + key, f"expected {expected} in [{low},{high}]")
        elif ordered and len(values) == 2 and values[0] > values[1]:
            self.issue(path + "/" + key, "expected an ascending range")

    def pool(self, obj, path, base):
        self.fields(obj, path, POOL | {"surfaces"} if base else POOL)
        if obj.get("mode", "shuffle") not in ("shuffle", "sequence"):
            self.issue(path + "/mode", "expected shuffle or sequence")
        self.number(obj, path, "gain", 0, 1, pair=True)
        self.number(obj, path, "rate", .25, 4, pair=True)
        self.number(obj, path, "range", .001, 1e6)
        self.number(obj, path, "send", 0, 1)
        self.number(obj, path, "panScale", 0, 1)
        self.number(obj, path, "cooldown", 0, 36000, integer=True)
        files = obj.get("files")
        location = path + "/files"
        if isinstance(files, str):
            self.media_file(files, location)
            return 1
        if not isinstance(files, list) or not 1 <= len(files) <= 64:
            self.issue(location, "expected 1..64 audio files")
            return 0
        seen = set()
        for i, name in enumerate(files):
            at = f"{location}/{i}"
            if isinstance(name, str):
                if name in seen:
                    self.issue(at, f"duplicate variant {name}")
                seen.add(name)
            self.media_file(name, at)
        return len(files)

    def scene(self, obj, path):
        self.fields(obj, path, {"fade", "layers"})
        self.number(obj, path, "fade", 0, 60)
        slots, files = {}, set()
        layers = obj.get("layers")
        if not layers:
            self.issue(path + "/layers", "expected at least one layer")
        for name, layer, at in self.group(layers, path + "/layers", 16):
            self.fields(layer, at, LAYER)
            self.number(layer, at, "gain", 0, 1, pair=True, ordered=False)
            self.number(layer, at, "rate", .25, 4)
            self.number(layer, at, "send", 0, 1)
            if "restart" in layer and type(layer["restart"]) is not bool:
                self.issue(at + "/restart", "expected a boolean")
            slot = layer.get("slot")
            if type(slot) is not int or not 0 <= slot <= 15:
                self.issue(at + "/slot", "expected an integer loop slot in [0,15]")
            elif slot in slots:
                self.issue(at + "/slot", f"loop slot already assigned to {slots[slot]}")
            else:
                slots[slot] = name
            source = layer.get("file")
            self.media_file(source, at + "/file")
            if isinstance(source, str) and source in self.media:
                files.add(source)
        buffers = sum(self.media[f].get("webBufferBytes", 0) for f in files)
        warm = sum(self.media[f]["webBufferBytes"] for f in files if self.media[f]["paged"])
        if warm > WARM_BUDGET:
            self.warnings.append({"path": path, "message": "paged layers exceed the Web 32 MiB preparation budget"})
        return {"slots": {v: k for k, v in slots.items()}, "webBufferBytes": buffers, "prepareBytes": warm}

    def inspect(self, j):
        self.fields(j, "", {"version", "events", "scenes"})
        if "version" in j and (type(j["version"]) is not int or j["version"] != 1):
            self.issue("/version", "expected sound bank version 1")
        events, scenes = {}, {}
        for key, event, path in self.group(j.get("events", {}), "/events", 512):
            variants = self.pool(event, path, True)
            surfaces = {name: self.pool(branch, at, False) for name, branch, at in
                        self.group(event.get("surfaces", {}), path + "/surfaces", 64)}
            events[key] = {"variants": variants, "surfaces": surfaces, "bus": event.get("bus", "effects")}
        for key, scene, path in self.group(j.get("scenes", {}), "/scenes", 128):
            scenes[key] = self.scene(scene, path)
        if not events and not scenes:
            self.issue("", "expected at least one event or scene")
        return {"file": self.check.file, "events": events, "scenes": scenes, "media": self.media,
                "bytes": sum(item["bytes"] for item in self.media.values()), "warnings": self.warnings}


def check_sound_bank(check, file: Path) -> dict:
    if not _asset(check.file, bank=True):
        check.issue("", "expected a canonical assets/*.sound.json path of at most 240 UTF-8 bytes")
    elif file.stat().st_size > MIB:
        check.issue("", "sound bank exceeds 1 MiB")
    else:
        obj = read_object(file)
        if _complexity(obj) <= 65536:
            return _Bank(check).inspect(obj)
        check.issue("", "excessive sound bank nesting or size")
    return {"file": check.file}
