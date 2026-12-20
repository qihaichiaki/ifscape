"""Create a biped from a project GLB, switch a draft, recover, save and play in Windows."""

import argparse
import json
from pathlib import Path
import shutil

from browser import browser, cli, page_for, require, server, shot
from cloth_editor import lantern, run_cloth
from editing import command, inspect, point, press
from fixtures import build_player
from apps.studio.tests.environment import ROOT
from toolchain.build.content import sha256
from toolchain.projects.project import Project, read_object

MODEL = "assets/models/行者.glb"
ORIGINAL = "assets/models/actor.glb"
ENTRY = "assets/actors/行者/actor.prefab.json"
BASE = "assets/actor.prefab.json"
SCENE = "scenes/main.json"


def active(run, expected):
    result = inspect(run)
    state = result["document"]
    entry, model = (ENTRY, MODEL) if expected else (BASE, ORIGINAL)
    require(state["instances"]["actor"]["file"] == entry, state["instances"]["actor"])
    require(state["values"]["entities"]["actor"]["mesh"]["model"] == model, "Wrong draft model")
    return result


def change(page, run, key, expected):
    revision = run.state()["revision"]
    page.keyboard.press(key)
    page.wait_for_function("n=>document.querySelector('.revision')?.textContent==='r'+n", arg=revision + 1)
    active(run, expected)


def create(page, run, game, reports):
    before = {p: sha256(game.path / p) for p in (SCENE, BASE, MODEL)}
    page.set_viewport_size({"width": 960, "height": 560})
    press(page, "assetDesk")
    page.click('[data-resource="assets/models"]')
    page.click(f'[data-resource="{MODEL}"]')
    page.click("#assetActor")
    page.select_option('[data-role="idle"]', "Walk")
    page.click("#actorFit")
    page.wait_for_function("()=>document.querySelector('#actorIssue').textContent.includes('重复')")
    page.select_option('[data-role="idle"]', "Idle_Loop")
    page.click("#actorFit")
    page.wait_for_selector("#actorCreate")
    require(not (game.path / ENTRY).exists(), "Fitting wrote to the project")
    require("Walk" in page.locator("#actorReport").inner_text(), "Missing measured gait")
    require("spine_01" in page.locator("#actorReport").inner_text(), "Missing upper-body root")
    shot(page, reports / "actor-fit.png")
    page.click("#actorCreate")
    page.wait_for_selector("#actorTry", timeout=45000)
    require(read_object(game.path / ENTRY)["mesh"]["model"] == MODEL, "Wrong GLB")
    page.click("#actorTry")
    page.wait_for_selector("#actorUse")
    require("行者.glb" in page.locator("#actorSwitch").inner_text(), "Missing source comparison")
    page.click("#actorUse")
    page.wait_for_function("()=>document.querySelector('.changed-dot')")
    active(run, True)
    change(page, run, "Control+z", False)
    change(page, run, "Control+y", True)
    require({p: sha256(game.path / p) for p in before} == before, "Draft changed an original")


def resume(page, run, game, reports):
    state = active(run, True)
    require(state["dirty"], "Draft did not survive reopening")
    require(state["document"]["source"]["entities"]["actor"]["mesh"]["model"] == ORIGINAL, "Lost saved role")
    command(page, run, "save", {"stamp": state["stamp"], "content": state["content"]})
    require(read_object(game.path / SCENE)["prefabs"]["actor"] == {"source": ENTRY}, "Failed to save source")
    change(page, run, "Control+z", False)
    change(page, run, "Control+y", True)
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing", timeout=30000)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    shot(page, reports / "actor-native.png")


def switch(page, run, *, install):
    revision = run.state()["revision"]
    page.click("#confirmActorEntry")
    page.wait_for_function(
        "n=>document.querySelector('.revision')?.textContent==='r'+n", arg=revision + 1, timeout=45000
    )
    state = inspect(run)
    scene = "scenes/player.json" if install else SCENE
    require(state["editorScene"] == state["entryScene"] == state["runtime"]["scene"] == scene, state["editorScene"])


