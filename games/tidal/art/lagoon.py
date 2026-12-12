"""A sunlit archipelago built from concentric coastlines, masonry, fronds and canvas."""
from math import cos, sin, tau
from random import Random

from tools.ifscape_art import Mesh
from tools.ifscape_art.mesh import FRONT, UP, ZERO, add, mix, mul, tint, unit
from bloom import leaf, radial


# x, z, cliff radii, grass height, shoreline phase
GARDEN = (0, 0, 5.42, 4.025, .335, .3)
LIGHT = (-6.16, -3.02, 1.32, 1.065, .19, 1.0)
MILL = (6.14, -3.05, 1.48, 1.14, .20, 2.0)
PALMS = (-7.24, 3.72, 1.24, .85, -.06, .7)
CAYS = (GARDEN, LIGHT, MILL, PALMS, (9.7, 4.69, 1.3, 1.05, .04, .25),
        (-10.07, -8.12, 1.69, 1.09, .08, 4.0), (9.56, -8.28, 1.86, 1.31, .17, .1))
REEFS = [(-8.66, -.31, .52), (-8.12, -.49, .34), (-7.8, -.22, .18),
         (-3.4, -6.16, .62), (-3.92, -6.18, .35), (-4.2, -5.87, .26),
         (3.49, -6.81, .46), (3.84, -6.58, .24), (8.36, .03, .71),
         (7.89, .38, .28), (8.75, .4, .22), (-4.8, 4.92, .29), (-5, 5.13, .13)]


def on_ring(angle):
    return (3.60*cos(angle), 3*sin(angle))


def contour(cay, width, y):
    x, z, rx, rz, _, phase = cay
    n = 60 if cay is GARDEN else 26
    points = []
    for i in range(n):
        a = tau * i / n
        r = 1 + .036*sin(5*a + phase) + .021*cos(9*a - phase) - .023*sin(3*a + phase)
        points.append((x + (rx*r + width)*cos(a), y, z + (rz*r + width)*sin(a)))
    return points


def sea():
    m, rng = Mesh("Seagrass shelf"), Random(613)
    # Vertex colour describes the change in water depth, not a reflected sky dome.
    rows = []
    for z, color in ((-11, "143e6d"), (-8, "195881"), (-6, "247f9c"), (-3, "2ba3b7"), (0, "36b8c2"),
                     (2, "229db5"), (4, "1783a4"), (6, "145e8a"), (9, "0d416d")):
        row = []
        for i in range(-9, 10):
            point = (i*1.48 + rng.uniform(-.34, .34), -.56, z + rng.uniform(-.45, .45))
            row.append((point, tint(color, rng.uniform(.92, 1.10))))
        rows.append(row)
    for lo, hi in zip(rows, rows[1:]):
        for i in range(18):
            for triangle in ((lo[i], hi[i], lo[i+1]), (hi[i], hi[i+1], lo[i+1])):
                m.face([p for p, _ in triangle], "2089af", colors=[c for _, c in triangle])
    for i, shore in enumerate(CAYS):
        height = -.548 + i * .002
        widths = [1.18, .95, .84, .75, .61, .52, .37, .21, 0]
        bands = ["25a9b9", "41c0c4", "52caca", "6bd9cc", "8ce7d4", "e2ffe4", "74d3cd", "46b8b1"]
        for w, next_w, color in zip(widths, widths[1:], bands):
            ring, inner = contour(shore, w, height), contour(shore, next_w, height)
            for j, p in enumerate(ring):
                k = (j+1) % len(inner)
                m.face((p, inner[j], inner[k], ring[k]), tint(color, rng.uniform(.98, 1.02)))
    for i, (x, z, r) in enumerate(REEFS):
        y = -.533 + i*.0007
        m.lathe((x, y, z), [(0,r*1.52), (.002,r*1.4,"5ccac6"), (.004,r*1.29,"aae5c8"),
                            (.006,r*1.18,"51bbbe")], "186d84", 13, stretch=(1.21, .74))
    # Mooring shadow and broken wavelets under the sailboat.
    m.lathe((6.42,-.533,3.27), [(0,1.19), (.004,1.12,"7eddd7"),
                               (.008,1.05,"42bebe")], "166b7d", 17, phase=.3, stretch=(1.1, .58))
    for _ in range(356):
        x, z = rng.uniform(-10.1, 10.1), rng.uniform(-8, 6.5)
        if (x/6.1)**2+(z/4.58)**2 < 1:
            continue
        y = -.52 + rng.uniform(-.01, .01)
        w = rng.uniform(.04, .36)
        h = rng.uniform(.007, .035)
        sun = rng.choice(("a2e5d7", "5dcbd3", "75d5d5", "5cc2cc", "efffdb"))
        m.face(((x-w, y, z), (x-.02, y, z+h), (x+w, y, z-.01), (x+.01, y, z-h)), sun)
    return m


