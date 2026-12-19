"""Bake scenery along the same centripetal path as ifscape::Path3D."""
from __future__ import annotations

import numpy as np

from .surface import unit_rows


class Route:
    """Vectorized distance samples. Coordinates are in metres, Y up, -Z forward."""

    def __init__(self, definition):
        closed = bool(definition.get("closed", False)) if isinstance(definition, dict) else False
        points = definition["points"] if isinstance(definition, dict) else definition
        data = np.asarray(points, dtype=np.float32).astype(float)
        if (data.ndim != 2 or data.shape[1] != 3 or not np.isfinite(data).all()
                or not 2 + int(closed) <= len(data) <= 65536):
            raise ValueError("Expected 2..65536 finite XYZ points (3 for loops)")
        self.closed = closed
        if closed:
            padded = np.vstack((data[-1:], data, data[:2]))
        else:
            padded = np.vstack((2*data[0]-data[1], data, 2*data[-1]-data[-2]))
        chords = np.diff(padded, axis=0)
        intervals = np.sqrt(np.linalg.norm(chords, axis=1))[:, None]
        if (intervals <= .001).any():
            raise ValueError("A pair of consecutive route points coincide")
        x, y, z = chords[:-2], chords[1:-1], chords[2:]
        h, k, l = intervals[:-2], intervals[1:-1], intervals[2:]
        c = (x/h - (x+y)/(h+k) + y/k)*k
        end = (y/k - (y+z)/(k+l) + z/l)*k
        if np.min(np.linalg.norm(np.vstack((c, end)), axis=1)) <= 1e-9:
            raise ValueError("A route cannot double back at a knot")
        self.a, self.b = c + end - 2*y, 3*y - 2*c - end
        self.c, self.d = c, padded[1:-2]
        # As in Path3D, use 16 short arcs per span, with three Gauss nodes per arc.
        indices = np.arange(16*len(y))
        ds = self._integral(indices//16, (indices%16)/16, (indices%16+1)/16)
        self._distances = np.r_[0., np.cumsum(ds)]
        self.knots = self._distances[::16]
        self.length = float(self.knots[-1])

    def _speed(self, i, t):
        t = t[..., None]
        return (self.a[i]*(3*t)+2*self.b[i])*t+self.c[i]

    def _integral(self, i, lo, hi):
        half = (hi-lo)/2
        center = lo+half
        u = .7745966692414834*half

        def speed(t):
            return np.linalg.norm(self._speed(i, t), axis=-1)

        return (5*(speed(center-u)+speed(center+u))+8*speed(center))*(half/9)

    def at(self, distance):
        """Sample positions and unit forward vectors at one distance or a NumPy array."""
        d = np.asarray(distance, dtype=float)
        if not np.isfinite(d).all():
            raise ValueError("Expected finite route distances")
        d = d % self.length if self.closed else np.clip(d, 0, self.length)
        j = np.clip(np.searchsorted(self._distances, d, side="right")-1, 0, len(self._distances)-2)
        i = j//16
        a, b = (j % 16)/16, (j % 16+1)/16
        left = self._distances[j]
        t = a+(d-left)/((self._distances[j+1]-left)*16)
        for _ in range(3):
            correction = self._integral(i, a, t)-(d-left)
            t = np.clip(t-correction/np.linalg.norm(self._speed(i, t), axis=-1), a, b)
        direction = unit_rows(self._speed(i, t))
        t = t[..., None]
        position = ((self.a[i]*t+self.b[i])*t+self.c[i])*t+self.d[i]
        return position, direction

    def offset(self, distance, lateral=0, height=0):
        """Place scenery at a signed horizontal distance and vertical height above the path."""
        p, f = self.at(distance)
        right = unit_rows(np.cross(f, np.array([0., 1., 0.])))
        return p + np.asarray(lateral)[..., None]*right + np.asarray(height)[..., None]*[0., 1., 0.]

    def samples(self, spacing):
        if not np.isfinite(spacing) or spacing <= 0:
            raise ValueError("Expected positive sample spacing")
        d = np.linspace(0, self.length, 1+int(np.ceil(self.length/spacing)))
        p, f = self.at(d)
        return d, p, f
