"""Measure Studio at the actual game canvas and the Wasm presenter, using an isolated Skyway copy."""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import socket
import time
from urllib.parse import urlsplit

from browser import ROOT, browser, cli, server, page_for, require, shot, write_json
from editing import command, press, same
from fixtures import copy_game
from interval import key, frames
from toolchain.build.identity import identify
from toolchain.projects.project import VERSION, read_object


# Observe successful canvas submissions and independent game frame numbers.
# Never replace RAF, browser time, input, game state, playback or sound.
PROBE = """
()=> {
  window.audit={game:[],candidate:[],audio:[]};
  for(const id of ['game','candidate']){
    const ctx=document.getElementById(id+'Pixels').getContext('2d'),draw=ctx.drawImage;
    ctx.drawImage=function(...args){
      const result=draw.apply(this,args);
      audit[id].push({t:performance.now(),tick:audit.frame});
      return result;
    };
  }
  const api=frames[0].ifscape,control=api.control;
  api.control=function(request){
    const result=control.call(this,request);
    if(result.ok && result.final){
      const before=audit.frame||0;
      audit.frame=result.final.frame;
      const replay=request.op==='replayTo';
      if(replay)audit.audio=[];
      for(const row of result.audioEvents||[])audit.audio.push({...row,tick:row.tick+(replay?0:before)});
    }
    return result;
  };
  window.inspectPlayer=()=>frames[0].ifscape.inspect();
  const game=document.querySelector('#gamePixels'),encode=game.toDataURL;
  game.toDataURL=function(...args){
    audit.capture={visible:audit.game.at(-1).tick,actual:inspectPlayer().frame};
    return encode.apply(this,args);
  };
  window.frameInfo=()=>{
    const state=inspectPlayer();
    return {now:performance.now(),draws:audit.game.length,pair:audit.candidate.length,
      runtime:state.performance.renderedFrames,tick:state.frame,
      ui:['previewFps','previewMs','previewSteps'].map(id=>+document.getElementById(id).textContent),
      toolbar:document.getElementById('previewButton').title};
  };
}
"""


def open_panel(page):
    if page.locator("#previewPanel").is_hidden():
        page.locator("#previewButton").click()
    page.wait_for_selector("#previewPanel")


def limit(page, cap):
    open_panel(page)
    if cap in (0, 30, 60):
        page.locator(f'#previewPanel [data-limit="{cap}"]').click()
    else:
        page.locator("#previewCustom").fill(str(cap))
        page.locator("#previewSet").click()
    page.wait_for_selector(f'#previewButton[data-limit="{cap}"]')
    page.wait_for_selector("#previewSet:enabled")


def wait_reading(page):
    page.wait_for_selector('#previewButton[data-state="running"]')


def reading(r):
    path = "/metrics/preview"
    return r.cli("state", "--full", "--select", path)["selected"][path]


def independently_check(row, draws):
    # Recover the exact rolling sample endpoints from the drawImage observer.
    i, j = [min(range(len(draws)), key=lambda n: abs(draws[n]["t"]-row[k])) for k in ("fromMs", "toMs")]
    ms = draws[j]["t"]-draws[i]["t"]
    require(j > i and j-i == row["intervals"] == row["frames"]-1 and abs(ms-row["windowMs"]) < 2,
            ("Sample window disagrees with game surface", i, j, ms, row))
    steps = draws[j]["tick"]-draws[i]["tick"]
    values = {"fps": 1000*(j-i)/ms, "intervalMs": ms/(j-i), "stepsPerSecond": 1000*steps/ms}
    require(steps == row["steps"] and all(abs(row[k]-v) < .25 for k, v in values.items()),
            ("Reported rates did not match drawing", row, values))
    return {k: round(v, 3) for k, v in values.items()}


