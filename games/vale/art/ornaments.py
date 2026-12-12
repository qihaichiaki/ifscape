"""Vector UI artwork, generated at high resolution before rasterization."""

from math import sin, cos, tau
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gltf import ASSETS

OUT = ASSETS / "ui"
FONT = Path(__file__).resolve().parents[3] / "third_party" / "fonts" / "NotoSansSC.ttf"
WHITE = "#ffffff"
GOLD = "#ffcd6a"
PALE = "#fff2c6"
INK = "#142942"


class Canvas:
    def __init__(self, width, height, scale=4):
        self.size = width, height
        self.scale = scale
        self.image = Image.new("RGBA", (width * scale, height * scale))
        self.draw = ImageDraw.Draw(self.image)

    def points(self, xy):
        return [(round(x * self.scale), round(y * self.scale)) for x, y in xy]

    def poly(self, xy, fill=WHITE):
        self.draw.polygon(self.points(xy), fill)

    def line(self, xy, fill=WHITE, width=2):
        self.draw.line(self.points(xy), fill, round(width * self.scale), joint="curve")

    def circle(self, x, y, radius, fill=WHITE, stroke=0):
        box = self.points([(x - radius, y - radius), (x + radius, y + radius)])
        if stroke:
            self.draw.ellipse(box, outline=fill, width=round(stroke * self.scale))
        else:
            self.draw.ellipse(box, fill)

    def arc(self, x, y, radius, a, b, fill=WHITE, stroke=2):
        box = self.points([(x - radius, y - radius), (x + radius, y + radius)])
        self.draw.arc(box, a, b, fill=fill, width=round(stroke * self.scale))

    def star(self, x, y, radius, fill=WHITE, ratio=1):
        self.poly(
            [
                (x + radius * ratio * dx, y + radius * dy)
                for dx, dy in [
                    (0, -1),
                    (0.239, -0.21),
                    (1, 0),
                    (0.239, 0.21),
                    (0, 1),
                    (-0.239, 0.21),
                    (-1, 0),
                    (-0.239, -0.21),
                ]
            ],
            fill,
        )

    def text(self, x, y, txt, size, fill, weight, *, outline=None):
        face = ImageFont.truetype(str(FONT), round(size * self.scale))
        face.set_variation_by_axes([weight])
        self.draw.text(
            (round(x * self.scale), round(y * self.scale)),
            txt,
            font=face,
            fill=fill,
            anchor="mm",
            stroke_width=round(2 * self.scale) if outline else 0,
            stroke_fill=outline,
        )

    def save(self, name, density=1):
        target = tuple(v * density for v in self.size)
        self.image.resize(target, Image.Resampling.LANCZOS).save(OUT / (name + ".png"))


def mark():
    c = Canvas(440, 246)
    # Waxed cord, swallow tails and a tiny brass bell above the title.
    for s in (-1, 1):
        c.line([(220 + s * 28, 27), (220 + s * 80, 27), (220 + s * 108, 35), (220 + s * 143, 35)], GOLD, 1.15)
        c.star(220 + s * 150, 35, 4, GOLD, 1.36)
        c.star(220 + s * 172, 23, 7, PALE, 0.84)
        c.poly([(220 + s * 21, 25), (220 + s * 57, 13), (220 + s * 40, 24)], GOLD)
    c.circle(220, 12, 5, PALE, 2)
    c.poly([(201, 38), (206, 32), (208, 21), (213, 15), (227, 15), (232, 21), (234, 32), (239, 38)], GOLD)
    c.line([(202, 39), (238, 39)], PALE, 2)
    c.circle(220, 45, 3.6, GOLD)
    for i, glyph in enumerate("风铃谷"):
        x = 74 + i * 146
        y = 102 + (i % 2) * 5
        c.text(x, y + 5, glyph, 137, "#cc703b", 907, outline=INK)
        c.text(x, y, glyph, 137, PALE, 907)
    c.star(141, 119, 8, GOLD, 0.77)
    c.star(285, 73, 6, GOLD, 0.77)
    c.line([(9, 211), (50, 211)], GOLD, 1.2)
    c.line([(390, 211), (431, 211)], GOLD, 1.2)
    c.star(59, 211, 4.5, GOLD)
    c.star(381, 211, 4.5, GOLD)
    c.text(220, 210, "B E L L S   O F   T H E   V A L E", 19, GOLD, 680)
    c.save("title", 2)


