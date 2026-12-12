"""Three independent flying islands, with a common letterbox and airmail pennant."""
from random import Random
from math import sin, pi

from inks import Canvas, cubic, turn, INK, TEAL, DEEP, WAX, CORAL, GOLD, PAPER

LEAF = "#368470"
MINT = "#7eb359"
SUN = "#dfda6b"
STONE = "#6a6460"
SHADE = "#494760"
BARK = "#84493c"


def island(c, seed):
    rng = Random(seed)
    rim = [(20, 111), (188, 111), (175, 132), (153, 139), (143, 158),
           (124, 154), (109, 178), (94, 167), (80, 159), (76, 146), (55, 144),
           (42, 133), (32, 132)]
    c.poly(rim, STONE, INK, 2.6)
    for vertices, color in [
        ([(33, 119), (82, 126), (56, 142), (50, 130)], "#b5815b"),
        ([(55, 141), (80, 127), (72, 144)], "#70534c"),
        ([(78, 146), (91, 119), (106, 175), (82, 157)], "#977054"),
        ([(87, 136), (100, 128), (99, 151), (94, 143)], "#c29062"),
        ([(97, 155), (113, 134), (109, 175)], "#5c4951"),
        ([(113, 132), (177, 117), (161, 135), (152, 138), (142, 156), (124, 152), (110, 175)], SHADE),
        ([(124, 151), (139, 124), (143, 155)], "#77665e"),
        ([(151, 129), (160, 118), (175, 121), (168, 132)], "#786753"),
    ]:
        c.poly(vertices, color)
    for x, y, r in [(49, 152, 3), (61, 157, 5), (166, 146, 6), (142, 171, 3.5)]:
        c.poly([(x-r, y), (x, y-r), (x+r, y-1), (x+.1, y+r*1.2)], STONE, INK, 1.4)
    c.oval(105, 112, 90, 17.5, DEEP, INK, 2.3)
    for x in (29, 37, 68, 118, 123, 159, 174):
        n = rng.randrange(8, 26)
        u, v = x, 120
        for i in range(1, n, 3):
            c.oval(u, v, 2.5, 3, DEEP)
            c.oval(u, v-1, 1.65, 1.3, LEAF)
            u += rng.randrange(-1, 2)
            v += 2.5
    for x in range(25, 188, 14):
        y = 116 + 9*sin(pi*(x-20)/168)
        c.oval(x, y, rng.randrange(6, 12), rng.randrange(4, 9), LEAF, DEEP)
    c.oval(105, 110, 89, 14.8, MINT, DEEP)
    c.arc(105, 110, 87, 14.2, 5, 180, SUN, 3)
    c.oval(106, 109, 60, 8.5, "#b1c359")
    c.oval(109, 110, 48, 5.2, "#699a56")


def pine(c, x, floor, height, light=False):
    c.line([(x, floor), (x, floor-height*.55)], BARK, 4)
    for i in range(3):
        y, r = floor-height*(.95-i*.205), height*(.155+i*.045)
        c.poly([(x, y), (x+r, y+height*.46), (x-r, y+height*.46)], LEAF if light else DEEP, INK, 1.5)
        c.poly([(x, y+1), (x-1, y+height*.41), (x-r+1, y+height*.44)], MINT if light else LEAF)


def cottage(c, x, floor, scale=1):
    w, h = 35*scale, 25*scale
    c.box(x-w/2, floor-h, w, h, PAPER, 1, INK, 1.8)
    c.box(x+4*scale, floor-h, w*.35, h-1, "#e0a75c")
    c.box(x-10*scale, floor-12*scale, 8*scale, 12*scale, BARK, 1, INK, 1)
    c.box(x+2*scale, floor-15*scale, 9*scale, 9*scale, TEAL, 1, INK, 1)
    c.line([(x+7*scale, floor-15*scale), (x+7*scale, floor-6*scale)], PAPER, 1)
    c.box(x+7*scale, floor-38*scale, 6*scale, 15*scale, CORAL, 1, INK)
    c.poly([(x-w*.67, floor-h*.85), (x-w*.37, floor-h*1.42), (x+w*.38, floor-h*1.42),
            (x+w*.65, floor-h*.85)], CORAL, INK, 2)
    c.line([(x-w*.6, floor-h*.95), (x+w*.56, floor-h*.95)], WAX, 3)
    c.line([(x-w*.36, floor-h*1.35), (x+w*.35, floor-h*1.35)], GOLD, 1.6)