def measure(page, r, cap, duration, *, mode="review", speed=1):
    wait_reading(page)
    start = page.evaluate("frameInfo()")
    page.wait_for_timeout(duration*1000)
    end = page.evaluate("frameInfo()")
    snapshot = page.evaluate("inspectPlayer()")
    current = reading(r)
    require(current["state"] == "running" and current["mode"] == mode and current["speed"] == speed
            and current["limit"] == cap, current)
    ms = end["now"]-start["now"]
    stats = {k: end[k]-start[k] for k in ("draws", "runtime", "pair", "tick")}
    draws, ticks = stats["draws"], stats["tick"]
    require(draws == stats["runtime"] and stats["pair"] == (draws if mode == "compare" else 0),
            ("Studio and engine submission counts disagree", stats))
    expected = 60*speed
    require(abs(ticks*1000/ms-expected) < 1.5, ("Unexpected simulation speed", stats, ms))
    target = min(cap or 60, expected)
    require(target*.75 < draws*1000/ms < target+1, ("Unexpected presentation rate", stats, ms))
    observed = page.evaluate("audit.game")
    check = independently_check(current, observed)
    fps, interval, rate = end["ui"]
    require(abs(fps-draws*1000/ms) < 5 and abs(fps*interval-1000) < 10 and abs(rate-expected) < 3,
            ("UI disagrees with submission counts", end, stats, ms))
    result = {**stats, "elapsedMs": round(ms, 2), "fps": round(draws*1000/ms, 3),
              "stepRate": round(ticks*1000/ms, 3), "ui": end["ui"], "toolbar": end["toolbar"],
              "cli": current, "independentWindow": check}
    print(mode, cap, result["elapsedMs"], ticks, draws, end["toolbar"], flush=True)
    return result, snapshot


def panel_layout(page, r, out):
    # Check the game rectangle, button hit targets and overflow after each
    # resize. Hiding a dock must not push settings onto the transport.
    def check(width, height, placement):
        page.set_viewport_size({"width": width, "height": height})
        open_panel(page)
        page.wait_for_selector(f'#previewPanel[data-placement="{placement}"]')
        page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true))))")
        size = page.evaluate("""()=>{
          const panel=document.querySelector('#previewPanel'),rect=panel.getBoundingClientRect();
          const game=document.querySelector('#gamePixels').getBoundingClientRect();
          const controls=document.querySelectorAll(
            '#viewbar button,#previewPanel button,#previewPanel input,#tools button,.transport button');
          const accessible=Array.from(controls).every(b=>{
            const r=b.getBoundingClientRect();
            return b.disabled||!r.width||b.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
          });
          return {accessible,placement:panel.dataset.placement,width:rect.width,
                  inside:rect.left>=0&&rect.top>=0&&rect.right<=innerWidth&&rect.bottom<=innerHeight
                    &&panel.scrollWidth===panel.clientWidth,
                  beside:rect.left>=game.right||rect.right<=game.left||rect.top>=game.bottom};
        }""")
        require(size["accessible"] and size["inside"] and (placement == "overlay" or size["beside"]),
                (width, height, size))
        return size

    sizes = {str(w): check(w, h, "right") for w, h in
             ((1366, 768), (1024, 768), (900, 600), (800, 580), (768, 480))}
    page.set_viewport_size({"width": 760, "height": 580})
    page.keyboard.press("F5")
    limit(page, 30)
    wait_reading(page)
    sizes["760"] = check(760, 580, "right")
    shot(page, out/"preview-small.png")
    page.keyboard.press("F6")
    original = r.state(True)["layout"]
    layout = deepcopy(original)
    for key, placement in (("right", "left"), ("left", "bottom")):
        layout["hidden"].extend(layout["docks"][key])
        layout["docks"][key] = []
        if placement == "bottom":
            layout["tabs"]["bottom"] = "timeline"
        command(page, r, "layout", layout)
        sizes[placement] = check(760, 580, placement)
    page.keyboard.press("Shift+Space")
    sizes["maximized"] = check(760, 580, "overlay")
    page.keyboard.press("Escape")
    page.wait_for_selector("#previewPanel", state="hidden")
    page.keyboard.press("Shift+Space")
    command(page, r, "layout", original)
    sizes["1600"] = check(1600, 900, "right")
    return sizes


