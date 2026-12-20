"""Correlate selected rendered moments with input, spatial state and transient game events."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
import json
import math
from pathlib import Path
import re
import secrets
import tempfile
from types import SimpleNamespace

from toolchain.build.identity import digest, fingerprint, identify, verify_build
from toolchain.build.package import sha256
from toolchain.inspection.compare import differences, pixels
from toolchain.inspection.replay import compose, graphics_device, lookup, pointer, sample_replay, validate_replay
from toolchain.projects.project import Problem, read_object, write_json
from toolchain.projects.prefabs import PrefabLibrary, flatten, instance, origins
from toolchain.sessions.runner import execute, png_size
from toolchain.workspace.locations import location, protect_generated
from toolchain.workspace.workspace import policy


SCHEMA = "ifscape.study/1"
MAX_MOMENTS = 16
MAX_PIXELS = 40_000_000


@dataclass
class Plan:
    folder: Path
    replay: dict
    ticks: list[int]
    notes: dict[int, str]
    route: dict
    fields: list[str]
    entities: list[str]
    reference: tuple[Path, dict] | None


def _require(ok, message, code="bad_study", **details):
    if not ok:
        raise Problem(code, message, **details)


def _tick(token):
    if not re.fullmatch(r"[0-9]{1,10}", token) or int(token) > 2**31 - 1:
        raise Problem("bad_tick", "Specify replay ticks in 0..2147483647.")
    return int(token)


def _moments(args):
    ticks, notes = set(), {}
    for group in args.at or []:
        for span in group.split(","):
            parts = span.split(":")
            if len(parts) == 1:
                ticks.add(_tick(span))
            else:
                _require(len(parts) == 3, "Use start:end:stride for a range.", "bad_tick")
                start, end, stride = map(_tick, parts)
                _require(stride > 0 and end >= start, "Use ascending ticks and a positive stride.", "bad_tick")
                values = range(start, end + 1, stride)
                _require(len(values) <= MAX_MOMENTS, "Choose at most 16 moments.", "bad_tick")
                ticks.update(values)
    for label in args.mark or []:
        key, _, value = label.partition("=")
        at = _tick(key)
        value = value.strip()
        _require(
            value and len(value) <= 120 and value.isprintable() and at not in notes,
            "Use one short --mark TICK=NOTE per tick.",
        )
        notes[at] = value
        ticks.add(at)
    return ticks, notes


def _duration(steps):
    ticks, paused = 0, False
    for step in steps:
        op = step["op"]
        if op == "benchmark":
            raise Problem("bad_tick", "Use a replay without benchmarks.")
        if op == "pause":
            paused = step["value"]
        elif op == "tap":
            ticks += 2
        elif op == "step" or (op == "advance" and not paused):
            ticks += step["frames"]
    return ticks


def _reference(folder, project):
    """Never follow a reference's paths, issue its replay commands or fetch remote content."""
    guard = policy().guard_project
    path = guard(folder)
    index = guard(path / "index.json")
    _require(
        index == path / "index.json" and index.is_file() and index.stat().st_size <= 8 * 1024**2,
        "Expected a study folder.",
        "bad_reference",
    )
    data = read_object(index)
    rows = data.get("moments")
    _require(
        data.get("schema") == SCHEMA
        and data.get("project") == project.id
        and data.get("platform") in ("web", "windows")
        and isinstance(data.get("engine"), str)
        and len(data["engine"]) <= 128
        and isinstance(data.get("build"), str)
        and len(data["build"]) <= 128
        and isinstance(data.get("route"), dict)
        and isinstance(data.get("fields"), list)
        and isinstance(rows, list)
        and 1 <= len(rows) <= MAX_MOMENTS,
        "Choose a study for the same project.",
        "bad_reference",
    )
    previous = -1
    for row in rows:
        _require(
            isinstance(row, dict)
            and type(row.get("tick")) is int
            and previous < row["tick"] <= 2**31 - 1
            and isinstance(row.get("selected"), dict)
            and isinstance(row.get("sha256"), str)
            and isinstance(row.get("note", ""), str)
            and len(row.get("note", "")) <= 120,
            "Invalid reference timeline.",
            "bad_reference",
        )
        previous = row["tick"]
    target = data["route"].get("event")
    if target is not None:
        _require(
            isinstance(target, dict)
            and isinstance(target.get("type"), str)
            and 0 < len(target["type"]) <= 120
            and type(target.get("tick")) is int
            and any(r["tick"] == target["tick"] for r in rows)
            and type(target.get("occurrence")) is int
            and target["occurrence"] >= 1,
            "Invalid reference event.",
            "bad_reference",
        )
    return path, data


