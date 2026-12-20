"""Indexed, smooth procedural surfaces for Ifscape glTF assets. Right-handed, Y up."""

from __future__ import annotations

from math import cos, sin, tau

import numpy as np

from .mesh import Mesh, Part, frame, linear


def unit_rows(points):
    norms = np.linalg.norm(points, axis=-1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms < 1e-10):
        raise ValueError("Expected finite nonzero vectors")
    return points / norms


def curve_frames(points, reference=(0, 1, 0)):
    """Carry a perpendicular frame down a polyline without Frenet flips at bends."""
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or len(points) < 2:
        raise ValueError("A sweep needs at least two 3D points")
    segments = unit_rows(np.diff(points, axis=0))
    tangents = np.vstack((segments[0], unit_rows(segments[:-1] + segments[1:]), segments[-1]))
    u = np.empty_like(points)
    hint = unit_rows(np.asarray(reference, float))
    if abs(hint @ tangents[0]) > .995:
        hint = np.eye(3)[np.argmin(abs(tangents[0]))]
    u[0] = unit_rows(np.cross(hint, tangents[0]))
    for i in range(1, len(points)):
        # The shortest rotation between two consecutive tangents.
        a, b = tangents[i - 1:i + 1]
        d = 1 + a @ b
        if d < 1e-8:
            raise ValueError("Cannot sweep across a sharp reversal")
        u[i] = u[i - 1] - (u[i - 1] @ b / d) * (a + b)
    return u, np.cross(tangents, u)


def catmull_rom(points, divisions=6):
    """Interpolating open Catmull-Rom, including both endpoints once."""
    key = np.asarray(points, dtype=float)
    if len(key) < 2 or divisions < 1:
        raise ValueError("Need two points and positive subdivisions")
    padded = np.concatenate(([2 * key[0] - key[1]], key, [2 * key[-1] - key[-2]]))
    t = np.arange(divisions, dtype=float).reshape((-1,) + (1,) * (key.ndim - 1)) / divisions
    samples = []
    for i in range(len(key) - 1):
        a, b, c, d = padded[i:i + 4]
        samples.append(b + .5 * t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a))))
    return np.concatenate([*samples, key[-1:]])


