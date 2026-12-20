"""Same-camera whitebox substitutions against the native player."""

from browser import require, shot
from editing import command, inspect, press

from apps.studio.collision import center
from toolchain.build.identity import identify


def exercise(page, run, game, reports):
    start = inspect(run)
    original = identify(game)
    ids = ["lamp", "gate"]
    garden = "assets/atelier/garden.glb"
    actor = "assets/atelier/actor.glb"

    def trial(model):
        page.fill("#assetSearch", model)
        page.click(f'.assetgrid button[data-source="{model}"]')
        page.wait_for_selector('#modelView[aria-busy="false"]')
        press(page, "modelSwap")
        page.wait_for_selector('#lightFrame.compare[aria-busy="false"]')

    def choose(name, value):
        page.select_option(f'[data-swap="{name}"]', value)
        page.wait_for_selector("#swapReview p")
        page.wait_for_selector('#lightFrame[aria-busy="false"]')

    def accept():
        require(page.is_disabled("#lightApply"), "Warnings skipped")
        page.check("#swapAccept")
        page.wait_for_selector("#lightApply:enabled")
        page.click("#lightApply")
        page.wait_for_selector("#lightApply", state="hidden")
        return inspect(run)

    body = {"shape": "box", "size": [1, 1, 1], "offset": [0.05, 0, 0]}
    command(page, run, "edit", {"changes": [dict(path="/entities/" + key + "/body3d", value=body) for key in ids]})
    command(page, run, "select", {"ids": ids})
    before = inspect(run)
    press(page, "filter:cube")
    trial(garden)
    choose("collision", "fit")
    choose("anchor", "origin")
    shot(page, reports / "try-origin.png")
    press(page, "dismiss")
    require(inspect(run)["content"] == before["content"], "Cancelling a replacement changed the scene")

    trial(garden)
    choose("materials", "clear")
    choose("fit", "bounds")
    require(
        page.evaluate("""() => document.querySelector('#lightBefore').toDataURL() !==
                        document.querySelector('#lightAfter').toDataURL()"""),
        "Missing preview comparison",
    )
    shot(page, reports / "try-base.png")
    after = accept()
    require(after["selectedIds"] == ids, "Lost multi-selection")
    for key in ids:
        item = after["runtime"]["entities"][key]
        require(item["mesh"]["model"] == garden, "Native player did not mount the new model")
        old = before["runtime"]["entities"][key]
        a, b = center(item, item["body3d"]), center(old, old["body3d"])
        require(max(abs(x - y) for x, y in zip(a, b)) < 1e-5, "Collision moved in game")
    require(identify(game) == original, "Replacement changed files before save")
    command(page, run, "undo")
    require(inspect(run)["content"] == before["content"], "Swap was not one edit")
    command(page, run, "undo")

    command(page, run, "select", {"ids": ["sign"]})
    plan = run.op("plan", {"replace": dict(ids=["sign"], source=actor, materials="clear")})
    command(page, run, "compose", dict(replace=plan["replace"], planHash=plan["planHash"], acceptWarnings=True))
    command(page, run, "edit", dict(path="/entities/sign/mesh/animation", value="Walk"))
    armed = inspect(run)
    trial(garden)
    require(
        "Walk" in page.inner_text("#swapReview .error") and page.is_disabled("#lightApply"),
        "Missing clip was not blocking",
    )
    shot(page, reports / "missing-clip.png")
    choose("motion", "detach")
    require("Walk" in page.inner_text("#swapReview .warning"), "Lost the name of the clip being detached")
    require(armed["content"] == inspect(run)["content"], "Dropped a binding during preview")
    shot(page, reports / "stop-motion.png")
    changed = accept()
    require(not changed["document"]["values"]["entities"]["sign"]["mesh"].get("animation"), "Motion still active")
    command(page, run, "undo")
    require(armed["content"] == inspect(run)["content"], "Undo did not restore the clip")
    command(page, run, "undo")
    command(page, run, "undo")
    require(inspect(run)["content"] == start["content"] and identify(game) == original, "Originals were not restored")
