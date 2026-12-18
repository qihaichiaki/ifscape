"""Development-only interaction and file handoff, including real native/Web text controls."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from PIL import Image
from tests.support.host import ROOT, require
from tests.regression.data_reload import mean_rgb, patch
from tests.support.package_support import VERSION, PLATFORMS, extract, run, now
from tests.support.playtest_driver import Driver
from toolchain.build.identity import identify
from toolchain.build.package import sha256
from toolchain.projects.project import Project, read_object, write_json, scratch_dir

CASES = {
    "skyway": {"key": "RIGHT", "steps": 62, "entity": "pilot", "point": [504,360],
               "old": "boostTicks = 75", "new": "boostTicks = 18", "field": "delivered", "values": [1,0],
               "note": "风环加速太久了。\n我想自己飞完送往灯塔港的最后一段。",
               "proposal": "把风环加速从 75 步缩到 18 步。最后一段由玩家自己飞。"},
    "tidal": {"key": "1", "steps": 24, "entity": "lotus1", "point": [640,190],
              "old": "source == 1 and target == 5 then return true", "new": "source == 1 and target == 5 then return false",
              "field": "board", "values": [22,6],
              "note": "按 1 时，左边的 5 号莲花先别动。\n只改这条潮渠。",
              "proposal": "1 号不再带动 5 号，反向仍可传潮。第一步后只亮两朵。"},
}
RULES = "assets/scripts/rules.lua"


def cli(*args, expected=None):
    process = subprocess.run([sys.executable, "-B", str(ROOT/"ifscape.py"), *map(str,args), "--json"],
                             capture_output=True, cwd=ROOT, timeout=1500, encoding="utf-8")
    require(len(process.stdout.splitlines()) == 1, (process.stdout[-1000:], process.stderr[-1300:]))
    data = json.loads(process.stdout)
    if expected:
        require(process.returncode == 1 and not data["ok"] and data["error"]["code"]==expected, data)
        require(data["error"].get("reproduced") is False, data)
    else:
        require(not process.returncode and data["ok"], data)
    return data


def build(project, platform, work, dev, jobs):
    command = ["build", project.path, "-p", platform, "--jobs", jobs,
               "--build-dir", work / (platform + ("-dev" if dev else ""))]
    info = cli(*command, *(["--dev"] if dev else []))
    require(info["dev"] is dev, "Wrong variant")
    return Path(info["bin"])


def picture(item):
    return base64.b64decode(item["screenshot"].split(",",1)[1],validate=True)


def probe(driver, frames, key):
    driver.key(key, True)
    held = driver.state()
    require(key in held["input"]["keys"] and held["paused"], "Gameplay key did not reach the player")
    moved = driver.player.send({"op":"step","frames":frames})["final"]
    driver.tap("F8")
    driver.key(key, False)
    paused = driver.wait(lambda s:s["playtest"]["open"] and s["paused"])
    require(paused["frame"]==moved["frame"]==frames and not paused["input"]["keys"], "Pause advanced or leaked input")
    return paused


def editor(driver, game, out, expected, suffix=""):
    x,y = game["point"]
    plain = host.capture(driver.player,"unselected")
    before = driver.state()["resources"]["gpu"]
    driver.click(x,y)
    highlighted = host.capture(driver.player,"selected")
    inspected = driver.state()
    selected = inspected["playtest"]["selected"]
    after = inspected["resources"]["gpu"]
    require(all(before[k] == after[k] for k in ("objects", "textures", "textureBytesEstimate")),
            "Temporary picking resources retained")
    require(selected == game["entity"], ("pick",x,y,selected,game["entity"]))
    driver.button("画框")
    driver.drag(x-48,y-44,x+48,y+44)
    driver.button("箭头")
    driver.drag(x-190,y+116,x-52,y+14)
    driver.button("撤销")
    driver.drag(x-190,y+116,x-52,y+14)
    description = driver.read(1)
    require(selected in description and "关联状态" in description, description[:200])
    driver.tap("R")
    driver.note(game["note"] + suffix)
    current = driver.state()
    require(current["playtest"]["marks"] == 2 and current["frame"] == expected["frame"]
            and current["state"] == expected["state"] and not current["input"]["keys"]
            and not current["input"]["buttons"], "Panel input escaped")
    if not suffix and isinstance(driver.player,host.Web):
        driver.player.page.screenshot(path=out / "editor.png")
    path = driver.save()
    record = read_object(path)
    require(driver.state()["input"]["mouse"] == current["input"]["mouse"], "Panel button moved game cursor")
    lx,ly,w,h = record["selection"]["bounds"]
    require(lx <= x <= lx+w and ly <= y <= ly+h,"Pick bounds miss the selected point")
    vx,vy,vw,vh=record["anchor"]["fit"]
    with Image.open(io.BytesIO(plain)) as a, Image.open(io.BytesIO(highlighted)) as b:
        require(list(a.size) == record["anchor"]["viewport"] and a.size==b.size,"Pick viewport mismatch")
        region = (int(vx+(lx-7)*vw/1280), int(vy+(ly-7)*vh/720),
                  int(vx+(lx+w+7)*vw/1280), int(vy+(ly+h+7)*vh/720))
        def mint(image):
            return sum(count for count,color in image.crop(region).convert("RGB").getcolors(1_000_000)
                       if max(abs(v-ref) for v,ref in zip(color,(102,240,207))) < 5)
        require(mint(b) > mint(a)+60, "No visible highlight near selected bounds")
    require(record["note"] == game["note"] + suffix and record["selection"]["id"] == selected, "Feedback mismatch")
    require(record["selection"]["state"] == current["state"]["entities"][selected] and
            record["selection"]["resources"], "Object or script state missing")
    for mark,kind,pos in zip(record["marks"],("rect","arrow"),[(x-48,y-44),(x-190,y+116)]):
        require(mark["kind"] == kind and all(abs(a-b)<2 for a,b in zip(mark["from"],pos)), mark)
    require(record["anchor"]["frame"] == current["frame"] and record["anchor"]["ticks"] == current["playtest"]["ticks"],
            "Wrong feedback timestamp")
    require(record["snapshot"]["state"] == current["state"] and record["snapshot"]["input"]==current["input"],
            "Stored state differs from the paused frame")
    require(not record["requiresHistory"], "Ordinary play should be reproducible")
    return path,record


def controls(driver):
    driver.tap("F8")
    stopped = driver.wait(lambda s:s["paused"] and s["playtest"]["open"])
    driver.tap("F7")
    new = driver.state()
    require(new["frame"] == stopped["frame"]+1 and new["playtest"]["ticks"]==stopped["playtest"]["ticks"]+1,
            "Single step advanced incorrectly")
    driver.button("慢放")
    start = driver.wait(lambda s:not s["paused"] and s["playtest"]["rate"]==.25)
    begin = time.perf_counter()
    time.sleep(.68)
    driver.tap("F8")
    paused = driver.state()
    slow_sec = time.perf_counter()-begin
    driver.button("常速")
    again = driver.wait(lambda s:not s["paused"] and s["playtest"]["rate"]==1)
    begin = time.perf_counter()
    time.sleep(.68)
    driver.tap("F8")
    finish = driver.state()
    normal_sec = time.perf_counter()-begin
    slow = paused["playtest"]["ticks"]-start["playtest"]["ticks"]
    normal = finish["playtest"]["ticks"]-again["playtest"]["ticks"]
    require(slow>0 and normal/normal_sec>2*slow/slow_sec and finish["paused"], (slow,normal,slow_sec,normal_sec))
    return {"step":1,"slow":{"ticks":slow,"seconds":slow_sec},"normal":{"ticks":normal,"seconds":normal_sec}}


@contextmanager
def client(binary, platform, project, folder, feedback=None):
    session = (host.native(binary / (project.id+".exe"),feedback=feedback) if platform=="windows"
               else host.browser(binary,test=False,route="?paused=1"))
    with session as player:
        d = Driver(player,folder)
        if feedback and platform=="web":
            d.tap("F8")
            d.open(feedback)
        yield d
    host.released(player.released)


def collect(project, platform, binary, tmp, out, game):
    with client(binary,platform,project,tmp) as d:
        initial = d.state()
        require(initial["frame"] == 0 and initial["version"] == VERSION, "Expected a paused, fresh player")
        paused = probe(d,game["steps"],game["key"])
        require(paused["state"][game["field"]] == game["values"][0], "Baseline route changed")
        file,doc = editor(d,game,out,paused)
        require(doc["versions"] == identify(project), "Feedback does not identify the loaded source")
        require(doc["recording"]["recordedTicks"] == doc["anchor"]["frame"], doc["anchor"])
        (out/"before.png").write_bytes(picture(doc))
        timing = controls(d)
        d.tap("F8")
        d.player.send({"op":"pause","value":True},{"op":"reset"})
        d.resize(2411,1231)
        second = probe(d,game["steps"],game["key"])
        other,doc2 = editor(d,game,out,second," 第二条")
        a,b = doc["anchor"],doc2["anchor"]
        require(b["fit"][2]>2048 and all(abs(u-v)<3 for u,v in
                zip(doc["selection"]["bounds"],doc2["selection"]["bounds"])), "Scaled/tiled selection changed")
        require(a["frame"]==b["frame"] and b["ticks"]>a["ticks"] and b["generation"]>1 and
                a["viewport"] != b["viewport"] and doc["id"]!=doc2["id"] and read_object(file)==doc,
                "IDs, resized frame or repeated scene history lost")
        d.player.send({"op":"pause","value":True})
        changed=(project.path / RULES).read_bytes().replace(game["old"].encode(),game["new"].encode())
        result=patch(d.player,{RULES:changed})
        require(result["ok"],result["errors"])
        d.tap("F8")
        d.note("刚刚切换了玩法版本")
        historical=d.save()
        require(read_object(historical)["requiresHistory"], "Unversioned hot reload")
        if project.id=="skyway":
            sandbox(d,platform)
            faulty_draw(d,tmp)
    return file,other,historical,{"frames":[a["frame"],b["frame"]],"ticks":[a["ticks"],b["ticks"]],
                   "viewports":[a["viewport"],b["viewport"]],"selected":doc["selection"]["id"],
                   "bounds":doc["selection"]["bounds"],"marks":doc["marks"],"control":timing,
                   "released":d.player.released,"savedNote":doc["note"],"originalSha256":sha256(file),
                   "sandboxWriteChecked":project.id=="skyway","faultCaptureChecked":project.id=="skyway",
                   "highlightAndGpuChecked":True}


def sandbox(driver,platform):
    """Touch only a synthetic saved game in the test host's private profile."""
    if platform=="windows":
        target=driver.player.folder / "local/userdata/saves/skyway/save-test.json"
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open("xb") as f:
            f.write(b"109")
    else:
        driver.page.evaluate("localStorage.setItem('ifscape:skyway:test','109')")
    script=b"""return {
        start=function(c) c.state.old=c.load('test',0) c.save('test',731) end,
        update=function(c) c.state.new=c.load('test',0) end
    }"""
    driver.player.send({"op":"pause","value":True})
    reply=patch(driver.player,{"assets/scripts/main.lua":script})
    require(reply["ok"],reply["errors"])
    state=driver.player.send({"op":"step","frames":1})["final"]["state"]
    require(state["old"]==0 and state["new"]==731,"Development save was not isolated")
    value=target.read_text("utf-8") if platform=="windows" else driver.page.evaluate(
        "localStorage.getItem('ifscape:skyway:test')")
    require(value=="109","Player save overwritten")


