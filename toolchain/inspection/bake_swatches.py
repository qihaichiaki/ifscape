"""Rebuild the HDR softbox rig and inspection geometry for material previews."""

from math import pi
import numpy as np

from toolchain.assets import BinaryScene, Mesh
from toolchain.assets.ibl import bake, directions
from toolchain.assets.mesh import Part


def light_box(size=128, samples=192):
    """Linear radiance from finite diffuse panels in a neutral photography studio."""
    p = directions(1024, 512)
    x, y, z = np.moveaxis(p, -1, 0)
    # Low-value wall behind the camera and a gentle floor bounce.
    env = np.array([0.034, 0.041, 0.056], np.float32) * np.ones_like(p)
    env += np.maximum(0, -y[:, :, None]) ** 2 * [0.13, 0.115, 0.09]
    env += np.maximum(0, y[:, :, None]) ** 2 * [0.14, 0.16, 0.2]
    env += np.exp(-(((y + 0.36) / 0.18) ** 2))[:, :, None] * [0.023, 0.025, 0.03]

    def panel(axis, half_width, half_height, radiance, *, angle=0, fade=0.04, split=False):
        f = np.array(axis, dtype="f4")
        f /= np.linalg.norm(f)
        r = np.cross([0, 1, 0], f).astype("f4")
        r /= np.linalg.norm(r)
        up = np.cross(f, r)
        u = r * np.cos(angle) + up * np.sin(angle)
        v = up * np.cos(angle) - r * np.sin(angle)
        facing = np.maximum(1.0e-4, p @ f)
        sx = (p @ u) / (half_width * facing)
        sy = (p @ v) / (half_height * facing)

        def ramp(t):
            w = np.clip(0.5 + 0.5 * t / fade, 0, 1)
            return w * w * (3 - 2 * w)

        mask = ramp(1 - np.abs(sx)) * ramp(1 - np.abs(sy))
        if split:
            mask *= ramp(abs(sx) - 0.018)
        env[:] += np.asarray(radiance) * mask[..., None]

    # Broad key, two narrow edge lights and a graduated upper fill.
    panel([-0.79, 0.93, 0.58], 0.68, 0.33, [3.9, 3.7, 3.46], angle=-0.28, fade=0.08, split=True)
    panel([0.84, 0.27, 0.26], 0.17, 0.78, [1.28, 1.59, 2.05], angle=0.09)
    panel([0.28, 0.47, -1], 0.57, 0.16, [4.28, 4.9, 5.7], angle=0.18)
    panel([-0.81, -0.09, -0.72], 0.109, 0.81, [1.54, 1.28, 1.14], angle=0.05)
    panel([0.18, 1, -0.031], 0.66, 0.44, [1.17, 1.18, 1.22], angle=0.27, fade=0.4)
    panel([0.02, -0.61, 0.72], 0.64, 0.22, [0.28, 0.26, 0.25], angle=-0.09, fade=0.65)
    # A neutral card in the default tile reflection makes dark base colours
    # legible without putting a white key on top of a varnished surface.
    panel([0.40, 0.21, 0.90], 0.33, 0.28, [0.58, 0.58, 0.58], angle=-0.12, fade=0.55)
    return bake(env, size, samples=samples)


def _grid(mesh, pos, n, uv):
    rows, cols = pos.shape[:2]
    part = mesh.parts.setdefault("surface", Part())
    q = np.arange(rows * cols).reshape(rows, cols)[:-1, :-1].reshape(-1, 1)
    indices = len(part.position) + q + [0, 1, 1 + cols, 0, 1 + cols, cols]
    part.indices.extend(indices.ravel().tolist())
    part.position.extend(pos.reshape(-1, 3).tolist())
    part.normal.extend(n.reshape(-1, 3).tolist())
    part.color.extend([[255] * 4] * (rows * cols))
    part.uvs.extend(uv.reshape(-1, 2).tolist())


def lathe():
    mesh = Mesh("Turned")
    # Machine a fine pair of grooves into the upper cap. Use exact
    # derivatives of the profile, including the inset shoulders.
    cuts = [(0.35, 0.038, 0.026), (0.441, 0.015, 0.009)]
    base = np.linspace(-pi / 2 + 0.0001, pi / 2 - 0.0001, 69)
    a = np.unique(np.concatenate([base] + [np.linspace(at - w, at + w, 11) for at, w, _ in cuts]))
    u = np.linspace(0, 1, 128 + 1)
    phi, lon = np.meshgrid(a, (u - 0.5) * (2 * pi), indexing="ij")
    sn, cs = np.sin(phi), np.cos(phi)
    s, c = np.sin(lon), np.cos(lon)
    axis = np.stack([s * cs, sn, c * cs], -1)
    tangent = np.stack([-s * sn, cs, -c * sn], -1)
    r = np.ones_like(phi)
    dr = np.zeros_like(r)
    for at, width, depth in cuts:
        t = np.clip((phi - at) / width, -1, 1) * pi
        r -= depth * 0.5 * (1 + np.cos(t))
        dr += depth * 0.5 * pi / width * np.sin(t)
    n = axis - (dr / r)[..., None] * tangent
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    _grid(mesh, axis * r[..., None], n, np.stack([0.5 + lon / (2 * pi), 0.5 - phi / pi], -1))
    return _encode(mesh)


def tile():
    mesh = Mesh("Tile")
    size = np.array([1, 1, 0.105])
    radius = 0.083
    for i in range(3):
        for sign in (-1, 1):

            def steps(length):
                edge = np.linspace(length - radius, length, 9)
                return np.r_[-edge[::-1], edge]

            u, v = (i + 1) % 3, (i + 2) % 3
            s, t = np.meshgrid(steps(size[u]), steps(size[v]))
            points = np.empty((*s.shape, 3))
            points[..., i], points[..., u], points[..., v] = sign * size[i], s * sign, t
            anchor = np.clip(points, -size + radius, size - radius)
            n = points - anchor
            n /= np.linalg.norm(n, axis=-1, keepdims=True)
            p = anchor + n * radius
            _grid(mesh, p, n, np.stack([0.5 + s * 0.5, 0.5 - t * 0.5], -1))
    return _encode(mesh)


def _encode(mesh):
    # Neutral white; explicit tangents support a later anisotropic override.
    return BinaryScene(mesh, materials={"surface": dict(roughness=0.38, anisotropy=0)}).bytes()


def main():
    """python -m toolchain.inspection.bake_swatches NEW_DIRECTORY"""
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    for name, fn in (("sphere.glb", lathe), ("tile.glb", tile), ("studio.ibl", light_box)):
        with (args.out / name).open("xb") as stream:
            stream.write(fn())


if __name__ == "__main__":
    main()
