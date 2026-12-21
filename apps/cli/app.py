"""One JSON document on stdout for every command, including failures."""

from __future__ import annotations

import argparse
from importlib import import_module
import json
import os
import sys

from apps.cli import create
from toolchain.projects.project import VERSION, WINDOWS_RENDERERS, Problem, scratch_dir


# Preserve command discovery order while avoiding unrelated tool imports on
# short requests. Only this fixed registry can supply a module name.
_MODULES = {
    "guide": "apps.cli.guide",
    "paths": "toolchain.workspace.locations",
    "live": "toolchain.sessions.live",
    "asset": "toolchain.assets.art",
    "patch": "toolchain.build.patch",
    "compare": "toolchain.inspection.compare",
    "feedback": "toolchain.inspection.feedback",
    "studio": "apps.cli.studio",
    "hub": "apps.cli.hub",
    "session": "toolchain.sessions.sessions",
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("usage", f"{self.prog}: {message}")


def _integer(minimum, maximum=2**31-1):
    def convert(text):
        value = int(text)
        if not minimum <= value <= maximum:
            raise argparse.ArgumentTypeError(f"expected {minimum}..{maximum}")
        return value
    return convert


def parser(active=None):
    cli = Parser(prog="ifscape", description=f"Ifscape Engine {VERSION} · 若境引擎", allow_abbrev=False)
    cli.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    cli.add_argument("--json", action="store_true", help="compact JSON and quiet build logs")
    commands = cli.add_subparsers(dest="command", required=True)

    def command(name, message):
        sub = commands.add_parser(name, help=message, description=message, allow_abbrev=False)
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="compact JSON")
        return sub

    if active in _MODULES:
        import_module(_MODULES[active]).register(command)
        return cli

    descriptions = {
        "validate": "Validate files, assets, scenes, references and scripts without running game code",
        "build": "Build the selected game and its runtime assets",
        "bake": "Capture a filtered .ibl probe or a native .irradiance diffuse field",
        "run": "Play a game interactively, or run a bounded script with --script or --frames",
        "inspect": "Read the game state at frame zero or after scripted input",
        "study": "Review replay moments as a contact sheet, a compact index and an offline A/B viewer",
        "timing": "Measure a key press a few ticks earlier and later in independent input-only trials",
        "test": "Execute a replay or all tests/*.json, with a fresh runtime per case",
        "screenshot": "Capture the actual framebuffer as a PNG",
        "benchmark": "Measure fixed updates or rendered frames after a warmup",
        "package": "Stage a standalone player directory or ZIP with SHA-256 inventory",
    }
    full = active not in descriptions and active not in ("new", "serve", "list")
    if full:
        for module in _MODULES.values():
            import_module(module).register(command)
    preview = command("serve", "Preview a packaged static site locally without building")
    preview.add_argument("directory", help="trusted game folder containing index.html")
    preview.add_argument("--no-open", action="store_true", help="print the URL without launching a browser")
    preview.add_argument(
        "--persistent", action="store_true", help="keep hosting the original static files until Ctrl+C"
    )
    preview.add_argument("--port", type=_integer(0, 65535), default=8174, help="loopback port, 0 chooses a free port")
    preview.add_argument("--serve-seconds", type=_integer(1), help="stop hosting after N seconds")
    command("list", "List games in the engine checkout")
    new = command("new", "Create an independent game from an installed starter or a selected project")
    new.add_argument("target", help="id, ./relative/path or absolute path to a new directory")
    create.options(new)
    new.add_argument("--title", help="game title, including Unicode")
    for name, description in descriptions.items():
        if not full and active != name:
            continue
        sub = command(name, description)
        sub.add_argument("directory", nargs="?", metavar="PROJECT", help="game id or directory, defaults to cwd")
        sub.add_argument("--project", help="alternative to positional PROJECT")
        if name == "validate":
            continue
        if name=="bake":
            sub.set_defaults(platform="windows")
        else:
            sub.add_argument("--platform", "-p", choices=("windows", "web"), default="windows")
        profile = sub.add_mutually_exclusive_group()
        profile.add_argument("--dev", action="store_true", help="Use a separate player with in-game playtest tools")
        if name == "build":
            profile.add_argument("--release", action="store_true", help="Build a standalone game without test controls")
        if name == "package":
            profile.add_argument("--test-host", action="store_true", help="Explicit automation build for local tests only")
        sub.add_argument("--build-dir", help="explicit build directory for this combination of project and platform")
        sub.add_argument("--jobs", "-j", type=_integer(1), help="number of parallel compiler jobs")
        mode = sub.add_mutually_exclusive_group()
        mode.add_argument("--clean", action="store_true", help="ask the build tool for a clean rebuild")
        mode.add_argument("--no-build", action="store_true", help="reuse an existing build for this project")
        if name == "build":
            sub.add_argument("--tests", action="store_true", help="also compile and run the native core tests")
            continue
        if name == "package":
            sub.add_argument("--dest", default=None, help="parent directory for local releases")
            sub.add_argument(
                "--imports",
                action="append",
                metavar="art/imports.json",
                help="require a current FBX import set and matching shared lock before publishing (repeatable)",
            )
            output = sub.add_mutually_exclusive_group()
            output.add_argument(
                "--zip-only", action="store_true", help="write the ZIP and manifest without an expanded copy"
            )
            output.add_argument(
                "--directory-only",
                action="store_true",
                help="stage a Windows player and manifest without a ZIP (requires --dest)",
            )
            continue
        if name == "timing":
            sub.add_argument("--script", required=True, help="replay to take inputs from, or - for stdin")
            sub.add_argument("--key", required=True, help="exact keyboard name, e.g. SPACE")
            sub.add_argument("--press", type=_integer(1), default=1, help="which press of this key (1-based)")
            sub.add_argument("--early", type=_integer(0, 12), default=2, help="how far to shift earlier, in ticks")
            sub.add_argument("--late", type=_integer(0, 12), default=2, help="how far to shift later, in ticks")
            sub.add_argument("--at", type=_integer(1), required=True, help="observe every variant after this tick")
            sub.add_argument("--select", action="append", required=True, metavar="POINTER", help="field to compare")
            sub.add_argument("--set", dest="settings", action="append", default=[], metavar="/config/KEY=JSON")
            sub.add_argument("--report", help="output .json table of observations")
            sub.add_argument("--out", help="also export replay inputs for each variant to this directory")
            sub.add_argument("--timeout", type=_integer(1), default=120, help="timeout in seconds per trial")
            sub.set_defaults(frames=None, seed=None, scene=None)
            continue
        if name == "run":
            sub.add_argument("--feedback", metavar="FILE", help="Open a local .iffeedback.json in the Windows development player")
            sub.add_argument("--record", metavar="NEW.json", help="Record interactive Windows game inputs with isolated saves")
            sub.add_argument("--detach", action="store_true", help="launch the interactive Windows game and return its pid")
            sub.add_argument("--no-open", action="store_true", help="serve Web locally without opening a browser")
            sub.add_argument("--persistent", action="store_true", help="keep serving original Web files until Ctrl+C")
            sub.add_argument("--port", type=_integer(0, 65535), default=0, help="Web loopback port, 0 chooses a free port")
            sub.add_argument("--serve-seconds", type=_integer(1), help="stop interactive Web hosting after N seconds")
        if name == "inspect":
            sub.add_argument(
                "--nav-out",
                metavar="FILE.nav.json",
                help="bake 3D navigation into a new project asset at the last frame or navBake3D step",
            )
            sub.add_argument("--select", action="append", metavar="POINTER", help="only print this JSON Pointer, repeatable")
            sub.add_argument("--pace", metavar="FIRST:LAST[@HZ]",
                             help="time 1-based replay ticks with muted audio monitoring (optional Windows draw rate)")
            sub.add_argument("--mix-audio", action="store_true",
                             help="measure unclamped stereo peaks and clipping at 48 kHz without playback (Windows)")
            sub.add_argument("--capture-at", metavar="TICKS", action="append",
                             help="capture game pixels at comma-separated ticks, starting at 0")
            sub.add_argument("--snapshot-at", metavar="TICKS", action="append",
                             help="snapshot state at comma-separated ticks, starting at 0")
            sub.add_argument("--until", type=_integer(0, 2**31-1), metavar="TICK",
                             help="inspect only a prefix, immediately after this tick, before following commands")
            from toolchain.inspection.replay import register_trace

            register_trace(sub)
        if name == "screenshot":
            sub.add_argument("--name", default="capture", help="capture basename when --out is a directory")
        if name in ("inspect", "study", "screenshot"):
            sub.add_argument(
                "--history",
                type=_integer(1, 32),
                metavar="N",
                help="draw up to N preceding ticks for temporal effects before each Windows capture",
            )
        if name in ("run", "inspect", "benchmark", "screenshot", "test", "study", "bake"):
            sub.add_argument(
                "--renderer",
                choices=WINDOWS_RENDERERS,
                help="Windows renderer for this run (auto prefers Direct3D 12 on discrete DXR hardware)",
            )
        if name == "benchmark":
            sub.add_argument("--warmup", type=_integer(0), default=60, help="warmup frames before measurement")
            sub.add_argument(
                "--profile", action="store_true", help="measure Windows CPU and GPU phases, implies --render"
            )
            sub.add_argument(
                "--timeline", metavar="NEW.html", help="offline interactive frame profile, implies --profile"
            )
            sub.add_argument(
                "--budget-ms", type=float, help="fail above a frame time P95 budget in ms, implies --profile"
            )
        sub.add_argument("--script", help="JSON replay path (also searched in project and tests/) or - for stdin")
        sub.add_argument("--seed", type=_integer(0, 2**32 - 1), help="override the uint32 seed")
        sub.add_argument("--scene", help="scene name or path such as scenes/main.json")
        sub.add_argument("--set", dest="settings", action="append", default=[], metavar="POINTER=JSON",
                         help="set an initial /config/... or /state/... value, repeatable")
        sub.add_argument("--frames", "--frame", type=_integer(1 if name == "benchmark" else 0),
                         default=600 if name == "benchmark" else None,
                         help="extra fixed updates following the replay, or measured frames for benchmark")
        if name == "bake":
            centre = sub.add_mutually_exclusive_group(required=True)
            centre.add_argument("--at", type=float, nargs=3, metavar=("X","Y","Z"), help="world position in metres")
            centre.add_argument("--anchor", help="use the position and orientation of this entity")
            sub.add_argument("--exclude", action="append", default=[], help="omit this entity and its children, repeatable")
            sub.add_argument(
                "--grid",
                type=_integer(1, 128),
                nargs=3,
                metavar=("NX", "NY", "NZ"),
                help="native GL 4.3 diffuse field, up to 8192 points, first point at --at",
            )
            sub.add_argument(
                "--spacing",
                type=float,
                nargs=3,
                metavar=("DX", "DY", "DZ"),
                help="distance between field points on each world axis in metres",
            )
            sub.add_argument("--bounces", type=_integer(1, 4), help="diffuse capture passes for --grid (default 1)")
            sub.add_argument(
                "--size", type=int, help="cube size 16..512 (default 128), or 16, 32, 64 for --grid (default 16)"
            )
            sub.add_argument("--samples", type=_integer(16, 4096), help="GGX samples per .ibl texel (default 192)")
            sub.add_argument("--exposure", type=float, default=0, help="additional exposure in stops")
            sub.add_argument("--out", "-o", required=True, help="new .ibl or .irradiance path inside project assets/")
            sub.add_argument("--preview", help="new PNG path for a panorama or horizontal field slices")
            sub.add_argument("--timeout", type=_integer(1), default=120, help="timeout for Windows capture in seconds")
            continue
        if name == "study":
            sub.add_argument(
                "--surfaces",
                action="store_true",
                help="inspect visible 3D surfaces and linear lighting in the Windows D3D12 dev player",
            )
            sub.add_argument(
                "--pixel",
                nargs=2,
                type=_integer(0),
                action="append",
                metavar=("X", "Y"),
                help="sample a game pixel from top left (Windows D3D12 dev), repeat up to 16 times",
            )
            sub.add_argument(
                "--at",
                action="append",
                metavar="TICKS",
                help="comma-separated replay ticks from 0 or start:end:stride, at most 16 in total",
            )
            sub.add_argument(
                "--mark", action="append", metavar="TICK=NOTE", help="include and label a moment, repeatable"
            )
            sub.add_argument(
                "--event", metavar="TYPE", help="locate a posted event in a preliminary replay and sample around it"
            )
            sub.add_argument(
                "--occurrence",
                type=_integer(1),
                metavar="N",
                help="which occurrence of --event to locate, starting at 1",
            )
            sub.add_argument(
                "--around",
                type=_integer(0),
                metavar="N",
                help="also sample N ticks before and after --event (default 12)",
            )
            sub.add_argument(
                "--select",
                action="append",
                metavar="POINTER",
                help="track a field at each moment, e.g. /state/phase, repeatable",
            )
            sub.add_argument(
                "--entity",
                action="append",
                metavar="ID",
                help="track an entity's world and screen coordinates, repeatable",
            )
            sub.add_argument(
                "--until", type=_integer(0), metavar="TICK", help="stop immediately after this tick and include it"
            )
            sub.add_argument(
                "--against", metavar="FOLDER", help="compare with a previous study of the same inputs and project"
            )
            sub.add_argument("--wav", action="store_true", help="listen to the rendered 48 kHz stereo mix (Windows)")
            sub.add_argument("--out", "-o", help="new output directory (default: unique folder under reports)")
            sub.add_argument("--timeout", type=_integer(1), default=120, help="timeout in seconds per replay")
            continue
        rendering = sub.add_mutually_exclusive_group()
        rendering.add_argument("--render", action="store_true", help="request the graphics host and rendered benchmarks")
        if name != "screenshot":
            rendering.add_argument("--headless", action="store_true", help="reject rendering operations")
        else:
            sub.set_defaults(headless=False)
        sub.add_argument("--out", "-o", help="capture directory, or a PNG filename for screenshot")
        sub.add_argument("--report", help="path for full JSON report")
        sub.add_argument("--timeout", type=_integer(1), default=120, help="replay timeout in seconds")
    return cli