def rehearse(page, run, game, reports):
    before = {p: sha256(game.path / p) for p in ("game.json", SCENE, "assets/scripts/main.lua", ENTRY, MODEL)}
    press(page, "assetDesk")
    page.fill("#assetQuery", "actor.prefab.json")
    page.click(f'[data-resource="{ENTRY}"]')
    page.click("#actorRun")
    page.wait_for_selector("#placeHint")
    x, y = point(page, 406, 509)
    page.mouse.move(x, y)
    page.wait_for_function("()=>document.querySelector('#statusInfo').textContent.includes('ground')")
    shot(page, reports / "spawn.png")
    page.mouse.click(x, y)
    page.wait_for_selector("#trialFrame img", timeout=45000)
    require("ground" in page.inner_text("#trialStatus"), page.inner_text("#actorTrial"))
    shot(page, reports / "trial.png")
    page.click("#actorInstall")
    page.click("#actorEntryBack")
    page.keyboard.press("F5")
    page.wait_for_selector("#trialFrame.running")
    page.wait_for_timeout(320)
    page.keyboard.press("F8")
    page.wait_for_selector("#trialFrame:not(.running)")
    require("ground" in page.inner_text("#trialStatus"), page.inner_text("#actorTrial"))
    require(inspect(run)["runtime"]["scene"] == SCENE, "Changed the original player")
    page.click("#actorInstall")
    page.wait_for_selector("#confirmActorEntry")
    require(not (game.path / "scenes/player.json").exists(), "Premature scene publication")
    require({p: sha256(game.path / p) for p in before} == before, "Rehearsal modified the project")
    switch(page, run, install=True)
    require(sha256(game.path / "game.json") != before.pop("game.json"), "Entry did not change")
    require({p: sha256(game.path / p) for p in before} == before, "Changed original scene, script or assets")
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing", timeout=30000)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    require(inspect(run)["runtime"]["state"]["actor"]["grounded"], "Failed to stand on new ground")
    shot(page, reports / "controller.png")


def restore(page, run, game, reports):
    require(inspect(run)["entryScene"] == "scenes/player.json", "Did not reopen installed scene")
    page.locator("[data-tab]").filter(has_text="资源").first.click()
    press(page, "assetDesk")
    page.click("#assetRestoreEntry")
    shot(page, reports / "restore.png")
    switch(page, run, install=False)
    require(
        (game.path / "game.json").read_bytes() == (ROOT / "templates/basic3d/game.json").read_bytes(),
        "Lost original bytes",
    )
    require((game.path / "scenes/player.json").is_file(), "Restoring entry removed author's work")


def controller(args, author):
    path = args.work / "码头"
    shutil.copytree(ROOT / "templates/basic3d", path)
    shutil.copytree(author / "assets/actors", path / "assets/actors")
    (path / MODEL).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(author / MODEL, path / MODEL)
    home = args.work / "试跑"
    home.mkdir()
    for exercise in (rehearse, restore):
        game = Project.load(str(path))
        build = build_player(game, args.work, "windows", jobs=args.jobs)
        if exercise is rehearse:
            settings = dict(
                entry=ENTRY,
                at=[0, 0, 3],
                surface="ground",
                solids=["cube"],
                steps=[dict(op="key", key="W", down=True), dict(op="advance", frames=45)],
            )
            wall = cli(
                "studio",
                "project",
                path,
                "--op",
                "actor.run",
                "--args",
                json.dumps(settings),
                "--build-dir",
                build,
                "--no-build",
                "--out",
                args.reports / "blocked.png",
            )
            require(wall["spawn"]["ok"] and 1.24 < wall["sample"]["feet"][2] < 1.27, wall["sample"])
        with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
            page, errors = page_for(web, run)
            try:
                exercise(page, run, game, args.reports)
                require(not errors, errors)
            except Exception:
                shot(page, args.reports / "trial-failure.png")
                print(errors)
                raise
            page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    path = args.work / "第三人称"
    shutil.copytree(ROOT / "templates/locomotion", path)
    shutil.copyfile(path / ORIGINAL, path / MODEL)
    lantern(path)
    game = Project.load(str(path))
    home = args.work / "home"
    home.mkdir()
    for exercise in (create, resume):
        # Resource acceptance publishes new JSON, so the initial no-build
        # directory must be restaged before the recovery session opens.
        build = build_player(game, args.work, "windows", jobs=args.jobs)
        if exercise is create:
            run_cloth(game, build, args.work, args.reports)
        with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
            page, errors = page_for(web, run)
            try:
                exercise(page, run, game, args.reports)
                require(not errors, errors)
            except Exception:
                shot(page, args.reports / "failure.png")
                print(errors)
                raise
            page.close()
    controller(args, path)
    print("Studio biped fitting, draft, undo, recovery, private play, entry switch and restore passed")


if __name__ == "__main__":
    main()
