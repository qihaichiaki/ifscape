"""Exercise a real staged move, the saved SDK receipt and byte-exact undo."""

import argparse
from pathlib import Path

from browser import before_resource_accept, browser, page_for, require, server, shot
from editing import command, inspect, press
from fixtures import build_player
from apps.studio.tests import aim_light, arrange_hierarchy, asset_attachments, asset_motion, asset_tiles
from apps.studio.tests import asset_drop, model_swap_editor, move_in_view
from apps.studio.tests.asset_fixture import ART, NEW, SET, SCENE, KIT, fixture, imports
from toolchain.projects.project import Project, read_object


def exercise(page, run, game, reports):
    def snapshot():
        return {p.relative_to(game.path).as_posix(): p.read_bytes() for p in game.path.rglob("*") if p.is_file()}

    def resource(name):
        return page.locator(f'#assetFiles [data-resource="{name}"]')

    def preview(to, *, reset=False):
        page.fill("#assetDestination", to)
        page.click("#assetPreviewMove")
        if reset:
            page.wait_for_selector("#assetReset")
            require(page.is_disabled("#assetPublish"), "Forgot to ask before discarding the scene undo history")
            page.check("#assetReset")
        page.wait_for_selector("#assetPublish:enabled")

    def publish():
        page.click("#assetPublish")
        page.wait_for_selector("#assetReverse", timeout=25000)

    source = snapshot()
    initial = inspect(run)
    press(page, "assetDesk")
    resource("assets/图样").click()
    resource(ART).click()
    page.wait_for_selector("#assetDestination")
    paths = sorted(b.get_attribute("data-jump") for b in page.locator(".asset-edge").all())
    require(paths == sorted((SCENE, KIT, "game.json")), paths)
    require("lamp" in page.inner_text("#assetInfo"), "Missing scene entity")
    shot(page, reports / "usage.png")
    page.click(f'.asset-edge[data-jump="{KIT}"]')
    page.wait_for_selector(f'.asset-edge[data-jump="{ART}"]')
    page.click(f'.asset-edge[data-jump="{ART}"]')
    preview(NEW)
    require(len(page.locator(".asset-rewrite").all()) == 3, "Missing reference rewrites")
    shot(page, reports / "plan.png")
    verified = []

    def untouched(route):
        verified.append(snapshot() == source)
        route.continue_()

    before_resource_accept(page, untouched)
    publish()
    require(verified == [True], "Moved an original before the renderer accepted the draft")
    shot(page, reports / "moved.png")
    moved = inspect(run)
    receipt = moved["assetUpdate"]["receipt"]
    require(moved["project"] == initial["project"] and moved["copy"] == initial["copy"], "Temporary project leaked")
    require(moved["stamp"] != initial["stamp"] and not moved["dirty"], "Moved manifest not mounted")
    require(moved["document"]["files"]["game.json"]["preload"] == [NEW], "Stale preload")
    require((game.path / NEW).read_bytes() == source[ART] and not (game.path / ART).exists(), "Missing target")
    require(read_object(game.path / KIT)["mesh"]["materials"]["*"]["albedo"] == NEW, "Stale prefab reference")
    require(run.op("resources.why", {"file": NEW})["directCount"] == 3, "Stale usage after move")
    page.click("#assetOpenMoved")
    page.wait_for_selector("#assetDestination")
    require(page.input_value("#assetDestination") == NEW, "Moved file not located")
    page.click("#assetHistory")
    page.wait_for_selector(f'[data-receipt="{receipt}"]')
    shot(page, reports / "history.png")
    page.click(f'[data-receipt="{receipt}"]')
    page.wait_for_selector("#assetPublish:enabled")
    publish()
    require(snapshot() == source and inspect(run)["stamp"] == initial["stamp"], "Undo changed the saved bytes")

    resource("assets/图样").click()
    preview("assets/新图")
    require("2 个文件" in page.inner_text("#assetInfo"), "Folder move missing files")
    publish()
    require(not (game.path / SET).exists() and (game.path / "assets/新图/条纹.png").is_file(), "Batch move failed")
    page.click("#assetReverse")
    page.wait_for_selector("#assetPublish:enabled")
    publish()
    require(snapshot() == source, "Batch undo failed")

    # Import while a scene edit is still in progress. None of the imported
    # bytes or temporary preload entries may leak into the source early.
    press(page, "dismiss")
    command(page, run, "edit", {"path": "/entities/lamp/position", "value": [-1.8, 0.2, 0.1]})
    draft = inspect(run)
    page.locator("#panel-assets").evaluate("""panel=>{
        const dataTransfer=new DataTransfer();
        dataTransfer.items.add(new File(['not yet transferred'],'待核对.png'));
        for(const type of ['dragover','drop'])
          panel.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer}));
    }""")
    require(page.input_value("[data-import-name]") == "待核对.png", "Asset panel drop ignored")
    page.click("#assetCancelImport")
    require(snapshot() == source and run.state()["stamp"] == draft["stamp"], "A cancelled drop changed the project")
    selected = imports()

    def choose(files):
        page.set_input_files(
            "#assetImportFiles", [dict(name=k, mimeType="application/octet-stream", buffer=v) for k, v in files.items()]
        )

    choose(selected)
    folder = "assets/导入 新灯"
    page.fill("#assetImportFolder", folder)
    page.locator("[data-import-name]").first.fill("灯座.glb")
    shot(page, reports / "import.png")
    before_resource_accept(page, untouched)
    page.click("#assetApplyImport")
    page.wait_for_selector("#assetOpenPreview", timeout=30000)
    active = inspect(run)
    additions = {folder + "/" + k.replace("灯架", "灯座"): v for k, v in selected.items()}
    require(verified == [True, True], "Wrote media before the player loaded it")
    require(snapshot() == {**source, **additions}, "Unreviewed changes during import")
    require(active["content"] == draft["content"] and active["dirty"], "Lost scene draft on import")
    require(active["document"]["files"]["game.json"]["preload"] == [ART], "Temporary preload reached the editor")
    require(active["assetUpdate"]["files"] == list(additions), "Incorrect import receipt")
    page.click("#assetOpenPreview")
    page.wait_for_selector('#modelView[aria-busy="false"]')
    require(not page.inner_text("#placeError"), "Imported model failed to render")
    shot(page, reports / "model.png")
    page.click('[data-action="assetDesk:assets/导入 新灯/灯座.glb"]')
    page.wait_for_selector("#assetOpenPreview")
    choose({"损坏.wav": b"RIFF\x04\0\0\0WAVE", "不应写入.png": selected["色卡.png"]})
    page.click("#assetApplyImport")
    page.wait_for_selector("#assetRetry", timeout=30000)
    require("损坏.wav" in page.inner_text("#assetInfo"), "Failure did not identify the bad clip")
    require(snapshot() == {**source, **additions} and inspect(run)["stamp"] == active["stamp"], "Partial media import")
    shot(page, reports / "bad-audio.png")
    press(page, "dismiss")
    command(page, run, "undo")
    initial = inspect(run)
    require(not initial["dirty"], "Scene undo history lost on import")
    source = snapshot()
    press(page, "assetDesk")

    # A file introduced during trial must survive. The old content must
    # remain mounted. Do not use a mock player for this race.
    page.fill("#assetQuery", "信标")
    resource(ART).click()
    preview(NEW, reset=True)
    competing = game.path / NEW

    def intervene(route):
        competing.parent.mkdir(exist_ok=True)
        competing.write_bytes(source[SET])
        route.continue_()

    before_resource_accept(page, intervene)
    page.click("#assetPublish")
    page.wait_for_selector("#assetRetry", timeout=25000)
    require(snapshot() == {**source, NEW: source[SET]}, "Overwrote a concurrent import")
    require(inspect(run)["stamp"] == initial["stamp"], "Rejected proposal replaced the running project")
    shot(page, reports / "race.png")
    page.click("#assetRefresh")
    page.wait_for_selector('[data-action="confirmResources"]')
    require(NEW in page.inner_text("#modal"), "No path from conflict to resource review")
    press(page, "dismiss")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_player(game, args.work, "windows", jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio asset references, move preview, batch undo, native media import and concurrent publication passed")
    # Keep the same native runtime; only the authored scene's media set changes.
    asset_tiles.populate(game.path)
    move_in_view.fixture(game.path)
    game = Project.load(str(game.path))
    build = build_player(game, args.work, "windows", jobs=args.jobs)
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            asset_tiles.exercise(page, run, game, args.reports)
            model_swap_editor.exercise(page, run, game, args.reports)
            move_in_view.exercise(page, run, args.reports)
            aim_light.exercise(page, run, args.reports)
            arrange_hierarchy.exercise(page, run, game, args.reports)
            asset_motion.exercise(page, run, args.reports)
            asset_attachments.exercise(page, run, game, args.reports)
            asset_drop.exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "gallery-failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print(
        "Studio gallery, prefab previews, search, drag, model replacement, in-view staging and media invalidation passed"
    )


if __name__ == "__main__":
    main()
