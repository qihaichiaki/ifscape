"""阿栎, the bell courier. Forward is -Z. Units are metres."""

from math import cos, sin, tau

from gltf import Rig, export
from mesh import FRONT, RIGHT, UP, ZERO, Mesh, add, mul, sub, unit

FUR, PAW, CHEEK, EAR = "e97837", "7b3d38", "fff0ce", "5a2f37"
COAT, INK, TRIM = "2b9698", "1c3a50", "54d6b3"
SCARF, EDGE, HAT = "ef4333", "ffa13e", "cd2b30"
BRASS, LIGHT, GOLD = "e8a047", "ffe48b", "f7b642"
LEATHER, DARK = "a54b2b", "5a3040"


def head(m, rig, torso):
    skull = rig.bone("Head", (0,1.04,0), torso)
    m.joint = skull
    m.oval((0,1.265,0), (.4,.34,.345), FUR, 12,8)
    for side in (-1,1):
        # Polar cream cheek patches and a little tuft on either side.
        m.oval((.18*side,1.186,-.197), (.193,.13,.132), CHEEK, 8,5)
        m.post((.31*side,1.2,-.1), (.467*side,1.237,-.1), .095, CHEEK,0)
        m.post((.298*side,1.243,-.07), (.435*side,1.304,-.09), .095, FUR,0)
        m.oval((.16*side,1.293,-.306), (.039,.061,.035), INK, 8,6)
        m.oval((.16*side-.007,1.317,-.334), (.015,.015,.014), CHEEK,6,3)
        m.oval((.243*side,1.226,-.316), (.041,.023,.014), "ff977a",6,4)
        m.post((.12*side,1.38,-.298),(.19*side,1.377,-.277),.011,CHEEK)
    m.oval((0,1.196,-.317), (.149,.104,.105), CHEEK,9,5)
    m.oval((0,1.238,-.416), (.055,.038,.032), INK,8,5)
    for side in (-1,1):
        m.beam((0,1.176,-.416),(.048*side,1.186,-.409),.009,DARK)

    # A lacquered red travelling cap, yellow piping and a crescent seal.
    m.lathe((0,1.385,0), [(-.015,.409),(.006,.447,HAT),(.027,.438,EDGE),
            (.041,.376),(.119,.302),(.167,.189),(.177,.082)], SCARF, 12, stretch=(1,.93))
    m.post((0,1.568,0),(0,1.61,0),.063,BRASS,.041,8)
    m.post((0,1.466,-.342),(0,1.466,-.378),.074,BRASS,.062,10)
    m.oval((0,1.466,-.378),(.032,.032,.022),COAT,6,4)
    m.lathe((0,1.411,.003), [(0,.408),(.045,.366)], HAT,12, stretch=(1,.93))

    ears = []
    for side in (-1,1):
        base = (.22*side,1.435,.012)
        m.joint = rig.bone(f"Ear{side}", base, skull)
        ears.append(m.joint)
        tip = (.344*side,1.846,.023)
        mid = (.315*side,1.735,.017)
        m.post(base,mid,.142,FUR,.059,6)
        m.post(mid,tip,.059,EAR,0)
        m.face([(.197*side,1.532,-.103),(.324*side,1.532,-.103),(.307*side,1.703,-.052)],
               "fa8066", reverse=side>0)
    # A wind-carved feather against the cap's silhouette.
    m.joint = skull
    m.post((0,1.554,.02),(-.242,1.762,.208),.016,LIGHT,.006)
    m.oval((-.139,1.686,.139),(.058,.167,.032),TRIM,5,4,direction=unit((-.25,.208,.188)))
    return skull, ears


def pack(m):
    """Rolled map, little leather straps, clasp and compass visible to the player."""
    m.box((0,.761,.238),(.4,.366,.184), DARK)
    m.box((0,.78,.268),(.384,.319,.178), LEATHER)
    m.box((0,.826,.367),(.39,.133,.036), "cb7240")
    for side in (-1,1):
        x = .152*side
        m.box((x,.754,.385),(.041,.289,.03),DARK)
        m.box((x,.744,.405),(.059,.061,.016),BRASS)
    m.post((-.259,.966,.318),(.259,.966,.318),.069,CHEEK,sides=9)
    for side in (-1,1):
        m.post((side*.118,.966,.318),(side*.171,.966,.318),.073,LEATHER,sides=9)
        m.post((side*.258,.966,.318),(side*.268,.966,.318),.046,BRASS,sides=9)
    m.post((0,.767,.38),(0,.767,.412),.108,BRASS,.102,10)
    m.post((0,.767,.412),(0,.767,.42),.074,COAT,sides=10)
    m.quad((0,.707,.423),(.029,.768,.423),(0,.836,.423),(-.029,.768,.423),LIGHT)


