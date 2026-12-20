"""Record, trim and audition an InputTrack without disturbing the live Studio or F8 player."""

import argparse
import base64
import json
from pathlib import Path

from browser import ROOT, before_resource_accept, browser, page_for, require, server, shot, write_json
from editing import command, drag, inspect, press
from fixtures import build_player
from apps.studio.examples import copy_game
from toolchain.build.identity import digest

LIVE = "assets/inputs/Parade.json"
NEW = "assets/inputs/镜台.json"
FOREIGN = "assets/sequences/镜台.json"
PRIVATE = "assets/inputs/Creator.json"
INVALID = "assets/inputs/Other.json"
ORIGINAL = [{"op": "tap", "key": "Q"}, {"op": "advance", "frames": 58}]
STEPS = [
    {"op": "key", "key": "W", "down": True},
    {"op": "mouse", "button": "LEFT", "x": 300, "y": 210, "down": True},
    {"op": "pad", "buttons": ["LB"], "left": [0.25, 0.8], "rt": 0.7},
    {"op": "advance", "frames": 4},
    {"op": "pad", "buttons": ["LB"], "left": [0.4, 0.2], "rt": 0.5},
    {"op": "advance", "frames": 8},
    {"op": "mouse", "x": 317, "y": 204, "wheel": -1.25},
    {"op": "key", "key": "Q", "down": True},
    {"op": "key", "key": "Q", "down": False},
    {"op": "advance", "frames": 12},
    {"op": "pad", "buttons": [], "left": [0.5, -0.1], "rt": 0.3},
    {"op": "advance", "frames": 6},
    {"op": "clear"},
    {"op": "advance", "frames": 15},
]
SCENES = [
    {"op": "key", "key": "W", "down": True},
    {"op": "advance", "frames": 9},
    {"op": "key", "key": "E", "down": True},
    {"op": "advance", "frames": 11},
    {"op": "key", "key": "D", "down": True},
    {"op": "advance", "frames": 8},
]
SCRIPT = """
return {
    start = function(c)
        local n = c.inputTrack("ghost", c.readJson("assets/inputs/Parade.json"))
        if n > 240 then error("intro exceeds four seconds") end
        c.state = {duration=n, x=0, q=0, first=false, virtual=false, jump=false}
    end,
    update = function(c)
        local s = c.state
        local g = c.playInput("ghost")
        s.virtual = g.held.W or false
        s.jump = g.pressed.W or false
        if c.pressed("E") then c.scene("scenes/main.json", {gate="side"}) end
        if c.pressed("W") then s.first=true end
        if c.held("W") then s.x=s.x+0.05 end
        if c.pressed("Q") then s.q=s.q+1 end
        c.set("cube",{position={s.x, s.first and 1.3 or .9, 0}, rotation={0,s.x*25,0}})
    end
}
"""


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / game.game["script"]).write_text(SCRIPT, encoding="utf-8")
    write_json(game.path / LIVE, ORIGINAL)
    write_json(game.path / FOREIGN, [{"at": 0, "camera3d": {"fov": 36}}])
    write_json(game.path / PRIVATE, {"author": "creator", "steps": ORIGINAL})
    write_json(game.path / INVALID, [{"op": "set", "path": "/state/x", "value": 22}])
    return game


def reject(run, op, code, **args):
    error = run.op(op, args, code=1)["error"]
    require(error["code"] == code, (op, error))


def read(run, file):
    return run.op("input.read", {"file": file})


def query(run, op, **args):
    return run.op("input." + op, args)["result"]


