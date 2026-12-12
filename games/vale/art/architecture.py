"""Curved lacquered roofs, hanging lanterns and a braided wind-gate."""

from math import cos, pi, sin, tau
from random import Random

from gltf import export
from layout import BRIDGE_LENGTH, BRIDGE_WIDTH
from mesh import FRONT, RIGHT, UP, Mesh, add, mix, mul, rotate_y, sub, tint, unit

INK, WOOD, RED = "432f41", "7e3e32", "b9472c"
OCHRE, BAN, CLOTH = "c57b43", "dfb85f", "ed5432"
GOLD, BRIGHT, PAPER = "f5a33c", "ffda6d", "ffebb7"
JADE, TILE, COBALT = "247a75", "27505b", "24324e"


def ribbon(m,a,b,sag,width,color,steps,flags=False):
    v=sub(b,a)
    def path(t):
        return add(mix(a,b,t),(0,-sag*4*t*(1-t),0))
    palette = [CLOTH,BRIGHT,"55c4be",PAPER,"ff8339"]
    for i in range(steps):
        p,q=path(i/steps),path((i+1)/steps)
        m.post(p,q,width,color,sides=4,caps=False)
        if flags:
            r,s=mix(p,q,.116),mix(p,q,.87)
            tip=add(mix(p,q,.47),(.081,-.41-(i%3)*.06,.137))
            palette_index=(i*3+1)%len(palette)
            block=palette[palette_index]
            m.face((r,s,tip),block)
            m.face((r,tip,s),block)


def lantern(m,x,y,z,hue=CLOTH,scale=1):
    for base in (-.334,.341):
        m.post((x,y+base*scale,z),(x,y+(base+.044)*scale,z),.127*scale,INK,sides=8)
    shell = [(-.29,.131,INK),(-.201,.23,hue),(.021,.255,hue),(.211,.23,hue),(.341,.132,hue)]
    m.lathe((x,y,z),[(h*scale,r*scale,c) for h,r,c in shell],hue,8)
    m.post((x,y-.054*scale,z),(x,y+.041*scale,z),.259*scale,BRIGHT,sides=8,caps=False)
    m.post((x,y-.386*scale,z),(x,y-.332*scale,z),.047*scale,GOLD,sides=5)
    m.post((x,y-.62*scale,z),(x,y-.38*scale,z),.059*scale,hue,.026*scale,6)


def curve_roof(m, y, width, depth, height):
    """Upturned tiled ridges on a timber frame. The long ridge runs along +X."""
    eaves = [
        # height, width, depth, upturn, material
        (0, .95, .93, .29, WOOD),
        (.087, 1, 1, .31, INK),
        (.167, 1, 1, .31, BRIGHT),
        (.252, 1.003, .988, .30, TILE),
        (.355, .942, .82, .22, JADE),
        (.788, .795, .24, .121, TILE),
        (.941, .761, .096, .12, JADE),
    ]
    def sample(e,u,v):
        h,w,d,b,_ = e
        return (u*w*width,y+(h+b*abs(u)**3.6)*height,v*d*depth)
    corners = []
    for i in range(10):
        corners.append((1-i*.2,1))
    corners.append((-1,1))
    corners.append((-1,0))
    for i in range(10):
        corners.append((-1+i*.2,-1))
    corners.append((1,-1))
    corners.append((1,0))
    loops = [[sample(e,u,v) for u,v in corners] for e in eaves]
    for i in range(1,len(loops)):
        m.join(loops[i-1],loops[i],eaves[i][4])
    # Under the eaves and along the narrow ridge.
    for j in (0,-1):
        mid=(0,y+(0 if j==0 else height),0)
        for i,p in enumerate(loops[j]):
            m.face((mid,p,loops[j][(i+1)%len(corners)]),INK if j==0 else JADE,reverse=j!=0)
    for s in (-1,1):
        for i in range(-7,8):
            u=i/7
            points = [sample(e,u,s) for e in reversed(eaves[3:])]
            for a,b in zip(points,points[1:]):
                m.post(a,b,.032*height,BRIGHT if abs(i)==7 else JADE,sides=5,caps=False)
        a=sample(eaves[-1],.98*s,0)
        up=add(a,(.39*s,.17,0))
        m.beam(a,up,.105,GOLD)
        m.oval(up,(.091,.158,.091),BRIGHT,6,3)
    m.box((0,y+.972*height,0),(width*1.53,.16,.19),TILE)
    m.box((0,y+1.05*height,0),(width*1.53,.048,.21),BRIGHT)


def pillar(m,p,h):
    m.lathe(p,[(-.13,.58),(.24,.58,"695661"),(.37,.49,"b2835f"),
               (.478,.49,"eed19b"),(.535,.38,"795047"),(.735,.342,INK),
               (.824,.346,GOLD),(.926,.286,WOOD),(h-.66,.251,RED),
               (h-.55,.268,GOLD),(h-.39,.31,WOOD),(h-.24,.385,INK),
               (h-.164,.406,GOLD),(h,.436,RED)],WOOD,8,phase=pi/8)
    for i in (-1,1):
        m.box(add(p,(0,.275,i*.507)),(.188,.152,.065),GOLD)
        m.box(add(p,(0,1.45,i*.262)),(.061,.947,.022),GOLD)
        for s in (-1,1):
            a = add(p,(0,h-.755,.116*i))
            b = add(p,(s*.854,h-.062,.116*i))
            m.beam(a,b,.143,RED)
            m.beam(add(a,(0,.236,0)),add(b,(0,.082,0)),.061,GOLD)


