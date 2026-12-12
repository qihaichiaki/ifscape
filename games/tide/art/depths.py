"""Undersea light, distant city and submerged aqueduct parallax tiles."""
from math import sin, cos, pi
from random import Random

import numpy as np
from PIL import Image

from ink import Ink, TAU, arc, flow, gradient, mix, taper


def water():
    w, h = 1440, 810
    rng = Random(196)
    c = Ink(w,h,2)
    c.im.paste(gradient(c.im.size, [(0,'#2999a9'), (.065,'#5ae2c8'), (.22,'#179aaa'),
                                   (.48,'#126293'),(.76,'#164678'),(1,'#142b5a')]))
    # The skylight is a broad, tilted fan cut by small waves on the surface.
    xx = np.linspace(0, w, c.im.width, dtype='float32')[None,:]
    yy = np.linspace(0, h, c.im.height, dtype='float32')[:,None]
    slope = (xx - 1040 + yy*.43)/(yy+300)
    light = .56*np.exp(-slope**2 * .59 - yy**2 / 240000)
    for _ in range(34):
        pos, width = rng.uniform(-2, 1.6), rng.uniform(.01,.17)
        beam = np.clip(1-abs((slope-pos)/width)**2,0,1)
        light += rng.uniform(.025,.17)*beam**.54 * np.maximum(0, 1-yy/rng.uniform(350,760))
    light += .14*np.exp(-((yy-68)/95)**2)
    light = np.clip(light,0,1)
    shafts = Image.new('RGBA', c.im.size, '#f1ffbd')
    shafts.putalpha(Image.fromarray((255*light).astype('uint8')))
    c.im.alpha_composite(shafts)
    # Water bands, hand-glints and refracted caustics
    waves = Ink(w,h,2)
    for i in range(4):
        line = []
        for x in range(-2,w+4,3):
            y = 110-19*i + 9*sin(x/84+i) + 3*sin(x/34+4*i) + 14*cos(x/138+i)
            line.append((x,y))
        waves.path([(0,0),*line,(w,0)], ['#3ec7b961','#22a7ae6e','#257aa582','#17558bb2'][i])
        waves.line(line, '#b1f8d77e',1.4)
    for _ in range(205):
        x, y = rng.uniform(-120,w), rng.uniform(19,118)
        a, b = rng.uniform(14,97),rng.uniform(2,4)
        waves.path(taper(flow((x,y), (x+.3*a,y+b,x+.72*a,y-2*b,x+a,y)),
                         [0,rng.uniform(.7,3),0]), rng.choice(['#bff4ccba','#fbffc8bd','#6bdcb5ac']))
    c.im.alpha_composite(waves.im)
    c.glow(1041,94,293,'#ffface',.61,.74,1.45)
    dust = Ink(w,h,2)
    for _ in range(830):
        x, y = rng.uniform(0,w),rng.uniform(125,h)
        dust.dot(x,y,rng.uniform(.3,1.3),rng.choice(['#e0ffda77','#7ceae689','#7ddae658']))
    for _ in range(54):
        x, y = rng.uniform(0,w),rng.uniform(120,.88*h)
        dust.star(x,y,rng.uniform(2,5),'#d2ffe6a2')
    c.im.alpha_composite(dust.im)
    c.save('world/light')


def whale(c, x, y, k):
    with c.at(x,y,k,angle=-.17):
        c.path(flow((0,0),(106,-4,197,-109,355,-75),(434,-60,449,-33,437,-12),
                    (419,41,277,56,202,33),(138,14,80,16,0,0)), '#319fac')
        c.path(flow((8,2),(-53,-53,-104,-37,-170,-88),(-149,-21,-88,7,-28,4),
                    (-88,15,-115,50,-170,62),(-94,72,-69,50,8,2)), '#319fac')
        c.path(flow((135,-31),(188,-34,180,-91,164,-92),(205,-93,210,-63,253,-72)),
               '#319fac')
        c.path(flow((393,-30),(287,-54,228,-22,164,-11),(280,-22,416,22,439,-15),
                    (399,45,268,39,209,27),(138,6,46,14,8,0),(85,1,179,-65,308,-60)),
               '#41acb4')
        c.path(flow((333,2),(300,44,204,69,176,112),(214,111,342,55,373,-1)), '#319fac')
        for i in range(3):
            c.line(flow((332+i*23,-52+i*10),(375,-35,406,-47,421,-23)), '#87e2cd',1.5)
        for i in range(7):
            c.dot(279+i*11,-39+6*sin(i),2+i*.32,'#95f4d8')
        c.dot(403,-21,4,'#caffe1')
        c.star(305,-26,14,'#bdfde6')
        for i in range(3):
            c.line(flow((260,-28+i*4),(20,-90-i*40,-33,113-i*27,-212,39-i*37)), '#8ce5dc',1.2)


def ridge(c, y, color, count, rng):
    line = [(i*c.w/count, y+rng.uniform(-16,16)) for i in range(count)]
    line.append((c.w,line[0][1]))
    c.path(line+[(c.w,c.h),(0,c.h)],color)


