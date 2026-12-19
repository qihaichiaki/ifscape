"""Gulu, a little porcelain flying fish. Dimensions in metres, +Z forward."""

import argparse
from pathlib import Path

import numpy as np
from numpy import cos, sin, pi, exp, sqrt

from sculpt import Workshop, xyz, unit, rgb, mix, smooth

w = Workshop()
tau = 2.*pi
sides = ((-1, "R"), (1, "L"))


def armature():
    w.joint("heart", (0., 0., 0.))
    w.joint("tail", (0., 0., -.205), "heart")
    w.joint("fan", (0., 0., -.355), "tail")
    w.joint("tip.tail", (0., .185, -.58), "fan")
    w.joint("crest", (0., .189, .045), "heart")
    w.joint("lure", (0., .201, .109), "heart")
    w.joint("bell", (0., .312, .269), "lure")
    w.joint("nose", (0., -.033, .324), "heart")
    for s, side in sides:
        w.joint("wing."+side, (.198*s, -.025, .024), "heart")
        w.joint("silk."+side, (.39*s, .057, -.084), "wing."+side)
        w.joint("tip."+side, (.65*s, .052, -.186), "silk."+side)
        w.joint("whisker."+side, (.136*s, -.092, .205), "heart")
        w.joint("stream."+side, (.26*s, -.165, -.037), "whisker."+side)
    w.paint("Porcelain", .415, .08)
    w.paint("Glass", .276, .034)
    w.paint("Fire", .28, .04, (2.4, 1.52, .64), both=True)
    w.paint("Gold", .31, .73, (.086, .032, .002), both=True)
    w.paint("Silk", .44, .18, both=True)
    w.paint("Lagoon", .2, .13, (.024, .91, 1.25), both=True)
    w.paint("Lacquer", .3, .18, both=True)


def sphere(u, v):
    a, b = u*tau, (v-.5)*pi
    return xyz(sin(a)*cos(b), sin(b), cos(a)*cos(b))


