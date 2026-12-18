"""Play two verified Web players, align observed events, switch audible PCM and make a synthetic decision."""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from pathlib import Path
from time import perf_counter, time_ns

from browser import browser, cli, page_for, require, server, shot, write_json
from editing import command, press
from interval import wait_tick
from toolchain.projects.project import read_object, VERSION
from toolchain.inspection.feedback import SUFFIX


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def isolated(root, out):
    author=read_object(out/"author.json")
    require(author["simulated"] is True and author["version"]==VERSION,"Only use synthetic evidence from handoff.py")
    key=author["id"]
    require(key.startswith("fb-") and key.isascii() and key.replace("-","").isalnum(),"Invalid identifier")
    home=root/("review-"+str(time_ns()))
    home.mkdir()
    env={**os.environ,"IFSCAPE_HOME":str(home)}
    cli("paths","set","build",root/"local/build",env=env)
    inputs=sorted((root/"local/userdata/feedback").glob(key+"*"+SUFFIX))
    require(len(inputs)==2,"Use the matched synthetic original and proposal only")
    for source in inputs:
        data=read_object(source)
        require(data["id"]==key and data["note"].startswith("模拟意见") and "decision" not in data,"Simulated only")
        cli("feedback","import",source,env=env)
    return home,key


def check_paused_clock(page,pair):
    frame=pair["original"]["frame"]
    clock=page.locator("#currentTicks").inner_text()
    require(clock.endswith(f"第 {frame} 帧") and page.locator("#connection").inner_text()=="已暂停",
            ("Lost paused frame in comparison footer",frame,clock))


def check_sound(page,r,data,flat):
    page.locator("#rate").select_option("0.25")
    press(page,"review:loop")
    press(page,"review:toggle")
    for side in ("original","proposal"):
        if side=="proposal":
            press(page,"compare:sound:proposal")
        begin=perf_counter()
        while True:
            page.wait_for_timeout(220)
            s=r.state()["interval"]["compare"]["sound"]
            if s["playing"]==side and s["state"]=="running" and s["peak"]>.0001:
                break
            require(perf_counter()-begin<7,(s,side))
        data[side+"Audio"]=s
        if not flat:
            require(any(row["offset"]>0 and row["rate"]==.25 for row in s["voices"]),s)
    press(page,"compare:sound:mute")
    page.wait_for_timeout(320)
    s=r.state()["interval"]["compare"]["sound"]
    require(s["side"]=="mute" and not s["voices"] and not s["playing"],s)
    press(page,"pause")
    press(page,"compare:sound:proposal")
    page.locator("#rate").select_option("1")
    data["muted"]=True


def pixels(r,label,folder=None):
    frames=[]
    for side in ("game","proposal"):
        path=Path(r.env["IFSCAPE_HOME"])/(label+"-"+side+".png")
        r.cli("capture","--view",side,"--out",path)
        frames.append(path)
    measured=cli("compare",*frames,"--mean-rgb",255)
    metrics={k:measured[k] for k in ("meanRGB","maxChannel","changedPixels","dimensions","bounds")}
    metrics["exactBytes"]=digest(frames[0])==digest(frames[1])
    if folder:
        folder.mkdir(exist_ok=True)
        metrics["images"]={path.name:digest(path) for path in frames}
        for path in frames:
            shutil.copyfile(path,folder/path.name)
    return metrics