def shoreline(m, cay, rng):
    x, z, _, _, top, _ = cay
    # Flat top for the flower wells; the cliffs are visibly stepped at water level.
    profile = [(.44, -.68, "319c99"), (.45, -.44, "cc8653"), (.34, -.31, "ffcd86"),
               (.16, top-.29, "ffdf93"), (.035, top-.22, "e5a765"), (.013, top-.1, "bc7754"),
               (.08, top-.08, "52904d"), (0, top, "a7d954")]
    last = None
    for offset, y, color in profile:
        ring = contour(cay, offset, y)
        if last:
            m.join(last, ring, color, shades=[tint(color, rng.uniform(.90, 1.07)) for _ in last])
        last = ring
    mid = [mix((x, top, z), p, .81) for p in last]
    for i in range(len(mid)):
        j = (i+1) % len(mid)
        m.face(((x, top, z), mid[j], mid[i]), "5fa255", colors=["3c8f61", "87bd55", "87bd55"])
        m.quad(last[i], mid[i], mid[j], last[j], "95cf6a", colors=["b7df64", "87bd55", "87bd55", "a7d95b"])


def rock(m, p, radius, rng, moss=False):
    phase = rng.random() * tau
    stretch = (rng.uniform(.8, 1.1), rng.uniform(.65, .98))
    m.lathe(p, [(-radius*.4, radius*.88), (radius*.27, radius, "536b75"),
                (radius*.6, radius*.81, "819598"), (radius*.72, radius*.58, "98adb0")],
            "91bb52" if moss else "bec5b8", 6, stretch=stretch, phase=phase)


def shrub(m, p, size, rng):
    # The brightest leaves and flower buds are placed at the widest points in the silhouettes.
    for i in range(7):
        a = tau*(i + rng.random()*.55) / 7
        h = size*rng.uniform(.48, 1.16)
        green = rng.choice([("167962", "53ae57"), ("499d49", "a0cb44"), ("13765b", "459b64")])
        leaf(m, p, a, size*rng.uniform(.49, 1.03), size*.239, h, *green)
    for j in range(3):
        q = add(p, radial(j*tau/3, size*.21, size*(.68+j*.13)))
        m.oval(q, (size*.18, size*.20, size*.18), rng.choice(("ffd143", "ffa63a", "ff7152", "fff4bc")), 5, 2)


def palm(m, base, height, lean):
    direction = unit(lean)
    last = base
    for i in range(6):
        t = (i+1)/6
        p = add(add(base, (0, height*t, 0)), mul(direction, height*.35*(t + sin(t*tau/2)*.21)))
        m.post(last, p, (.096-.007*i)*height, "a66137" if i%2 else "d4924b",
               (.078-.006*i)*height, 7, caps=False)
        last = p
    for i in range(10):
        a = i*tau/10 + .34
        size = height*(.61 if i%2 else .52)
        left = radial(a+tau/4, size*.147, 0)
        tones = (("117c5e", "229456"), ("57b33f", "90cb36"), ("1b8a53", "45ae50"))[i%3]
        previous = None
        for t in (0, .32, .62, .83, 1):
            h = .27*sin(t*tau/1.75) - (.12 if i%2 else -.14)*t
            tip = add(last, radial(a, t*size, h*size))
            half = mul(left, sin(t*tau/2)*.96 + .01)
            rim = add(tip, (0, -.07*size*sin(t*tau/2), 0))
            row = (add(rim, mul(half, -1)), tip, add(rim, half))
            if previous:
                for q in (0, 1):
                    m.quad(previous[q], previous[q+1], row[q+1], row[q], tones[q])
            previous = row
    for i in range(3):
        m.oval(add(last, radial(i*tau/3, height*.086, -height*.065)), (.093, .112, .093), "a95835", 6, 3)


def bridge(m, a, b, boards=11):
    d = unit((b[0]-a[0], 0, b[2]-a[2]))
    delta = ((b[0]-a[0])**2 + (b[2]-a[2])**2)**.5 / boards
    cross = (d[2], 0, -d[0])
    for i in range(boards):
        t = (i+.5) / boards
        center = add(mix(a, b, t), (0, .086*sin(t*tau*.5), 0))
        m.box(center, (.697 + .03*cos(i), .098, delta*.94), ("b96731", "dd8c47", "f2ae52")[i%3],
              axes=(cross, UP, d))
        if i%4 == 0 or i == boards-1:
            for side in (-1, 1):
                top = add(center, add(mul(cross, .28*side), (0, .213, 0)))
                m.post((top[0], -.55, top[2]), top, .062, "985033", .057, 7)
                m.oval(top, (.064, .018, .064), "ffce7e", 6, 2)


