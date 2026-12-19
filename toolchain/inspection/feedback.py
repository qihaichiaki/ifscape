"""Inspect local feedback and replay its bounded input in an explicitly selected project."""
from __future__ import annotations

import argparse
import base64
import binascii
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import struct
import tempfile
import time

from toolchain.inspection import intervals
from toolchain.inspection.compare import differences
from toolchain.build.identity import identify, verify_build
from toolchain.projects.project import Problem, Project, build, check_id, parse_object, scratch_dir
from toolchain.inspection.replay import lookup, pad_error, pointer, validate_replay
from toolchain.sessions.runner import execute, png_size

SCHEMA = "ifscape.feedback/1"
SUFFIX = ".iffeedback.json"
PLATFORMS = ("windows", "web")
STATUSES = ("open", "proposed", "accepted", "changes")
OMIT = intervals.OMIT
MAX_BYTES, MAX_STEPS, MAX_TICKS = 48 * 1024**2, 250_000, 216_000
MAX_PROPOSAL_BYTES = 48 * 1024**2
PNG = "data:image/png;base64,"
ID = re.compile(r"fb-[0-9a-f]{24}")
SHA = re.compile(r"[0-9a-f]{64}")
OPS = {
    "key": {"key", "down"}, "mouse": {"x", "y"}, "pad": set(), "clear": set(), "advance": {"frames"},
    "set": {"path", "value"}, "reset": set(), "reload": set(), "reloadData": set(), "scene": {"path"},
}


def register(command):
    root = command("feedback", "Inspect, reproduce and propose changes to local feedback")
    root.add_argument("--store", type=Path, help="local feedback directory")
    actions = root.add_subparsers(dest="action", required=True)
    for action, description in (
        ("list", "List the most recent record for each feedback ID"),
        ("show", "Read one feedback ID or file, optionally exporting its evidence"),
        ("import", "Copy a feedback download into the local store without rewriting it"),
        ("replay", "Check versions, replay recorded input and compare the marked state"),
        ("propose", "Replay input on a new build and save a proposal for human review"),
        ("compare", "Verify both versions, then compare motion and sound across an input interval"),
    ):
        p = actions.add_parser(action, help=description, allow_abbrev=False)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        p.add_argument("--store", type=Path, default=argparse.SUPPRESS, help="local feedback directory")
        if action == "list":
            p.add_argument("--project", metavar="ID")
            p.add_argument("--status", choices=STATUSES)
        elif action == "import":
            p.add_argument("file", type=Path)
        else:
            p.add_argument("ref", metavar="REF", help="fb-... ID in the store or a local file")
        if action == "show":
            p.add_argument("--select", action="append", metavar="POINTER", help="JSON Pointer, repeatable")
            p.add_argument("--out", type=Path, metavar="DIR", help="export PNGs and recorded input")
        if action in ("replay", "propose", "compare"):
            p.add_argument("--project", required=True, help="trusted local project ID or directory")
            p.add_argument("--platform", "-p", choices=PLATFORMS, default="windows")
            p.add_argument("--build-dir")
            p.add_argument("--no-build", action="store_true", help="require a verified existing player")
            p.add_argument("--jobs", "-j", type=int)
            p.add_argument("--timeout", type=int, default=120)
        if action == "replay":
            p.add_argument("--revision", action="store_true", help="verify the proposed version instead")
            p.add_argument("--tick", type=int, help="inspect one cumulative tick after verifying the recording")
            p.add_argument("--select", action="append", metavar="POINTER", help="fields of --tick, repeatable")
        if action == "compare":
            p.add_argument("--proposal", required=True, help="trusted matching proposal directory")
            p.add_argument("--proposal-build-dir", help="test host for the proposal copy")
            p.add_argument("--start", type=int, help="first cumulative tick, default recorded in point")
            p.add_argument("--end", type=int, help="last cumulative tick, up to 600 steps past the start")
            p.add_argument("--at", action="append", type=int, metavar="TICK", help="extra instant, repeatable")
            p.add_argument("--select", action="append", metavar="POINTER", help="include values at changes and --at")
            p.add_argument("--event", metavar="POINTER", help="measure an upward threshold crossing")
            p.add_argument("--above", type=float, help="threshold for --event")
        if action == "propose":
            p.add_argument("--note", required=True, help="what changed and what to try")
            p.add_argument("--out", type=Path, metavar="FILE", help="new proposal file, default in store")


