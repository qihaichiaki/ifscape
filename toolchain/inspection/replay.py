"""Replay composition and the small subset of JSON Pointer used by inspect."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import sys

from toolchain.projects.project import WINDOWS_RENDERERS, Problem, Project, RESERVED, parse_object, read_object

CAPTURE = re.compile(r"[A-Za-z0-9_-]+")
OPS = {
    "key",
    "tap",
    "mouse",
    "pad",
    "clear",
    "advance",
    "step",
    "pause",
    "reset",
    "reload",
    "reloadData",
    "scene",
    "set",
    "assert",
    "snapshot",
    "capture",
    "benchmark",
    "navBake3D",
}
COMPARATORS = {"eq", "eqPath", "ne", "gt", "gte", "lt", "lte", "near", "exists"}


def capture_name(value) -> bool:
    return isinstance(value, str) and CAPTURE.fullmatch(value) is not None and not RESERVED.fullmatch(value)


def pointer(value) -> bool:
    return isinstance(value, str) and value.startswith("/") and re.search(r"~(?![01])", value) is None


def lookup(state, path: str):
    if not pointer(path):
        raise Problem("bad_pointer", f"Expected a JSON Pointer such as /state/score: {path!r}")
    value = state
    for token in path[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif (isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", token)
              and len(token) <= 10 and int(token) < len(value)):
            value = value[int(token)]
        else:
            raise Problem("missing_field", f"No value at {path}", path=path)
    return value


def _count(number, minimum=0, maximum=2**31-1) -> bool:
    return type(number) is int and minimum <= number <= maximum


PAD_BUTTONS = frozenset("A B X Y LB RB LT RT BACK START LS RS UP DOWN LEFT RIGHT GUIDE".split())


def pad_error(step):
    """One normalized, complete state. Feedback and CLI scripts share this boundary."""
    if not _count(step.get("player", 1), 1, 4):
        return "pad player must be an integer in 1..4"
    if type(step.get("connected", True)) is not bool:
        return "pad connected must be a boolean"
    fields = step.keys() - {"op", "player", "connected"}
    if not step.get("connected", True) and fields:
        return "disconnected pad cannot have controls"
    if fields - {"left", "right", "lt", "rt", "buttons"}:
        return "unknown pad field"
    buttons = step.get("buttons", [])
    if (not isinstance(buttons, list) or len(buttons) > len(PAD_BUTTONS)
            or not all(isinstance(name, str) and name in PAD_BUTTONS for name in buttons)
            or len(set(buttons)) != len(buttons)):
        return "pad buttons must be distinct standard names, e.g. A, START, UP"
    for field in ("left", "right"):
        stick = step.get(field, [0, 0])
        if not (isinstance(stick, list) and len(stick) == 2 and
                all(type(n) in (int, float) and -1 <= n <= 1 for n in stick)):
            return f"pad {field} requires [x,y] in [-1,1]"
    for field in ("lt", "rt"):
        value = step.get(field, 0)
        if type(value) not in (int, float) or not 0 <= value <= 1:
            return f"pad {field} requires a value in [0,1]"
        if field in step and field.upper() in buttons:
            return f"specify pad {field} only once"
    return None


def register_trace(parser):
    group = parser.add_argument_group("fixed-step diagnostics")
    group.add_argument("--trace", action="append", metavar="POINTER", help="watch selected fields after each tick")
    group.add_argument("--trace-start", type=int, help="first tick within this request (default 1)")
    group.add_argument("--trace-end", type=int, help="last tick, inclusive")
    group.add_argument("--trace-every", type=int, help="sample every N ticks, starting at --trace-start")
    group.add_argument("--trace-all", action="store_true", help="include identical samples")
    group.add_argument("--trace-limit", type=int, help="row limit (default 2048, maximum 8192)")
    group.add_argument("--pose", metavar="ENTITY", help="trace final glTF poses, transitions and locomotion contacts")
    group.add_argument("--cloth-fit", metavar="ENTITY", help="measure garment intersections with its posed parent mesh")
    group.add_argument(
        "--joint", action="append", metavar="NODE", help="choose a joint for --pose (name or #index, repeatable)"
    )
    group.add_argument("--track-audio", action="store_true", help="include sound requests and their ticks")


def diagnostics(args, script):
    result = {k: script[k] for k in ("trace", "trackAudio") if k in script}
    options = {name: getattr(args, "trace_"+name, None) for name in ("start","end","every","limit")}
    changes = {k:v for k,v in options.items() if v is not None}
    if getattr(args, "trace_all", False):
        changes["changes"] = False
    if getattr(args, "trace", None):
        changes["paths"] = args.trace
    if getattr(args, "pose", None) is not None:
        changes["pose"] = {"entity": args.pose}
        if getattr(args, "joint", None):
            changes["pose"]["joints"] = args.joint
    elif getattr(args, "joint", None):
        raise Problem("usage", "Use --joint with --pose ENTITY.")
    if getattr(args, "cloth_fit", None) is not None:
        changes["clothFit"] = args.cloth_fit
    if changes:
        spec = result.get("trace", {})
        if not isinstance(spec, dict) or not ({"paths", "pose", "clothFit"} & (changes.keys() | spec.keys())):
            raise Problem("usage", "Specify at least one --trace POINTER with these options.")
        result["trace"] = {**spec, **changes}
    if getattr(args, "track_audio", False):
        result["trackAudio"] = True
    return result


def _scene(project: Project, name) -> bool:
    if not isinstance(name, str) or not name.startswith("scenes/") or not name.endswith(".json"):
        return False
    path = project.path / name
    return path.is_file() and path.resolve().is_relative_to(project.path) and path.resolve().relative_to(
        project.path).as_posix() == name


def validate_replay(project: Project, script: dict, source: str) -> None:
    def require(valid, message, path):
        if not valid:
            raise Problem("invalid_script", f"{source} {path}: {message}", file=source, path=path)

    def arrival(record, prefix):
        if "arrival" not in record:
            return
        data, at = record["arrival"], prefix + "/arrival"
        require(isinstance(data, dict), "expected an object", at)
        remaining = 16384
        pending = [(data, 0)]
        while pending:
            value, depth = pending.pop()
            remaining -= 1
            require(remaining >= 0 and depth <= 32, "exceeds 32 levels or 16384 values", at)
            if isinstance(value, (dict, list)):
                require(len(value) <= remaining, "exceeds 16384 values", at)
                children = value.values() if isinstance(value, dict) else value
                pending.extend((child, depth + 1) for child in children)
            elif isinstance(value, float):
                require(math.isfinite(value), "expected finite numbers", at)

    arrival(script, "")
    require("_probe" not in script, "request an HDR capture with the bake command", "/_probe")
    require("_wave" not in script, "request a WAV with study --wav", "/_wave")
    if "renderHistory" in script:
        require(_count(script["renderHistory"], 1, 32), "expected 1..32 preceding ticks", "/renderHistory")
    if "windowsRenderer" in script:
        require(
            script["windowsRenderer"] in WINDOWS_RENDERERS,
            "expected one of " + ", ".join(WINDOWS_RENDERERS),
            "/windowsRenderer",
        )
    if "seed" in script:
        require(_count(script["seed"], maximum=2**32-1), "expected uint32", "/seed")
    if "scene" in script:
        require(_scene(project, script["scene"]), "missing or invalid scene path", "/scene")
    require(isinstance(script.get("steps"), list), "expected an array", "/steps")
    require(isinstance(script.get("trackAudio",False),bool), "expected a boolean", "/trackAudio")
    if "trace" in script:
        trace = script["trace"]
        require(
            isinstance(trace, dict)
            and set(trace) <= {"paths", "start", "end", "every", "limit", "changes", "pose", "clothFit"},
            "expected an object with trace options",
            "/trace",
        )
        if "pose" in trace:
            from .pose import validate

            validate(trace["pose"], require)
        if "clothFit" in trace:
            entity = trace["clothFit"]
            require(
                isinstance(entity, str) and 0 < len(entity.encode("utf-8")) <= 1024,
                "expected a cloth entity id",
                "/trace/clothFit",
            )
        paths = trace.get("paths", [])
        require(
            isinstance(paths, list)
            and (paths or "pose" in trace or "clothFit" in trace)
            and len(paths) <= 32
            and all(pointer(p) and len(p.encode("utf-8")) <= 1024 for p in paths)
            and len(set(paths)) == len(paths),
            "expected 1 to 32 distinct JSON Pointers (1024 bytes each)",
            "/trace/paths",
        )
        for key in ("start","end","every","limit"):
            require(_count(trace.get(key,1),1,8192 if key=="limit" else 2**31-1),
                    "invalid positive trace count", "/trace/"+key)
        require(trace.get("start",1)<=trace.get("end",2**31-1), "end precedes start", "/trace/end")
        require(isinstance(trace.get("changes",True),bool), "expected a boolean", "/trace/changes")
    names = set()
    baked = False
    for index, step in enumerate(script["steps"]):
        here = f"/steps/{index}"
        require(isinstance(step, dict), "expected an object", here)
        op = step.get("op")
        require(isinstance(op, str) and op in OPS, f"unknown operation {op!r}", here + "/op")
        if op == "navBake3D":
            from toolchain.inspection import navigation

            require(not baked, "one navigation bake per replay", here)
            navigation.validate(step, here, require)
            baked = True
        if op in ("advance", "step", "benchmark"):
            require(_count(step.get("frames"), int(op == "benchmark")), "invalid frame count", here + "/frames")
        if op == "benchmark":
            require("trace" not in script, "trace and benchmark cannot run together", here)
            require(_count(step.get("warmup", 0)), "invalid warmup count", here + "/warmup")
            require(isinstance(step.get("render", False), bool), "expected a boolean", here + "/render")
            require(isinstance(step.get("profile", False), bool), "expected a boolean", here + "/profile")
            if step.get("profile"):
                require(
                    step.get("render") and step.get("frames") <= 12000, "profile expects 1..12000 rendered frames", here
                )
        if op in ("tap", "key"):
            require(isinstance(step.get("key"), str) and step["key"], "expected a key", here + "/key")
        if op == "pad":
            error = pad_error(step)
            require(not error, error, here)
        if op == "mouse":
            require(all(type(step.get(k)) in (int, float) for k in ("x", "y")), "expected numeric x and y", here)
            require(type(step.get("wheel", 0)) in (int, float), "expected numeric wheel", here + "/wheel")
            if "button" in step:
                require(step["button"] in ("LEFT", "RIGHT", "MIDDLE"), "invalid button", here + "/button")
        if op == "key" or (op == "mouse" and "button" in step):
            require(isinstance(step.get("down"), bool), "expected a boolean", here + "/down")
        if op == "pause":
            require(isinstance(step.get("value"), bool), "expected a boolean", here + "/value")
        if op == "scene":
            require(_scene(project, step.get("path")), "missing or invalid scene path", here + "/path")
            arrival(step, here)
        if op == "set":
            require(pointer(step.get("path")) and step["path"].startswith(("/state/", "/config/")),
                    "expected /config/... or /state/...", here + "/path")
            require("value" in step, "missing value", here)
        if op == "assert":
            require(pointer(step.get("path")), "expected JSON Pointer", here + "/path")
            require(len(COMPARATORS.intersection(step)) == 1, "expected exactly one comparator", here)
            if "eqPath" in step:
                require(pointer(step["eqPath"]), "expected JSON Pointer", here + "/eqPath")
            for op_name in ("gt", "gte", "lt", "lte"):
                if op_name in step:
                    require(type(step[op_name]) in (int, float), "expected numeric comparison", here + "/" + op_name)
            if "near" in step:
                require(type(step["near"]) in (int, float) and type(step.get("tolerance", 0)) in (int, float)
                        and step.get("tolerance", 0) >= 0, "invalid near or tolerance", here)
            if "exists" in step:
                require(isinstance(step["exists"], bool), "expected a boolean", here + "/exists")
        if op == "snapshot" and "name" in step:
            require(isinstance(step["name"], str), "expected a snapshot name", here + "/name")
        if op in ("snapshot", "capture") and "atTick" in step:
            require(_count(step["atTick"]), "expected a replay tick", here + "/atTick")
        if op == "capture":
            if "subframe" in step:
                require("renderHistory" in script and type(step["subframe"]) in (int, float)
                        and 0 <= step["subframe"] <= 1, "expected renderHistory and a fraction in [0,1]", here + "/subframe")
            require("_surfaces" not in step, "request surface planes with study --surfaces", here + "/_surfaces")
            name = step.get("name")
            require(capture_name(name), "expected a portable capture name", here + "/name")
            require(name.casefold() not in names, "duplicate capture name", here + "/name")
            names.add(name.casefold())


def needs_render(script: dict) -> bool:
    return (
        "pace" in script
        or "windowsRenderer" in script
        or any(
            step["op"] == "capture" or (step["op"] == "benchmark" and step.get("render", False))
            for step in script["steps"]
        )
    )


def graphics_device(state):
    """Small, observed renderer identity. Keep it out of simulation equality."""
    for key in ("resources", "gpu", "device"):
        state = state.get(key) if isinstance(state, dict) else None
    if not isinstance(state, dict):
        return {}
    return {
        k: state[k] for k in ("backend", "path", "requested") if isinstance(state.get(k), str) and len(state[k]) <= 64
    }


def sample_replay(script, args, overrides, *, capture_first=False):
    """Insert ordinary checked commands. Retain frame-zero overrides and original input order."""
    def ticks(values, limit):
        result = set()
        for group in values or ():
            for token in group.split(","):
                if not re.fullmatch(r"[0-9]{1,10}", token) or int(token) > 2**31-1:
                    raise Problem("bad_tick", "Expected comma-separated ticks in 0..2147483647.")
                result.add(int(token))
                if len(result) > limit:
                    raise Problem("bad_tick", f"Choose at most {limit} distinct ticks per option.")
        return result

    captures = ticks(getattr(args,"capture_at",None), 32)
    snapshots = ticks(getattr(args,"snapshot_at",None), 128)
    until = getattr(args,"until",None)
    if until is not None:
        if not _count(until):
            raise Problem("bad_tick", "Expected --until in 0..2147483647.")
        if script.get("pace", {}).get("end", 0) > until:
            raise Problem("bad_tick", "The paced interval ends after --until.")
        snapshots.add(until)
    pending = sorted(captures | snapshots, reverse=True)
    if not pending:
        return
    if until is not None and pending[0] > until:
        raise Problem("bad_tick", "A sample is after --until.")
    commands = script["steps"]
    if any(s["op"] == "benchmark" for s in commands):
        raise Problem("bad_tick", "Choose a replay without benchmark steps.")
    names = {s["name"].casefold() for s in commands if s["op"] == "snapshot" and "name" in s}
    result = commands[:overrides]
    tick, paused = 0, False

    def emit(at):
        name = f"t{at:05d}"
        before = len(result)
        if at in snapshots:
            if name in names:
                raise Problem("bad_tick", "Snapshot name already in use: " + name)
            result.append({"op":"snapshot", "name":name, "atTick":at})
        if at in captures:
            # Study needs the draw counts of this exact image. Inspect preserves
            # its ordinary pre-draw state semantics, including at tick zero.
            capture = {"op": "capture", "name": name, "atTick": at, "gameOnly": True}
            result.insert(before if capture_first else len(result), capture)

    if pending[-1] == 0:
        emit(pending.pop())
    for step in commands[overrides:]:
        if tick == until:
            break
        op = step["op"]
        if op == "pause":
            paused = step["value"]
        if op == "tap" and pending and pending[-1] <= tick+2:
            # tap advances twice even when paused, one tick per transition.
            for down in (True, False):
                result.extend(({"op":"key","key":step["key"],"down":down}, {"op":"step","frames":1}))
                tick += 1
                if pending and pending[-1] == tick:
                    emit(pending.pop())
                if tick == until:
                    break
        elif op == "step" or (op == "advance" and not paused):
            end = tick + step["frames"]
            while pending and pending[-1] <= end:
                at = pending.pop()
                result.append(dict(step,frames=at-tick))
                tick = at
                emit(tick)
                if tick == until:
                    break
            if tick != until and end > tick:
                result.append(dict(step,frames=end-tick))
                tick = end
        else:
            result.append(step)
            if op == "tap":
                tick += 2
    if pending:
        raise Problem("bad_tick", f"Tick {pending[-1]} is beyond the replay ({tick} steps).")
    script["trackSessions"] = True
    script["steps"] = result


def compose(project: Project, args, file: Path | None) -> dict:
    if file == Path("-"):
        script = parse_object(sys.stdin.buffer.read(), "stdin")
    else:
        script = read_object(file) if file else {"steps": []}
    source = str(file or "CLI")
    if getattr(args, "renderer", None):
        script["windowsRenderer"] = args.renderer
    validate_replay(project, script, source)
    if "windowsRenderer" in script:
        if args.platform != "windows" or getattr(args, "headless", False):
            raise Problem("usage", "windowsRenderer requires Windows rendering.", file=source, path="/windowsRenderer")
    if "pace" in script:
        raise Problem("bad_pace", "Use inspect --pace FIRST:LAST instead of adding timing options to a replay.")
    if "mixAudio" in script:
        raise Problem("bad_mix", "Request offline mixing with inspect --mix-audio, outside the saved replay.")
    pace = getattr(args, "pace", None)
    if getattr(args, "mix_audio", False):
        if args.platform != "windows" or pace is not None or any(s["op"] == "benchmark" for s in script["steps"]):
            raise Problem("bad_mix", "Use --mix-audio on Windows without --pace or benchmark steps.")
        script["mixAudio"] = True
    if pace is not None:
        match = re.fullmatch(r"([0-9]{1,10}):([0-9]{1,10})(?:@([0-9]{1,3}))?", pace)
        if not match or not 1 <= int(match[1]) <= int(match[2]) <= 2**31 - 1:
            raise Problem("bad_pace", "Expected --pace FIRST:LAST with 1 <= FIRST <= LAST <= 2147483647.")
        if any(s["op"] == "benchmark" for s in script["steps"]):
            raise Problem("bad_pace", "A benchmark cannot run during a paced replay.")
        script["pace"] = {"start": int(match[1]), "end": int(match[2])}
        if match[3]:
            if args.platform != "windows" or not 24 <= int(match[3]) <= 360:
                raise Problem("bad_pace", "Use @HZ on Windows with a draw rate in 24..360 Hz.")
            script["pace"]["hz"] = int(match[3])
    script.update(diagnostics(args, script))
    if args.seed is not None:
        script["seed"] = args.seed
    if args.scene:
        name = args.scene
        script["scene"] = (name if "/" in name else "scenes/" + name.removesuffix(".json") + ".json")
    overrides = []
    for item in args.settings:
        path, _, raw = item.partition("=")
        try:
            value = json.loads(raw)
            json.dumps(value, allow_nan=False)
        except ValueError as exc:
            raise Problem("bad_setting", f"Use --set /config/key=<JSON value>: {item}") from exc
        overrides.append({"op": "set", "path": path, "value": value})
    steps = script["steps"]
    steps[:0] = overrides
    if args.command == "benchmark":
        steps.append(
            {
                "op": "benchmark",
                "frames": args.frames,
                "warmup": args.warmup,
                "render": args.render or "windowsRenderer" in script,
            }
        )
        if getattr(args, "profile", False):
            steps[-1]["profile"] = True
    elif args.frames:
        steps.append({"op": "advance", "frames": args.frames})
    if args.command == "screenshot":
        steps.append({"op": "capture", "name": args.name})
    if args.command == "inspect":
        sample_replay(script, args, len(overrides))
    if history := getattr(args, "history", None):
        script["renderHistory"] = history
    if "renderHistory" in script:
        if args.platform != "windows" or pace is not None or any(s["op"] == "benchmark" for s in script["steps"]):
            raise Problem("bad_history", "Use --history with an unpaced Windows replay without benchmarks.")
        if args.command != "study" and not any(s["op"] == "capture" for s in script["steps"]):
            raise Problem("bad_history", "Choose at least one capture for --history, e.g. --capture-at 60.")
    validate_replay(project, script, source)
    return script