def landscape():
    m, rng = Mesh("Palm islets"), Random(814)
    for cay in CAYS:
        shoreline(m, cay, rng)
    for i in range(38):
        a = rng.random()*tau
        point = (6.15*cos(a), -.5, 4.76*sin(a))
        rock(m, point, rng.uniform(.11, .48), rng, i%4 == 0)
    for x, z, size in REEFS:
        rock(m, (x, -.5, z), size, rng, True)
    bridge(m, (-5.29, .286, -2.52), (-4.15, .39, -1.96), 8)
    bridge(m, (5.00, .27, -2.57), (4.20, .41, -1.87), 7)
    bridge(m, (4.21, .39, 2.1), (5.3, .12, 3.44), 11)
    for base, scale, lean in [((-7.42, -.1, 3.81), 1.98, (-1, 0, -.35)), ((-6.94, -.13, 3.42), 1.44, (.87, 0, -.7)),
                              ((-5.14, .2, .78), 1.87, (-1, 0, .1)), ((-4.99, .21, 1.49), 1.21, (-1, 0, .7)),
                              ((5.07, .25, .91), 2.04, (1, 0, .18)), ((7.01, .16, -3.22), 1.22, (1, 0, -.2)),
                              ((-6.99, .13, -2.81), 1.17, (-1, 0, 0)), ((9.13, .04, 4.57), 1.68, (-1, 0, .12))]:
        palm(m, base, scale, lean)
    for i in range(26):
        a = tau * i / 26
        x, z = 4.93 * cos(a), 3.65 * sin(a)
        if any((u - x)**2+(v - z)**2 < 1.35**2 for u, v in [on_ring(tau*(k/5-.25)) for k in range(5)]):
            continue
        shrub(m, (x, .329, z), rng.uniform(.28, .48), rng)
        if i % 2 == 0:
            rock(m, (x+.21, .31, z+.1), rng.uniform(.22, .35), rng, True)
    for x, z, y in [(-6.64, -2.51, .17),(-5.53,-3.29,.17),(5.31,-2.96,.2),(6.83,-2.61,.17),
                    (-7.44,4.08,-.09),(-6.72,4.1,-.09),(8.68,4.58,.03),(8.91,4.07,.02)]:
        shrub(m, (x, y, z), .54, rng)
    for i in range(5):
        a = tau * ((i+.5)/5-.25)
        shrub(m, (2.31*cos(a), .331, 1.91*sin(a)), .284, rng)
    return m


def aqueduct():
    m = Mesh("Five tide channels")
    # A continuous brass channel connects the pools in exactly the same order as the puzzle.
    for ro, y, color in [(.296, .355, "ca954f"), (.252, .37, "ffe59c"),
                         (.194, .38, "237e91"), (.149, .39, "47d7ce")]:
        border = [m.ring((0, y, 0), 1, 80, stretch=(3.60+d, 3+d)) for d in (ro, -ro)]
        m.join(*border, color)
    for i in range(5):
        a = tau * (i/5-.25)
        x, z = on_ring(a)
        for lift, width, color in [(.344, .195, "ffa647"), (.353, .125, "ffe7a2")]:
            m.beam((0, lift, 0), (x, lift, z), width, color, .015, radial=UP)
        mid = tau * ((i+.5)/5-.25)
        for j in range(-2, 3):
            x, z = on_ring(mid + .046*j)
            m.oval((x, .407, z), (.04, .026, .04), "e1fff7", 5, 2)
        q = (4.14*cos(mid), .344, 3.40*sin(mid))
        m.lathe(q, [(0, .201), (.054, .18, "bd8555"), (.075, .16, "ffe5a7")], "ffd875", 6)
    return m