class SurfaceMesh(Mesh):
    """Smooth patches coexist with Mesh's hard-edged boxes and polygons."""

    def revolve(self, center, profile, color, sides=64, *, direction=(0, 1, 0), phase=0.0, stretch=(1, 1), crease=60.0):
        """Turn (axial distance, radius) pairs around direction with arc-length UVs.

        Traverse up the outside, then down the inside of a hollow object.
        Close the ends on the axis or repeat the first pair to form a ring.
        Angles above crease (degrees) split normals. Phase is in radians.
        """
        curve = np.asarray(profile, dtype=float)
        origin = np.asarray(center, dtype=float)
        axis = np.asarray(direction, dtype=float)
        scale = np.asarray(stretch, dtype=float)
        if (
            curve.ndim != 2
            or curve.shape[1] != 2
            or len(curve) < 2
            or not np.isfinite(curve).all()
            or np.any(curve[:, 1] < 0)
            or np.any(curve[1:-1, 1] == 0)
            or not np.any(curve[:, 1] > 0)
        ):
            raise ValueError("Expected nonnegative radii, zero only at endpoints")
        if (
            type(sides) is not int
            or sides < 3
            or axis.shape != (3,)
            or origin.shape != (3,)
            or scale.shape != (2,)
            or np.any(scale <= 0)
            or not np.isfinite([*axis, *origin, *scale, phase]).all()
            or not 0 <= crease <= 180
        ):
            raise ValueError("Invalid surface of revolution")
        x, y, z = np.asarray(frame(unit_rows(axis)))
        delta = np.diff(curve, axis=0)
        tangent = unit_rows(delta)
        distance = np.r_[0.0, np.cumsum(np.linalg.norm(delta, axis=1))]
        v = 1 - distance / distance[-1]
        closed = np.array_equal(curve[0], curve[-1]) and curve[0, 1] != 0
        first, last = tangent.copy(), tangent.copy()
        limit = cos(crease * tau / 360)
        smooth = set()
        for i in range(0 if closed else 1, len(tangent)):
            cosine = tangent[i - 1] @ tangent[i]
            if cosine < -1 + 1e-10:
                raise ValueError("Profile reverses direction")
            if cosine >= limit:
                first[i] = last[i - 1] = tangent[i - 1] + tangent[i]
                smooth.add(i)
        u = np.linspace(0, 1, sides + 1)
        angle = (phase + tau * u)[:, None]
        angle[-1] = angle[0]
        a, b = np.sin(angle) * x, np.cos(angle) * z
        radial = a * scale[0] + b * scale[1]
        gradient = a / scale[0] + b / scale[1]
        points, normals, texcoords, faces = [], [], [], []
        count = 0

        def ring(i, slope):
            nonlocal count
            h, r = curve[i]
            at = origin + h * y
            if r == 0:
                # One apex per sector centers its U coordinate. A single
                # welded apex would stretch the UV chart across the seam.
                t = (u[1:] + u[:-1]) * 0.5
                pos = np.broadcast_to(at, (sides, 3))
                n = np.broadcast_to(-np.sign(slope[1]) * y, (sides, 3))
            else:
                t = u
                pos = at + r * radial
                n = slope[0] * gradient - slope[1] * y
            points.append(pos)
            normals.append(n)
            texcoords.append(np.column_stack([t, np.full_like(t, v[i])]))
            start = count
            count += len(t)
            return start + np.arange(sides)

        lower = ring(0, first[0])
        for i in range(len(delta)):
            if i and i not in smooth:
                lower = ring(i, first[i])
            upper = ring(i + 1, last[i])
            if curve[i, 1] > 0:
                faces.append(np.column_stack((lower, lower + 1, upper)))
            if curve[i + 1, 1] > 0:
                faces.append(np.column_stack((lower + int(curve[i, 1] > 0), upper + 1, upper)))
            lower = upper
        self.indexed(
            np.concatenate(points),
            np.concatenate(faces),
            color,
            normals=np.concatenate(normals),
            uv=np.concatenate(texcoords),
        )

    def box_uv(self, material, span=1., *, offset=(0., 0.)):
        """Map one finished slot using metric, axis-aligned planar projections.

        Split vertices only where adjacent triangles select different faces.
        The original surface normals, colors and bone indices are retained.
        """
        source = self.parts[material]
        extent = np.broadcast_to(np.asarray(span, dtype=float), (2,))
        shift = np.broadcast_to(np.asarray(offset, dtype=float), (2,))
        if np.any(extent <= 0) or not (np.isfinite(extent) & np.isfinite(shift)).all():
            raise ValueError("Expected positive UV span and finite offset")
        points = np.asarray(source.position, dtype=float)
        faces = np.asarray(source.indices).reshape(-1, 3)
        a, b, c = points[faces.T]
        normal = np.cross(b - a, c - a)
        axes = np.argmax(abs(normal), axis=1)
        negative = normal[np.arange(len(faces)), axes] < 0
        code = axes * 2 + negative
        indices, inverse = np.unique(faces * 6 + code[:, None], return_inverse=True)
        vertices, sides = np.divmod(indices, 6)
        x, y, z = points[vertices].T
        uv = np.column_stack((
            np.choose(sides, (-z, z, x, -x, x, -x)),
            np.choose(sides, (-y, -y, z, z, -y, -y)),
        ))
        remapped = Part(indices=inverse.ravel().tolist(), uvs=(uv / extent + shift).tolist())
        for name in ("position", "color", "normal", "joints"):
            data = getattr(source, name)
            setattr(remapped, name, [data[i] for i in vertices])
        self.parts[material] = remapped

    def face(self, points, color, **kwargs):
        part = self.parts.get(self.mat)
        if part and part.uvs and kwargs.get("uv") is None:
            kwargs["uv"] = [(0., 0.)] * len(points)
        elif part and not part.uvs and kwargs.get("uv") is not None:
            part.uvs.extend([(0., 0.)] * len(part.position))
        super().face(points, color, **kwargs)

    def indexed(self, vertices, triangles, color, *, normals=None, uv=None):
        """Add triangles. Optional per-vertex hex colors; infer area-weighted normals."""
        points = np.asarray(vertices, float)
        faces = np.asarray(triangles)
        if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
            raise ValueError("Invalid vertex positions")
        n = len(points)
        if (faces.ndim != 2 or faces.shape[1] != 3 or not len(faces) or faces.dtype.kind not in "iu"
                or faces.min() < 0 or faces.max() >= n):
            raise ValueError("Invalid triangle indices")
        if normals is None:
            a, b, c = points[faces.T]
            surface = np.cross(b - a, c - a)
            normals = np.zeros_like(points)
            for index in faces.T:
                np.add.at(normals, index, surface)
        if np.shape(normals) != (n, 3):
            raise ValueError("Need one normal per vertex")
        normals = unit_rows(np.asarray(normals, float))
        colors = [linear(color)] * n if isinstance(color, str) else list(map(linear, color))
        if len(colors) != n:
            raise ValueError("Need one color per vertex")
        if uv is not None and (np.shape(uv) != (n, 2) or not np.isfinite(uv).all()):
            raise ValueError("Need one UV per vertex")
        part = self.parts.setdefault(self.mat, Part())
        first = len(part.position)
        if uv is not None:
            if not part.uvs:
                part.uvs.extend([(0., 0.)] * first)
            part.uvs.extend(uv)
        elif part.uvs:
            part.uvs.extend([(0., 0.)] * n)
        part.position.extend(points)
        part.normal.extend(normals)
        part.color.extend(colors)
        part.joints.extend([self.joint] * n)
        part.indices.extend((faces.astype(np.int64).ravel() + first).tolist())

    def grid(self, grid, color, *, wrap=False, reverse=False, uv_scale=None, normals=None):
        """Connect rows, optionally wrapping the last column onto the first."""
        grid = np.asarray(grid, dtype=float)
        if grid.ndim != 3 or grid.shape[2] != 3 or min(grid.shape[:2]) < 2:
            raise ValueError("Expected an M x N x 3 grid")
        rows, columns = grid.shape[:2]
        if wrap and columns < 3:
            raise ValueError("Wrapped grids need at least three columns")
        if wrap and uv_scale is not None:
            raise ValueError("For a UV seam provide a duplicated column and matching normals")
        starts = np.arange((rows - 1) * columns).reshape(rows - 1, columns)
        ends = np.roll(starts, -1, axis=1)
        if not wrap:
            starts, ends = starts[:, :-1], ends[:, :-1]
        a, b = starts.ravel(), ends.ravel()
        faces = np.stack((a, b, a + columns, b, b + columns, a + columns), axis=-1).reshape(-1, 3)
        uv = None
        if uv_scale is not None:
            u, v = np.meshgrid(np.linspace(0, uv_scale[0], columns), np.linspace(0, uv_scale[1], rows))
            uv = np.stack((u, v), axis=-1).reshape(-1, 2)
        if not isinstance(color, str):
            color = np.broadcast_to(color, (rows, columns)).ravel()
        if normals is not None:
            normals = np.asarray(normals, dtype=float).reshape(-1, 3)
        self.indexed(grid.reshape(-1, 3), faces[:, ::-1] if reverse else faces, color, normals=normals, uv=uv)

    def sweep(self, path, radii, color, sides=8, *, reference=(0, 1, 0), caps=False, twist=0.):
        """Open tube with round or elliptical cross sections. Radii are positive."""
        path = np.asarray(path, dtype=float)
        u, v = curve_frames(path, reference)
        radii = np.asarray(radii, dtype=float)
        if radii.ndim == 1:
            radii = radii[:, None]
        radii = np.broadcast_to(radii, (len(path), 2))
        if np.min(radii) <= 0 or sides < 3:
            raise ValueError("Tube requires positive radii and at least three sides")
        u, v = u * radii[:, :1], v * radii[:, 1:]
        angles = np.arange(sides) * (tau / sides) + np.broadcast_to(twist, len(path))[:, None]
        grid = path[:, None] + np.cos(angles)[..., None] * u[:, None] + np.sin(angles)[..., None] * v[:, None]
        colors = np.broadcast_to(color, len(path))
        self.grid(grid, colors[:, None], wrap=True)
        if caps:
            for i in (0, -1):
                self.face(list(map(tuple, grid[i])), colors[i], reverse=i == 0)

    def ellipsoid(self, center, scale, color, sides=16, layers=10):
        """Smooth ellipsoid with single, non-degenerate poles."""
        if min(scale) <= 0 or sides < 3 or layers < 2:
            raise ValueError("Invalid ellipsoid")
        points = [(0., -1., 0.)]
        indices = []
        for k in range(1, layers):
            a = k * tau / (2 * layers)
            points.extend((sin(a) * cos(tau * i / sides), -cos(a), sin(a) * sin(tau * i / sides))
                          for i in range(sides))
        points.append((0., 1., 0.))
        for i in range(sides):
            a, b = 1 + i, 1 + (i + 1) % sides
            indices.append((0, a, b))
            for _ in range(layers - 2):
                indices.extend(((a, a + sides, b), (b, a + sides, b + sides)))
                a += sides
                b += sides
            indices.append((len(points) - 1, b, a))
        xyz = np.asarray(points)
        self.indexed(xyz * scale + center, indices, color, normals=xyz / scale)
