"""Generate a tiny motion-only library, a taller clockwork actor and its retarget profile."""

import json
from math import acos, atan2, cos, degrees, hypot, sin, tau
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import BinaryScene, Mesh, Rig
from toolchain.workspace.workspace import guard


def stride(t):
    """A short courier's analytic step. The shoe is planted over phases 0..0.44."""
    y = .96 - .013*cos(2*tau*t)
    swing = max(0., (t-.44)/.56)
    z = .242 - 1.1*t + 1.1*swing*swing*(3-2*swing)
    down = y - .09 - .155*sin(swing*tau/2)**2
    radius = hypot(down, z)
    a, b = hypot(.465, .105), hypot(.445, .105)
    hip = atan2(.105, .465) - atan2(z, down) - acos((a*a+radius*radius-b*b)/(2*a*radius))
    shin = atan2(-.105, .445) - atan2(z, down) + acos((b*b+radius*radius-a*a)/(2*b*radius))
    return y-1, degrees(hip), degrees(shin-hip), degrees(-shin)


def actor(tall):
    rig, mesh = Rig(), Mesh("automaton")
    height, knee, ankle, span = (1.30, .595, .105, .33) if tall else (1., .535, .09, .22)
    time = [i/60 for i in range(61)]
    root = rig.bone("hips" if tall else "pelvis", (0, height, 0))
    spine = root if tall else rig.bone("spine", (0, height+.16, 0), root)
    body = rig.bone("chest", (0, height+.33, 0), spine)
    head = rig.bone("visor", (0, height+.69, .03), body)
    if not tall:
        rig.channel("step", root, "translation", time, [(0, stride(t)[0], 0) for t in time])
        rig.channel("raise", spine, "rotation", [0, .32, .8], [(0, 0, 0), (0, -25, 0), (0, 8, 0)])
    else:
        lamp = rig.bone("lamp", (0, height+.32, .16), body)
        rig.channel("pulse", lamp, "scale", [0, 1, 2], [(1.,)*3, (1.45,)*3, (1.,)*3])
        mesh.joint = body
        mesh.box(rig.bind[body], (.49, .48, .29), "1a454e")
        mesh.joint = head
        mesh.box(rig.bind[head], (.36, .22, .27), "9f5234")
        mesh.box((0, height+.69, .17), (.29, .095, .04), "122338")
        mesh.joint, mesh.mat = lamp, "glow"
        mesh.box(rig.bind[lamp], (.105, .14, .05), "ffe491")
        mesh.joint = head
        mesh.box((0, height+.69, .2), (.18, .035, .03), "fff4c6")
        mesh.mat = "clay"
    for side, sign in (("R", -1), ("L", 1)):
        x, s = sign*.135, sign*span
        hip = rig.bone("hip."+side, (x, height, 0), root)
        shin = rig.bone("knee."+side, (x, knee, .16 if tall else .105), hip)
        foot = rig.bone(("boot." if tall else "foot.")+side, (x, ankle, 0), shin)
        arm = rig.bone("arm."+side, (s, height+.47, 0), body)
        elbow = rig.bone("elbow."+side, (s, height+.10, -.085), arm)
        hand = rig.bone("hand."+side, (s, height-.24, .02), elbow)
        if sign == -1:
            baton = rig.bone("baton", rig.bind[hand], hand)
            mesh.joint, mesh.mat = baton, "brass"
            mesh.box((s, height-.24, .285), (.055, .055, .83), "eb9f41")
            mesh.mat = "clay"
        if tall:
            for start, end in ((hip, shin), (shin, foot), (arm, elbow), (elbow, hand)):
                mesh.joint = start
                mesh.beam(rig.bind[start], rig.bind[end], .123, "2e6069")
                mesh.box(rig.bind[start], (.17, .156, .172), "a46031")
            mesh.joint = hand
            mesh.box(rig.bind[hand], (.125, .146, .13), "c3733f")
            mesh.joint = foot
            mesh.box((x, ankle*.65, .067), (.188, ankle*1.3, .342), "ab6236")
        else:
            poses = [stride((t+(.5 if sign > 0 else 0)) % 1.) for t in time]
            for i, joint in enumerate((hip, shin, foot), 1):
                rig.channel("step", joint, "rotation", time, [(p[i], 0, 0) for p in poses])
            rig.channel("step", arm, "rotation", time, [(-sign*16*cos(tau*t), 0, 0) for t in time])
    mesh.joint = root
    mesh.box(rig.bind[root], (.42, .20, .26), "252d39")
    scene = BinaryScene(mesh, rig=rig)
    if not tall:  # Animation-only GLB. No mesh, material or skin is required.
        scene.doc["nodes"].pop()
        scene.doc["scenes"][0]["nodes"] = [0]
        for section in ("meshes", "skins", "materials"):
            del scene.doc[section]
    return scene


def profile():
    mapping = {"pelvis": "hips", "foot.R": "boot.R", "foot.L": "boot.L"}
    legs = [{"chain": ["hip."+s, "knee."+s, "foot."+s], "sourceSole": [0, -.09, .08],
             "targetSole": [0, -.105, .09], "probes": [[0, -.105, -.104], [0, -.105, .238]],
             "pole": [0, 0, 1]} for s in ("R", "L")]
    step = {"as": "patrol", "loop": True, "base": "pulse", "travel": [0, 1.1],
            "contacts": {"foot.R": [[.02, .41]], "foot.L": [[.52, .91]]}}
    right = {"chain": ["arm.R", "elbow.R", "hand.R"], "anchor": "chest", "point": [-.22, -.1, .44],
             "rotation": [0, .70710678, 0, .70710678], "pole": [-1, -.4, -.8], "engage": [.1, .58]}
    left = {"chain": ["arm.L", "elbow.L", "hand.L"], "anchor": "baton", "point": [0, 0, .44],
            "pole": [1, -.4, -.8], "engage": [.31, .8]}
    return {"root": "pelvis", "map": mapping, "legs": legs, "fps": 120, "maxError": .003,
            "clips": {"step": step, "raise": {"grips": [right, left]}}}


def make(folder):
    folder = guard(folder)
    folder.mkdir()
    (folder/"courier.glb").write_bytes(actor(False).bytes())
    (folder/"automaton.glb").write_bytes(actor(True).bytes())
    (folder/"profile.json").write_text(json.dumps(profile(), indent=2), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass a new output directory")
    make(Path(sys.argv[1]))