def play(page,r,out,data,flat,ref,root):
    before={f.name:digest(f) for f in (Path(r.env["IFSCAPE_HOME"])/"userdata/feedback").glob("*"+SUFFIX)}
    require(len(before)==2, "Isolated test store only")
    # Wrong copies must be refused before the second game starts or a player can decide.
    denied=r.op("feedback.decide",{"confirmed":True,"status":"accepted","note":"模拟"},code=1)
    require(denied["error"]["code"]=="local_only",denied)
    failed=r.op("compare.open",{"ref":ref,"project":str(root/"original")},code=1)
    require(failed["error"]["code"]=="same_copy",failed)
    data["refusals"]=["local_only","same_copy"]
    page.wait_for_selector('[data-action="compare:mount"]')
    if flat:
        press(page,"compare:mount")
        page.locator("#pathInput").fill(str(root/"proposal"))
        start=perf_counter()
        press(page,"compare:confirm")
    else:
        start=perf_counter()
        command(page,r,"compare.open",{"ref":ref,"project":str(root/"proposal")})
    page.wait_for_selector(".comparing #candidate",timeout=35000)
    page.wait_for_function("document.querySelector('#candidateLabel').textContent.includes('步')")
    data["openMs"]=round((perf_counter()-start)*1000,1)
    page.wait_for_timeout(450)
    s=r.state()
    pair=s["interval"]["compare"]
    expected=read_object(out/"compare-web.json")
    for side in ("web","windows"):
        result=read_object(out/("compare-"+side+".json"))
        require(pair["measurement"]["ranges"]==result["window"]["ranges"] and
                pair["measurement"]["audioSame"]==result["audio"]["comparison"]["ok"] and
                set(pair["measurement"]["paths"])==set(result["window"]["paths"]), ("CLI vs Studio",pair["measurement"]))
    start,end=(55,115) if flat else (395,475)
    first,delta=(76,8) if flat else (438,5)
    require(pair["verified"] and pair["original"]==pair["proposal"] and pair["copy"]!=s["copy"] and
            s["selection"]==("wind1" if flat else "eyes"), (s["selection"],pair))
    check_paused_clock(page,pair)
    data["initial"]=pair
    press(page,"review:fit")
    if flat:
        command(page,r,"seek",{"tick":103})
    shot(page,out/"paired.png")
    press(page,"compare:zoom")
    press(page,"compare:zoom")
    page.wait_for_timeout(180)
    shot(page,out/"detail.png")
    press(page,"compare:clean")
    require(page.locator("#gameMarks").is_visible(),"Original marks cannot be restored")
    press(page,"compare:clean")
    press(page,"compare:zoom")
    press(page,"compare:details")
    require("assets/scripts/main.lua" in page.locator("#modal").inner_text(),"No changed file")
    shot(page,out/"changed.png")
    press(page,"dismiss")
    press(page,"compare:at:"+str(first-1))
    wait_tick(page,first-1)
    page.keyboard.press("ArrowRight")
    wait_tick(page,first)
    page.wait_for_timeout(260)
    at=r.state()["interval"]["compare"]
    require(at["original"]["tick"]==at["proposal"]["tick"]==first,"Not synchronized")
    press(page,"compare:at:"+str(end))
    wait_tick(page,end)
    page.wait_for_timeout(350)
    # Keep unannotated, full-resolution pairs for a short offline scrubber.
    # The GUI capture and the CLI capture use the exact same paused players.
    samples=data["examples"]={}
    for tick in ([75,76,102,110,115] if flat else [437,438,441,443,475]):
        state=command(page,r,"seek",{"tick":tick})["interval"]["compare"]
        require(state["original"]["tick"]==state["proposal"]["tick"]==tick,"Unsynchronized frame")
        samples[str(tick)]=pixels(r,str(tick),out/"frames")
    last=data["endPixels"]=samples[str(end)]
    data["changedPixels"]=samples["102" if flat else "443"]
    require(samples[str(first-1)]["meanRGB"]<.002, "Unexpected visual change before the request")
    if flat:
        require(last["meanRGB"]>.01,"Failed to display the changed delivery")
    else:
        # Independent WebGL contexts may differ at a few sub-pixel edges.
        # Require both strict state equality and negligible RGB deltas.
        require(expected["window"]["sameAtEnd"] and last["meanRGB"]<.002 and last["maxChannel"]<=5,last)
        mid=data["changedPixels"]
        require(mid["meanRGB"]>last["meanRGB"]*10 and mid["maxChannel"]>=25,mid)
    press(page,"compare:align")
    shot(page,out/"events.png")
    press(page,"compare:event:0")
    page.wait_for_timeout(360)
    pair=r.state()["interval"]["compare"]
    require(pair["delta"]==delta and pair["original"]["tick"]==expected["event"]["original"] and
            pair["proposal"]["tick"]==expected["event"]["proposal"],pair)
    shot(page,out/"aligned.png")
    check_sound(page,r,data,flat)
    command(page,r,"seek",{"tick":end-1})
    command(page,r,"play",{"speed":1,"loop":True})
    page.wait_for_function("t=>+document.getElementById('tick').value<t",arg=end-1)
    press(page,"pause")
    page.wait_for_timeout(300)
    after=r.state()["interval"]["compare"]
    require(start<=after["original"]["tick"]<end and after["proposal"]["tick"]-after["original"]["tick"]==delta,
            "Lost loop or alignment")
    command(page,r,"seek",{"tick":first+1})
    page.wait_for_timeout(270)
    page.reload()
    page.wait_for_selector(".comparing #candidate",timeout=30000)
    page.wait_for_selector("#busy[hidden]",state="attached")
    page.wait_for_timeout(350)
    restored=r.state()["interval"]["compare"]
    require(restored["original"]["tick"]==first+1 and restored["delta"]==delta,"Refresh changed the cursor")
    command(page,r,"compare.align",{})
    state=command(page,r,"seek",{"tick":first+1})["interval"]
    require(state["compare"]["original"]==state["compare"]["proposal"],"Return to cumulative clock")
    data["takeovers"]={}
    for side in ["proposal","original"]:
        press(page,"compare:take:"+side)
        page.keyboard.down("a")
        page.wait_for_timeout(290)
        page.keyboard.up("a")
        page.wait_for_timeout(280)
        taken=r.state()["interval"]["compare"]
        require(taken["takeover"]==side and taken[side]["tick"]>first+1, taken)
        if side=="proposal":
            shot(page,out/"takeover.png")
            page.keyboard.press("F8")
        else:
            press(page,"compare:back")
        page.wait_for_timeout(330)
        iv=r.state()["interval"]
        require(iv["id"]==ref and iv["compare"]["takeover"] is None and
                iv["compare"]["original"]["tick"]==iv["compare"]["proposal"]["tick"]==first+1,iv["compare"])
        data["takeovers"][side]=taken[side]
    status="changes" if flat else "accepted"
    press(page,"compare:"+status)
    press(page,"dismiss")
    store=Path(r.env["IFSCAPE_HOME"])/"userdata/feedback"
    require(len(list(store.glob("*"+SUFFIX)))==2, "Dismiss must have no side effect")
    press(page,"compare:"+status)
    page.locator("#decisionNote").fill("自动化模拟决定，仅供开发复测。")
    press(page,"recordDecision")
    page.wait_for_selector(".decision[data-decision="+status+"]")
    page.wait_for_timeout(320)
    shot(page,out/"decision.png")
    actual=cli("feedback","show",ref,"--select","/timeline",env=r.env)
    timeline=actual["selected"]["/timeline"]
    require([row["status"] for row in timeline]==["open","proposed",status] and
            timeline[2]["parent"]==timeline[1]["id"],timeline)
    require(len(list(store.glob("*"+SUFFIX)))==3 and all(digest(store/n)==v for n,v in before.items()),
            "Lost original or proposal")
    data.update(preserved=True,simulatedDecision=timeline[-1],id=ref,deltaTicks=delta)
    press(page,"compare:exit")
    require(page.locator("#engines iframe").count()==1,"Second player leaked")
    press(page,"review:library")
    page.locator('[data-ref="'+ref+'"]').click()
    page.wait_for_function("t=>document.querySelector('.receipt')?.textContent.includes(t)",
                           arg="继续调整" if flat else "已接受")
    data["reopened"]=True


