"""Original masthead, inlaid controls, and HUD signs."""
from math import pi, sin, cos
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ink import Ink, arc, flow, taper, gradient
from gate import knot, GOLD, LIT
from reef import INK, SLATE, TEAL, JADE

FONT = Path(__file__).with_name('TidekeeperDisplay.ttf')


def title(words, caption=False):
    w, h = 660, 268 if caption else 200
    c = Ink(w,h,2)
    mask = Image.new('L', c.im.size)
    points = [(37,29,167), (183,13,187), (346,37,155), (485,54,146)]
    for key,(x,y,s) in zip(words,points):
        font = ImageFont.truetype(str(FONT),s*2)
        ImageDraw.Draw(mask).text((x*2,y*2),key,255,font=font,anchor='lt',stroke_width=2)
    pen = mask.filter(ImageFilter.MaxFilter(7))
    drop = Image.new('RGBA',c.im.size,'#0c2c4b')
    drop.putalpha(pen.filter(ImageFilter.GaussianBlur(6)).point(lambda p:p*.7))
    c.im.alpha_composite(drop,(0,10))
    c.im.paste('#104456',(0,9,*[t+ofs for t,ofs in zip(mask.size,(0,9))]),pen)
    c.im.paste('#fffdd0',(0,0,*mask.size),pen)
    tint = gradient(c.im.size,[(0,'#fffff4'),(.35,'#fffcd8'),(.62,'#ffe4a5'),(1,'#ffb444')])
    c.im.paste(tint,(0,0),mask)
    c.path(taper(flow((10,185),(140,193,253,152,302,163)), [0,4,2,0]),GOLD)
    c.path(taper(flow((341,180),(442,135,533,215,645,170)), [0,5,2,0]),GOLD)
    c.star(187,42,18,'#fff9ca')
    c.star(442,16,13,'#fff9ca')
    c.star(608,38,20,GOLD)
    c.dot(162,58,4,GOLD)
    c.dot(628,26,3,GOLD)
    if caption:
        letters = {
            'T': [[(0,0),(16,0)],[(8,0),(8,22)]],
            'I': [[(4,0),(12,0)],[(8,0),(8,22)],[(4,22),(12,22)]],
            'D': [[(1,0),(1,22),(6,22),*flow((6,22),(20,22,20,0,6,0)),(1,0)]],
            'E': [[(16,0),(2,0),(2,22),(16,22)],[(2,11),(13,11)]],
            'K': [[(1,0),(1,22)],[(16,0),(2,13)],[(7,8),(16,22)]],
            'P': [[(2,22),(2,0),(8,0),*flow((8,0),(19,0,19,12,8,12)),(2,12)]],
            'R': [[(2,22),(2,0),(8,0),*flow((8,0),(19,0,19,12,8,12)),(2,12)],[(8,12),(16,22)]],
        }
        for i,key in enumerate('TIDEKEEPER'):
            with c.at(166+i*34.8,214):
                for line in letters[key]:
                    c.line(line,'#fff7c9',2.7)
        for sign in (-1,1):
            with c.at(330,225,sign,1):
                c.path([(189,0),(198,-4),(207,0),(198,4)],GOLD)
                c.path(taper([(215,0),(253,0),(282,0)],[2,2,0]),GOLD)
    return c


def buttons():
    c = Ink(368,88,2)
    with c.at(184,44):
        for y in (3,0):
            with c.at(0,y):
                border = [(-180,0),(-153,-33),(153,-33),(180,0),(153,33),(-153,33)]
                c.path(border,'#8b5331' if y else '#ffd174','#153c56',2)
        c.shade([(-174,0),(-151,-29),(151,-29),(174,0),(151,29),(-151,29)],
                [(0,'#fff4a9'),(.14,'#ffe598'),(.81,'#ffbf61'),(1,'#f2a250')])
        c.line([(-149,28),(-172,0),(-149,-28),(149,-28),(172,0),(149,28),(-149,28)], '#fff8ce',2)
        for side in (-1,1):
            with c.at(0,0,side,1):
                c.line([(130,-20),(147,0),(130,20)],'#d88f41',1.6)
                c.line([(139,-20),(156,0),(139,20)],'#d88f41',1.6)
                c.star(126,0,11,'#d88f41')
                c.dot(160,0,2,'#fff8d2')
    c.save('ui/button')
    c = Ink(600,390,2)
    with c.at(300,195):
        b = [(-281,-132),(-254,-158),(-42,-158),(0,-182),(42,-158),(254,-158),
             (281,-132),(281,132),(254,158),(42,158),(0,182),(-42,158),(-254,158),(-281,132)]
        c.path(b,'#0c2948f8',GOLD,2)
        with c.at(0,0,.975,.96):
            c.path(b,None,'#226374',1.6)
        for side in (1,-1):
            with c.at(0,0,1,side):
                c.star(0,-158,13,LIT)
                c.line([(-139,-143),(-14,-143),(0,-135),(14,-143),(139,-143)],'#ce9757',1.7)
                c.star(-143,-143,6,GOLD)
                c.star(143,-143,6,GOLD)
                for i in (-1,1):
                    with c.at(0,0,i,1):
                        c.line([(267,103),(267,125),(244,143),(224,143)],JADE,2)
                        c.star(253,129,8,GOLD)
    c.save('ui/panel')


