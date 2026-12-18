"""Synthetic feedback with a valid embedded screenshot and a replay across reset."""

import base64
import copy
import hashlib
import json
import struct
import zlib


def png(value):
    def chunk(name, payload):
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 9, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes([value]) * 48) * 9))
        + chunk(b"IEND", b"")
    )


def embedded(value):
    return "data:image/png;base64," + base64.b64encode(png(value)).decode()


def example():
    versions = {
        "engine": "0.2.0",
        "engineSha256": "a" * 64,
        "codeSha256": "b" * 64,
        "scripts": {"assets/scripts/风.lua": "c" * 64},
        "resources": {"game.json": "d" * 64, "scenes/main.json": "e" * 64},
    }
    stamp = hashlib.sha256(
        json.dumps(versions, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    anchor = {
        "generation": 2,
        "ticks": 7,
        "scene": "scenes/main.json",
        "seed": 17,
        "frame": 4,
        "viewport": [16, 9],
        "design": [16, 9],
        "fit": [0, 0, 16, 9],
        "camera2d": {"center": [8, 4.5]},
        "camera3d": {"fov": 52},
    }
    entity = {"position": [6, 2, 0]}
    snapshot = {k: anchor[k] for k in ("scene", "seed", "frame", "camera2d", "camera3d")}
    snapshot.update(
        entities={"pilot": entity},
        state={"entities": {"pilot": {"speed": 8}}},
        config={"pace": 2},
        warnings=[],
        errors=[],
        running=True,
        input={"keys": ["W"]},
    )
    steps = [
        {"op": "key", "key": "RIGHT", "down": True},
        {"op": "advance", "frames": 3},
        {"op": "reset"},
        {"op": "mouse", "x": 3.2, "y": 8, "wheel": 0.5},
        {"op": "key", "key": "W", "down": True},
        {"op": "advance", "frames": 4},
    ]
    return {
        "schema": "ifscape.feedback/1",
        "id": "fb-" + "1" * 24,
        "project": "cloud",
        "platform": "web",
        "createdUtc": "2025-01-01T00:00:00Z",
        "anchor": anchor,
        "versions": versions,
        "snapshot": snapshot,
        "note": "这里速度太快，能柔和些吗？",
        "screenshot": embedded(44),
        "selection": {
            "id": "pilot",
            "entity": copy.deepcopy(entity),
            "state": {"speed": 8},
            "resources": ["assets/scripts/风.lua"],
            "bounds": [6, 2, 2, 3],
        },
        "marks": [{"kind": "rect", "from": [6, 2], "to": [8, 5]}, {"kind": "arrow", "from": [1, 1], "to": [8, 5]}],
        "recording": {
            "steps": steps,
            "recordedWith": "0.2.0",
            "seed": 17,
            "scene": "scenes/main.json",
            "recordedTicks": 7,
        },
        "recent": steps[-2:],
        "requiresHistory": False,
        "history": [{"generation": 1, "ticks": 0, "stamp": stamp}, {"generation": 2, "ticks": 3, "stamp": stamp}],
    }