def live(page, r, out):
    page.keyboard.press("F5")
    page.wait_for_function("document.activeElement.id==='game'")
    wait_reading(page)
    page.keyboard.down("ArrowRight")
    limit(page, 30)
    require(page.evaluate("document.activeElement.id==='game' && inspectPlayer().input.keys.length>0"),
            "A mouse preset stole a held key")
    page.keyboard.up("ArrowRight")
    previous = page.evaluate("inspectPlayer().generation")
    page.keyboard.press("r", delay=4)
    page.wait_for_function("n=>inspectPlayer().generation>n", arg=previous)
    page.keyboard.press("F6")
    page.wait_for_selector('#previewButton[data-state="paused"]')
    page.wait_for_timeout(250)
    state = r.state(True)
    edges = [op for op in state["trace"]["steps"] if op["op"] != "advance"]
    expected = [key("RIGHT", True), key("RIGHT", False), key("R", True), key("R", False)]
    # Pausing before the next tick also releases any still-pending edges.
    require(edges in (expected, [*expected, {"op": "clear"}])
            and not state["runtime"]["input"]["keys"], ("Short press or release lost", edges))
    before = state["ticks"]
    page.keyboard.press("F7")
    page.wait_for_timeout(270)
    after = r.state(True)
    require(after["ticks"] == before+1 and after["metrics"]["preview"]["fps"] is None,
            ("Single step or paused metric", after["ticks"]))
    frozen = page.evaluate("inspectPlayer().performance.renderedFrames")
    capture = r.cli("capture", "--view", "game", "--out", out/"paused.png")
    require((capture["width"], capture["height"]) == (1280, 720)
            and page.evaluate("inspectPlayer().performance.renderedFrames") == frozen,
            "A paused screenshot submitted another game frame")
    # Source pixels must be unaffected by the expanded statistics panel.
    rgb = page.evaluate("""()=> {
      const source=frames[0].document.querySelector('#canvas'),game=document.querySelector('#gamePixels');
      const c=document.createElement('canvas');c.width=game.width;c.height=game.height;
      const ctx=c.getContext('2d',{alpha:false});ctx.drawImage(source,0,0);
      return c.toDataURL()===game.toDataURL();
    }""")
    require(rgb, "Studio overlays entered the captured game image")
    encoded = page.evaluate("document.querySelector('#gamePixels').toDataURL().split(',')[1]")
    require((out/"paused.png").read_bytes() == base64.b64decode(encoded), "CLI pixels changed")
    limit(page, 5)
    page.keyboard.press("F5")
    wait_reading(page)
    r.cli("capture", "--view", "game", "--out", out/"playing.png")
    page.keyboard.press("F6")
    playing = page.evaluate("audit.capture")
    require(playing["visible"] == playing["actual"] > after["frame"], ("Stale throttled capture", playing))
    sizes = panel_layout(page, r, out)
    page.keyboard.press("Shift+F5")
    page.wait_for_function("inspectPlayer().frame===0")
    limit(page, 0)
    return {"edges": edges, "before": before, "after": after["ticks"], "cleanPixels": rgb,
            "playingCapture": playing, "sizes": sizes}


def single(page, r, out, seconds):
    # Cross the first wind ring repeatedly. Alternate laps trigger a sound,
    # with no generation reset or automatic end to mask drift.
    steps = [key("RIGHT", True), frames(50), key("RIGHT", False),
             key("LEFT", True), frames(50), key("LEFT", False)]*36
    command(page, r, "drive", {"steps": steps})
    expected = page.evaluate("audit.audio")
    require(len(expected) > 10, "Expected moving, audible input")
    command(page, r, "freeze")
    command(page, r, "interval", {"start": 0, "focus": 100, "end": sum(s.get("frames", 0) for s in steps)})
    command(page, r, "seek", {"tick": 0})
    open_panel(page)
    press(page, "review:toggle")
    results, checkpoints = [], []
    for i, cap in enumerate((0, 30, 60, 0)):
        if i:
            limit(page, cap)
        else:
            open_panel(page)
        info, state = measure(page, r, cap, seconds)
        results.append(info)
        checkpoints.append(state)
        if cap == 30:
            shot(page, out/"preview-30.png")
            page.keyboard.press("Escape")
            shot(page, out/"toolbar-30.png")
    page.keyboard.press("F6")
    page.wait_for_selector('#previewButton[data-state="paused"]')
    end = page.evaluate("inspectPlayer().frame")
    actual = page.evaluate("audit.audio")
    require(actual == [row for row in expected if row["tick"] <= end], ("Audio changed", actual, end))
    command(page, r, "seek", {"tick": 0})
    for info, state in zip(results, checkpoints):
        command(page, r, "seek", {"tick": state["frame"]})
        info["verifiedTick"] = state["frame"]
        info["stateFields"] = same(state, page.evaluate("inspectPlayer()"), "Same tick diverged")
    command(page, r, "seek", {"tick": 0})
    limit(page, 24)
    press(page, "review:toggle")
    open_panel(page)
    custom, _ = measure(page, r, 24, 2)
    page.locator("#rate").select_option("0.25")
    open_panel(page)
    page.wait_for_timeout(350)
    slow, _ = measure(page, r, 24, 2, speed=.25)
    page.keyboard.press("F6")
    page.locator("#rate").select_option("1")
    limit(page, 30)
    page.locator("#previewCompact").check()
    page.wait_for_selector("#previewButton.compact")
    return {"continuous": results, "audio": actual, "endTick": end, "custom": custom, "slow": slow}