def verify_api(run, game):
    files = run.op("input.read")
    expected = {"recording": ORIGINAL, "source": None, "stamp": files["stamp"]}
    require(files["files"] == sorted([LIVE, PRIVATE, INVALID]), files)
    require(run.op("input.read", {"offset": 2})["files"] == [LIVE], "Wrong page of inputs")
    reject(run, "input.read", "invalid_input", file=LIVE, offset=2)
    reject(run, "input.read", "invalid_input", path=LIVE)
    prior = read(run, LIVE)
    raw = (game.path / LIVE).read_bytes()
    require(prior["source"] == digest(raw) and prior["recording"] == ORIGINAL, prior)
    reject(run, "input.extract", "missing_history")
    reject(run, "input.save", "source_conflict", file=LIVE, **expected)
    reject(run, "input.save", "input_name_conflict", file=LIVE.lower(), **expected)
    reject(run, "input.save", "wrong_tick", file=NEW, ticks=1, **expected)
    for file in [FOREIGN, "assets/inputs/../other.json", "assets/inputs/COM1.json"]:
        reject(run, "input.save", "invalid_input_path", file=file, **expected)
    private = (game.path / PRIVATE).read_bytes()
    reject(run, "input.read", "unsupported_input", file=PRIVATE)
    reject(run, "input.save", "unsupported_input", file=PRIVATE, **{**expected, "source": digest(private)})
    require((game.path / PRIVATE).read_bytes() == private, "Private wrapper lost")
    reject(run, "input.sample", "invalid_input", file=INVALID)
    reject(run, "input.sample", "invalid_input", file=LIVE, recording=ORIGINAL)
    reject(run, "input.sample", "invalid_input", file=LIVE, times=[7, 3])
    reject(run, "input.sample", "invalid_input", file=LIVE, times=list(range(65)))
    reject(run, "input.sample", "wrong_generation", file=LIVE, generation=72)
    reject(run, "input.sample", "interval_bounds", file=LIVE, image=True, at=61)
    reject(run, "input.extract", "wrong_tick", ticks=1)
    # The candidate is valid as data but rejected by the consumer at game startup.
    reject(
        run,
        "input.save",
        "resource_preview_failed",
        file=LIVE,
        stamp=prior["stamp"],
        source=prior["source"],
        recording=[{"op": "advance", "frames": 241}],
    )
    require((game.path / LIVE).read_bytes() == raw and not (game.path / NEW).exists(), "Failed edit was published")
    require(run.state()["stamp"] == prior["stamp"] and run.op("resources.scan")["total"] == 0, "Staging leaked")


def open_desk(page):
    press(page, "menu:运行")
    page.get_by_role("menuitem", name="输入轨道").click()
    page.wait_for_selector("#inputFrame")


def close_desk(page):
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    page.wait_for_function(
        "()=>document.querySelectorAll('iframe').length===(document.querySelector('#studio').dataset.target==='web'?1:0)"
    )


def frame(page, tick, original=True):
    label = ("原录制" if original else "开局试播") + f"　·　scenes/main.json　第 {tick} 帧"
    page.wait_for_function("s=>document.querySelector('#inputFrameLabel:not([hidden])')?.textContent===s", arg=label)


def number(page, selector, value):
    page.wait_for_selector(".controller-desk:not([inert])")
    field = page.locator(selector)
    field.fill(str(value))
    field.press("Enter")
    page.wait_for_selector(".controller-desk:not([inert])")


def verify_rooms(page, run):
    command(page, run, "drive", {"steps": SCENES})
    state = inspect(run)
    # This scene reloads itself. File paths alone cannot distinguish the two controllers.
    data = query(run, "extract", start=8, end=28, ticks=28, generation=2)
    a, b = data["clips"]
    require(
        a["scene"] == b["scene"]
        and (a["generation"], a["start"], a["end"]) == (1, 8, 10)
        and (b["generation"], b["start"], b["end"]) == (2, 10, 28),
        data,
    )
    require(a["recording"]["initial"] == SCENES[:1] and "initial" not in b["recording"], data)
    before = query(run, "extract", start=8, end=9)["clips"][0]
    require(before["recording"]["steps"] == [{"op": "advance", "frames": 1}], "An edge crossed the right cut")
    reject(run, "input.extract", "interval_bounds", start=10, end=10)
    open_desk(page)
    page.select_option("#inputSource", "room2")
    page.click("#inputNext")
    frame(page, 1)
    require(page.input_value("#inputStart") == "10", "Wrong generation selected")
    require(not page.locator(".ctrl-keys.held code").count(), "Controller crossed a scene reset")
    close_desk(page)
    require(inspect(run)["runtime"] == state["runtime"], "Audition changed the live scene")
    command(page, run, "stop")