def lighthouse():
    m = Mesh("Keeper's lantern")
    m.lathe(ZERO, [(0, .56), (.14, .57, "375263"), (.19, .49, "fbc76e"),
                   (.61, .447, "fff1ce"), (1.03, .403, "ea5037"),
                   (1.41, .365, "ffefd6"), (1.8, .31, "ec593a"),
                   (1.91, .5, "32495b"), (1.98, .516, "ffc756")], "385164", 14)
    m.box((0, .374, .468), (.236, .441, .094), "27536a")
    m.oval((0, .574, .442), (.115, .124, .058), "27536a", 9)
    for height, offset in ((.87, .42), (1.34, .371)):
        m.post((0, height, offset), (0, height, offset+.068), .09, "fbbc4a", sides=10)
        m.post((0, height, offset+.07), (0, height, offset+.075), .068, "29485d", sides=10)
    m.mat = "light"
    m.post((0, 1.98, 0), (0, 2.44, 0), .292, "ffe37d", sides=12)
    m.mat = "clay"
    for i in range(8):
        a = tau * i/8
        m.post(radial(a, .301, 1.98), radial(a, .301, 2.45), .027, "254b64", sides=5)
        m.post(radial(a, .471, 1.98), radial(a, .471, 2.138), .016, "315368", sides=4)
    m.hoop((0, 2.136, 0), UP, .474, .024, "f7b851", 12, 4)
    m.lathe(ZERO, [(2.43, .37), (2.5, .403, "214d63"), (2.73, .125, "ef5834"),
                   (2.76, .075, "ffac36"), (2.91, .018, "804036")], "ffbc4b", 14)
    m.oval((0, 2.91, 0), (.055, .055, .055), "f8c447", 6, 3)
    return m


def mill():
    m = Mesh("Saffron mill")
    m.lathe(ZERO, [(-.01, .73), (.142, .75, "67413b"), (.2, .696, "ef9e41"),
                   (1.24, .55, "ffdf9a"), (1.33, .57, "91482a"),
                   (1.35, .835, "315d60"), (1.45, .806, "11786b"),
                   (1.81, .59, "239c73"), (1.835, .636, "136b6e"),
                   (2.14, .32, "2baf8e"), (2.19, .34, "196772"),
                   (2.43, .04, "49b69d")], "ffbc59", 12)
    for j in range(8):
        a = tau*(j+.5)/8
        m.beam(radial(a, .69, .16), radial(a, .555, 1.36), .069, "925137")
        if j % 2:
            m.post(radial(a-.39, .57, .87), radial(a-.39, .64, .87), .13, "21526a", sides=8)
    m.box((0, .411, .668), (.296, .488, .111), "8b4934")
    m.box((0, .663, .706), (.385, .075, .186), "ed7832")
    m.post((0, 1.47, 0), (0, 1.47, .951), .104, "895033")
    m.oval((0, 2.444, 0), (.109, .111, .109), "ffae34", 8, 3)
    return m


def wind():
    m = Mesh("Four sail wheel")
    for i in range(4):
        a = i * tau / 4
        def p(length, offset, z):
            return length*cos(a) - offset*sin(a), length*sin(a) + offset*cos(a), z
        m.beam(p(.074, 0, 0), p(1.074, 0, 0), .052, "804535")
        for u, v, color in [(.285,.59,"fff5c9"),(.59,.68,"ff7651"),(.68,.94,"fff1c4"),(.94,1.02,"f36436")]:
            m.face((p(u, 0, 0), p(v, 0, 0), p(v, v*.215+.014, -.074), p(u, u*.215+.014, -.074)), color)
    m.post((0,0,-.105), (0,0,.091), .156, "cb6830", sides=10)
    m.oval((0,0,.102), (.111,.111,.090), "ffdb77", 8, 3)
    return m


def boat():
    m = Mesh("Ruby sail")
    m.lathe(ZERO, [(-.22, .62), (.034, .85, "1c4257"), (.147, .95, "b64730"),
                   (.17, .97, "fff1cd"), (.208, .978, "eb9234"), (.19, .852, "7b4429")],
            "d99054", 11, stretch=(1, .424))
    m.post((-.07, .18, 0), (-.07, 1.95, 0), .029, "653b31", .019)
    m.post((-.69,.424,0),(.76,.424,0), .026, "874738")
    for sign, extent, top in ((1, .83, 1.81),(-1,.67,1.582)):
        for lower, upper, color in [(0, .141, "ed5339"), (.141, .196,"fff1d2"),
                                    (.196,.35,"f7663c"), (.35,1,"fff6da")]:
            def p(t, w):
                return (-.07 + sign*(.038 + w*(1-t)*extent), .463 + (top-.463)*t, sin(w*tau/2)*.18*(1-t))
            for a, b in ((0,.45),(.45,1)):
                points = (p(lower,a),p(lower,b),p(upper,b),p(upper,a))
                m.face(points[:3] if upper == 1 else points, color, reverse=sign<0)
    m.face(((-.07,1.762,0),(-.07,1.95,0),(-.51,1.88,.045)), "f4552c")
    return m
