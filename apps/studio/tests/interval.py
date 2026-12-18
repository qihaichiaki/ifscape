"""Late F8, actual visible marks, inclusive time boundaries and independent cross-platform verification."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path
import time

from browser import browser, cli, server, require, page_for, shot, write_json
from editing import command, inspect, point, press, drag
from fixtures import arguments
from toolchain.inspection import feedback, intervals
from toolchain.projects.project import Project, read_object, VERSION


def key(name, down):
    return {"op":"key", "key":name, "down":down}


def frames(n):
    return {"op":"advance", "frames":n}


def route(flat):
    if flat:
        # Repeat local frame numbers in a second generation. RIGHT is already
        # held at the in point. Two edges on the out point must stay ordered.
        return [frames(34), key("R",True), frames(1), key("R",False), frames(5), key("RIGHT",True), frames(75),
                key("RIGHT",False), key("DOWN",True), frames(1), key("DOWN",False), frames(154)]
    # Walk forward, ring, wait, back away and reapproach before leaving the note.
    return [key("W",True),frames(360),key("W",False),key("E",True),frames(1),key("E",False),frames(230),
            key("S",True),frames(70),key("S",False),key("W",True),frames(70),key("W",False),frames(460)]


def at(page,r,t):
    result = command(page,r,"seek",{"tick":t})
    require(result["ticks"] == t and result["result"]["tick"] == t, ("Wrong tick",t,result["ticks"]))
    return inspect(r)


def wait_tick(page,t):
    page.wait_for_function("t=>Number(document.getElementById('tick').value)===t", arg=t)


def mark(page,kind,a,b=None,origin="game"):
    count=page.locator(".annotation").count()
    press(page, "review:marker:"+kind)
    surface="#"+origin+"Marks"
    page.wait_for_selector(surface+".drawing")
    if b:
        drag(page,point(page,*a,surface),point(page,*b,surface))
    else:
        page.mouse.click(*point(page,*a,surface))
    page.wait_for_function("n=>document.querySelectorAll('.annotation').length===n",arg=count+1)


def select_range(page,start,end,focus):
    for k,v in [("start",start),("end",end),("focus",focus)]:
        el=page.locator(f'[data-range="{k}"]')
        el.fill(str(v))
        el.press("Enter")
    page.wait_for_timeout(240)


def rewind_gui(page,r,focus):
    rail=page.locator("#rail").bounding_box()
    limit=r.state()["interval"]["limit"]
    x=rail["x"]+12+(rail["width"]-24)*focus/limit
    y=rail["y"]+63
    drag(page,(min(rail["x"]+rail["width"]-14,x+32),y),(x,y))
    require(abs(r.state()["ticks"]-focus)<=1,"Rail cursor missed")
    if r.state()["ticks"]!=focus:
        at(page,r,focus)
    page.keyboard.press("ArrowLeft")
    wait_tick(page,focus-1)
    page.keyboard.press("ArrowRight")
    wait_tick(page,focus)


def replay(project, store, ref, platform, tick, reuse, *pointers, error=None, revision=False):
    target = project.build_dir(platform,None)
    return cli("feedback","replay",ref,"--store",store,"--project",project.path,"-p",platform,
               "--build-dir",target,*(["--no-build"] if reuse else []),
               *(["--revision"] if revision else []),"--tick",tick,
               *(x for pointer in pointers for x in ("--select",pointer)),code=1 if error else 0)


def verify(project, store, file, result, out, reuse, flat):
    packet = read_object(file)
    iv = packet["interval"]
    identifier = packet["id"]
    checks = {}
    focus, start, end = iv["focus"],iv["start"],iv["end"]
    expected = intervals.times(iv)
    for platform in ("windows","web"):
        paths=["/input/keys", "/entities/pilot/position"] if flat else ["/state/entities/eyes/aperture","/entities/head/mesh/time"]
        verified = replay(project,store,identifier,platform,focus,reuse,*paths)
        row = verified["sample"]
        require(verified["originalVerified"] and [p["tick"] for p in verified["interval"]["checks"]]==expected,
                "Interval verification absent")
        if flat:
            require(row["generation"]==2 and row["frame"]==focus-35 and row["selected"]["/input/keys"]==["RIGHT"],row)
        else:
            require(row["frame"]==focus and row["selected"]["/state/entities/eyes/aperture"]>520,row)
        checks[platform]={"sample":row,"checks":verified["interval"]["checks"]}
    show = cli("feedback","show",identifier,"--store",store,"--select","/interval/start",
               "--select","/interval/markers","--select","/inputEvents")
    require(show["selected"]["/interval/start"]==start and len(show["selected"]["/interval/markers"])>=4,
            "Handoff via ID")
    if flat:
        edges = [o["key"] for o in show["selected"]["/inputEvents"] if o["tick"]==end]
        require(edges == ["RIGHT","DOWN"],"Event order")
        end_state = replay(project, store, identifier, "windows",end,True,"/input/keys")
        require(end_state["sample"]["selected"]["/input/keys"]==["DOWN"],"Edge at inclusive endpoint")
    else:
        require(packet["anchor"]["ticks"]-focus>=600 and
                packet["snapshot"]["state"]["entities"]["head"]["responses"]==1,"Return cue missing")
    result["platforms"]=checks
    result["inputEdges"]=show["selected"]["/inputEvents"]
    result["lateByTicks"]=packet["anchor"]["ticks"]-focus
    result["markers"]=iv["markers"]
    result["interval"]={k:iv[k] for k in ("start","focus","end","boundary")}
    result["sceneGeneration"]=packet["anchor"]["generation"]
    result["failureChecks"]={}
    for issue,code in (("snap","state_drift"),("history","missing_history"),("versions","missing_history"),
                       ("range","interval_bounds"),("surface","anchor_mismatch"),("recording","incomplete_recording")):
        bad=deepcopy(packet)
        if issue=="snap":
            bad["interval"]["checkpoints"][1]["snapshot"]["state"]["synthetic"]=42
        if issue=="history":
            bad["history"]=[]
        if issue=="versions":
            bad["requiresHistory"]=True
        if issue=="range":
            bad["interval"]["end"]=bad["anchor"]["ticks"]+1
        if issue=="surface":
            bad["interval"]["markers"][0]["hit"]["surface"]["world"][0]+=100
        if issue=="recording":
            bad["recording"]["steps"]=bad["recording"]["steps"][:-1]
        tampered=out/("case-"+issue+feedback.SUFFIX)
        write_json(tampered,bad)
        error=replay(project,store,tampered,"windows",focus,True,"/frame",error=code)["error"]
        require(error["code"]==code,(issue,error))
        result["failureChecks"][issue]=code
        require(error.get("originalImageAvailable") is True,"Evidence should still be available")
        cli("feedback","show",tampered,"--store",store,"--select","/note")
    require(result["bytesHash"]==hashlib.sha256(file.read_bytes()).hexdigest(),"Original changed during replay")

def capture(page,r,flat,out):
    start,end,focus = (55,115,71) if flat else (395,475,441)
    command(page,r,"drive",{"steps":route(flat)})
    command(page,r,"view",{"mode":"game"})
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    page.wait_for_timeout(360)
    require(r.state()["interval"]["limit"]==(270 if flat else 1191),"Missing input history")
    select_range(page,start,end,focus)
    rewind_gui(page,r,focus)
    s = inspect(r)
    require(s["interval"]["start"]==start and s["interval"]["end"]==end and s["interval"]["focus"]==focus,
            s["interval"])
    if flat:
        require(s["runtime"]["input"]["keys"]==["RIGHT"] and s["generation"]==2, "Held before interval")
    pilot=s["runtime"]["entities"]["pilot"]["position"][:2] if flat else [640,360]
    mark(page,"point",pilot)
    mark(page,"arrow",[190,250] if flat else [905,275],[341,365] if flat else [714,365])
    mark(page,"rect",[215,282] if flat else [610,306],[430,432] if flat else [822,410])
    page.wait_for_timeout(350)
    iv=r.state()["interval"]
    hit=iv["markers"][0]["hit"]
    require(hit and hit["id"]==("pilot" if flat else "head") and hit["surface"],hit)
    require(iv["markers"][1]["hit"], "Missing inferred arrow hit")
    candidates=iv["markers"][2]["candidates"]
    require(len(candidates)>=2,candidates)
    ids = [row["id"] for row in candidates]
    preferred = "wind1" if flat else "eyes"
    choice = preferred if preferred in ids[1:] else ids[1]
    page.locator("select[data-candidate]").select_option(choice)
    page.locator("#note").fill("合成测试　只看这一小段，保留其他操作。")
    press(page,"review:event")
    page.locator("#eventName").fill("首次靠近" if flat else "抬眼")
    page.locator("#eventName").press("Enter")
    page.wait_for_timeout(320)
    shot(page,out/"marked.png")
    command(page,r,"view",{"mode":"split","hidden":list(s["runtime"]["entities"])})
    mark(page,"arrow",[330,220],[512,370],"scene")
    page.wait_for_timeout(300)
    require(not r.state()["interval"]["markers"][-1]["hit"],"Invented a surface")
    shot(page,out/"screen-only.png")
    command(page,r,"view",{"hidden":[], "camera":({"center":[420,310],"zoom":1.2} if flat else s["gameCamera"])})
    at(page,r,focus+1)
    mark(page,"point",[640,360] if not flat else [477,420],origin="scene")
    at(page,r,focus)
    command(page,r,"view",{"mode":"game"})
    page.wait_for_timeout(370)
    page.reload()
    page.wait_for_selector("#note",timeout=25000)
    wait_tick(page,focus)
    page.wait_for_timeout(420)
    after = r.state()["interval"]
    require(len(after["markers"])==5 and after["markers"][2]["choice"]==choice and len(after["events"])==1,
            "Draft lost on refresh")
    require("合成测试" in page.locator("#note").input_value(),"Lost draft note")
    failure=r.op("seek",{"tick":after["limit"]+1},code=1)
    require(failure["error"]["code"]=="interval_bounds",failure)
    press(page,"review:save")
    page.wait_for_selector(".receipt",timeout=25000)
    page.wait_for_timeout(400)
    shot(page,out/"saved.png")
    identifier = page.locator(".receipt button").inner_text()
    require(identifier.startswith("fb-"),"No ID")
    return identifier, focus


def single(page,r):
    command(page,r,"drive",{"steps":[key("RIGHT",True),frames(21),{"op":"clear"}]})
    command(page,r,"freeze")
    press(page,"review:single")
    page.wait_for_timeout(260)
    result=command(page,r,"feedback.save",{"note":"模拟纯文字，保留原有单帧用法。"})
    record=read_object(Path(result["result"]["file"]))
    iv=record["interval"]
    require(not iv["markers"] and not record["selection"] and iv["start"]==iv["end"]==iv["focus"]==21,
            "Text-only single frame")
    command(page,r,"mark",{"kind":"point","from":[236,360],"origin":"game"})
    command(page,r,"mark",{"kind":"arrow","from":[314,193],"to":[228,360],"origin":"game"})
    second=command(page,r,"feedback.save",{"note":"模拟单帧标注"})
    annotated=read_object(Path(second["result"]["file"]))
    require(annotated["selection"]["id"]=="pilot" and annotated["marks"][0]["kind"]=="arrow",
            "Legacy single frame selection was not serialized")
    return True


def run(args, web, name):
    game=Project.load(str(getattr(args,name)))
    root=args.work/name/str(time.time_ns())
    root.mkdir(parents=True)
    out=args.reports/name
    flat=name=="skyway"
    target=game.build_dir("web",None,True)
    result={"project":game.id,"version":VERSION,"browser":web.version}
    with server(game.path,root,build_dir=target,use_build=args.reuse) as r:
        page,errors=page_for(web,r,(1600,1020),1.25)
        try:
            identifier,focus=capture(page,r,flat,out)
        except Exception:
            print(errors,page.locator("body").inner_text()[-660:],flush=True)
            shot(page,out/"failed.png")
            raise
        require(not errors, errors)
        page.close()
    store=root/"userdata/feedback"
    file=store/(identifier+feedback.SUFFIX)
    result["bytesHash"]=hashlib.sha256(file.read_bytes()).hexdigest()
    result["id"]=identifier
    print(name,"saved",identifier,flush=True)
    verify(game,store,file,result,root,args.reuse,flat)
    with server(game.path,root,build_dir=target,use_build=True) as r:
        page,errors=page_for(web,r,(1920,1080))
        if flat:
            result["single"]=single(page,r)
        command(page,r,"feedback.open",{"ref":identifier})
        state=inspect(r)
        require(state["ticks"]==focus and state["interval"]["verified"],"Second session did not verify")
        shot(page,out/"reopened.png")
        command(page,r,"play",{"speed":.5,"loop":True})
        page.wait_for_timeout(400)
        command(page,r,"pause")
        state=inspect(r)
        require(state["interval"]["start"]<=state["ticks"]<=state["interval"]["end"] and
                state["ticks"]!=focus and not state["interval"]["playing"],"Loop or slow playback")
        require(not errors,errors)
        page.close()
    result["ok"]=True
    result["secondSessionByID"]=True
    write_json(out/"interval.json",result)
    print(name,"passed",result["lateByTicks"],flush=True)


if __name__=="__main__":
    p=arguments(__doc__)
    p.add_argument("--game",choices=["skyway","ash"])
    args=p.parse_args()
    with browser() as web:
        for name in ([args.game] if args.game else ["skyway","ash"]):
            run(args,web,name)
