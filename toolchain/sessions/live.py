"""Opt-in, file-based live control of a local Windows game. No listening socket."""
from __future__ import annotations
import ctypes
from pathlib import Path
import subprocess
import sys
import time
import uuid

from toolchain.sessions import live_status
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
    sub.add_argument("--op",action="append",help="JSON operation, repeatable. For example '{\"op\":\"step\",\"frames\":1}'")
    sub.add_argument("--script",help="Batch of steps, or - for stdin. No implicit reset.")
    sub.add_argument("--select",action="append",metavar="POINTER",help="Output only selected fields from final")
    sub.add_argument("--timeout",type=float,default=30)
    sub.add_argument("--close",action="store_true",help="Close cleanly after all commands")
    register_trace(sub)


def alive(pid):
    if not isinstance(pid,int) or not 0<pid<2**32:
        return False
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    process=kernel.OpenProcess(0x100000,False,pid)
    if not process:
        return False
    try:
        return kernel.WaitForSingleObject(ctypes.c_void_p(process),0)==258
    finally:
        kernel.CloseHandle(ctypes.c_void_p(process))


def read_reply(path:Path,deadline:float):
    # On NTFS a newly renamed answer may already be visible to directory scans
    # while its writer's rename handle still prevents the first open.
    while True:
        try:
            return parse_object(path.read_bytes(),str(path))
        except PermissionError as exc:
            if time.monotonic()>=deadline:
                raise Problem("live_busy","Player reply was locked until timeout.",file=str(path)) from exc
            time.sleep(.01)


def wait_for(folder:Path,path:Path,deadline:float,pid:int):
    while True:
        if path.exists():
            return read_reply(path,deadline)
        failed=folder/"failed.json"
        if failed.is_file():
            # Startup failure is written directly just before the child exits.
            while alive(pid) and time.monotonic()<deadline:
                time.sleep(.01)
            raise Problem("player_error","The live player reported an error.",**read_reply(failed,deadline))
        if (folder/"stopped.json").exists() or not alive(pid):
            if path.exists():
                return read_reply(path,deadline)
            raise Problem("stopped","Player exited before replying.",pid=pid)
        if time.monotonic()>deadline:
            raise Problem("live_timeout","No reply before timeout. An accepted operation may still complete.",pid=pid)
        time.sleep(.02)


def request_for(args,project):
    steps=[]
    data={}
    if args.script:
        data=parse_object(sys.stdin.buffer.read(),"stdin") if args.script=="-" else read_object(project.script(args.script))
        if not isinstance(data,dict) or not isinstance(data.get("steps"),list) or "scene" in data or "seed" in data:
            raise Problem("bad_request","Live scripts accept a steps array. Change scene with the scene operation.")
        steps.extend(data["steps"])
    steps.extend(parse_object(raw,"--op") for raw in args.op or [])
    if not steps:
        steps.append({"op":"inspect"})
    checked=[s for s in steps if not isinstance(s,dict) or s.get("op")!="inspect"]
    options=diagnostics(args,data)
    validate_replay(project,{"steps":checked,**options},"live")
    if args.close:
        steps.append({"op":"quit"})
    return {"steps":steps,**options}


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
        folder.mkdir(parents=True)
        command=[str(binary/(project.id+".exe")),"--project",str(project.path),
                 "--engine",str(ROOT/"engine"),"--control-dir",str(folder)]
        if args.hidden:
            command.append("--hidden")
        if args.paused:
            command.append("--paused")
        recording=recording_path(args.record) if args.record else None
        if recording:
            command.extend(["--record",recording])
        with (folder/"player.log").open("wb") as log:
            proc=subprocess.Popen(command,cwd=binary,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
        record={"session":token,"pid":proc.pid}
        if recording:
            record["recording"]=recording
        write_json(current, live_status.registration(project, directory, args.dev, record))
        wait_for(folder,folder/"ready.json",deadline,proc.pid)
    folder=sessions/token
    request=uuid.uuid4().hex
    pending=folder/(request+".writing")
    write_json(pending,batch)
    pending.replace(folder/(request+".request"))
    response=folder/(request+".response")
    result=wait_for(folder,response,deadline,record["pid"])
    response.unlink()
    result.update(record,project=project.id)
    if args.close:
        if not result.get("ok") and result.get("final", {}).get("running"):
            # Batch processing stops at the first rejected command, before quit.
            key = uuid.uuid4().hex
            pending = folder / (key + ".writing")
            write_json(pending, {"op":"quit"})
            pending.replace(folder / (key + ".request"))
            reply = folder / (key + ".response")
            wait_for(folder, reply, deadline, record["pid"])
            reply.unlink()
        result["released"]=wait_for(folder,folder/"stopped.json",deadline,record["pid"])
        # Ensure a build launched immediately after --close can replace the executable.
        while alive(record["pid"]):
            if time.monotonic()>=deadline:
                raise Problem("live_timeout","Player released resources but has not exited yet.",pid=record["pid"])
            time.sleep(.01)
    if args.select and result.get("ok"):
        state=result.pop("final")
        result["selected"]={k:lookup(state,k) for k in args.select}
    elif "trace" in result or "audioEvents" in result:
        result.pop("final",None)
    return result