def body(m, rig, root):
    m.joint = torso = rig.bone("Coat", (0,.548,0), root)
    m.lathe((0,.55,0), [(-.124,.282),(-.096,.311,INK),(-.057,.303,TRIM),
             (.033,.262),(.227,.251),(.333,.284),(.408,.233),(.447,.143)],
            COAT, 10, stretch=(1,.82))
    m.lathe((0,.651,0),[(0,.266),(.067,.265)],DARK,10,stretch=(1,.84))
    m.box((0,.678,-.219),(.12,.093,.028),BRASS)
    for side in (-1,1):
        x = side*.145
        m.beam((x,.942,.131),(x,.918,-.168),.049,LEATHER)
        m.beam((x,.916,-.161),(x*.74,.711,-.208),.049,LEATHER)
        m.box((x*.84,.797,-.202),(.057,.063,.035),BRASS)
    pack(m)
    m.lathe((0,.922,0),[(.0,.25),(.047,.311,HAT),(.102,.315),
                         (.124,.289,EDGE),(.168,.247)],SCARF,10,stretch=(1,.9))
    m.oval((.253,1.017,.121),(.114,.096,.096),HAT,7,4)
    m.post((.032,1.002,-.251),(.032,.891,-.291),.043,BRASS,.06,8)
    m.oval((.032,.887,-.291),(.021,.031,.021),LIGHT,5,3)

    ribbons = []
    for i in range(2):
        base, mid, end = ((.25,1.019,.138),(.497,.952-i*.071,.344),(.822,.977-i*.164,.55+i*.112))
        m.joint = rig.bone(f"Scarf{i}", base, torso)
        ribbons.append(m.joint)
        m.beam(base,mid,.134,SCARF if i == 0 else HAT, .026,radial=(1,0,-1))
        m.beam(mid,end,.131,SCARF if i == 0 else HAT,.026,radial=(1,0,-1))
        delta = mul(unit(sub(end,mid)),.044)
        m.beam(sub(end,mul(delta,2)),sub(end,delta),.135,EDGE,.029,radial=(1,0,-1))
    return torso,ribbons


def limbs(m, rig, root, torso):
    thighs, calves, arms = [],[],[]
    for side in (-1,1):
        x = .115 * side
        m.joint = rig.bone(f"Thigh{side}", (x,.531,0), root)
        thighs.append(m.joint)
        m.post((x,.226,-.024),(x,.55,0),.068, INK,.105,8)
        m.joint = rig.bone(f"Knee{side}", (x,.241,-.025), m.joint)
        calves.append(m.joint)
        m.post((x,.091,-.004),(x,.243,-.023),.069,DARK,.078,7)
        m.post((x,.192,-.017),(x,.235,-.023),.093,LEATHER,.101,8)
        m.oval((x,.08,-.038),(.096,.079,.156),LEATHER,8,4)
        m.lathe((x,.042,-.043),[(-.03,.089),(.008,.099)],INK,8,stretch=(1,1.58))
        base = (side*.249,.878,0)
        end = (side*.349,.623,-.048)
        m.joint = rig.bone(f"Arm{side}",base,torso)
        arms.append(m.joint)
        m.post(base,end,.097,COAT,.117,7)
        m.oval(base,(.097,.104,.097),COAT,7,3)
        m.post(end,(side*.339,.66,-.04),.119,TRIM,.119,7)
        m.oval((side*.361,.564,-.069),(.069,.092,.08),PAW,7,4)
    return thighs,calves,arms


def tail(m, rig, root):
    m.joint = joint = rig.bone("Brush",(0,.501,.141),root)
    p0,p1,p2,p3,p4 = ((0,.476,.144),(-.113,.334,.49),(-.234,.345,.698),
                      (-.354,.481,.868),(-.478,.713,.957))
    a = m.ring(p0,.067,9,direction=sub(p1,p0))
    b = m.ring(p1,.138,9,direction=sub(p2,p0))
    c = m.ring(p2,.169,9,direction=sub(p3,p1))
    d = m.ring(p3,.143,9,direction=sub(p4,p2))
    e = m.ring(p4,0,9,direction=sub(p4,p3))
    m.join(a,b,FUR)
    m.join(b,c,FUR)
    tip = rig.bone("BrushTip",p2,joint)
    m.joint = tip
    # The lower rim of the tip stays bound to the parent to keep the seam closed.
    part = m.parts[m.mat]
    rim_start = len(part.position)
    m.join(c,d,FUR)
    for i in range(rim_start, len(part.position), 4):
        part.joints[i] = part.joints[i+3] = joint
    m.join(d,e,CHEEK)
    return joint,tip