def gate():
    m = Mesh("gate")
    # Supported by two carved posts that leave an unobstructed central flight lane.
    for side in (-1,1):
        x = 2.46*side
        pillar(m,(x,0,0),4.69)
        m.box((x,4.521,0),(.77,.23,1.37),WOOD)
        m.box((x,4.66,0),(.84,.077,1.48),GOLD)
        for j in (-1,1):
            m.box((x,4.021,.332*j),(.58,.228,.165),RED)
            m.box((x,4.01,.43*j),(.278,.155,.022),BRIGHT)
        # Emerald seal, tassel and knotted cord on each outer wing.
        m.post((side*3.42,3.8,0),(side*3.42,4.972,0),.031,INK,sides=5)
        lantern(m,side*3.42,3.54,0,scale=1.22)
        for s in (-1,1):
            m.box((x+s*.34,.203,0),(.521,.404,.622),"8f7262")
    for z in (-.31,.31):
        m.box((0,4.492,z),(6.633,.33,.224),RED)
        m.box((0,4.357,z),(6.79,.065,.24),GOLD)
    m.box((0,4.73,0),(7.02,.266,1.014),INK)
    curve_roof(m,4.752,4.44,1.205,1.076)
    m.post((0,5.873,0),(0,6.211,0),.064,GOLD,sides=8)
    m.hoop((0,6.35,0),FRONT,.314,.052,BRIGHT,14,5)
    m.oval((0,6.35,0),(.119,.184,.116),GOLD,8,4)
    for side in (-1,1):
        m.box((0,4.48,side*.436),(1.431,.611,.137),INK)
        m.box((0,4.456,side*.511),(1.314,.498,.025),GOLD)
        m.box((0,4.456,side*.531),(1.208,.425,.026),JADE)
        # Sun and rays on the lintel.
        cap=(0,4.46,side*.567)
        m.post(cap,add(cap,(0,0,.042*side)),.134,BRIGHT,sides=10)
        for sx in (-1,1):
            px = sx*.327
            m.quad((px-.149,4.46,side*.573),(px,4.408,side*.573),
                   (px+.149,4.46,side*.573),(px,4.512,side*.573),BRIGHT,reverse=side<0)
    ribbon(m,(-2.621,4.15,.214),(2.621,4.15,.214),.32,.043,BAN,13,flags=True)
    export(m)


def bridge():
    m=Mesh("bridge")
    rng=Random(2917)
    side=BRIDGE_WIDTH/2
    end=BRIDGE_LENGTH/2
    planks=19
    for i in range(planks):
        z=(i+.5)*BRIDGE_LENGTH/planks-end
        width=BRIDGE_WIDTH+rng.uniform(-.065,.083)
        m.box((0,.005,z),(width,.114,BRIDGE_LENGTH/planks-.013),
              rng.choice(("c9804c","d18e52","d79b62","dfa96f","e0a165")))
        for s in (-1,1):
            m.box((s*1.204,.065,z),(.066,.012,.068),WOOD)
    for s in (-1,1):
        x=s*(side-.129)
        m.box((s*.97,-.194,0),(.28,.35,BRIDGE_LENGTH+.471),WOOD)
        m.box((x,.145,0),(.121,.156,BRIDGE_LENGTH),WOOD)
        m.box((x,.806,0),(.146,.111,BRIDGE_LENGTH),RED)
        m.box((x,.873,0),(.154,.027,BRIDGE_LENGTH),BAN)
        for i in range(-2,3):
            z = (end-.061)*i/2
            h = 1.13 if abs(i)==2 else .96
            m.box((x,h*.5,z),(.171,h,.183),RED)
            m.box((x,h,z),(.213,.094,.227),GOLD)
            m.post((x,h+.032,z),(x,h+.242,z),.141,JADE,0,4,phase=pi/4)
            if i>-2:
                ribbon(m,(x,.65,z-(end-.061)/2),(x,.65,z),.156,.027,OCHRE,5)
        for d in (-1,1):
            m.beam((x,-1.26,d*end),(x,-.114,d*.64),.23,INK)
            m.beam((x,-1.26,d*end),(x,.695,d*end),.195,WOOD)
    export(m)


def waystone():
    m=Mesh("waystone")
    m.lathe((0,0,0),[(-.156,.267),(.14,.263,"746370"),(.23,.211,"af9373"),(.3,.173,WOOD),
                     (.818,.134,RED),(.879,.167,GOLD),(.942,.21,WOOD)],INK,6)
    m.mat="glow"
    m.post((0,.94,0),(0,1.29,0),.181,PAPER,sides=6)
    m.mat="clay"
    m.lathe((0,1.286,0),[(0,.243),(.059,.319,BAN),(.116,.287,JADE),(.238,.112,TILE),(.296,.062,GOLD)],INK,6)
    for i in range(6):
        a=i*tau/6
        x,z=.18*cos(a),.18*sin(a)
        m.post((x,.91,z),(x,1.316,z),.024,INK,sides=4,caps=False)
    export(m)


def make():
    gate()
    bridge()
    waystone()


if __name__ == "__main__":
    make()
