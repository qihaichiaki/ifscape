"""Fixed-step intervals shared by feedback replay, Studio and reporting."""
from __future__ import annotations

from toolchain.inspection.compare import differences
from toolchain.projects.project import Problem

SCHEMA = "ifscape.interval/1"
BOUNDARY = "inclusive-after-events"
LIMIT = 96
OMIT = {"performance", "resources", "audio", "logs", "paused", "generation", "version", "playtest"}


def require(condition, message, code="invalid_interval", **details):
    if not condition:
        raise Problem(code, message, **details)


def uint(x):
    return type(x) is int and x >= 0


def normalized(value):
    return {k: v for k, v in value.items() if k not in OMIT}


def coordinates(state, tick, generation=None):
    return {"tick": tick, "frame": state["frame"], "generation": state["generation"] if generation is None else generation,
            "scene": state["scene"], "seed": state["seed"]}


def indexed(steps):
    tick = 0
    for i, step in enumerate(steps):
        if step["op"] == "advance":
            tick += step["frames"]
        else:
            yield {"tick": tick, "index": i, **step}


def sample_steps(steps, times):
    """An instant includes all input edges at that tick, before the next simulation step."""
    result = []
    pending = sorted(set(times), reverse=True)
    tick = 0

    def emit(at):
        if at > tick:
            result.append({"op": "advance", "frames": at-tick})
        result.append({"op": "snapshot", "name": f"t{at}"})

    for step in steps:
        if step["op"] != "advance":
            result.append(step)
            continue
        end = tick + step["frames"]
        while pending and pending[-1] < end:
            instant = pending.pop()
            emit(instant)
            tick = instant
        if end > tick:
            result.append({"op": "advance", "frames": end-tick})
        tick = end
    if pending and pending[-1] == tick:
        emit(pending.pop())
    require(not pending, "The selection is outside the recorded input.", "interval_bounds")
    return result


def times(interval):
    if not interval:
        return []
    start, end, focus = [interval[key] for key in ("start", "end", "focus")]
    return sorted({start, end, focus, max(start, focus-1), min(end, focus+1),
                   *(m["tick"] for m in interval["markers"]), *(e["tick"] for e in interval["events"])})


def samples(report):
    result = []
    for item in report.get("snapshots", []):
        state = item["state"]
        result.append({**coordinates(state, int(item["name"][1:])), "snapshot": normalized(state)})
    return result


def compare_samples(expected, actual):
    require(len(actual) == len(expected), "One or more time samples are absent.", "missing_history")
    checks = []
    for a, b in zip(expected, actual):
        for key in ("tick", "frame", "scene", "seed", "generation"):
            require(a[key] == b[key], "The selected instant belongs to a different scene or generation.",
                    "anchor_mismatch", field=key, tick=a["tick"], expected=a[key], found=b[key])
        result = differences(a["snapshot"], b["snapshot"], 0, 8)
        require(result["ok"], "State drift at an interval checkpoint.", "state_drift",
                tick=a["tick"], comparison=result)
        checks.append({"tick": a["tick"], "compared": result["compared"], "changed": 0})
    return checks


def _region_order(row):
    return isinstance(row, dict) and type(row.get("layer")) is int and uint(row.get("order"))


def screen_region(snapshot, name, design):
    """Verify the declared bounds at this tick, without inventing a world-space surface."""
    from toolchain.inspection.feedback import _numbers
    table = snapshot.get("regions")
    row = table.get(name) if isinstance(table, dict) else None
    require(_region_order(row) and name not in snapshot["entities"] and _numbers(row.get("bounds"), 4),
            "Missing or ambiguous screen region.", "anchor_mismatch", id=name)
    x, y, w, h = row["bounds"]
    require(x>=0 and y>=0 and w>0 and h>0 and x+w<=design[0]+.001 and y+h<=design[1]+.001,
            "Invalid screen region bounds.", "anchor_mismatch", id=name)
    return row


