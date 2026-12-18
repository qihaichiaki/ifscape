"""Reproducible CLI handoff for two synthetic requests on known project copies. Never edits an input project."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import time
import tempfile

from browser import cli, require, write_json
from fixtures import copy_game
from toolchain.build.identity import identify, fingerprint
from toolchain.projects.project import Project


def offer(game, dest, opinion):
    proposal = copy_game(game.path,dest)
    script = proposal.path/"assets/scripts/main.lua"
    raw = script.read_bytes()
    if game.id == "skyway" and "第一阵顺风缩短到 18 步" in opinion:
        before = b"s.boost, s.lastWind = rules.boostTicks, id"
        after = (b'local first = id == "wind1" and ring.uses == 0\n'
                 b'            s.boost, s.lastWind = first and 18 or rules.boostTicks, id')
        note = "仅首环第一次触发时给 18 步顺风。按住右方向键，比较抵达灯塔港的时间、信件和提示音。"
    elif game.id == "ashpass" and "眼缝多停 5 步" in opinion:
        before, after = b".48*ease(77,86,age)", b".48*ease(82,86,age)"
        note = "第二次睁眼延后 5 步，仍在钟后第 86 步全开。请慢放比较眼缝与低吼，再走远靠近。"
    else:
        raise AssertionError("This fixture only answers its own simulated requests")
    require(raw.count(before)==1 and opinion.startswith("模拟意见"), "Unexpected input text or game version")
    script.write_bytes(raw.replace(before,after))
    return note


def other_rings(args,platform):
    def key(name,down):
        return {"op":"key","key":name,"down":down}

    def steps(n):
        return {"op":"advance","frames":n}

    def check(path,value):
        return {"op":"assert","path":path,"eq":value}

    # Auto-steer to the first ring centre, wait out recharge, then re-enter.
    # After reset follow a different route directly to the moved second ring.
    trace = [{"op":"mouse","button":"LEFT","x":344,"y":360,"down":True},steps(1),
             {"op":"mouse","button":"LEFT","x":344,"y":360,"down":False},steps(199),
             check("/state/entities/wind1/ready",True), key("LEFT",True),steps(24),key("LEFT",False),
             key("RIGHT",True),steps(12),key("RIGHT",False),check("/state/entities/wind1/uses",2),
             check("/state/boost",75), {"op":"reset"},key("UP",True),steps(40),key("UP",False),
             key("RIGHT",True),steps(140),key("RIGHT",False),check("/state/entities/wind2/uses",1),
             check("/entities/wind2/position/0",758),check("/state/boost",75)]
    with tempfile.TemporaryDirectory(dir=args.dest.parent) as folder:
        path=Path(folder)/"other-rings.json"
        write_json(path,{"steps":trace})
        for project in (args.project,args.dest):
            result=cli("inspect", project, "--script",path,"-p",platform,"--no-build","--out",Path(folder)/"out",
                       "--select","/state/boost")
            require(result["ok"],"Unexpected changes to unrequested wind behavior")
    return {"assertions":6,"projects":2,"secondPassBoost":75,"movedWindBoost":75}


def measure(args):
    began=time.perf_counter()
    game=Project.load(args.project)
    require(fingerprint(identify(game))==args.version,"Handed-off content changed")
    summary=cli("feedback","show",args.ref)
    iv=summary["interval"]
    require(summary["project"]==game.id and len(iv["edits"])==1 and iv["views"],"Missing editing context")
    flat=game.id=="skyway"
    chosen="wind1" if flat else "eyes"
    choice=next(m for m in iv["markers"] if m.get("choice")==chosen)
    edit=iv["edits"][0]
    require(edit["path"]==("/entities/wind2/position" if flat else "/config/ringCm") and
            edit["value"]==([758,200,0] if flat else 1705), edit)
    view=iv["views"][choice["view"]]
    require(view["origin"]=="game" and view["tick"]==choice["tick"],view)
    require(summary["note"].startswith("模拟意见"), "Only synthetic requests can be used")
    record={"id":summary["id"],"version":args.version,"edits":iv["edits"],"events":iv["events"],
            "choice":chosen,"view":view,"range":[iv["start"],iv["focus"],iv["end"]],"note":summary["note"]}
    full=cli("feedback","show",args.ref,"--select","/inputEvents","--select","/versions")
    record["edges"]=full["selected"]["/inputEvents"]
    require(fingerprint(full["selected"]["/versions"])==args.version, "Wrong version for the original")
    original=cli("feedback","replay",args.ref,"--project",game.path,"--tick",iv["focus"],"--select","/input")
    require(original["originalVerified"],"Original not verified")
    t=time.perf_counter()
    record["readAndReproduceMs"]=round((t-began)*1000,2)
    record["compareMs"]={}
    reused=args.reuse and args.dest.exists()
    if reused:
        receipt=cli("feedback","show",args.ref)
        require(receipt.get("revisionId") and receipt["status"]=="proposed","Need a pending simulated proposal")
    else:
        note=offer(game,args.dest,summary["note"])
        receipt=cli("feedback","propose",args.ref,"--project",args.dest,"--note",note)
        require(not receipt["originalVerified"] and receipt["versionChanged"],"Do not infer verification from proposal")
    record["reusedProposal"]=reused
    if not reused:
        record["proposalSeconds"]=round(time.perf_counter()-t,3)
    record["revision"]=receipt["revisionId"]
    record["sha256"]=hashlib.sha256(Path(receipt["file"]).read_bytes()).hexdigest()
    record["otherRings"]={}
    write_json(args.reports/"handoff.json",record)
    print("CLI received",game.id,chosen,iv["focus"],"proposal",receipt["revisionId"],flush=True)
    event=("/state/delivered",0) if flat else ("/state/entities/eyes/aperture",520)
    times=[75,76,94,95,102,110,115,116,270] if flat else [360,361,437,438,441,443,446,572,581,695,731,1191]
    select=["/input/keys",event[0]]
    if flat:
        select += ["/state/gold","/entities/pilot/position/0","/state/entities/wind1/uses",
                   "/state/entities/wind2/uses","/entities/wind2/position/0"]
    else:
        select += ["/entities/head/mesh/time","/state/entities/eyes/blinks","/state/entities/head/responses",
                   "/camera3d/eye","/config/ringCm"]
    for platform in ("windows","web"):
        t=time.perf_counter()
        result=cli("feedback","compare",args.ref,"--project",game.path,"--proposal",args.dest,"-p",platform,
                   "--event",event[0],"--above",event[1],
                   *(arg for item in times for arg in ("--at",item)),
                   *(arg for p in select for arg in ("--select",p)))
        write_json(args.reports/("compare-"+platform+".json"),result)
        require(result["originalVerified"] and result["proposalVerified"] and result["status"]=="proposed", result)
        record["fileChanges"]=result["files"]
        require([row["path"] for row in result["files"]]==["assets/scripts/main.lua"],result["files"])
        row=result["window"]
        require(row["changedTicks"] and result["event"]["available"],row)
        poses={item["tick"]:item["selected"] for item in result["moments"]}
        if flat:
            record["otherRings"][platform]=other_rings(args,platform)
            require(result["event"]["original"]==102 and result["event"]["proposal"]==110, result["event"])
            require(poses[115]["/state/gold"]==[1,0] and poses[75]["/input/keys"]==[["RIGHT"],["RIGHT"]] and
                    poses[115]["/input/keys"]==[["DOWN"],["DOWN"]] and poses[116]["/input/keys"]==[[],[]],
                    "Wrong delivery or lost input edges")
            require(not result["audio"]["comparison"]["ok"] and
                    any(e.get("file","").endswith("post.wav") for e in result["audio"]["proposal"]),"Missing post chime")
        else:
            require(row["sameAtEnd"] and result["last"]["ok"] and result["event"]["deltaTicks"]==5, result["event"])
            require(not any("camera" in key for key in row["paths"]) and
                    all(poses[t]["/camera3d/eye"][0]==poses[t]["/camera3d/eye"][1] for t in poses), "Camera moved")
            require(poses[1191]["/state/entities/eyes/blinks"][0]>=2 and
                    poses[1191]["/state/entities/head/responses"]==[1,1],poses[1191])
            require(poses[360]["/input/keys"]==[["E"],["E"]] and poses[361]["/input/keys"]==[[],[]], "Bell edge lost")
            require(result["audio"]["comparison"]["ok"] and
                    [Path(e["file"]).stem for e in result["audio"]["original"] if "file" in e]==["bell","wake","breath"],
                    result["audio"])
        record["compareMs"][platform]=round((time.perf_counter()-t)*1000,2)
        print(game.id,platform,row["ranges"],result["event"],round(time.perf_counter()-t,3),flush=True)
    write_json(args.reports/"handoff.json",record)
    require(fingerprint(identify(game))==args.version, "The editor's original was changed by the worker")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project")
    p.add_argument("version")
    p.add_argument("ref")
    p.add_argument("--dest",type=Path,required=True)
    p.add_argument("--reports",type=Path,required=True)
    p.add_argument("--reuse",action="store_true")
    measure(p.parse_args())
