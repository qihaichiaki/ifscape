"""Exercise a real staged move, the saved SDK receipt and byte-exact undo."""

import argparse
from pathlib import Path

from browser import before_resource_accept, browser, page_for, require, server, shot
from editing import inspect, press
from fixtures import build_player
from apps.studio.tests.asset_fixture import ART, NEW, SET, SCENE, KIT, fixture
from toolchain.projects.project import read_object


def exercise(page, run, game, reports):
    def snapshot():
        return {p.relative_to(game.path).as_posix(): p.read_bytes() for p in game.path.rglob("*") if p.is_file()}

    def resource(name):
        return page.locator(f'#assetFiles [data-resource="{name}"]')

    def preview(to):
        page.fill("#assetDestination", to)
        page.click("#assetPreviewMove")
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

    # A file introduced during trial must survive. The old content must
    # remain mounted. Do not use a mock player for this race.
    page.fill("#assetQuery", "信标")
    resource(ART).click()
    preview(NEW)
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
    print("Studio asset references, move preview, batch undo and concurrent publication passed")


if __name__ == "__main__":
    main()