def ball(center, r, color, mat, bone="heart", n=10, morph=None):
    def fn(u, v, k):
        p = center(k) if callable(center) else np.asarray(center)
        return p+sphere(u, v)*r
    w.surface(fn, color, mat, bone, nu=n, nv=max(5, n//2), morph=morph)


def tube(path, r, color, mat, bone="heart", n=20, steps=5, axis=(0., 1., 0.), morph=None):
    def fn(u, v, k):
        a = path(v, k)
        forward = unit(path(np.minimum(v+.0001, 1.), k)-path(np.maximum(v-.0001, 0.), k))
        x = unit(np.cross(forward, xyz(*axis)))
        y = np.cross(forward, x)
        radius = (r(v) if callable(r) else r)
        return a+np.asarray(radius)[..., None]*(cos(u*tau)[..., None]*x+sin(u*tau)[..., None]*y)
    w.surface(fn, color, mat, bone, nu=steps, nv=n, morph=morph)


def body(p, key):
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    loin = .897+.284*z
    puff = (key=="Puff")*exp(-((y+.2)/.7)**2-((z-.47)/.8)**2)
    roundness = (key=="Puff")*.009
    chin = exp(-((y+.27)/.45)**2-((z-.9)/.3)**2)
    return xyz((.256*loin+.065*puff+roundness)*x,
               (.234*loin+.05*puff+roundness)*y-.008*puff+.014*(1.-z*z)-.014*chin*(key=="Call"),
               .312*z+.031*puff*z+.014*chin+.012*chin*(key=="Call"))


def coat(u, v):
    n = sphere(u, v)
    x, y, z = n[..., 0], n[..., 1], n[..., 2]
    t = y+.3*(1.-z)-.1*z+.036*sin(16.*x+2.*z)
    cream = mix("ffbc7c", "fff7e5", smooth((y+1.)/.58))
    glaze = mix("1cd4d5", "074675", smooth((t-.25)*2.1))
    back = mix(glaze, "072558", smooth((t-.77)*3.6))
    # Fine painted ripples fan out from the nape and disappear into the belly.
    az = np.arctan2(np.abs(x), z)
    mark = (.5+.5*cos(36.*z+2.3*cos(25.*y)))**4.
    back = mix(back, "2a82ab", .29*mark*smooth((az-.91)*2.)*smooth((y+.2)*3.))
    coat = mix(cream, back, smooth((t-.215)*5.7))
    cheeks = exp(-((np.abs(x)-.576)/.233)**2-((y+.208)/.18)**2-((z-.795)/.316)**2)
    return mix(coat, "ff5745", cheeks*.99)


def face(x, y, lift, key):
    z = sqrt(np.maximum(.001, 1.-x*x-y*y))
    n = xyz(x, y, z)
    return body(n, key)+n*np.asarray(lift)[..., None]


def eye(sign):
    # Closed lids are a thin crescent contour. The pupil catchlights,
    # lower waterline and brow ride the same deforming spherical surface.
    def point(x, y, h, key, pupil=False):
        dx = x+.15*(key=="Gaze" and pupil)
        blink = 1.-.968*(key=="Blink")
        brow = .054*(key=="Smile")
        lid = (.103*(key=="Blink")+.016)*(1.-x*x)
        sx = sign*.389 + .188*dx
        sy = .072 + .216*y*blink + brow + lid - .023*sign*x
        # Keep the moving pupil on the bulging iris during a sidelong glance.
        return face(sx, sy, h+.013*(x*x-dx*dx), key)

    def iris(u, v, key):
        x = v*cos(tau*u)
        y = v*sin(tau*u)
        return point(x, y, .004+.013*(1.-v*v), key)

    def ink(u, v):
        t = v*sin(tau*u)
        tone = mix("04486a", "36e5ef", smooth((-t-.1)*1.4))
        tone = mix(tone, "061532", smooth((t+.71)*1.1))
        tone = mix(tone, "0d1630", smooth((v-.76)*10.))
        return mix(tone, "753624", smooth((v-.92)*13.))
    w.surface(iris, ink, "Glass", nu=32, nv=12, flip=True)

    def layer(cx, cy, rx, ry, depth, color, mat="Glass", n=16):
        def fn(u, v, k):
            x = cx+rx*v*cos(tau*u)
            y = cy+ry*v*sin(tau*u)
            return point(x, y, .004+.013*(1.-x*x-y*y)+depth, k, True)
        w.surface(fn, color, mat, nu=n, nv=4, flip=True)

    layer(-sign*.055, .069, .644, .656, .0018, "081531", n=26)
    layer(-.281, .415, .22, .216, .003, "fffbe6", "Fire")
    layer(.185, .203, .087, .094, .0029, "fffbe6", "Fire", 10)
    layer(.221, -.596, .181, .056, .0029, "61fff7", "Lagoon", 12)

    def brow(t, k):
        s = .306+.249*t
        return face(sign*s, .375+.034*sin(pi*t)-.067*t+.052*(k=="Call"), .004, k)
    tube(brow, lambda t:.0005+.006*sin(pi*t)**.64, "1f3e60", "Lacquer", n=12)

    for j in range(3):
        x, y = .485+.072*j, -.221-.037*sin(1.9*j)
        r = (.026,.021,.013)[j]
        def freckle(u,v,k):
            return face(sign*x+r*v*cos(tau*u), y+r*v*sin(tau*u),.0016,k)
        w.surface(freckle, "fff0b9", "Porcelain", nu=11, nv=2, flip=True, morph=("Puff","Call"))


def mouth():
    def lip(x, y, d, k):
        oh, smile = (k=="Call"), (k=="Smile")
        width = .115 + .067*smile - .047*oh
        open_y = .032 + .047*smile + .101*oh
        arc = (.051+.065*smile-.041*oh)*x*x
        return face(width*x, -.202 + arc + open_y*y - .028*oh, d, k)

    def color(u, v):
        t = v*sin(u*tau)
        value = mix("ff805c", "651737", smooth((t+.608)*5.6))
        value = mix(value, "301735", smooth((t+.36)*2.1))
        return mix(value, "913531", smooth((v-.85)*6.5))

    w.surface(lambda u,v,k:lip(v*cos(u*tau), v*sin(u*tau), .004, k),
              color, "Porcelain", nu=26, nv=9, flip=True)
    tube(lambda t,k:lip(.96*cos(t*tau),.96*sin(t*tau),.004,k),.0022,
         "582032","Lacquer",n=30,axis=(0.,0.,1.))


def head():
    w.group("Face", "Blink", "Puff", "Smile", "Call", "Gaze")
    w.surface(lambda u,v,k:body(sphere(u,v), k), coat, "Porcelain", nu=72, nv=42, morph=("Puff","Call"))
    for sign, _ in sides:
        eye(sign)
    mouth()


def charms():
    for sign, _ in sides:
        def stripe(t, k):
            angle = sign*(.053+2.76*t)
            a = .548-.82*t+.053*sin(tau*t)
            d = xyz(sin(angle)*cos(a), sin(a), cos(angle)*cos(a))
            return body(d,k)+.002*d
        tube(stripe,lambda t:.001+.0036*sin(pi*t)**.5,"ffbb43","Gold",n=32,morph=("Puff",))
        for j in range(6):
            q = (j+.95)/7.28
            ball(lambda k:stripe(q,k),.005+.0026*(j%2==0),"fff0a1","Fire" if j%2==0 else "Gold",
                 n=6,morph=("Puff",))

        # Inlaid crescent over each gill. Its points meet the rear of the eyelid.
        def scroll(t,k):
            a = sign*(1.34+.42*cos(1.73*pi*t)+.26*t)
            b = .39+.245*sin(1.73*pi*t)-.14*t
            d = xyz(sin(a)*cos(b),sin(b),cos(a)*cos(b))
            return body(d,k)+.004*d
        tube(scroll,lambda t:.001+.006*sin(pi*t),"efaa39","Gold",n=32,axis=(1.,0.,0.),morph=("Puff",))
        ball(lambda k:scroll(.64,k),.010,"9bfff1","Lagoon",n=8,morph=("Puff",))

        def constellation(t,k):
            a = sign*(1.22+1.43*t)
            b = .69+.19*sin(1.9*pi*t)-.28*t+.079*cos(2.9*pi*t)
            p = xyz(sin(a)*cos(b),sin(b),cos(a)*cos(b))
            return body(p,k)+.0017*p
        tube(constellation,.0015,"f5bd50","Gold",n=30,morph=("Puff",))
        for j,t in enumerate((0.,.15,.35,.49,.74,.88,1.)):
            ball(lambda k:constellation(t,k),(.004,.0075,.005)[j%3],"fff5c7","Fire" if j%3==1 else "Gold",
                 n=6,morph=("Puff",))

    for j in range(2):
        y = .554
        radius = (.020,.0135)[j]
        def petal(u,v,k):
            x = radius*v*cos(u*tau)*np.abs(cos(u*tau))
            p = radius*1.42*v*sin(u*tau)*np.abs(sin(u*tau))
            return face(x/.24, y+p/.24, .003+.0029*j+.005*(1.-v)*(.7 if j else 1.), k)
        w.surface(petal, "47fff5" if j else "ef9b23", "Lagoon" if j else "Gold", nu=12, nv=3, flip=True, morph=("Puff",))


def sleeve(s, u, v, k):
    phi = sin(pi*u)
    scallop = .014*cos(7.*tau*u+.38)*(v**6)*phi
    spread = .248*phi**.78+.133*(1.-u)+.004
    return xyz(s*(.18+.48*u-.073*phi*v-.006*u*v),
               -.037+.108*phi+.071*u+.022*sin(pi*v)*phi+.017*v*cos(tau*u)*(1.-u)
               -.121*(k=="Fan")*phi**.71*v,
               .066-.153*u-.117*u*u-spread*v+scallop-.092*(k=="Fan")*v*phi)


def surf_color(u,v):
    t = .16*u+.83*v
    gold = mix("ff9a44", "ffc964", smooth(2.*u))
    tone = mix("0c5a96", "87fff8", smooth((t-.06)*2.2))
    tone = mix(tone, "fff1c3", smooth((t-.4)*3.2))
    tone = mix(tone, gold, smooth((t-.69)*4.8))
    return mix(tone,"fa5023",smooth((t-.83)*6.7))


def wings():
    w.group("Silk", "Fan")
    for s, side in sides:
        a, b = "wing."+side, "silk."+side
        weight = lambda x:smooth((x-.315)/.451)
        hull = lambda u,v,k:sleeve(s,u,v,k)
        w.surface(hull, surf_color, "Silk", (a,b,lambda u,v:weight(u)),
                  nu=54,nv=11,periodic=False,flip=s<0)
        trim = (a,b,lambda u,v:weight(v))
        tube(lambda t,k:hull(t,0.,k),lambda t:.002+.009*(1.-t)**.92,"ffad37","Gold",trim,n=32)
        tube(lambda t,k:hull(t,.14,k),lambda t:.002+.0055*(1.-t),
             "45ffed","Lagoon",trim,n=28)
        tube(lambda t,k:hull(t,1.,k),.0026,"ffb83c","Gold",trim,n=53)
        for j in range(7):
            u = (j+.46)/7.
            def rib(t,k):
                return hull(u*(.68+.32*t), t, k)
            tube(rib, lambda t:.0013+.0023*(1.-t),"fff3aa","Gold",
                 (a,b,lambda u0,v:weight(u*(.68+.32*v))),n=10,axis=(1.,0.,0.))
        ball(lambda k:hull(1.,0.,k),.009,"effffd","Lagoon",b,8)
        for j in range(3):
            p = .166+.095*j
            def vane(u,v,k):
                r = sin(pi*v)**.68
                return hull(.044+p*v,.21+.224*j+(u-.5)*.23*r,k)+xyz(0.,.002+.008*r,0.)
            w.surface(vane, lambda u,v:mix("01789e","71f5f6",smooth(v+.2*sin(pi*u))),"Silk",
                      (a,b,lambda u,v:weight(.044+p*v)),nu=5,nv=13,periodic=False,flip=s>0)

    def tail(u,v,k):
        r = 2.*u-1.
        flare = .035*(k=="Fan")
        return xyz(.043*cos(1.15*pi*r)*sin(pi*v)+.017*sin(tau*v)*r,
                   r*(.05+(.161+flare)*v**.92),
                   -.25-.025*r*r-(.145+.162*np.abs(r)**1.6+.016*sin(5*pi*r)**2)*v)
    tail_weight = ("tail","fan",lambda u,v:smooth((v-.08)/.53))
    w.surface(tail,lambda u,v:surf_color(np.abs(2.*u-1.),v),"Silk",tail_weight,
              nu=32,nv=9,periodic=False)
    for j in range(9):
        tube(lambda t,k:tail(j/8.,t,k),lambda t:.002+.002*(1.-t),"ffd363",
             "Gold",tail_weight,n=13,axis=(1.,0.,0.))
    tube(lambda t,k:tail(t,1.,k),.0036,"ffc054","Gold","fan",n=38,axis=(1.,0.,0.))

    def crest(u,v,k):
        h = .062*sin(pi*u)**.73+.019*sin(u*pi*7.)**2
        return xyz(0., .189-.197*u*u+v*(h+.04*(k=="Fan")),
                   .124-.415*u-.065*v*u+.012*v*sin(pi*u))
    w.surface(crest,lambda u,v:mix("0cbad0","ff7a25",smooth((v-.31)*1.66)),"Silk","crest",
              nu=28,nv=6,periodic=False)
    tube(lambda t,k:crest(t,1.,k),.004,"ffb833","Gold","crest",n=34,axis=(1.,0.,0.))


def whiskers():
    w.active = "Face"
    for s,side in sides:
        bone = ("whisker."+side,"stream."+side,lambda u,v:smooth((v-.29)/.46))
        def shape(t,k):
            p = face(s*.635,-.39,.006,k)
            return p + xyz(s*(.133*sin(.93*pi*t)+.142*t+.029*sin(t*tau)),
                     -.092*sin(3.12*t)-.047*sin(2.42*pi*t)-.084*t,
                     -.54*t+.038*sin(pi*t))
        def ribbon(u,v,k):
            f = unit(shape(v+.0001,k)-shape(v-.0001,k))
            x = unit(np.cross(f,xyz(0.,0.,1.)))
            y = np.cross(f,x)
            u = 2.*u-1
            a = 3.12*v-.36
            r = .013*sin(pi*v)**.72 + .008*(1.-v)
            return shape(v,k)+(u*r*cos(a))[...,None]*x+(u*r*sin(a)+.003*(1.-u*u))[...,None]*y
        w.surface(ribbon,lambda u,v:mix("ed3220","ffc447",smooth((u-.57)*2.15)),
                  "Lacquer",bone,nu=5,nv=27,periodic=False,morph=("Puff",))
        tube(lambda t,k:ribbon(.08,t,k),lambda t:.002*(1.-.69*t),"ffb440","Gold",bone,
             n=24,steps=4,axis=(1.,0.,0.),morph=("Puff",))
        ball(lambda k:shape(0.,k), .0215, "ed9132", "Gold",n=11,morph=("Puff",))
        ball(lambda k:shape(0.,k)+xyz(s*.008,-.007,.013), .012, "18ecec", "Lagoon",n=9,morph=("Puff",))
        for i, t in enumerate((.944,1.)):
            ball(lambda k:shape(t,k), .009 if i==0 else .0135, "ffe780", "Fire" if i else "Gold",
                 "stream."+side,8,morph=("Puff",))


def crown():
    # A celestial fishing lamp hangs from a pair of gilded ribs.
    w.group("Lantern")
    c = w.bind[w.ids["bell"]]
    for sign, _ in sides:
        def loop(t,k):
            return xyz(.019*sin(pi*t)*sign, .192+.12*t+.086*sin(pi*t),
                       .115+.154*t-.019*sin(tau*t))
        tube(loop,lambda t:.0035+.003*(1.-t),"ffad2c","Gold","lure",n=18,axis=(1.,0.,0.))
    for y, z, r in ((.203,.117,.026),(.217,.119,.019),(.229,.12,.011)):
        ball((0., y, z), (r,r*.53,r), "ffac23","Gold","lure",10)
    b = "bell"
    ball(c, .025, "fff2a4", "Fire", b, 16)
    tube(lambda t,k:c+xyz(.039*cos(t*tau),.038*sin(t*tau),0.),
         .0035,"ffc658","Gold",b,n=34,axis=(0.,0.,1.))
    ball(c+xyz(0,-.039,0),.008,"92fcff","Lagoon",b,8)
    for s in (-1,1):
        ball(c+xyz(s*.04,0.,0.),.006,"ffa63a","Gold",b,8)


def animate(clip, duration, n, beats):
    t = np.linspace(0., duration, n+1)
    f = t/duration
    a = tau*f
    z = np.zeros_like(t)
    def pulse(center, radius):
        return smooth(1.-np.abs(f-center)/radius)
    def rotation(bone, data):
        w.channel(clip,bone,t,"rotation",data)
    if clip == "swim":
        arch = cry = z
        blink = pulse(.24,.036)+pulse(.857,.029)
        puff = .074+.075*cos(a*2.)
        smile = .18-.16*cos(a)
        gaze = .63*sin(a)*sin(a*.5)**2
        fan = .17-.165*cos(a*beats)
    else:
        arch = pulse(.52,.41)
        cry = .97*pulse(.575,.252)
        puff = pulse(.315,.29)+.38*pulse(.73,.27)
        blink = .93*pulse(.352,.092)+pulse(.82,.053)
        smile = .96*pulse(.8,.195)
        gaze = z
        fan = .82*arch
    wave = a*beats
    rise = -.021*cos(wave)+.010*sin(a)+.088*arch
    w.channel(clip,"heart",t,"translation",xyz(.016*sin(a),rise,.016*cos(a)+.042*puff-.036*cry))
    rotation("heart",xyz(4.*sin(wave)-9.*arch+11.*puff, 9.*sin(a), 3.6*sin(wave+.36)+14.*cry))
    rotation("tail",xyz(2.*sin(wave-.49), 19.*sin(wave-.72), 6.*sin(wave)))
    rotation("fan",xyz(4.*sin(wave-1.5), 25.*sin(wave-1.67), 5.*cos(wave)))
    rotation("crest",xyz(7.*sin(wave-1.2),z,6.*sin(a*2.)))
    rotation("lure",xyz(6.*sin(wave-.91)-12.*arch+14.*cry, 4.*cos(a), 7.*sin(a+.57)))
    rotation("bell",xyz(-5.*sin(wave-1.43), 20.*sin(wave), -12.*sin(a)))
    for s,side in sides:
        rotation("wing."+side, xyz(-6.*cos(wave),s*(6.*cos(wave)+9.*arch),s*(21.*cos(wave-.48)-4.+32.*arch)))
        rotation("silk."+side, xyz(5.*sin(wave),s*9.*cos(wave-.75),s*(24.*cos(wave-1.45)-12.)))
        rotation("whisker."+side,xyz(8.*sin(wave-.79),s*8.*cos(wave),s*4.*sin(wave)))
        rotation("stream."+side,xyz(10.*sin(wave-1.63),s*12.*cos(wave-.8),s*7.*sin(wave-.76)))
    w.channel(clip,"Face",t,"weights",np.column_stack((blink,puff,smile,cry,gaze)),"CUBICSPLINE")
    w.channel(clip,"Silk",t,"weights",fan[:,None])


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("out", type=Path, help="Write a new minnow GLB")
    args=ap.parse_args()
    if args.out.exists() or args.out.suffix.lower()!=".glb":
        ap.error("Choose a new .glb path")
    armature()
    head()
    charms()
    wings()
    whiskers()
    crown()
    animate("swim",3.6,108,3)
    animate("answer",1.5,60,2)
    w.save(args.out)
    print(f"{args.out.name}   {args.out.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
