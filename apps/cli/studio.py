"""Optional Studio entry point. No editor modules are loaded by player-only commands."""
from __future__ import annotations

import argparse
import base64
import http.client
import json
from pathlib import Path
import re
import sys

from toolchain.paths import ROOT
from toolchain.workspace.locations import install_bytes, linked, session_registry
from toolchain.projects.project import Problem, Project, parse_object, read_object
from toolchain.inspection.replay import lookup
from toolchain.sessions.runner import png_size

FRAME_READS = ("actor.run", "cloth.sample", "lighting.compare", "material.compare", "pixel", "terrain.view")


def register(command):
    root = command("studio", "Open Studio, query an opt-in local session or edit a document offline")
    commands = root.add_subparsers(dest="action", required=True)
    for action in ("open", "sessions", "state", "op", "capture", "close", "project"):
        p = commands.add_parser(action, allow_abbrev=False)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if action == "sessions":
            continue
        if action in ("open", "project"):
            default = {"nargs": "?", "default": str(ROOT / "templates/platformer")} if action == "open" else {}
            p.add_argument("project", **default)
        else:
            p.add_argument("--session", required=True)
            p.add_argument("--copy", help="Require the expected project copy")
        if action == "open":
            p.add_argument(
                "--target",
                choices=("windows", "web"),
                default="windows",
                help="Run an independent Windows player (default) or an embedded Web player",
            )
            p.add_argument("--hidden", action="store_true", help="Keep the Windows player hidden during automation")
            p.add_argument("-j", "--jobs", type=int)
            p.add_argument("--build-dir")
            p.add_argument("--no-build", action="store_true")
            p.add_argument("--port", type=int, default=0)
            p.add_argument("--serve-seconds", type=int)
            p.add_argument("--no-open", action="store_true")
            p.add_argument("--collaborate", action="store_true", help="Allow local CLI session discovery")
            p.add_argument("--feedback", metavar="REF", help="Open a feedback ID or an explicit packet after loading")
            p.add_argument("--proposal", help="Load a trusted project copy beside --feedback (requires --target web)")
        if action == "state":
            p.add_argument("--full", action="store_true")
        if action == "capture":
            p.add_argument("--out", type=Path, required=True)
            p.add_argument("--view", choices=("scene", "game", "proposal", "collision"), default="scene")
        if action == "project":
            p.add_argument(
                "--build-dir",
                help="Windows development build for actor.run, cloth.sample, lighting.compare, material.compare, pixel or terrain.view",
            )
            p.add_argument("--no-build", action="store_true", help="Reuse a current development build")
            p.add_argument(
                "-j",
                "--jobs",
                type=int,
                help="Build jobs for actor.run, cloth.sample, lighting.compare, material.compare, pixel or terrain.view",
            )
        if action in ("state", "op", "project"):
            p.add_argument(
                "--select",
                action="append",
                metavar="POINTER",
                help="Return only this JSON Pointer. Repeat to select multiple fields.",
            )
        if action in ("op", "project"):
            p.add_argument(
                "--out",
                type=Path,
                help="Save a new PNG from actor.run, cloth.sample, lighting.compare, material.compare, pixel, terrain.sculpt or terrain.view",
            )
            kind = p.add_mutually_exclusive_group(required=True)
            kind.add_argument(
                "--op", help="Operation name. Use describe to list operations or hierarchy to find objects."
            )
            kind.add_argument("--request", help="Complete JSON operation, @file or - for stdin")
            p.add_argument("--args", help="JSON object, @file or - for stdin")
            p.add_argument("--base", type=int, help="Expected revision, required when editing a live session")


def load_data(raw):
    if raw.startswith("@"):
        return read_object(Path(raw[1:]))
    return parse_object(sys.stdin.buffer.read() if raw == "-" else raw, "request")


def send(record, request, timeout=30):
    port, prefix = record.get("port"), record.get("prefix")
    if (type(port) is not int or not 1 <= port <= 65535 or not isinstance(prefix, str)
            or not re.fullmatch(r"/[0-9a-f]{40}/", prefix)):
        raise Problem("invalid_session", "Unrecognized local session.")
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        client.request("POST", prefix + "cli", json.dumps(request).encode(), {"Content-Type": "application/json"})
        result = client.getresponse()
        if result.status != 200:
            raise Problem("offline", "Studio session is no longer available.")
        response = parse_object(result.read(), "studio")
    except (OSError, http.client.HTTPException) as exc:
        raise Problem("offline", "Local Studio is not responding. Query state before retrying.") from exc
    finally:
        client.close()
    if not response.get("ok"):
        err = response.get("error", {})
        raise Problem(err.pop("code", "studio_error"), err.pop("message", "Studio error"), **err)
    return response


