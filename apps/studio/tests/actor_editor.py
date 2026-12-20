"""Create a biped from a project GLB, switch a draft, recover, save and play in Windows."""

import argparse
from pathlib import Path
import shutil

from browser import browser, page_for, require, server, shot
from editing import command, inspect, press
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
    game = Project.load(str(path))
    home = args.work / "home"
    home.mkdir()
    for exercise in (create, resume):
        # Resource acceptance publishes new JSON, so the initial no-build
        # directory must be restaged before the recovery session opens.
        build = build_player(game, args.work, "windows", jobs=args.jobs)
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
    print("Studio native biped fitting, draft, undo, recovery, save and playback passed")


if __name__ == "__main__":
    main()
