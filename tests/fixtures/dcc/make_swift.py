"""Generate a small authored .blend with two collections, a rig and two NLA tracks.

Run inside Blender with -- followed by a NEW directory. All dimensions below
are in engine metres, +Z towards the beak and +Y up. No external assets.
"""

import json
from math import cos, pi, radians, sin, tau
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def xyz(p):
    return (p[0], -p[2], p[1])


def color(value):
    return tuple((int(value[k:k+2], 16) / 255) ** 2.2 for k in (0, 2, 4)) + (1,)


def enamel(m, tint):
    # Longitudinal guilloche, pinstripes and scalloped gilt borders.
    size = 192
    image = bpy.data.images.new(m.name+" inlay", width=size, height=size, alpha=False)
    base, foil = color(tint), color("e8a953")
    pixels = []
    for j in range(size):
        span = abs(cos(tau*(j+.5)/size))
        for i in range(size):
            u = (i+.5)/size
            phase = u - .184*span**1.6
            luster = (.74 + .34*(1-span) + .055*cos(phase*tau*24) + .029*sin(81*phase+19*span))
            arc = min(abs(phase-.358), abs(phase-.401), abs(phase-.735))
            pin = min(abs(span-.883), abs(span-.823))
            gilt = max(0., min(1., 1.52-min(90*arc, 37*pin)))
            for k in range(3):
                pixels.append(base[k]*luster*(1-gilt)+foil[k]*gilt)
            pixels.append(1.)
    image.pixels.foreach_set(pixels)
    image.file_format = "PNG"
    image.pack()
    return image


def finishes():
    palette = [
        ("Ink", "243c60", .48, .28), ("Peacock", "1da1a4", .42, .24),
        ("Brass", "ffbf61", .68, .27), ("Porcelain", "ffe7be", .23, .36),
        ("Vermilion", "c43126", .35, .29), ("Sunlight", "ffbf52", .32, .24),
    ]
    materials = []
    for name, tint, metal, rough in palette:
        m = bpy.data.materials.new(name)
        if not m.node_tree:
            m.use_nodes = True
        sockets = m.node_tree.nodes.get("Principled BSDF").inputs
        sockets["Base Color"].default_value = m.diffuse_color = color(tint)
        sockets["Metallic"].default_value = metal
        sockets["Roughness"].default_value = rough
        if name in ("Peacock", "Ink"):
            tex = m.node_tree.nodes.new("ShaderNodeTexImage")
            tex.location = (-400, 480)
            tex.image = enamel(m, tint)
            m.node_tree.links.new(tex.outputs["Color"], sockets["Base Color"])
        sockets["Emission Color"].default_value = color(tint)
        sockets["Emission Strength"].default_value = .083
        if name in ("Peacock", "Ink"):
            m.node_tree.links.new(tex.outputs["Color"], sockets["Emission Color"])
            sockets["Emission Strength"].default_value = .069
        m.use_backface_culling = True
        if name == "Sunlight":
            sockets["Emission Color"].default_value = color("ff9731")
            sockets["Emission Strength"].default_value = 3.25
        materials.append(m)
    return materials


INK, TEAL, GOLD, IVORY, RED, SUN = range(6)
X, Y, Z = (Vector(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))