def verify_cut(run, reports):
    before = inspect(run)
    live = before["runtime"]["state"]
    require(live["first"] and live["q"] == 1 and abs(live["x"] - 1.5) < 1e-5, live)
    summary = query(run, "extract", start=12, end=34, summary=True)["clips"][0]
    clip = query(run, "extract", start=12, end=34)["clips"][0]
    cut = clip.pop("recording")
    require(clip == summary and clip["duration"] == 22, summary)
    original = query(run, "sample", recording=STEPS, start=12, end=34)
    require(original["duration"] == 45, original)
    # The native input device reports pointer movement separately from the
    # wheel and serializes actual float axis values. Compare every sampled
    # edge and analog value as well as the exact slice of this host's trace.
    recorded = query(run, "sample", recording=before["trace"]["steps"], start=12, end=34)
    require(recorded["recording"] == cut, "CLI cut differs from the recorder")
    times = list(range(23))
    require(
        query(run, "sample", recording=original["recording"], times=times)["samples"]
        == query(run, "sample", recording=cut, times=times)["samples"],
        "Input changed during capture",
    )
    data = query(run, "sample", recording=cut, times=[0, 1, 12, 13, 19, 22], image=True, at=1)
    zero, first, held, release, clear, last = data["samples"]
    require(
        set(zero["held"]) == {"W", "MOUSE:LEFT", "PAD:LB", "PAD:RT"}
        and not zero["pressed"]
        and not zero["released"]
        and zero["mouse"] == [300, 210]
        and zero["delta"] == [0, 0],
        zero,
    )
    require(
        first["pressed"] == first["released"] == {"Q": True}
        and first["drag"] == {"LEFT": [17, -6]}
        and first["wheel"] == -1.25,
        first,
    )
    require(held["held"]["PAD:RT"] and held["gamepads"]["1"]["rt"] == 0.5, held)
    require(set(release["released"]) == {"PAD:LB", "PAD:RT"}, release)
    require(clear["cancelled"] and not clear["held"] and not clear["released"] and not last["cancelled"], clear)
    png = base64.b64decode(data["png"].split(",")[1], validate=True)
    require(data["preview"]["tick"] == 1 and png.startswith(b"\x89PNG") and len(png) > 1000, "No audition")
    (reports / "cut.png").write_bytes(png)
    require(inspect(run)["runtime"] == before["runtime"], "Sampling consumed live input")
    return cut


def verify_review(page, run, cut, reports):
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    command(page, run, "interval", {"start": 12, "end": 34, "focus": 24})
    command(page, run, "seek", {"tick": 17})
    frozen = run.state(True)
    require(query(run, "extract")["clips"][0]["recording"] == cut, "Ignored the F8 range")
    reject(run, "input.save", "review_active", file=NEW, source=None, recording=cut, stamp=frozen["stamp"])
    press(page, "review:inputs")
    press(page, "controller")
    frame(page, 12)
    require(page.input_value("#inputStart") == "12" and page.input_value("#inputEnd") == "34", "Wrong range")
    require(page.locator("#inputApply").is_disabled(), "Writing was enabled during F8")
    require(page.locator(".ctrl-stick").count() == 2 and "PAD:RT" in page.inner_text(".ctrl-keys.held"), "No pad")
    require(not page.locator(".ctrl-keys.down code").count(), "False edge at the left cut")
    page.locator('[data-input-jump="1"]').first.click()
    frame(page, 13)
    require(
        "Q" in page.inner_text(".ctrl-keys.down")
        and "Q" in page.inner_text(".ctrl-keys.up")
        and "+17 / -6" in page.inner_text("#inputPointer")
        and "LEFT 拖拽 +17 / -6" in page.inner_text("#inputDrag")
        and "-1.25" in page.inner_text("#inputPointer"),
        page.inner_text("#inputInspector"),
    )
    original = page.locator("#inputFrame").evaluate("canvas=>canvas.toDataURL()")
    shot(page, reports / "review.png")
    page.click("#inputMode")
    frame(page, 1, False)
    require(
        page.locator("#inputFrame").evaluate("canvas=>canvas.toDataURL()") != original,
        "Audition reused the original world's position",
    )
    graph = page.locator("#inputGraph")
    box = graph.bounding_box()
    y = box["y"] + box["height"] / 2
    middle = box["x"] + box["width"] / 2
    drag(page, (middle, y), (box["x"] + box["width"] + 20, y))
    frame(page, 22, False)
    require(page.locator("#inputIn").is_disabled(), "Allowed an empty trim at the right edge")
    drag(page, (middle, y), (box["x"] - 12, y))
    frame(page, 0, False)
    require(page.locator("#inputOut").is_disabled(), "Allowed an empty trim at the left edge")
    graph.press("ArrowRight")
    frame(page, 1, False)
    graph.press("Shift+ArrowRight")
    frame(page, 13, False)
    require("PAD:RT" in page.inner_text(".ctrl-keys.up"), "Skipped the trigger release")
    graph.press("Shift+ArrowLeft")
    frame(page, 1, False)
    graph.press("i")
    page.wait_for_selector(".controller-desk:not([inert])")
    require(page.input_value("#inputStart") == "13", "The in shortcut missed the cursor")
    graph.press("Control+z")
    page.wait_for_selector(".controller-desk:not([inert])")
    require(page.input_value("#inputStart") == "12" and page.input_value("#inputAt") == "1", "Undo lost cursor")
    graph.press("Space")
    frame(page, 22, False)
    page.wait_for_selector('#inputPlay[aria-pressed="false"]')
    page.fill("#inputName", "镜台")
    page.click("#inputKeep")
    require(page.locator('#inputSource option[value="last"]').count() == 1, "No in-dialog recovery")
    close_desk(page)
    after = run.state(True)
    require(
        after["runtime"] == frozen["runtime"]
        and after["interval"] == frozen["interval"]
        and after["trace"] == frozen["trace"],
        "Audition changed the review or its cursor",
    )
    command(page, run, "resume")
    command(page, run, "stop")


