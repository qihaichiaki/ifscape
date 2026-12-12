"""Compose geometry, materials, skinning and animation without requiring a DCC application."""
from .mesh import Mesh
from .gltf import Rig, BinaryScene

__all__ = ["Mesh", "Rig", "BinaryScene"]
