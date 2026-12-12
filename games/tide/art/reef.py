"""Near reefs, coral branches, fronds and gold-inlaid stone obstacles."""
from random import Random
from math import sin, cos, pi

from ink import Ink, TAU, arc, flow, mix, taper

INK = '#101e48'
SLATE = '#153961'
TEAL = '#1a788f'
JADE = '#36beb3'
SHELL = '#ff9653'
PINK = '#f75365'


def frond(c, x, y, s, a, col, tip, rng, leaves=10):
    with c.at(x,y,s,angle=a):
        l = 99
        line = flow((0,0),(-13,-34,26,-39,5,-l),steps=leaves)
        c.path(taper(line,[6,4,2]),col)
        for i in range(1,leaves):
            xx,yy=line[i]
            for side in (1,-1):
                k = rng.uniform(.68,1.17)*(1-.53*i/leaves)
                with c.at(xx,yy,side*k,k,angle=rng.uniform(-.24,.24)):
                    leaf = flow((-1,0),(0,-17,13,-9,25,-31),
                                (26,-11,11,-3,-1,0))
                    color = mix(col,tip,(i/leaves)*rng.uniform(.5,1))
                    c.path(leaf,color)
                    c.line(flow((2,-3),(12,-8,18,-8,24,-27)),col,1.1)
        c.path(flow((5,-l),(2,-l-3,-1,-l-15,10,-l-21),(9,-l-8,16,-l-6,5,-l)), tip)


def kelp(c, x, y, s, col, tip, rng, a=0, n=6):
    with c.at(x,y,s,angle=a):
        for i in range(n):
            k = i-(n-1)/2
            with c.at(k*3,0,rng.uniform(.47,1),angle=k*.25):
                path = flow((0,1),(12*k,-35,-9*k,-76,17*k,-101))
                c.path(taper(path,[10,18,11,14,0]),mix(col,tip,rng.uniform(.08,.96)))
                c.path(taper(path,[2,1,0]),col)


def coral(c,x,y,s,col,tip,rng,a=0):
    def fork(depth,k):
        p = flow((0,0),(7,-7,-8,-16,0,-23))
        color = mix(col,tip,(4-depth)*.22)
        c.path(taper(p,[10,7,6]),color)
        c.dot(0,0,4.9,color)
        if depth<1:
            c.dot(0,-23,4.4,tip)
            c.dot(-1,-24,1.6,'#ffd893')
            return
        for j in (1,-1):
            with c.at(0,-22,rng.uniform(.72,.96),angle=j*rng.uniform(.22,.8)+k):
                fork(depth-1,k*.44)
    with c.at(x,y,s,angle=a):
        fork(4,0)


def bells(c, x, y, s, color, highlight, rng):
    with c.at(x,y,s):
        for i in range(6):
            with c.at(0,0,rng.uniform(.5,1),angle=(i-2.5)*.32):
                c.line(flow((0,0),(4,-14,-2,-29,0,-36)),color,2)
                c.path(flow((0,-32),(-14,-56,-4,-56,0,-57),(6,-56,12,-49,0,-32)),color)
                c.dot(-1,-53,3.5,highlight)
                c.dot(3,-47,2,highlight)
                c.glow(1,-52,18,color,.37)


def spar(c, x, y, s, angle, face, side, top):
    with c.at(x,y,s,angle=angle):
        c.path([(-24,0),(-20,-41),(-7,-66),(17,-75),(31,-44),(39,0)],side)
        c.path([(-24,0),(-12,-43),(17,-75),(10,-21),(-6,0)],face)
        c.path([(-7,-66),(17,-75),(3,-53),(-20,-42)],top)
        c.path([(-11,-38),(-6,-40),(-12,-15),(-18,-6)],side)


def floor():
    c = Ink(1536,720,2)
    rng = Random(731)
    rock = [(i*8,653+14*sin(i*pi/12)+8*sin(i*pi/32)+4*sin(i*pi/6)) for i in range(193)]
    c.path(rock+[(1536,720),(0,720)],'#103364')
    for x,y in rock[6:-6:4]:
        with c.at(x,y,rng.uniform(.29,.68)):
            kelp(c,0,-11,1,'#163d73','#158296',rng)
            spar(c,0,25,1,rng.uniform(-.44,.44),'#195489',SLATE,TEAL)
    for x,y in rock[10:-10:9]:
        frond(c,x,y,rng.uniform(.41,.8),rng.uniform(-.98,.98),SLATE,JADE,rng)
        if rng.random()<.5:
            coral(c,x+21,y+18,rng.uniform(.55,.97),'#9b4768','#f48276',rng,.2)
        else:
            bells(c,x+13,y+7,rng.uniform(.47,.83),JADE,'#e2fecd',rng)
        kelp(c,x+18,y+29,.63,SLATE,TEAL,rng)
    for x,y in rock[8:-8:6]:
        spar(c,x,y+60,rng.uniform(.46,1.11),rng.uniform(-.61,.61),
             '#193962',INK,'#215a76')
        if rng.random()<.5:
            kelp(c,x-10,y+70,1.09,INK,'#0a4b66',rng)
    edge = [(x,y+41+11*cos(x*pi/128)) for x,y in rock]
    c.path(edge+[(1536,720),(0,720)],INK)
    for x,y in edge[6:-6:3]:
        kelp(c,x,y+12,.62,INK,'#144460',rng)
    for x,y in edge[6:-6:13]:
        coral(c,x+13,y+12,rng.uniform(.41,.8),'#742e65','#ed606f',rng)
        bells(c,x-8,y+7,.67, PINK, '#ffcc87',rng)
    for x in (110,185,416,877,973,1305,1411):
        kelp(c,x,-6,rng.uniform(.44,.85),'#185276',TEAL,rng,pi)
    c.save('world/reef')


