"""Local collaboration, layout and keyboard smoke checks in real Chromium."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile
import time

from browser import browser, cli, server, require, page_for, shot, scratch_dir, write_json
from toolchain.projects.project import Project, VERSION


def check_layout(page, name):
    result = page.evaluate("""() => {
        const rect=id=>document.getElementById(id).getBoundingClientRect();
        const views=rect('views'), game=rect('scenePixels');
        const gaps=[views.left-rect('left').right,rect('right').left-views.right,rect('bottom').top-views.bottom];
        const missed=Array.from(document.querySelectorAll('#tools button,#menu button,#viewbar button,.tabs .tab'))
          .filter(b=>b.offsetWidth&& !b.disabled).filter(b=>{
            const r=b.getBoundingClientRect();
            const el=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
            return !b.contains(el);
          }).map(b=>b.title);
        const node=document.querySelector('#panel-tree .node.selected')?.getBoundingClientRect();
        const tree=document.querySelector('#panel-tree .treebody')?.getBoundingClientRect();
        if(node && tree && (node.top<tree.top-1 || node.bottom>tree.bottom+1))
            missed.push('selected tree row');
        return {density:devicePixelRatio,viewport:[innerWidth,innerHeight],gaps,missed,
          canvas:[game.width,game.height],frame:[views.width,views.height],
          overflow:document.body.scrollWidth>innerWidth||document.body.scrollHeight>innerHeight};
    }""")
    require(not result["overflow"] and min(result["gaps"]) >= 0 and min(result["canvas"]) > 100
            and not result["missed"], (name, result))
    return result


def wait_revision(page, result):
    page.wait_for_function("n=>document.querySelector('.revision')?.textContent==='r'+n", arg=result["revision"])


def exercise(web, project, root, out, target, reuse):
    info = {"resolution": {}}
    with server(project.path, root, use_build=reuse, build_dir=target) as running:
        info["serverMs"] = running.info["startupMs"]
        t = time.perf_counter()
        page, errors = page_for(web, running, (1920, 1080))
        info["firstPageMs"] = round((time.perf_counter()-t)*1000, 2)
        shot(page, out / "workspace.png")
        require(len(cli("studio", "sessions", env=running.env)["sessions"]) == 1, "Missing active collaboration")
        page.locator('[data-action="collaborate"]').click()
        page.wait_for_selector('[data-action="collaborate"]:not(.enabled)')
        require(not cli("studio", "sessions", env=running.env)["sessions"], "Private session visible")
        page.locator('[data-action="collaborate"]').click()
        page.wait_for_selector('[data-action="collaborate"].enabled')
        page.locator('[data-action="play"]').first.click()
        page.wait_for_function("document.querySelector('#studio').classList.contains('playing')")
        page.keyboard.down("ArrowRight")
        page.wait_for_timeout(300)
        page.keyboard.press("F6")
        page.keyboard.up("ArrowRight")
        page.wait_for_function("document.querySelector('#studio').classList.contains('paused')")
        page.locator('[data-action="view:split"]').click()
        page.locator('[data-node="pilot"]').click()
        page.wait_for_selector('input[data-path="/entities/pilot/position"]')
        page.wait_for_timeout(280)
        start = running.state(True)
        require(start["connected"] and start["selection"] == "pilot" and start["ticks"] == start["frame"] > 0
                and not start["playing"] and not start["runtime"]["input"]["keys"], "Selection or input mismatch")
        require(start["trace"]["recordedTicks"] == start["ticks"], "Recording did not follow game time")
        info["paused"] = {key: start[key] for key in ("ticks","frame","generation","selection","dimension","tool")}
        updated = running.op("edit", {"path": "/config/speed", "value": 276}, base=start["revision"])
        wait_revision(page, updated)
        page.wait_for_function("document.querySelector('[data-path=\"/config/speed\"]').value==='276'")
        page.wait_for_timeout(300)
        require(running.state(True)["runtime"]["config"]["speed"] == 276, "CLI edit did not reach player")
        stale = running.op("edit", {"path": "/config/speed", "value": 223}, base=start["revision"], code=1)
        require(stale["error"]["code"] == "stale_revision", stale)
        shot(page, out / "edited.png")
        page.keyboard.press("Control+z")
        page.wait_for_function("document.querySelector('[data-path=\"/config/speed\"]').value==='240'")
        require(not running.state()["dirty"], "UI undo not synchronized")
        page.keyboard.press("Control+y")
        page.wait_for_function("document.querySelector('[data-path=\"/config/speed\"]').value==='276'")
        page.reload()
        page.wait_for_selector("#busy[hidden]", state="attached", timeout=30000)
        require(page.locator('input[data-path="/config/speed"]').input_value() == "276", "Lost draft after refresh")
        page.locator('[data-action="undo"]').first.click()
        page.wait_for_function("document.querySelector('[data-path=\"/config/speed\"]').value==='240'")
        view = running.op("view", {"mode":"scene"})
        wait_revision(page, view)
        report = running.op("step", {"frames":7})
        require(report["result"]["frame"] == 7, report)
        capture = running.cli("capture", "--out", out / "cli-frame.png")
        require([capture["width"], capture["height"]] == [1280,720], "Wrong pixel dimensions")
        info.update(undo=True, staleRejected=True, refresh=True, privateOptOut=True, cliFrame=report["result"]["frame"])
        handle = page.locator('#split-left').bounding_box()
        left_before = page.locator('#left').bounding_box()["width"]
        page.mouse.move(handle["x"]+1,handle["y"]+30)
        page.mouse.down()
        page.mouse.move(handle["x"]+51,handle["y"]+30)
        page.mouse.up()
        page.wait_for_timeout(300)
        require(page.locator('#left').bounding_box()["width"] == left_before+50, "Splitter")
        page.locator('[data-tab="history"]').drag_to(page.locator("#right"))
        page.wait_for_selector('#right [data-tab="history"]')
        page.locator('[data-tab="history"]').click(button="right")
        with page.expect_popup() as p:
            page.get_by_role('menuitem', name="拆到独立窗口").click()
        detached = p.value
        detached.wait_for_selector('#panel-history')
        shot(detached, out / "detached.png")
        detached.locator('#dockAgain').click()
        page.wait_for_selector('#bottom [data-tab="history"]')
        page.locator('[data-tab="tree"]').click(button="right")
        with page.expect_popup() as tree_window:
            page.get_by_role('menuitem', name="拆到独立窗口").click()
        tree = tree_window.value
        tree.wait_for_selector('[data-node="wind2"] small')
        for number in (1,2,3):
            label = tree.locator(f'[data-node="wind{number}"] small')
            require(label.is_visible() and label.inner_text() == f"wind{number}", "Identically named objects need IDs")
        tree.locator('[data-node="wind2"]').click(button="right")
        tree.get_by_role('menuitem', name="检查对象").click()
        page.wait_for_selector('input[data-path="/entities/wind2/position"]')
        require(not page.locator('#popup').is_visible(), "Menu in another window")
        tree.close()
        page.wait_for_selector('#left [data-tab="tree"]')
        info["detachedMenu"] = True
        page.locator('[data-tab="inspector"]').click()
        page.locator('[data-tab="assets"]').click()
        page.locator('[data-action="settings"]').click()
        page.wait_for_selector(".setting-grid")
        require(page.locator(".setting-grid>div").count() == 11, "Locations missing")
        listing = page.locator(".setting-grid")
        button = page.locator('[data-action="togglePaths"]')
        full = listing.inner_text()
        require(str(root) in full, "Actual absolute paths not visible by default")
        button.click()
        require(str(root) not in listing.inner_text() and "数据根 / feedback" in listing.inner_text()
                and listing.locator("button:enabled").count() == 0, "Private setting shown while sharing")
        shot(page, out / "locations.png")
        button.click()
        require(listing.inner_text() == full, "Lost full file locations")
        info["hiddenPaths"] = True
        page.locator('[data-action="path:feedback"]').click()
        page.locator('#pathInput').fill(str(root / "意见 feedback"))
        page.locator('[data-action="previewPath"]').click()
        page.get_by_text("应用设置", exact=True).click()
        page.wait_for_selector('.setting-grid')
        result = cli("paths","get","feedback",env=running.env)
        require(Path(result["paths"]["feedback"]["path"]) == root / "意见 feedback", "UI locations")
        require("意见 feedback" in listing.inner_text(), "Actual custom location missing")
        button.click()
        require("意见 feedback" not in listing.inner_html() and str(root) not in listing.inner_html(),
                "Custom location leaked through the settings list")
        page.locator('#modal [data-action="dismiss"]').click()
        info.update(detachAndDock=True, resize=True, paths=True)
        page.reload()
        page.wait_for_selector("#busy[hidden]", state="attached", timeout=30000)
        require(page.locator('#left').bounding_box()["width"] == left_before+50, "Layout not restored")
        page.locator('[data-action="layouts"]').click()
        page.get_by_role('menuitem',name='恢复默认布局').click()
        page.wait_for_function("document.getElementById('left').clientWidth===240")
        for label, width, height, dpr in [
                ("1080p",1920,1080,1), ("1440p",2560,1440,1), ("4k",3840,2160,1),
                ("scaled-125",1536,864,1.25), ("scaled-150",1706,960,1.5), ("scaled-200",1920,1080,2),
                ("narrow",900,640,1), ("compact",760,580,1)]:
            tab, problems = page_for(web,running,(width,height),dpr)
            info["resolution"][label]=check_layout(tab,label)
            shot(tab,out/(label+".png"))
            require(not problems, problems)
            tab.close()
        page.wait_for_function("document.getElementById('busy').innerText.includes('已接管')")
        require(not errors, errors)
        page.close()
    require(not cli("studio","sessions",env=running.env)["sessions"], "Session registration retained")
    info.update(closed=True,ok=True)
    return info


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--reuse", action="store_true")
    parser.add_argument("--desktop", action="store_true", help="Also move isolated test windows between Windows displays")
    args=parser.parse_args()
    project=Project.load(str(args.project))
    require(project.id=="skyway", "Use a copy of skyway")
    config=project.path/"game.json"
    original=config.read_bytes()
    target=project.build_dir("web",None,True)
    with tempfile.TemporaryDirectory(prefix="shell-",dir=scratch_dir()) as tmp, browser() as web:
        result=exercise(web,project,Path(tmp),args.reports,target,args.reuse)
        result.update(version=VERSION, browser=web.version, unchangedSource=config.read_bytes()==original)
    result["desktop"] = {"tested": False, "reason": "notRequested"}
    if args.desktop:
        import displays
        with tempfile.TemporaryDirectory(prefix="screens-", dir=scratch_dir()) as tmp:
            result["desktop"] = displays.run(project, Path(tmp), args.reports, target)
    require(result["unchangedSource"] and config.read_bytes() == original, "Preview edited game.json")
    write_json(args.reports/"shell.json",result)
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
