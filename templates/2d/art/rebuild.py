"""Regenerate the original 2D starter art. Requires Pillow, no external images."""

import math
from pathlib import Path
import random
import sys

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent.parent
# A standalone copy of the template can use Pillow from its own environment.
if (ROOT / "toolchain/paths.py").is_file():
    sys.path.insert(0, str(ROOT))
    from toolchain.paths import TOOLS
    sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image, ImageDraw

ASSETS = PROJECT / "assets"
ASSETS.mkdir(exist_ok=True)
rng = random.Random(7)
night = Image.new("RGB", (1280, 720))
draw = ImageDraw.Draw(night)
for y in range(720):
    t = y / 720
    draw.line((0, y, 1279, y), fill=(13 + int(36*t), 23 + int(60*t), 53 + int(79*t)))
for _ in range(330):
    x, y = rng.randrange(1280), rng.randrange(570)
    size = rng.choices((1, 2, 3), (8, 3, 1))[0]
    draw.ellipse((x, y, x + size, y + size), fill=rng.choice(("#6f9bc8", "#5987ba", "#c8dafa")))
for i, shade in enumerate(("#335680", "#2a466b", "#1d3256", "#142340")):
    ridge = [(x, 500 + 40*i + 40*math.sin(.008*x + i*7) + 15*math.cos(.025*x + i)) for x in range(0, 1281, 5)]
    draw.polygon([(0, 720), *ridge, (1280, 720)], fill=shade)
night.save(ASSETS / "night.png")

sheet = Image.new("RGBA", (384, 96))
for index, lift in enumerate((0, 4, 0, -4)):
    pilot = Image.new("RGBA", (288, 288))
    d = ImageDraw.Draw(pilot)
    d.ellipse((41, 54, 258, 250), fill="#78dcd5")
    d.ellipse((41, 36, 258, 224), fill="#e1fff6")
    d.ellipse((9, 141-lift*8, 92, 210-lift*3), fill="#93ede3")
    d.ellipse((113, 11, 175, 67), fill="#ffc067")
    d.ellipse((115, 87, 246, 186), fill="#192f53")
    for x in (150, 201):
        d.rounded_rectangle((x, 117, x+16, 154), 7, fill="#ffebce")
    sheet.alpha_composite(pilot.resize((96, 96), Image.Resampling.LANCZOS), (96*index, lift))
sheet.save(ASSETS / "pilot.png")
