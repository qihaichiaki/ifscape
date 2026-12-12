"""One ceremonial instrument per direction, with replaceable cloth and moving parts."""

from io import BytesIO
from math import cos, pi, sin, tau
from PIL import Image, ImageDraw

from architecture import (BAN, BRIGHT, CLOTH, COBALT, GOLD, INK, JADE, PAPER,
                          RED, TILE, WOOD, curve_roof, lantern)
from gltf import export
from layout import BELLS
from mesh import FRONT, UP, Mesh, add, tint

ROTOR_CENTER = (0, 5.21, .86)
BELL_CENTER = (0, 3.15, .07)


def pennant(land):
    """Paint an original wind sigil in UV space on each fabric panel."""
    img = Image.new("RGB",(256,512),"#"+land.cloth)
    draw = ImageDraw.Draw(img)
    gold = "#"+land.gold
    cream = "#fff2c2"
    shadow = "#"+tint(land.cloth,.85)
    for i in range(0,512,62):
        for j in range(-36,293,72):
            x=j+((i//62)%2)*36
            for r in (9,17,25):
                draw.arc((x-r,i-r,x+r,i+r),183,358,shadow,width=3)
    for x in (11,241):
        draw.line((x,6,x,508),fill=cream,width=5)
    for y in (12,489):
        draw.line((0,y,255,y),fill=cream,width=6)
    for y in (32,471):
        draw.line((0,y,255,y),fill=gold,width=9)
    draw.polygon(((128,86),(226,215),(128,344),(30,215)),fill=gold,outline=cream,width=5)
    draw.ellipse((55,142,201,288),fill="#"+land.cloth,outline=cream,width=4)
    if land.note==1:
        # Radial maple leaf.
        for i in range(5):
            a=i*tau/5
            x,z=sin(a),-cos(a)
            draw.polygon([(128+x*r-z*w,215+z*r+x*w) for r,w in [(0,0),(27,-16),(61,0),(27,16)]],fill=cream)
        draw.line((128,215,128,275),fill=cream,width=7)
    elif land.note==2:
        for i in range(6):
            a=i*tau/6
            x,z=sin(a),cos(a)
            draw.line((128,215,128+56*x,215+56*z),fill=cream,width=8)
            for sign in (-1,1):
                draw.line((128+31*x,215+31*z,128+46*x-18*z*sign,215+46*z+18*x*sign),fill=cream,width=6)
    else:
        for dy in (0,21,42):
            pts = [(x,187+dy+13*sin(tau*x/106)) for x in range(78,179)]
            draw.line(pts,fill=cream,width=8)
    for i in range(land.note):
        x=128+31*(i-(land.note-1)/2)
        draw.polygon(((x,380),(x+10,397),(x,414),(x-10,397)),fill=cream)
    buf=BytesIO()
    img.save(buf,format="PNG")
    return buf.getvalue()


def fabric(m, side):
    m.mat="brocade"
    rows=[(0,.26,0),(.175,.3,.05),(.37,.32,-.016),(.63,.41,.113),(.81,.53,.187),(1,.66,.271)]
    for (t,u,v),(t2,u2,v2) in zip(rows,rows[1:]):
        x,x2=side*(1.11+u),side*(1.11+u2)
        y,y2=3.157-t*1.615,3.157-t2*1.615
        pts=[(x-.366,y,v),(x2-.366,y2,v2),(x2+.366,y2,v2),(x+.366,y,v)]
        uv=[(0,t),(0,t2),(1,t2),(1,t)]
        m.face(pts,"ffffff",uv=uv)
        m.face(pts,"ffffff",uv=uv,reverse=True)
    m.mat="clay"


def tower(land):
    m=Mesh("tower_"+land.id)
    m.lathe((0,0,0),[(-.104,1.257),(.13,1.257,COBALT),(.195,1.138,"726174"),(.33,1.092,TILE),
                     (.389,1.121,GOLD),(.45,1.03,JADE),(.511,.969,INK)],INK,10)
    m.post((0,.51,0),(0,.571,0),.788,land.cloth,sides=12)
    for side in (-1,1):
        x = .856*side
        m.lathe((x,0,0),[(.396,.239),(.696,.251,TILE),(.763,.266,BRIGHT),(.896,.184,WOOD),
                         (2.616,.155,land.cloth),(2.726,.177,BRIGHT),(2.867,.233,WOOD),(3.256,.251,INK)],
                WOOD,8)
        m.beam((x,1.21,0),(x,-.018,side*.635),.121,RED)
        m.beam((x,2.636,0),(x*.465,3.276,0),.121,WOOD)
        m.post((x,3.17,0),(side*1.852,3.17,0),.055,BRIGHT,sides=6)
        lantern(m,x,2.98,.247,land.cloth,.527)
        fabric(m,side)
    m.box((0,3.246,0),(2.75,.241,.516),WOOD)
    m.box((0,3.351,0),(3.057,.082,.614),GOLD)
    curve_roof(m,3.33,2.063,.978,.863)
    m.box((0,4.54,0),(.225,1.344,.225),WOOD)
    m.post((0,5.21,-.435),(0,5.21,.76),.131,GOLD,sides=8)
    for side in (-1,1):
        m.beam((side*.738,4.196,0),(0,5.21,0),.092,land.cloth)
    export(m,materials={"brocade":{"texture":pennant(land),"roughness":.94}})


def bell():
    m=Mesh("bronze_bell")
    m.mat="brass"
    m.hoop((0,-.156,0),FRONT,.102,.042,BRIGHT,12,5)
    m.lathe((0,0,0),[
        (-1.327,.53),(-1.415,.614,INK),(-1.415,.677,GOLD),(-1.347,.718,BRIGHT),
        (-1.279,.658,BAN),(-1.232,.562,WOOD),(-1.166,.512,BRIGHT),(-1.118,.513,GOLD),
        (-.67,.478,"b96d2c"),(-.607,.478,BRIGHT),(-.554,.462,GOLD),(-.401,.377,"e19137"),
        (-.325,.255,GOLD),(-.301,.119,BRIGHT),(-.236,.11,GOLD)
    ],GOLD,14,caps=False)
    for i in range(12):
        a=i*tau/12
        m.oval((.495*sin(a),-.817,.495*cos(a)),(.05,.096,.05),GOLD,5,3)
    m.mat="clay"
    m.post((0,-1.573,0),(0,-.682,0),.035,WOOD,sides=6)
    m.oval((0,-1.56,0),(.137,.17,.137),CLOTH,7,4)
    m.post((0,-1.966,0),(0,-1.705,0),.071,CLOTH,.024,7)
    export(m)


def vanes(land):
    m=Mesh("vanes_"+land.id)
    m.post((0,0,-.248),(0,0,.115),.245,INK,.201,10)
    m.post((0,0,.115),(0,0,.176),.167,BRIGHT,.1,9)
    for i in range(6):
        a=i*tau/6
        def point(u,v,w):
            return (cos(a)*u - sin(a)*v, sin(a)*u + cos(a)*v, w)
        m.beam(point(.087,0,0),point(1.241,0,0),.049,GOLD)
        p0,p1,p2,p3 = (point(.336,.014,.029),point(1.185,.014,.029),
                       point(1.06,.453,-.044),point(.536,.257,-.035))
        for back in [False,True]:
            m.quad(p0,p1,p2,p3,land.cloth,reverse=back)
            m.face((p0,p3,point(.424,.037,-.164)),land.gold,reverse=back)
            m.quad(p1,point(1.251,.043,.025),point(1.128,.432,-.042),p2,PAPER,reverse=back)
    export(m)


def feather():
    m=Mesh("feather")
    m.post((-.173,-.428,0),(.187,.392,0),.023,GOLD,.008,6)
    for i in range(6):
        t=i/6
        x,y=-.108+t*.273,-.283+t*.621
        for s in (-1,1):
            w = (.104+.049*sin(t*pi))*s
            points=[(x,y,.006),(x+w,y+.11-.03*s,.019),
                    (x+.05+w*.85,y+.202-.03*s,.061),(x+.053,y+.115,.007)]
            m.mat="glow" if s>0 else "clay"
            m.face(points,PAPER if s>0 else GOLD)
            m.face(points,PAPER if s>0 else GOLD,reverse=True)
    m.mat="brass"
    m.hoop((-.131,-.329,0),FRONT,.059,.016,BRIGHT,8,4)
    export(m)


def halo():
    m=Mesh("halo")
    m.mat="glow"
    m.hoop((0,0,0),UP,1.442,.023,BRIGHT,32,4)
    for i in range(8):
        x,z=1.442*sin(i*tau/8),1.442*cos(i*tau/8)
        m.lathe((x,0,z),[(-.054,0),(0,.061),(.169,0)],PAPER,4)
    export(m)


def make():
    for land in BELLS:
        tower(land)
        vanes(land)
    bell()
    feather()
    halo()


if __name__ == "__main__":
    make()
