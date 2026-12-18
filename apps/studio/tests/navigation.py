"""Check browser-friendly free flight in a visible 3D scene, e.g. the Dragon practice copy."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import tempfile
import time

from browser import browser, freeze_with_pending, page_for, require, scratch_dir, server, shot, write_json
from editing import command, inspect, point, press, same
from toolchain.projects.project import Project, VERSION


# Sample just the rendered world, excluding handles, cursors and camera labels.
# A held movement key can repaint this view before the camera is committed.
SAMPLE = """() => {
    const thumb = document.createElement('canvas');
    thumb.width = 48;
    thumb.height = 27;
    thumb.getContext('2d').drawImage(document.getElementById('scenePixels'), 0, 0, 48, 27);
    return thumb.toDataURL();
}"""


def moving(page, before):
    page.wait_for_function(f"before => ({SAMPLE})() !== before", arg=before)


def still(page):
    before = page.evaluate(SAMPLE)
    page.evaluate("""async () => {
        for (let i = 0; i < 6; ++i) await new Promise(requestAnimationFrame);
    }""")
    require(page.evaluate(SAMPLE) == before, "Paused scene drifted with no navigation input")


def flight(page, enabled):
    page.wait_for_selector("#scene.flying" if enabled else "#scene:not(.flying)")


def forward(cam):
    return [t - e for t, e in zip(cam["target"], cam["eye"])]


def playing_handoff(page, running):
    """Start in the game with W held, then navigate while the simulation runs."""
    command(page, running, "preview.limit", {"limit": 5})
    page.evaluate("""()=>{
      window.submits={scene:0, game:0};
      for(const name of Object.keys(submits)){
        const ctx=document.getElementById(name+'Pixels').getContext('2d'),draw=ctx.drawImage;
        ctx.drawImage=function(...args){const result=draw.apply(this,args);submits[name]++;return result;};
      }
    }""")
    press(page, "play")
    page.wait_for_function("document.activeElement.id === 'game'")
    page.keyboard.down("w")
    press(page, "fly")
    flight(page, True)
    page.keyboard.up("w")
    page.keyboard.down("a")
    page.wait_for_function("submits.game>=3")
    counts = page.evaluate("({...submits})")
    require(counts["scene"] > counts["game"], ("Scene was throttled with game", counts))
    page.keyboard.up("a")
    page.keyboard.press("v")
    flight(page, False)
    press(page, "pause")
    page.wait_for_selector("#studio.paused")
    command(page, running, "step", {"frames": 1})
    state = inspect(running)
    inputs = [e for e in state["trace"]["steps"] if e["op"] != "advance"]
    require(inputs == [{"op": "key", "key": "W", "down": True}, {"op": "clear"}], inputs)
    require(not state["runtime"]["input"]["keys"], "Game retained W when entering flight")
    command(page, running, "stop")
    command(page, running, "preview.limit", {"limit": 0})
    return inputs, counts


def exercise(page, running, out):
    command(page, running, "view", {"mode": "split"})
    handoff, counts = playing_handoff(page, running)
    command(page, running, "view", {"camera": {}})
    command(page, running, "step", {"frames": 7})
    command(page, running, "tool", {"name": "rotate"})
    initial = inspect(running)
    require(initial["dimension"] == "3d" and not initial["playing"], "Use a 3D practice project")
    scene = page.locator("#scene")
    scene.focus()
    page.keyboard.press("v")
    flight(page, True)
    shot(page, out / "flight.png")
    before = page.evaluate(SAMPLE)
    page.keyboard.down("w")
    moving(page, before)
    x, y = point(page, 640, 360)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y - 12, steps=3)
    page.mouse.up()
    flight(page, True)
    moving(page, page.evaluate(SAMPLE))  # Releasing the left button must not release W.
    page.keyboard.up("w")
    still(page)
    last_pixels = page.evaluate(SAMPLE)
    page.keyboard.press("Escape")
    flight(page, False)

    # Wait for both translation and turn to reach the CLI, independent of refresh cadence.
    origin = initial["editorCamera"]
    deadline = time.monotonic() + 12
    while True:
        after = inspect(running)
        camera = after["editorCamera"]
        if camera["eye"] != origin["eye"] and math.dist(forward(camera), forward(origin)) > 1e-5:
            break
        require(time.monotonic() < deadline, ("Flight was not committed", origin, camera))
        page.wait_for_timeout(80)
    require(page.evaluate(SAMPLE) == last_pixels, "Escape discarded the observed camera")
    require(after["tool"] == "rotate" and after["selection"] == initial["selection"],
            "Flight selected an object or switched transform tools")
    page.keyboard.press("w")
    page.wait_for_selector('[data-action="tool:move"].on')

    # Interrupt held input three different ways. Re-entering must start stationary.
    for reason in ("blur", "panel", "feedback"):
        press(page, "fly")
        flight(page, True)
        still(page)
        before = page.evaluate(SAMPLE)
        page.keyboard.down("d")
        moving(page, before)
        if reason == "blur":
            page.evaluate("window.dispatchEvent(new Event('blur'))")
        elif reason == "panel":
            page.locator("#find").click()
        else:
            # Exit flight with a camera update in front of the F8 layout write.
            with freeze_with_pending(page, "view"):
                page.locator("#note").click()
            require(page.locator("#note:focus").count(), "Camera acknowledgement interrupted feedback input")
        flight(page, False)
        page.keyboard.up("d")
        field = "#find" if reason == "panel" else "#note" if reason == "feedback" else None
        if field:
            page.keyboard.type("vew")
            require(page.locator(field).input_value().endswith("vew"), f"Text became a shortcut in {field}")
            page.locator(field).fill("")
            flight(page, False)
        still(page)

    final = inspect(running)
    require(final["tool"] == "move" and not final["dirty"], "Unexpected editor mutation")
    require(final["ticks"] == initial["ticks"] and final["gameCamera"] == initial["gameCamera"],
            "Camera navigation changed game time or player camera")
    require(final["trace"]["steps"] == initial["trace"]["steps"], "Camera movement reached the recording")
    count = same(final["runtime"], initial["runtime"], "Navigation changed gameplay")
    return {"playingInput": handoff, "submitsAt5Fps": counts, "cameraBefore": origin,
            "cameraAfterEscape": camera, "ticks": final["ticks"],
            "simulationValues": count, "recording": final["trace"]["steps"],
            "releasedOn": ["windowBlurEvent", "panelFocus", "F8"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    project = Project.load(str(args.project))
    target = args.build_dir or project.build_dir("web", None, True)
    with tempfile.TemporaryDirectory(prefix="navigation-", dir=scratch_dir()) as root, browser() as web, \
            server(project.path, Path(root), build_dir=target, use_build=args.reuse, jobs=args.jobs) as running:
        page, errors = page_for(web, running)
        result = exercise(page, running, args.reports)
        require(not errors, errors)
        page.close()
        result.update(ok=True, browser=web.version, version=VERSION, project=project.id, stamp=running.info["stamp"])
    write_json(args.reports / "navigation.json", result)
    print("3D flight, left drag, input release and gameplay isolation passed")


if __name__ == "__main__":
    main()
