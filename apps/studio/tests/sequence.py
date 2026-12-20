"""Edit actual Sequence3D channels, audition mounted JSON, exercise guarded save and replay."""

import argparse
import base64
from pathlib import Path

from browser import ROOT, before_resource_accept, browser, page_for, require, server, shot, single_mount, write_json
from editing import command, drag, inspect, press
from fixtures import build_player
from apps.studio.examples import copy_game
from toolchain.build.build import stage
from toolchain.build.identity import digest, identify

LIVE = "assets/sequences/Room.json"
RAIL = "assets/paths/长廊.json"
NEW = "assets/sequences/长廊.json"
ORIGINAL = [
    {"at": 0, "ease": "linear", "camera3d": {"fov": 40}, "environment": {"intensity": 1.0}},
    {"at": 1, "environment": {"intensity": 3.0}, "ease": "hold"},
    {"at": 2, "camera3d": {"fov": 54}, "environment": {"intensity": 2.0}},
]
PATH = {"points": [[5, 2, 6], [1, 4, 7], [-3, 3, 5.5], [-5, 1.5, 3]]}
PRIVATE = {
    "Wrapper": {"owner": "creator", "shots": ORIGINAL},
    "Tagged": [{"at": 0, "camera3d": {"eye": [1, 2, 3]}, "slate": "A"}],
    "Extended": [{"at": 0, "camera3d": {"fov": 51, "guides": {"ratio": 2}}}],
}
SCRIPT = """
return {
    start = function(c)
        local finish = c.sequence3D("fly", c.readJson("assets/sequences/Room.json"))
        if finish > 12 then error("shot outside director interval") end
        c.state = {finish=finish, tick=0, presses=0}
    end,
    update = function(c)
        c.state.tick = c.state.tick + 1
        if c.pressed("E") then c.state.presses = c.state.presses + 1 end
        c.sample3D("fly", c.state.tick / 60)
        local cam = c.camera3D()
        c.state.fov = cam.fov
        c.state.focus = cam.focus
        c.state.aperture = cam.aperture
        c.state.eye = cam.eye
        c.state.intensity = c.environment().intensity
        c.state.mist = c.environment().mistDensity
        c.state.wave = c.ocean() and c.ocean().waveHeight or -1
    end
}
"""


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / game.game["script"]).write_text(SCRIPT, encoding="utf-8")
    write_json(game.path / LIVE, ORIGINAL)
    write_json(game.path / RAIL, PATH)
    for name, contents in PRIVATE.items():
        write_json(game.path / f"assets/sequences/{name}.json", contents)
    return game


def staging(game, root):
    """A candidate uses the normal sort order, identity, glyphs and invalidation paths."""
    root.mkdir()
    original = identify(game)
    source = root / ".sequence" / Path(NEW).name
    write_json(source, ORIGINAL)
    before, preview, after = {}, {}, {}
    stage(game, root, "web", dev=True, receipt=before)
    baseline = digest((root / "bin/game.data").read_bytes())
    stage(game, root, "web", dev=True, receipt=preview, sequence=source)
    trial = digest((root / "bin/game.data").read_bytes())
    require(before["versions"] == original and preview["versions"] != original, "Candidate identity missing")
    require(not (game.path / NEW).exists() and baseline != trial, "Preview wrote the asset or missed the pack")
    destination = game.path / NEW
    with destination.open("xb") as stream:
        stream.write(source.read_bytes())
    try:
        require(identify(game) == preview["versions"], "Virtual source had another identity")
        unchanged = stage(game, root, "web", dev=True, receipt=after)
        require(
            not unchanged["dataPacked"]
            and unchanged["copied"] == unchanged["glyphRescans"] == 0
            and digest((root / "bin/game.data").read_bytes()) == trial,
            unchanged,
        )
    finally:
        if destination.read_bytes() == source.read_bytes():
            destination.unlink()
    stage(game, root, "web", dev=True, receipt=after)
    require(identify(game) == original and digest((root / "bin/game.data").read_bytes()) == baseline, "Preview leaked")
    alias = source.with_name("room.json")
    write_json(alias, ORIGINAL)
    for location, dev in ((game.path / RAIL, True), (source, False), (alias, True)):
        try:
            stage(game, root, "web", dev=dev, sequence=location)
        except ValueError:
            continue
        raise AssertionError("Invalid virtual input was accepted")