def tower(c, x, y, s, levels, shade, edge, light, caps=True, angle=0):
    with c.at(x, y, s, angle=angle):
        c.rect((-42, -10, 42, 24), shade)
        top = 0
        for floor in range(levels):
            a = 1 - floor*.105
            with c.at(0,top,a):
                c.rect((-37,-42,37,0),shade)
                for i in range(-2,3):
                    c.rect((i*14-3,-32,i*14+3,-18),light if (i+floor)%2 else edge)
                    c.line([(i*14,-32),(i*14,-14)],shade,1.4)
                c.rect((-43,-12,43,-9),edge)
                c.rect((-46,-7,46,-1),shade)
                c.rect((-43,-4,43,-2),edge)
                for sign in (1,-1):
                    with c.at(0,0,sign,1):
                        c.path(flow((0,-71),(19,-63,59,-35,77,-60),
                                    (70,-37,41,-34,0,-36)),shade)
                        c.line(flow((0,-66),(19,-57,56,-35,76,-58)),edge,3)
                        c.path([(16,-36),(41,-32),(28,-22)],shade)
                        if caps:
                            c.line([(68,-46),(68,-30)], shade,1.4)
                            c.dot(68,-29,3,light)
                c.rect((-2,-58,2,-34),shade)
            top -= 57*a
        if caps:
            c.path([(-7,top-11),(0,top-50),(7,top-11)],shade)
            c.dot(0,top-21,5,edge)


def cliff(c, x, y, w, h, shade, edge, rng):
    with c.at(x,y):
        c.path([(-w*.71,h),(-w*.59,h*.21),(-w*.5,2),(-w*.41,-6),
                (w*.31,-9),(w*.47,-3),(w*.49,h*.31),(w*.74,h)],shade)
        for i in range(4):
            a = rng.uniform(-.4,.3)*w
            c.path([(a,-3),(a+rng.uniform(.05,.12)*w,1),(a-.02*w,rng.uniform(.1,.7)*h)],edge)
        for i in range(11):
            c.dot((i*.086-.41)*w,rng.uniform(-11,-6),rng.uniform(.03,.1)*w,edge if i%4==0 else shade)


def bridge(c, x, y, n, span, h, color, edge, light):
    with c.at(x,y):
        for i in range(n):
            with c.at(i*span,0,span/100,h/160):
                c.path(flow((-5,160),(-5,0),(106,0),(106,160),(87,160),(87,57),
                            (87,4,13,4,13,57),(13,160)),color)
                c.line(flow((9,65),(9,0,91,0,91,65)),edge,2.2)
                c.rect((-9,-5,109,2),edge)
                c.rect((-14,2,14,11),color)
                for j in range(7):
                    c.rect((j*16-1,-13,j*16+1,-2),color)
                c.rect((-4,-14,105,-12),edge)
                c.rect((-3,-31,3,2),color)
                c.dot(0,-33,5,edge)
                c.path([(0,-40),(4,-31),(0,-28),(-4,-31)],light)


def distant():
    c = Ink(1920,720,2)
    rng = Random(790)
    whale(c,641,270,.57)
    whale(c,539,339,.25)
    for i in range(3):
        for x in range(90+i*50,1840,139):
            h = rng.uniform(105,211)+i*21
            y = 660-h
            shade = ['#44afbb','#3298ad','#227aa3'][i]
            edge = ['#6dc6bf','#45a5b4','#3093ae'][i]
            if rng.random() < .72:
                tower(c,x,y,rng.uniform(.27,.7),rng.randint(1,4),shade,edge,edge,False)
            cliff(c,x,y,rng.uniform(42,108),h+120,shade,edge,rng)
        ridge(c,506+34*i,shade,64,rng)
    tower(c,993,396,.91,4,'#2189a2','#359da8','#caefc9')
    cliff(c,990,418,137,262,'#2189a2','#309bae',rng)
    bridge(c,780,442,5,134,260,'#227da1','#379eb1','#a3f8d3')
    c.save('world/city')


def rope(c, a, b, dip, color, light):
    line = flow(a, (a[0]+(b[0]-a[0])*.28,a[1]+dip,b[0]-(b[0]-a[0])*.28,b[1]+dip,*b))
    c.line(line,color,2)
    for i in (4,10,16,20):
        x,y=line[i]
        c.line([(x,y),(x,y+20)],color,1.8)
        c.path([(x-4,y+17),(x,y+13),(x+4,y+17),(x+2,y+29),(x-2,y+29)],light)
        c.dot(x,y+31,1.4,color)
        c.glow(x,y+21,18,light,.48)


def ruins():
    c = Ink(1920,720,2)
    rng = Random(312)
    stone, edge, light = '#155784','#22729a','#afffdb'
    tower(c,399,501,1.08,2,stone,edge,light,True,-.12)
    cliff(c,398,514,173,260,stone,edge,rng)
    tower(c,1253,466,1.32,3,stone,edge,light)
    cliff(c,1242,478,162,311,stone,edge,rng)
    for x,y in ((140,542),(713,581),(865,535),(1386,582),(1664,504)):
        cliff(c,x,y,97,240,stone,edge,rng)
    bridge(c,220,569,3,145,180,stone,edge,light)
    bridge(c,1112,549,3,145,180,stone,edge,light)
    rope(c,(299,446),(140,447),80,stone,light)
    rope(c,(499,433),(690,508),82,stone,light)
    rope(c,(647,536),(879,452),91,stone,light)
    rope(c,(891,454),(1108,503),112,stone,light)
    rope(c,(1390,420),(1660,462),98,stone,light)
    for x,y in [(145,441),(693,495),(872,439),(1108,486),(1660,438)]:
        with c.at(x,y,rng.choice([1,.9]),angle=rng.uniform(-.17,.17)):
            c.rect((-19,0,19,220),stone)
            c.rect((-17,0,-10,114),edge)
            c.rect((-21,3,23,9),edge)
            c.rect((-25,-3,25,4),stone)
            c.path([(-30,0),(0,-12),(30,0)],edge)
            c.dot(0,-11,6,stone)
            c.path([(0,41),(5,47),(0,59),(-5,47)],light)
            c.glow(0,46,26,light,.55)
    ridge(c,613,'#154678',31,rng)
    c.save('world/ruins')


def build():
    water()
    distant()
    ruins()


if __name__ == '__main__':
    build()