def replay_args(work,project,platform):
    return ["--project",project.path,"-p",platform,"--build-dir",work/platform,"--no-build"]


def implicit_resets(project, platform, binary, tmp, work):
    """Two in-game restarts, with a bad middle timestamp but an unchanged endpoint."""
    with client(binary, platform, project, tmp) as d:
        for gap in (2, 3):
            d.player.send({"op":"step", "frames":gap})
            d.key("R", True)
            d.player.send({"op":"step", "frames":1})
            d.key("R", False)
        d.player.send({"op":"step", "frames":4})
        d.tap("F8")
        d.note("两次重飞后，记住这一刻。")
        path = d.save()
    packet = read_object(path)
    ticks = [item["ticks"] for item in packet["history"]]
    require(ticks == [0,3,7] and packet["anchor"]["frame"] == 4 and packet["anchor"]["ticks"] == 11, ticks)
    args = [*replay_args(work, project, platform), "--store", tmp/"timeline"]
    check = cli("feedback", "replay", path, *args)
    require(check["reproduced"] and check["generation"] == 3, "Implicit restarts not replayed")
    packet["history"][1]["ticks"] += 1
    wrong = tmp/"wrong-tick.iffeedback.json"
    write_json(wrong, packet)
    cli("feedback", "replay", wrong, *args, expected="anchor_mismatch")
    return {"sessionTicks": ticks, "wrongMiddleTickRejected": True}