def _store(path):
    if path is None:
        from toolchain.workspace.locations import location
        path = location("feedback")
    path = path.expanduser().resolve()
    if path.exists() and not path.is_dir():
        raise Problem("feedback_store", "Choose a directory for --store.", store=str(path))
    return path


def _check(condition, message, code="invalid_feedback", **details):
    if not condition:
        raise Problem(code, message, **details)


def _object(value, keys, name):
    _check(isinstance(value, dict) and keys <= value.keys(), f"Missing or invalid {name} fields.")


def _uint(n):
    return type(n) is int and n >= 0


def _numbers(values, length):
    return (isinstance(values, list) and len(values) == length and
            all(type(n) in (int, float) and -1e9 < n < 1e9 for n in values))


def _relative(path):
    return (isinstance(path, str) and not any(ch in path for ch in ("\\", "\0", ":"))
            and all(part not in ("", ".", "..") for part in path.split("/")))


def _scene(path):
    return _relative(path) and path.startswith("scenes/") and path.endswith(".json")


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _stamp(versions):
    return hashlib.sha256(_encode(versions)).hexdigest()


def _identity_digest(part, parent):
    # JSON round trips through JavaScript may shorten 1.0 to 1 (but never conflate true with 1).
    def normalize(value):
        if isinstance(value, dict):
            return {k: normalize(v) for k, v in value.items()}
        if isinstance(value, list):
            return [normalize(v) for v in value]
        if type(value) is float and value.is_integer():
            return int(value)
        return value

    return _stamp([parent, normalize(part)])


def _instant(value):
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError, TypeError):
        raise Problem("invalid_feedback", "Expected an ISO UTC timestamp.") from None
    _check(when.tzinfo and when.utcoffset().total_seconds() == 0, "Timestamp must include UTC.")
    return when


def _versions(data):
    keys = {"engine", "engineSha256", "codeSha256", "scripts", "resources"}
    _object(data, keys, "versions")
    _check(isinstance(data["engine"], str) and data["engine"], "Missing engine version.")
    for name in ("scripts", "resources"):
        _check(isinstance(data[name], dict) and all(_relative(key) for key in data[name]),
               f"Invalid versions.{name} inventory.")
    hashes = (data["engineSha256"], data["codeSha256"], *data["scripts"].values(), *data["resources"].values())
    _check(all(isinstance(h, str) and SHA.fullmatch(h) for h in hashes), "Invalid version digest.")