def save(page, file):
    page.click("#inputApply")
    page.wait_for_function(
        "file=>document.querySelector('#inputStatus').textContent.includes('已保存 '+file)", arg=file, timeout=45000
    )
    page.wait_for_selector("#inputFrame")
    require(page.input_value("#inputSource") == file and page.locator("#inputApply").is_disabled(), "Not clean")


def verify_save(page, run, game, cut, reports):
    untouched = (game.path / FOREIGN).read_bytes()
    command(page, run, "drive", {"steps": STEPS})
    before = inspect(run)
    open_desk(page)
    require(page.input_value("#inputSource") == "last" and page.input_value("#inputName") == "镜台", "Lost clip")
    require(NEW in page.input_value("#inputCode textarea"), "Lua example does not use the destination")

    def collide(route):
        with (game.path / NEW).open("xb") as stream:
            stream.write(untouched)
        route.continue_()

    before_resource_accept(page, collide)
    page.click("#inputApply")
    page.wait_for_selector("#inputStatus.error", timeout=45000)
    require((game.path / NEW).read_bytes() == untouched and run.state()["stamp"] == before["stamp"], "Creation race")
    (game.path / NEW).unlink()
    save(page, NEW)
    require(read(run, NEW)["recording"] == cut and (game.path / FOREIGN).read_bytes() == untouched, "Mixed namespaces")
    state = inspect(run)
    require(
        state["dirty"]
        and state["content"] == before["content"]
        and state["ticks"] == 45
        and state["runtime"]["state"] == before["runtime"]["state"]
        and state["trace"]["steps"] == before["trace"]["steps"],
        "Saving changed the draft or lost gameplay",
    )
    page.select_option("#inputSource", LIVE)
    page.wait_for_function("()=>document.querySelector('#inputName').value==='Parade'")
    frame(page, 0, False)
    raw = (game.path / LIVE).read_bytes()
    number(page, "#inputAt", 13)
    page.click("#inputOut")
    number(page, "#inputStart", 13)
    page.wait_for_selector("#inputStatus.error")
    require(page.input_value("#inputStart") == "0" and page.input_value("#inputEnd") == "13", "Zero-width trim")
    page.click("#inputApply")
    require(page.inner_text("#inputApply") == "确定更新" and (game.path / LIVE).read_bytes() == raw, "No confirmation")
    number(page, "#inputAt", 1)
    page.click("#inputIn")
    page.wait_for_selector(".controller-desk:not([inert])")
    require(page.inner_text("#inputApply") == "更新轨道", "A different cut retained the confirmation")
    page.click("#inputApply")
    save(page, LIVE)
    current = inspect(run)
    saved = read(run, LIVE)
    require(current["runtime"]["state"]["duration"] == 12 and current["ticks"] == 45, "Player used old bytes")
    require(
        current["lastSave"]["files"][LIVE] == {"before": digest(raw), "after": saved["source"]},
        "Missing previous version in receipt",
    )
    reject(
        run, "input.save", "source_conflict", file=LIVE, source=digest(raw), recording=ORIGINAL, stamp=saved["stamp"]
    )
    prior = (game.path / LIVE).read_bytes()

    def conflict(route):
        (game.path / LIVE).write_bytes(prior + b"\n")
        route.continue_()

    before_resource_accept(page, conflict)
    number(page, "#inputEnd", 7)
    page.click("#inputApply")
    page.click("#inputApply")
    page.wait_for_selector("#inputStatus.error", timeout=45000)
    shot(page, reports / "conflict.png")
    require((game.path / LIVE).read_bytes() == prior + b"\n", "Late change overwritten")
    close_desk(page)
    reject(run, "input.read", "source_conflict", file=LIVE)
    previous = inspect(run)
    require(previous["runtime"] == current["runtime"] and previous["stamp"] == current["stamp"], "Lost prior player")
    (game.path / LIVE).write_bytes(prior)
    # Take the UI-authored clip through the public CLI save path and the
    # actual Lua consumer. A held virtual W must not become live input.
    command(page, run, "stop")
    source = read(run, LIVE)
    reply = command(
        page,
        run,
        "input.save",
        {"file": LIVE, "source": source["source"], "stamp": source["stamp"], "recording": cut, "ticks": 0},
    )
    require(reply["result"]["source"] == digest((game.path / LIVE).read_bytes()), "Wrong published digest")
    command(page, run, "drive", {"steps": [{"op": "advance", "frames": 1}]})
    state = inspect(run)["runtime"]["state"]
    require(
        state["duration"] == 22
        and state["virtual"]
        and not state["jump"]
        and not state["first"]
        and state["x"] == state["q"] == 0,
        state,
    )