class Metal:
    def __init__(self):
        self.vertices, self.faces, self.slots = [], [], []
        self.uv = []
        self.weights = {}
        self.bone = "keel"

    def face(self, indices, material):
        self.faces.append(tuple(indices))
        self.slots.append(material)

    def sweep(self, path, radii, material, count=8, normal=Y, closed=False):
        centers = [Vector(p) for p in path]
        first = len(self.vertices)
        for j, p in enumerate(centers):
            tangent = (centers[(j+1) % len(path)] - centers[j-1]) if closed else (
                centers[min(j+1, len(path)-1)] - centers[max(j-1, 0)])
            tangent.normalize()
            a = normal.cross(tangent).normalized()
            b = tangent.cross(a)
            rx, ry = radii[j] if isinstance(radii, list) else (radii, radii)
            for k in range(count):
                v = p + a * (rx * cos(tau*k/count)) + b * (ry * sin(tau*k/count))
                self.vertices.append(xyz(v))
                self.uv.append((j/(len(centers)-1), k/count))
        self.weights.setdefault(self.bone, []).extend(range(first, len(self.vertices)))
        for j in range(len(path) if closed else len(path)-1):
            m = material[min(j, len(material)-1)] if isinstance(material, list) else material
            i, h = first + j*count, first + (j+1) % len(path)*count
            for k in range(count):
                n = (k+1) % count
                self.face((i+k, i+n, h+n, h+k), m)
        if not closed:
            self.face(reversed(range(first, first+count)), self.slots[-(len(path)-1)*count])
            self.face(range(len(self.vertices)-count, len(self.vertices)), self.slots[-2])

    def bead(self, p, radii, material, count=10):
        half = max(3, count//2)
        angles = [(j/half-.5)*3.07 for j in range(half+1)]
        self.sweep([Vector(p) + Z*(radii[2]*sin(a)) for a in angles],
                   [(radii[0]*cos(a), radii[1]*cos(a)) for a in angles], material, count)

    def ring(self, center, a, b, radius, wire, material=GOLD, count=20):
        self.sweep([Vector(center) + radius*(a*cos(tau*j/count)+b*sin(tau*j/count)) for j in range(count)],
                   wire, material, 5, a.cross(b), True)

    def shell(self, a, b, w, paint, bend, edge, line=True, bow=0.):
        start, end = Vector(a), Vector(b)
        def center(t):
            return start.lerp(end, t) + (Y*bend + X*bow)*sin(pi*t)
        path = [.0, .12, .24, .39, .545, .68, .81, .895, .956, 1.]
        self.sweep([center(t) for t in path],
                   [(w*r, w*.217*r) for r in (.27, .681, .91, 1., .934, .82, .62, .454, .27, .018)],
                   [INK, paint, paint, paint, paint, paint, GOLD, GOLD, edge], 8)
        if line:
            for side in (-1, 1):
                self.sweep([center(t)+Y*(w*.235*f*side)
                            for t, f in ((.12, .681), (.24, .91), (.39, 1.),
                                         (.545, .934), (.68, .82), (.81, .62))],
                           .00179, GOLD, 5)

    def create(self, name, group, finishes, rig=None):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.vertices, [], self.faces)
        assert not mesh.validate()
        for finish in finishes:
            mesh.materials.append(finish)
        layer = mesh.uv_layers.new(name="Etching")
        for face, material in zip(mesh.polygons, self.slots):
            seam = max(self.uv[v][1] for v in face.vertices) > .65 and min(self.uv[v][1] for v in face.vertices) == 0
            for loop in face.loop_indices:
                u, v = self.uv[mesh.loops[loop].vertex_index]
                layer.data[loop].uv = (u, 1 if v == 0 and seam else v)
            face.material_index = material
            face.use_smooth = True
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        group.objects.link(obj)
        if not rig:
            obj.hide_set(True)
            return
        obj.parent = rig
        for name, indices in self.weights.items():
            obj.vertex_groups.new(name=name).add(indices, 1., "REPLACE")
        obj.modifiers.new(name="Pivots", type="ARMATURE").object = rig


def clock(m, p, normal, radius):
    m.ring(p, X, Z, radius, .0048, count=30)
    m.ring(p, X, Z, .71*radius, .002)
    m.ring(p, X, Z, .52*radius, .00175, SUN, 16)
    for j in range(12):
        v = X*sin(j*tau/12) + Z*cos(j*tau/12)
        m.sweep([p+v*(radius*(.58 if j % 3 == 0 else .76)), p+v*(.91*radius)], .0025, GOLD, 4)
    for a, length in ((.94, .68), (-1.29, .42)):
        m.sweep([p, p+(X*sin(a)+Z*cos(a))*(radius*length)], .0033, IVORY, 5)
    m.bead(p+normal*.003, (.013, .009, .013), SUN)


