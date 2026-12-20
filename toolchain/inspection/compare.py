"""Bounded, path-addressed differences for state reports and captured RGB frames."""
from __future__ import annotations

import math
from pathlib import Path
import sys

from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, ROOT, read_object
from toolchain.inspection.replay import graphics_device, lookup

# The rendering backend and the audio clock may vary independently of the game.
OBSERVATIONS = ("performance", "resources", "audio", "logs")
MISSING = object()


def register(command):
    cli = command("compare", "Compare two saved state reports or two captured PNGs")
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("--select", action="append", metavar="POINTER",
                     help="compare only this field from both states, repeatable")
    choice = cli.add_mutually_exclusive_group()
    choice.add_argument("--snapshot", help="compare a unique named snapshot instead of the final state")
    choice.add_argument("--raw", action="store_true", help="compare complete JSON documents")
    cli.add_argument("--simulation", action="store_true",
                     help="also ignore the session generation and engine version in a full state comparison")
    cli.add_argument("--tolerance", type=float, help="maximum absolute numeric difference, default 0")
    cli.add_argument("--limit", type=int, default=12, help="maximum differences to print, 1 to 1000")
    cli.add_argument("--mean-rgb", type=float, metavar="N", help="allowed mean RGB delta on a 0..255 scale")


def state(value, snapshot):
    if value.get("ok") is False:
        raise Problem("failed_report", "An input report failed. Inspect its errors or use --raw.")
    if snapshot is not None:
        items = value.get("snapshots", [])
        if not isinstance(items, list):
            raise Problem("bad_snapshot", "Expected a snapshots array.")
        matches = [s for s in items if isinstance(s, dict) and s.get("name") == snapshot]
        if len(matches) != 1 or not isinstance(matches[0].get("state"), dict):
            raise Problem("bad_snapshot", f"Expected one snapshot named {snapshot!r}.", matches=len(matches))
        return matches[0]["state"]
    return value.get("final", value)


def small(value):
    if isinstance(value, (dict, list)):
        return {"type": "object" if isinstance(value, dict) else "array", "size": len(value)}
    if isinstance(value, str) and len(value) > 160:
        return {"type": "string", "prefix": value[:160], "size": len(value)}
    return value


def differences(before, after, tolerance, limit, pointers=None):
    result = {"changed": 0, "compared": 0, "maxAbsoluteDelta": 0, "maxPath": None, "differences": []}

    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for name in sorted(a.keys() | b.keys()):
                label = name.replace("~", "~0").replace("/", "~1")
                visit(a.get(name, MISSING), b.get(name, MISSING), path + "/" + label)
            return
        if isinstance(a, list) and isinstance(b, list):
            for i in range(max(len(a), len(b))):
                visit(a[i] if i < len(a) else MISSING, b[i] if i < len(b) else MISSING, path + "/" + str(i))
            return
        result["compared"] += 1
        if type(a) in (int, float) and type(b) in (int, float):
            try:
                delta = abs(a - b)
            except OverflowError:
                delta = math.inf
            if isinstance(delta, float) and not math.isfinite(delta):
                raise Problem("out_of_range", "Numeric difference cannot be represented.", path=path)
            if delta > result["maxAbsoluteDelta"]:
                result.update(maxAbsoluteDelta=delta, maxPath=path)
            if delta <= tolerance:
                return
        elif type(a) is type(b) and a == b:
            return
        result["changed"] += 1
        if len(result["differences"]) < limit:
            item = {"path": path, "change": "added" if a is MISSING else "removed" if b is MISSING else "value"}
            if a is not MISSING:
                item["before"] = small(a)
            if b is not MISSING:
                item["after"] = small(b)
            result["differences"].append(item)

    if pointers:
        selected = []
        for pointer in sorted(set(pointers)):
            if not any(pointer.startswith(parent + "/") for parent in selected):
                visit(lookup(before, pointer), lookup(after, pointer), pointer)
                selected.append(pointer)
        result["selected"] = selected
    else:
        visit(before, after, "")
    result.update(ok=not result["changed"], truncated=result["changed"] > limit, tolerance=tolerance)
    return result


def pixels(first, second, limit):
    local_tools = str(TOOLS / "python")
    if local_tools not in sys.path:
        sys.path.insert(0, local_tools)
    try:
        from PIL import Image, ImageChops
    except ImportError as exc:
        raise Problem("missing_pillow", "Install local tools using python scripts/bootstrap.py --python.") from exc
    with Image.open(first) as a, Image.open(second) as b:
        if a.format != "PNG" or b.format != "PNG":
            raise Problem("bad_image", "Expected two PNG files.")
        if a.size != b.size:
            raise Problem("dimensions", "Frame dimensions differ.", before=a.size, after=b.size)
        delta = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    r, g, b = delta.split()
    largest = ImageChops.lighter(r, ImageChops.lighter(g, b))
    total = delta.width * delta.height
    mean = sum((i % 256) * count for i, count in enumerate(delta.histogram())) / (total * 3)
    return {"ok": mean <= limit, "kind": "rgb", "dimensions": delta.size, "meanRGB": mean,
            "allowedMeanRGB": limit, "changedPixels": total - largest.histogram()[0],
            "maxChannel": largest.getextrema()[1], "bounds": largest.getbbox()}


def dispatch(args):
    paths = (args.before, args.after)
    if args.simulation and (args.select or args.raw):
        raise Problem("usage", "--simulation compares complete states. Omit --raw and --select.")
    if not 1 <= args.limit <= 1000:
        raise Problem("usage", "Choose a difference limit between 1 and 1000.")
    if any(p.suffix.lower() == ".png" for p in paths):
        if (not all(p.suffix.lower() == ".png" for p in paths) or args.snapshot is not None
                or args.select or args.raw or args.simulation or args.tolerance is not None):
            raise Problem("usage", "Compare two PNGs using --mean-rgb N.")
        threshold = args.mean_rgb if args.mean_rgb is not None else 0
        if not 0 <= threshold <= 255:
            raise Problem("usage", "--mean-rgb must be in 0..255.")
        return pixels(*paths, threshold)
    tolerance = args.tolerance if args.tolerance is not None else 0
    if args.mean_rgb is not None or not math.isfinite(tolerance) or tolerance < 0:
        raise Problem("usage", "Use --tolerance N with a nonnegative finite number for JSON.")
    docs = [read_object(p) for p in paths]
    ignored = []
    devices = []
    if not args.raw:
        docs = [state(doc, args.snapshot) for doc in docs]
        devices = [graphics_device(doc) for doc in docs]
        if not all(isinstance(s, dict) and {"frame", "entities", "state", "scene"} <= s.keys() for s in docs):
            raise Problem("bad_state", "Use complete --report files from inspect, or pass --raw for arbitrary JSON.")
        if not args.select:
            ignored = list(OBSERVATIONS)
            if args.simulation:
                ignored.extend(("generation", "version"))
            docs = [{k: v for k, v in doc.items() if k not in ignored} for doc in docs]
    result = differences(*docs, tolerance, args.limit, args.select)
    if any(devices):
        result["devices"] = {"before": devices[0], "after": devices[1]}
    return {**result, "kind": "json" if args.raw else "state", "snapshot": args.snapshot, "ignored": ignored}