def symbols():
    for name in ('heart','sound','muted','pause','dash','arrow','gem','mouse','time','wave'):
        c = Ink(72,72,3)
        with c.at(36,36):
            if name=='heart':
                contour = flow((0,26),(-13,17,-35,-.5,-25,-18),
                               (-17,-31,-1,-24,0,-14),(6,-25,18,-31,26,-16),
                               (34,0,13,17,0,26))
                c.shade(contour,[(0,'#ffc69d'),(.48,'#ff7271'),(1,'#ec4d62')])
                c.path(contour,None,LIT,3.3)
                c.path(taper(flow((-19,-5),(-21,-11,-16,-17,-9,-16)), [1,5,1]),'#ffffff')
                c.star(9,2,6,'#fff9e5')
            if name in ('sound','muted'):
                c.path([(-24,-8),(-15,-8),(-2,-21),(-2,21),(-15,8),(-24,8)],LIT)
                if name=='sound':
                    c.line(arc(0,0,13,13,-.91,.91),LIT,4)
                    c.line(arc(0,0,24,24,-.91,.91),LIT,4)
                else:
                    c.line([(7,-9),(24,9)],LIT,4)
                    c.line([(7,9),(24,-9)],LIT,4)
            if name=='pause':
                for x in (-10,10):
                    c.rect((x-5,-17,x+5,17),LIT)
            if name=='dash':
                c.path([(-26,-17),(-6,-12),(13,0),(-5,12),(-26,17),(-13,0)],LIT)
                c.line([(0,-17),(22,0),(0,17)],JADE,5)
            if name=='arrow':
                c.path([(-22,-18),(24,0),(-22,18),(-11,0)],'#fff5ac','#854b33',2.7)
            if name=='gem':
                c.dot(0,0,22,'#fb9740',LIT,3)
                c.glow(0,-4,20,GOLD,.86)
                c.star(0,0,15,LIT)
            if name=='mouse':
                c.path(flow((-14,-6),(-14,-28,14,-28,14,-6),(14,6),
                            (14,28,-14,28,-14,6)),None,LIT,3)
                c.line([(-14,-5),(14,-5)],LIT,3)
                c.line([(0,-21),(0,-5)],LIT,3)
                c.dot(-6,-12,4,LIT)
            if name=='time':
                c.dot(0,3,20,None,LIT,3.6)
                c.line([(0,-11),(0,4),(9,10)],LIT,3.6)
                c.line([(0,-17),(0,-23)],LIT,4)
                c.line([(-8,-23),(8,-23)],LIT,4)
            if name=='wave':
                for i in range(3):
                    y = -14+14*i
                    c.line(flow((-24,y),(-7,y-16,6,y+16,24,y)),LIT,3)
        c.save('ui/'+name)


def vignette():
    c = Ink(640,360,1)
    yy,xx=np.mgrid[0:360,0:640]
    shade = .78*np.exp(-((xx-128)/210)**4-((yy-198)/178)**4)
    shade += np.clip((yy-270)*.007,0,.56)
    c.im.paste('#081c40',(0,0,640,360))
    c.im.putalpha(Image.fromarray((np.clip(shade,0,.88)*255).astype('uint8')))
    c.save('ui/vignette')


def build():
    title('汐光游记',True).save('ui/title')
    for key,words in [('pause_title','静听潮息'),('win','海月长明'),('loss','逆潮归途')]:
        title(words).save('ui/'+key)
    buttons()
    symbols()
    vignette()


if __name__=='__main__':
    build()