def _selection(values, fallback, limit, check, message):
    items = values or fallback
    _require(
        isinstance(items, list)
        and len(items) <= limit
        and all(isinstance(v, str) and check(v) for v in items)
        and len(set(items)) == len(items),
        message,
    )
    return list(items)


def _budget(project, ticks, end, surfaces=False):
    _require(
        len(ticks) <= MAX_MOMENTS and max(ticks, default=0) <= end,
        f"Choose up to 16 moments within ticks 0..{end}. Use --frames to extend the replay.",
        "bad_tick",
    )
    width, height = (project.game.get(k) for k in ("width", "height"))
    _require(all(type(x) is int and 1 <= x <= 16384 for x in (width, height)), "Invalid game resolution.")
    capacity = MAX_PIXELS // (width * height)
    if surfaces:
        _require(width * height <= 9 * 1024 * 1024, "Use a surface view of up to 9 megapixels.", "study_limit")
        capacity = min(capacity, 16_000_000 // (width * height))
        _require(len(ticks) <= capacity, "Choose fewer moments (16 megapixels with surfaces).", "study_limit")
    _require(
        max(1, len(ticks)) <= capacity,
        "Choose fewer moments for this resolution (40 megapixels per study).",
        "study_limit",
    )
    return capacity


def plan(args, project):
    ticks, notes = _moments(args)
    pixels = getattr(args, "pixel", None) or []
    layers = getattr(args, "surfaces", False)
    surfaces = bool(layers or pixels)
    if surfaces:
        _require(
            args.platform == "windows" and args.renderer in (None, "auto", "d3d12"),
            "Use --surfaces on Windows with --renderer d3d12.",
            "bad_surfaces",
        )
        args.dev = True
        args.renderer = "d3d12"
        _require(
            len(pixels) <= 16
            and all(0 <= x < project.game["width"] and 0 <= y < project.game["height"] for x, y in pixels),
            "Choose up to 16 pixels inside the image, from (0, 0) at top left.",
            "bad_pixel",
        )
    if args.event is None:
        _require(
            args.occurrence is None and args.around is None, "Use --occurrence and --around with --event.", "usage"
        )
    else:
        _require(0 < len(args.event) <= 120 and args.event.isprintable(), "Choose a short event name.")
    reference = _reference(args.against, project) if args.against else None
    defaults = reference[1] if reference else {}
    source = Path("-") if args.script == "-" else project.script(args.script) if args.script else None
    if source is None and args.frames is None:
        # An idle study runs to its final selected tick. Keep the same duration
        # even when reviewing just a subset of those pictures in the next pass.
        last = defaults["moments"][-1]["tick"] if reference else max(ticks, default=120)
        args.frames = args.until if args.until is not None else last
    original = compose(project, args, source)
    omitted = Counter(s["op"] for s in original["steps"] if s["op"] in {"snapshot", "capture"})
    steps = [s for s in original["steps"] if s["op"] not in omitted]
    duration = _duration(steps)
    end = args.until if args.until is not None else duration
    if args.wav:
        _require(args.platform == "windows", "Use study --wav with the Windows player.", "bad_wave")
        _require(0 < end <= 216000, "Choose a nonempty replay of up to one hour or set --until.", "bad_wave")
    _require(end <= min(duration, 2**31 - 1), "Choose a shorter --until within the replay.", "bad_tick")
    seed = original.get("seed", project.game.get("seed", 1))
    scene = original.get("scene", project.game.get("scene"))
    count = len(args.settings)
    route = {
        "scene": scene,
        "seed": seed,
        "ticks": end,
        "until": args.until,
        "settings": steps[:count],
        "source": source.name if source else None,
        "omitted": dict(omitted),
    }
    # A/B may vary startup settings, content or engine code. Replay inputs, their order,
    # the initial scene and seed must still be identical.
    identity = [seed, scene, args.until, [s for s in steps[count:] if s["op"] != "assert"]]
    if original.get("arrival"):
        identity.append(original["arrival"])
    route["input"] = fingerprint(identity)
    if reference:
        _require(
            route["input"] == defaults["route"].get("input"),
            "Replay inputs, starting scene, arrival, seed or --until differ. Use --set for a controlled variant.",
            "input_mismatch",
        )
        previous = {r["tick"]: r.get("note", "") for r in defaults["moments"]}
        if not ticks:
            ticks = set(previous)
        for at in ticks:
            if previous.get(at):
                notes.setdefault(at, previous[at])
    if not ticks and not args.event:
        samples = min(6, _budget(project, ticks, end, layers))
        ticks = {end} if samples == 1 else {round(i * end / (samples - 1)) for i in range(samples)}
    if args.until is not None:
        ticks.add(end)
    ticks = sorted(ticks)
    _budget(project, ticks, end, layers)
    if surfaces:
        route["surfaces"] = {"pixels": pixels, "layers": layers}
    if reference:
        _require(set(ticks) <= previous.keys(), "A selected tick is missing in the reference.", "bad_reference")
    fields = _selection(
        args.select,
        defaults.get("fields", []),
        8,
        lambda x: pointer(x) and len(x.encode("utf-8")) <= 512,
        "Choose up to 8 distinct JSON Pointers, e.g. --select /state/score.",
    )
    entities = _selection(
        args.entity, defaults.get("entities", []), 4, lambda x: 0 < len(x) <= 256, "Choose up to 4 distinct entity IDs."
    )
    # Preserve assertions and replay ordering, replacing the source's diagnostic output
    # commands with paired game-only captures and snapshots on one shared tick clock.
    replay = {"steps": steps, "scene": scene, "seed": seed, "trackAudio": True, "trace": {"paths": ["/events"]}}
    if "windowsRenderer" in original:
        replay["windowsRenderer"] = route["windowsRenderer"] = original["windowsRenderer"]
    if "renderHistory" in original:
        route["renderHistory"] = original["renderHistory"]
    if "arrival" in original:
        replay["arrival"] = original["arrival"]
    validate_replay(project, replay, "study")
    unique = f"{args.platform}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    folder = policy().guard_project(args.out or location("reports") / "study" / project.workspace / unique)
    protect_generated(folder)
    _require(
        not any(folder.is_relative_to(project.path / d) for d in ("assets", "scenes", "src", "tests")),
        "Write studies outside the game's runtime, source and test directories.",
        "bad_output",
    )
    _require(
        not folder.exists(),
        "Choose a new --out folder to keep previous studies intact.",
        "study_exists",
        folder=str(folder),
    )
    return Plan(folder, replay, ticks, notes, route, fields, entities, reference)


def _sample(prepared, *, probe=False):
    """The probe does not draw and only needs initial events plus the fixed-step trace."""
    samples = ["0"] if probe else [",".join(map(str, prepared.ticks))]
    script = dict(prepared.replay, trackAudio=not probe)
    if probe:
        script.pop("windowsRenderer", None)
    # start() can post events before StepTrace starts at tick 1.
    selection = SimpleNamespace(
        capture_at=None if probe else samples, snapshot_at=["0", *samples], until=prepared.route["until"]
    )
    sample_replay(script, selection, len(prepared.route["settings"]), capture_first=True)
    if not probe and "renderHistory" in prepared.route:
        script["renderHistory"] = prepared.route["renderHistory"]
    return script


def _events(result):
    shots = result.get("snapshots", [])
    if shots and shots[0].get("tick") == 0:
        for event in shots[0]["state"]["events"]:
            yield 0, event
    for row in result.get("trace", {}).get("rows", []):
        for event in row["values"]["/events"]:
            yield row["tick"], event


def _locate_event(result, kind, occurrence):
    seen = Counter()
    for tick, event in _events(result):
        name = event["type"]
        seen[name] += 1
        if name == kind and seen[name] == occurrence:
            return tick, seen
    return None, seen


def _find_event(args, result):
    occurrence = args.occurrence or 1
    tick, seen = _locate_event(result, args.event, occurrence)
    if tick is not None:
        return tick
    raise Problem(
        "missing_event",
        "Event occurrence not found. Check the recorded event names and replay length.",
        event=args.event,
        occurrence=occurrence,
        seen=dict(seen.most_common(24)),
        truncated=result.get("trace", {}).get("truncated"),
        errors=result.get("errors", [])[:3],
    )


def _focus(args, project, binary, prepared, out):
    result = execute(
        project, args.platform, binary, _sample(prepared, probe=True), out, timeout=args.timeout, render=False
    )
    tick = _find_event(args, result)
    radius = 12 if args.around is None else args.around
    end = prepared.route["ticks"]
    prepared.ticks = sorted({*prepared.ticks, max(0, tick - radius), tick, min(end, tick + radius)})
    _budget(project, prepared.ticks, end, prepared.route.get("surfaces", {}).get("layers"))
    if prepared.reference:
        _require(
            set(prepared.ticks) <= {r["tick"] for r in prepared.reference[1]["moments"]},
            "The event moved outside the reference samples. Omit --event to compare at the old ticks.",
            "bad_reference",
            tick=tick,
        )
    prepared.notes.setdefault(tick, args.event)
    prepared.route["event"] = {"type": args.event, "tick": tick, "occurrence": args.occurrence or 1}


def _short(value, budget=1024):
    """Retain exact small observations. Do not duplicate large subtrees in the review."""
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) <= budget:
        return value
    return {"omittedBytes": len(encoded), "sha256": digest(encoded)}


