"""Flying post, wind gates and stationery."""
import math

from inks import Canvas, Image, save, turn, cubic, INK, TEAL, DEEP, GOLD, CORAL, WAX, PAPER


def envelope(c, x, y, w):
    h = w*.68
    c.box(x-w*.5, y-h*.5, w, h, "#ffeab7", 2, INK, max(1.3, w*.06))
    c.line([(x-w*.44, y+h*.43), (x, y-1), (x+w*.44, y+h*.43)], "#c58552", 1.2)
    c.poly([(x-w*.48, y-h*.45), (x, y+h*.1), (x+w*.48, y-h*.45)], PAPER, INK, max(1, w*.047))
    c.oval(x, y+h*.1, w*.086, w*.086, CORAL, WAX, 1)


def pilot(frame):
    c = Canvas(168, 104)
    # Silk pennants, twin rudders, the hanger and a rotating brass propeller.
    shift = 4*math.sin(frame*math.pi/2)
    for i, color in enumerate((CORAL, GOLD)):
        y = 42+i*10
        c.line(cubic((6+i*4, y+shift), (20, y-10-shift), (24, y+5), (43, y-2)), INK, 5)
        c.line(cubic((6+i*4, y+shift), (20, y-10-shift), (24, y+5), (43, y-2)), color, 2.6)
    for sign in (-1, 1):
        c.poly([(31, 40), (21, 40+sign*27), (35, 40+sign*24),
                (65, 40+sign*6), (54, 40)], CORAL, INK, 2.4)
        c.line([(28, 40+sign*23), (43, 40+sign*12)], PAPER, 4)
    for a, b in ((59, 74), (89, 82), (122, 101), (140, 115)):
        c.line([(a, 55), (b, 81)], INK, 3.5)
        c.line([(a, 55), (b, 81)], GOLD, 1.35)
    c.line([(42, 81), (86, 81)], INK, 4)
    blade = ((1, 15), (4, 10), (7, 2), (4, 10))[frame]
    for sign in (-1, 1):
        x, y = blade
        x *= 1 if frame < 2 else -1
        c.poly([(46, 81), (46+sign*x-4, 81+sign*y), (46+sign*x, 81+sign*y*1.13),
                (46+sign*x+4, 81+sign*y*.96), (50, 81)], GOLD, INK, 1.7)
    c.oval(46, 81, 5, 4.3, WAX, INK, 1.7)
    c.box(54, 72, 20, 17, TEAL, 4, INK, 2)
    for x in (59, 64):
        c.line([(x, 75), (x, 83)], PAPER, 1.5)
    c.box(83, 64, 26, 15, "#ade1dd", 5, INK, 2)
    c.oval(118, 74, 12, 11, "#53bbca", INK, 2.2)
    c.arc(118, 74, 9, 8, 205, 282, PAPER, 2.2)
    c.poly([(65, 76), (93, 76), (136, 74), (130, 85), (122, 92), (79, 92), (70, 88)], INK, INK, 2.5)
    c.poly([(71, 77), (135, 76), (128, 84), (84, 88), (75, 85)], TEAL)
    c.line([(65, 75), (103, 76), (135, 74)], GOLD, 3.4)
    c.line([(83, 90), (120, 90)], CORAL, 2.6)
    for x in (87, 102, 117):
        c.oval(x, 82, 4.7, 4.7, GOLD, INK, 1.5)
        c.oval(x, 82, 2.6, 2.6, PAPER)
    # Main envelope, with a tapered stern, a rounded bow and curved gores.
    top = cubic((30, 40), (47, 7), (100, -2), (136, 15))
    nose = cubic((136, 15), (170, 31), (160, 56), (128, 64))
    belly = cubic((128, 64), (90, 74), (46, 63), (30, 40))
    c.poly(top+nose+belly, "#c44536", INK, 3)
    c.poly(cubic((33, 40), (58, 5), (104, 1), (137, 17)) +
           cubic((137, 17), (162, 30), (161, 51), (123, 55)) +
           cubic((123, 55), (83, 64), (46, 53), (33, 40)), "#f0613e")
    c.line(cubic((49, 26), (72, 9), (105, 7), (128, 17)), "#ff9857", 6)
    c.line(cubic((66, 18), (77, 13), (94, 12), (110, 14)), "#ffcf86", 2)
    c.poly(cubic((41, 38), (72, 30), (122, 32), (155, 37)) +
           cubic((155, 44), (121, 54), (64, 54), (41, 43)), PAPER)
    for x, w in ((59, 13), (123, -14)):
        c.line(cubic((x, 20 if w>0 else 12), (x-w, 36), (x-w, 49), (x+1, 59 if w>0 else 65)), INK, 2.2)
        c.line(cubic((x+2, 19 if w>0 else 12), (x-w+2, 36), (x-w+2, 48), (x+3, 61 if w>0 else 64)), GOLD, 2.3)
    for sign in (-1, 1):
        for y, delta in ((33, 29), (39, 25), (45, 20)):
            c.line([(93+sign*12, y+1), (93+sign*delta, y-1)], INK, 3)
    envelope(c, 93, 40, 32)
    c.oval(155, 40, 6, 7, GOLD, INK, 2)
    c.oval(156, 38, 2.5, 3, PAPER)
    return c.finish()