def bird():
    m = Metal()
    # A streamlined casing over a polished ivory keel.
    z = [-.25, -.176, -.103, -.048, .033, .104, .16, .19]
    m.sweep([(0, .015, a) for a in z],
            [(.022, .017), (.054, .046), (.081, .074), (.101, .087),
             (.104, .087), (.088, .072), (.067, .053), (.046, .034)],
            [GOLD, INK, TEAL, TEAL, INK, GOLD, IVORY], 20)
    m.bead((0, -.039, .005), (.086, .054, .157), IVORY, 18)
    m.bead((0, .091, -.007), (.081, .016, .089), INK, 16)
    m.bead((0, -.083, -.003), (.06, .014, .07), INK, 14)
    clock(m, Vector((0, .107, -.009)), Y, .071)
    clock(m, Vector((0, -.098, -.009)), -Y, .054)
    m.bone = "head"
    m.bead((0, .052, .174), (.072, .064, .079), INK, 20)
    m.bead((0, .026, .188), (.066, .04, .068), IVORY, 14)
    m.bead((0, .004, .157), (.051, .039, .058), RED, 12)
    m.sweep([(0, .053, .217), (0, .049, .258), (0, .036, .314)],
            [(.044, .033), (.027, .019), (.002, .001)], [GOLD, GOLD], 8)
    for s, side in ((-1, ".R"), (1, ".L")):
        m.bone = "head"
        m.sweep([(s*.017, .087, .238), (s*.052, .093, .191), (s*.039, .111, .127),
                 (s*.068, .138, .086)], [(.007, .007), (.017, .012), (.012, .008), (.001, .001)], GOLD, 6)
        m.bead((s*.058, .06, .207), (.016, .023, .023), GOLD, 14)
        m.bead((s*.066, .061, .211), (.013, .017, .017), INK, 12)
        m.bead((s*.072, .061, .214), (.012, .014, .014), SUN)
        m.bead((s*.081, .061, .218), (.005, .009, .009), INK, 8)
        m.bead((s*.085, .065, .218), (.0025, .0025, .0025), SUN, 6)
        m.sweep([(s*.012, .098, .225), (s*.026, .121, .176), (s*.039, .135, .119),
                 (s*.074, .141, .045)], [(.003, .003), (.011, .006), (.016, .005), (.001, .001)],
                [GOLD, TEAL, GOLD], 6)
        m.bone = "keel"
        m.bead((s*.089, .014, .047), (.048, .045, .059), GOLD, 12)
        m.sweep([(s*.047, -.064, -.017), (s*.055, -.086, -.069), (s*.032, -.071, -.155)],
                .007, GOLD, 6)
        m.bone = "tail"+side
        for i in range(4):
            x = s*(.018 + i*.016)
            m.shell((x, .013-i*.001, -.146), (s*(.021+.065*i), -.053+i*.024, -.307-.104*i),
                    .037+i*.003, [INK, TEAL, RED, RED][i], .046-i*.009, [RED, GOLD, INK, SUN][i])
        m.bone = "wing"+side
        m.shell((s*.055, .027, .043), (s*.316, .06, .134), .069, TEAL, .012, GOLD)
        for i in range(5):
            m.shell((s*(.074+i*.045), .029, .05), (s*(.119+.052*i), -.044+i*.008, -.173-.014*i),
                    .049, IVORY if i < 4 else INK, .022, INK, False)
        m.shell((s*.112, .052, .039), (s*.346, .059, -.087), .067, INK, .019, GOLD)
        m.bone = "wrist"+side
        m.shell((s*.238, .053, .084), (s*.506, .091, .082), .078, INK, .015, TEAL)
        for i in range(4):
            m.shell((s*(.272+i*.048), .037+i*.005, .051), (s*(.346+i*.051), -.023+i*.008, -.242+.006*i),
                    .047, [TEAL, TEAL, INK, IVORY][i], .029, GOLD)
        m.shell((s*.256, .069, .084), (s*.496, .057, -.122), .062, TEAL, .033, INK)
        m.bone = "finger"+side
        for i in range(6):
            m.shell((s*(.358+.024*i), .048+.009*i, -.017+.023*i),
                    (s*(.49+.057*i), .014+.026*i, -.239-.0046*i*i), .052,
                    [IVORY, TEAL, TEAL, INK, INK, INK][i], .027,
                    RED if i in (3, 4) else GOLD, bow=s*.014*i)
        for name, x, y, a in (("wing", .275, .063, .086), ("wrist", .452, .092, .082)):
            m.bone = name+side
            m.ring((s*x, y+.028, a), X, Z, .027, .0028, GOLD, 12)
            m.ring((s*x, y-.021, a), X, Z, .028, .0031, GOLD, 12)
            m.bead((s*x, y, a), (.046, .032, .046), GOLD, 14)
            m.bead((s*x, y+.016, a), (.033, .022, .033), INK)
            m.bead((s*x, y+.029, a), (.016, .014, .016), SUN)
            m.bead((s*x, y-.027, a), (.017, .015, .017), RED)
            m.bead((s*x, y-.038, a), (.008, .005, .008), SUN, 8)
    return m


def perch():
    m = Metal()
    m.sweep([(0, y, 0) for y in (0, .018, .027, .038, .071, .092, .335, .352, .391)],
            [(r, r) for r in (.17, .17, .151, .151, .075, .036, .024, .045, .036)],
            [INK, GOLD, TEAL, INK, GOLD, TEAL, GOLD, INK], 24, Z)
    m.ring((0, .061, 0), X, Z, .099, .009)
    m.ring((0, .31, 0), X, Y, .117, .009, count=34)
    for s in (-1, 1):
        m.sweep([(0, .351, 0), (s*.064, .411, 0), (s*.07, .465, 0)], .009, GOLD, 8, Z)
        m.bead((s*.07, .465, 0), (.023, .023, .023), TEAL, 12)
    m.bead((0, .404, 0), (.032, .032, .032), SUN, 16)
    return m