def _vector(values):
    return [round(v, 5) for v in values]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(vector):
    size = math.hypot(*vector)
    if size > 1e-8:
        return [x / size for x in vector]
    return None


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _project(position, camera, size):
    """Project the entity pivot into logical pixels. This is not a visibility/occlusion test."""
    width, height = size
    if "center" in camera:
        x, y = ((v - c) * camera["zoom"] + s / 2 for v, c, s in zip(position, camera["center"], size))
        in_depth = True
    else:
        direction = _unit([t - e for t, e in zip(camera["target"], camera["eye"])])
        right = direction and _unit(_cross(direction, camera["up"]))
        if not right:
            return None, False
        delta = [p - e for p, e in zip(position, camera["eye"])]
        z = _dot(delta, direction)
        if z <= 0 and not camera["ortho"]:
            return None, False
        span = camera["height"] if camera["ortho"] else 2 * z * math.tan(math.radians(camera["fov"]) / 2)
        if span <= 1e-8:
            return None, False
        x = width / 2 + _dot(delta, right) * height / span
        y = height / 2 - _dot(delta, _cross(right, direction)) * height / span
        in_depth = camera["near"] <= z <= camera["far"]
    return [round(x, 2), round(y, 2)], in_depth and 0 <= x < width and 0 <= y < height


