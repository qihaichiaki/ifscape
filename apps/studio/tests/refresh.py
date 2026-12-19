"""Real WebGL resource replacement, playback rollback, history and feedback safety."""

import argparse
import hashlib
import json
from pathlib import Path
import wave

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, press, save
from fixtures import build_web
from illumination import fixture, NIGHT, WARM, ROSE
from interval import mark
from toolchain.projects.project import read_object


MODEL = "assets/light/灯座.glb"
SOUND = "assets/light/tap.wav"
STEREO = "assets/light/双音.ogg"
HALL = "scenes/hall.json"
SCRIPT = """
return {
    start = function(c)
        c.state = {presses = 0}
        c.play("assets/light/tap.wav", 0.25)
    end,
    update = function(c)
        if c.pressed("E") then c.state.presses = c.state.presses + 1 end
    end
}
"""


def media(game, material, count):
    from toolchain.assets import SurfaceMesh, BinaryScene

    mesh = SurfaceMesh("plinth")
    mesh.mat = material
    mesh.box((0, 0.5, 0), (1.4, 1, 1.4), "9f8868")
    (game.path / MODEL).write_bytes(BinaryScene(mesh, materials={material: {"roughness": 0.25}}).bytes())
    with wave.open(str(game.path / SOUND), "wb") as audio:
        audio.setparams((1, 2, 48000, count, "NONE", ""))
        audio.writeframes(b"\x00\x03" * count)


