"""Produce the small CC0 regression fixture from Quaternius' original UAL1_RM.glb."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

SOURCE = "9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53"
CLIPS = {"Idle_Loop", "Walk_Loop", "Jog_Fwd_Loop", "Sprint_Loop", "Turn90_L", "Sword_Attack"}


def trim(raw):
    if hashlib.sha256(raw).hexdigest() != SOURCE:
        raise ValueError("Expected the exact CC0 source described in tests/fixtures/media/models/quaternius.md")
    (size,) = struct.unpack_from("<I", raw, 12)
    doc = json.loads(raw[20 : 20 + size])
    data = memoryview(raw)[28 + size :]
    doc["asset"]["copyright"] = "Quaternius, Universal Animation Library, CC0 1.0"
    doc["animations"] = [clip for clip in doc["animations"] if clip["name"] in CLIPS]
    assert {clip["name"] for clip in doc["animations"]} == CLIPS
    # This specific export has no embedded images or sparse data. Copy the
    # original accessors and buffers without quantizing or resampling channels.
    refs = [(skin, "inverseBindMatrices") for skin in doc["skins"]]
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            refs.append((primitive, "indices"))
            refs.extend((primitive["attributes"], key) for key in primitive["attributes"])
    for clip in doc["animations"]:
        for sampler in clip["samplers"]:
            refs.extend([(sampler, "input"), (sampler, "output")])
    kept = sorted({obj[key] for obj, key in refs})
    order = {old: new for new, old in enumerate(kept)}
    for obj, key in refs:
        obj[key] = order[obj[key]]
    doc["accessors"] = [doc["accessors"][index] for index in kept]
    binary, views, offsets = bytearray(), [], {}
    for accessor in doc["accessors"]:
        index = accessor["bufferView"]
        if index not in offsets:
            view = doc["bufferViews"][index]
            start = view["byteOffset"]
            binary.extend(bytes(-len(binary) % 4))
            offsets[index] = len(views)
            views.append({**view, "byteOffset": len(binary)})
            binary.extend(data[start : start + view["byteLength"]])
        accessor["bufferView"] = offsets[index]
    doc["bufferViews"] = views
    binary.extend(bytes(-len(binary) % 4))
    doc["buffers"][0]["byteLength"] = len(binary)
    header = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    header += b" " * (-len(header) % 4)
    lead = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(binary), len(header), b"JSON")
    return lead + header + struct.pack("<I4s", len(binary), b"BIN\0") + binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = trim(args.source.read_bytes())
    with args.output.open("xb") as output:
        output.write(result)
    print(hashlib.sha256(result).hexdigest(), len(result))