def operation(args, target):
    if args.action == "op" or args.action == "project":
        if args.request:
            request = load_data(args.request)
        else:
            request = {"v": 1, "op": args.op, "args": load_data(args.args) if args.args else {}}
        if args.base is not None:
            request.setdefault("base", args.base)
        if getattr(args, "out", None) is not None:
            if request.get("op") not in (*FRAME_READS, "terrain.sculpt"):
                raise Problem(
                    "bad_request",
                    "Use --out with actor.run, cloth.sample, lighting.compare, material.compare, pixel, terrain.sculpt or terrain.view.",
                )
            if args.out.suffix.lower() != ".png" or args.out.exists() or linked(args.out):
                raise Problem("bad_output", "Choose a new PNG file.")
            request.pop("responseFields", None)
            options = request.setdefault("args", {})
            default = {"actor.run": True, "cloth.sample": True, "pixel": "frame"}.get(request["op"], "pair")
            if request["op"] == "terrain.sculpt" and isinstance(options, dict):
                options["preview"] = True
            elif request["op"] == "terrain.view" and isinstance(options, dict):
                if "point" in options or options.get("release"):
                    raise Problem("bad_request", "A terrain.view pick or release does not render an image.")
            elif not isinstance(options, dict) or options.setdefault("image", default) in (False, "none"):
                raise Problem("bad_request", "Choose a rendered image for --out.")
    else:
        fields = {"state": {"full": getattr(args, "full", False)}, "capture": {"view": getattr(args, "view", "")}}
        request = {"v": 1, "op": args.action, "args": fields.get(args.action, {})}
    request.setdefault("session", target["session"])
    request.setdefault("copy", getattr(args, "copy", None) or target["copy"])
    return request


def session_record(file):
    """Ignore records from a terminated server, even if its old port was reused."""
    if (not re.fullmatch("[0-9a-f]{24}", file.stem) or linked(file.parent)
            or not file.is_file() or linked(file)):
        raise Problem("no_session", "Select a running session with collaboration enabled.")
    record = read_object(file)
    if record.get("session") != file.stem or not isinstance(record.get("copy"), str):
        raise Problem("invalid_session", "Unexpected local session record.")
    if sys.platform == "win32":
        from toolchain.sessions.live import alive
        if not alive(record.get("pid")):
            raise Problem("no_session", "The Studio session has ended.")
    return record


def dispatch(args, emit):
    if args.action in ("open", "project"):
        try:
            from apps.studio.service import start
            from apps.studio.session import Session
        except ModuleNotFoundError as exc:
            raise Problem("studio_not_installed", "Install the matching Studio component in apps/studio.") from exc
        if args.action == "open":
            return start(args, emit)
        model = Session(Project.load(args.project))
        target = model.state()
        request = operation(args, target)
        request.setdefault("base", 0)
        if request.get("op") in FRAME_READS:
            from apps.studio.paused_view import offline

            result = offline(model, request, args)
        else:
            if (
                getattr(args, "no_build", False)
                or getattr(args, "build_dir", None)
                or getattr(args, "jobs", None) is not None
            ):
                raise Problem(
                    "bad_request",
                    "Player build options require actor.run, cloth.sample, lighting.compare, material.compare, pixel or terrain.view.",
                )
            result = model.request(request, fields=args.select)
    else:
        registry = session_registry()
        if args.action == "sessions":
            items = []
            files = () if linked(registry) else sorted(registry.glob("*.json"))
            for file in files:
                try:
                    record = session_record(file)
                    result = send(record, {"v": 1, "session": record["session"], "copy": record["copy"],
                                           "op": "state"}, timeout=2)
                    if result.get("session") == file.stem and result["collaborate"]:
                        items.append({k: result[k] for k in ("session", "project", "title", "copy", "path",
                                                              "revision", "connected", "dirty")})
                except (KeyError, OSError, Problem):
                    continue
            return {"v": 1, "sessions": items}
        if not re.fullmatch("[0-9a-f]{24}", args.session):
            raise Problem("no_session", "Select a running session with collaboration enabled.")
        target = session_record(registry / (args.session + ".json"))
        request = operation(args, target)
        if getattr(args, "select", None) and not getattr(args, "out", None):
            request["responseFields"] = args.select
        result = send(target, request, 1200 if args.action == "op" else 25)
        if getattr(args, "select", None) and result.get("projected") is True:
            return {"v": 1, "selected": result["selected"]}
        if args.action == "capture":
            capture = result.pop("result")
            raw = base64.b64decode(capture["png"].split(",", 1)[1], validate=True)
            width, height = png_size(raw)
            if args.out.exists() or args.out.suffix.lower() != ".png":
                raise Problem("bad_output", "Use a new PNG file.")
            install_bytes(args.out.resolve(), raw)
            result.update(file=str(args.out.resolve()), width=width, height=height)
            if capture.get("cells") is not None:
                result["cells"] = capture["cells"]
            if args.view == "collision":
                result["source"] = {k: capture.get(k) for k in ("scene", "frame", "generation", "ticks", "camera3d")}
                result.update(markers=capture["markers"], markerCount=capture["markerCount"])
    if args.action in ("op", "project") and getattr(args, "out", None):
        preview = request["op"] == "terrain.sculpt"
        raw = base64.b64decode(result.pop("image" if preview else "png").split(",", 1)[1], validate=True)
        if preview:
            result["imageWidth"], result["imageHeight"] = png_size(raw)
        if tuple(png_size(raw)) != (result["imageWidth"], result["imageHeight"]):
            raise Problem("bad_frame", "Mismatched preview size.")
        try:
            install_bytes(args.out.resolve(), raw)
        except FileExistsError as exc:
            raise Problem("bad_output", "Choose a new PNG file.") from exc
        result["file"] = str(args.out.resolve())
    if getattr(args, "select", None):
        return {"v": 1, "selected": {p: lookup(result, p) for p in args.select}}
    return {"v": 1, **result}
