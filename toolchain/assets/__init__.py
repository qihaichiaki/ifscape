"""Compose geometry, materials, skinning and animation without requiring a DCC application."""
from .mesh import Mesh

__all__ = ["Mesh", "Rig", "BinaryScene"]


def __getattr__(name):
    # Parsing an existing game and using the CLI must work without NumPy.
    if name in ("Rig", "BinaryScene"):
        from . import gltf
        return getattr(gltf, name)
    raise AttributeError(name)