def pair(page, r, project, work, out, jobs, store):
    command(page, r, "interval", {"start": 0, "focus": 100, "end": 325})
    command(page, r, "seek", {"tick": 100})
    ref = command(page, r, "feedback.save", {"note": "合成测试 · 复核预览上限与双侧步序。"})["result"]["id"]
    prop = copy_game(project.path, work/"proposal")
    script = prop.path/"assets/scripts/main.lua"
    raw = script.read_bytes()
    marker = b'ctx.play("assets/audio/gust.wav", 0.6)'
    require(raw.count(marker) == 1, "Skyway sound fixture changed")
    script.write_bytes(raw.replace(marker, marker.replace(b"0.6", b"0.35")))
    build = work/"build/proposal-dev"
    cli("feedback", "propose", ref, "--project", prop.path, "--store", store, "-p", "web",
        "--note", "模拟提案 · 降低风环声。", "--build-dir", work/"build/proposal-test", "-j", jobs,
        env=r.env, entry=r.entry)
    cli("build", prop.path, "--dev", "-p", "web", "--build-dir", build, "-j", jobs, env=r.env, entry=r.entry)
    args = {"ref": ref, "project": str(prop.path), "buildDir": str(build), "noBuild": True}
    result = command(page, r, "compare.open", args)["result"]
    require(result["verified"] and result["measurement"]["audioChanges"]["total"], "Proposal not verified")
    command(page, r, "seek", {"tick": 0})
    press(page, "review:toggle")
    open_panel(page)
    page.evaluate("""()=>{
        audit.labels=new Set();
        const frames=id=>document.querySelector(id).textContent.split('　').at(-1);
        const check=()=>{
            const a=frames('#gameLabel'),b=frames('#candidateLabel');
            if(a!==b)audit.mismatch=[a,b];
            audit.labels.add(a);
            audit.watch=requestAnimationFrame(check);
        };
        check();
    }""")
    measured, _ = measure(page, r, 30, 2, mode="compare")
    checks = page.evaluate("""()=>{
        cancelAnimationFrame(audit.watch);
        return {distinct:audit.labels.size,mismatch:audit.mismatch};
    }""")
    require(checks["distinct"] > 20 and not checks.get("mismatch"), ("A/B labels out of sync", checks))
    shot(page, out/"paired-30.png")
    page.keyboard.press("F6")
    page.wait_for_selector('#previewButton[data-state="paused"]')
    page.wait_for_timeout(300)
    state = r.state()["interval"]
    sides = state["compare"]
    require(sides["original"]["tick"] == sides["proposal"]["tick"] == state["tick"],
            "A/B lost sync at pause")
    command(page, r, "step")
    a, b = page.evaluate("Array.from(document.querySelectorAll('#engines iframe'),f=>f.contentWindow.ifscape.inspect().frame)")
    require(a == b == state["tick"]+1, ("A/B did not step together", a, b, state["tick"]))
    widths = [1366, 1024, 900, 760, 1600]
    for width in widths:
        page.set_viewport_size({"width": width, "height": 900 if width == 1600 else 720})
        page.wait_for_function("""()=>{
          const bar=document.querySelector('.pairbar');
          return bar.scrollWidth===bar.clientWidth && Array.from(bar.querySelectorAll('button')).every(b=>{
            const rect=b.getBoundingClientRect();
            return b.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2));
          });
        }""")
    command(page, r, "compare.close")
    return {"measurement": measured, "pairedStep": [a, b], "verified": True,
            "toolbarWidths": widths, "matchingFrames": checks["distinct"]}


def background(web, r):
    # Playwright emulates foreground focus on the pages it creates. Raw targets
    # in this disposable Chromium's default context have real tab visibility.
    cdp = web.new_browser_cdp_session()
    targets = []
    def tab(url):
        key = cdp.send("Target.createTarget", {"url": url})["targetId"]
        targets.append(key)
        cdp.send("Target.activateTarget", {"targetId": key})
        return key

    def until(phase):
        deadline = time.monotonic()+20
        while time.monotonic()<deadline:
            state = r.state(True)
            if state["metrics"].get("preview", {}).get("state") == phase:
                return state
            time.sleep(.12)
        raise AssertionError((phase, state["metrics"].get("preview")))

    try:
        game = tab(r.url)
        ready = until("ready")
        require(ready["preview"]["limit"] == 30 and ready["preview"]["compact"], "Preference not restored")
        r.op("play")
        before = until("running")
        tab("about:blank")
        hidden = until("background")
        time.sleep(.7)
        still = r.state(True)
        require(hidden["ticks"] == still["ticks"] and still["metrics"]["preview"]["fps"] is None,
                "Hidden page kept stale samples or stepped")
        cdp.send("Target.activateTarget", {"targetId": game})
        restored = until("running")
        require(restored["metrics"]["preview"]["fromMs"] > before["metrics"]["preview"]["toMs"]
                and restored["metrics"]["preview"]["limit"] == 30, "Old sample window reused")
        bad = r.op("preview.limit", {"limit": 91}, code=1)
        require(bad["error"]["code"] == "invalid_preview", bad)
        temporary = r.op("preview.limit", {"limit": 60})
        require(temporary["revision"] == restored["revision"], "Preview changed the project revision")
        changed = until("running")
        require(changed["metrics"]["preview"]["limit"] == 60 and changed["preview"]["limit"] == 30,
                "Temporary CLI change overwrote user settings")
        r.op("pause")
        return {"before": before["metrics"]["preview"], "hidden": hidden["metrics"]["preview"],
                "backgroundTicks": [hidden["ticks"], still["ticks"]], "after": restored["metrics"]["preview"],
                "cliOverride": changed["metrics"]["preview"], "stored": changed["preview"],
                "invalid": bad["error"]["code"]}
    finally:
        for target in targets:
            cdp.send("Target.closeTarget", {"targetId": target})
        cdp.detach()