def reject(run, op, code, **args):
    failure = run.op(op, args, code=1)
    require(failure["error"]["code"] == code, failure["error"])


def sample(run, **args):
    return run.op("sequence.sample", args)["result"]


def verify_cuts(run):
    keys = [
        dict(
            at=0, ease="spline", camera3d=dict(eye=[0, 0, 6], target=[0, 0, 0], fov=40), environment=dict(intensity=1)
        ),
        dict(
            at=1,
            ease="spline",
            cutFrom=dict(eye=[0, 0, 4], fov=50, shutter=180),
            camera3d=dict(eye=[0, 0, 8], fov=75, shutter=240),
            environment=dict(intensity=5),
        ),
        dict(at=2, camera3d=dict(eye=[0, 0, 10], fov=85), environment=dict(intensity=9)),
    ]
    before = sample(run, keys=keys, at=1, side="before", image=True)
    after = sample(run, keys=keys, at=1, times=[1.5, 1, 0.5, 1 - 2**-24, 1 + 2**-23], image=True)
    rows = after["samples"]
    require(before["camera3d"] == rows[1]["cutFrom"] == after["cutFrom"], "Outgoing endpoint differs")
    require(before["camera3d"]["shutter"] == 180 and after["camera3d"]["shutter"] == 240, "Lost shutter angle")
    require(before["png"] != after["png"] and before["environment"] == after["environment"], "Cut changed lighting")
    require([r["environment"]["intensity"] for r in rows[:3]] == [7, 5, 3], "Light faded with camera")
    require([r["camera3d"]["fov"] for r in rows] == [80, 75, 45, 50, 75], "Spline leaked across cut")
    require(["cutFrom" in r for r in rows] == [False, True, False, False, False], "Cut is not exact")
    lens = run.op("focus", dict(at=1, keys=keys, side="before", world=[0, 0, 0]))["result"]
    require(lens["focus"] == lens["track"][1]["cutFrom"]["focus"] == 4 and lens["track"][1]["focus"] == 8, lens)
    reject(run, "sequence.sample", "invalid_sequence", keys=keys[1:])
    reject(run, "sequence.sample", "invalid_sequence", keys=[keys[0], dict(at=1, cutFrom={}, environment={})])
    reject(run, "sequence.sample", "unsupported_sequence", keys=[keys[0], dict(keys[1], cutFrom={"unknown": 3})])
    reject(run, "sequence.sample", "invalid_sequence", keys=keys, at=0.5, side="before")
    reject(run, "sequence.sample", "invalid_sequence", keys=keys, at=1, side="previous")


