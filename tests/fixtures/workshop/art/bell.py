from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from toolchain.paths import TOOLS

sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import Mesh, Rig, BinaryScene

m, rig = Mesh("bell"), Rig()
base = rig.bone("frame", (0, 0, 0))
swing = rig.bone("pendulum", (0, 2.7, 0), base)
m.joint = base
for x in (-1.18, 1.18):
    m.box((x, 1.35, 0), (0.16, 2.7, 0.16), "336575")
    m.box((x, 0.15, 0), (0.46, 0.30, 0.46), "2c4651")
m.box((0, 2.8, 0), (3.1, 0.2, 0.32), "327c7c")
m.joint = swing
m.post((0, 2.1, 0), (0, 2.7, 0), 0.045, "c44932")
m.mat = "brass"
m.lathe((0, 1, 0), [(0, 0.58), (0.1, 0.57), (0.2, 0.48), (0.86, 0.37), (1.1, 0.13)], "ffb637", 16)
m.mat = "glow"
m.oval((0, 0.94, 0), (0.14, 0.20, 0.14), "fff59e")
rig.channel("sway", swing, "rotation", [0, 0.65, 1.3], [(0, 0, -14), (0, 0, 14), (0, 0, -14)])
out = Path(__file__).resolve().parents[1] / "assets/models/bell.glb"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(BinaryScene(m, rig=rig).bytes())
