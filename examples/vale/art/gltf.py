"""Vale export location and metadata. The shared writer lives in toolchain.assets."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import BinaryScene, Rig

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def export(mesh, **kwargs):
    path = ASSETS / "models" / (mesh.name + ".glb")
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = BinaryScene(mesh, generator="Ifscape / Vale procedural art", **kwargs).bytes()
    path.write_bytes(blob)
    print(f"{mesh.name:18} {mesh.triangles:6} triangles, {len(blob) / 1024:8.1f} KiB")
    return path
