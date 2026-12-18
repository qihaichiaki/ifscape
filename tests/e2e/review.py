"""Exercise the fully offline review page and every original screenshot link."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require, ROOT, browser_path
from toolchain.projects.project import read_object
from playwright.sync_api import sync_playwright


def ready(page):
    page.wait_for_function("""() => ['browser','native'].every(id => {
        const im = document.getElementById(id);
        return im.complete && im.naturalWidth === 1280 && im.naturalHeight === 720;
    })""")


def check_examples(page, root, screens):
    page.goto((root / "COCREATION.html").as_uri())
    for name in ("skyway", "tidal"):
        page.click(f'button[data-game="{name}"]')
        for host in ("windows", "web"):
            page.click(f'button[data-host="{host}"]')
            page.wait_for_function("""() => [...document.images].every(
                im => im.complete && im.naturalWidth === 1280 && im.naturalHeight === 720)""")
            for key, expected in (("old", f"beta/{name}/{host}/before.png"),
                                  ("fresh", f"beta/{name}/{host}/after.png"),
                                  ("editor", f"beta/{name}/web/editor.png"),
                                  ("review", f"beta/{name}/web/review.png")):
                require(page.get_attribute("#" + key, "src") == expected, expected)
            require(page.get_attribute("#winLink", "href") == f"examples/{name}-{host}/victory.png", name)
            for link in page.locator("a").evaluate_all("items=>items.map(a=>a.getAttribute('href'))"):
                require(link and (link.startswith("#") or (root / link).is_file()), link)
            for cut in ("0", "100", "50"):
                page.click(f'button[data-cut="{cut}"]')
                require(page.input_value("#split") == cut and page.is_visible("#divider") == (cut == "50"), cut)
            page.locator("#split").press("ArrowLeft")
            require(page.input_value("#split") == "49", "Co-creation keyboard control failed")
        page.click('button[data-cut="100"]')
        for width, height in ((1450, 940), (1024, 850), (810, 980), (390, 844), (320, 720)):
            page.set_viewport_size({"width": width, "height": height})
            geometry = page.evaluate("""() => ({
                width:document.documentElement.scrollWidth,
                buttons:[...document.querySelectorAll('button')].every(b => b.scrollWidth<=b.clientWidth+1),
                stage:document.querySelector('#art').getBoundingClientRect().width
            })""")
            require(geometry["width"] == width and geometry["buttons"] and geometry["stage"] > 260, geometry)
            if screens and width in (1450, 390):
                page.screenshot(path=screens / f"{name}-{width}.png", full_page=True)
        page.set_viewport_size({"width": 1300, "height": 960})
    print("Verified both co-creation examples on two hosts at five widths")


def check_studio(page, root, screens):
    page.goto((root/"index.html").as_uri())

    def loaded():
        page.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)")

    loaded()
    for width, height in [(1520, 960), (1280, 840), (900, 900), (768, 940), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        require(page.evaluate("document.documentElement.scrollWidth") == width, f"Studio width {width}")
        if screens:
            page.screenshot(path=screens/f"studio-{width}.png", full_page=True)
    page.set_viewport_size({"width": 1520, "height": 960})
    for name in ("skyway", "ash"):
        page.locator(f'button[data-game="{name}"]').first.click()
        base = f"studio/motion/{name}/"
        for stage in page.locator("[data-stage]").all():
            stage.click()
            loaded()
            require(page.get_attribute("#heroLink", "href") == base+stage.get_attribute("data-stage")+".png",
                    "Mismatched Studio capture")
        require(page.locator("#moments button").count() == 5, "Missing frame pairs")
        for index, button in enumerate(page.locator("#moments button").all()):
            button.click()
            loaded()
            tick = button.locator("b").inner_text()
            for id_, side in (("#orig", "game"), ("#prop", "proposal")):
                require(page.get_attribute(id_, "href") == base+f"frames/{tick}-{side}.png"
                        and page.locator(id_+" img").evaluate("x=>x.naturalWidth===1280&&x.naturalHeight===720"),
                        f"Wrong clean frame: {tick}/{side}")
            require(page.input_value("#tick") == str(index), "Frame and cursor differ")
        page.locator("#tick").press("ArrowLeft")
        require(page.input_value("#tick") == "3", "Keyboard did not step through actual samples")
        mode = page.get_attribute("#zoom", "aria-pressed")
        page.click("#zoom")
        require(page.get_attribute("#zoom", "aria-pressed") != mode, "No change in zoom")
        if screens:
            page.locator("#together").screenshot(path=screens/f"pair-{name}.png")
    for size in page.locator("[data-size]").all():
        size.click()
        loaded()
    for platform in ("web", "windows"):
        page.click(f'[data-platform="{platform}"]')
        require(page.locator("#players tbody tr").count() == 5, "Missing standalone games")
        for href in page.locator("#players a").evaluate_all("links=>links.map(a=>a.getAttribute('href'))"):
            require("-"+platform+"/" in href and (root/href).is_file(), "Player link: " + href)
    require(page.locator("#bench tbody tr").count() >= 15, "Missing performance samples")
    require(page.locator('#displays').inner_text().strip(), "No display-test status")
    print("Verified Studio offline page, 5 widths, 10 comparison pairs,",
          page.locator("[data-size]").count(), "layouts and launch records")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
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
            studio = (root / "studio/captures.json").exists()
            if studio:
                check_studio(page, root, args.screens)
            page.goto((root / ("games.html" if studio else "index.html")).as_uri())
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
            if (root / "development.json").is_file():
                require(page.locator('#nav a[href="COCREATION.html"]').count() == 1, "No co-creation link")
                check_examples(page, root, args.screens)
            require(not errors and not requests, errors + requests)
            print("Verified offline gallery:", len(seen), "frame pairs, 4 page widths, 3 modes, no outside requests")
        finally:
            app.close()


if __name__ == "__main__":
    main()