def verify_regions(mark, view, snapshot, design):
    hit = mark.get("hit")
    rows = mark.get("regions", [])
    if not rows and not (hit and "region" in hit):
        return
    require(view["origin"] == "game", "Screen regions only exist in the player view.", "anchor_mismatch")
    if hit:
        obj = screen_region(snapshot, hit["id"], design)
        x,y,w,h = obj["bounds"]
        u,v = mark["to"]
        require(hit["bounds"] == obj["bounds"] and x-.001<=u<x+w+.001 and y-.001<=v<y+h+.001
                and all(hit["region"][key] == obj[key] for key in ("layer","order")),
                "Screen region no longer matches the selected point.", "anchor_mismatch", tick=mark["tick"])
    else:
        left,right = sorted((mark["from"][0],mark["to"][0]))
        top,bottom = sorted((mark["from"][1],mark["to"][1]))
        for candidate in rows:
            obj = screen_region(snapshot, candidate["id"], design)
            x,y,w,h = obj["bounds"]
            dx,dy = min(x+w,right)-max(x,left), min(y+h,bottom)-max(y,top)
            # Browser pointer coordinates may round to floats at the GL boundary.
            require(min(dx,dy)>-.001 and abs(dx*dy-candidate["area"])<=.003*(w+h+1)
                    and all(candidate[key] == obj[key] for key in ("layer","order")),
                    "Screen region does not intersect the marked rectangle.", "anchor_mismatch", tick=mark["tick"])


def validate_surface(surface):
    from toolchain.inspection.feedback import _numbers, _relative

    require(isinstance(surface, dict) and surface.get("kind") in ("mesh", "sprite"), "Unknown surface type.")
    mesh = surface["kind"] == "mesh"
    resource = surface.get("model" if mesh else "texture")
    # Solid sprites have an explicit empty texture. Replay still checks it against the entity.
    require(
        (_relative(resource) or not mesh and resource == "")
        and _numbers(surface.get("sample"), 2)
        and all(_numbers(surface.get(k), 3 if mesh else 2) for k in ("world", "local"))
        and (
            mesh
            and _numbers([surface.get("depth")], 1)
            and 0 <= surface["depth"] <= 1
            or not mesh
            and type(surface.get("layer")) is int
        ),
        "Invalid surface point.",
    )