def _declarations(project, scene, versions, ids, guard, *, cells=True):
    """Resolve declarative source pointers only when the file still matches the rendered build."""
    expected = versions["resources"].get(scene)
    if not expected or not scene.startswith("scenes/"):
        return {}
    path = guard(project.path / scene)
    if not path.is_relative_to(project.path / "scenes") or not path.is_file() or sha256(path) != expected:
        return {}
    sources = {}
    doc = read_object(path)
    resolved = {}
    for index, item in enumerate(doc["entities"]):
        root = item["id"]
        if root not in ids and not any(key.startswith(root + "/") for key in ids):
            continue
        row = {"source": f"{scene}#/entities/{index}"}
        if "prefab" in item:
            name = item["prefab"].replace("~", "~0").replace("/", "~1")
            row["prefab"] = f"{scene}#/prefabs/{name}"
        if root in ids:
            sources[root] = row
        key = item.get("prefab")
        if key not in doc.get("prefabs", {}):
            continue
        if key not in resolved:
            library = PrefabLibrary(project)
            try:
                recipe = library.resolve({key: doc["prefabs"][key]})
                if all(versions["resources"].get(f) == digest(b) for f, b in library.files.items()):
                    resolved[key] = (recipe, library)
                else:
                    resolved[key] = None
            except (Problem, OSError, RecursionError):
                resolved[key] = None
        if resolved[key] is None:
            continue
        recipe, library = resolved[key]
        for suffix, part in flatten(instance(recipe, item)):
            if part["id"] not in ids:
                continue
            at = origins(doc, scene, index, library, suffix)
            if suffix or library.files:
                sources[part["id"]] = {**row, "instance": row["source"], "source": at[-1], "origins": at}
    if cells and doc.get("partition"):
        for slot, cell in enumerate(doc["partition"]["cells"]):
            prefix = cell["id"] + "/"
            local = {key[len(prefix) :] for key in ids if key.startswith(prefix)}
            if not local:
                continue
            parts = _declarations(project, cell["scene"], versions, local, guard, cells=False)
            for name, part in parts.items():
                sources[prefix + name] = {**part, "cellSource": f"{scene}#/partition/cells/{slot}"}
    return sources


