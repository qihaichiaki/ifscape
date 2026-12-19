"""Shift a single key hold, observe the same tick, leave the source replay intact."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from toolchain.build.identity import fingerprint
from toolchain.workspace.locations import location, protect_generated
from toolchain.projects.project import Problem, VERSION, write_json
from toolchain.inspection.replay import compose, lookup, pointer
from toolchain.sessions.runner import check_outputs, execute


def _require(condition, message):
    if not condition:
        raise Problem("bad_timing", message)


def variants(script, args):
    """Expand tap, keep all other inputs at their original time and preserve tie order."""
    overrides = script["steps"][:len(args.settings)]
    _require(all(s["path"].startswith("/config/") for s in overrides),
             "Only /config/... overrides are allowed in a timing experiment.")
    events = []
    omitted = Counter()
    tick = 1  # inputs at tick 1 are delivered before the first fixed update
    for step in script["steps"][len(overrides):]:
        op = step["op"]
        if op in ("assert", "snapshot", "capture"):
            omitted[op] += 1
        elif op in ("advance", "step"):
            tick += step["frames"]
        elif op == "tap":
            for down in (True, False):
                events.append((tick, {"op":"key", "key":step["key"], "down":down}))
                tick += 1
        elif op in ("key", "mouse", "pad"):
            events.append((tick, step))
        else:
            # Do not infer a press across reset, focus loss, pause or an edit.
            _require(tick > args.at, f"{op} before tick {tick} ends the continuous input segment.")
            break
    edges = [i for i, (_, s) in enumerate(events) if s["op"] == "key" and s["key"] == args.key]
    for pos, i in enumerate(edges):
        _require(events[i][1]["down"] == (pos % 2 == 0),
                 "The selected key must alternate between press and release.")
    position = 2*(args.press-1)
    _require(position < len(edges), "Selected key press not found in this input segment.")
    moved = edges[position:position+2]
    first = events[moved[0]][0]
    last = events[moved[-1]][0]
    previous = events[edges[position-1]][0] if position else 0
    _require(first-args.early > previous, "Press would precede tick 1 or overlap the previous hold.")
    _require(first+args.late <= args.at, "Choose --at at or after the latest shifted press.")
    if position+2 < len(edges):
        _require(last+args.late < events[edges[position+2]][0],
                 "Release would overlap the next press. Reduce --late.")
    base = {key:script[key] for key in ("scene", "arrival", "seed") if key in script}
    cases = []
    for offset in range(-args.early, args.late+1):
        schedule = [(when+offset if i in moved else when, step) for i,(when,step) in enumerate(events)]
        steps = list(overrides)
        cursor = 1
        for when, step in sorted(schedule, key=lambda e:e[0]):
            if when > args.at:
                break
            if when > cursor:
                steps.append({"op":"advance", "frames":when-cursor})
            steps.append(step)
            cursor = when
        steps.append({"op":"advance", "frames":args.at+1-cursor})
        cases.append(({"offset":offset, "pressedAt":first+offset,
                       "releasedAt":last+offset if len(moved)==2 and last+offset<=args.at else None},
                      dict(base, steps=steps)))
    return cases, dict(omitted)


def plan(args, project):
    _require(1 <= len(args.select) <= 32 and len(set(args.select)) == len(args.select)
             and all(pointer(p) for p in args.select), "Choose 1 to 32 distinct JSON Pointers.")
    source = Path("-") if args.script == "-" else project.script(args.script)
    script = compose(project, args, source)
    trials, omitted = variants(script, args)
    folder = location("reports") / "local" / project.workspace / (args.platform + ("-dev" if args.dev else ""))
    report = Path(args.report).expanduser().resolve() if args.report else folder / "timing.json"
    _require(report.suffix.lower()==".json", "--report expects a .json filename.")
    outputs = []
    if args.out:
        parent = Path(args.out).expanduser().resolve()
        outputs = [parent / f"press-{case['pressedAt']:05d}.json" for case,_ in trials]
    protect_generated(report, *outputs)
    check_outputs([report, *outputs], [source] if source != Path("-") else [])
    for path in outputs:
        _require(not path.exists() and not path.is_symlink(),
                 f"Use a fresh --out directory to keep existing inputs: {path}")
    return report, outputs, trials, {
        "version":VERSION, "project":project.id, "platform":args.platform, "script":str(source),
        "profile":"dev" if args.dev else "test", "observationOnly":True, "ignoredCommands":omitted,
        "key":args.key, "press":args.press,
        "at":args.at, "select":args.select, "configOverrides":script["steps"][:len(args.settings)],
        "sourceFingerprint":fingerprint(script), "report":str(report), "rows":[],
    }


def measure(args, project, binary, prepared):
    report, outputs, trials, table = prepared
    found = set()
    for i,(row, script) in enumerate(trials):
        if outputs:
            outputs[i].parent.mkdir(parents=True, exist_ok=True)
            with outputs[i].open("x", encoding="utf-8") as file:
                json.dump(script, file, ensure_ascii=False, allow_nan=False, indent=2)
                file.write("\n")
            row["input"] = str(outputs[i])
        sample = {"op":"snapshot", "name":"observation", "atTick":args.at}
        run = dict(script, trackSessions=True, steps=[*script["steps"], sample])
        result = execute(project, args.platform, binary, run, report.parent, timeout=args.timeout, render=False)
        row.update(ok=result["ok"], selected={}, missing=[])
        table["rows"].append(row)
        if not result["ok"]:
            row["errors"] = result.get("errors", [])
            continue
        for path in args.select:
            try:
                row["selected"][path] = lookup(result["final"], path)
                found.add(path)
            except Problem as exc:
                if exc.code != "missing_field":
                    raise
                row["missing"].append(path)
    table["neverFound"] = sorted(set(args.select)-found)
    table["ok"] = not table["neverFound"] and all(r["ok"] for r in table["rows"])
    write_json(report, table)
    return table