def gates():
    ship = Image.new("RGBA", (168*4, 104))
    for frame in range(4):
        ship.paste(pilot(frame), (frame*168, 0))
    save(ship, "pilot")
    c = Canvas(116, 116)
    for radius in (56, 52, 48):
        c.oval(58, 58, radius, radius, (255, 249, 186, (57-radius)*13))
    c.oval(58, 58, 44, 44, (16, 161, 166, 30), INK, 9)
    c.oval(58, 58, 42, 42, None, TEAL, 5)
    c.oval(58, 58, 43, 43, None, "#a4fff1", 2)
    c.oval(58, 58, 35, 35, None, "#fffbd7", 2)
    for angle in (45, 135, 225, 315):
        for radius, width, color in ((50, 9, INK), (48, 6, GOLD), (46, 2, PAPER)):
            c.arc(58, 58, radius, radius, angle-19, angle+19, color, width)
    for x, y in ((14, 58), (102, 58), (58, 14), (58, 102)):
        c.star(x, y, 9.2, GOLD, .44, edge=INK)
        c.star(x, y, 5.6, PAPER, .39)
    for center in (50, 66):
        pts = [(center-7, 43), (center+7, 58), (center-7, 73)]
        for width, color in ((11, INK), (7, "#47b4ac"), (3, "#fffceb")):
            c.line(pts, color, width)
    c.save("wind")
    spark = Canvas(32, 32)
    spark.star(16, 16, 15, "#fff9c0", .28, edge="#eba848")
    spark.star(16, 16, 8, "#ffffff", .32)
    spark.save("spark")


def ticket(w, h, finished=False):
    c = Canvas(w, h, scale=3)
    c.box(6, 11, w-12, h-13, (27, 67, 82, 65), 17)
    c.box(4, 4, w-8, h-10, "#fff3cf", 15, INK, 2.5)
    c.box(9, 9, w-18, h-20, None, 11, "#cba574", 1)
    for x in (17, w-27):
        for i in range((h-30)//14):
            y = 16+i*14
            c.poly([(x, y+5), (x+10, y), (x+10, y+8), (x, y+13)], TEAL if i%2 else CORAL)
    if not finished:
        c.oval(71, 39, 26, 26, "#b5dbc3", INK, 2)
        for i in range(3):
            c.line([(37+i*3, 32+i*6), (56, 32+i*6)], INK, 2)
            c.line([(86, 32+i*6), (105-i*3, 32+i*6)], INK, 2)
        envelope(c, 71, 39, 32)
        for x in (255, 428):
            for y in range(18, h-17, 8):
                c.line([(x, y), (x, y+4)], "#bc9c71", 1.6)
    else:
        for side in (1, -1):
            for i in range(3):
                x = w*.5+side*137
                c.line([(x, 40+i*7), (x+side*(52-12*i), 40+i*7)], TEAL, 3)
    return c


def stationery():
    ticket(626, 80).save("ticket")
    ticket(540, 260, True).save("receipt")
    letter = Canvas(40, 40)
    envelope(letter, 20, 20, 35)
    letter.save("letter")
    for gold in (False, True):
        medal = Canvas(64, 64)
        medal.star(32, 32, 31, "#db753c" if gold else DEEP, .86, 16, INK)
        medal.oval(32, 32, 25, 25, GOLD if gold else "#6ab495", PAPER, 2.3)
        medal.oval(32, 32, 21, 21, None, "#b67336" if gold else DEEP, 1.4)
        if gold:
            medal.star(32, 32, 18, PAPER, .49, 5, "#ae5c38")
        else:
            medal.line([(19, 32), (29, 41), (46, 24)], PAPER, 6)
        medal.save("gold" if gold else "stamp")