def faulty_draw(d, tmp):
    """An already faulted draw hook must not run again during clean capture."""
    code = b"""return {update=function() end, draw=function(c)
        if c.frame >= 1 then error('late draw fault') end
    end}"""
    reply = patch(d.player, {"assets/scripts/main.lua":code})
    require(reply["ok"], reply["errors"])
    d.player.send({"op":"step","frames":1},{"op":"capture","name":"fault"})
    halted = d.wait(lambda s: "late draw fault" in s["script"].get("fault",""))
    require(halted["paused"] and halted["frame"] == 1, "Draw fault did not halt gameplay")
    d.tap("F8")
    d.note("绘制出错，请保留现场。")
    path = d.save()
    doc = read_object(path)
    require(doc["snapshot"]["script"]["fault"] == halted["script"]["fault"] and d.state()["paused"],
            "Fault or paused state lost when saving feedback")
    with Image.open(io.BytesIO(picture(doc))) as view:
        require(view.size == tuple(doc["anchor"]["viewport"]) and view.convert("L").getextrema()[1] > 50,
                "Missing image for halted scene")
    info = cli("feedback","show",path,"--select","/snapshot/script/fault","--store",tmp/"faults")
    require("late draw fault" in info["selected"]["/snapshot/script/fault"], "Fault not visible to receiving CLI")