def details(c):
    # A red letterbox is the common destination marker on each island.
    c.line([(48, 116), (48, 94)], BARK, 4.5)
    c.box(36, 93, 23, 15, CORAL, 3, INK, 2)
    c.box(39, 96, 13, 9, PAPER, 1)
    c.line([(39, 96), (45.5, 101), (52, 96)], BARK, 1)
    c.line([(56, 101), (56, 87), (65, 87)], INK, 2)
    c.box(56, 84, 10, 6, GOLD, 1, INK, 1.2)
    for x, y in ((20, 109), (27, 107), (77, 116), (144, 114), (177, 106), (186, 109)):
        c.oval(x, y, 7, 6, LEAF, DEEP)
        c.oval(x-2, y-3, 4, 3, MINT)
        c.oval(x, y-3, 1.8, 1.9, PAPER)
        c.oval(x+3, y, 1.7, 1.7, GOLD)


def pennant(c, x, y, pole):
    c.line([(x, y), (x, y+pole)], INK, 2)
    c.poly([(x, y+1), (x+20, y+3), (x+14, y+8), (x+18, y+13), (x, y+10)], CORAL, INK, 1.4)
    c.line([(x+3, y+2), (x+3, y+10)], PAPER, 2)
    c.oval(x, y, 2.3, 2.3, GOLD, INK, 1)


def lighthouse():
    c = Canvas(208, 192)
    island(c, 246)
    for x, h in ((30, 35), (49, 54), (66, 38), (138, 52), (163, 46), (178, 30)):
        pine(c, x, 107, h, x in (49, 138))
    cottage(c, 146, 110, 1.03)
    pennant(c, 103, 6, 28)
    c.poly([(88, 53), (119, 53), (130, 111), (77, 111)], PAPER, INK, 2.6)
    c.poly([(110, 55), (118, 55), (128, 109), (116, 109)], "#e6b97c")
    for y, radius in [(63, 16), (88, 21)]:
        c.poly([(103-radius, y), (103+radius, y), (106+radius, y+12), (101-radius, y+12)], CORAL)
        c.poly([(112, y), (103+radius, y), (105+radius, y+12), (115, y+12)], WAX)
    c.box(93, 92, 19, 23, TEAL, 7, INK, 2)
    c.line([(96, 108), (111, 108)], INK, 1)
    c.oval(103, 74, 5.5, 5.5, TEAL, INK, 1.6)
    c.oval(101.5, 72.5, 2.2, 2.2, PAPER)
    c.box(87, 31, 33, 23, GOLD, 2, INK, 2.5)
    c.oval(103, 44, 10, 8, "#fff289")
    c.star(103, 42, 9, "#ffffff")
    for x in (92, 114):
        c.line([(x, 34), (x, 54)], BARK, 2)
    c.poly([(80, 34), (91, 25), (103, 21), (115, 25), (127, 34)], TEAL, INK, 2.3)
    c.line([(86, 32), (94, 26), (102, 24)], "#7ac3b4", 2.5)
    c.box(80, 51, 47, 7, TEAL, 2, INK, 2)
    c.box(74, 109, 59, 6, STONE, 2, INK)
    c.star(133, 39, 6.5, "#fff8bc")
    c.star(76, 45, 5, "#fff8bc")
    details(c)
    c.save("cape")


