"""Character poses, luminous hazards, schools and collectible atlases."""
from math import sin, cos, pi
from random import Random

from ink import Ink, TAU, arc, flow, taper, sheet, mix, save

WHITE = '#fff9da'
SUN = '#ffce53'
ORANGE = '#ff8737'
RUST = '#d45433'
TEAL = '#123c51'


def ray(t=0.5):
    """The swallow ray's wing, ribbons, clasper and bell each have their own phase."""
    c = Ink(860, 560, 2)
    up, down = sin(t)*31, cos(t+.25)*36
    tip, swish = sin(t+.65)*52, sin(t-.8)*22
    # Sweeping far wing
    far = flow((442,256), (447,155,387,58+up,327,49+up),
               (414,9+up,558,68+up*.7,604,144), (618,165,653,169,680,175),
               (683,215,550,223,442,256))
    c.shade(far, [(0,'#fff9ae'), (.34,'#ffc457'), (.8,'#ef672e'), (1,'#b33730')])
    c.path(flow((333,49+up), (418,14+up,560,79,606,155), (493,51,388,51+up,333,49+up)),
           '#fffcd3')
    c.path(taper(flow((371,56+up), (433,38+up,519,88+up*.7,584,180)), [1,9,2]), '#ffe880')
    c.path(taper(flow((392,68+up), (471,67+up,500,114,535,189)), [2,15,2]), '#f6762f')
    for i in range(6):
        c.dot(425+i*22, 81+up*(1-i*.12)+i*i*2.2, 3+i*.5, WHITE)
    # Golden trailing ribbons
    tail = flow((510,243), (342,366+swish,207,111+tip,40,213+tip),
                (100,150+tip,208,166+tip,298,192+swish), (390,222,401,190,506,204))
    c.shade(tail, [(0,'#ff8855'),(.33,'#fff0a4'),(.72,'#f77f2f'),(1,'#cd4428')], True)
    c.path(taper(flow((35,219+tip), (201,117+tip,301,284+swish,449,218)),
                 [0,3,5,10]), WHITE)
    c.path(taper(flow((487,252), (326,361+swish,179,164-tip*.45,53,334-tip*.55)),
                 [28,21,12,4,0]), '#ffbb40')
    c.path(taper(flow((446,272), (296,324+swish,132,212-tip*.44,56,332-tip*.55)),
                 [3,6,4,0]), '#fffac8')
    c.line(flow((438,254), (304,418+swish,119,264-tip*.5,52,372-tip*.55)), SUN, 3)
    c.star(52,372-tip*.55,14, WHITE)
    for i in (0,1,2):
        c.dot(66+i*24,355-tip*.55-15*i+i*i*5,3+i, WHITE)
    # Curled lobes
    lobe = flow((672,204), (746,175,774,110+swish,739,129+swish),
                (786,81+swish,806,135+swish,764,207), (741,228,701,225,672,204))
    c.shade(lobe, [(0,WHITE),(.38,'#ffb13c'),(1,'#df5922')])
    # Body, belly and sun-spots
    body = flow((356,238), (413,206,477,159,606,152), (707,142,778,173,804,219),
                (829,260,809,308,734,331), (648,366,529,351,464,311),
                (421,287,398,245,356,238))
    c.shade(body,[(0,'#fff3aa'), (.13,'#ffcb49'), (.64,'#ff9334'), (1,'#ed5134')])
    c.path(taper(flow((362,236),(490,168,632,126,752,177)), [0,9,9,0]), WHITE)
    c.path(flow((378,242),(460,181,512,187,529,166),
                (515,211,454,194,431,256)), '#f67834')
    c.path(flow((432,190),(411,182,405,123+swish*.6,451,132+swish*.6),
                (436,135,447,172,490,175)), '#ffb33f')
    c.path(flow((462,212),(516,213,567,176,578,168),(556,219,532,235,462,254)),
           '#ffad30')
    for x,y,r in [(479,211,8),(505,200,6),(531,192,4),(545,217,8),(566,207,5),
                  (590,190,4),(618,181,4),(641,174,3),(758,207,4),(772,218,3)]:
        c.dot(x,y,r,WHITE)
    belly = flow((399,247), (514,255,549,272,618,278), (702,286,782,278,811,244),
                 (818,282,796,312,734,331), (636,370,517,346,462,309),
                 (425,285,412,259,399,247))
    c.shade(belly, [(0,'#ffdc89'),(.22,'#fffbe0'),(.74,'#fff3ca'),(1,'#ffba8b')])
    c.path(taper(flow((645,349),(732,343,794,307,807,271)),[0,7,0]), '#fffed8')
    # Near lobe, smile and freckles
    horn = flow((740,230), (799,204,828,133-swish*.6,804,132-swish*.6),
                (838,117-swish*.6,846,184-swish*.6,807,241), (780,264,759,253,740,230))
    c.shade(horn,[(0,'#ffeb8b'),(.45,'#ffb937'),(.8,'#ff8334'),(1,'#ff9b31')])
    c.path(taper(flow((807,131-swish*.6),(829,117-swish*.6,845,182,792,247)),[0,8,5,0]),
           '#fffbd4')
    c.path(taper(flow((743,275),(758,295,782,288,787,278)),[3,5,3]), '#993324')
    c.path(taper(flow((607,299),(628,312,634,312,639,311)),[5,4,0]), '#fb976e')
    c.path(taper(flow((615,308),(628,318,632,317,636,317)),[3,3,0]), '#fb976e')
    for x,y,r in [(660,270,3),(642,262,2),(652,263,3),(670,263,2)]:
        c.dot(x,y,r,'#ea6f40')
    c.glow(650,278,46,'#ff775e',.92,.47,1.2)
    # Large glossy eye with a turquoise lower iris
    with c.at(695,232,1,1,-.11):
        blink = max(.07, 1-max(0,1-abs(t-4.71)/.23))
        with c.at(0,0,1,blink):
            c.path(arc(2,3,31,31), '#ffefb5')
            c.path(arc(0,0,30,31), '#963d30')
            c.path(arc(0,2,26,28), '#1b2543')
            c.path(flow((-20,13),(-6,28,17,17,22,9),(14,33,-11,37,-20,13)), '#43d6c2')
            if blink>.5:
                c.dot(10,-8,10,'white')
                c.dot(-7,-17,3,'#fffbcc')
                c.dot(-16,12,4,'#ffe191')
                c.dot(7,21,2,'#d9fff9')
        c.path(taper(flow((-31,-35),(-26,-43,-15,-44,-6,-43)), [2,6,1]), '#c55228')
    # The near wing sweeps across the body
    wing = flow((550,248), (478,224,400,237,309,315+down*.32),
                (256,358+down,227,422+down,174,454+down),
                (239,488+down,358,459+down,454,397+down*.65),
                (512,360+down*.3,560,319,577,283))
    c.shade(wing,[(0,'#ff9932'),(.22,'#ffb339'),(.54,'#ff9935'),(.82,'#ff7140'),(1,'#ffad58')])
    c.path(flow((174,454+down), (236,454+down,396,421+down,499,349+down*.48),
                (456,411+down*.65,283,501+down,174,454+down)), '#fff3ba')
    c.path(taper(flow((182,453+down),(265,450+down,388,390+down,482,322+down*.24)),[1,6,5,0]),
           '#fff5be')
    c.path(taper(flow((190,452+down),(284,409+down,335,295+down*.5,508,259)),[0,29,10,0]),
           '#ffef94')
    c.path(taper(flow((202,446+down),(323,369+down,336,303+down*.45,505,259)),[0,8,4,0]),
           '#fffbd4')
    c.path(taper(flow((260,421+down),(319,360+down,410,323+down*.4,471,299)),[1,12,1]),
           '#ffce51')
    c.path(taper(flow((259,395+down),(361,269+down*.25,447,234,533,250)),[0,6,9,1]),
           '#fff9c6')
    c.path(taper(flow((470,368+down*.5),(498,349+down*.37,539,308,548,287)),[2,13,1]),
           '#ef6832')
    for i in range(7):
        c.dot(303+i*24,392+down-13*i-down*i*.12,3+i*.5, WHITE)
    c.star(502,292,33, WHITE)
    c.star(500,292,12,'#ffb132')
    c.star(460,301+down*.27,9,WHITE)
    c.star(232,444+down,9,WHITE)
    # Jade pendant
    c.line(flow((616,342),(625,366,667,373,683,345)), RUST, 5)
    for i in range(5):
        c.dot(624+12*i,363-(2-i)**2*2,4, SUN)
    with c.at(645,365,1,1,.18*sin(t)+.27):
        c.dot(0,12,9,ORANGE,WHITE,2)
        c.path([(0,13), (18,34), (0,63), (-18,34)],'#ffb63a',WHITE,4)
        c.path([(0,18),(13,34),(0,55),(-12,34)],'#158c92')
        c.path([(0,18),(13,34),(0,41),(-12,34)],'#43e1cf')
        c.star(2,29,9,'white')
        c.dot(0,67,4,'#fff8bd')
    return c.im


