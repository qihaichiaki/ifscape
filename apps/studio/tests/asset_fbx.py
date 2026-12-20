"""Opt-in Windows round trip. Only this explicit test starts the specified local Blender."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

from browser import ROOT, before_resource_accept, browser, page_for, require, server, shot
from editing import command, inspect, point, press
from fixtures import build_player
from apps.studio.tests import asset_fixture, asset_tiles, move_in_view
from toolchain.assets import blender
from toolchain.build.content import sha256
from toolchain.projects.project import Project, read_object, write_json

FOLDER = "art/试装"
SOURCE = FOLDER + "/厘米.fbx"
RECIPE = SOURCE + ".json"
TARGET = "assets/models/巡夜人.glb"


def fixture(work, binary):
    game = asset_fixture.fixture(work)
    asset_tiles.populate(game.path, 0)
    move_in_view.fixture(game.path)
    write_json(game.path / "game.json", {**read_object(game.path / "game.json"), "scene": move_in_view.SCENE})
    (game.path / "art").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "BLENDER_"))}
    env.update(TEMP=str(work), TMP=str(work), BLENDER_USER_RESOURCES=str(work / "resources"))
    subprocess.run(
        [
            binary,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--offline-mode",
            "--threads",
            "2",
            "--python-exit-code",
            "1",
            "--python",
            ROOT / "tests/fixtures/dcc/make_fbx.py",
            "--",
            game.path / FOLDER,
        ],
        check=True,
        env=env,
        cwd=work,
        timeout=120,
    )
    return Project.load(str(game.path))


def exercise(page, run, game, reports):
    page.set_default_timeout(35000)
    command(page, run, "view", {"mode": "scene", "grid": False})
    initial = inspect(run)
    recipe, target = game.path / RECIPE, game.path / TARGET
    originals = {p: sha256(p) for p in recipe.parent.iterdir()}
    embedded = run.op("resources.fbx", {"file": FOLDER + "/米.fbx"})["fbx"]
    require(embedded["metersPerUnit"] == 1 and embedded["textures"][0]["embedded"], embedded)
    missing = run.op("resources.fbx", {"file": SOURCE})
    require("ticket" not in missing and missing["missing"] == ["砖 色.png"], missing)
    require(missing["fbx"]["joints"] == 65 and missing["fbx"]["metersPerUnit"] == 0.01, missing)
    require(run.op("resources.fbx.import", {}, code=1)["error"]["code"] == "unknown_operation", "CLI ran Blender")

    def open_source(file):
        press(page, "assetDesk")
        page.click("#assetFbx")
        page.click(f'[data-fbx="{file}"]')
        page.wait_for_selector("#fbxState")

    def accept():
        page.click("#fbxApply")
        page.wait_for_selector("#fbxReopen,#assetRetry", timeout=120000)
        require(page.is_visible("#fbxReopen"), page.inner_text("#assetInfo"))
        page.wait_for_selector("#assetModelImage")
        return inspect(run)

    open_source(SOURCE)
    require(not page.is_visible("#fbxApply"), "Incomplete recipe accepted")
    shot(page, reports / "connections.png")
    page.fill("#fbxOutput", TARGET)
    page.fill('[data-image="砖 色.png"]', "贴图.png")
    page.click(".fbx-takes summary")
    page.fill('[data-take="Armature|Walk_Loop"]', "漫步")
    page.fill("#fbxOutput", "outside.glb")
    page.click("#fbxCheck")
    page.wait_for_selector("#fbxCheck:enabled")
    require(page.inner_text("#fbxIssue"), "Missing correction advice")
    require(page.input_value('[data-take="Armature|Walk_Loop"]') == "漫步", "Failed check lost the clip name")
    page.fill("#fbxOutput", TARGET)
    page.click("#fbxCheck")
    page.wait_for_selector("#fbxApply:enabled")
    page.fill("#fbxOutput", "assets/models/other.glb")
    require(page.is_disabled("#fbxApply"), "An edit reused an earlier approval")
    page.fill("#fbxOutput", TARGET)
    shot(page, reports / "proposal.png")
    published = []

    def check(route):
        published.append(recipe.exists() or target.exists())
        route.continue_()

    before_resource_accept(page, check)
    state = accept()
    require(published == [False] and recipe.is_file() and target.is_file(), "Publish outran the player")
    require(state["content"] == initial["content"], "Import changed scene draft")
    require(read_object(recipe)["fbx"]["textures"] == {"砖 色.png": "贴图.png"}, "Texture link lost")
    raw = target.read_bytes()
    model = next(x for x in state["assets"] if x["path"] == TARGET)
    require(
        model["geometry"]["joints"] == 65
        and len(model["clips"]) == len(missing["fbx"]["takes"])
        and "漫步" in model["clips"],
        model,
    )
    shot(page, reports / "imported.png")
    manifest = game.path / "art/imports.json"
    lock = manifest.with_suffix(".lock.json")
    preview = run.op("resources.fbx", {"file": RECIPE, "register": True})
    require(preview["preview"] and "ticket" not in preview and len(preview["files"]) == 2, preview)
    require(
        run.op("resources.fbx.register", {"ticket": "test"}, code=1)["error"]["code"] == "unknown_operation",
        "Registration was exposed as a remote write.",
    )
    page.click("#fbxRegister")
    page.wait_for_selector("#fbxConfirm")
    require(not manifest.exists() and not lock.exists(), "A preview wrote shared files")
    page.fill("#fbxRegisterPath", "art/new.json")
    require(page.is_disabled("#fbxConfirm"), "A changed destination reused an earlier approval")
    page.fill("#fbxRegisterPath", "art/imports.json")
    page.click("#fbxReplan")
    page.wait_for_selector("#fbxConfirm:enabled")
    shot(page, reports / "registration.png")
    page.click("#fbxConfirm")
    page.wait_for_selector("#fbxSet")
    require("art/imports.json" in page.inner_text("#fbxSet summary"), "Missing shared record")
    require(target.read_bytes() == raw and not page.is_visible("#fbxRegister"), "Registration rewrote the model")
    require(read_object(manifest) == {"imports": [RECIPE.removeprefix("art/")]}, "Registration used a machine path")
    old_lock = lock.read_bytes()
    page.click("#fbxInspect")
    page.wait_for_selector("#assetModelImage")
    page.click("#assetModelImage")
    page.wait_for_selector('#modelView[aria-busy="false"]')
    page.click("#opposite")
    page.wait_for_selector('#modelView[aria-busy="false"]')
    page.select_option("#openingClip", "漫步")
    page.wait_for_function("()=>Number(document.querySelector('#openingTick').value)>5")
    page.click("#openingPlay")
    page.wait_for_selector('#modelView[aria-busy="false"]')
    shot(page, reports / "view.png")
    page.fill("#placeName", "guard")
    page.fill("#placeYaw", "178")
    press(page, "placeModel")
    page.wait_for_selector("#placeHint")
    page.mouse.move(*point(page, 460, 429))
    page.wait_for_function("() => document.querySelector('#statusInfo').textContent.includes('落在 ')")
    page.mouse.click(*point(page, 460, 429))
    page.wait_for_selector('[data-node="guard"].selected')
    before = inspect(run)
    require(run.op("motion", {"id": "guard"})["result"]["pose"]["animation"] == "漫步", "Opening action was lost")
    shot(page, reports / "placed.png")

    # Change the recipe again after the candidate rendered, before accepting.
    # The old actor must remain mounted with its unsaved animation binding.
    value = read_object(recipe)
    value["fbx"]["scale"] = 0.77
    write_json(recipe, value)
    open_source(RECIPE)
    require("art/imports.json" in page.inner_text("#fbxSet summary"), "Shared import was not discovered")
    desktop = page.viewport_size
    page.set_viewport_size({"width": 960, "height": 560})
    page.click(".fbx-takes summary")
    require(
        page.evaluate("""() => {
      const box = q => document.querySelector(q).getBoundingClientRect();
      const pane = box('#assetInfo');
      return box('.fbx-preview').bottom <= box('.fbx-confirm').top + 0.5 &&
        ['#fbxCheck','#fbxApply','#fbxReplace'].every(q => {
          const r = box(q);
          return r.left >= pane.left && r.right <= pane.right && r.top >= pane.top && r.bottom <= pane.bottom;
        });
    }"""),
        "Expanded action list hid the confirmation controls",
    )
    page.set_viewport_size(desktop)
    page.click("#fbxSet summary")
    page.fill("#fbxImports", "art/missing.json")
    page.click("#fbxCheck")
    page.wait_for_selector("#fbxCheck:enabled")
    require(
        "导入清单" in page.inner_text("#fbxIssue")
        and page.is_disabled("#fbxApply")
        and page.is_disabled("#fbxReplace"),
        "Stale approval survived a bad manifest",
    )
    page.fill("#fbxImports", "art/imports.json")
    page.click("#fbxCheck")
    page.wait_for_selector("#fbxCheck:enabled")
    page.wait_for_selector("#fbxReplace")
    require(page.input_value("#fbxImports") == "art/imports.json", "Explicit import set lost")
    require("guard" in page.inner_text("#fbxBindings") and "漫步" in page.inner_text("#assetInfo"), "Missing draft")
    require(page.is_disabled("#fbxApply"), "Reimport skipped replacement confirmation")
    page.check("#fbxReplace")
    shot(page, reports / "reimport.png")

    def intervene(route):
        value["fbx"]["scale"] = 0.84
        write_json(recipe, value)
        route.continue_()

    before_resource_accept(page, intervene)
    page.click("#fbxApply")
    page.wait_for_selector("#assetRetry", timeout=120000)
    require(target.read_bytes() == raw and read_object(recipe) == value, "Overwrote a concurrent edit")
    require(lock.read_bytes() == old_lock, "A rejected player trial wrote the shared lock")
    require(inspect(run)["stamp"] == before["stamp"], "Rejected candidate replaced a live player")
    page.click("#assetRetry")
    page.check("#fbxReplace")
    after = accept()
    require(after["dirty"] and after["content"] == before["content"], "Import rewrote the draft")
    require(Path(after["assetUpdate"]["backup"]).read_bytes() == raw, "Lost the old GLB")
    updated = next(x for x in after["assets"] if x["path"] == TARGET)
    ratio = updated["box"][1][1] / model["box"][1][1]
    require(abs(ratio - 0.84) < 0.002, ("Unchanged bounds", ratio))
    status = run.op("resources.fbx", {"file": RECIPE})
    require(status["status"] == "current" and status["imports"] == "art/imports.json", "Shared receipt was lost")
    record = read_object(lock)["entries"][RECIPE.removeprefix("art/")]
    require(record["sha256"] == sha256(target), "Shared lock did not contain the accepted result")
    page.click("#fbxReopen")
    page.wait_for_selector("#fbxState")
    require(page.input_value("#fbxImports") == "art/imports.json", "Reopened model lost its import set")
    shot(page, reports / "updated.png")
    press(page, "dismiss")
    page.wait_for_selector('[data-node="guard"].selected')
    shot(page, reports / "retained.png")
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"] and target.exists(), "Undo history was lost")
    require(all(sha256(p) == digest for p, digest in originals.items()), "FBX or texture changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    binary = blender.executable(args.blender)
    os.environ["IFSCAPE_BLENDER"] = str(binary)
    work = args.work.absolute()
    work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    home = work / "home"
    home.mkdir()
    game = fixture(work, binary)
    build = build_player(game, work, "windows", jobs=args.jobs)
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        exercise(page, run, game, args.reports)
        require(not errors, errors)
        page.close()


if __name__ == "__main__":
    main()
