"""Bake a queryable locomotion database from an in-place GLB and an editable JSON recipe."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, read_object
from toolchain.workspace.workspace import guard, guard_project


def register(actions):
    parser = actions.add_parser(
        "motion-index", allow_abbrev=False, help="Index FK poses and planar trajectories for motion matching"
    )
    parser.add_argument("source", type=Path, help="Self-contained GLB, or a project directory with --actor")
    recipe = parser.add_mutually_exclusive_group(required=True)
    recipe.add_argument("--profile", type=Path, help="JSON with left, right, hips and clips for a GLB")
    recipe.add_argument("--actor", help="Project-relative locomotion prefab, e.g. assets/actor.prefab.json")
    parser.add_argument(
        "--loop",
        action="append",
        default=[],
        help="Measure another in-place stride with --actor. Repeat for additional directions",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--save-profile", type=Path, help="Save an editable --actor recipe as a new JSON file")
    output.add_argument(
        "--out", type=Path, help="New JSON database under the project's assets/ directory. Omit to inspect"
    )
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def require(ok, path, message):
    if not ok:
        raise Problem("motion_index", message, path=path)


def fields(data, path, names):
    require(isinstance(data, dict), path, "Expected an object.")
    for key in data:
        require(key in names, path + "/" + key, f"Unknown motion-index field {key!r}.")


def valid_name(value):
    return isinstance(value, str) and value.strip() and "\0" not in value and len(value.encode("utf8")) <= 256


def number(value, low, high):
    return type(value) in (float, int) and low <= value <= high and math.isfinite(value)


def markers(clip, path):
    events = clip["events"]
    require(isinstance(events, list) and len(events) <= 128, path, "Use up to 128 animation markers.")
    for i, event in enumerate(events):
        at = f"{path}/{i}"
        fields(event, at, {"name", "tag", "phase", "reversePhase", "minSpeed"})
        require(valid_name(event.get("name")), at + "/name", "Choose a marker name.")
        if "tag" in event:
            require(valid_name(event["tag"]), at + "/tag", "Choose a marker tag.")
        phase = event.get("phase")
        require(
            number(phase, 0, 1) and ("next" in clip or phase < 1),
            at + "/phase",
            "Choose a phase in 0..1. Use phase zero at the seam of a loop.",
        )
        if "reversePhase" in event:
            reverse = event["reversePhase"]
            require(
                clip.get("bidirectional") and number(reverse, 0, 1) and reverse < 1,
                at + "/reversePhase",
                "Choose a phase in [0,1) on a bidirectional loop.",
            )
        require(number(event.get("minSpeed", 0), 0, 1000), at + "/minSpeed", "Use a minimum speed in 0..1000.")


def profile(data):
    fields(data, "", {"left", "right", "hips", "clips", "sampleRate", "horizons", "weights", "settings", "feet"})
    names = []
    for key in ("left", "right", "hips"):
        value = data.get(key)
        require(valid_name(value) and value not in names, "/" + key, "Choose three distinct pose nodes.")
        names.append(value)
    fps = data.get("sampleRate", 30)
    require(type(fps) is int and 10 <= fps <= 120, "/sampleRate", "Expected 10..120 samples per second.")
    horizons = data.get("horizons", [0.2, 0.4, 0.6])
    require(
        isinstance(horizons, list)
        and len(horizons) == 3
        and all(number(t, 0.04, 2) for t in horizons)
        and horizons[0] < horizons[1] < horizons[2],
        "/horizons",
        "Choose three increasing future times within 0.04..2 seconds.",
    )
    weights = {"pose": 0.55, "poseVelocity": 0.20, "velocity": 1.5, "turn": 0.25, "path": 3.0, "facing": 0.5}
    fields(data.get("weights", {}), "/weights", weights)
    weights.update(data.get("weights", {}))
    for name, value in weights.items():
        require(number(value, 0, 100), "/weights/" + name, "Expected a motion weight in 0..100.")
    require(any(weights.values()), "/weights", "Enable at least one motion channel.")
    settings = {"interval": 0.083333, "fade": 0.12, "bias": 0.18, "minRate": 0.6, "maxRate": 1.5, "minEventWeight": 0.5}
    fields(data.get("settings", {}), "/settings", settings)
    settings.update(data.get("settings", {}))
    for key, low, high in (
        ("interval", 0, 1),
        ("fade", 0, 1),
        ("bias", 0, 100),
        ("minRate", 0.05, 1),
        ("maxRate", 1, 4),
        ("minEventWeight", 0, 1),
    ):
        require(number(settings[key], low, high), "/settings/" + key, f"Expected {key} in {low}..{high}.")
    clips = data.get("clips")
    require(isinstance(clips, list) and 1 <= len(clips) <= 256, "/clips", "Choose 1..256 clips.")
    tracks = {}
    for i, clip in enumerate(clips):
        path = f"/clips/{i}"
        fields(clip, path, {"clip", "next", "velocity", "stance", "bidirectional", "events"})
        name = clip.get("clip")
        require(valid_name(name) and name not in tracks, path + "/clip", "Choose a unique clip name.")
        if "velocity" in clip:
            velocity = clip["velocity"]
            require(
                isinstance(velocity, list) and len(velocity) == 2 and all(number(x, -1000, 1000) for x in velocity),
                path + "/velocity",
                "Expected an in-place velocity [x,z] in units per second.",
            )
        tracks[name] = clip
    for i, clip in enumerate(clips):
        reverse = clip.get("bidirectional", False)
        require(
            isinstance(reverse, bool) and (not reverse or ("next" not in clip and any(clip.get("velocity", ())))),
            f"/clips/{i}/bidirectional",
            "Use true only on a moving velocity loop with no next clip.",
        )
        if "events" in clip:
            markers(clip, f"/clips/{i}/events")
        if "stance" in clip:
            stance = clip["stance"]
            require(
                "next" not in clip
                and any(clip.get("velocity", ()))
                and valid_name(stance)
                and stance in tracks
                and "next" not in tracks[stance]
                and tracks[stance].get("velocity") == [0, 0],
                f"/clips/{i}/stance",
                "Only moving velocity loops can shorten their stride. Choose an indexed stationary [0,0] loop.",
            )
        if "next" in clip:
            target = clip["next"]
            require(
                valid_name(target) and target in tracks and "next" not in tracks[target],
                f"/clips/{i}/next",
                "Finish this one-shot with an indexed loop.",
            )
    result = dict(
        nodes=names,
        sampleRate=fps,
        horizons=horizons,
        weights=weights,
        settings=settings,
        clips=[dict(clip) for clip in clips],
    )
    if "feet" in data:
        feet = data["feet"]
        fields(feet, "/feet", {"left", "right", "maxShift", "lead", "settle"})
        claimed = set(names)
        for side in ("left", "right"):
            path = "/feet/" + side
            leg = feet.get(side)
            if isinstance(leg, dict):
                fields(leg, path, {"hip", "knee", "ankle"})
                for field in ("hip", "knee", "ankle"):
                    value = leg.get(field)
                    require(
                        valid_name(value) and value not in claimed, path + "/" + field, "Choose a distinct leg joint."
                    )
                    claimed.add(value)
            else:
                require(valid_name(leg) and leg not in claimed, path, "Choose an ankle or a hip, knee, ankle mapping.")
                claimed.add(leg)
        bound = {"maxShift": 0.24, "lead": 0.12, **feet}
        require(number(bound["maxShift"], 0, 2), "/feet/maxShift", "Expected 0..2 model units.")
        require(number(bound["lead"], 0, 0.3), "/feet/lead", "Expected 0..0.3 seconds.")
        require(isinstance(bound.get("settle", False), bool), "/feet/settle", "Expected a boolean.")
        result["feet"] = bound
    return result


def dispatch(args):
    actor = None
    if args.actor is not None:
        from .motion_actor import Actor

        actor = Actor(args.source, args.actor)
        source, config = actor.source, None
    else:
        require(not args.loop and not args.save_profile, "--actor", "Use --loop and --save-profile with --actor.")
        source, config = guard(args.source), guard(args.profile)
    destination = args.out or args.save_profile
    output = guard_project(destination) if destination else None
    if not source.is_file() or source.suffix.lower() != ".glb":
        raise Problem("bad_model", "Choose a self-contained GLB with in-place clips.", file=str(source))
    if output and (output.suffix.lower() != ".json" or output.exists() or output.is_symlink()):
        raise Problem("motion_output", "Choose a new JSON file for the index or recipe.", file=str(output))
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .motion_features import bake
        from .retarget_io import library
    except ImportError as exc:
        raise Problem("missing_tools", "Motion indexing requires the NumPy art tools.") from exc
    digest = sha256(source)
    with library(source) as rig:
        recipe = actor.recipe(rig, args.loop) if actor else read_object(config)
        document, detail = bake(rig, profile(recipe))
    if actor:
        actor.check()
    if sha256(guard(source)) != digest:
        raise Problem("changed", "The model changed during indexing. Run the command again.")
    document.update(version=1, modelSha256=digest)
    result = dict(
        source=str(source),
        sourceSha256=digest,
        profile=str(config) if config else None,
        nodes=document["nodes"],
        sampleRate=document["sampleRate"],
        horizons=document["horizons"],
        clips=detail,
        samples=sum(row["samples"] for row in detail),
    )
    if "feet" in document:
        result["feet"] = document["feet"]
    if actor:
        result.update(actor=actor.report, recipe=recipe)
    if output:
        if args.save_profile:
            encoded = json.dumps(recipe, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
            result["profile"] = str(output)
        else:
            encoded = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        guard_project(output).parent.mkdir(parents=True, exist_ok=True)
        try:
            with guard_project(output).open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
        except FileExistsError as exc:
            raise Problem("motion_output", "The motion index destination already exists.", file=str(output)) from exc
        result.update(file=str(output), sha256=sha256(output), bytes=output.stat().st_size)
    return result
