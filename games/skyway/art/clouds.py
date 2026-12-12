"""A dawn sky in overlapping cut-paper planes, with a two-way mail route."""
from math import sin, pi, hypot
from random import Random

from inks import Canvas, cubic, blend


def paint_sky():
    page = Canvas(1280, 720, scale=2, sky=True)
    rng = Random(1709)
    bands = [(0, "#408ca9"), (155, "#86cfd2"), (320, "#c7e8d1"),
             (460, "#ffe6b9"), (720, "#96c6d7")]
    for (a, top), (b, bottom) in zip(bands, bands[1:]):
        for y in range(page.s*a, page.s*b):
            page.draw.line((0, y, page.w*page.s, y), blend(top, bottom, (y/page.s-a)/(b-a)))

    sx, sy = 242, 164
    for radius in range(380, 73, -5):
        page.oval(sx, sy, radius, radius, (255, 236, 168, 3))
    for radius, alpha in [(104, 30), (86, 64), (76, 85), (70, 145)]:
        page.oval(sx, sy, radius, radius, (255, 245, 184, alpha))
    page.oval(sx, sy, 66, 66, "#fff8ce")
    for a, b in ((95, 185), (191, 275), (298, 354)):
        page.arc(sx, sy, 91, 91, a, b, (255, 252, 200, 160), 1.2)
    for i in range(23):
        y = rng.randrange(62, 384)
        x = rng.randrange(20, 1220)
        width = rng.randrange(46, 188)
        page.line(cubic((x, y), (x+width*.4, y), (x+width*.7, y-6), (x+width, y-4)),
                  (255, 255, 220, 78), rng.choice((.8, 1.2, 2.2)))

    def cloud(x, floor, width, height, base, light, shade):
        # Interleave illuminated lobes so there are no repeated cloud tiles.
        lobes = []
        for i in range(9):
            t = (i-4)/4
            rx = width*rng.uniform(.078, .16)
            ry = height*(1-.82*abs(t))*rng.uniform(.7, 1.12)
            lobes.append((x+t*width*.42, floor-.45*ry, rx, ry*.64))
        for px, py, rx, ry in lobes:
            page.oval(px, py-1.6, rx+1, ry+2, light)
        for px, py, rx, ry in lobes:
            page.oval(px, py+2.2, rx, ry, base)
        page.oval(x, floor+2, .52*width, .11*height, base)
        for px, py, rx, ry in lobes[1:-1]:
            page.oval(px+4, floor+.01*height, rx*.92, ry*.46, shade)
        page.oval(x+4, floor+height*.09, .46*width, height*.13, shade)
        page.oval(x-4, floor+height*.125, .42*width, height*.065, base)

    pale = ("#f9e8c9", "#fffae0", "#f3d8bb")
    for x, y, w, h in [(-20, 164, 308, 133), (142, 200, 308, 62), (362, 244, 165, 34),
                      (545, 205, 192, 46), (735, 126, 197, 22), (1307, 214, 320, 125),
                      (988, 318, 295, 60), (141, 440, 330, 64)]:
        cloud(x, y, w, h, *pale)
    for x, y, w in [(80, 212, 173), (146, 221, 235), (392, 179, 155), (475, 220, 141),
                    (20, 276, 310), (838, 248, 90), (1168, 238, 94)]:
        page.oval(x, y, w, 2, (255, 247, 207, 178))

    def crag(x, y, size, front, shadow):
        # A string of tiny hanging observatories, far behind the mail stops.
        def shape(points, color):
            page.poly([(x+u*size, y+v*size) for u, v in points], color)
        shape([(-65, 3), (-46, 15), (-38, 32), (-23, 35), (-19, 54), (-8, 48), (5, 83),
               (24, 39), (31, 46), (40, 20), (57, 13), (62, 2)], front)
        shape([(-12, 2), (5, 83), (24, 39), (31, 46), (40, 20), (57, 13), (62, 2)], shadow)
        for i in range(9):
            u, height = (i-4)*11, rng.uniform(9, 31)
            shape([(u-8, 1), (u-4, -height*.4), (u, -height), (u+8, 2)], front)
        for u, height in [(-23, 24), (3, 42), (14, 13)]:
            shape([(u-10, 2), (u-10, -height), (u, -height-10),
                   (u+10, -height), (u+10, 2)], shadow)
        shape([(-4, -51), (3, -63), (9, -51)], front)
        page.oval(x, y, size*64, size*4, front)

    crag(86, 271, .34, "#a9c7bb", "#95bab9")
    crag(415, 478, .48, "#b6cdc0", "#9fbebe")
    crag(1176, 364, .6, "#96baba", "#8ab0b5")
    crag(902, 357, .28, "#c0d0bb", "#acc7bd")
    for x in range(-40, 1420, 222):
        cloud(x, rng.randrange(405, 502), rng.randrange(259, 378), rng.randrange(62, 124), *pale)
    mid = ("#ffedcf", "#fffbdf", "#eed3bb")
    for x, y, w, h in [(-11, 520, 552, 104), (299, 560, 474, 90), (575, 565, 556, 88),
                      (850, 579, 464, 69), (1220, 510, 422, 110), (1404, 444, 393, 93)]:
        cloud(x, y, w, h, *mid)
    for j in range(16):
        x, y = rng.randrange(1280), rng.randrange(442, 579)
        page.oval(x, y, rng.randrange(18, 99), rng.choice((.6, 1.2, 2)), (255, 248, 218, 208))
    crag(213, 514, 1.06, "#7ca9ad", "#7097a6")
    crag(145, 532, .39, "#89b1af", "#78a1a8")
    crag(279, 546, .24, "#9dbfba", "#8fb3b5")

    # A few narrow shafts catch the brightest cloud faces at the horizon.
    for start, end, length, alpha in [(100, 158, 502, 32), (178, 216, 545, 48), (248, 324, 622, 28),
                                      (351, 365, 660, 28), (404, 536, 646, 19)]:
        page.poly([(start, 210), (end, 210), (length+end-start, 720), (length, 720)],
                  (255, 250, 200, alpha))
    foreground = ("#feeacf", "#fff3d5", "#dfc4ba")
    for x, y, w, h in [(-18, 614, 447, 193), (171, 671, 627, 121), (541, 677, 542, 97),
                       (883, 685, 509, 136), (1239, 648, 538, 156)]:
        cloud(x, y, w, h, *foreground)
    page.box(0, 629, 1280, 100, "#bad1d1")
    # These low cloud banks provide a cooler frame for the postcard.
    for y, colors in [(672, ("#d6d8cc", "#ffe7c6", "#b6cad0")),
                      (735, ("#93bfca", "#cfd5d1", "#72a6b7"))]:
        for x in (-50, 192, 429, 623, 875, 1122, 1320):
            height = 61 + 105*(abs(x-640)/700)**2 + rng.randrange(-12, 18)
            cloud(x, y, rng.randrange(338, 560), height, *colors)
    # Birds and sparkling airborne grains.
    for x, y, r in [(401, 135, 12), (439, 120, 9), (463, 147, 7),
                     (1170, 292, 10), (1194, 309, 6), (95, 462, 6), (120, 452, 9)]:
        page.line(cubic((x-r, y-r*.33), (x-r*.44, y-r*.7), (x-r*.2, y), (x, y))
                  + cubic((x, y), (x+r*.2, y-r*.5), (x+r*.5, y-r*.5), (x+r, y-r*.92)),
                  "#538993", 1.8)
    for i in range(72):
        x, y = rng.randrange(35, 1250), rng.randrange(35, 635)
        page.star(x, y, rng.choice((1.5, 2.5, 4, 5)), (255, 255, 222, rng.randrange(76, 196)))

    def trail(a, b, c, d):
        points = cubic(a, b, c, d, n=120)
        phase = 0
        for (x, y), (u, v) in zip(points, points[1:]):
            phase += hypot(u-x, v-y)
            if phase >= 16:
                phase %= 16
                if any(hypot(x-a, y-b) < 45 for a, b in [(344, 360), (752, 200), (752, 520)]):
                    continue
                page.oval(x+1, y+2, 3.2, 3.2, (33, 93, 104, 66))
                page.oval(x, y, 3, 3, "#fff9db", "#769892", 1)
    trail((165, 360), (270, 339), (455, 387), (560, 360))
    for side in (-1, 1):
        trail((560, 360), (650, 360), (658, 360+160*side), (752, 360+160*side))
        trail((752, 360+160*side), (842, 360+160*side), (921, 360+137*side), (1040, 360+160*side))
    page.save("dawn")
