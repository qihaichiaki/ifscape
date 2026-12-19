"""Offline presentation of a study. The original PNG files are kept byte for byte."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from toolchain.build.font_atlas import FONT
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem


def _label(value):
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and {"omittedBytes", "sha256"} <= value.keys():
        return f"已略去 {value['omittedBytes']} B"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _sheet(index, out):
    local_tools = str(TOOLS / "python")
    if local_tools not in sys.path:
        sys.path.insert(0, local_tools)
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
    except ImportError as exc:
        raise Problem("missing_pillow", "Install local tools using python scripts/bootstrap.py --python.") from exc

    moments = index["moments"]
    n = len(moments)
    cols = 1 if n == 1 else 2 if n in (2, 4) else 3 if n <= 9 else 4
    width = [0, 960, 624, 456, 352][cols]
    height = max(148, min(540, round(width * index["size"][1] / index["size"][0])))
    gap, edge, header, row_height = 16, 26, 90, height + 81
    total = 2 * edge + width * cols + gap * (cols - 1)
    paper = Image.new("RGB", (total, header + row_height * ((n + cols - 1) // cols) + 32), "#13171e")
    draw = ImageDraw.Draw(paper)
    white, mint, gold, grey = "#f3f6fa", "#87e5ce", "#ffda8e", "#abbbc7"
    fonts = {}
    for size, weight in ((14, 450), (15, 500), (17, 650), (25, 650)):
        font = ImageFont.truetype(str(FONT), size)
        font.set_variation_by_axes([weight])
        fonts[size] = font

    def caption(x, y, text, size, color, space, right=False):
        font = fonts[size]
        value = " ".join(str(text).split())[:200]
        if font.getlength(value) > space:
            length = len(value)
            while length and font.getlength(value[:length] + "…") > space:
                length -= 1
            value = value[:length] + "…"
        draw.text((x, y), value, font=font, fill=color, anchor="rm" if right else "lm")

    caption(edge, 27, "若境    /    画面研读", 14, mint, 240)
    caption(edge, 57, index["title"], 25, white, total - 400)
    status = "完成" if index["ok"] else "请检查"
    caption(
        total - edge,
        26,
        f"{index['platform'].upper()}    /    {index['size'][0]} × {index['size'][1]}",
        14,
        grey,
        260,
        True,
    )
    caption(
        total - edge,
        56,
        f"{status}    ·    {n} 个时刻    ·    {index['route']['ticks'] / 60:.2f} s",
        17,
        mint if index["ok"] else gold,
        355,
        True,
    )

    for i, row in enumerate(moments):
        y = header + row_height * (i // cols)
        x = edge + (width + gap) * (i % cols)
        with Image.open(out / row["image"]) as source:
            preview = ImageOps.contain(source.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)
            paper.paste(preview, (x + (width - preview.width) // 2, y + (height - preview.height) // 2))
        y += height
        tick = row["tick"]
        label = row["note"] or " + ".join(row["held"]) or f"{tick / 60:.2f} s"
        stamp = f"T {tick:04d}"
        extent = round(fonts[17].getlength(stamp)) + 16
        caption(x, y + 21, stamp, 17, mint, extent)
        caption(x + extent, y + 21, label, 17, gold if row["note"] else white, width - extent)
        values = [f"{p.rsplit('/', 1)[-1]}={_label(v)}" for p, v in row["selected"].items()]
        if "reference" in row:
            values.insert(0, f"Δ RGB  {row['reference']['meanRGB']:.2f}")
        if not values:
            values = [row["scene"], f"{row['counts']['draws']} draws"]
        caption(x, y + 47, "    ·    ".join(values), 15, grey, width)

    footer = paper.height - 24
    draw.line((edge, footer - 20, total - edge, footer - 20), fill="#33404a")
    caption(edge, footer, "T 为回放步，60 步约 1 秒。打开 index.html 对照原图。", 14, grey, total - 360)
    caption(
        total - edge, footer, f"IFSCAPE    /    {index['engine']}     ·     {index['build'][:10]}", 14, grey, 300, True
    )
    paper.save(out / "sheet.png")


def render(index, out):
    data = json.dumps(index, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    template = Path(__file__).with_name("study.html").read_text(encoding="utf-8")
    # Game titles, labels, paths and state values are data, including </script> and arbitrary markup.
    script = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    (out / "index.json").write_text(data + "\n", encoding="utf-8", newline="\n")
    (out / "index.html").write_text(template.replace("%%STUDY%%", script), encoding="utf-8", newline="\n")
    _sheet(index, out)