def check_original(project, platform, work, files, tmp, store, game):
    file,other,history=files
    data=read_object(file)
    def feedback(*args, **kwargs):
        return cli("feedback",*args,"--store",store,**kwargs)
    for p in files:
        reply=feedback("import",p)
        require(sha256(Path(reply["importedFile"]))==sha256(p),"Import changed bytes")
    show=feedback("show",data["id"],"--select","/note","--select","/selection/id","--out",tmp / "unpacked")
    require(show["selected"]=={"/note":game["note"],"/selection/id":game["entity"]}, "CLI selected the wrong data")
    require((tmp/"unpacked/before.png").read_bytes()==picture(data) and
            read_object(tmp/"unpacked/recording.json")==data["recording"], "CLI did not return the original input")
    require(feedback("list","--project",project.id,"--status","open")["count"]==3,"Records not distinguished")
    reasons=[]
    args=replay_args(work,project,platform)
    for label,code in [("damaged","state_drift"),("incomplete","incomplete_recording"),("missing","missing_history")]:
        copy=deepcopy(data)
        if label=="damaged": copy["snapshot"]["state"]["broken"]=True
        if label=="incomplete": copy["recording"]["recordedTicks"]+=1
        if label=="missing": copy["history"].clear()
        fault=tmp / f"{label}.iffeedback.json"
        write_json(fault,copy)
        failed=feedback("replay",fault,*args,expected=code)
        require(failed["error"]["originalImageAvailable"], "Evidence should remain visible")
        reasons.append(code)
    feedback("replay",history,*args,expected="missing_history")
    checks=[]
    for p, target in ((file,platform),(file,"web" if platform=="windows" else "windows"),(other,platform)):
        info=feedback("replay",read_object(p)["id"],*replay_args(work,project,target))
        require(info["reproduced"] and info["originalVerified"],"Replay inconclusive")
        checks.append({k:info[k] for k in ("platform","frame","ticks","generation","comparison")})
    take=deepcopy(data["recording"])
    take["steps"].append({"op":"capture","name":"clean"})
    run(project,platform,work/platform/"bin",take,tmp/"clean",render=True)
    delta=mean_rgb(picture(data),(tmp/"clean/clean.png").read_bytes())
    require(delta<.001,("Feedback screenshot differs from an ordinary clean frame",delta))
    return {"rejections":reasons,"originalReplays":checks,"originalVsCleanRgb":delta}