def jelly(t):
    c = Ink(180, 216, 2)
    c.glow(90,95,89,'#fb367d',.46)
    h = 72 + 7*sin(t)
    for i in range(7):
        x = 49+i*13
        a = cos(t+i*1.6)*12
        b = sin(t+i)*17
        l = 157+25*sin(i*2.1)+cos(t+i)*9
        vine = flow((x,h+11),(x+a,h+27,x-a,h+41,x+b*.55,h+56),
                    (x+b,h+66,x+a,l-10,x+b,l))
        c.path(taper(vine,[9,6,4,3,1]), ['#f7679c','#fb488e','#ffadd0'][i%3])
        c.dot(x+b,l,3,'#ffebce')
        c.glow(x+b,l,9,'#ff88bf',.65)
    for i in range(4):
        with c.at(58+i*21,h+10):
            c.path(flow((0,0),(-9,18,-12,20,-6,31),(0,43,10,40,7,26),(4,20,9,15,0,0)),
                   '#e54786')
    with c.at(90,h,1+.07*cos(t),1-.11*cos(t)):
        c.path(arc(0,14,54,13), '#ae1c65', '#ff6595', 3)
        hood = flow((-60,13), (-55,-63,50,-69,60,13),
                    (43,24,37,8,30,11), (16,26,7,14,0,13),
                    (-9,28,-21,21,-30,13), (-40,24,-45,21,-60,13))
        c.shade(hood,[(0,'#fff5cc'),(.15,'#ffbdae'),(.46,'#ff5b86'),(.94,'#dd2272'),(1,'#ed6685')])
        c.path(hood,None,'#ffb1b6',3)
        c.path(taper(flow((-45,-6),(-31,-35,2,-39,20,-30)), [1,7,4,0]), WHITE)
        for i in (-1,1):
            c.path(taper([(-5*i,0),(17*i,-5),(25*i,-8)], [0,8,1]), '#8d1354')
            c.dot(14*i,2,4,'#fff3b4')
            c.dot(32*i,-14,3,'#ffcbc0')
            c.dot(40*i,-6,2,'#ffcbc0')
            c.dot(45*i,2,2,'#ffcbc0')
        c.path(flow((-6,4),(0,2,6,4,6,4),(3,10,-2,9,-6,4)),'#94054f')
        c.star(3,-23,8,WHITE)
    return c.im


