"""Vale export location and metadata. The shared writer lives under tools/ifscape_art."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / ".tools/python")]
from ifscape_art import BinaryScene, Rig

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def export(mesh, **kwargs):
    path = ASSETS / "models" / (mesh.name + ".glb")
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = BinaryScene(mesh, generator="Ifscape / Vale procedural art", **kwargs).bytes()
    path.write_bytes(blob)
    print(f"{mesh.name:18} {mesh.triangles:6} triangles, {len(blob) / 1024:8.1f} KiB")
    return path