def _source_hints(project, sources, index, guard):
    """Suggest same-name locations, never claim to have inferred which code executed."""
    keys = {
        path: path.split("/")[2].replace("~1", "/").replace("~0", "~")
        for path in index["fields"]
        if path.startswith(("/state/", "/config/"))
    }
    for cue in index["timeline"]["events"][:12]:
        name = cue["type"]
        keys["event " + name] = name
    tokens = {k: v for k, v in keys.items() if v and len(v) <= 120}
    if not tokens:
        return {}
    pattern = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, sorted(set(tokens.values())))) + r")(?!\w)")
    assigns = re.compile(r"""\s*['"\]]*\s*[-+*/]?=(?!=)""")
    remaining = 2 * 1024**2
    matches = {v: [] for v in tokens.values()}
    for name, expected in list(sources.items())[:96]:
        path = guard(project.path / name)
        if not any(path.is_relative_to(project.path / root) for root in ("assets", "src")):
            continue
        if path.suffix.lower() not in {".lua", ".cpp", ".hpp", ".h", ".inl"} or not path.is_file():
            continue
        if path.stat().st_size > remaining:
            continue
        data = path.read_bytes()
        remaining -= len(data)
        if digest(data if path.suffix.lower() == ".lua" else data.replace(b"\r\n", b"\n")) != expected:
            continue
        for line_no, line in enumerate(data.decode("utf-8-sig", "replace").splitlines(), 1):
            best = {}
            for hit in pattern.finditer(line):
                field = hit.group()
                assignment = assigns.match(line, hit.end())
                quoted = hit.start() and line[hit.start() - 1] in "'\""
                rank = 0 if assignment else 1 if quoted else 2
                best[field] = min(rank, best.get(field, rank))
            for field, rank in best.items():
                rows = matches[field]
                rows.append((rank, name, line_no))
                rows.sort()
                del rows[2:]
    return {
        key: [f"{path}:{number}" for _, path, number in matches[value]]
        for key, value in tokens.items()
        if matches[value]
    }


def _entity(item, state, mode, size, declaration):
    if "sprite" in item:
        mode = "2d"
    elif "mesh" in item:
        mode = "3d"
    position = item["worldPosition"]
    point, inside = _project(position, state["camera" + mode], size)
    row = {
        "world": _vector(position),
        "screen": point,
        "inside": inside,
        "visible": item["visible"],
        "mode": mode,
        **declaration,
    }
    if "cell" in item:
        row["cell"] = item["cell"]
    if item["parent"]:
        row["parent"] = item["parent"]
    if "mesh" in item:
        mesh = item["mesh"]
        row["model"] = mesh["model"]
        if mesh.get("instances"):
            row["instances"] = mesh["instances"]
        row["distance"] = round(math.dist(position, state["camera3d"]["eye"]), 4)
        if mesh["animation"]:
            row.update(clip=mesh["animation"], time=round(mesh["time"], 4))
        if mesh.get("blendAnimation"):
            row.update(blend=mesh["blendAnimation"], weight=round(mesh["blendWeight"], 4))
        if mesh.get("layers"):
            row["layers"] = mesh["layers"]
        if mesh.get("constraints"):
            row["constraints"] = mesh["constraints"]
        if mesh.get("morphs"):
            row["morphs"] = mesh["morphs"]
        if mesh.get("lodModel"):
            row.update(lodModel=mesh["lodModel"], lodDistance=mesh["lodDistance"])
        if mesh.get("cullDistance"):
            row["cullDistance"] = mesh["cullDistance"]
    if "sprite" in item:
        row.update(texture=item["sprite"]["texture"], spriteFrame=item["sprite"]["frame"])
    return row


def _defaults(prepared, shots):
    if not prepared.entities:
        # Prefer a character if there is one. Do not pick a random static mesh.
        ids = {}
        for shot in shots:
            for name, obj in shot["state"]["entities"].items():
                if name in ("player", "hero") or obj.get("mesh", {}).get("animation"):
                    ids[name] = 0 if name == "player" else 1 if name == "hero" else 2
        if ids:
            prepared.entities = [min(ids, key=ids.get)]
    if not prepared.fields:
        states = [s["state"].get("state") for s in shots]
        for field in ("phase", "score", "mode", "animation", "speed", "health", "level"):
            if any(isinstance(state, dict) and field in state for state in states):
                prepared.fields.append("/state/" + field)
                if len(prepared.fields) == 3:
                    break