def animate(rig, root, torso, skull, ears, arms, thighs, calves, ribbons, brush):
    """Keyframe the whole silhouette, including offset motion on ears and scarf."""
    for name, duration in (("idle",3.4),("run",.61),("chime",1.12),("celebrate",1.7)):
        times = [duration*i/16 for i in range(17)]
        phases = [i*tau/16 for i in range(17)]
        running = name == "run"
        chime = name in ("chime","celebrate")
        leap = .31 if name == "celebrate" else .141

        def rotate(joint, fn):
            rig.channel(name,joint,"rotation",times,[fn(a) for a in phases])

        def jump(a):
            return max(0, -cos(a))**1.6

        def height(a):
            if running:
                return .025 - .046*cos(2*a)
            return leap*jump(a) if chime else 0

        rig.channel(name,root,"translation",times,[(0,height(a),0) for a in phases])
        rig.channel(name,torso,"translation",times,[(0,.016*sin(a),0) for a in phases])
        rotate(torso, lambda a: (-12 if running else 1.6*cos(a), (11 if running else 3)*sin(a), 2*cos(a)))
        rotate(skull, lambda a: ((8 if running else 0) + (10*jump(a) if chime else 3*sin(a-.5)),
                                 (-11 if running else 8)*sin(a), 3*sin(a)))
        for i, s in enumerate((-1,1)):
            rotate(ears[i],lambda a:(7*cos(a*2-s*.7), 0, s*(4+5*sin(a-s*.7))))
            rotate(arms[i],lambda a: ((46*s*sin(a)+8) if running else 5*s*sin(a),
                                      0, s*(8+109*jump(a) if chime else 5+3*sin(a))))
            rotate(thighs[i],lambda a: ((43*s*sin(a)+14) if running else 33*jump(a) if chime else 0,0,0))
            rotate(calves[i],lambda a: ((-18-41*max(0,-s*cos(a))) if running else -27*jump(a) if chime else 0,0,0))
            rotate(ribbons[i],lambda a: ((-5 if running else 19)+11*cos(2*a-i*.72),
                                          (-32 if running else 4) + 7*sin(a-i*.56), 5*sin(a)))
        rotate(brush[0],lambda a: (7*sin(2*a), (17 if running else 24)*sin(a), 0))
        rotate(brush[1],lambda a: (-11+10*sin(a-.71), 12*sin(a-.92), 0))

    name = "glide"
    times = [1.44*i/16 for i in range(17)]
    rotate(torso,lambda a: (-24+4*sin(a),0,3*cos(a)))
    rotate(skull,lambda a: (19-3*sin(a-.48),4*cos(a),0))
    for i,s in enumerate((-1,1)):
        rotate(arms[i],lambda a: (0,8*s,s*(76+5*cos(a))))
        rotate(thighs[i],lambda a: (-18+s*11*sin(a),0,5*s))
        rotate(calves[i],lambda a: (-33+s*14*cos(a),0,0))
        rotate(ears[i],lambda a: (13+6*sin(2*a-i),0,3*s))
        rotate(ribbons[i],lambda a: (23+8*cos(2*a-i*.54),-29+7*sin(a-i*.56),0))
    rotate(brush[0],lambda a: (7*sin(a),17*sin(a-.48),0))
    rotate(brush[1],lambda a: (-11+10*sin(a-.71),12*sin(a-.92),0))


def make():
    rig, mesh = Rig(), Mesh("courier")
    root = rig.bone("Root", ZERO)
    torso, ribbons = body(mesh, rig, root)
    skull, ears = head(mesh, rig, torso)
    thighs, calves, arms = limbs(mesh, rig, root, torso)
    brush = tail(mesh,rig,root)
    animate(rig,root,torso,skull,ears,arms,thighs,calves,ribbons,brush)
    export(mesh, rig=rig)


if __name__ == "__main__":
    make()
