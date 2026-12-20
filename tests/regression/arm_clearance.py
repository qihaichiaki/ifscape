"""Independent skin check on the optional CC0 Knight.glb documented in docs/retarget.md."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.cli.test_root_motion import MODEL
from tests.support.cli import cli
from toolchain.assets.lod_glb import geometry
from toolchain.assets.retarget_io import library
from toolchain.assets.skin_pose import node_matrices, skin_positions
from toolchain.build.package import sha256
from toolchain.projects.project import scratch_dir, write_json

KNIGHT = "60428e3abc09ba83e595d256e3af8c5c976b46cdae599f0802fc82b4a3445168"
STRIDES = ("Walk_Loop", "Jog_Fwd_Loop", "Sprint_Loop")
CLIPS = STRIDES + (
    "Idle_Loop",
    "Counter_Give",
    "Punch_Jab",
    "Jump_Loop",
    "Sword_Attack",
    "Interact",
    "Crawl_Exit",
    "GroundSit_Exit",
    "Turn90_L",
)


def edges(faces):
    pairs = np.vstack([faces[:, [i, (i + 1) % 3]] for i in range(3)])
    return np.unique(np.sort(pairs, axis=1), axis=0)


def crossings(segments, triangles):
    """Two-sided segment/triangle intersections. Count each penetrating edge once."""
    lo, hi = segments.min(1), segments.max(1)
    a, b = triangles.min(1), triangles.max(1)
    near = ((a <= hi.max(0)) & (b >= lo.min(0))).all(1)
    if not near.any():
        return []
    a, b = a[near], b[near]
    overlaps = np.ones((len(segments), len(a)), dtype=bool)
    for k in range(3):
        overlaps &= (lo[:, k, None] <= b[:, k]) & (hi[:, k, None] >= a[:, k])
    i, j = np.where(overlaps)
    if not len(i):
        return []
    start, end = segments[i].transpose(1, 0, 2)
    x, y, z = triangles[near][j].transpose(1, 0, 2)
    d, e, f = end - start, y - x, z - x
    p, q = np.cross(d, f), np.cross(start - x, e)

    def dot(a, b):
        return np.einsum("ij,ij->i", a, b)

    det = dot(p, e)
    valid = np.abs(det) > 1e-13
    det = np.where(valid, det, 1)
    u, v, t = dot(start - x, p) / det, dot(d, q) / det, dot(f, q) / det
    hit = valid & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-5) & (t < 0.99999)
    return np.unique(i[hit])


def surfaces(rig):
    # Independent of the fitted spheres. This fixture has separate meshes
    # for each arm, the torso and the helmet. Ignore rigid hand-held gear.
    parts = {}
    for name in ("Knight_Body", "Knight_Head", "Knight_ArmLeft", "Knight_ArmRight"):
        i = rig.node(name)
        node = rig.nodes[i]
        (prim,) = rig.doc["meshes"][node["mesh"]]["primitives"]
        attrs, _, faces, *_ = geometry(rig.streams, prim, "/meshes")
        if "_Arm" not in name:
            parts[i] = (attrs, faces, None)
            continue
        joints = np.asarray(rig.doc["skins"][node["skin"]]["joints"])
        weight = attrs["WEIGHTS_0"]
        primary = joints[attrs["JOINTS_0"][np.arange(len(weight)), weight.argmax(1)]]
        side = ".l" if name.endswith("Left") else ".r"
        arm = [rig.node(j + side) for j in ("lowerarm", "wrist", "hand")]
        spans = edges(faces[np.isin(primary[faces], arm).all(1)])
        palm = np.isin(primary[spans], arm[1:]).all(1)
        parts[i] = (attrs, spans, palm)
    return parts


def measure(file, samples):
    result = {}
    with library(file) as rig:
        parts = surfaces(rig)
        for key in CLIPS:
            clip = "check_" + key
            motion = rig.sample(clip, np.arange(samples) * rig.length(clip) / samples)
            crossed = palm_edges = arm_edges = 0
            for frame in range(samples):
                world = node_matrices(rig, motion, frame)
                body, arms = [], []
                for node, (attrs, indices, mask) in parts.items():
                    p = skin_positions(rig, motion, frame, node, world, attrs, [])
                    if mask is None:
                        body.append(p[indices])
                    else:
                        arms.append((p[indices], mask))
                any_palm = False
                for seg, palm in arms:
                    for tri in body:
                        hit = crossings(seg, tri)
                        arm_edges += len(hit)
                        count = int(palm[hit].sum())
                        palm_edges += count
                        any_palm |= count > 0
                crossed += int(any_palm)
            result[key] = dict(palmFrames=crossed, palmEdges=palm_edges, forearmAndPalmEdges=arm_edges)
    return {k: sum(row[k] for row in result.values()) for k in result[CLIPS[0]]}, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knight", required=True, type=Path)
    parser.add_argument("--samples", type=int, default=97)
    args = parser.parse_args()
    if sha256(args.knight) != KNIGHT or not 9 <= args.samples <= 241:
        parser.error("Use the documented Knight.glb and 9 to 241 samples per clip.")
    with tempfile.TemporaryDirectory(dir=scratch_dir()) as folder:
        root = Path(folder)
        flags = [v for k in CLIPS for v in ("--clip", k, "--arm-clearance", k)]
        flags.extend(v for k in STRIDES for v in ("--plant", k))
        plan = cli("asset", "retarget-plan", MODEL, args.knight, "--prefix", "check_", "--soles", "mesh", *flags)
        spec = plan["profile"]
        report = {"source": sha256(MODEL), "target": KNIGHT, "frames": len(CLIPS) * args.samples}
        for action in ("after", "before"):
            if action == "before":
                del spec["armClearance"]
            file = root / (action + ".glb")
            profile = root / (action + ".json")
            write_json(profile, spec)
            cli("asset", "retarget", MODEL, args.knight, "--profile", profile, "--out", file)
            totals, clips = measure(file, args.samples)
            report[action] = {**totals, "clips": clips}
        print(json.dumps(report, ensure_ascii=False))
        a, b = report["before"], report["after"]
        if not (
            a["palmFrames"] > 0
            and b["palmFrames"] <= 0.1 * a["palmFrames"]
            and b["forearmAndPalmEdges"] < 0.8 * a["forearmAndPalmEdges"]
        ):
            raise SystemExit("Inspect the baked hand and sleeve contacts.")


if __name__ == "__main__":
    main()
