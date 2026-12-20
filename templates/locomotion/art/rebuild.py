"""Rebuild the locomotion template's CC0 character from Quaternius' UAL1_RM.glb."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

SOURCE = "9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53"
IN_PLACE = {"Walk_Loop": "Walk", "Jog_Fwd_Loop": "Jog", "Sprint_Loop": "Sprint"}
CLIPS = {
    *IN_PLACE,
    "Idle_Loop",
    "Turn90_L",
    "Turn90_R",
    "Sword_Attack",
    "Jump_Loop",
    "Punch_Jab",
    "Crawl_Exit",
    "GroundSit_Exit",
    "Counter_Give",
    "Interact",
}


def in_place(doc, clip):
    # Only these three clips move the named root, strictly in +Z with zero
    # vertical motion or start offset. Share all authored joint sample data.
    root = next(i for i, node in enumerate(doc["nodes"]) if node["name"] == "root")
    channels, samplers = [], []
    for channel in clip["channels"]:
        if channel["target"] == {"node": root, "path": "translation"}:
            continue
        channels.append({**channel, "sampler": len(samplers)})
        samplers.append(clip["samplers"][channel["sampler"]])
    assert len(channels) + 1 == len(clip["channels"])
    return {"name": IN_PLACE[clip["name"]], "channels": channels, "samplers": samplers}


def trim(raw):
    if hashlib.sha256(raw).hexdigest() != SOURCE:
        raise ValueError("Expected the exact CC0 source described in art/SOURCE.md")
    (size,) = struct.unpack_from("<I", raw, 12)
    doc = json.loads(raw[20 : 20 + size])
    data = memoryview(raw)[28 + size :]
    doc["asset"]["copyright"] = "Quaternius, Universal Animation Library, CC0 1.0"
    doc["animations"] = [clip for clip in doc["animations"] if clip["name"] in CLIPS]
    # Asset browsers often preview the first clip by default.
    doc["animations"].sort(key=lambda clip: clip["name"] != "Idle_Loop")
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
    doc["animations"] += [in_place(doc, clip) for clip in doc["animations"] if clip["name"] in IN_PLACE]
    # Append the paired turn without shifting existing animation slots.
    doc["animations"].sort(key=lambda clip: clip["name"] == "Turn90_R")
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