def verify_handles(page):
    def expect(start, end):
        page.wait_for_selector(".controller-desk:not([inert])")
        found = (page.input_value("#inputStart"), page.input_value("#inputEnd"))
        require(found == (str(start), str(end)), (found, start, end))

    def move(selector, amount):
        box = page.locator(selector).bounding_box()
        dx = amount * page.locator("#inputRail").bounding_box()["width"] / 45
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        drag(page, (x, y), (x + dx, y))

    move("#inputLeft", 3)
    expect(15, 34)
    move("#inputRight", -8)
    expect(15, 26)
    move("#inputSpan", -5)
    expect(10, 21)
    page.click("#inputUndo")
    expect(15, 26)
    page.keyboard.press("Control+z")
    expect(15, 34)
    page.keyboard.press("Control+y")
    expect(15, 26)
    move("#inputLeft", 13)
    expect(25, 26)
    require(page.locator("#inputRedo").is_disabled(), "Discarded branch was still redoable")
    page.locator("#inputLeft").press("Home")
    expect(0, 26)
    page.locator("#inputRight").press("End")
    expect(0, 45)


def verify_import(page, run, game, reports):
    before = inspect(run)
    open_desk(page)
    page.set_viewport_size({"width": 960, "height": 640})
    # A local file may include author metadata. Only its controls can be exported to a new file.
    local = game.path.parent / "外部.json"
    write_json(local, {"steps": STEPS, "author": "visitor"})
    raw = local.read_bytes()
    page.set_input_files("#inputUpload", local)
    page.wait_for_function("()=>document.querySelector('#inputSource').value==='upload'")
    frame(page, 0, False)
    number(page, "#inputStart", 12)
    number(page, "#inputEnd", 34)
    page.click("#inputNext")
    frame(page, 1, False)
    require("PAD:RT" in page.inner_text(".ctrl-keys.held"), "Import lost initial controller state")
    require(page.input_value("#inputName") != local.stem, "Import defaulted to the original name")
    shot(page, reports / "import.png")
    page.set_input_files("#inputUpload", game.path / INVALID)
    page.wait_for_selector("#inputStatus.error")
    require(page.input_value("#inputSource") == "upload" and page.input_value("#inputAt") == "1", "Lost working cut")
    verify_handles(page)
    for name in ("Parade", "paraDe", "其他.json", "../game", "NUL"):
        page.fill("#inputName", name)
        require(
            page.locator("#inputApply").is_disabled() and page.is_visible("#inputDestination"),
            ("Missing destination warning", name),
        )
    page.fill("#inputName", "另一段")
    require(page.locator("#inputApply").is_enabled(), "Valid new destination remained blocked")
    # Expanded taps exceed the exported command limit. The original
    # source remains available for a shorter cut.
    dense = [{"op": "tap", "key": "Q"}] * 2100
    page.set_input_files(
        "#inputUpload", {"name": "dense.json", "mimeType": "application/json", "buffer": json.dumps(dense).encode()}
    )
    page.wait_for_selector("#inputCapacity")
    require(page.locator("#inputApply").is_disabled(), "Unsaveable canonical track marked writable")
    number(page, "#inputEnd", 8)
    require(page.locator("#inputApply").is_enabled(), "Cannot trim back under the command limit")
    close_desk(page)
    require(
        local.read_bytes() == raw
        and inspect(run)["runtime"] == before["runtime"]
        and run.op("resources.scan")["total"] == 0,
        "Import wrote files or changed the player",
    )


def exercise(page, run, game, reports):
    verify_api(run, game)
    command(page, run, "edit", {"path": "/entities/cube/position", "value": [0.2, 0.85, 0.1]})
    verify_rooms(page, run)
    command(page, run, "drive", {"steps": STEPS})
    cut = verify_cut(run, reports)
    verify_review(page, run, cut, reports)
    verify_save(page, run, game, cut, reports)
    verify_import(page, run, game, reports)
    command(page, run, "undo")
    require(not run.state()["dirty"], "Scene undo was consumed by track edits")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--target", choices=("web", "windows"), default="web")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_player(game, args.work, args.target, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, target=args.target, use_build=True, build_dir=build) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio controller checks passed")


if __name__ == "__main__":
    main()
