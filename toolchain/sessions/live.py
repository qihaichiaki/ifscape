"""Opt-in, file-based live control of a local Windows game. No listening socket."""
from __future__ import annotations
from pathlib import Path
import sys
import time
import uuid

from toolchain.sessions import live_status
from toolchain.sessions.player import WindowsPlayer, alive, read_reply as read_reply, wait_for as wait_for
from toolchain.workspace import workspace
from toolchain.projects.project import Project, Problem, ROOT, build, check_id, parse_object, read_object, recording_path, write_json
from toolchain.inspection.replay import diagnostics, lookup, register_trace, validate_replay


def register(command):
    sub=command("live","Inspect or advance one running Windows player. Use --start to open it.")
    sub.add_argument("directory",metavar="PROJECT")
    sub.add_argument("--build-dir")
    sub.add_argument("--dev",action="store_true",help="Use a development player with in-game feedback")
    sub.add_argument("--start",action="store_true",help="Create a new local player with isolated saves")
    sub.add_argument("--hidden",action="store_true",help="Start with a hidden GLFW window")
    sub.add_argument("--paused",action="store_true",help="Start at frame zero and wait for control operations")
    sub.add_argument("--record",metavar="NEW.json",help="Save consumed game inputs on exit")
    sub.add_argument("--no-build",action="store_true",help="Reuse an existing build when starting")
    sub.add_argument(
        "--op",
        action="append",
        help='JSON operation, repeatable. For example \'{"op":"step","frames":1}\'. With --dev, send one session action: describe, status, hold, seek, observe or resume.',
    )
    sub.add_argument("--script",help="Batch of steps, or - for stdin. No implicit reset.")
    sub.add_argument("--select",action="append",metavar="POINTER",help="Output only selected fields from final")
    sub.add_argument("--timeout",type=float,default=30)
    sub.add_argument("--close",action="store_true",help="Close cleanly after all commands")
    register_trace(sub)


def request_for(args,project):
    steps=[]
    data={}
    if args.script:
        data=parse_object(sys.stdin.buffer.read(),"stdin") if args.script=="-" else read_object(project.script(args.script))
        if data.get("op") == "session":
            if args.op:
                raise Problem("bad_request", "Send a single session action separately from other steps.")
            return session_request(args, project, data)
        if not isinstance(data,dict) or not isinstance(data.get("steps"),list) or "scene" in data or "seed" in data:
            raise Problem("bad_request","Live scripts accept a steps array. Change scene with the scene operation.")
        steps.extend(data["steps"])
    steps.extend(parse_object(raw,"--op") for raw in args.op or [])
    if len(steps) == 1 and isinstance(steps[0], dict) and steps[0].get("op") == "session":
        return session_request(args, project, steps[0])
    if not steps:
        steps.append({"op":"inspect"})
    checked=[s for s in steps if not isinstance(s,dict) or s.get("op")!="inspect"]
    options=diagnostics(args,data)
    validate_replay(project,{"steps":checked,**options},"live")
    if args.close:
        steps.append({"op":"quit"})
    return {"steps":steps,**options}


def session_request(args, project, command):
    actions = {
        "describe": {"versions"},
        "status": set(),
        "hold": {"closePanel"},
        "seek": {"recording"},
        "resume": {"show", "releaseInput"},
        "observe": {"query", "gameOnly"},
    }
    action = command.get("action")
    if not args.dev or not isinstance(action, str) or action not in actions:
        raise Problem("bad_request", "Choose describe, status, hold, seek, observe or resume with --dev.")
    if command.keys() - {"op", "action"} - actions[action] or diagnostics(args, {}):
        raise Problem("bad_request", "Unexpected fields for this session action.")
    if "versions" in command:
        versions = command["versions"]
        if (
            not isinstance(versions, list)
            or not 1 <= len(versions) <= 16
            or any(type(v) is not int or not 1 <= v <= 65535 for v in versions)
        ):
            raise Problem("bad_request", "Choose one to sixteen positive session protocol versions.")
    for field in ("show", "closePanel", "releaseInput", "gameOnly"):
        if field in command and type(command[field]) is not bool:
            raise Problem("bad_request", f"{field} must be a boolean.")
    if action == "observe" and not isinstance(command.get("query"), dict):
        raise Problem("bad_request", "An observation requires a query object.")
    if command.get("gameOnly") and command["query"]:
        raise Problem("bad_request", "Use an empty query for a game-only frame.")
    if action == "seek":
        recording = command.get("recording")
        if not isinstance(recording, dict) or "initial" in recording:
            raise Problem("bad_request", "Provide a recording from frame zero.")
        validate_replay(project, recording, "live session")
        if any(
            row["op"] not in ("key", "mouse", "pad", "advance", "clear", "step", "tap") for row in recording["steps"]
        ):
            raise Problem("bad_request", "The recording must contain only replayable inputs.")
    return command