def icons():
    c = Canvas(64, 64)
    c.star(32, 32, 31, ratio=0.79)
    c.save("star")
    c = Canvas(64, 64)
    c.poly([(4, 54), (11, 25), (25, 15), (45, 14), (61, 6), (52, 30), (33, 49)])
    c.line([(5, 54), (11, 46), (22, 35), (37, 24), (54, 14)], "#d0b17c", 2.7)
    c.save("leaf")
    c = Canvas(96, 96)
    c.line([(15, 87), (45, 51), (71, 17)], WHITE, 5.5)
    c.poly([(20, 70), (21, 50), (34, 33), (35, 46), (40, 24), (58, 12), (77, 8), (75, 19), (50, 39)])
    c.poly([(31, 70), (54, 67), (70, 54), (60, 51), (76, 44), (85, 22), (82, 7), (63, 33)])
    c.save("plume")
    c = Canvas(64, 64)
    c.poly([(12, 23), (21, 23), (36, 11), (36, 53), (21, 41), (12, 41)])
    c.arc(32, 32, 15, -53, 53, stroke=4.5)
    c.arc(32, 32, 23, -51, 51, stroke=4.5)
    c.save("audio")
    c = Canvas(64, 64)
    c.poly([(12, 23), (21, 23), (36, 11), (36, 53), (21, 41), (12, 41)])
    c.line([(42, 25), (56, 39)], width=4.5)
    c.line([(42, 39), (56, 25)], width=4.5)
    c.save("muted")
    c = Canvas(64, 64)
    for x in (21, 42):
        c.line([(x, 14), (x, 50)], width=9)
    c.save("pause")
    c = Canvas(64, 64)
    c.poly([(32, 2), (53, 57), (32, 47), (11, 57)], INK)
    c.poly([(32, 8), (49, 53), (32, 44), (15, 53)])
    c.save("arrow")
    c = Canvas(64, 64)
    c.poly([(11, 9), (53, 32), (11, 55)])
    c.save("play")
    c = Canvas(64, 64)
    c.poly([(6, 48), (13, 39), (16, 23), (23, 15), (41, 15), (48, 23), (51, 39), (58, 48)])
    c.circle(32, 13, 8, stroke=4)
    c.circle(32, 53, 5)
    c.save("bell")
    c = Canvas(64, 64)
    c.line([(5, 17), (32, 21), (59, 17)], width=6)
    c.line([(8, 29), (56, 29)], width=4.5)
    for x in (16, 48):
        c.line([(x, 18), (x, 54)], width=5.5)
    c.save("gate")
    c = Canvas(64, 64)
    c.line([(8, 21), (39, 21), (45, 12), (41, 7), (34, 8)], width=4)
    c.line([(3, 33), (53, 33), (59, 28), (56, 22), (51, 22)], width=4)
    c.line([(13, 45), (41, 45), (47, 51), (44, 57), (38, 57)], width=4)
    c.save("wind")
    c = Canvas(64, 64)
    c.line([(9, 32), (23, 47), (55, 15)], width=6)
    c.save("done")


def decorative():
    c = Canvas(330, 70)
    outer = [
        (0, 35),
        (13, 11),
        (23, 11),
        (30, 3),
        (300, 3),
        (307, 11),
        (317, 11),
        (330, 35),
        (317, 59),
        (307, 59),
        (300, 67),
        (30, 67),
        (23, 59),
        (13, 59),
    ]
    c.poly(outer, "#f8b953")
    inner = [(165 + (x - 165) * 0.968, 35 + (y - 35) * 0.826) for x, y in outer]
    c.line(inner + [inner[0]], "#ffe6a7", 1.4)
    c.star(17, 35, 5, PALE)
    c.star(313, 35, 5, PALE)
    c.save("action", 2)
    c = Canvas(320, 42)
    c.line([(9, 22), (139, 22)], WHITE, 1.6)
    c.line([(181, 22), (311, 22)], WHITE, 1.6)
    for x in (7, 138, 182, 313):
        c.star(x, 22, 4)
    c.star(160, 22, 13)
    c.save("rule", 2)
    c = Canvas(256, 256)
    c.circle(128, 128, 125, "#122c40d6")
    c.circle(128, 128, 123, "#f2d39e", 2.87)
    c.circle(128, 128, 115, "#f2d39e66", 1.3)
    for i in range(48):
        x, y = sin(tau * i / 48), cos(tau * i / 48)
        a = 106 if i % 6 == 0 else 111
        c.line([(128 + x * a, 128 + y * a), (128 + x * 117, 128 + y * 117)], "#f2d39eb6", 2)
    c.save("compass")
    # Soft directional vignette behind the interactive, screen-space title UI.
    shade = Image.new("RGBA", (400, 64))
    for x in range(400):
        t = min(1, max(0, (x / 399 - 0.15) / 0.84))
        opacity = 0.89 * (1 - 3 * t * t + 2 * t * t * t)
        for y in range(64):
            shade.putpixel((x, y), (11, 35, 54, round(255 * opacity)))
    shade.save(OUT / "shade.png")


def make():
    OUT.mkdir(exist_ok=True, parents=True)
    mark()
    icons()
    decorative()
    print("UI ornaments generated")


if __name__ == "__main__":
    make()