def validate(data, *, exact=False):
    from toolchain.inspection.feedback import _image, _numbers, _relative
    if "interval" not in data:
        return
    iv = data["interval"]
    require(isinstance(iv, dict) and iv.get("schema") == SCHEMA and iv.get("boundary") == BOUNDARY,
            "Unsupported time interval format.")
    start, end, focus = [iv.get(k) for k in ("start", "end", "focus")]
    limit = data["anchor"]["ticks"]
    require(all(map(uint, (start, end, focus))) and (not exact or start <= focus <= end <= limit),
            "Expected 0 <= start <= focus <= end <= recorded ticks.", "interval_bounds")
    for key, budget in (("events", 32), ("markers", 56), ("views", 57), ("checkpoints", LIMIT)):
        require(isinstance(iv.get(key), list) and len(iv[key]) <= budget and
                all(isinstance(row, dict) for row in iv[key]), f"Invalid {key}.")
        for row in iv[key]:
            require(uint(row.get("tick")) and (not exact or start <= row["tick"] <= end), f"{key} outside the interval.",
                    "interval_bounds")
    for event in iv["events"]:
        require(isinstance(event.get("label"), str) and 0 < len(event["label"].strip()) <= 120,
                "Choose a short event name.")
    design = data["anchor"]["design"]
    for item in iv["views"]:
        require(item.get("origin") in ("game", "scene") and isinstance(item.get("camera2d"), dict)
                and isinstance(item.get("camera3d"), dict) and isinstance(item.get("hidden"), list)
                and all(isinstance(key, str) for key in item["hidden"]), "Invalid observation camera.")
        mapping = item.get("mapping")
        require(isinstance(mapping, dict) and mapping.get("design") == design and
                _numbers(mapping.get("viewport"), 2) and _numbers(mapping.get("fit"), 4)
                and min(mapping["viewport"]) > 0 and min(mapping["fit"][2:]) > 0
                and all(mapping["fit"][i] >= -1 and mapping["fit"][i]+mapping["fit"][i+2]
                        <= mapping["viewport"][i]+1 for i in (0, 1)), "Invalid screen mapping.")
        _image(item.get("screenshot"), design)
    require(any(v["origin"] == "game" and v["tick"] == focus for v in iv["views"]),
            "Missing clean player image at the focus tick.")
    for m in iv["markers"]:
        require(m.get("kind") in ("point", "arrow", "rect") and uint(m.get("view")) and m["view"] < len(iv["views"])
                and iv["views"][m["view"]]["tick"] == m["tick"], "Invalid mark or mismatched view.")
        for name in ("from", "to"):
            require(_numbers(m.get(name), 2) and all(0 <= x <= n for x, n in zip(m[name], design)),
                    "Mark outside the design area.")
        candidates, hit = m.get("candidates"), m.get("hit")
        regions = m.get("regions", [])
        require(isinstance(regions, list) and len(regions) <= 4096
                and all(_region_order(r) and isinstance(r.get("id"), str) and r["id"]
                        and _numbers([r.get("area")], 1) and r["area"]>0 for r in regions)
                and len({r["id"] for r in regions}) == len(regions)
                and regions == sorted(regions, key=lambda r:(r["area"], r["layer"], r["order"]), reverse=True),
                "Invalid screen region candidates.")
        require(isinstance(candidates, list) and all(isinstance(row, dict) and isinstance(row.get("id"), str)
                and uint(row.get("pixels")) and row["pixels"] > 0 for row in candidates)
                and [r["pixels"] for r in candidates] == sorted([r["pixels"] for r in candidates], reverse=True),
                "Invalid visible coverage.")
        if hit:
            require(isinstance(hit, dict) and m["kind"] != "rect" and isinstance(hit.get("id"), str)
                    and hit["id"] and _numbers(hit.get("bounds"), 4), "Invalid object hit.")
            surface = hit.get("surface")
            if "region" in hit:
                require(surface is None and _region_order(hit["region"]),
                        "A screen region has no sampled world surface.")
            if surface is not None:
                validate_surface(surface)
        if m["kind"] == "rect":
            require(not hit and (m.get("choice") is None or m["choice"] in [row["id"] for row in candidates+regions]),
                    "The chosen candidate is not visible.")
        else:
            require(not candidates and not regions and not m.get("choice"), "A point or arrow cannot select rectangle candidates.")
    require(isinstance(iv.get("edits", []), list) and all(isinstance(row, dict) and _relative(row.get("file"))
            and isinstance(row.get("path"), str) and row["path"].startswith("/") for row in iv.get("edits", [])),
            "Invalid project edit provenance.")
    if exact:
        expected = times(iv)
        require([c["tick"] for c in iv["checkpoints"]] == expected,
                "Missing or unordered checkpoints.", "missing_history")
        check_points(iv["checkpoints"], expected)
        by_tick = {c["tick"]: c for c in iv["checkpoints"]}
        for view in iv["views"]:
            require(uint(view.get("tick")) and view["tick"] in by_tick,
                    "View is missing a checkpoint.", "missing_history")
            ref = by_tick[view["tick"]]
            require(all(view.get(k) == ref[k] for k in ("frame", "generation", "scene", "seed")),
                    "View identity differs from its checkpoint.", "anchor_mismatch", tick=view["tick"])
            if view["origin"] == "game":
                require(not view["hidden"] and all(view[k] == ref["snapshot"][k] for k in ("camera2d", "camera3d")),
                        "The player camera changed at a marked sample.", "anchor_mismatch", tick=view["tick"])
        for mark in iv["markers"]:
            snapshot = by_tick[mark["tick"]]["snapshot"]
            entities = snapshot["entities"]
            verify_regions(mark, iv["views"][mark["view"]], snapshot, design)
            ids = [c["id"] for c in mark["candidates"]]
            if mark.get("hit") and "region" not in mark["hit"]:
                ids.append(mark["hit"]["id"])
            require(all(i in entities for i in ids), "Marked entity absent from the sample.", "anchor_mismatch")
            verify_surface(mark, iv["views"][mark["view"]], entities, design)
        if any("index" in e for e in iv["events"]):
            events = {e["index"]: e["tick"] for e in indexed(data["recording"]["steps"])}
            require(all("index" not in e or uint(e["index"]) and events.get(e["index"]) == e["tick"]
                        for e in iv["events"]), "Input event order differs from the recording.", "anchor_mismatch")
        if "revision" in data:
            check_points(data["revision"].get("checkpoints"), expected)