def current_project(args, rules=None):
    """Locate a live player even while game.json is invalid or being replaced."""
    rules = rules or workspace.policy()
    if not args.start:
        source = Project.locate(args.directory, rules=rules)
        candidates = ([rules.guard_project(args.build_dir)] if args.build_dir else
                      live_status.candidates(rules, live_status.build_root(rules)))
        matches = []
        for directory in candidates:
            try:
                owner = read_object(rules.guard_project(directory / ".ifscape-source.json"))
                if (owner.get("platform") != "windows" or not isinstance(owner.get("project"), str)
                        or Path(owner["project"]) != source):
                    continue
                name = check_id(owner.get("id"))
                project = Project(source, {"id":name})
                if directory != project.build_dir("windows", args.build_dir, args.dev):
                    continue
                current = read_object(rules.guard_project(directory / "live/current.json"))
                if alive(current.get("pid")):
                    matches.append(project)
            except (OSError, Problem):
                continue
        if len(matches) > 1:
            raise Problem("ambiguous_live", "Multiple live builds for this project. Specify --build-dir.")
        if matches:
            return matches[0]
    return Project.load(args.directory, rules=rules)


def control(args):
    if sys.platform!="win32":
        raise Problem("unsupported","The live player currently runs on Windows.")
    if args.record and not args.start:
        raise Problem("usage","Use --record only with --start.")
    if not (0<args.timeout<86400) or ((args.hidden or args.paused or args.no_build) and not args.start):
        raise Problem("usage","Check --timeout. Use --hidden, --paused and --no-build only with --start.")
    rules=workspace.policy()
    project=current_project(args,rules)
    batch=request_for(args,project)
    directory=rules.guard_project(project.build_dir("windows",args.build_dir,args.dev))
    sessions=directory/"live"
    current=rules.guard_project(sessions/"current.json")
    record=read_object(current) if current.exists() else {}
    record.pop("diagnostic", None)  # keep the existing live reply format
    token=record.get("session","")
    if not isinstance(token,str) or len(token)!=32 or any(c not in "0123456789abcdef" for c in token):
        token=""
    active=bool(token) and not rules.guard_project(sessions/token/"stopped.json").exists() and alive(record.get("pid"))
    if args.start and active:
        raise Problem("already_open","A player is already running. Omit --start to control it.",pid=record["pid"])
    if not args.start and not active:
        raise Problem("not_open","No live player. Start one using --start.")
    binary=build(project,"windows",directory,clean=False,no_build=not args.start or args.no_build,
                 quiet=args.json,existing_session=not args.start,dev=args.dev)
    deadline=time.monotonic()+args.timeout
    if args.start:
        token=uuid.uuid4().hex
        folder=sessions/token
        recording=recording_path(args.record) if args.record else None
        player = WindowsPlayer.launch(
            binary / (project.id + ".exe"),
            folder,
            project=project.path,
            engine=ROOT / "engine",
            hidden=args.hidden,
            paused=args.paused,
            record=recording,
        )
        record = {"session": token, "pid": player.pid}
        if recording:
            record["recording"]=recording
        write_json(current, live_status.registration(project, directory, args.dev, record))
        player.ready(deadline)
    else:
        player = WindowsPlayer(sessions / token, record["pid"])
    result = player.request(batch, deadline)
    session_action = batch.get("op") == "session"
    if session_action:
        # A session reply already uses session and recording for structured data.
        result.update(connection=record, project=project.id, pid=record["pid"])
    else:
        result.update(record, project=project.id)
    if args.close:
        if session_action or not result.get("ok") and result.get("final", {}).get("running"):
            # Batch processing stops at the first rejected command, before quit.
            player.request({"op": "quit"}, deadline)
        result["released"] = player.released(deadline)
    if args.select and result.get("ok"):
        state = result if session_action else result.pop("final")
        result["selected"]={k:lookup(state,k) for k in args.select}
        if session_action:
            for field in ("recording", "final", "image", "sessionTicks", "sessionScenes"):
                result.pop(field, None)
    elif "trace" in result or "audioEvents" in result:
        result.pop("final",None)
    if "pose" in result.get("trace", {}):
        from toolchain.inspection.pose import summarize

        result["pose"] = summarize(result["trace"])
    elif result.get("ok") and "pose" in batch.get("trace", {}):
        raise Problem("no_pose", "This host has no pose trace support. Rebuild the development player.")
    if "clothFit" in result.get("trace", {}):
        from toolchain.inspection.cloth_fit import summarize

        result["clothFit"] = summarize(result["trace"])
    elif result.get("ok") and "clothFit" in batch.get("trace", {}):
        raise Problem("no_cloth_fit", "Rebuild the development player to measure garment intersections.")
    return result