def review(project, platform, binary, tmp, out, game, proposal):
    packet=read_object(proposal)
    candidate=tmp/"candidate"
    shutil.copytree(binary,candidate)
    with client(candidate,platform,project,tmp,proposal) as d:
        reviewed=d.wait(lambda s:s["playtest"]["review"])
        require(reviewed["playtest"]["after"] and game["proposal"] in d.read(1) and game["note"] in d.read(1),
                "Review did not show the original and proposal")
        d.button("原图")
        require(not d.state()["playtest"]["after"], "Cannot view the original")
        d.button("修改后")
        if platform=="web": d.player.page.screenshot(path=out/"review.png")
        d.button("接受修改")
        waiting=d.state()
        require(not waiting["playtest"]["verified"] and waiting["playtest"]["review"]
                and not waiting["playtest"]["lastSaved"], "Accepted a proposal without re-experiencing it")
        # Break a previously resident image. A failed rendered candidate must
        # not take over the running player or be marked as verified.
        asset="assets/images/pilot.png" if project.id=="skyway" else "assets/ui/bloom.png"
        def mount(data):
            if platform=="windows":
                (candidate/"data"/asset).write_bytes(data)
            else:
                d.page.evaluate("([name,raw])=>Module.FS.writeFile('/data/'+name,Uint8Array.from(atob(raw),s=>s.charCodeAt(0)))",
                                [asset,base64.b64encode(data).decode()])
        mount(b"invalid image fixture")
        d.button("从开局重玩")
        rejected=d.state()
        require(not rejected["playtest"]["verified"] and rejected["playtest"]["review"] and
                rejected["frame"]==reviewed["frame"] and rejected["state"]==reviewed["state"] and
                rejected["generation"]==reviewed["generation"],"Failed review replaced a working session")
        mount((project.path/asset).read_bytes())
        d.button("从开局重玩")
        result=d.state()
        require(result["playtest"]["verified"] and not result["playtest"]["review"],result["playtest"])
        require(result["resources"]["gpu"]["textures"]+2==reviewed["resources"]["gpu"]["textures"],
                "Comparison images survived after closing review")
        require(result["state"]==packet["revision"]["snapshot"]["state"] and result["frame"]==game["steps"],
                "Re-experience failed")
        d.button("继续")
        d.wait(lambda s:s["frame"]>game["steps"])
        d.tap("F8")
        d.button("回看反馈")
        d.note("自动测试意见，不表示用户确认")
        choice="接受修改" if platform=="windows" else "继续调整"
        saved=d.save(choice)
        decision=read_object(saved)
        require(decision["decision"]["status"]==("accepted" if platform=="windows" else "changes")
                and {k:v for k,v in decision.items() if k!="decision"}==packet, "Feedback history changed")
    return saved


