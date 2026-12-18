"""The moon gate, rotating halo and burst particles."""
from random import Random

from ink import Ink, TAU, arc, flow, taper
from reef import frond, coral, kelp, bells, INK, TEAL, JADE, SLATE

GOLD = '#ffca67'
LIT = '#fff8be'
BRASS = '#aa7545'


def knot(c, x, y, s=1):
    with c.at(x,y,s):
        c.line([(0,0),(0,88)],GOLD,2)
        c.dot(0,4,5,GOLD)
        c.path([(0,11),(9,23),(0,38),(-9,23)],BRASS,GOLD,2)
        c.star(0,22,8,LIT)
        c.dot(0,43,4,GOLD)
        c.path(flow((0,45),(-13,55,-1,75,-13,84),(4,80,16,73,6,51)), '#dd515f')
        c.path(taper(flow((0,43),(2,56,10,54,-9,80)),[1,5,0]), '#ff8862')
        c.rect((-6,49,6,53),GOLD)


def moon():
    c = Ink(420,640,2)
    rng = Random(77)
    with c.at(210,200):
        for sign in (-1,1):
            with c.at(0,0,sign,1):
                c.rect((74,103,121,460),INK)
                c.rect((79,105,112,460),SLATE)
                c.rect((83,107,87,460),TEAL)
                c.rect((66,119,127,138),SLATE)
                c.rect((70,136,126,142),BRASS)
                c.rect((70,136,126,138),GOLD)
                c.path([(99,151),(110,176),(99,201),(88,176)],INK,BRASS,2)
                c.star(99,176,10,JADE)
                for i in range(3):
                    with c.at(97,204+i*85):
                        c.line([(-21,18),(-4,16),(0,20),(23,19)],INK,4)
                        c.line([(1,17),(10,0),(4,-11)],INK,3)
                        kelp(c,16,20,.59,INK,JADE,rng,.67)
                        frond(c,-16,32,.44,-.63,TEAL,JADE,rng)
                c.path([(53,168),(72,158),(132,157),(144,168)],INK)
                c.path([(131,189),(155,193),(131,164)],SLATE)
                knot(c,150,195,.73)
                c.path(flow((103,109),(116,84,152,89,172,60),
                            (172,104,156,108,114,130)),INK)
                c.line(flow((115,116),(128,101,152,110,168,78)),GOLD,3)
                coral(c,135,101,.58,'#ad436d','#ff9875',rng,.69)
                frond(c,148,97,.51,1.04,SLATE,JADE,rng)
                bells(c,120,208,.58,JADE,'#e4ffdf',rng)
        c.dot(0,0,161,INK)
        c.dot(0,0,155,SLATE,TEAL,3)
        c.dot(0,0,149,TEAL,BRASS,3)
        c.dot(0,0,144,SLATE,GOLD,3)
        c.dot(0,0,138,INK)
        c.dot(0,0,120,SLATE,BRASS,3)
        c.dot(0,0,113,'#091b43d8',GOLD,2)
        c.dot(0,0,106,None,TEAL,2)
        c.dot(0,0,93,None,'#3182a7b7',1)
        for i in range(48):
            with c.at(0,0,1,angle=i*TAU/48):
                c.path([(0,-137),(7,-130),(0,-123),(-7,-130)],BRASS if i%3 else JADE)
                c.star(0,-130,5,LIT if i%3==0 else INK)
                if i%6==0:
                    c.path([(0,-172),(12,-153),(0,-134),(-12,-153)],SLATE,BRASS,2)
                    c.star(0,-153,10,GOLD)
                else:
                    c.dot(0,-151,1.5,JADE)
        for i in (-1,1):
            with c.at(0,0,i,1):
                c.path(flow((111,-123),(128,-95,174,-110,190,-143),
                            (195,-113,177,-74,132,-63)),INK)
                c.path(taper(flow((115,-111),(128,-89,171,-96,188,-137)),[0,6,2]),GOLD)
                c.line(flow((132,-85),(147,-85,167,-86,181,-109)),TEAL,2)
                knot(c,176,-90,.83)
                c.path([(157,-24),(177,-1),(157,24),(139,0)],SLATE,BRASS,2)
                c.star(157,0,13,GOLD)
        for i in (-1,0,1):
            with c.at(0,0,1,angle=i*.45):
                c.dot(0,-145,23,INK,BRASS,3)
                c.dot(0,-145,16,SLATE,GOLD,1.5)
                c.dot(0,-145,11,INK)
                c.star(0,-145,8,TEAL)
        c.dot(0,0,44,INK,TEAL,3)
        c.dot(0,0,36,SLATE,BRASS,2)
        c.line([(0,-24),(18,0),(0,24),(-18,0),(0,-24)],GOLD,2)
        c.star(0,0,15,JADE)
        c.glow(0,0,44,JADE,.5)
    c.save('world/gate')