def _moment(prepared, shot, image, declarations, size):
    state = shot["state"]
    tick = shot["tick"]
    mode = "3d" if "ocean" in state or any("mesh" in obj for obj in state["entities"].values()) else "2d"
    camera = {k: _vector(v) if isinstance(v, list) else v for k, v in state["camera" + mode].items()}
    selected = {}
    for path in prepared.fields:
        try:
            selected[path] = _short(lookup(state, path))
        except Problem as exc:
            if exc.code != "missing_field":
                raise
    objects = {
        name: _entity(state["entities"][name], state, mode, size, declarations.get(name, {}))
        for name in prepared.entities
        if name in state["entities"]
    }
    perf = state["performance"]
    audio = state.get("audio", {})
    stage = state["resources"]["gpu"].get("stage", {})
    counts = {"draws": perf["drawCalls"], "objects": len(state["entities"]), "particles": state["particles"]}
    if "partition" in state:
        part = state["partition"]
        counts["cells"] = {key: len(part[key]) for key in ("active", "entered", "left")}
        counts["cells"]["total"] = part["total"]
    if "drawnTrianglesWithShadows" in stage:
        counts["triangles"] = stage["drawnTrianglesWithShadows"]
    if mode == "3d":
        for key in (
            "hdr",
            "targetBytes",
            "savedDraws",
            "distanceCulled",
            "reducedDetails",
            "reflectionDraws",
            "localLights",
            "gridLights",
            "lightOverflow",
            "shadowCascades",
            "spotShadows",
            "pointShadowSupported",
            "pointShadowLimit",
            "pointShadowSize",
            "pointShadows",
            "pointShadowOverflow",
            "samples",
            "temporal",
            "horizonOcclusion",
            "reflections",
            "irradiance",
            "placements",
        ):
            if key in stage:
                counts[key] = stage[key]
    return {
        "tick": tick,
        "frame": state["frame"],
        "scene": state["scene"],
        "generation": state["generation"],
        "seed": state["seed"],
        "mode": mode,
        "note": prepared.notes.get(tick, ""),
        "image": f"frames/{image['name']}.png",
        "sha256": image["sha256"],
        "camera": camera,
        "audio": {k: audio[k] for k in ("music", "volume", "loops", "acoustics") if k in audio},
        "selected": selected,
        "entities": objects,
        "counts": counts,
        "held": state["input"]["keys"] + ["MOUSE:" + k for k in state["input"]["buttons"]],
    }


def _timeline(result):
    # Preserve one-tick event pulses between keyframes. Keep loop starts, file
    # changes and stops, coalescing per-tick gain/pitch ramps on the same slot.
    trace = result["trace"]
    events, cues, loops = [], [], {}
    last_room = None
    omitted = Counter()
    for tick, event in _events(result):
        if len(events) >= 256:
            omitted["events"] += 1
            continue
        events.append({"tick": tick, "type": event["type"][:120], "data": _short(event["data"], 256)})
    for cue in result["audioEvents"]:
        kind, slot = cue["kind"], cue.get("slot")
        if kind == "reset":
            loops.clear()
            last_room = None
        elif kind == "reverb":
            zone = cue.get("acousticZone")
            if zone is not None and zone == last_room:
                omitted["ramps"] += 1
                continue
            last_room = zone
        elif kind == "stopLoop":
            loops.pop(slot, None)
        elif kind == "loop":
            if loops.get(slot) == cue["file"]:
                omitted["ramps"] += 1
                continue
            loops[slot] = cue["file"]
        if len(cues) < 256:
            cues.append(cue)
        else:
            omitted["cues"] += 1
    return {
        "events": events,
        "cues": cues,
        "omitted": dict(omitted),
        "eventOverflow": trace["truncated"],
        "audioOverflow": result["audioOverflow"],
    }


def _compare(prepared, index, out, result):
    base, previous = prepared.reference
    guard = policy().guard_project
    before = {row["tick"]: row for row in previous["moments"]}
    fields = [p for p in index["fields"] if p in previous["fields"]]
    (out / "reference").mkdir()
    for row in index["moments"]:
        tick = row["tick"]
        ref = before[tick]
        name = f"t{tick:05d}.png"
        old_image = guard(base / "frames" / name)
        _require(
            old_image == base / "frames" / name and old_image.is_file() and old_image.stat().st_size <= 100_000_000,
            "Missing or oversized reference frame.",
            "bad_reference",
            tick=tick,
        )
        content = old_image.read_bytes()
        _require(
            digest(content) == ref["sha256"] and list(png_size(content)) == index["size"],
            "Reference image changed or dimensions differ.",
            "bad_reference",
            tick=tick,
        )
        copied = out / "reference" / name
        copied.write_bytes(content)
        delta = pixels(copied, out / row["image"], 0)
        baseline = {p: _short(ref["selected"][p]) for p in fields if p in ref["selected"]}
        changed = [
            p
            for p in fields
            if (p in baseline) != (p in row["selected"])
            or (p in baseline and not differences(baseline[p], row["selected"][p], 0, 0)["ok"])
        ]
        aligned = all(row[k] == ref.get(k) for k in ("scene", "seed", "generation", "frame"))
        row["reference"] = {
            "image": f"reference/{name}",
            "aligned": aligned,
            "meanRGB": round(delta["meanRGB"], 5),
            "changedPixels": delta["changedPixels"],
            "bounds": delta["bounds"],
            "maxChannel": delta["maxChannel"],
            "changed": changed,
            "selected": baseline,
        }
    against = {k: previous[k] for k in ("engine", "platform", "build")}
    if previous.get("host") in ("webgl2", "opengl", "d3d12", "windows"):
        against["host"] = previous["host"]
    if isinstance(previous.get("device"), dict):
        against["device"] = {
            k: v
            for k, v in previous["device"].items()
            if k in ("path", "backend", "requested") and isinstance(v, str) and len(v) <= 64
        }
    against["settings"] = _short(previous["route"].get("settings", []))
    against["fields"] = fields
    # Compare the same occurrence even if it moved outside the saved pictures,
    # or out of the bounded list of events included in the review.
    target = previous["route"].get("event")
    if target:
        tick, _ = _locate_event(result, target["type"], target["occurrence"])
        against["event"] = {
            "type": target["type"],
            "occurrence": target["occurrence"],
            "before": target["tick"],
            "current": tick,
            "incomplete": tick is None and result["trace"]["truncated"],
        }
    index["against"] = against


