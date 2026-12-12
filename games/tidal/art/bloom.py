"""Lotus hinges, enamel planters and the floating tide jewel. All geometry is original."""
from math import asin, atan2, cos, degrees, sin, tau

from tools.ifscape_art import Mesh, Rig
from tools.ifscape_art.mesh import UP, ZERO, add, mul


def radial(angle, distance, height):
    return distance * cos(angle), height, distance * sin(angle)


def hinge(angle, tilt):
    """Rotation about the tangent of a horizontal petal, expressed as XYZ Euler degrees."""
    x, z = -sin(angle) * sin(tilt / 2), cos(angle) * sin(tilt / 2)
    w = cos(tilt / 2)
    return (degrees(atan2(2*w*x, 1-2*x*x)), degrees(asin(-2*x*z)), degrees(atan2(2*w*z, 1-2*z*z)))


def lotus():
    m, rig = Mesh("Tidal lotus"), Rig()
    core = rig.bone("root", ZERO)
    for inner, count in enumerate((9, 7)):
        # Every petal is a shallow, faceted cup. The two rings unfold at different speeds.
        for i in range(count):
            a = tau * (i / count + inner * .048)
            pivot = radial(a, .14 - .055 * inner, .1 * inner)
            tangent = radial(a + tau / 4, 1, 0)
            m.joint = rig.bone(f"leaf_{inner}_{i}", pivot, core)
            tilt = (78 - inner*3 + i % 3) * tau / 360
            rig.channel("unfold", m.joint, "rotation", [0, .32, .75, 1],
                        [hinge(a, t) for t in (tilt, 1.06 if inner else .72, .43 if inner else .04, .29 if inner else 0)])
            length = .67 if inner else .91
            profile = [(0, .02, .04), (.21, -.03, .15), (.53, -.04, .234),
                       (.76, .012, .219), (.91, .11, .13), (1, .268, .006)]
            rows = []
            for u, h, width in profile:
                p = add(pivot, radial(a, length * u, h * length))
                edge = width * (.78 if inner else 1)
                ridge = add(p, (0, .05 - .05*u, 0))
                rows.append([add(p, mul(tangent, -edge)), ridge, add(p, mul(tangent, edge))])
            tones = ("aa546c", "e6808c", "ffb6b0", "ffdfce", "fff8e8", "ffffff")
            if inner:
                tones = ("ef715a", "ff976e", "ffd18a", "fff5c1", "fffdea", "ffffff")
            for k, (lo, hi) in enumerate(zip(rows, rows[1:])):
                for q in range(2):
                    m.quad(lo[q], lo[q+1], hi[q+1], hi[q], tones[k],
                           colors=(tones[k], tones[k], tones[k+1], tones[k+1]))
    m.joint = core
    m.mat = "pollen"
    m.oval((0, .15, 0), (.255, .135, .255), "ffd579", 12, 4)
    for i in range(11):
        a = tau * i / 11
        m.post(radial(a, .198, .10), radial(a, .263, .231 + (i % 2)*.045), .021, "ffa844", .039, 4)
    m.oval((0, .28, 0), (.104, .08, .104), "fff7ac", 8, 4)
    return m, rig


def leaf(m, origin, a, length, width, rise, color, rim):
    side = radial(a + tau / 4, width, 0)
    mid = add(origin, radial(a, length * .54, rise * .67))
    tip = add(origin, radial(a, length, rise))
    rib = add(mid, (0, width * .48, 0))
    left, right = add(mid, mul(side, -1)), add(mid, side)
    m.face((origin, rib, left), color)
    m.face((origin, right, rib), rim)
    m.face((left, rib, tip), color)
    m.face((rib, right, tip), rim)


def planter():
    m = Mesh("Brass edged tide pool")
    m.lathe(ZERO, [(-.16, 1.22), (.01, 1.28, "346972"), (.07, 1.28, "77443c"), (.105, 1.25, "e7af5d"),
                   (.138, 1.135, "efd4a1"), (.24, 1.14, "cc895b"), (.35, 1.235, "fff0c3"),
                   (.40, 1.235, "ffcf72"), (.431, 1.07, "fff1ce"), (.368, 1.042, "ddaf7d")],
            "2a7986", 32)
    for i in range(16):
        a = tau * (i + .5) / 16
        m.oval(radial(a, 1.155, .44), (.044, .031, .044), "efa74d", 4, 2)
    m.lathe((0, .36, 0), [(0, 1.032), (.022, 1.036, "277d87"), (.03, .88, "66dbcf")], "33babb", 28)
    # The broad pads and fluted bronze rim remain visible when the blossom closes.
    for i in range(7):
        a = tau * i / 7 + .15
        radius = .295 - (i % 2) * .046
        pad = radial(a, .668, .405 + (i % 3) * .018)
        outline = m.ring(pad, radius, 11, a + .285)
        for j in range(10):
            m.face((pad, outline[j+1], outline[j]), "83c756" if j in (1, 7) else ("49af67", "61bb5c")[i % 2])
        leaf(m, radial(a, .155, .406), a, .622, .163, .223, "218663", "92d65a")
    return m


def well():
    m = Mesh("Tide compass")
    m.lathe(ZERO, [(-.1, 1.39), (.11, 1.41, "286b6c"), (.14, 1.39, "f5b858"),
                   (.21, 1.26, "fff1c9"), (.28, 1.24, "dfa468"), (.32, 1.15, "ffe7b3"),
                   (.26, 1.07, "9e714a")], "1996aa", 32)
    m.hoop((0, .283, 0), UP, .89, .023, "5fdfd3", 26, 3)
    m.lathe(ZERO, [(.27, .72), (.34, .7), (.46, .51, "ffedcc"),
                   (.53, .51, "ffab43"), (.6, .64, "fff2b9"), (.72, .48, "d68739"),
                   (.76, .36, "ffd564")], "167977", 10, phase=-tau/4)
    for i in range(5):
        a = tau * i / 5 - tau / 4
        m.oval(radial(a, 1.219, .353), (.16, .1, .16), "c58a45", 8, 3)
        leaf(m, radial(a, .323, .68), a, .467, .166, .26, "ffaa43", "ffed9a")
    return m


def jewel():
    m = Mesh("Salt crystal")
    equator = m.ring(ZERO, .36, 6)
    top = m.ring((0, .365, 0), .22, 6)
    m.join([(0, -.33, 0)] * 6, equator, "22889d", shades=("2b88b3", "27bfc2", "2bbaba"))
    m.join(equator, top, "79fdec", shades=("58e9ec", "37bfd6", "98ffed"))
    m.join(top, [(0, .548, 0)] * 6, "ccfffe")
    m.mat = "brass"
    m.hoop((0, -.02, 0), (0, .89, .456), .48, .022, "ffcd68", 26, 4)
    m.oval((.48, -.02, 0), (.069, .069, .069), "ffefad", 6, 3)
    return m
