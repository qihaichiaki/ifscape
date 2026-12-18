"""Repeat fresh local workspaces and measure real inspector, Wasm, loop and teardown work."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
from time import perf_counter

from browser import browser, cli, server, require, shot, write_json
from compare import isolated
from editing import press
from toolchain.projects.project import Project, VERSION
from toolchain.build.package import sha256

# User Timing entries come from the real handlers. The test does not replace
# rendering, scheduling or timers. Bound collection to the life of a test tab.
LISTEN = """
if (window.top===window) {
  window.samples=[];
  new PerformanceObserver(list=>{
    for(const row of list.getEntries())if(row.name.startsWith('ifscape.'))
      window.samples.push({name:row.name.slice(8),start:row.startTime,ms:row.duration,...row.detail});
  }).observe({type:'measure',buffered:true});
}
"""


def stats(values):
    require(len(values) > 0, "No samples")
    return {"count": len(values), "median": round(median(values), 2), "slow": round(max(values), 2),
            "values": [round(n, 2) for n in values]}


def device():
    command = """
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    $cpu=Get-CimInstance -ClassName Win32_Processor | Select-Object -First 1
    $ram=Get-CimInstance -ClassName Win32_ComputerSystem
    $gpu=Get-CimInstance -ClassName Win32_VideoController | Select-Object Name,DriverVersion
    @{cpu=$cpu.Name; ramBytes=$ram.TotalPhysicalMemory; graphics=@($gpu)} | ConvertTo-Json -Compress
    """
    proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                          encoding="utf8", capture_output=True, timeout=30, check=True)
    return {**json.loads(proc.stdout), "windows": platform.version(), "python": platform.python_version(),
            "threads": os.cpu_count(), "viewport": [1920, 1080], "scale": 1}


def ready(web, r):
    page = web.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    page.set_default_timeout(30000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.add_init_script(LISTEN)
    page.goto(r.url, wait_until="domcontentloaded")
    page.wait_for_function("""()=>document.querySelector('#busy')?.hidden &&
      document.querySelector('.node') && document.querySelector('#currentTicks')?.textContent.includes('帧')""")
    page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")
    return page, errors


def loop(page, mode, count):
    loop = page.locator('[data-action="review:loop"]')
    if "on" not in (loop.get_attribute("class") or "").split():
        loop.click()
    press(page, "review:toggle")
    page.wait_for_function("([mode,n])=>window.samples.filter(x=>x.name===mode+'.loop').length>=n",
                           arg=[mode, count], timeout=90000)
    press(page, "pause")
    page.wait_for_function("!document.querySelector('#studio').classList.contains('playing')")
    samples = page.evaluate("mode=>window.samples.filter(x=>x.name.startsWith(mode+'.'))", mode)
    turns = [i for i, row in enumerate(samples) if row["name"] == mode + ".loop"]
    results = []
    for left, right in zip(turns, turns[1:]):
        cycle = samples[left+1:right]
        elapsed = samples[right]["start"] - samples[left]["start"]
        steps = sum(x["tick"] - x["from"] for x in cycle)
        require(steps == samples[left]["from"] - samples[left]["tick"] and len(cycle) > 1, "Lost steps")
        results.append({"ticks": steps, "elapsedMs": round(elapsed, 2), "draws": len(cycle),
                        "fps": round(len(cycle)*1000/elapsed, 2), "loopBackMs": round(samples[left]["ms"], 2),
                        "workMs": round(sum(x["ms"] for x in cycle), 2),
                        "perFrameMs": stats([x["ms"] for x in cycle])})
    return results


def check_ui(page, r, flat):
    first, second = ("pilot", "wind1") if flat else ("head", "eyes")
    key = "speed" if flat else "ringCm"
    field = page.locator('input[data-path="/config/' + key + '"]')
    original = int(field.input_value())
    for index, entity in enumerate([first, second, first, second]):
        page.locator(f'[data-node="{entity}"]').click()
        page.wait_for_selector('input[data-path="/entities/' + entity + '/position"]', state="attached")
        page.wait_for_function("n=>samples.filter(x=>x.name==='select').length>=n", arg=index+1)
        value = original + (5 if index % 2 == 0 else 0)
        field.fill(str(value))
        field.press("Enter")
        page.wait_for_function("n=>samples.filter(x=>x.name==='edit').length>=n", arg=index+1)
        actual = page.frames[1].evaluate("key=>ifscape.inspect().config[key]", key)
        require(value == actual, ("edit not reflected in real game", value, actual))
    page.wait_for_timeout(290)
    state = r.state(True)
    require(not state["dirty"] and state["selection"] == second and state["runtime"]["config"][key] == original
            and state["metrics"]["edit"]["count"] == 4, "UI and CLI differ")
    return page.evaluate("samples.filter(x=>['edit','select'].includes(x.name))")


def measure(root, out, name, trial, cycles):
    home, ref = isolated(root, out)
    values = {"trial": trial, "events": []}
    flat = name == "skyway"
    boot = perf_counter()
    with browser() as web:
        values.update(browser=web.version, browserBootMs=round((perf_counter()-boot)*1000, 2))
        began = perf_counter()
        with server(root/"original", home, use_build=True) as r:
            values["serviceMs"] = r.info["startupMs"]
            page, errors = ready(web, r)
            values["firstSceneMs"] = round((perf_counter()-began)*1000, 2)
            values["renderer"] = page.frames[1].evaluate("""()=>{
              const gl=document.getElementById('canvas').getContext('webgl2'),ext=gl.getExtension('WEBGL_debug_renderer_info');
              return gl.getParameter(ext?ext.UNMASKED_RENDERER_WEBGL:gl.RENDERER);
            }""")
            values["events"] = check_ui(page, r, flat)
            load = perf_counter()
            initial = r.op("feedback.open", {"ref": ref})
            values["feedbackOpenMs"] = round((perf_counter() - load)*1000, 2)
            iv = initial["result"]
            require(iv["verified"] and iv["tick"] == iv["focus"], iv.get("problem"))
            values["ticks"] = [iv[k] for k in ("limit", "start", "focus", "end")]
            values["firstSeekMs"] = iv["seekMs"]
            field = page.locator("#tick")
            for value in (iv["start"], iv["end"], iv["focus"]):
                field.fill(str(value))
                field.press("Enter")
                page.wait_for_function("t=>samples.filter(x=>x.name==='seek').at(-1)?.tick===t", arg=value)
            values["seeks"] = page.evaluate("samples.filter(x=>x.name==='seek')")
            values["single"] = loop(page, "single", cycles+1)
            press(page, "compare:mount")
            page.locator("#pathInput").fill(str(root/"proposal"))
            press(page, "compare:confirm")
            page.wait_for_function("samples.some(x=>x.name==='attach')")
            values["mountMs"] = page.evaluate("samples.find(x=>x.name==='attach').ms")
            values["double"] = loop(page, "double", cycles+1)
            require(page.locator("#engines iframe").count() == 2, "Expected exactly two players")
            values["gpuBeforeClose"] = [f.evaluate("ifscape.inspect().resources.gpu") for f in page.frames[1:]]
            if trial == 1:
                page.locator("#menu button").filter(has_text="帮助").click()
                page.get_by_role("menuitem", name="本次性能").click()
                page.wait_for_selector("table.timing")
                shot(page, out/"timing.png")
                press(page, "dismiss")
            press(page, "compare:exit")
            page.wait_for_function("samples.some(x=>x.name==='release'&&x.side==='proposal')")
            require(page.locator("#engines iframe").count() == 1, "Proposal iframe retained")
            closed = perf_counter()
            page.locator("#menu button").filter(has_text="文件").click()
            page.get_by_role("menuitem", name="关闭工作台").click()
            page.wait_for_function("samples.some(x=>x.name==='release'&&x.side==='original')")
            values["released"] = page.evaluate("samples.filter(x=>x.name==='release')")
            require(len(values["released"]) == 2 and not any(any(item["stats"].values()) for item in values["released"])
                    and not page.locator("#engines iframe").count(), values["released"])
            require(r.proc.wait(timeout=12) == 0, "Server did not exit")
            values["closeMs"] = round((perf_counter()-closed)*1000, 2)
            require(not cli("studio", "sessions", env=r.env)["sessions"], "Session registry retained")
            require(not errors, errors)
            page.close()
    return values


def summarize(rows):
    items = {key: stats([row[key] for row in rows])
             for key in ("browserBootMs", "serviceMs", "firstSceneMs", "feedbackOpenMs", "firstSeekMs",
                         "mountMs", "closeMs")}
    for key in ("select", "edit"):
        items[key + "Ms"] = stats([v["ms"] for row in rows for v in row["events"] if v["name"] == key])
    items["backwardsMs"] = stats([x["ms"] for row in rows for x in row["seeks"] if x["from"] > x["tick"]])
    for mode in ("single", "double"):
        cycles = [v for row in rows for v in row[mode]]
        items[mode] = {k: stats([c[k] for c in cycles]) for k in ("elapsedMs", "loopBackMs", "workMs", "fps")}
        items[mode]["frameMs"] = stats([v for c in cycles for v in c["perFrameMs"]["values"]])
    items["extraWorkMsPerCycle"] = round(items["double"]["workMs"]["median"] - items["single"]["workMs"]["median"], 2)
    return items


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--game", choices=("skyway", "ash"))
    args = parser.parse_args()
    require(args.runs > 0 and args.cycles > 0, "Positive runs and cycles required")
    data = {"version": VERSION, "device": device(), "games": {}, "runs": args.runs, "cycles": args.cycles}
    for game in ([args.game] if args.game else ("skyway", "ash")):
        root, out = (args.work/game).resolve(), (args.reports/game).resolve()
        payloads = {side: root/"local/build"/Project.load(str(root/side)).workspace/"web-dev/bin/game.data"
                    for side in ("original", "proposal")}
        rows = []
        for i in range(args.runs):
            row = measure(root, out, game, i+1, args.cycles)
            rows.append(row)
            print(game, i+1, row["firstSceneMs"], row["firstSeekMs"], row["mountMs"], flush=True)
        info = {"bytes": {side: path.stat().st_size for side, path in payloads.items()},
                "trials": rows, "summary": summarize(rows),
                "timingImage": sha256(out / "timing.png")}
        write_json(out / "performance.json", info)
        data["games"][game] = info
    if not args.game:
        write_json(args.reports/"performance.json", {**data, "ok": True})