def verify_api(page, run, game, reports):
    sky = [
        dict(at=0, environment=dict(atmosphere=dict(scale=28, skyLight=2, mie=1))),
        dict(at=2, environment=dict(atmosphere=dict(mie=3))),
        dict(at=3, environment=dict(atmosphere=False)),
        dict(at=4, environment=dict(atmosphere=dict(rayleigh=1.6))),
    ]
    middle = sample(run, keys=sky, at=1)["environment"]["atmosphere"]
    require(middle["mie"] == 2 and middle["scale"] == 28 and middle["skyLight"] == 2, middle)
    require(not sample(run, keys=sky, at=3.5)["environment"].get("atmosphere"), "Sky remained active")
    fresh = sample(run, keys=sky, at=4)["environment"]["atmosphere"]
    require(fresh["mie"] == 1 and fresh["scale"] == 1 and abs(fresh["rayleigh"] - 1.6) < 1e-5, fresh)
    first = run.op("sequence.read")
    stamp = first["stamp"]
    expected = {"keys": ORIGINAL, "source": None, "stamp": stamp}
    require(LIVE in first["files"] and RAIL not in first["files"], first)
    existing = run.op("sequence.read", {"file": LIVE})
    require(existing["keys"] == ORIGINAL and existing["source"] == digest((game.path / LIVE).read_bytes()), existing)
    reject(run, "sequence.save", "source_conflict", file=LIVE, **expected)
    reject(run, "sequence.save", "sequence_name_conflict", file=LIVE.lower(), **expected)
    reject(run, "sequence.save", "wrong_tick", file=NEW, ticks=1, **expected)
    require(not (game.path / NEW).exists(), "Wrong frame published")
    for file in ("assets/Sequences/Room.json", RAIL, "assets/sequences/../other.json", "assets/sequences/COM1.json"):
        reject(run, "sequence.save", "invalid_sequence_path", file=file, **expected)
    for name in PRIVATE:
        file = f"assets/sequences/{name}.json"
        raw = (game.path / file).read_bytes()
        reject(run, "sequence.read", "unsupported_sequence", file=file)
        reject(run, "sequence.save", "unsupported_sequence", file=file, **{**expected, "source": digest(raw)})
        require((game.path / file).read_bytes() == raw, "Changed protected metadata")
    prior = inspect(run)
    verify_cuts(run)
    half = sample(run, file=LIVE, at=0.5, times=[0, 0.5, 1.75, 2], image=True)
    require(half["camera3d"]["fov"] == 43.5 and half["environment"]["intensity"] == 2, "Native sampler mismatch")
    require([row["environment"]["intensity"] for row in half["samples"]] == [1, 2, 3, 2], "Hold not respected")
    png = base64.b64decode(half["png"].split(",")[1], validate=True)
    require(png.startswith(b"\x89PNG") and len(png) > 1000, "Missing sequence image")
    (reports / "sample.png").write_bytes(png)
    rail = sample(run, file=RAIL, kind="path", count=9, target=[0, 1, 0], times=[0, 2, 4], cameraOnly=True)
    rows = rail["samples"]
    require(rail["distance"] > 10 and len(rail["generated"]) == 9, "Wrong native path length or count")
    require(
        rows[0]["camera3d"]["eye"] == PATH["points"][0]
        and rows[2]["camera3d"]["eye"] == PATH["points"][-1]
        and rows[1]["camera3d"]["target"] == [0, 1, 0]
        and "environment" not in rows[1],
        rows,
    )
    reject(run, "sequence.sample", "wrong_tick", keys=ORIGINAL, ticks=1)
    reject(run, "sequence.sample", "invalid_sequence", keys=ORIGINAL, times=list(range(65)))
    reject(run, "sequence.sample", "invalid_sequence", path=PATH, count=129)
    reject(run, "sequence.sample", "invalid_sequence", keys=[ORIGINAL[0], ORIGINAL[0]])
    reject(run, "sequence.sample", "invalid_sequence", keys=[{"at": 0, "environment": {"ibl": "assets/fake.ibl"}}])
    for field, value in (("mistDensity", -0.1), ("mistHalfHeight", 0.0001), ("mistSun", 1.1)):
        reject(run, "sequence.sample", "invalid_sequence", keys=[{"at": 0, "environment": {field: value}}])
    for field, value in (("aperture", -1), ("aperture", 257), ("focus", -1), ("focus", 1_000_001), ("shutter", 361)):
        reject(run, "sequence.sample", "invalid_sequence", keys=[{"at": 0, "camera3d": {field: value}}])
    reject(run, "focus", "focus_out_of_range", world=[5, 10, 30])
    reject(run, "focus", "invalid_focus", point=[1280, 720])
    reject(run, "focus", "invalid_focus", point=[640, 360], id="cube")
    reject(run, "focus", "missing_subject", id="missing")
    reject(run, "focus", "invalid_focus", world=[0, 0, 0], sequenceClock=True)
    lens = run.op("focus", {"file": LIVE, "at": 0.5, "point": [640, 360], "sequenceClock": True})["result"]
    require(lens["id"] == "cube" and [x["at"] for x in lens["track"]] == [0, 2], lens)
    chain = [{"at": i, "camera3d": {"eye": [5, 3, 7 + i / 10]}} for i in range(65)]
    depths = run.op("focus", {"id": "cube", "keys": chain})["result"]["track"]
    require(len(depths) == 65 and depths[0]["focus"] < depths[-1]["focus"], "Lost chunk of focus keys")
    reject(run, "sequence.sample", "sequence_limit", keys=[{"at": i, "camera3d": {}} for i in range(513)])
    after = inspect(run)
    require(after["runtime"] == prior["runtime"] and after["revision"] == prior["revision"], "Read changed player")
    # Even a valid track may be rejected by the game's own code.
    bad = [*ORIGINAL, {"at": 14, "camera3d": {"fov": 63}}]
    raw = (game.path / LIVE).read_bytes()
    reject(run, "sequence.save", "resource_preview_failed", keys=bad, file=LIVE, stamp=stamp, source=existing["source"])
    require((game.path / LIVE).read_bytes() == raw and single_mount(page), "Rejected candidate replaced baseline")
    require(run.state()["stamp"] == stamp and run.op("resources.scan")["total"] == 0, "Staging escaped into source")
    command(page, run, "edit", {"path": "/entities/cube/position", "value": [0.2, 0.85, 0.1]})
    command(
        page,
        run,
        "drive",
        {"steps": [{"op": "key", "key": "E", "down": True}, {"op": "advance", "frames": 30}, {"op": "clear"}]},
    )
    state = inspect(run)
    require(
        state["runtime"]["state"]["presses"] == 1
        and state["runtime"]["state"]["fov"] == half["camera3d"]["fov"]
        and state["runtime"]["state"]["intensity"] == half["environment"]["intensity"],
        state["runtime"]["state"],
    )
    return state