def frame():
    c = Ink(1280,720,2)
    rng = Random(64)
    for side in (-1,1):
        with c.at(0 if side==1 else 1280,0,side,1):
            c.path(flow((0,0),(172,0),(85,61,12,99,0,290)),INK)
            kelp(c,26,24,2.5,INK,TEAL,rng,2.88)
            frond(c,51,-12,1.88,2.63,INK,JADE,rng)
            frond(c,18,3,1.99,1.87,INK,TEAL,rng)
            for x in range(22,341,43):
                frond(c,x,-9,rng.uniform(.31,.79),rng.uniform(1.6,2.71),INK,TEAL,rng)
                kelp(c,x,-9,rng.uniform(.22,.55),INK,TEAL,rng,pi-.17)
            c.path(flow((0,268),(6,621,155,644,478,720),(0,720)),INK)
            for j in range(3):
                spar(c,j*60,689,2,-.15+j*.42,'#104975',SLATE,TEAL)
            for x in (15,56,109,224):
                frond(c,x,667+x*.27,rng.uniform(1.3,2.2),rng.uniform(.14,1.42),
                      '#132f56','#419d92',rng)
            kelp(c,64,631,1.95,INK,'#138196',rng,-.23)
            coral(c,64,637,2.17 if side==-1 else 1.68, '#b83359','#ff9469',rng,.44)
            coral(c,263,726,1.42,'#a6325e','#f76d77',rng,.29)
            for j in range(6):
                x=j*50
                kelp(c,x,739,1.51,INK,TEAL,rng,.27)
                bells(c,x,653+x*.21,rng.uniform(.73,1.38),
                      [SHELL,JADE,JADE,PINK][j%4],'#fff69a',rng)
            for x in range(0,417,44):
                frond(c,x,754,1.64-x*.002,-.52+x*.004,INK,'#11616d',rng)
    c.save('world/frame')


def pillar():
    c = Ink(192,560,2)
    rng = Random(847)
    # Width 112 and top at 65 match the obstacle collider.
    with c.at(96,65):
        c.rect((-54,8,54,504),INK)
        c.shade([(-50,15),(48,15),(48,502),(-50,502)],
                [(0,'#215c78'),(.17,SLATE),(.55,'#143256'),(1,INK)],True)
        c.rect((-46,28,-41,501),'#1f526b')
        c.rect((21,28,27,501),'#101e43')
        c.rect((40,28,43,501),'#0b2047')
        for i in range(4):
            with c.at(0,110+132*i):
                c.line([(-53,47),(-25,49),(-22,53),(53,48)],INK,5)
                c.line([(-50,50),(-32,52),(-20,55),(50,51)],SLATE,2)
                for _ in range(12):
                    x,y=rng.uniform(-44,44),rng.uniform(-44,39)
                    c.path([(x,y),(x+rng.uniform(1,8),y-1),(x-2,y+rng.uniform(2,9))],
                           rng.choice([INK,'#19415f']))
                if i%2:
                    c.line([(-10,51),(-4,41),(-7,28),(7,13),(10,-2)],INK,3)
                    c.line([(-6,28),(-21,14),(-22,11)],INK,2)
                    frond(c,-46,65,.43,-.55, SLATE, TEAL,rng)
                    continue
                c.path([(0,-25),(20,0),(0,25),(-20,0)],'#112949','#b38542',2)
                c.path([(0,-10),(8,0),(0,10),(-8,0)],'#39c9bc')
                c.glow(0,0,38,'#44f6c8',.53)
                c.star(-2,-2,7,'#fcffcc')
                for side in (-1,1):
                    with c.at(0,0,side,1):
                        c.line([(14,-27),(29,-6),(29,3),(14,29)],TEAL,2)
                        c.dot(0,35*side,2,'#c79655')
        for side in (1,-1):
            with c.at(0,0,side,1):
                c.path([(-66,2),(66,2),(54,25),(-54,25)],SLATE)
                c.rect((-61,26,61,33),INK)
                c.rect((-56,34,56,36),'#ddad61')
                c.rect((-56,37,56,41),'#9a714c')
                c.path([(-65,-4),(-48,-8),(48,-8),(65,-4),(66,3),(-66,3)],INK)
                c.line([(-64,-3),(-51,-6),(53,-6),(64,-3)],TEAL,4)
                c.line([(-61,8),(60,8)],'#285775',2)
                c.line([(-57,16),(57,16)], '#cb9a59', 2)
                for i in range(6):
                    x=20*i-50
                    c.path([(x-6,16),(x,10),(x+6,16),(x,22)],'#e3c186')
        kelp(c,-24,-4,.44, SLATE,JADE,rng,-.14)
        frond(c,-37,2,.46,-.86, SLATE,JADE,rng)
        coral(c,22,-7,.63,'#a7315f','#ff975b',rng,.39)
        bells(c,37,-4,.42,JADE,'#fff8af',rng)
        kelp(c,47,-2,.34,TEAL,JADE,rng)
        frond(c,53,6,.68,2.8,TEAL,JADE,rng)
        kelp(c,-53,14,.43,SLATE,TEAL,rng,-2.62)
        for y in range(151,542,109):
            kelp(c,56,y,.39,INK,TEAL,rng,.11)
            coral(c,-50,y+35,.37,'#8e3c67','#ee757e',rng,-.39)
    c.save('world/column')


def build():
    floor()
    frame()
    pillar()


if __name__ == '__main__':
    build()