def skeleton(group):
    data = bpy.data.armatures.new("Escapement")
    obj = bpy.data.objects.new("Movement", data)
    group.objects.link(obj)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")

    def pivot(name, pos, parent="keel"):
        bone = data.edit_bones.new(name)
        bone.head = xyz(pos)
        bone.tail = bone.head + Vector((0, .038, 0))
        if parent:
            bone.parent = data.edit_bones[parent]

    pivot("keel", (0, 0, 0), None)
    pivot("head", (0, .036, .139))
    pivot("heart", (0, -.098, -.009))
    for s, side in ((-1, ".R"), (1, ".L")):
        pivot("wing"+side, (s*.089, .014, .047))
        pivot("wrist"+side, (s*.275, .063, .086), "wing"+side)
        pivot("finger"+side, (s*.452, .092, .082), "wrist"+side)
        pivot("tip"+side, (s*.775, .144, -.354), "finger"+side)
        pivot("tail"+side, (s*.026, .01, -.162))
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def animate(arm, name, beats):
    flap = name == "flap"
    drive = 1. if flap else .165
    anim = arm.animation_data_create()
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
    for frame in range(0, beats+1, 2):
        a = tau*frame/beats

        def tilt(bone, pitch=0., yaw=0., roll=0.):
            pb = arm.pose.bones[bone]
            pb.rotation_euler = (radians(pitch), -radians(roll), radians(yaw))
            pb.keyframe_insert(data_path="rotation_euler", frame=frame)

        # The body rises at the end of the power stroke. Each outer plate
        # flexes a little later as the linkage takes up the load.
        arm.pose.bones["keel"].location = (0, 0, -.019*cos(a-.49))
        arm.pose.bones["keel"].keyframe_insert(data_path="location", frame=frame)
        tilt("keel", 3.15*sin(a)*drive, 0, (1.4 if flap else 6)*sin(a))
        tilt("head", -2.6*sin(a)*drive, 11*sin(a)*(.2 if flap else 1), -2*sin(a))
        for s, side in ((-1, ".R"), (1, ".L")):
            tilt("wing"+side, -4*sin(a)*drive, s*5*sin(a)*drive, s*(27*cos(a)*drive+2))
            tilt("wrist"+side, 9*sin(a-.43)*drive, s*(3+7*drive*sin(a)),
                 s*(13*cos(a-.58)*drive-3))
            tilt("finger"+side, 6*sin(a-1)*drive, s*(5+8*drive*sin(a-.54)),
                 s*(19*cos(a-1.17)*drive-5))
            tilt("tail"+side, -3+6*sin(a-.58), s*(-5+5*cos(a)), -s*5*sin(a))
    action = anim.action
    action.name = name
    track = anim.nla_tracks.new()
    track.name = name
    track.strips.new(name, 0, action)
    track.mute = True
    anim.action = None


def main():
    folder = Path(sys.argv[sys.argv.index("--")+1]).absolute()
    folder.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 48
    scene.frame_start, scene.frame_end = 0, 96
    swift, stand = [bpy.data.collections.new(k) for k in ("Flight", "Perch")]
    scene.collection.children.link(swift)
    scene.collection.children.link(stand)
    materials = finishes()
    arm = skeleton(swift)
    bird().create("Swallow", swift, materials, arm)
    perch().create("Stand", stand, materials)
    animate(arm, "flap", 24)
    animate(arm, "soar", 96)
    arm.animation_data.nla_tracks[0].mute = False
    arm.data.display_type = "STICK"
    scene.frame_end = 24
    scene.frame_set(0)
    for area in bpy.context.screen.areas if bpy.context.screen else ():
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.overlay.show_overlays = False
            space.shading.color_type = "MATERIAL"
            space.region_3d.view_distance = 1.42
            space.region_3d.view_rotation = Vector((-.58, -1.2, .92)).to_track_quat("Z", "Y")
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "swallow.blend"), compress=True)

    def recipe(name, collection, **rules):
        doc = {"source": "swallow.blend", "output": "assets/swallow/"+name+".glb",
               "collection": collection, **rules}
        (folder / (name+".json")).write_text(json.dumps(doc, indent=2)+"\n", encoding="utf-8")

    recipe("swallow", "Flight", animations="tracks", sockets=["heart", "tip.R", "tip.L"],
           materials=[m.name for m in materials],
           clips={"flap": {"duration": .5, "loop": True}, "soar": {"duration": 2., "loop": True}},
           budget={"joints": 13, "draws": 6, "triangles": 24000})
    recipe("perch", "Perch", animations="none", materials=["Brass", "Ink"],
           budget={"joints": 0, "triangles": 4000})


if __name__ == "__main__":
    main()