def orchard():
    c = Canvas(208, 192)
    island(c, 87)
    rng = Random(626)
    # A flowering tree with needle-thin branches and rounded clusters of petals.
    c.line(cubic((83, 110), (86, 71), (53, 66), (69, 36)), INK, 14)
    c.line(cubic((83, 110), (86, 71), (53, 66), (69, 36)), BARK, 9)
    c.line([(79, 85), (45, 70), (38, 54)], BARK, 7)
    c.line([(76, 72), (98, 54), (106, 42)], INK, 5)
    for x, y, r in [(34, 61, 18), (53, 50, 26), (76, 36, 25), (96, 47, 21),
                    (65, 57, 18), (23, 50, 12), (43, 31, 12), (122, 46, 12)]:
        c.oval(x, y, r, r*.85, "#cd5064", "#934858", 1.6)
        c.oval(x-2, y-r*.22, r*.93, r*.72, "#f17980")
        for k in range(6):
            xx, yy = x+r*rng.uniform(-.74, .55), y+r*rng.uniform(-.8, .24)
            c.oval(xx, yy, r*.28, r*.25, rng.choice(("#ffabc0", "#ffb390", "#f58a8d")))
            c.oval(xx-1, yy-1, 1.6, 1.6, "#ffecb8")
    pine(c, 182, 105, 28)
    c.box(104, 67, 59, 44, PAPER, 3, INK, 2.5)
    for x in (108, 125, 140, 157):
        c.box(x, 72, 4, 36, BARK)
    c.box(124, 85, 20, 27, CORAL, 2, INK, 1.7)
    c.line([(134, 86), (134, 109)], INK, 1.5)
    c.box(105, 80, 56, 5, GOLD, 0, INK)
    c.box(114, 45, 41, 22, PAPER, 3, INK, 2)
    c.box(124, 46, 21, 18, "#ed9d47", 2, INK)
    pennant(c, 134, 10, 28)
    for y, w in ((50, 32), (74, 47)):
        roof = cubic((134-w, y-6), (134-w*.7, y+1), (124, y-15), (134, y-22))
        roof += cubic((134, y-22), (144, y-15), (134+w*.7, y+1), (134+w, y-6))
        c.poly(roof + [(134+w-10, y+3), (134-w+10, y+3)], TEAL, INK, 2)
        c.line([(134-w+4, y-3), (134-w+10, y+.5), (134+w-10, y+.5), (134+w-4, y-3)], "#8ec8ad", 2)
    for x in (96, 172):
        c.line([(x, 73), (x, 98)], BARK, 1.5)
        c.oval(x, 86, 5, 8, CORAL, INK)
        c.oval(x-1, 84, 1.6, 4, GOLD)
    details(c)
    c.save("orchard")


def mill():
    c = Canvas(208, 192)
    island(c, 505)
    for x, h in ((35, 52), (54, 43), (69, 28), (154, 38), (173, 54)):
        pine(c, x, 105, h, x in (54, 173))
    cottage(c, 66, 109, .8)
    cottage(c, 148, 110, .85)
    c.poly([(81, 54), (126, 54), (138, 112), (70, 112)], "#e6ae63", INK, 2.5)
    c.poly([(83, 55), (113, 55), (119, 111), (72, 111)], PAPER)
    for y in (77, 99):
        c.line([(81, y), (128, y)], BARK, 3)
    c.box(93, 88, 22, 25, TEAL, 8, INK, 2)
    c.box(69, 108, 70, 7, STONE, 2, INK, 2)
    c.poly([(72, 55), (104, 24), (135, 55), (128, 61), (78, 61)], CORAL, INK, 2)
    c.line([(74, 55), (133, 55)], WAX, 4)
    for x in (35, 127, 148, 160):
        for offset in (-5, 0, 5):
            c.line([(x, 112), (x+offset, 96)], BARK, 1.5)
            c.oval(x+offset, 95, 2.2, 5.6, GOLD, BARK, 1)
    details(c)
    c.save("mill")
    rotor = Canvas(120, 120)
    for angle in (0, 90, 180, 270):
        def local(points):
            return turn(points, (60, 60), angle)
        rotor.poly(local([(-3, -55), (13, -53), (11, -15), (-3, -11)]), PAPER, INK, 2)
        rotor.poly(local([(-3, -54), (12, -52), (12, -43), (-3, -45)]), CORAL)
        for j in range(3):
            y = -24-9*j
            rotor.line(local([(-1, y), (11, y+1)]), "#c49654", 1.5)
        rotor.line(local([(-2, 0), (-2, -55)]), INK, 3.3)
        rotor.line(local([(-2, -8), (-2, -54)]), "#ae643d", 1.8)
    rotor.oval(60, 60, 10, 10, CORAL, INK, 2.5)
    rotor.oval(60, 60, 5, 5, GOLD, BARK)
    rotor.save("sails")