def exercise(args, name, root):
    game=CASES[name]
    work=args.work / name
    original=Project.load(name)
    path=work/"project"
    if not path.exists(): shutil.copytree(original.path,path)
    project=Project.load(str(path))
    require(identify(project)==identify(original), "Use a clean test copy of the example")
    bins={}
    sessions={}
    result={"platforms":{}}
    rule=project.path/RULES
    source=rule.read_bytes()
    updated=source.replace(game["old"].encode(),game["new"].encode())
    require(source!=updated, "Rule fixture changed")
    for platform in PLATFORMS:
        tmp=root/name/platform
        store=tmp/"store"
        out=args.reports/name/platform
        tmp.mkdir(parents=True)
        out.mkdir(parents=True,exist_ok=True)
        binary=tmp/"dev"
        stats={}
        if args.dist:
            stats["archive"]=extract(args.dist,f"{name}-dev-{platform}",binary)
        else:
            shutil.copytree(build(project,platform,work,True,args.jobs),binary)
        ordinary=build(project,platform,work,False,args.jobs)
        with (host.native(ordinary/(name+".exe")) if platform=="windows" else host.browser(ordinary,test=False)) as p:
            state=p.send({"op":"inspect"})["final"]
            require("playtest" not in state,"Development interface in ordinary player")
            if platform=="web":
                require(not p.page.locator("#ifscape-note, #ifscape-details, #ifscape-import").count(),
                        "Development controls in ordinary web page")
        bins[platform]=binary
        sessions[platform]=(tmp,store,out)
        result["platforms"][platform]=stats
    try:
        for platform in PLATFORMS:
            tmp,store,out=sessions[platform]
            if name == "skyway":
                result["platforms"][platform].update(implicit_resets(project,platform,bins[platform],tmp,work))
            *files,stats=collect(project,platform,bins[platform],tmp,out,game)
            stats.update(check_original(project,platform,work,files,tmp,store,game))
            result["platforms"][platform].update(stats)
            result["platforms"][platform]["fixture"]=files[0].name
            print(name,platform,"original, resizing, reset, hot reload and cross-host replay passed",flush=True)
        with tempfile.TemporaryDirectory(prefix="missing-",dir=scratch_dir()) as scratch:
            missing=Path(scratch)/name
            shutil.copytree(project.path,missing,ignore=shutil.ignore_patterns("rules.lua"))
            tmp,store,_=sessions["windows"]
            cli("feedback","replay",tmp/result["platforms"]["windows"]["fixture"],"--project",missing,
                "--store",store,"--no-build",expected="missing_content")
        rule.write_bytes(updated)
        for platform in PLATFORMS:
            tmp,store,out=sessions[platform]
            stats=result["platforms"][platform]
            file=tmp/stats.pop("fixture")
            marker=read_object(file)
            options=replay_args(work,project,platform)
            cli("feedback","replay",file,*options,"--store",store,expected="version_mismatch")
            cli("feedback","propose",file,*options,"--note",game["proposal"],"--store",store,expected="stale_build")
            build(project,platform,work,False,args.jobs)
            proposal=cli("feedback","propose",marker["id"],*options,"--note",game["proposal"],"--store",store)
            require(proposal["versionChanged"] and not proposal["originalVerified"],"Proposed version mislabeled")
            path=Path(proposal["file"])
            packet=read_object(path)
            require(packet["revision"]["snapshot"]["state"][game["field"]]==game["values"][1],
                    "New rule was not active at the saved input")
            new=picture(packet["revision"])
            (out/"after.png").write_bytes(new)
            delta=mean_rgb(picture(marker),new)
            require(delta>.001,("No change in gameplay pixels",name,platform))
            changed=build(project,platform,work,True,args.jobs)
            revision=cli("feedback","replay",path,*options,"--revision","--store",store)
            require(revision["reproduced"] and not revision["originalVerified"],"Proposal failed exact replay")
            decision=review(project,platform,changed,tmp,out,game,path)
            status=read_object(decision)["decision"]["status"]
            cli("feedback","import",decision,"--store",store)
            listing=cli("feedback","list","--project",name,"--status",status,"--store",store)
            require(listing["count"]==1 and listing["items"][0]["id"]==marker["id"], "Decision not associated")
            show=cli("feedback","show",marker["id"],"--store",store)
            require(show["status"]==status and len(show["timeline"])==3 and sha256(file)==stats["originalSha256"],
                    "Original was lost")
            stats.update(simulatedDecision=status,field=game["field"],old=game["values"][0],new=game["values"][1],
                         beforeVsAfterRgb=delta,revisionCheck=revision["comparison"],proposal=game["proposal"],
                         versionMismatchRejected=True,staleBuildRejected=True,missingContentRejected=True,
                         failedReviewRetained=True,acceptBeforeReviewRejected=True,
                         png={p.name:sha256(p) for p in out.glob("*.png")})
            print(name,platform,"same-input proposal, live re-experience and decision history passed",flush=True)
    finally:
        rule.write_bytes(source)
    require(identify(project)==identify(original), "Original game has changed")
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",required=True,type=Path)
    parser.add_argument("--reports",required=True,type=Path)
    parser.add_argument("--dist",type=Path,help="Exercise actual development ZIPs as the feedback origin")
    parser.add_argument("--jobs",type=int,default=8)
    parser.add_argument("--game",choices=CASES,action="append")
    args=parser.parse_args()
    result={"version":VERSION,"startedUtc":now(),"games":{},"simulatedOnly":True,
            "input":"Scoped Win32 window messages including WM_CHAR; Chromium keyboard and native textarea",
            "personalData":"Only generated notes and simulated decisions. No real user acceptance."}
    with tempfile.TemporaryDirectory(prefix="playtest-",dir=scratch_dir()) as tmp:
        for game in args.game or CASES:
            result["games"][game]=exercise(args,game,Path(tmp))
            write_json(args.reports/"beta.json",result)
    result.update(ok=True,finishedUtc=now())
    write_json(args.reports/"beta.json",result)


if __name__=="__main__":
    main()
