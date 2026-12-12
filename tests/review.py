"""Exercise the fully offline review page and every original screenshot link."""
from __future__ import annotations

import argparse
from pathlib import Path

from host import require, ROOT, browser_path
from tools.cli.project import read_object
from playwright.sync_api import sync_playwright


def ready(page):
    page.wait_for_function("""() => ['browser','native'].every(id => {
        const im = document.getElementById(id);
        return im.complete && im.naturalWidth === 1280 && im.naturalHeight === 720;
    })""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local/release")
    parser.add_argument("--screens", type=Path, help="optional directory for layout inspection")
    args = parser.parse_args()
    root = args.reports.resolve()
    games = read_object(root / "games.json")
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    errors, requests = [], []
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser_path(), headless=True)
        try:
            page = app.new_page(device_scale_factor=1)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:")) else None)
            page.goto((root / "index.html").as_uri())
            ready(page)
            for width, height in [(1450, 940), (1100, 740), (900, 990), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                geometry = page.evaluate("""() => ({
                    width:document.documentElement.scrollWidth,
                    sidebar:document.querySelector('aside').getBoundingClientRect().right,
                    labels:[...document.querySelectorAll('aside button, #meta b')].every(b => b.scrollWidth<=b.clientWidth+1),
                    controls:document.querySelectorAll('#modes button').length
                })""")
                require(geometry["width"] == width and geometry["sidebar"] <= width and
                        geometry["labels"] and geometry["controls"] == 3, geometry)
                if args.screens:
                    page.screenshot(path=str(args.screens / (str(width) + ".png")), full_page=True)
            page.set_viewport_size({"width": 1360, "height": 900})
            for mode in ("100", "0", "50"):
                page.click(f'button[data-pos="{mode}"]')
                require(page.input_value("#split") == mode, "Wrong mask")
            page.locator("#split").press("ArrowRight")
            require(page.input_value("#split") == "51", "Keyboard control failed")
            seen = set()
            albums = {"tide": "screenshots", "vale": "screenshots"}
            parity = dict(games["imageParity"])
            if (root / "compatibility.json").is_file():
                albums["lumenrelay"] = "lumen"
                parity.update(read_object(root / "compatibility.json")["frames"])
            for game, directory in albums.items():
                page.click(f'button[data-game="{game}"]')
                for index in range(page.locator("#scene option").count()):
                    value = page.input_value("#scene")
                    ready(page)
                    expected = parity[value]
                    seen.add(value)
                    actual = float(page.inner_text("#mean").split()[0])
                    require(abs(expected["meanRGB"] - actual) <= .000051, value)
                    for link, platform in (("#winlink", "windows"), ("#weblink", "web")):
                        target = page.get_attribute(link, "href")
                        require(target == f"{directory}/{platform}/{value}.png" and (root / target).is_file(), target)
                    page.click("#next")
                page.click("#prev")
                page.reload()
                ready(page)
                require(page.input_value("#scene") == value, "Lost selection on re-open")
            require(seen == parity.keys(), "Incomplete gallery")
            for name in ("repeatability", "devkit"):
                report = name + ".json"
                count = page.locator(f'#files a[href="{report}"]').count()
                require(count == int((root / report).is_file()), f"Optional report link: {name}")
            for href in page.locator("#files a").evaluate_all("links=>links.map(a=>a.getAttribute('href'))"):
                require((root / href).is_file(), href)
            require(not errors and not requests, errors + requests)
            print("Verified offline gallery:", len(seen), "frame pairs, 4 page widths, 3 modes, no outside requests")
        finally:
            app.close()


if __name__ == "__main__":
    main()