def exercise(page, run, game, reports, errors):
    from PIL import Image

    def pixels():
        return page.eval_on_selector("#gamePixels", "el=>el.toDataURL()")

    def check_files(files):
        for path, data in files.items():
            response = page.request.get(run.url + "resource/" + path)
            require(response.ok and response.body() == data, "Mounted media differs from " + path)

    def reload(*, error=None, **settings):
        plan = run.op("resources.scan")
        args = {"target": plan["target"], "replay": True, **settings}
        if error:
            result = run.op("resources.reload", args, code=1)
            require(result["error"]["code"] == error, result["error"])
        else:
            result = command(page, run, "resources.reload", args)
            require(result["stamp"] == plan["target"] and not result["previewError"], result.get("result"))
        require(len(page.frames) == 2, "Resource preparation left a player running")

    scene = game.path / game.game["scene"]
    script = game.path / game.game["script"]
    original = scene.read_bytes()
    command(page, run, "select", {"id": "lamp"})
    command(page, run, "edit", {"path": "/entities/lamp/light/cookie", "value": ROSE})
    steps = [{"op": "key", "key": "E", "down": True}, {"op": "advance", "frames": 12}, {"op": "clear"}]
    command(page, run, "drive", {"steps": steps})
    before = inspect(run)
    cold = pixels()
    require(run.op("resources.scan")["total"] == 0, "Fresh project reported changes")
    script.write_text(SCRIPT, encoding="utf-8")
    (game.path / NIGHT).write_bytes((game.path / WARM).read_bytes())
    media(game, "clay", 2400)
    (game.path / STEREO).write_bytes((ROOT / "tests/fixtures/media/pair.ogg").read_bytes())
    write_json(game.path / HALL, {"name": "hall", "entities": [{"id": "lamp", "position": [99, 0, 0]}]})
    changes = run.op("resources.scan")
    require(changes["counts"] == {"added": 4, "changed": 2, "removed": 0}, changes)
    fail = run.op("save", {"stamp": before["stamp"], "content": before["content"]}, code=1)
    require(fail["error"]["code"] == "source_conflict", fail)
    press(page, "resources")
    page.wait_for_selector("#repeatInput:checked")
    shot(page, reports / "scan.png")
    press(page, "confirmResources")
    page.wait_for_selector("#busy", state="hidden", timeout=30000)
    after = inspect(run)
    require(after["resourceEpoch"] == 1 and before["content"] == after["content"], "Draft was lost")
    require(after["stamp"] == changes["target"] and after["runtime"]["state"]["presses"] == 1, "Input did not replay")
    require(after["selection"] == "lamp" and after["ticks"] == 12 and after["trace"]["steps"] == steps, "Lost timeline")
    require(after["changes"] == before["changes"] and scene.read_bytes() == original, "Refresh wrote to source")
    require(HALL in after["scenes"] and any(c["source"] == MODEL for c in after["catalog"]), "Missing additions")
    warm = pixels()
    require(warm != cold, "A replacement IBL did not change the image")
    shot(page, reports / "warm.png")
    press(page, "filter:audio")
    press(page, "asset:" + STEREO)
    audio = page.locator("#modal audio")
    page.wait_for_function("()=>document.querySelector('#modal audio')?.readyState >= 1")
    require(abs(audio.evaluate("element=>element.duration") - 1.28) < 0.01, "Stale Ogg preview")
    require(page.request.get(run.url + "resource/" + STEREO).headers["content-type"] == "audio/ogg", "Ogg MIME")
    page.keyboard.press("Escape")
    page.reload()
    page.wait_for_selector("#busy", state="hidden", timeout=30000)
    require(warm == pixels(), "Reloaded browser used the old pack")

    def external_edit(route):
        script.write_text(SCRIPT + "-- changed during preflight", encoding="utf-8")
        route.continue_()

    script.write_text(SCRIPT + "-- trial", encoding="utf-8")
    page.route("**/reload/**/game/game.data", external_edit, times=1)
    page.keyboard.press("Control+Shift+u")
    press(page, "confirmResources")
    page.wait_for_selector(".resource-changes .mount-detail")
    require("试载期间" in page.locator(".mount-detail").inner_text(), "Late source change was accepted")
    shot(page, reports / "conflict.png")
    page.keyboard.press("Escape")
    require(inspect(run)["stamp"] == after["stamp"] and warm == pixels(), "Late change affected active player")

    mounted = {name: (game.path / name).read_bytes() for name in (ROSE, SOUND, STEREO)}
    script.write_text("return {update = !!!}", encoding="utf-8")
    reload(error="resource_preview_failed")
    script.write_text('return {update = function(c) error("broken update") end}', encoding="utf-8")
    start = len(errors)
    reload(error="resource_preview_failed")
    # The dev host sends the deliberate Lua error and its native traceback to stderr.
    page.wait_for_timeout(30)
    log = errors[start:]
    if log:
        require("broken update" in log[0] and all(s.startswith(("stack traceback:", "\t")) for s in log[1:]), log)
        del errors[start:]
    script.write_text(SCRIPT, encoding="utf-8")
    (game.path / ROSE).write_bytes(b"invalid PNG")
    media(game, "cobalt", 4800)
    reload(error="invalid_resources")
    failed = inspect(run)
    require(
        warm == pixels() and failed["stamp"] == after["stamp"] and failed["ticks"] == 12, "Failed swap changed view"
    )
    check_files(mounted)
    command(page, run, "step", {"frames": 6})
    require(inspect(run)["ticks"] == 18, "Old player stopped working after a failed swap")

    Image.new("RGB", (32, 32), (44, 135, 210)).save(game.path / ROSE)
    reload()
    check_files({name: (game.path / name).read_bytes() for name in mounted})
    catalog = inspect(run)
    asset = next(a for a in catalog["assets"] if a["path"] == MODEL)
    require(asset["materials"][0]["name"] == "cobalt" and catalog["ticks"] == 18, "Stale model or timeline")
    require(pixels() != warm, "Lamp did not pick up the new projection")
    scene.write_bytes(original + b" ")
    reload(error="source_conflict", resetHistory=True)
    require(scene.read_bytes() == original + b" " and inspect(run)["dirty"], "External source overwritten")
    page.keyboard.press("Control+s")
    press(page, "confirmSave")
    press(page, "resolveConflict")
    page.locator(".draft-copy summary").click()
    draft = json.loads(page.locator(".draft-copy textarea").input_value())
    require(draft["changes"] == catalog["changes"] and draft["stamp"] == catalog["stamp"], "Wrong conflict diff")
    require(not page.locator('[data-action="confirmResources"]').count(), "Overlapping edit allowed")
    shot(page, reports / "draft.png")
    page.keyboard.press("Escape")
    scene.write_bytes(original)
    save(page, run)
    require(read_object(scene)["entities"][3]["light"]["cookie"] == ROSE, "Draft was not saved")
    command(page, run, "undo")
    save(page, run)
    require(scene.read_bytes() == original, "Undo after refresh lost exact source")

    command(page, run, "view", {"mode": "game"})
    command(page, run, "step", {"frames": 10})
    command(page, run, "freeze")
    page.wait_for_selector("#note")
    mark(page, "point", [640, 360])
    record = command(page, run, "feedback.save", {"note": "确认更新后的展厅。"})
    packet = Path(record["result"]["file"])
    evidence = hashlib.sha256(packet.read_bytes()).digest()
    fresh = read_object(scene)
    fresh["entities"][3]["position"] = [3, 5, 4]
    write_json(scene, fresh)
    reload(error="review_active")
    command(page, run, "resume")
    command(page, run, "pause")
    reload(error="history_reset_required")
    reload(resetHistory=True, replay=False)
    updated = inspect(run)
    require(updated["runtime"]["entities"]["lamp"]["position"] == [3, 5, 4], "External scene not adopted")
    require(updated["ticks"] == 0 and not updated["document"]["redo"], "Stale history survived replacement")
    require(hashlib.sha256(packet.read_bytes()).digest() == evidence, "Original feedback changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_web(game, args.work, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports, errors)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio staged resource refresh passed")


if __name__ == "__main__":
    main()