def _index(args, project, result, prepared, versions, sources):
    shots, images = result.get("snapshots", []), result.get("captures", [])
    if prepared.ticks[0] != 0 and shots and shots[0].get("tick") == 0:
        shots = shots[1:]
    expected = [(t, f"t{t:05d}") for t in prepared.ticks]
    for rows in (shots, images):
        _require(
            [(v.get("tick"), v.get("name")) for v in rows] == expected,
            "Could not collect every requested moment.",
            "study_incomplete",
            errors=result.get("errors", [])[:4],
        )
    _require(
        "trace" in result and "audioEvents" in result and "audioOverflow" in result,
        "Rebuild the project with a host supporting replay traces.",
        "invalid_report",
    )
    _defaults(prepared, shots)
    size = [project.game["width"], project.game["height"]]
    declarations, moments = {}, []
    guard = policy().guard_project
    for shot, image in zip(shots, images):
        _require(
            shot["frame"] == image["frame"] and [image["width"], image["height"]] == size,
            "Capture/state sequence mismatch.",
            "invalid_report",
        )
        scene = shot["state"]["scene"]
        if scene not in declarations:
            declarations[scene] = _declarations(project, scene, versions, prepared.entities, guard)
        moments.append(_moment(prepared, shot, image, declarations[scene], size))
        if "surfaces" in image:
            moments[-1]["surfaces"] = image["surfaces"]
    missing = {
        key: [v for v in values if not any(v in m[key] for m in moments)]
        for key, values in (("entities", prepared.entities), ("selected", prepared.fields))
    }
    errors = result.get("errors", [])[:8]
    for key, names in missing.items():
        if names:
            kind = "entities" if key == "entities" else "fields"
            errors.append(f"No matching {kind} at sampled ticks: " + ", ".join(names))
    runtime = result.get("final", {})
    failed = (row for row in result.get("assertions", []) if not row["ok"])
    if result["trace"]["ticks"] != prepared.route["ticks"]:
        errors.append(f"Replay ended after {result['trace']['ticks']} of {prepared.route['ticks']} ticks.")
    index = {
        "schema": SCHEMA,
        "project": project.id,
        "copy": project.copy_id,
        "title": project.game.get("title", project.id),
        "engine": result["version"],
        "platform": args.platform,
        "dev": args.dev,
        "host": result["host"],
        "device": graphics_device(shots[0]["state"]) or graphics_device(runtime),
        "size": size,
        "build": fingerprint(versions),
        "route": dict(prepared.route, settings=_short(prepared.route["settings"], 4096)),
        "fields": prepared.fields,
        "entities": prepared.entities,
        "moments": moments,
        "neverFound": missing,
        "warnings": runtime.get("warnings", [])[:8],
        "ok": result["ok"] and not errors,
        "errors": errors,
        "assertions": len(result.get("assertions", [])),
        "failedAssertions": [_short(row) for row in islice(failed, 8)],
        "sourceFiles": list(sources)[:16],
        "renderer": shots[0]["state"]["resources"]["gpu"].get("renderer"),
        "timeline": _timeline(result),
    }
    index["sameNames"] = _source_hints(project, sources, index, guard)
    if "audioMix" in result:
        index["audioMix"] = {k: result["audioMix"][k] for k in ("peakTicks", "channelPeaks", "clippedSamples")}
    return index


