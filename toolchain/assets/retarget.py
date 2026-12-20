"""Offline glTF motion transfer. Keep the player independent of the authoring rig."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import tempfile

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, read_object, scratch_dir
from toolchain.workspace.workspace import guard

from . import preflight
from .blender import _check_destination, _publish


def register(actions):
    parser = actions.add_parser("retarget", allow_abbrev=False, help="Bake selected skeletal clips onto another GLB")
    parser.add_argument("source", type=Path, help="Source rig or animation-only GLB")
    parser.add_argument("target", type=Path, help="Target character GLB")
    parser.add_argument("--profile", type=Path, required=True, help="Bone mapping, chains and clip selection")
    parser.add_argument("--out", type=Path, required=True, help="A separate .glb output")
    parser.add_argument("--replace", metavar="SHA256", help="Only replace a derived GLB matching this previous digest")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def valid(ok, path, message):
    if not ok:
        raise Problem("invalid_retarget", message, path=path)


def fields(value, path, allowed):
    valid(isinstance(value, dict), path, "Expected an object")
    for key in value:
        valid(key in allowed, path + "/" + key, f"Unknown retarget field {key!r}")


def name(value):
    return isinstance(value, str) and value.strip() and "\0" not in value


def scalar(value):
    return type(value) in (int, float) and abs(value) <= 3.402823466e38


def vector(value, path, size=3):
    valid(isinstance(value, list) and len(value) == size and all(map(scalar, value)), path,
          f"Expected {size} finite coordinates")


def chains(items, path, grips=False):
    valid(isinstance(items, list), path, "Expected an array of chains")
    used = set()
    for i, cfg in enumerate(items):
        loc = f"{path}/{i}"
        optional = {"point", "offset", "pole"} if grips else {"sourceSole", "targetSole", "pole"}
        fields(
            cfg,
            loc,
            {"chain"}
            | optional
            | (
                {"anchor", "rotation", "engage", "release", "socket", "follow", "followScale"}
                if grips
                else {"probes", "floor", "shoe"}
            ),
        )
        chain = cfg.get("chain")
        valid(isinstance(chain, list) and len(chain) == 3 and all(map(name, chain)) and len(set(chain)) == 3,
              loc + "/chain", "Expected three distinct source joints in parent-to-child order")
        valid(not used.intersection(chain), loc, "Two chains cannot control the same bone")
        used.update(chain)
        for key in sorted(optional.intersection(cfg)):
            vector(cfg[key], loc + "/" + key)
        if "pole" in cfg:
            valid(any(cfg["pole"]), loc + "/pole", "Bend direction cannot be zero")
        if grips:
            valid(name(cfg.get("anchor")), loc + "/anchor", "Expected a target socket or prop bone")
            for key in ("follow", "socket"):
                if key in cfg:
                    valid(name(cfg[key]), loc + "/" + key, "Expected a named joint or socket")
            if "followScale" in cfg:
                valid(
                    "follow" in cfg and scalar(cfg["followScale"]) and cfg["followScale"] > 0,
                    loc + "/followScale",
                    "Set follow and a positive trajectory scale",
                )
            if "rotation" in cfg:
                vector(cfg["rotation"], loc + "/rotation", 4)
                valid(abs(math.hypot(*cfg["rotation"]) - 1) < .002, loc + "/rotation",
                      "Expected a unit quaternion in XYZW order")
            for key in ("engage", "release"):
                if key in cfg:
                    vector(cfg[key], loc + "/" + key, 2)
                    start, end = cfg[key]
                    valid(0 <= start < end <= 1, loc + "/" + key, "Expected increasing normalized phases")
            valid(cfg.get("engage", [0, 0])[1] <= cfg.get("release", [1, 1])[0], loc,
                  "Finish reaching the grip before letting go")
        else:
            valid(scalar(cfg.get("floor", 0)), loc + "/floor", "Expected a ground height")
            probes = cfg.get("probes", [])
            valid(isinstance(probes, list), loc + "/probes", "Expected an array of target sole points")
            for point in probes:
                vector(point, loc + "/probes")
            if "shoe" in cfg:
                shoe, where = cfg["shoe"], loc + "/shoe"
                fields(shoe, where, {"toe", "maxBend", "points"})
                valid(name(shoe.get("toe")), where + "/toe", "Choose a target toe")
                limit = shoe.get("maxBend", 55)
                valid(scalar(limit) and 0 <= limit <= 90, where + "/maxBend", "Expected a toe limit in degrees (0..90)")
                points = shoe.get("points")
                valid(
                    isinstance(points, list) and 2 <= len(points) <= 64, where + "/points", "Choose 2..64 tread points"
                )
                for j, point in enumerate(points):
                    key = f"{where}/points/{j}"
                    vector(point, key, 4)
                    valid(0 <= point[3] <= 1, key + "/3", "Expected a toe weight in 0..1")


def arm_clearance(spec, clips):
    path = "/armClearance"
    fields(spec, path, {"clips", "body", "arms", "padding", "maxSwing", "maxExtension"})
    keys = spec.get("clips")
    valid(
        isinstance(keys, list) and keys and all(name(k) and k in clips for k in keys) and len(keys) == len(set(keys)),
        path + "/clips",
        "Select distinct source clips for arm clearance",
    )
    for key in ("maxSwing", "maxExtension"):
        value = spec.get(key, 42)
        valid(scalar(value) and 0 <= value <= 90, path + "/" + key, "Choose a limit in degrees from 0 to 90")
    pad = spec.get("padding", 0)
    valid(scalar(pad) and pad >= 0, path + "/padding", "Choose a non-negative distance in metres")

    def spheres(items, loc):
        valid(isinstance(items, list) and 1 <= len(items) <= 12, loc, "Expected 1 to 12 fitted spheres")
        for index, sphere in enumerate(items):
            prefix = f"{loc}/{index}"
            fields(sphere, prefix, {"node", "offset", "radius"})
            valid(name(sphere.get("node")), prefix + "/node", "Choose a target joint")
            vector(sphere.get("offset"), prefix + "/offset")
            r = sphere.get("radius")
            valid(scalar(r) and r > 0, prefix + "/radius", "Choose a positive radius in metres")

    spheres(spec.get("body"), path + "/body")
    arms = spec.get("arms")
    valid(isinstance(arms, list) and 1 <= len(arms) <= 2, path + "/arms", "Choose one or both arms")
    for index, arm in enumerate(arms):
        loc = f"{path}/arms/{index}"
        fields(arm, loc, {"chain", "probes"})
        chain = arm.get("chain")
        valid(
            isinstance(chain, list) and len(chain) == 3 and all(map(name, chain)) and len(set(chain)) == 3,
            loc + "/chain",
            "Choose the source shoulder, elbow and hand",
        )
        spheres(arm.get("probes"), loc + "/probes")


def profile(file):
    cfg = read_object(file)
    fields(
        cfg,
        "",
        {
            "root",
            "pelvis",
            "map",
            "legs",
            "legClips",
            "armClearance",
            "clips",
            "fps",
            "yaw",
            "scale",
            "maxDrop",
            "maxError",
            "sourcePose",
            "targetPose",
        },
    )
    valid(name(cfg.get("root")), "/root", "Choose the source pelvis or motion root")
    if "pelvis" in cfg:
        valid(
            name(cfg["pelvis"]) and cfg["pelvis"] != cfg["root"],
            "/pelvis",
            "Choose a separate pelvis under the motion root, or omit pelvis when it is already the root",
        )
    mapping = cfg.get("map", {})
    valid(isinstance(mapping, dict) and all(name(k) and (v is None or name(v)) for k, v in mapping.items()),
          "/map", "Map source names to target names, or null to skip a joint")
    fps = cfg.get("fps", 60)
    valid(type(fps) is int and 1 <= fps <= 240, "/fps", "Expected an integer rate in 1..240")
    valid(scalar(cfg.get("yaw", 0)), "/yaw", "Expected a yaw angle in degrees")
    for key in ("scale", "maxDrop", "maxError"):
        value = cfg.get(key, 1)
        valid(scalar(value) and (value > 0 if key == "scale" else value >= 0), "/" + key,
              "Expected a positive scale or non-negative distance")
    for key in ("sourcePose", "targetPose"):
        if key in cfg:
            pose = cfg[key]
            fields(pose, "/" + key, {"clip", "time"})
            time = pose.get("time", 0)
            valid(name(pose.get("clip")) and scalar(time) and time >= 0, "/" + key,
                  "Choose a reference clip and non-negative time in seconds")
    chains(cfg.get("legs", []), "/legs")
    feet = {item["chain"][-1] for item in cfg.get("legs", [])}
    clips = cfg.get("clips")
    valid(isinstance(clips, dict) and clips, "/clips", "Select at least one source clip")
    if "armClearance" in cfg:
        arm_clearance(cfg["armClearance"], clips)
    active = cfg.get("legClips")
    if "legClips" in cfg:
        valid(
            feet
            and isinstance(active, list)
            and active
            and all(name(k) and k in clips for k in active)
            and len(active) == len(set(active)),
            "/legClips",
            "Select distinct source clips for the configured legs",
        )
    for key, clip in clips.items():
        path = "/clips/" + key
        fields(clip, path, {"as", "base", "loop", "travel", "contacts", "contactCycle", "grips"})
        valid(name(key) and name(clip.get("as", key)) and name(clip.get("base", key)),
              path, "Expected non-empty clip names")
        loop = clip.get("loop", False)
        valid(type(loop) is bool, path + "/loop", "Expected a boolean")
        if "travel" in clip:
            vector(clip["travel"], path + "/travel", 2)
        chains(clip.get("grips", []), path + "/grips", True)
        contacts = clip.get("contacts", {})
        valid(isinstance(contacts, dict), path + "/contacts", "Expected contact windows keyed by source ankle")
        valid(not contacts or active is None or key in active, path + "/contacts", "Include this clip in legClips")
        cyclic = clip.get("contactCycle", False)
        valid(
            type(cyclic) is bool and (not cyclic or contacts),
            path + "/contactCycle",
            "Expected a boolean and contact windows when enabled",
        )
        for end, windows in contacts.items():
            where = path + "/contacts/" + end
            # A chain and its contact may address the same ankle by a
            # different name or index. Check identity against the loaded rig.
            valid(feet and name(end), where, "Contact needs a leg ending at this ankle")
            valid(isinstance(windows, list) and windows, where, "Expected an array of [start, end] phase windows")
            for interval in windows:
                vector(interval, where, 2)
                a, b = interval
                valid(
                    0 <= a < 1 and 0 < b <= 1 and a != b and (loop or cyclic or a < b),
                    where,
                    "Expected non-empty normalized phases. Only loops and contact cycles may wrap past the end.",
                )
                valid(
                    not (a == 0 and b == 1 and (cyclic or loop and any(clip.get("travel", [])))),
                    where,
                    "A moving loop needs a swing phase to bring the foot forward.",
                )
    return cfg


def dispatch(args):
    paths = [guard(p) for p in (args.source, args.target, args.profile)]
    source, target, setup = paths
    output = guard(args.out)
    for p in paths:
        if not p.is_file():
            raise Problem("missing_source", "Retarget input is missing.", file=str(p))
    if any(p.suffix.lower() != ".glb" for p in (source, target, output)):
        raise Problem("bad_model", "Retarget expects GLB files for both inputs and the output.")
    if output in paths or (output.exists() and any(output.samefile(p) for p in paths)):
        raise Problem("original", "Write a separate GLB. Source, target and profile are read-only.")
    _check_destination(output, args.replace)
    hashes = [sha256(p) for p in paths]
    cfg = profile(setup)
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .retarget_io import bake
    except ImportError as exc:
        raise Problem("missing_tools", "Retargeting requires the NumPy art tools.") from exc
    with tempfile.TemporaryDirectory(prefix="ifscape-motion-", dir=scratch_dir()) as tmp:
        staged = Path(tmp) / "model.glb"
        motion = bake(source, target, cfg, staged)
        rules = {rule.get("as", key): {"loop": rule.get("loop", False)} for key, rule in cfg["clips"].items()}
        try:
            result = preflight.inspect(staged, {"clips": rules})
        except Problem as exc:
            exc.details.update(file=str(output), profile=str(setup))
            raise
        if [sha256(guard(p)) for p in paths] != hashes:
            raise Problem("changed", "A retarget input changed during generation. Run again.")
        _publish(staged, output, args.replace)
    result["warnings"].extend(motion["warnings"])
    return {**result, "file": str(output), "source": str(source), "target": str(target),
            "sourceSha256": hashes[0], "targetSha256": hashes[1], "profileSha256": hashes[2],
            "transfer": motion}
