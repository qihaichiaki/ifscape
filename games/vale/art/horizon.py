"""Long-range silhouettes, cloud sea, waterfalls and airborne scenery."""

from math import cos, pi, sin, tau
from random import Random

from architecture import BRIGHT, GOLD, INK, JADE, PAPER, RED, TILE, WOOD
from gltf import export
from mesh import Mesh, UP, add, mix, mul, rotate_y, sub, tint

BALLOONS = [
    ("balloon", (13.6, 6.1, -9), 1.31, 2.2),
    ("saffron", (-18.6, 7.9, -13), .91, 1.25),
    ("petrel", (-11, 4.8, -26), .63, .47),
    ("dawn", (-29.8, 4.1, 12.7), 1.29, 4.4),
    ("dusk", (7.86, 7.7, 24.92), 1.12, 5.3)
]


def puff(m,p,w,h,rng,c="ffd9be"):
    base=m.ring(add(p,(0,-.27*h,0)),w,7,rng.random()*tau,stretch=(1,.79))
    # Keep the contours aligned so the facets do not self-intersect.
    mid = [add(p,((x-p[0])*.932,.465*h,(z-p[2])*.924)) for x,_,z in base]
    top = [add(p,((x-p[0])*.618,.867*h,(z-p[2])*.612)) for x,_,z in base]
    m.face(base,c)
    m.join(base,mid,"f6dcc9")
    m.join(mid,top,"fff1d5")
    m.join(top,[add(p,(0,h,0))]*7,"fff3dc")


def cloudbank(m,p,size,rng, *, high=False):
    for dx,dz,w,h in ((0,0,1,.67),(.86,.07,.67,.41),(-.7,.07,.75,.5),(1.29,.07,.561,.23)):
        q=add(p,(dx*size,rng.uniform(-.04,.1)*size,dz*size))
        puff(m,q,w*size,h*size*(.67 if high else 1),rng,"e7c5cb" if high else "efc7b3")


def mountain(m,p,w,h,phase,pal,rng):
    n=8
    base=m.ring(p,w,n,phase)
    apex=add(p,(rng.uniform(-.32,.32)*w,h,rng.uniform(-.32,.32)*w))
    mid=[mix(v,apex,rng.uniform(.47,.74)) for v in base]
    snow=[mix(u,apex,rng.uniform(.22,.64)) for u in mid]
    m.join(base,mid,pal[0],shades=pal[:2])
    m.join(mid,snow,pal[2],shades=pal[1:3])
    m.join(snow,[apex]*n,pal[3])


def karst(m,p,r,h,rng, *, temple=False):
    n=rng.randint(6,9)
    a=rng.random()*tau
    base=add(p,(0,-13,0))
    top=add(p,(0,h,0))
    m.lathe(base,[(0,r*1.31),(h+7.15,r*1.02,"324866"),(h+9.63,r*.92,"38596f"),
                  (h+11.15,r,"446e79"),(h+12.4,r*.95,"658879"),
                  (h+12.84,r*.91,"619671"),(h+13,r*.87,"92ae73")],"5e9d68",n,phase=a)
    if temple:
        m.lathe(top,[(0,1.67),(.633,1.45,TILE),(.75,1.255,WOOD),(1.73,1.211,RED),
                     (1.94,1.97,GOLD),(2.576,.992,JADE),(3.614,.944,RED),(3.69,1.56,GOLD),
                     (4.225,.71,TILE),(5.051,.68,RED),(5.192,1.029,GOLD),(6.22,.119,JADE),
                     (6.85,0,GOLD)],TILE,6)
    for i in range(5):
        angle=tau*i/5+a
        s=rng.uniform(.71,1.6)
        v=add(top,(r*.66*cos(angle),-.11,r*.66*sin(angle)))
        m.post(v,add(v,(0,s,0)),.123,"70433c",.076,5,caps=False)
        m.post(add(v,(0,.37*s,0)),add(v,(0,1.832*s,0)),.61*s,"23756e",0,5)
        m.post(add(v,(0,.78*s,0)),add(v,(0,2.292*s,0)),.51*s,"358a6b",0,5)
    # Thin ribbons of falling water.
    if rng.random() < .64:
        inward = -p[0],0,-p[2]
        mag = (p[0]**2+p[2]**2)**.5
        normal = mul(inward,1/mag)
        tang = normal[2],0,-normal[0]
        for i in range(5):
            w = (.11,.38,.23,.58,.081)[i]
            offset=(i-2)*.422
            start=add(add(top,mul(tang,offset)),mul(normal,r*.758))
            lip=add(add(start,mul(normal,r*.36)),(0,-.265,0))
            halfway=add(add(lip,mul(normal,r*.25)),(0,-4.64,0))
            tail=add(add(halfway,mul(normal,r*.197)),(0,-11,0))
            shade=("a4ded5","61c3d5","68bdd4","72d2d5","ececd8")[i]
            for q,s in zip((start,lip,halfway),(lip,halfway,tail)):
                pts=[q,s,add(s,mul(tang,w)),add(q,mul(tang,w))]
                m.face(pts,shade)
                m.face(pts,shade,reverse=True)


