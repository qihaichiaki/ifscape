"""Check the actual offline release index against its batch, without opening external resources."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from urllib.parse import quote

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, browser_path, require
from playwright.sync_api import sync_playwright
from scripts.evidence import report_files
from scripts.review import page as render_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--screens", type=Path, help="optional directory for layout inspection")
    args = parser.parse_args()
    root = args.reports.resolve()
    files = report_files(root)
    index = root / "index.html"
    require(index.read_bytes() == render_index(root, files).encode("utf-8"), "Stale release index")
    links = sorted(quote(k) for k in files if k.endswith((".json", ".png")) and k != "verification.json")
    images = [url for url in links if url.endswith(".png")]
    require(images, "No screenshots in release batch")
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
        try:
            page = browser.new_page(offline=True)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda req: errors.append(req.url) if not req.url.startswith("file:") else None)
            page.goto(index.as_uri())
            targets = page.locator("a").evaluate_all("links => links.map(a => a.getAttribute('href'))")
            require(sorted(targets) == links, "Missing or unexpected local report links")
            loaded = page.locator("img").evaluate_all(
                "list => list.filter(i => i.complete && i.naturalWidth > 0).map(i => i.getAttribute('src'))"
            )
            require(sorted(loaded) == images, "Missing or unreadable screenshots")
            for width in (390, 800, 1440):
                page.set_viewport_size({"width": width, "height": 900})
                require(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Overflow at {width}")
                if args.screens:
                    page.screenshot(path=args.screens / f"review-{width}.png")
            require(not errors, str(errors))
        finally:
            browser.close()
    print(f"Verified offline release index with {len(links)} links and {len(images)} screenshots")


if __name__ == "__main__":
    main()