def number(page, selector, value):
    item = page.locator(selector)
    item.fill(str(value))
    item.press("Enter")
    item.blur()
    page.wait_for_timeout(120)


def saved(page, file):
    page.wait_for_function(
        "file=>document.querySelector('.lighting-notice').textContent.includes('已保存 '+file)",
        arg=file,
        timeout=30000,
    )
    require(single_mount(page), "Player left mounted after save")


def exercise(page, run, game, reports):
    before = verify_api(page, run, game, reports)
    original = (game.path / LIVE).read_bytes()
    untouched = (game.path / RAIL).read_bytes()
    scene = game.path / game.game["scene"]
    source = scene.read_bytes()
    press(page, "sequence")
    page.wait_for_selector("#seqTracks")
    frame = page.locator("#lightFrame").bounding_box()
    aim = '[data-camera="target"][data-axis="2"]'
    saved_target = page.locator(aim).input_value()
    page.click("#seqAim")
    page.mouse.click(frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2)
    page.wait_for_function("()=>document.querySelector('.lighting-notice').textContent.includes('cube')")
    require(page.locator(aim).input_value() != saved_target, "Visible surface was not acquired")
    page.keyboard.press("Control+z")
    page.wait_for_function(
        "v=>document.querySelector('[data-camera=target][data-axis=\"2\"]').value===v", arg=saved_target
    )
    track = page.locator("#seqTracks").bounding_box()
    end, start, y = track["x"] + track["width"] - 20, track["x"] + 58, track["y"] + 30
    drag(page, (end, y), ((start + end) / 2, y))
    require(abs(float(page.locator("#seqAt").input_value()) - 2) < 0.03, "Drag did not move the final key")
    page.keyboard.press("Control+z")
    page.wait_for_function("()=>document.querySelector('#seqEnd').textContent.includes('4 s')")
    page.select_option("#seqOpen", LIVE)
    page.wait_for_function("()=>document.querySelector('#seqName').value==='Room'")
    require(page.locator("#lightApply").is_disabled(), "Opening a source already marked it dirty")
    number(page, "#seqAt", 0.5)
    page.wait_for_function("()=>+document.querySelector('#lightFov input[type=number]').value===43.5")
    frame = page.locator("#lightFrame").bounding_box()
    pos = frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2
    drag(page, pos, (pos[0] - 65, pos[1] + 5))
    page.wait_for_function("()=>document.querySelector('#seqCount').textContent.includes('4')")
    page.select_option("#seqEase", "linear")
    number(page, "#seqKeyAt", 0.75)
    require(page.locator("#seqAt").input_value() == "0.75", "Key did not move")
    page.select_option("#seqEase", "spline")
    page.click("#seqCut")
    page.click("#seqBefore")
    number(page, "[data-lens=shutter]", 105)
    page.click("#seqAfter")
    page.wait_for_function("()=>+document.querySelector('[data-lens=shutter]').value===0")
    number(page, "[data-lens=shutter]", 144)
    page.click("#seqJoin")
    page.wait_for_selector("#seqCut:enabled")
    page.click("#seqUndo")
    page.wait_for_selector('#seqAfter[aria-pressed="true"]')
    page.click("#seqBefore")
    page.wait_for_function("()=>+document.querySelector('[data-lens=shutter]').value===105")
    page.click("#seqAfter")
    page.wait_for_function("()=>+document.querySelector('[data-lens=shutter]').value===144")
    page.click("#lensPick")
    page.keyboard.press("Escape")
    page.wait_for_selector('#lensPick[aria-pressed="false"]')
    page.click("#lensPick")
    page.mouse.click(*pos)
    page.wait_for_selector("#lensHold:checked")
    require("cube" in page.locator("#lensSubject").inner_text(), "Focus did not pick the displayed mesh")
    number(page, "#seqAt", 0)
    page.wait_for_function("()=>+document.querySelector('[data-lens=focus]').value===0")
    number(page, "[data-lens=aperture]", 12)
    require(page.locator("[data-lens=focus]").input_value() == "0", "Aperture edit changed another key's focus")
    page.click("#seqUndo")
    page.wait_for_function("()=>+document.querySelector('[data-lens=aperture]').value===0")
    number(page, "#seqAt", 0.75)
    page.wait_for_function("()=>+document.querySelector('[data-lens=focus]').value>0")
    number(page, "[data-lens=aperture]", 36)
    page.click("#lensBake")
    page.wait_for_function("()=>document.querySelector('.lighting-notice').textContent.includes('对焦距离')")
    page.click("#seqUndo")
    page.click("#seqRedo")
    page.wait_for_selector("#lightApply:enabled")
    shot(page, reports / "focus.png")
    page.click('[data-light-tab="sun"]')
    page.click('[data-preset="3"]')
    page.click('[data-light-tab="air"]')
    page.click('[data-sky="physical"]')
    number(page, '[data-light="scale"]', 28)
    number(page, '[data-light="mie"]', 2.5)
    for name, value in (("mistDensity", 0.06), ("mistHeight", -0.2), ("mistHalfHeight", 1.75), ("mistSun", 0.6)):
        number(page, f'[data-light="{name}"]', value)
    page.locator('[data-light="mistColor"]').fill("#859aca")
    page.click('[data-light-tab="ocean"]')
    number(page, '[data-light="waveHeight"]', 0.12)
    page.click("#seqClock")
    page.click("#lightSplit")
    page.wait_for_selector("#lightFrame.compare.paired #lightWipe")
    require(
        page.locator("#lightWipe span").all_inner_texts() == ["前镜", "后镜"],
        "Compare is not showing both shot endpoints",
    )
    shot(page, reports / "tracks.png")
    page.click("#lightSplit")
    page.click("#trialPlay")
    page.wait_for_function("()=>+document.querySelector('#seqAt').value>.8")
    page.click("#trialPlay")
    require(inspect(run)["runtime"] == before["runtime"], "Preview advanced gameplay")
    page.click('[data-light-tab="camera"]')
    number(page, "#seqAt", 0.75)
    page.wait_for_function("()=>+document.querySelector('[data-lens=aperture]').value===36")
    page.click("#seqPathPanel summary")
    page.select_option("#seqPath", RAIL)
    number(page, "#seqKeys", 5)
    page.click("#seqGenerate")
    page.wait_for_function("()=>document.querySelector('.lighting-notice').textContent.includes('5 个镜头键')")
    require(page.locator("#seqCount").inner_text() == "6 个时刻", "Non-camera channels were lost")
    page.click("#seqUndo")
    page.wait_for_function("()=>document.querySelector('#seqCount').textContent==='4 个时刻'")
    page.click("#seqRedo")
    page.wait_for_selector("#lightApply:enabled")
    shot(page, reports / "path.png")
    page.click("#lightApply")
    saved(page, LIVE)
    user = run.op("sequence.read", {"file": LIVE})
    require(len(user["keys"]) == 6 and user["source"] != digest(original), "No authored sequence")
    require(not any("cutFrom" in key for key in user["keys"]), "Replacing the camera path left an orphaned cut")
    fog = next(key["environment"] for key in user["keys"] if key["at"] == 0.75)
    require(
        fog["atmosphere"] == {"scale": 28, "mie": 2.5}
        and fog["mistDensity"] == 0.06
        and fog["mistHeight"] == -0.2
        and fog["mistHalfHeight"] == 1.75
        and fog["mistSun"] == 0.6
        and abs(fog["mistColor"][0] - 133 / 255) < 0.0001,
        fog,
    )
    half = sample(run, file=LIVE, at=0.5, image=True, sequenceClock=True)
    data = inspect(run)
    require(
        data["ticks"] == 30
        and data["trace"]["steps"] == before["trace"]["steps"]
        and data["changes"] == before["changes"]
        and data["dirty"]
        and scene.read_bytes() == source,
        "Sequence publish affected the scene draft or input",
    )
    state = data["runtime"]["state"]
    require(
        state["eye"] == half["camera3d"]["eye"]
        and state["fov"] == half["camera3d"]["fov"]
        and state["focus"] == half["camera3d"]["focus"] > 0
        and state["aperture"] == half["camera3d"]["aperture"] == 36
        and state["wave"] == half["ocean"]["waveHeight"]
        and abs(state["mist"] - 0.04) < 1e-6
        and state["mist"] == half["environment"]["mistDensity"]
        and state["presses"] == 1,
        state,
    )
    live = sample(run, file=LIVE, at=0.5, basis="live")
    require(
        live["ocean"]["waveHeight"] != half["ocean"]["waveHeight"],
        "Sampling a sparse key from the live world did not differ from authored scene defaults",
    )
    receipt = data["lastSave"]
    require(
        receipt["files"][LIVE] == {"before": digest(original), "after": user["source"]},
        "Missing archive identity",
    )
    # A saved edit remains undoable and still requires a fresh file identity.
    page.click("#seqUndo")
    page.wait_for_selector("#lightApply:enabled")
    page.locator("#seqName").fill("长廊")

    def collision(route):
        with (game.path / NEW).open("xb") as stream:
            stream.write(untouched)
        route.continue_()

    before_resource_accept(page, collision)
    page.click("#lightApply")
    page.wait_for_selector(".lighting-notice.error", timeout=30000)
    require(
        (game.path / NEW).read_bytes() == untouched and run.state()["stamp"] == data["stamp"],
        "A file created during preflight was overwritten",
    )
    (game.path / NEW).unlink()
    page.click("#lightApply")
    saved(page, NEW)
    require((game.path / RAIL).read_bytes() == untouched, "Path with the same leaf was overwritten")
    prior_keys = run.op("sequence.read", {"file": NEW})["keys"]
    require(len(prior_keys) == 4, "Undo did not survive publish")
    edit = sample(run, file=NEW, at=0.75)
    require(
        edit["cutFrom"]["focus"] > 0 and edit["cutFrom"]["shutter"] == 105 and edit["camera3d"]["shutter"] == 144,
        "Save or undo lost a shot endpoint",
    )
    require(
        all(k["camera3d"]["focus"] > 0 for k in prior_keys if "camera3d" in k)
        and next(k["ease"] for k in prior_keys if k["at"] == 0.75) == "spline",
        "Focal track or outgoing camera curve lost",
    )
    saved_bytes = (game.path / NEW).read_bytes()
    current = inspect(run)
    page.click("#seqRedo")
    page.wait_for_selector("#lightApply:enabled")

    def conflict(route):
        (game.path / NEW).write_bytes(saved_bytes + b"\n")
        route.continue_()

    before_resource_accept(page, conflict)
    page.click("#lightApply")
    page.wait_for_selector(".lighting-notice.error", timeout=30000)
    shot(page, reports / "conflict.png")
    require(
        (game.path / NEW).read_bytes() == saved_bytes + b"\n"
        and inspect(run)["stamp"] == current["stamp"]
        and single_mount(page),
        "Late source change was lost",
    )
    page.click("#seqUndo")
    page.click("#seqUndo")
    page.wait_for_selector("#lightApply:enabled")
    page.click("#lightApply")
    page.wait_for_selector(".lighting-notice.error")
    require((game.path / NEW).read_bytes() == saved_bytes + b"\n", "Undo bypassed conflict check")
    page.keyboard.press("Escape")
    page.click("#seqDiscard")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["runtime"] == current["runtime"], "Rejected sequence affected the active player")
    command(page, run, "undo")
    require(not run.state()["dirty"] and scene.read_bytes() == source, "Scene undo was consumed or reset")
    require((game.path / NEW).read_bytes() == saved_bytes + b"\n", "Scene change affected external data")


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
    if args.target == "web":
        staging(game, args.work / "staging")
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
    print("Studio sequence checks passed")


if __name__ == "__main__":
    main()