def horizon():
    rng=Random(28112)
    m=Mesh("horizon")
    for i in range(34):
        a=tau*i/34+rng.uniform(-.06,.06)
        r=rng.uniform(59,86)
        h=rng.uniform(17,36)
        p=(r*cos(a),-13,r*sin(a))
        mountain(m,p,rng.uniform(9,19),h,a,["3d6681","45769a","6395a9","bbe7ea"],rng)
    for i in range(19):
        a=tau*i/19+rng.uniform(-.1,.1)
        r=rng.uniform(42,54)
        p=(r*cos(a),-13,r*sin(a))
        mountain(m,p,rng.uniform(7,17),rng.uniform(12,22),a,["174e61","246972","49887d","75a184"],rng)
    for i in range(16):
        a=tau*(i+.28)/16
        r=rng.uniform(34,47)
        p=(cos(a)*r,0,sin(a)*r)
        karst(m,p,rng.uniform(2.72,5.06),rng.uniform(-2.6,7.16),rng,temple=i in (1,6,10,14))
    m.mat="cloud"
    m.post((0,-11.45,0),(0,-10.9,0),127,"efdac6",sides=24)
    for j in (13,28,49):
        for i in range(11+j//4):
            a=tau*i/(11+j//4)
            p=(cos(a)*j,rng.uniform(-10.24,-7.85),sin(a)*j)
            cloudbank(m,p,rng.uniform(3.5,6.27) if j<30 else rng.uniform(6.74,9.4),rng)
    for i in range(16):
        a=tau*(i+.53)/16
        r=rng.uniform(32,55)
        p=(r*cos(a),rng.uniform(9.1,18.08),r*sin(a))
        cloudbank(m,p,rng.uniform(2.9,6.7),rng,high=True)
    export(m)


def balloon():
    m=Mesh("festival")
    # A balloon with alternating silk panels, gold equator, ropes and open basket.
    n=14
    rings = [(0,.301),(.421,.539),(1.114,.979),(1.839,1.178),(2.113,1.169),
             (2.592,1.023),(2.986,.778),(3.253,.392),(3.283,.037)]
    loops = [m.ring((0,y,0),r,n) for y,r in rings]
    for i in range(len(loops)-1):
        shades=(["f2a030","f5b336"] if i==3 else
                (["c04732","de7f4c"] if i in (0,7) else ["e94d2c","ffdf99"]))
        m.join(loops[i],loops[i+1],GOLD,shades=shades)
    for i in range(0,n,2):
        p=loops[3][i]
        mid=add(mul(p,.972),(0,-.37,0))
        q=loops[3][(i+2)%n]
        v=mix(p,q,.5)
        v=(v[0]*1.08,v[1]-.194,v[2]*1.08)
        for a,b in ((p,v),(v,q)):
            m.post(a,b,.0185,BRIGHT,sides=4,caps=False)
        m.post(p,mid,.0215,INK,sides=4,caps=False)
        m.post(add(mid,(0,-.107,0)),mid,.065,GOLD,.034,5)
    m.post((0,-.009,0),(0,.058,0),.33,INK,sides=8)
    m.post((0,-1.164,0),(0,-.809,0),.286,WOOD,.378,8)
    m.post((0,-.856,0),(0,-.773,0),.396,GOLD,sides=8)
    for i in range(4):
        a=i*tau/4
        x,z=cos(a)*.321,sin(a)*.321
        m.post((x,-.816,z),(x,0,z),.016,INK,sides=4,caps=False)
    export(m)


def swift():
    m=Mesh("swift")
    for s in (-1,1):
        wing=[(0,0,.14),(.32*s,.168,.01),(.781*s,.237,.215),(.45*s,.133,-.083),(0,0,-.176)]
        # The far tip is swept back. Split the concave shape at its elbow.
        for indices in [(0,1,3),(1,2,3),(0,3,4)]:
            points=[wing[i] for i in indices]
            m.face(points,"193851",reverse=s<0)
            m.face(points,"faeed2",reverse=s>0)
    m.post((0,0,.317),(0,0,-.226),.034,"273746",.059,5)
    m.post((0,0,-.226),(0,0,-.317),.037,BRIGHT,0,5)
    export(m)


def wings():
    """Two collapsible, faceted kite wings on the courier's pack."""
    m=Mesh("sails")
    for s in (-1,1):
        root=(.135*s,.008,.046)
        far=(1.61*s,.241,.218)
        rib=(1.092*s,.118,.432)
        tail=(.633*s,.027,.73)
        for tip in (far,rib,tail):
            m.post(root,tip,.027,GOLD,.016,5)
        for a,b,hue in ((far,rib,"f96b34"),(rib,tail,"23b8ad")):
            lo=mix(root,a,.82)
            hi=mix(root,b,.82)
            m.face((root,lo,hi),hue,reverse=s>0)
            m.face((root,lo,hi),hue,reverse=s<0)
            m.mat="glow"
            m.quad(lo,a,b,hi,PAPER,reverse=s>0)
            m.quad(lo,a,b,hi,PAPER,reverse=s<0)
            m.mat="clay"
        m.post(far,add(far,(-.071*s,-.04,.431)),.036,BRIGHT,.002,4)
        m.oval(far,(.043,.043,.043),GOLD,5,3)
    export(m)


def make():
    horizon()
    balloon()
    swift()
    wings()


if __name__ == "__main__":
    make()
