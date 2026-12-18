"""Generate the Windows icon and sync the Ifscape mark across the site and apps."""
from __future__ import annotations

import argparse
import base64
from pathlib import Path
import re
import struct
import sys
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from toolchain.paths import ROOT, TOOLS
from toolchain.sessions.web import browser_path

SIZES = (16, 24, 32, 48, 64, 128, 256)
PAGES = (
    "engine/web/index.html",
    "scripts/showcase/index.html",
    "scripts/showcase/studio.html",
    "scripts/showcase/review.html",
    "scripts/showcase/cocreation.html",
)
TILE = '<rect width="100" height="100" rx="23" fill="#0C2330"/>'
LIGHT = ("#20A48C", "#F9B548", "#0C786F", "#DC7329", "#095552", "#B65225", "#16776C")


def glyph(svg, palette=None):
    body = svg.split(">", 1)[1].rsplit("</svg>", 1)[0]
    if palette:
        colors = iter(palette)
        body, count = re.subn(r'fill="[^"]+"', lambda _: f'fill="{next(colors, "")}"', body)
        if count != len(palette):
            raise ValueError("The SVG fills and icon palette must match")
    return re.sub(r">\s+<", "><", body.strip())


def sync_mark(path, pattern, mark):
    text = path.read_text(encoding="utf-8")
    text, count = re.subn(pattern, lambda m: m[1] + mark + m[2], text, flags=re.S)
    if count != 1:
        raise ValueError(f"Expected one marked SVG in {path}")
    return text


def tile(mark):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            + TILE + '<g transform="translate(6 7) scale(.88)">' + mark + '</g></svg>')


def windows_icon(svg):
    """Render each size from vector geometry using the existing Web test environment."""
    sys.path.insert(0, str(TOOLS / "python"))
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
        try:
            page = browser.new_page()
            images = page.evaluate("""async ([svg, sizes]) => {
                const mark = new Image();
                mark.src = "data:image/svg+xml," + encodeURIComponent(svg);
                await mark.decode();
                return sizes.map(size => {
                    const canvas = document.createElement("canvas");
                    canvas.width = canvas.height = size;
                    canvas.getContext("2d").drawImage(mark, 0, 0, size, size);
                    return canvas.toDataURL().split(",")[1];
                });
            }""", [svg, SIZES])
        finally:
            browser.close()
    header = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    payload = bytearray()
    for size, image in zip(SIZES, images, strict=True):
        png = base64.b64decode(image)
        offset = 6 + len(SIZES) * 16 + len(payload)
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset))
        payload.extend(png)
    return header + payload


def assets():
    source = (HERE / "ifscape.svg").read_text(encoding="utf-8")
    mark = glyph(source)
    light = glyph(source, LIGHT)
    mono = glyph(source, ["#102E37"] * len(LIGHT))
    icon = tile(mark)
    yield HERE / "ifscape.ico", windows_icon(icon)
    yield ROOT / "apps/studio/frontend/mark.svg", source.encode()
    for suffix, body in (("light", light), ("mono", mono)):
        header = source.partition(">")[0] + ">"
        yield HERE / f"ifscape-{suffix}.svg", f"{header}\n  {body}\n</svg>\n".encode()

    banner = ROOT / "docs/assets/ifscape.svg"
    yield banner, sync_mark(banner, r'(<g [^>]*id="ifscape-mark"[^>]*>).*?(</g>)', mark).encode()

    favicon = "data:image/svg+xml," + quote(icon, safe="/:=,")
    for name in PAGES:
        path = ROOT / name
        body = light if name.endswith("cocreation.html") else mark
        text = sync_mark(path, r'(<svg [^>]*data-ifscape="mark"[^>]*>).*?(</svg>)', body)
        text = re.sub(r'(<link rel="icon" href=")data:image/svg\+xml,[^"]+', r'\g<1>' + favicon, text)
        yield path, text.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Identify stale outputs without writing")
    args = parser.parse_args()
    pending = [(p, content) for p, content in assets() if not p.is_file() or p.read_bytes() != content]
    for path, content in pending:
        print(path.relative_to(ROOT))
        if not args.check:
            path.write_bytes(content)
    return int(args.check and bool(pending))


if __name__ == "__main__":
    raise SystemExit(main())