def halo():
    c = Ink(320,320,2)
    with c.at(160,160):
        c.glow(0,0,160,'#c0ffce',.73,1,1.12)
        c.dot(0,0,113,'#2dc0c6f0',LIT,4)
        c.glow(0,0,103,'#fffccc',.95,1,1.2)
        c.line(arc(0,0,96), '#beffbb',2)
        for j in range(9):
            with c.at(0,0,1,angle=j*TAU/9):
                c.path(taper(flow((0,-107),(116,-56,4,23,-4,23)),[1,10,1]),'#bbffda99')
                c.star(0,-98,11,LIT)
                c.dot(0,-85,2,LIT)
        c.dot(0,0,74,None,'#dfffd6aa',1)
        c.glow(0,0,111,LIT,.9,1,1)
        c.star(0,0,44,'#ffffff')
        c.star(0,0,19,'#ffec81')
        for j in range(4):
            with c.at(0,0,1,angle=j*TAU*.25):
                c.line(arc(0,0,123,123,.1,1.3),LIT,3)
                c.star(129,0,13,'#fffbe0')
                c.glow(129,0,23,'#ffe772',.76)
    c.save('world/portal')


def particles():
    c = Ink(64,64,2)
    c.dot(32,32,23,'#8bebf333','#baf7ed9e',1.5)
    c.path(taper(arc(32,32,19,19,3.36,4.21),[1,4,5,0]),'#ffffff')
    c.path(taper(arc(32,32,21,21,.21,1.67),[0,3,4,1]),'#dfffeecc')
    c.dot(34,12,2.8,'#ffffff')
    c.dot(46,37,1.6,'#ffffff')
    c.save('world/bubble')
    c = Ink(64,64,2)
    c.glow(32,32,32,'#ffffff',.55)
    c.star(32,32,26,'#ffffff')
    c.save('world/star')
    c = Ink(256,256,1)
    c.glow(128,128,128,'#ffffff',.92,1,1.66)
    c.save('world/bloom')
    c = Ink(192,192,2)
    c.glow(96,96,95,'#ffdc68',.91,.19,1.25)
    c.path(taper(flow((4,95),(80,111,104,74,187,98)),[0,2,7,1]),'#fffdd0')
    c.path(taper(flow((37,115),(91,114,132,85,169,106)),[0,2.5,4,0]),'#ffdc83')
    c.path(taper(flow((47,83),(101,94,124,66,155,87)),[0,2,3,0]),'#fff7af')
    c.save('world/streak')
    c = Ink(96,96,2)
    c.glow(48,48,48,'#ffb12b',.81)
    c.dot(48,48,21,'#f79f23',LIT,2)
    c.dot(48,48,17,'#ffcd44','#ff853a',2)
    c.star(48,48,14,LIT)
    c.save('world/sigil')


def build():
    moon()
    halo()
    particles()


if __name__ == '__main__':
    build()