def check_points(rows, expected):
    require(isinstance(rows, list) and len(rows) == len(expected), "Missing checkpoint data.", "missing_history")
    for row, tick in zip(rows, expected):
        require(isinstance(row, dict) and row.get("tick") == tick and uint(row.get("generation")) and
                row["generation"] > 0 and isinstance(row.get("snapshot"), dict) and
                isinstance(row["snapshot"].get("entities"), dict) and isinstance(row["snapshot"].get("state"), dict)
                and all(k in row["snapshot"] and row.get(k) == row["snapshot"][k] for k in
                        ("frame", "scene", "seed")), "Invalid checkpoint.", "anchor_mismatch", tick=tick)


def brief(interval):
    if not interval:
        return None
    return {**interval, "views": [{k:v for k,v in row.items() if k != "screenshot"} for row in interval["views"]],
            "checkpoints": [{k:v for k,v in row.items() if k != "snapshot"} for row in interval["checkpoints"]]}

def verify_surface(mark, view, entities, design):
    """Check the stored sample against its exact camera and source at the marked tick."""
    import math

    hit = mark.get("hit")
    if not hit or hit.get("surface") is None:
        return
    surface, obj = hit["surface"], entities[hit["id"]]
    require(hit["id"] not in view["hidden"] and obj.get("visible") is True, "Marked entity was hidden.",
            "anchor_mismatch", tick=mark["tick"])

    def normalized(v):
        magnitude = math.hypot(*v)
        return [x/magnitude for x in v]

    def dot(a, b):
        return sum(x*y for x,y in zip(a,b))

    def cross(a,b):
        x,y,z = a
        i,j,k = b
        return [y*k-z*j,z*i-x*k,x*j-y*i]

    world = surface["world"]
    w,h = design
    try:
        if surface["kind"] == "mesh":
            require(surface["model"] == obj["mesh"]["model"], "Mesh identity differs.", "anchor_mismatch")
            c = view["camera3d"]
            f = normalized([a-b for a,b in zip(c["target"], c["eye"])])
            r = normalized(cross(f,c["up"]))
            u = cross(r,f)
            v = [a-b for a,b in zip(world,c["eye"])]
            d = dot(v,f)
            n,z = c["near"],c["far"]
            if c["ortho"]:
                scale, depth = h / c["height"], (d-n)/(z-n)
            else:
                scale = h/(2*d*math.tan(math.radians(c["fov"])/2))
                depth = z/(z-n)*(1-n/d)
            require(n-.001 <= d <= z+.001 and abs(depth-surface["depth"]) < 2e-5,
                    "Depth does not resolve to the stored point.", "anchor_mismatch", tick=mark["tick"])
            pos = [w/2+dot(v,r)*scale,h/2-dot(v,u)*scale]
        else:
            sprite = obj["sprite"]
            require(surface["texture"] == sprite["texture"] and surface["layer"] == sprite["layer"],
                    "Sprite layer or texture differs.", "anchor_mismatch")
            c = view["camera2d"]
            pos = [(p-q)*c["zoom"]+n/2 for p,q,n in zip(world,c["center"],design)]
        require(math.dist(pos,surface["sample"]) < .1 and math.dist(mark["to"],surface["sample"]) < .72,
                "Stored surface misses the sampled pixel.", "anchor_mismatch", tick=mark["tick"])
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise Problem("anchor_mismatch", "Invalid surface or projection.", tick=mark["tick"]) from None