def _parse(argv):
    # --json is the only non-terminating option before a command. Keep the
    # original argv intact. Global help, unknown options, names and future
    # flags all use the full parser, including its ordinary error suggestions.
    active = next((arg for arg in argv if arg != "--json"), None)
    return parser(active).parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    compact = "--json" in argv
    command = next((arg for arg in argv if not arg.startswith("-")), None)

    def emit(result):
        if command == "studio":
            result.setdefault("v", 1)
            if not compact and result.get("action") == "open" and sys.stdout.isatty():
                print(("已打开工作台，" if result["opened"] else "") + "本次会话地址  " + result["url"],
                      flush=True)
                return
        print(json.dumps({"ok": True, "command": command, **result}, ensure_ascii=False, allow_nan=False,
                         indent=None if compact else 2, separators=(",", ":") if compact else None), flush=True)

    try:
        args = _parse(argv)
        module = import_module(_MODULES[args.command]) if args.command in _MODULES else None
        if args.command == "new":
            emit(create.create(args))
            return 0
        if args.command in ("paths", "hub", "guide", "patch"):
            result = module.dispatch(args)
            emit(result)
            return 0 if result.get("ok", True) else 1
        path = str(scratch_dir())
        os.environ.update(TEMP=path, TMP=path, TMPDIR=path)
        if args.command == "studio":
            result = module.dispatch(args, emit)
        elif args.command == "live":
            result = module.control(args)
        elif module:
            result = module.dispatch(args)
        else:
            from apps.cli.commands import dispatch

            result = dispatch(args, emit)
        if result is not None:
            emit(result)
            return 0 if result.get("ok", True) else 1
        return 0
    except Problem as exc:
        emit({"ok": False, "error": {"code": exc.code, "message": str(exc), **exc.details}})
        return 2 if exc.code == "usage" else 1
    except (OSError, ValueError, RecursionError) as exc:
        emit({"ok": False, "error": {"code": "io_or_data", "message": str(exc)}})
        return 1
    except KeyboardInterrupt:
        emit({"ok": False, "error": {"code": "cancelled", "message": "Interrupted."}})
        return 130
