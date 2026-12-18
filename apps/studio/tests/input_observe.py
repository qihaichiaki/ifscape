"""Focused keyboard / composition, clean handoff, and transformed pixel-level picking."""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from browser import browser, server, require, page_for, shot, write_json, scratch_dir
from editing import point, press, inspect, command
from toolchain.projects.project import Project, VERSION, read_object


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--reuse", action="store_true")
    args = p.parse_args()
    project = Project.load(str(args.project))
    require(project.id == "skyway", "Use a copy of skyway")
    with tempfile.TemporaryDirectory(dir=scratch_dir()) as root, browser() as web, \
            server(project.path, Path(root), build_dir=project.build_dir("web", None, True),
                   use_build=args.reuse) as running:
        page, issues = page_for(web, running)
        press(page, "view:split")
        page.wait_for_timeout(280)
        press(page, "play")
        page.wait_for_function("document.activeElement.id==='game'")
        page.keyboard.down("ArrowRight")
        page.wait_for_timeout(180)
        page.locator("#find").click()
        page.keyboard.up("ArrowRight")
        page.keyboard.insert_text("飞邮艇")
        page.keyboard.press("e")
        page.locator("#find").dispatch_event("keydown", {"isComposing":True, "code":"KeyR","key":"r"})
        page.locator("#find").fill("飞邮艇")
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(230)
        page.mouse.move(*point(page, 570, 440))
        page.mouse.down(button="middle")
        page.mouse.move(*point(page, 710, 490))
        page.mouse.up(button="middle")
        press(page, "pause")
        page.wait_for_timeout(350)
        s = inspect(running)
        trace = s["trace"]["steps"]
        require(not s["runtime"]["input"]["keys"] and not s["runtime"]["input"]["buttons"], "Held after blur")
        require(s["tool"]=="move" and s["ticks"]>4 and s["editorCamera"]!=s["gameCamera"], "No isolated observation")
        require([a["op"] for a in trace if a["op"]!="advance"]==["key", "clear"] and
                next(a for a in trace if a["op"]=="key")["key"]=="RIGHT", trace)
        shot(page,args.reports/"focus-handoff.png")
        command(page,running,"stop")
        command(page,running,"view",{"camera":{"center":[460,280],"zoom":1.4}})
        command(page,running,"applyCamera")
        require(inspect(running)["gameCamera"]["center"]==[460,280], "Explicit camera application")
        command(page,running,"undo")
        s=inspect(running)
        require(not s["dirty"] and s["gameCamera"]["center"]==[640,360], "Undo camera")
        # Replace only the sandbox's mounted scene to append a rotated, scaled parent.
        # The original directory and CLI document remain byte-identical.
        name=project.game["scene"]
        scene=read_object(project.path/name)
        scene["entities"].append({"id":"test-parent","position":[420,300,0],"rotation":[0,0,90],"scale":[2,1,1]})
        pilot=next(e for e in scene["entities"] if e["id"]=="pilot")
        pilot.update(parent="test-parent",position=[24,16,0],scale=[1.5,.8,1])
        frame=next(f for f in page.frames if "/game/" in f.url)
        result=frame.evaluate("""data=>{
          const r=ifscape.patchFiles(data,'reloadData');
          if(!r.ok)return r;
          const sample=(x,y,hidden=[])=>ifscape.control({op:'observe',point:[x,y],hidden}).pick;
          return {ok:true,e:r.final.entities.pilot,center:sample(404,348),end:sample(404,473),
                  under:sample(404,348,['pilot']),outside:sample(471,348)};
        }""", {name:scene})
        require(result["ok"] and result["center"]["id"]==result["end"]["id"]=="pilot" and
                result["under"]["id"]!="pilot" and result["outside"]["id"]!="pilot",result)
        local=result["center"]["surface"]["local"]
        require(abs(local[0]-1/6)<.0001 and abs(local[1]+.625)<.0001,local)
        require(not issues,issues)
        page.close()
        write_json(args.reports/"input.json",{"ok":True,"browser":web.version,"version":VERSION,
                  "realKeys":trace,"observerCameraAppliedAndUndone":True,"hierarchy":result})
        print("focus, blur, observer, input, parent-space pick passed",local)


if __name__=="__main__":
    main()
