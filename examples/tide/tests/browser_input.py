"""Exercise the ordinary Tidekeeper Web page with real browser input.

Unlike JSON replays, this smoke test uses the running requestAnimationFrame
loop, CSS letterboxing and browser event handlers. No test query string,
injected controls, or OS-level pointer manipulation is needed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.projects.project import scratch_dir, write_json
from toolchain.sessions.web import browser_path, serve


def exercise(page, url: str, report: dict) -> None:
    errors = report["errors"]
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda entry: errors.append(entry.text) if entry.type == "error" else None)
    observations = report["checks"]

    def observe(name: str, condition: str) -> dict:
        report["current"] = name
        # Copy only the values used to diagnose failures. Waiting on simulated
        # frames instead of milliseconds tolerates a busy software WebGL driver.
        handle = page.wait_for_function(
            """() => {
                if (!window.ifscape) return false;
                const s = window.ifscape.inspect(), a = s.state, hero = s.entities.player;
                const [x,y] = hero.position, [vx,vy] = hero.body2d.velocity;
                return (""" + condition + """) && {
                    frame:s.frame, phase:a.phase, ticks:a.ticks, pearls:a.pearls,
                    x, y, vx, vy, cooldown:a.cooldownFrames, muted:a.muted,
                    audio:s.audio.activated, viewport:s.performance.viewport
                };
            }"""
        )
        data = handle.json_value()
        handle.dispose()
        observations.append({"name": name, **data})
        return data

    def logical(x, y):
        bounds = page.locator("#canvas").bounding_box()
        factor = min(bounds["width"]/1280, bounds["height"]/720)
        return (bounds["x"]+bounds["width"]*.5+(x-640)*factor,
                bounds["y"]+bounds["height"]*.5+(y-360)*factor)

    page.goto(url, wait_until="domcontentloaded")
    observe("initial menu", "a.phase==='menu' && !s.audio.activated && !a.muted")
    page.mouse.click(*logical(327, 427))
    observe("click starts game and audio", "a.phase==='playing' && s.audio.activated")
    page.mouse.move(*logical(870, 350))
    page.mouse.down(button="left")
    observe("drag to swim", "x>246 && vx>0")
    # A second physical mouse button produces pointermove on Chromium.
    page.mouse.down(button="right")
    observe("right button during left drag", "a.cooldownFrames>0")
    page.mouse.up(button="right")
    observe("continue steering with left", "a.pearls===1 && x>540")
    page.mouse.up(button="left")
    observe("release brakes", "Math.abs(vx)<1 && x<930")

    page.keyboard.press("Escape")
    paused = observe("pause", "a.phase==='paused' && s.frozen")
    hold = observe("frozen simulation", f"s.frame>={paused['frame']+6}")
    if (hold["ticks"], hold["x"], hold["y"]) != (paused["ticks"], paused["x"], paused["y"]):
        raise AssertionError("Tidekeeper advanced while paused")
    page.keyboard.press("m")
    observe("mute while paused", "a.muted && s.audio.volume===0")
    page.keyboard.press("p")
    observe("resume", "a.phase==='playing' && !s.frozen")
    page.keyboard.down("w")
    observe("keyboard movement", "y<337 && vy<-90")
    page.keyboard.down("Control")
    page.keyboard.up("w")
    page.keyboard.up("Control")
    release = observe("key released with modifier", "Math.abs(vy)<1 && y>125")
    observe("no stuck movement", f"s.frame>={release['frame']+12} && Math.abs(vy)<1 && y>125")

    page.set_viewport_size({"width": 1194, "height": 512})
    observe("wide viewport", "s.performance.viewport[0]===1194 && s.performance.viewport[1]===512")
    page.mouse.click(*logical(1174, 43))
    observe("pause after resize", "a.phase==='paused'")
    page.mouse.click(*logical(640, 484))
    observe("return to menu", "a.phase==='menu' && a.muted")
    page.reload(wait_until="domcontentloaded")
    observe("audio preference survives reload", "a.phase==='menu' && a.muted && !s.audio.activated")
    page.keyboard.press("m")
    observe("keyboard reactivates audio", "!a.muted && s.audio.activated && s.audio.volume>0")
    report["current"] = "resource teardown"
    released = report["released"] = page.evaluate("window.ifscape.stop()")
    for key in ("gpuObjects", "liveFiles", "liveBytes", "sessionActive"):
        if released[key]:
            raise AssertionError(f"retained {key} after shutdown")
    report.pop("current")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Web bin or extracted tide-web static root")
    parser.add_argument("--report", type=Path, help="optional detailed JSON output")
    parser.add_argument("--timeout", type=int, default=12, help="seconds per browser condition")
    parser.add_argument("--browser", help="path to Chrome/Edge executable")
    args = parser.parse_args()
    folder = args.directory.resolve()
    report = {"ok": False, "project": "tide", "directory": str(folder), "checks": [], "errors": []}
    started = perf_counter()
    try:
        for name in ("index.html", "game.wasm", "game.js", "game.data"):
            if not (folder/name).is_file():
                raise FileNotFoundError(folder/name)
        temp = str(scratch_dir())
        os.environ.update(TEMP=temp, TMP=temp, TMPDIR=temp)
        from playwright.sync_api import sync_playwright
        with serve(folder) as url, sync_playwright() as api:
            browser = api.chromium.launch(executable_path=args.browser or browser_path(), headless=True)
            try:
                report["browser"] = browser.version
                page = browser.new_page(viewport={"width": 1080, "height": 750}, device_scale_factor=1)
                page.set_default_timeout(args.timeout*1000)
                exercise(page, url, report)
            finally:
                browser.close()
    except Exception as error:
        report["errors"].append(f"{type(error).__name__}: {error}")
    report["ok"] = not report["errors"]
    report["elapsedMs"] = round((perf_counter()-started)*1000, 3)
    if args.report:
        write_json(args.report,report)
    print(json.dumps({**report, "checks":len(report["checks"])}, ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__=="__main__":
    raise SystemExit(main())
