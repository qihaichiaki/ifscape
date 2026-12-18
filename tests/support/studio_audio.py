"""Load the Studio monitor that belongs to the source tree or selected workbench."""

from pathlib import Path

from tests.support.host import require, serve
from toolchain.build.package import sha256
from toolchain.projects.project import read_object

MODULES = ("sound.js", "ui.js")


def frontend(cli: Path | None = None) -> Path:
    if cli is None:
        from apps.studio.service import STATIC

        return STATIC

    # Older workbenches shipped Studio under studio/web. Use the selected
    # installation's receipt and never mix its files with the current checkout.
    engine = cli.resolve().parent / "Engine"
    receipt = read_object(engine / "Studio.json")
    files = receipt.get("files")
    require(receipt.get("component") == "Studio" and isinstance(files, dict), "Invalid Studio receipt")
    for folder in ("apps/studio/frontend", "studio/web"):
        if f"{folder}/sound.js" in files:
            for name in MODULES:
                path = engine / folder / name
                require(
                    path.is_file() and sha256(path) == files.get(f"{folder}/{name}"),
                    f"Missing or modified Studio module: {path}",
                )
            return engine / folder
    raise AssertionError(f"Missing Studio audio monitor in {engine / 'Studio.json'}")


def evaluate_monitor(browser, script, args=None, *, folder=None):
    with serve(folder or frontend()) as url, browser.new_page() as page:
        # The short-lived tab can close while Chrome is still fetching its icon.
        page.route("**/favicon.ico", lambda route: route.fulfill(status=204))
        page.goto(url + "sound.js")
        return page.evaluate(script, args)