def closed(r):
    require(r.proc.returncode == 0, ("Studio exit code", r.proc.returncode))
    require(r.cli("state", code=1)["error"]["code"] == "no_session", "Studio session still registered")
    port = urlsplit(r.url).port
    with socket.socket() as probe:
        probe.settimeout(.5)
        require(probe.connect_ex(("127.0.0.1", port)) != 0, "Studio port still occupied")
    return {"exitCode": r.proc.returncode, "registryRemoved": True, "portReleased": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New test directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--install", type=Path, help="Dedicated candidate with isolated settings")
    parser.add_argument("--data-root", type=Path, help="Expected scratch parent of candidate studio and feedback")
    parser.add_argument("--jobs", "-j", type=int, default=3)
    parser.add_argument("--seconds", type=int, choices=range(2, 11), default=10)
    args = parser.parse_args()
    work, out = args.work.resolve(), args.reports.resolve()
    require(not work.exists() and not out.exists() and not work.is_relative_to(out)
            and not out.is_relative_to(work), "Choose new, separate test and report directories")
    home = work/"home"
    home.mkdir(parents=True)
    out.mkdir(parents=True)
    entry, source, data, revision = None, ROOT, home/"userdata", None
    if args.install:
        require(args.data_root and args.data_root.is_dir(), "Use isolated candidate studio and feedback directories")
        root = args.install.resolve()
        entry, source, data = root/"Ifscape.Cli.exe", root/"Engine", args.data_root.resolve()
        revision = read_object(root/"package.json")["revision"]
        require(not data.is_relative_to(root) and not root.is_relative_to(data), "Keep fixture data separate")
    env = dict(os.environ, IFSCAPE_HOME=str(home))
    paths = {}
    for name in ("studio", "feedback"):
        paths[name] = path = Path(cli("paths", "get", name, env=env, entry=entry)["paths"][name]["path"]).resolve()
        require(path != data and path.is_relative_to(data) and (not path.exists() or not any(path.iterdir())),
                "Expected empty, isolated studio and feedback directories")
    project = copy_game(source/"examples/skyway", work/"original")
    original = identify(project)
    opts = dict(entry=entry, jobs=args.jobs, build_dir=work/"build/original-dev", serve_seconds=540)
    with browser() as web:
        result = {"version": VERSION, "package": revision, "browser": web.version, "copy": project.copy_id,
                  "seconds": args.seconds}
        with server(project.path, home, **opts) as r:
            page, errors = page_for(web, r)
            result["startupMs"] = r.info["startupMs"]
            result["renderer"] = page.frames[1].evaluate("""()=>{
              const gl=document.querySelector('canvas').getContext('webgl2'),ext=gl.getExtension('WEBGL_debug_renderer_info');
              return gl.getParameter(ext?ext.UNMASKED_RENDERER_WEBGL:gl.RENDERER);
            }""")
            page.evaluate(PROBE)
            result["live"] = live(page, r, out)
            result["review"] = single(page, r, out, args.seconds)
            write_json(out/"preview.json", result)
            result["pair"] = pair(page, r, project, work, out, args.jobs, paths["feedback"])
            require(not errors, errors)
            page.close()
        result["shutdown"] = [closed(r)]
        with server(project.path, home, use_build=True, **opts) as r:
            result["background"] = background(web, r)
        result["shutdown"].append(closed(r))
    require(identify(project) == original, "Preview edited the project")
    result["unchangedProject"] = True
    result["shots"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob("*.png")}
    result["ok"] = True
    write_json(out/"preview.json", result)
    print("Live, replay, A/B, background, reopen and temporary CLI limit verified.")


if __name__ == "__main__":
    main()
