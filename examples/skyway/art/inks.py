"""Small vector palette used by the Skyway illustrations. No external images."""
from pathlib import Path
from io import BytesIO
import math
import sys

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent.parent
if (ROOT / "toolchain/paths.py").is_file():
    sys.path.insert(0, str(ROOT))
    from toolchain.paths import TOOLS
    sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image, ImageDraw, ImageColor

ASSETS = PROJECT / "assets"
GENERATED = {}
INK, TEAL, DEEP = "#183b52", "#257482", "#235965"
WAX, CORAL, GOLD, PAPER = "#b23b32", "#f16b40", "#ffba53", "#fff5ce"


def blend(a, b, ratio):
    t = max(0, min(1, ratio))
    return tuple(round(v * (1 - t) + w * t) for v, w in zip(ImageColor.getrgb(a), ImageColor.getrgb(b)))


def turn(pts, center, degrees):
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    return [(center[0] + x*c - y*s, center[1] + y*c + x*s) for x, y in pts]


def cubic(a, b, c, d, n=22):
    def at(t):
        return tuple((1-t)**3*x + 3*t*(1-t)**2*y + 3*t*t*(1-t)*z + t**3*w for x, y, z, w in zip(a, b, c, d))
    return [at(i/n) for i in range(n+1)]


def save(pic, name):
    out = BytesIO()
    pic.save(out, format="PNG", optimize=True)
    GENERATED[ASSETS / "images" / (name + ".png")] = out.getvalue()


class Canvas:
    def __init__(self, w, h, scale=4, sky=False):
        self.w, self.h, self.s = w, h, scale
        self.pic = Image.new("RGB" if sky else "RGBA", (w*scale, h*scale))
        self.draw = ImageDraw.Draw(self.pic, "RGBA")

    def coords(self, pts):
        return [(round(x*self.s), round(y*self.s)) for x, y in pts]

    def line(self, pts, fill, width=1):
        p = self.coords(pts)
        self.draw.line(p, fill=fill, width=max(1, round(width*self.s)), joint="curve")

    def poly(self, pts, fill, edge=None, width=1.6):
        p = self.coords(pts)
        self.draw.polygon(p, fill=fill)
        if edge:
            self.line([*pts, pts[0]], edge, width)

    def box(self, x, y, w, h, fill, radius=0, edge=None, width=1.4):
        bounds = self.coords([(x, y), (x+w, y+h)])
        self.draw.rounded_rectangle(bounds, round(radius*self.s), fill, edge, round(width*self.s))

    def oval(self, x, y, rx, ry, fill, edge=None, width=1.4):
        bounds = self.coords([(x-rx, y-ry), (x+rx, y+ry)])
        self.draw.ellipse(bounds, fill, edge, round(width*self.s))

    def arc(self, x, y, rx, ry, a, b, color, width):
        bounds = self.coords([(x-rx, y-ry), (x+rx, y+ry)])
        self.draw.arc(bounds, a, b, color, max(1, round(width*self.s)))

    def star(self, x, y, size, fill, ratio=.32, n=4, edge=None):
        pts = []
        for i in range(n*2):
            a = math.pi*(i/n - .5)
            r = size if i%2 == 0 else size*ratio
            pts.append((x+r*math.cos(a), y+r*math.sin(a)))
        self.poly(pts, fill, edge, 1)

    def finish(self):
        return self.pic.resize((self.w, self.h), Image.Resampling.LANCZOS)

    def save(self, name):
        save(self.finish(), name)