def measure(args, project, binary, prepared):
    from toolchain.inspection import study_view

    if args.no_build:
        verify_build(project, binary.parent, args.platform, identify(project))
    receipt = binary.parent / ".ifscape-identity.json"
    record = read_object(receipt)
    versions = record.get("versions")
    # A precompiled host has no game translation units. A leftover Ninja
    # ledger may belong to a previous C++ revision of the same project.
    ledger = None
    if "luaPlayer" in record:
        if isinstance(record["luaPlayer"], dict) and record["luaPlayer"].get("program"):
            ledger = {}
    else:
        try:
            ledger = read_object(binary.parent / ".ifscape-inputs.json").get("sources")
        except (OSError, Problem):
            pass
    _require(
        isinstance(versions, dict)
        and all(isinstance(versions.get(key), dict) for key in ("scripts", "resources"))
        and isinstance(ledger, dict),
        "Invalid source ledger. Rebuild the project without --no-build before studying.",
        "stale_build",
    )
    sources = {
        **versions["scripts"],
        **{k[8:]: v for k, v in ledger.items() if k.startswith("project/src/")},
    }
    folder = prepared.folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".study-") as tmp:
        out = Path(tmp) / "result"
        if args.event:
            _focus(args, project, binary, prepared, out)
        replay = _sample(prepared)
        run = dict(replay)
        if args.platform == "windows":
            run["mixAudio"] = True
        extra = {}
        if "surfaces" in prepared.route:
            from toolchain.inspection.surfaces import recorder

            request = prepared.route["surfaces"]
            extra["surface_sink"] = recorder(out, request, prepared.entities)
            if not request["layers"]:
                extra["surface_pixels"] = request["pixels"]
        result = execute(
            project,
            args.platform,
            binary,
            run,
            out / "frames",
            timeout=args.timeout,
            render=True,
            wav=out / "mix.wav" if args.wav else None,
            **extra,
        )
        _require(read_object(receipt) == record, "Build changed while studying. Retry.", "stale_build")
        index = _index(args, project, result, prepared, versions, sources)
        if args.wav and (out / "mix.wav").is_file():
            index["audioMix"]["wave"] = "mix.wav"
            index["audioMix"]["frames"] = result["audioMix"]["mixedFrames"]
            index["audioMix"]["sampleRate"] = result["audioMix"]["sampleRate"]
        if args.event:
            actual = _find_event(args, result)
            expected = prepared.route["event"]["tick"]
            _require(
                expected == actual,
                "Event tick changed between probe and rendering.",
                "event_drift",
                expected=expected,
                actual=actual,
            )
        if prepared.reference:
            _compare(prepared, index, out, result)
        write_json(out / "replay.json", replay)
        study_view.render(index, out)
        _require(not folder.exists(), "A concurrent study used this directory.", "study_exists")
        out.rename(folder)
    response = {
        "ok": index["ok"],
        "host": index["host"],
        "device": index["device"],
        "report": str(folder / "index.json"),
        "page": str(folder / "index.html"),
        "sheet": str(folder / "sheet.png"),
        "replay": str(folder / "replay.json"),
        "ticks": prepared.ticks,
        "fields": prepared.fields,
        "entities": prepared.entities,
        "assertions": index["assertions"],
        "events": len(index["timeline"]["events"]),
        "cues": len(index["timeline"]["cues"]),
        "errors": index["errors"],
    }
    if "wave" in index.get("audioMix", {}):
        response["wave"] = str(folder / "mix.wav")
    if prepared.route.get("surfaces", {}).get("layers"):
        response["surfaces"] = [str(folder / row["surfaces"]["page"]) for row in index["moments"]]
    if prepared.route.get("surfaces", {}).get("pixels"):
        response["pixels"] = [
            dict(
                tick=row["tick"],
                samples=[
                    dict(
                        pixel=v["pixel"],
                        entity=v.get("surface", {}).get("entity"),
                        hit=v["hit"],
                        material=v.get("surface", {}).get("material"),
                        position=v.get("position"),
                        beforeFog=v.get("beforeFog"),
                        finalRGB=v["finalRGB"],
                    )
                    for v in row["surfaces"]["samples"]
                ],
            )
            for row in index["moments"]
        ]
    if prepared.reference:
        response["meanRGB"] = [m["reference"]["meanRGB"] for m in index["moments"]]
        if "event" in index["against"]:
            response["referenceEvent"] = index["against"]["event"]
    if args.event:
        response["event"] = prepared.route["event"]
    if not index["ok"]:
        response["error"] = {
            "code": "study_failed",
            "message": "Check the study report for missing observations or failed assertions.",
            "neverFound": index["neverFound"],
        }
    return response
