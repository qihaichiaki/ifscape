"""ABI, replay, F8 and Studio gamepad integration. No physical controllers or global input."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.support import host
from tests.support.host import require
from tests.support.playtest_driver import Driver
from toolchain.inspection import feedback, timing
from toolchain.inspection.replay import validate_replay
from toolchain.projects.project import Problem, Project, VERSION, build, write_json
from toolchain.sessions.runner import execute


def fixture(folder):
    (folder / "assets/scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id": "padtest", "title": "Gamepad probe", "width": 1280, "height": 720,
                                      "scene": "scenes/play.json", "script": "assets/scripts/play.lua"})
    write_json(folder / "scenes/play.json", {"name": "demo", "entities": []})
    (folder / "assets/scripts/play.lua").write_text("""return {update=function(c)
        local a=c.actions({jump={"SPACE","PAD:A"}})
        local s=c.state
        s.pad=c.gamepad()
        s.second=c.gamepad(2)
        s.fire=c.held("PAD:RT")
        s.pressed=(s.pressed or 0)+(a.jump.pressed and 1 or 0)
        s.released=(s.released or 0)+(a.jump.released and 1 or 0)
        s.held=(s.held or 0)+(a.jump.held and 1 or 0)
        s.cancelled=(s.cancelled or 0)+(a.cancelled and 1 or 0)
        s.sum=(s.sum or 0)+s.pad.left[1]
    end}""", encoding="utf-8")
    return Project.load(str(folder))


# Replace just the browser's device discovery in these private test pages. The
# shipped JS, JS/Wasm bridge, fixed-step loop and normalization run unmodified.
FAKE = """() => {
    window.pads=[]; window.samples=0;
    window.setPad=(index,axes=[],down=[],lt=0,rt=0,mapping='standard')=>{
        const buttons=Array.from({length:17},(_,i)=>{
            const value=i===6?lt:i===7?rt:down.includes(i)?1:0;
            return {pressed:value>=.5,value};
        });
        window.pads[index]={connected:true,index,axes,buttons,mapping};
    };
    Object.defineProperty(navigator,'getGamepads',{configurable:true,value:()=>{
        ++window.samples;
        if(window.blockPads) throw new DOMException('test policy','SecurityError');
        return window.pads;
    }});
    setPad(0,[1,1,1,1],[0],1,1,'');
}"""


def rejects(call, detail):
    try:
        call()
    except Problem:
        return
    raise AssertionError(f"Accepted invalid input {detail}")


def check_tools(project):
    invalid = [{"player": p} for p in (0, 5, 1.5, True)] + [
        {"buttons": [1]}, {"buttons": ["A", "A"]}, {"buttons": ["jump"]}, {"connected": 1},
        {"connected": False, "lt": 0}, {"lt": -.1}, {"rt": 1.1}, {"buttons": ["RT"], "rt": .8},
        {"left": [True, 0]}, {"left": [0, 1.001]}, {"right": [0]}, {"device": "ignored"},
    ]
    for bad in invalid:
        rejects(lambda: validate_replay(project, {"steps": [{"op": "pad", **bad}]}, "test"), bad)
    pad = {"op": "pad", "left": [.25, -.5], "buttons": ["B"]}
    args = SimpleNamespace(settings=[], key="PAD:A", press=1, at=7, early=1, late=1)
    shifted, _ = timing.variants({"steps": [pad, {"op": "step", "frames": 3}, {"op": "tap", "key": "PAD:A"}]}, args)
    require(len(shifted) == 3 and all(data["steps"][0] == pad for _, data in shifted), shifted)
    return len(invalid)


def check_replay(project, bins, recording, expected, output):
    validate_replay(project, recording, "gamepad recording")
    for name, binary in bins.items():
        trial = execute(project, name, binary, recording, output / name, render=True, timeout=60)
        require(trial["ok"], trial.get("errors"))
        for field in ("input", "state"):
            require(trial["final"][field] == expected[field], (name, field, trial["final"][field], expected[field]))
    return {"ticks": recording["recordedTicks"], "state": expected["state"],
            "samples": sum(s["op"] == "pad" for s in recording["steps"])}


def save(driver):
    driver.tap("F8")
    driver.wait(lambda s: s["playtest"]["open"])
    driver.note("双摇杆与扳机")
    path = driver.save()
    data, _ = feedback._read(path)
    recording = feedback._recording(data)
    invalid = deepcopy(data)
    next(s for s in invalid["recording"]["steps"] if s["op"] == "pad")["device"] = "unexpected"
    invalid["recent"] = []
    rejects(lambda: feedback._recording(invalid), "foreign field in controller feedback")
    return path, recording, data["snapshot"], data["anchor"]["inputBeforePause"]


def native(project, bins, folder):
    def pad(**fields):
        return {"op": "pad", **fields}

    def key(name, down=True):
        return {"op": "key", "key": name, "down": down}

    def step(n=1):
        return {"op": "step", "frames": n}

    # Handoff to keyboard, same-tick edges, then simultaneous synthetic and physical PAD:A.
    seq = [pad(left=[.03, .04], buttons=["A"], rt=.6), step(5), key("SPACE"), step(2),
           pad(player=2, buttons=["B", "X"]), pad(rt=.5), step(), key("SPACE", False), step(),
           pad(buttons=["X", "LT"], left=[1, 1]), step(3), pad(player=2, connected=False), step(),
           pad(), step(), pad(buttons=["A"]), pad(), step(), pad(buttons=["A"]), step(),
           key("PAD:A"), pad(), step(2), key("PAD:A", False), step(),
           pad(left=[.001, 0], buttons=["UP", "B"]), step(4)]
    path = folder / "native.json"
    exe = bins["windows"] / "padtest.exe"
    with host.native(exe, record=path) as h:
        result = h.send(*seq)
        require(result["ok"], result.get("errors"))
        expected = result["final"]
        state = expected["state"]
        require(state["pressed"] == state["released"] == 3 and state["held"] == 11 and
                0 < state["pad"]["left"][0] < .002, state)
    recording = json.loads(path.read_text(encoding="utf-8"))
    stats = check_replay(project, bins, recording, expected, folder / "from-native")
    with host.native(exe) as h:
        require(h.send(*seq)["ok"], "Failed to drive native developer player")
        file, replay, snapshot, before = save(Driver(h, folder))
        require(replay["steps"] == [*recording["steps"], {"op": "clear"}] and before == expected["input"]
                and snapshot["state"] == expected["state"], replay["steps"])
    with host.browser(bins["web"], test=False) as h:
        d = Driver(h, folder)
        d.tap("F8")
        d.open(file)
        d.wait(lambda s: s["playtest"].get("review"))
    return stats


def web(project, bins, folder):
    with host.browser(bins["web"], test=False, route="?paused=1") as h:
        page = h.page
        page.evaluate(FAKE)
        d = Driver(h, folder)
        require(h.send({"op": "pause", "value": False})["ok"], "Cannot resume Web player")
        page.wait_for_function("samples>=2")
        page.evaluate("setPad(2,[.11,-.11,.6,-.8],[],.07,0)")
        idle = d.wait(lambda s: s["state"].get("pad", {}).get("connected"))["state"]
        require(idle["pad"]["left"] == [0, 0] and idle["pad"]["lt"] == 0 and
                not idle["second"]["connected"] and not idle["pressed"], idle)
        press = "setPad(2,[.6,0,1,-1],[0,9,15],0,.8)"
        page.evaluate(press)
        active = d.wait(lambda s: s["state"]["pressed"] > 0)["state"]
        require(active["pad"]["left"] == [.5, 0] and active["fire"] and
                active["pad"]["buttons"] == ["A", "RT", "START", "RIGHT"], active)
        page.evaluate("setPad(1,[0,-.7,0,0],[1])")
        d.wait(lambda s: s["state"]["second"]["connected"])
        page.evaluate("pads[2]=null")
        unplug = d.wait(lambda s: not s["state"]["pad"]["connected"])
        require(unplug["input"]["keys"] == ["PAD2:B"] and unplug["state"]["released"] == 1, unplug["input"])
        page.evaluate(press)
        d.wait(lambda s: s["state"]["pressed"] == 2)
        page.evaluate("window.dispatchEvent(new Event('blur'))")
        muted = d.wait(lambda s: s["state"]["pad"]["connected"] and not s["state"]["pad"]["buttons"])["state"]
        require(muted["cancelled"] and not muted["fire"] and muted["released"] == 1, muted)
        page.evaluate("setPad(2); window.after=samples+2")
        page.wait_for_function("samples>=after")
        page.evaluate("setPad(2,[.201,.01,.1,.3],[0,9],0,.8)")
        final = d.wait(lambda s: s["state"]["pressed"] == 3)["state"]
        require(0 < final["pad"]["left"][0] < .003, final)
        path, recording, expected, before = save(d)
        require(before["gamepads"]["1"] == final["pad"], before)
        d.tap("F8")
        d.open(path)
        d.wait(lambda s: s["playtest"].get("review"))
    return check_replay(project, bins, recording, expected, folder / "from-web")


def studio(project, bins, folder):
    sys.path.insert(0, str(ROOT / "apps/studio/tests"))
    from browser import browser, server, page_for
    from editing import press, inspect, command
    with tempfile.TemporaryDirectory(dir=folder) as home, browser() as web_app, server(
            project.path, Path(home), build_dir=bins["web"].parent, use_build=True) as running:
        page, errors = page_for(web_app, running)
        frame = next(f for f in page.frames if "/game/" in f.url)
        frame.evaluate(FAKE)
        press(page, "play")
        page.wait_for_function("document.activeElement.id==='game'")
        frame.wait_for_function("samples>=2")
        frame.evaluate("setPad(2,[.6,0,0,1],[0],0,.95)")
        frame.wait_for_function("ifscape.inspect().state.fire")
        page.locator("#game").blur()
        frame.wait_for_function("!ifscape.inspect().state.pad.connected")
        page.locator("#game").focus()
        frame.wait_for_function("ifscape.inspect().state.pad.connected")
        neutral = frame.evaluate("ifscape.inspect().state")
        require(not neutral["fire"] and neutral["pressed"] == 1 and neutral["cancelled"], neutral)
        frame.evaluate("window.blockPads=true")
        frame.wait_for_function("!ifscape.inspect().state.pad.connected")
        press(page, "pause")
        snap = inspect(running)
        pads = [s for s in snap["trace"]["steps"] if s["op"] == "pad"]
        require(pads[0]["buttons"] == ["A"] and pads[0]["left"] == [.5, 0] and
                pads[-1].get("connected") is False and "gamepads" not in snap["runtime"]["input"], pads)
        command(page, running, "stop")
        command(page, running, "drive", {"steps": [
            {"op": "pad", "player": 2, "buttons": ["Y", "START"], "rt": .85},
            {"op": "key", "key": "PAD:A", "down": True}, {"op": "advance", "frames": 3}]})
        state = inspect(running)["runtime"]["state"]
        require(state["second"]["buttons"] == ["Y", "RT", "START"] and state["held"] == 3, state)
        require(not errors, errors)
        page.close()
        return {"samples": pads, "drive": state}


def run(project, bins, output):
    output.mkdir(parents=True, exist_ok=True)
    report = {"version": VERSION, "rejected": check_tools(project)}
    for case in (native, web, studio):
        report[case.__name__] = case(project, bins, output)
    write_json(output / "gamepads.json", report)
    print("Controller normalization, recording, F8 feedback, cross-playback and Studio verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="new disposable working directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    project = fixture(args.work.resolve() / "fixture")
    bins = {name: build(project, name, args.work.resolve() / name, clean=False, no_build=False, dev=True,
                        quiet=True, jobs=args.jobs, tests=name == "windows") for name in ("windows", "web")}
    run(project, bins, args.reports.resolve())


if __name__ == "__main__":
    main()
