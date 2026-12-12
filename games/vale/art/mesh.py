"""Geometry names used by the Vale generators."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / ".tools/python")]
from ifscape_art.mesh import FRONT, UP, ZERO, Mesh, add, mix, mul, rotate_y, srgb, sub, tint, unit

__all__ = ["FRONT", "UP", "ZERO", "Mesh", "add", "mix", "mul", "rotate_y", "srgb", "sub", "tint", "unit"]