def _image(value, viewport=None):
    _check(isinstance(value, str) and value.startswith(PNG), "Expected an embedded PNG.", "invalid_png")
    try:
        data = base64.b64decode(value[len(PNG):], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise Problem("invalid_png", "Invalid PNG base64.") from exc
    size = png_size(data)
    _check(max(size) <= 4096, "Unexpected PNG dimensions.", "invalid_png")
    _check(viewport is None or list(size) == viewport, "PNG dimensions differ from the marked viewport.",
           "invalid_png", expected=viewport, found=list(size))
    return data


def _fit(viewport, design):
    # Match Viewport::fit, including the float ratio and positive half rounding.
    def f32(n):
        return struct.unpack("f", struct.pack("f", n))[0]
    w, h = viewport
    x, y = design
    ratio = f32(min(w / x, h / y))
    cw, ch = (max(1, int(f32(ratio * n) + .5)) for n in design)
    return [(w-cw)//2, (h-ch)//2, cw, ch]


def _validate(data):
    _object(data, {"schema", "project", "anchor", "requiresHistory",
                   "recent", "selection", "marks"}, "feedback")
    _check(data["schema"] == SCHEMA, "Unsupported feedback format.", expected=SCHEMA)
    check_id(data["project"])
    _check("decision" not in data or "revision" in data, "A decision must refer to a proposal.")
    _check("status" not in data, "Feedback status must come from a proposal or a player decision.")
    a = data["anchor"]
    _object(a, {"scene", "frame", "ticks", "seed", "generation", "design", "viewport", "fit",
                "camera2d", "camera3d"}, "anchor")
    _check(_scene(a["scene"]) and all(_uint(a[k]) for k in ("frame", "ticks", "seed", "generation")),
           "Invalid marked scene or coordinates in time.")
    for key in ("design", "viewport"):
        pair = a[key]
        _check(_numbers(pair, 2) and all(_uint(v) and 1 <= v <= 16384 for v in pair), f"Invalid {key}.")
    fit = a["fit"]
    _check(_numbers(fit, 4) and all(_uint(v) for v in fit) and fit == _fit(a["viewport"], a["design"]),
           "Invalid viewport fit.")
    _check(type(data["requiresHistory"]) is bool and isinstance(data.get("history", []), list) and
           isinstance(data["recent"], list) and len(data["recent"]) <= 48 and
           isinstance(data["marks"], list) and len(data["marks"]) <= 64, "Invalid history or marks.")
    for mark in data["marks"]:
        _object(mark, {"kind", "from", "to"}, "annotation")
        _check(mark["kind"] in ("rect", "arrow") and _numbers(mark["from"], 2) and _numbers(mark["to"], 2)
               and all(0 <= mark[pt][i] <= a["design"][i] for pt in ("from", "to") for i in range(2)),
               "Invalid annotation.")
    selection = data["selection"]
    if selection is not None:
        _object(selection, {"id", "entity", "state", "resources", "bounds"}, "selection")
        _check(isinstance(selection["id"], str) and selection["id"] and _numbers(selection["bounds"], 4)
               and min(selection["bounds"][2:]) > 0
               and all(0 <= value <= a["design"][i%2] for i,value in enumerate(selection["bounds"]))
               and isinstance(selection["resources"], list) and all(_relative(s) for s in selection["resources"]),
               "Invalid selection.")
    for key, prefix in (("", "fb"), ("revision", "rv"), ("decision", "dc")):
        if key and key not in data:
            continue
        item = data[key] if key else data
        _object(item, {"createdUtc", "id", "note"}, key or "feedback")
        _check(isinstance(item["id"], str) and re.fullmatch(prefix + r"-[0-9a-f]{24}", item["id"])
               and isinstance(item["note"], str), "Invalid feedback identifier or note.")
        _instant(item["createdUtc"])
        if key == "decision":
            _check(item.get("status") in ("accepted", "changes"), "Invalid decision status.")
            continue
        if key:
            _check(item.get("status") == "proposed" and _uint(item.get("generation"))
                   and item["generation"] >= 1, "Invalid revision status or generation.")
        _object(item, {"platform", "versions", "snapshot", "screenshot"}, key or "feedback")
        _check(item["platform"] in PLATFORMS, "Invalid player platform.")
        _versions(item["versions"])
        snap = item["snapshot"]
        _object(snap, {"frame", "seed", "scene", "entities", "state", "camera2d", "camera3d"}, "snapshot")
        _check(isinstance(snap["entities"], dict) and isinstance(snap["state"], dict) and _scene(snap["scene"])
               and _uint(snap["frame"]) and _uint(snap["seed"]), "Invalid snapshot.")
        _image(item["screenshot"], a["viewport"] if not key else None)
    intervals.validate(data)


def _recording(data):
    """Extract an input-only replay. Neither file paths for outputs nor test operations cross this boundary."""
    rec = data.get("recording")
    code = "incomplete_recording"
    _check(isinstance(rec, dict) and _scene(rec.get("scene")) and _uint(rec.get("seed"))
           and rec["seed"] < 2**32 and _uint(rec.get("recordedTicks")) and isinstance(rec.get("steps"), list)
           and rec.get("recordedWith") == data["versions"]["engine"],
           "The recording needs its original scene, seed, engine and full input trace.", code)
    steps = rec["steps"]
    _check(len(steps) <= MAX_STEPS, "Too many recorded events.", "recording_limit", maximum=MAX_STEPS)
    ticks = 0
    for index, step in enumerate(steps):
        op = step.get("op") if isinstance(step, dict) else None
        _check(isinstance(op, str) and op in OPS, "Unsupported recording operation.", "unsafe_recording", index=index)
        keys = step.keys() - {"op"}
        valid = keys == OPS[op]
        if op == "mouse":
            valid = _numbers([step.get("x"), step.get("y")], 2) and (
                keys == OPS[op] or
                (keys == {"x", "y", "button", "down"} and type(step["down"]) is bool and
                 step["button"] in ("LEFT", "RIGHT", "MIDDLE")) or
                (keys == {"x", "y", "wheel"} and _numbers([step["wheel"]], 1)))
        elif op == "pad":
            valid = pad_error(step) is None
        elif op == "key" and valid:
            valid = isinstance(step["key"], str) and 0 < len(step["key"]) <= 64 and type(step["down"]) is bool
        elif op == "advance" and valid:
            valid = _uint(step["frames"]) and step["frames"] > 0
            if valid:
                ticks += step["frames"]
                _check(ticks <= MAX_TICKS, "Recording exceeds the replay tick limit.", "recording_limit",
                       maximum=MAX_TICKS)
        elif op == "scene" and valid:
            valid = _scene(step["path"])
        elif op == "set" and valid:
            path = step["path"]
            valid = (pointer(path) and path.startswith(("/state/", "/config/")) and len(path) <= 1024
                     and all(not part.isdecimal() or int(part) <= 65535 for part in path.split("/")))
        _check(valid, "Unexpected recorded event fields.", "unsafe_recording", index=index, op=op)
    _check(ticks == rec["recordedTicks"] == data["anchor"]["ticks"],
           "Cumulative ticks do not agree with the recorded advances.", code,
           advances=ticks, recorded=rec["recordedTicks"], marked=data["anchor"]["ticks"])
    recent = data["recent"]
    _check(not recent or differences(recent, steps[-len(recent):], 0, 1)["ok"],
           "The recorded tail does not match the recent inputs.", code)
    replay = {k: rec[k] for k in ("scene", "seed", "steps", "recordedWith", "recordedTicks")}
    if "arrival" in rec:
        _check(isinstance(rec["arrival"], dict), "Invalid scene arrival.", code)
        replay["arrival"] = rec["arrival"]
    return replay


def _origin(data):
    """Validate the original anchor even when the user wants to evaluate a proposed revision."""
    a, history = data["anchor"], data.get("history", [])
    _check(not data["requiresHistory"], "Playback needs older content used earlier in the session.",
           "missing_history")
    _check(len(history) == a["generation"] and history, "Incomplete session history.", "missing_history")
    last, stamps = 0, set()
    for generation, entry in enumerate(history, start=1):
        _check(isinstance(entry, dict) and _uint(entry.get("generation")) and entry["generation"] == generation
               and _uint(entry.get("ticks")) and last <= entry["ticks"] <= a["ticks"]
               and (generation > 1 or entry["ticks"] == 0) and isinstance(entry.get("stamp"), str)
               and SHA.fullmatch(entry["stamp"]), "Incomplete or unordered session history.", "missing_history",
               generation=generation)
        last = entry["ticks"]
        stamps.add(entry["stamp"])
    _check(stamps == {_stamp(data["versions"])}, "Content history does not resolve to the recorded version.",
           "missing_history")
    _check(last + a["frame"] == a["ticks"], "Scene frame does not locate the marked tick.",
           "anchor_mismatch", lastTransition=last, frame=a["frame"], ticks=a["ticks"])
    transitions = Counter(item["ticks"] for item in history[1:])
    tick = 0
    for step in data["recording"]["steps"]:
        if step["op"] == "advance":
            tick += step["frames"]
        elif step["op"] in ("reset", "reload", "reloadData", "scene"):
            _check(transitions[tick] > 0, "A recorded scene transition is absent from the history.",
                   "missing_history", ticks=tick)
            transitions[tick] -= 1
    intervals.validate(data, exact=True)
    snap = data["snapshot"]
    for key in ("scene", "seed", "frame", "camera2d", "camera3d"):
        _check(differences(a[key], snap[key], 0, 1)["ok"], "The marker disagrees with the saved snapshot.",
               "anchor_mismatch", field=key)
    selection = data["selection"]
    if selection:
        sid = selection["id"]
        entities = snap["state"].get("entities")
        state = entities.get(sid) if isinstance(entities, dict) else None
        if selection.get("kind") == "region":
            region = intervals.screen_region(snap, sid, a["design"])
            matches = (selection["entity"] is None and selection["resources"] == []
                       and all(selection.get(k) == region[k] for k in ("bounds","layer","order")))
        else:
            matches = sid in snap["entities"] and differences(snap["entities"][sid], selection["entity"], 0, 1)["ok"]
        _check(matches and differences(state, selection["state"], 0, 1)["ok"],
               "The selected object differs from the marked scene.", "anchor_mismatch", field="selection")


def _read(path):
    try:
        _check(path.is_file(), f"Feedback file not found: {path}", "feedback_not_found", file=str(path))
        size = path.stat().st_size
        _check(size <= MAX_BYTES, "Feedback file exceeds the size limit.", "feedback_limit", maximum=MAX_BYTES)
        with path.open("rb") as source:
            raw = source.read(size + 1)
        _check(len(raw) == size, "The feedback file changed during the read.", "feedback_changed")
        data = parse_object(raw, str(path))
        _validate(data)
        return data, raw
    except Problem as exc:
        exc.details.setdefault("file", str(path))
        raise


def _base(data):
    return {k: v for k, v in data.items() if k not in ("revision", "decision")}


def _filename(data):
    names = [data["id"]] + [data[k]["id"] for k in ("revision", "decision") if k in data]
    return ".".join(names) + SUFFIX


def _event(data):
    return data.get("decision") or data.get("revision") or data


def _new_file(path, raw):
    _check(len(raw) <= MAX_BYTES, "Feedback output would exceed the size limit.", "feedback_limit")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from toolchain.workspace.locations import install_bytes
        install_bytes(path, raw)
    except FileExistsError as exc:
        raise Problem("exists", "Choose an unused output path.", file=str(path)) from exc


@dataclass
class Record:
    data: dict
    path: Path
    timeline: list

    def summary(self):
        data = self.data
        event = _event(data)
        return {"id": data["id"], "project": data["project"], "platform": data["platform"],
                "createdUtc": data["createdUtc"], "updatedUtc": event["createdUtc"],
                "status": event.get("status", "open"), "file": str(self.path),
                "scene": data["anchor"]["scene"], "frame": data["anchor"]["frame"],
                "ticks": data["anchor"]["ticks"], "selectionId": (data["selection"] or {}).get("id"),
                "note": data["note"][:160], "requiresHistory": data["requiresHistory"],
                "revisionId": data.get("revision", {}).get("id"),
                "decisionId": data.get("decision", {}).get("id"),
                **({"interval": {k: data["interval"][k] for k in ("start", "end", "focus")}}
                   if data.get("interval") else {})}


def _group(paths, extra=None):
    """Fold immutable, self-contained files. Never join two divergent versions of one ID."""
    timeline, seen, local = {}, {}, {}
    latest = None

    def rank(event):
        identifier = event["id"]
        return _instant(event["createdUtc"]), local[identifier], identifier

    def add(data, path):
        nonlocal latest
        stamp = path.stat().st_mtime_ns if path.exists() else time.time_ns()
        parts = [_base(data)] + [data[k] for k in ("revision", "decision") if k in data]
        for i, part in enumerate(parts):
            identifier = part["id"]
            if identifier not in local or i == len(parts)-1:
                local[identifier] = stamp
            fingerprint = _identity_digest(part, parts[i-1]["id"] if i else None)
            if identifier in seen:
                _check(seen[identifier] == fingerprint, "Conflicting immutable feedback records.",
                       "feedback_conflict", id=identifier, file=str(path))
                continue
            seen[identifier] = fingerprint
            item = {"id": identifier, "createdUtc": part["createdUtc"],
                    "status": part.get("status", "open"), "note": part["note"]}
            if i:
                item["parent"] = parts[i-1]["id"]
            timeline[identifier] = item
        # A decision supersedes its own proposal even if that file was imported later.
        # For parallel branches with the same UTC second, use the local write time.
        previous = _event(latest.data) if latest else None
        current = _event(data)
        if (not previous or previous["id"] in [p["id"] for p in parts[:-1]]
                or (current["id"] != data["id"] and timeline[previous["id"]].get("parent") != current["id"]
                    and rank(current) > rank(previous))):
            latest = Record(data, path, [])

    for path in paths:
        packet, _ = _read(path)
        _check(_filename(packet) == path.name, "Stored filename and embedded IDs disagree.",
               "feedback_conflict", file=str(path))
        add(packet, path)
    if extra:
        add(*extra)
    _check(latest is not None, "No matching feedback in the local store.", "feedback_not_found")
    emitted = set()

    def append_event(item):
        if item["id"] not in emitted:
            if "parent" in item:
                append_event(timeline[item["parent"]])
            latest.timeline.append(item)
            emitted.add(item["id"])

    for item in sorted(timeline.values(), key=rank):
        append_event(item)
    return latest


def _members(store, identifier):
    return sorted(store.glob(identifier + "*" + SUFFIX)) if store.is_dir() else []


def _resolve(ref, store):
    if ID.fullmatch(ref):
        return _group(_members(store, ref))
    path = Path(ref).expanduser().resolve()
    return _group([], (_read(path)[0], path))


def _list(args, store):
    if args.project:
        check_id(args.project)
    items, invalid = [], []
    groups = {}
    if store.is_dir():
        for path in sorted(store.glob("*" + SUFFIX)):
            identifier = path.name.partition(".")[0]
            if ID.fullmatch(identifier):
                groups.setdefault(identifier, []).append(path)
    for identifier, paths in groups.items():
        try:
            item = _group(paths).summary()
        except (Problem, OSError, ValueError, RecursionError) as exc:
            invalid.append({"id": identifier, "code": getattr(exc, "code", "io_or_data"), "message": str(exc)})
            continue
        if (not args.project or item["project"] == args.project) and (not args.status or item["status"] == args.status):
            items.append(item)
    items.sort(key=lambda i: (_instant(i["updatedUtc"]), i["id"]), reverse=True)
    return {"store": str(store), "count": len(items), "items": items, "invalid": invalid}


def _import(path, store):
    data, raw = _read(path.expanduser().resolve())
    _recording(data)
    target = store / _filename(data)
    latest = _group(_members(store, data["id"]), (data, target))
    exists = target.exists()
    if exists:
        _check(target.read_bytes() == raw, "The same ID already has different bytes.", "feedback_conflict",
               file=str(target))
    else:
        _new_file(target, raw)
    return {**latest.summary(), "imported": not exists, "importedFile": str(target),
            "sha256": hashlib.sha256(raw).hexdigest()}


def _show(args, record):
    data = record.data
    meta = record.summary()
    if args.select:
        fields = {**data, "status": meta["status"], "timeline": record.timeline}
        if any(pointer.startswith("/inputEvents") for pointer in args.select):
            fields["inputEvents"] = list(intervals.indexed(_recording(data)["steps"]))
        result = {"id": data["id"], "status": meta["status"], "file": str(record.path),
                  "selected": {p: lookup(fields, p) for p in args.select}}
    else:
        result = {**meta, "note": data["note"], "anchor": data["anchor"], "marks": data["marks"],
                  "selection": data["selection"], "recent": data["recent"], "timeline": record.timeline,
                  "engine": data["versions"]["engine"], "scriptCount": len(data["versions"]["scripts"]),
                  "resourceCount": len(data["versions"]["resources"]), "hasOriginalImage": True,
                  "hasRevisionImage": "revision" in data}
        if "interval" in data:
            result.update(interval=intervals.brief(data["interval"]))
    if args.out:
        out = args.out.expanduser().resolve()
        files = {"before.png": _image(data["screenshot"])}
        if "interval" in data:
            files["interval.json"] = _encode(intervals.brief(data["interval"])) + b"\n"
            for i, view in enumerate(data["interval"]["views"]):
                files[f"view-{i:02d}.png"] = _image(view["screenshot"])
        if "revision" in data:
            files["after.png"] = _image(data["revision"]["screenshot"])
        try:
            files["recording.json"] = _encode(_recording(data)) + b"\n"
        except Problem as exc:
            result["recordingUnavailable"] = {"code": exc.code, "message": str(exc)}
        if out.exists() and not out.is_dir():
            raise Problem("bad_output", "Use a directory for feedback show --out.", file=str(out))
        for name in files:
            target = out / name
            _check(not target.exists() and not target.is_symlink(), "Choose an unused export directory.",
                   "exists", file=str(target))
        for name, raw in files.items():
            _new_file(out / name, raw)
        result["exported"] = {name: str(out / name) for name in files}
    return result


def _match(expected, actual):
    if expected == actual:
        return
    missing = sorted(p for key in ("scripts", "resources") for p in expected[key].keys() - actual[key].keys())
    report = differences(expected, actual, 0, 10)
    if missing:
        raise Problem("missing_content", "Restore the recorded project files before replay.",
                      missing=missing[:20], missingCount=len(missing), comparison=report)
    raise Problem("version_mismatch", "Use the matching engine, code, scripts and resources.",
                  comparison=report)


def _player(args, data, expected, script):
    project = Project.load(args.project)
    _check(project.id == data["project"], "Choose the project that owns this feedback.", "project_mismatch",
           expected=data["project"], found=project.id)
    versions = identify(project)
    if expected is not None:
        _match(expected["versions"], versions)
        if expected is data:
            _check(data["anchor"]["design"] == [project.game["width"], project.game["height"]],
                   "Marked design differs from the matching project.", "anchor_mismatch")
    for path in [script["scene"], *(step["path"] for step in script["steps"] if step["op"] == "scene")]:
        _check((project.path / path).is_file(), "A recorded scene is missing.", "missing_content", missing=[path])
    validate_replay(project, script, "feedback")
    directory = project.build_dir(args.platform, args.build_dir)
    binary = build(project, args.platform, directory, clean=False, no_build=args.no_build, quiet=True, jobs=args.jobs)
    verify_build(project, directory, args.platform, versions)
    return project, directory, binary, versions


def _run(args, data, script, expected, audit=None):
    project, directory, binary, versions = _player(args, data, expected, script)
    proposal = args.action == "propose"
    times = intervals.times(data.get("interval"))
    if audit is not None:
        times.extend(audit.ticks)
        script = {**script, "trackAudio": True}
    tick = getattr(args, "tick", None)
    if tick is not None:
        _check(0 <= tick <= script["recordedTicks"], "Requested tick outside the recording.", "interval_bounds")
        times.append(tick)
    if times:
        script = {**script, "steps": intervals.sample_steps(script["steps"], times)}
    if expected is data:
        script = {**script, "trackSessions": True}
    if proposal:
        # This single capture is created here, never supplied or named by a feedback document.
        script = {**script, "steps": [*script["steps"], {"op": "capture", "name": "proposal", "gameOnly": True}]}
    with tempfile.TemporaryDirectory(prefix="ifscape-feedback-", dir=scratch_dir()) as tmp:
        report = execute(project, args.platform, binary, script, Path(tmp), timeout=args.timeout, render=True)
        _check(report.get("ok") is True and isinstance(report.get("final"), dict),
               "The player failed to reach the mark.", "replay_failed", errors=report.get("errors", [])[:8])
        final = report["final"]
        _check(final.get("version") == versions["engine"], "Unexpected player version.", "stale_build",
               expected=versions["engine"], found=final.get("version"))
        _check(final.get("running") is True, "The player stopped before the input endpoint could be verified.",
               "anchor_mismatch")
        if expected is data:
            timeline = differences([s["ticks"] for s in data["history"]], report.get("sessionTicks"), 0, 4)
            _check(timeline["ok"], "The replay changed scene at different cumulative ticks.",
                   "anchor_mismatch", comparison=timeline)
        screenshot = None
        if proposal:
            raw = (Path(tmp) / "proposal.png").read_bytes()
            _check(list(png_size(raw)) == [project.game["width"], project.game["height"]],
                   "Proposal capture does not use the design size.", "invalid_png")
            screenshot = PNG + base64.b64encode(raw).decode("ascii")
    # The source and the executable may be edited while a long replay is in progress.
    _match(versions, identify(project))
    verify_build(project, directory, args.platform, versions)
    points = intervals.samples(report)
    if audit is not None:
        audit.receive(points, report)
    return intervals.normalized(final), final.get("generation"), versions, screenshot, points


def _replay(args, record, store, audit=None):
    if not 1 <= args.timeout <= 86400 or (args.jobs is not None and (args.jobs < 1 or args.no_build)):
        raise Problem("usage", "Use --timeout 1..86400 and positive --jobs only when building.")
    data = record.data
    script = _recording(data)
    _origin(data)
    proposal = args.action == "propose"
    if proposal:
        _check(args.note.strip(), "Describe the proposed change in --note.", "usage")
        if args.out:
            _check(not args.out.exists(), "Choose an unused output file.", "exists", file=str(args.out))
            _check(args.out.name.endswith(SUFFIX), f"Use a file ending with {SUFFIX}.", "usage")
        expected = None
    elif args.revision:
        _check("revision" in data, "This record has no proposal.", "missing_revision")
        expected = data["revision"]
    else:
        expected = data
    if getattr(args, "select", None) and getattr(args, "tick", None) is None:
        raise Problem("usage", "Use --tick N when selecting fields from an instant.")
    snapshot, generation, versions, screenshot, points = _run(args, data, script, expected, audit)
    info = {"id": data["id"], "platform": args.platform, "project": data["project"],
            "scene": snapshot["scene"], "frame": snapshot["frame"], "ticks": script["recordedTicks"],
            "seed": snapshot["seed"], "generation": generation}
    if getattr(args, "tick", None) is not None:
        sample = next(row for row in points if row["tick"] == args.tick)
        info["sample"] = {k: v for k, v in sample.items() if k != "snapshot"}
        if args.select:
            info["sample"]["selected"] = {p: lookup(sample["snapshot"], p) for p in args.select}
        else:
            info["sample"]["snapshot"] = sample["snapshot"]
    if "interval" in data:
        iv = data["interval"]
        info["interval"] = {k: iv[k] for k in ("start", "end", "focus", "boundary")}
        times = intervals.times(iv)
        points = [p for p in points if p["tick"] in times]
        if not proposal:
            samples = iv["checkpoints"] if expected is data else expected.get("checkpoints", [])
            info["interval"]["checks"] = intervals.compare_samples(samples, points)
    if proposal:
        revision = {"id": "rv-" + secrets.token_hex(12), "platform": args.platform, "status": "proposed",
                    "createdUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "note": args.note, "versions": versions, "generation": generation,
                    "snapshot": snapshot, "screenshot": screenshot}
        if "interval" in data:
            revision["checkpoints"] = points
        packet = {**_base(data), "revision": revision}
        _validate(packet)
        path = args.out.expanduser().absolute() if args.out else store / _filename(packet)
        if path.parent.resolve() == store:
            _check(path.name == _filename(packet), "Omit --out for canonical storage in --store.", "usage")
            _group(_members(store, data["id"]), (packet, path))
        comparison = differences(data["snapshot"], snapshot, 0, 10)
        raw = _encode(packet) + b"\n"
        _check(len(raw) <= MAX_PROPOSAL_BYTES, "Proposal exceeds the player limit of 48 MiB.",
               "feedback_limit", size=len(raw), maximum=MAX_PROPOSAL_BYTES)
        _new_file(path, raw)
        return {**info, "status": "proposed", "revisionId": revision["id"], "file": str(path),
                "originalVerified": False, "versionChanged": data["versions"] != versions,
                "changes": comparison}
    mark = expected["snapshot"]
    fields = {k: mark[k] for k in ("scene", "frame", "seed")}
    if not args.revision:
        fields["generation"] = data["anchor"]["generation"]
    elif "generation" in expected:
        fields["generation"] = expected["generation"]
    found = {k: info[k] for k in fields}
    _check(fields == found, "Playback landed at a different scene, frame, seed or generation.",
           "anchor_mismatch", expected=fields, found=found)
    comparison = differences(mark, snapshot, 0, 12)
    _check(comparison["ok"], "The player reached the mark but its state differs.", "state_drift",
           comparison=comparison)
    return {**info, "reproduced": True, "originalVerified": not args.revision,
            "verifiedId": expected["id"], "comparison": comparison, "file": str(record.path)}


def dispatch(args):
    store = _store(args.store)
    if args.action == "list":
        return _list(args, store)
    if args.action == "import":
        return _import(args.file, store)
    record = _resolve(args.ref, store)
    if args.action == "show":
        return _show(args, record)
    try:
        if args.action == "compare":
            from toolchain.inspection.motion import compare
            return compare(args, record, store)
        return _replay(args, record, store)
    except (Problem, OSError, ValueError, RecursionError) as exc:
        evidence = {"reproduced": False, "feedbackId": record.data["id"], "feedbackFile": str(record.path),
                    "originalImageAvailable": True, "export": "feedback show REF --out DIR"}
        if isinstance(exc, Problem):
            exc.details.update(evidence)
            raise
        code = "missing_content" if isinstance(exc, FileNotFoundError) else "io_or_data"
        raise Problem(code, str(exc), **evidence) from exc