def pearl(t):
    c = Ink(136,136,2)
    c.glow(68,68,67,'#ffb231',.66+.23*cos(t),1,1.35)
    c.glow(68,68,39,'#ffea70',.95)
    with c.at(68,68,1+.074*cos(t), 1+.074*cos(t)):
        for i in (0,1):
            c.line(arc(0,0,28,28,t+pi*i,t+pi*i+1.97), '#fff3a7',1.5)
            c.dot(28*cos(t+pi*i),28*sin(t+pi*i),2.1,WHITE)
        c.dot(0,0,22,'#ff8f2d',WHITE,2.5)
        c.glow(1,-5,24,'#ffe15d',.98,1,1)
        c.path(taper(flow((-14,-7),(-13,-13,-5,-17,2,-16)), [1,4,1]), WHITE)
        c.star(1,0,15,WHITE)
        c.dot(12,9,2,WHITE)
        c.dot(7,13,1.1,WHITE)
    for i in range(3):
        a = t*.9 + i*2.19
        u = 36 + 2*sin(t*2+i)
        c.star(68+cos(a)*u,68+sin(a)*u,3+2*cos(t*2+i),WHITE)
    return c.im


def shoal(t):
    rng = Random(884)
    c = Ink(364,178,2)
    for _ in range(14):
        x, y = rng.uniform(30,330),rng.uniform(32,144)
        phi = (x+y)*.07
        with c.at(x, y+7*sin(t+phi), rng.uniform(.32,.79), angle=.07*sin(t+phi)-.12):
            c.path(flow((-29,1),(-7,-15,13,-12,26,-1),(17,7,-9,11,-29,1)), '#59dccc')
            c.path([(-18,0),(-28+6*cos(t+phi),-10),(-26+6*cos(t+phi),0),
                    (-28+6*cos(t+phi),13)], '#80f2d7')
            c.path(taper(flow((-17,-2),(-7,-6,-4,-6,7,-6)), [0,3,0]),'#edffdf')
    return c.im


def build():
    portrait = ray(.75)
    save(portrait.resize((860,560), 1), 'actor/keeper')
    sheet('actor/ray',4,4,(320,208),ray)
    sheet('actor/jelly',4,4,(144,168),jelly)
    sheet('actor/pearl',4,4,(120,120),pearl)
    sheet('actor/shoal',4,3,(264,128),shoal)


if __name__ == '__main__':
    build()
