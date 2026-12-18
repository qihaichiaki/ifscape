"""Exercise independent cameras, manipulation, replay and disk conflicts on real project copies."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from browser import browser, cli, server, require, page_for, shot, write_json
from fixtures import arguments, build_web, prepare
from shell import wait_revision
from toolchain.inspection.compare import differences, OBSERVATIONS
from toolchain.projects.project import VERSION


def point(page, x, y, selector="#scenePixels"):
    box = page.locator(selector).bounding_box()
    return box["x"] + x*box["width"]/1280, box["y"] + y*box["height"]/720


def drag(page, a, b, button="left", modifier=None):
    if modifier:
        page.keyboard.down(modifier)
    page.mouse.move(*a)
    page.mouse.down(button=button)
    page.mouse.move(*b, steps=8)
    page.mouse.up(button=button)
    if modifier:
        page.keyboard.up(modifier)
    page.wait_for_timeout(260)


def inspect(running):
    until = time.perf_counter() + 5
    while True:
        s = running.state(True)
        if s["runtimeContent"] == s["content"] and s["runtime"] and s["trace"].get("recordedTicks") == s["ticks"]:
            return s
        if time.perf_counter() > until:
            raise AssertionError((s["revision"], s["ticks"], s["runtimeContent"], s["content"], s["notice"]))
        time.sleep(.08)


def change(page, path, value, component=0):
    field = page.locator(f'input[data-path="{path}"]').nth(component)
    field.fill(str(value))
    field.press("Enter")
    page.wait_for_timeout(300)


def press(page, action):
    page.locator(f'button[data-action="{action}"]').first.click()


def simple(r):
    return {k: v for k, v in r.items() if k not in OBSERVATIONS and k not in ("version", "generation", "content")}


def same(a, b, label):
    delta = differences(simple(a), simple(b), 0, 6)
    require(delta["ok"], (label, delta))
    return delta["compared"]


def command(page, running, op, args=None):
    reply = running.op(op, args)
    wait_revision(page, reply)
    return reply


def check_cameras(page, r, flat, out, report):
    steps = [{"op":"key", "key":"RIGHT" if flat else "W", "down":True},
             {"op":"advance", "frames":23}, {"op":"clear"}, {"op":"advance", "frames":3}]
    command(page, r, "drive", {"steps":steps})
    baseline = inspect(r)
    command(page, r, "stop")
    command(page, r, "drive", {"steps": steps[:2]})
    paused = inspect(r)
    key = "pilot" if flat else "head"
    p = [244, 360] if flat else [640, 540]
    if not flat:
        # The first pixel depends on the animated mesh. Find an actually visible point.
        p = visible_head(page)
    page.mouse.click(*point(page, *p))
    page.wait_for_selector(f'.node.selected[data-node="{key}"]')
    hit = r.op("pick", {"point":p})["result"]
    require(hit["id"] == key and hit["surface"] and hit["bounds"], hit)
    report["picked"] = hit
    page.keyboard.press("f")
    page.wait_for_timeout(260)
    focused = r.state()
    require(focused["editorCamera"] != focused["gameCamera"], "Focus did not move the observer")
    shot(page, out / "focus.png")
    press(page, "bookmarks")
    page.locator("#bookmarkName").fill("首个构图 · 近景")
    page.locator("#bookmarkName").press("Enter")
    page.wait_for_selector("[data-go]")
    press(page, "dismiss")
    a = point(page, 500, 300)
    drag(page, a, (a[0]+91, a[1]+25), "middle")
    page.mouse.wheel(0, -145)
    page.wait_for_timeout(300)
    require(r.state()["editorCamera"] != focused["editorCamera"], "No zoom or pan")
    if flat:
        press(page, "sceneOptions")
        page.get_by_role("menuitem", name="精灵图层").click()
        page.locator('.layer-row input[value="4"]').uncheck()
        page.wait_for_timeout(240)
        press(page, "dismiss")
        require(4 in r.state()["view"]["hiddenLayers"], "Layer not hidden")
        require(r.op("pick", {"point":p, "view":"game"})["result"]["id"] == "pilot", "Layer affected game")
        command(page, r, "view", {"hiddenLayers":[]})
    else:
        drag(page, a, (a[0]+50, a[1]+34), modifier="Alt")
        orbit = r.state()["editorCamera"]
        page.keyboard.press("v")
        page.wait_for_selector("#scene.flying")
        page.mouse.move(*a)
        page.mouse.down()
        page.keyboard.down("Shift")
        page.keyboard.down("w")
        page.keyboard.down("e")
        page.wait_for_timeout(220)
        page.mouse.move(a[0]-17,a[1]+13)
        page.keyboard.up("e")
        page.keyboard.up("w")
        page.keyboard.up("Shift")
        page.mouse.up()
        page.keyboard.press("v")
        page.wait_for_selector("#scene:not(.flying)")
        page.wait_for_timeout(300)
        require(r.state()["editorCamera"]["eye"] != orbit["eye"],"No flight")
        page.keyboard.press("y")
        page.wait_for_timeout(300)
        require(r.state()["editorCamera"]["ortho"], "No orthographic projection")
    command(page, r, "view", {"frustum":True, "colliders":True, "mode":"split"})
    shot(page, out / "observation.png")
    press(page, "bookmarks")
    page.locator("[data-go]").first.click()
    page.wait_for_timeout(260)
    restored = inspect(r)
    require(restored["editorCamera"] == focused["editorCamera"] and not restored["dirty"], "Bookmark changed game")
    require(restored["trace"]["steps"] == paused["trace"]["steps"], "Observation recorded gameplay")
    report["pausedCompared"] = same(restored["runtime"], paused["runtime"], "Observer changed game")
    command(page, r, "drive", {"steps":steps[2:]})
    final = inspect(r)
    report["sameInputCompared"] = same(final["runtime"], baseline["runtime"], "Independent camera changed game")
    require(final["trace"]["steps"] == steps, "Changed event order")
    command(page, r, "stop")
    command(page, r, "view", {"camera":{}, "frustum":False, "colliders":False, "mode":"scene"})


def visible_head(page):
    # Actual development host, no hard-coded entity geometry, and no editor internals.
    frame = next(f for f in page.frames if "/game/" in f.url)
    result = frame.evaluate("""() => {
      for(const y of [540,550,520,530,560,500,580,480,460])
        for(const x of [640,660,680,620,695,610,715]){
          const p=ifscape.control({op:'observe',point:[x,y]});
          if(p.pick?.id==='head')return [x,y];
        }
      return null;
    }""")
    require(result, "No sampled dragon head")
    return result


def check_gizmos(page, r, flat, out, report):
    key = "pilot" if flat else "head"
    page.locator(f'[data-node="{key}"]').click()
    press(page, "focus")
    page.wait_for_timeout(250)
    pivot = point(page, 640, 360)
    x,y = pivot
    count = len(inspect(r)["document"]["history"])
    for tool, field, start, end in [
        ("move", "position", (x+43,y), (x+87,y+3)),
        ("scale", "scale", (x,y), (x+35,y-8)),
        ("rotate", "rotation", (x+38,y+38), (x-8,y+54))]:
        press(page, "tool:"+tool)
        page.wait_for_timeout(240)
        drag(page, start, end)
        s = inspect(r)
        require(len(s["document"]["history"]) == count+1, (tool, s["changes"], s["selection"], s["revision"]))
        require(len(s["changes"]) == 1 and s["changes"][0]["path"] == f"/entities/{key}/{field}",
                (tool, s["changes"]))
        report[tool] = s["changes"][0]
        shot(page, out / (tool+".png"))
        page.keyboard.press("Control+z")
        page.wait_for_timeout(280)
        require(not inspect(r)["dirty"], "A drag should only need one undo")
    press(page, "tool:move")
    press(page, "space")
    page.wait_for_timeout(200)
    require(r.state()["view"]["space"]=="local", "No local space")
    if flat:
        # A single reusable prefab instance, followed by an alpha-aware pick.
        command(page, r, "view", {"camera":{}})
        page.locator('[data-node="wind2"]').click()
        change(page, "/entities/wind2/scale", 1.5)
        change(page, "/entities/wind2/position", 792)
        hit = r.op("pick", {"point":[792,200],"rect":[700,124,184,152]})["result"]
        require(any(c["id"]=="wind2" for c in hit["coverage"]), hit)
        require(r.state(True)["document"]["values"]["entities"]["wind1"]["scale"] == [1,1,1], "Prefab leak")
        command(page, r, "discard")
    else:
        change(page, "/entities/head/scale", 1.25)
        change(page, "/entities/head/position", .75)
        child = inspect(r)["runtime"]["entities"]["eyes"]
        require(abs(child["worldPosition"][0]-.75)<1e-4, child["worldPosition"])
        command(page, r, "discard")
    command(page, r, "view", {"space":"world","camera":{}})

def save(page, r):
    page.keyboard.press("Control+s")
    page.wait_for_selector(".save-row")
    page.wait_for_timeout(180)
    press(page, "confirmSave")
    page.wait_for_selector("#modal", state="hidden", timeout=4000)
    actual = inspect(r)
    require(not actual["dirty"] and actual["stamp"]==actual["lastSave"]["after"], "Failed to save")
    return actual


def check_save(page, r, game, flat, out, report):
    key = "speed" if flat else "ringCm"
    field = "/config/"+key
    original = game.game["config"][key]
    proposal = original + (24 if flat else 5)
    if flat:
        command(page,r,"drive",{"steps":[{"op":"key","key":"RIGHT","down":True},
                {"op":"advance","frames":30},{"op":"clear"},{"op":"advance","frames":1}]})
        old = inspect(r)["runtime"]["entities"]["pilot"]["position"][0]
    change(page,field,proposal)
    expected = inspect(r)
    require(expected["runtime"]["config"][key]==proposal,"New parameter did not execute")
    if flat:
        press(page, "replay")
        page.wait_for_timeout(350)
        now = inspect(r)
        require(now["ticks"]==31 and now["runtime"]["entities"]["pilot"]["position"][0]>old, "Replay stale")
        report["retuned"]={"newX":now["runtime"]["entities"]["pilot"]["position"][0],"oldX":old,"ticks":31}
    press(page,"stop")
    press(page,"keepStop")
    page.wait_for_timeout(300)
    require(inspect(r)["dirty"], "Lost edits on stop")
    scene = game.path/game.game["scene"]
    before = scene.read_bytes()
    altered = before + b"  \n"
    scene.write_bytes(altered)
    try:
        press(page,"save")
        page.wait_for_selector(".save-row")
        press(page,"confirmSave")
        page.wait_for_function("document.getElementById('saveError')?.textContent.length>0")
        shot(page,out/"conflict.png")
        require(scene.read_bytes()==altered and inspect(r)["dirty"], "Lost independent change")
        press(page,"dismiss")
    finally:
        if scene.read_bytes()==altered:
            scene.write_bytes(before)
    change_id = "wind2" if flat else "standards"
    page.locator(f'[data-node="{change_id}"]').click()
    change(page, f"/entities/{change_id}/position", 758 if flat else .125)
    require(len(inspect(r)["changes"])==2, "Missing second edit")
    saved=save(page,r)
    require(len(saved["lastSave"]["files"])==2, "Save scope")
    shot(page,out/"saved.png")
    report["save"] = saved["lastSave"]
    page.reload()
    page.wait_for_selector("#busy[hidden]",state="attached")
    require(page.locator(f'input[data-path="{field}"]').input_value()==str(proposal), "Refresh lost data")
    change(page,field,proposal+1)
    press(page,"stop")
    press(page,"dropStop")
    page.wait_for_timeout(320)
    require(not inspect(r)["dirty"], "Stop and discard did not restore source")
    return saved["stamp"]

def run(args, web, name):
    which = args.work / name
    out = args.reports/name
    game = prepare(getattr(args,name), args.work, name)
    binary = build_web(game,args.work,args.reuse)
    home = which / ("settings-"+str(time.time_ns()))
    home.mkdir()
    report = {"game":game.id, "browser":web.version, "version":VERSION}
    flat = name=="skyway"
    with server(game.path,home,build_dir=binary,use_build=True) as r:
        page,errors=page_for(web,r)
        try:
            check_cameras(page,r,flat,out,report)
            check_gizmos(page,r,flat,out,report)
            stamp = check_save(page,r,game,flat,out,report)
        except Exception:
            shot(page,out/"failed.png")
            print("browser",errors,page.locator("body").inner_text()[-500:],flush=True)
            raise
        require(not errors,errors)
        page.close()
    # Rebuild from the saved disk files, start a second editor and read via an independent CLI process.
    with server(game.path,home,build_dir=binary) as next_run:
        page,errors=page_for(web,next_run)
        state = inspect(next_run)
        require(state["stamp"]==stamp and not state["dirty"] and state["bookmarks"],"Reopen lost save/bookmark")
        headless = cli("studio","project",game.path,"--op","state",env=next_run.env)
        require(headless["stamp"]==stamp==headless["lastSave"]["after"],"No shared provenance")
        require(not errors, errors)
        shot(page,out/"reopened.png")
        page.close()
    report.update(ok=True, freshBuild=True, externalConflict=True, retainedInput=True, groupedUndo=True)
    write_json(out/"editing.json",report)
    print(name,"passed",report["sameInputCompared"],"values",flush=True)


if __name__ == "__main__":
    cli_parser = arguments(__doc__)
    cli_parser.add_argument("--game", choices=["skyway","ash"])
    options=cli_parser.parse_args()
    with browser() as web:
        for name in ([options.game] if options.game else ["skyway","ash"]):
            run(options,web,name)