def run(args,web,name):
    root=(args.work/name).resolve()
    out=(args.reports/name).resolve()
    home,ref=isolated(root,out)
    data={"browser":web.version,"engine":VERSION,"simulated":True}
    with server(root/"original",home,use_build=True) as r:
        page,errors=page_for(web,r,(1920,1080))
        try:
            play(page,r,out,data,name=="skyway",ref,root)
            require(not errors,errors)
        except Exception:
            print(errors,page.locator("body").inner_text()[-800:],flush=True)
            shot(page,out/"failed.png")
            raise
        finally:
            page.close()
    with server(root/"original",home,use_build=True,feedback=ref,proposal=root/"proposal") as r:
        page,errors=page_for(web,r)
        page.wait_for_selector(".comparing #candidate",timeout=20000)
        page.wait_for_timeout(380)
        iv=r.state()["interval"]
        require(iv["id"]==ref and iv["status"]==data["simulatedDecision"]["status"] and
                iv["compare"]["verified"] and not errors,"Cannot launch from the exact package")
        check_paused_clock(page,iv["compare"])
        data["directLaunch"]=True
        page.close()
    write_json(out/"review.json",{**data,"ok":True})
    print(name,"passed",data["deltaTicks"],data["simulatedDecision"]["status"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--reports",type=Path,required=True)
    p.add_argument("--game",choices=["skyway","ash"])
    args=p.parse_args()
    with browser() as web:
        for name in ([args.game] if args.game else ["skyway","ash"]):
            run(args,web,name)
