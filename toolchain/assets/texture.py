"""Deterministic periodic fields and glTF surface maps. All lengths are in metres."""
from io import BytesIO
import numbers
import re

import numpy as np
from PIL import Image


def rgb(value):
    """Decode a hex swatch to normalized sRGB, or pass through a numeric palette."""
    if isinstance(value, str):
        if not re.fullmatch("#?[0-9a-fA-F]{6}", value):
            raise ValueError("Expected an RGB hex color")
        return np.frombuffer(bytes.fromhex(value.lstrip("#")), np.uint8).astype(np.float32) / 255
    return np.asarray(value, dtype=np.float32)


def blend(a, b, mask):
    """Interpolate two RGB fields by a per-pixel mask."""
    a = rgb(a)
    return a + (rgb(b) - a) * np.asarray(mask, dtype=np.float32)[..., None]


def smooth(a, b, x):
    if b == a:
        raise ValueError("Ramp endpoints must be distinct")
    f = np.clip((x - a) / (b - a), 0, 1)
    return f * f * (3 - 2 * f)


def png(data):
    """Encode a normalized grayscale, RGB or RGBA field."""
    data = np.asarray(data)
    if not np.isfinite(data).all():
        raise ValueError("Non-finite color")
    quantized = np.rint(np.clip(data, 0, 1) * 255).astype(np.uint8)
    out = BytesIO()
    Image.fromarray(quantized).save(out, format="PNG", compress_level=4)
    return out.getvalue()


def _pair(value, *, label, upper=4096):
    pair = (value, value) if isinstance(value, numbers.Integral) else value
    if not isinstance(pair, (list, tuple)) or len(pair) != 2 or any(
        type(n) is not int or not 1 <= n <= upper for n in pair
    ):
        raise ValueError(f"{label} must be an integer or pair in [1, {upper}]")
    return pair


class Tile:
    """A texture grid with UV centres from left to right, top to bottom.

    Noise is a pure function of the seed and the named stream, independent of
    iteration order. Warp by periodic UV offsets to keep the seams continuous.
    """

    def __init__(self, size, *, span=1.0, seed=0):
        self.width, self.height = _pair(size, label="Texture size")
        self.shape = self.height, self.width
        dimensions = np.asarray(span, dtype=float)
        if dimensions.shape not in ((), (2,)) or not (np.isfinite(dimensions) & (dimensions > 0)).all():
            raise ValueError("Physical span must be a positive finite value or pair")
        self.span = np.broadcast_to(dimensions, (2,))
        self.seed = seed
        self.u, self.v = np.meshgrid(
            (np.arange(self.width, dtype=np.float32) + .5) / self.width,
            (np.arange(self.height, dtype=np.float32) + .5) / self.height,
        )

    def _frame(self, cells, offset):
        w, h = cells
        x = (self.u + offset[0]) * w
        y = (self.v + offset[1]) * h
        i, j = np.floor(x), np.floor(y)
        return i.astype(np.int32) % w, j.astype(np.int32) % h, x - i, y - j

    def noise(self, cells, stream=0, *, octaves=1, gain=.5, offset=(0, 0)):
        """Tileable value noise in [-1,1]. Cell counts double per octave."""
        w, h = _pair(cells, label="Cell count")
        if not (type(octaves) is int and 1 <= octaves <= 12 and 0 <= gain <= 1):
            raise ValueError("Expected 1..12 octaves with gain in [0,1]")
        if max(w, h) * 2 ** (octaves - 1) > 4096:
            raise ValueError("Highest octave exceeds 4096 cells")
        rng = np.random.default_rng((self.seed, stream))
        result = np.zeros(self.shape, np.float32)
        amplitude = 1.
        weight = 0.
        for _ in range(octaves):
            table = 2 * rng.random((h, w), dtype=np.float32) - 1
            i, j, x, y = self._frame((w, h), offset)
            u, v = smooth(0., 1., x), smooth(0., 1., y)
            k, l = (i + 1) % w, (j + 1) % h
            top = table[j, i] * (1 - u) + table[j, k] * u
            bottom = table[l, i] * (1 - u) + table[l, k] * u
            result += amplitude * (top * (1 - v) + bottom * v)
            weight += amplitude
            amplitude *= gain
            w, h = w * 2, h * 2
        return result / weight

    def cells(self, count, stream=0, *, jitter=.85, offset=(0, 0)):
        """Return distance to the closest site, F2-F1, and a stable tone per cell."""
        w, h = _pair(count, label="Cell count")
        if not 0 <= jitter <= 1:
            raise ValueError("Expected a jitter in [0,1]")
        table = np.random.default_rng((self.seed, stream)).random((3, h, w), dtype=np.float32)
        i, j, x, y = self._frame((w, h), offset)
        a = b = np.full(self.shape, np.inf, np.float32)
        tone = np.zeros(self.shape, np.float32)
        # A 5x5 neighbourhood covers the second closest site even for
        # extreme jitter. At zero jitter the result is a square grid.
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                k, l = (i + dx) % w, (j + dy) % h
                u = dx + .5 + jitter * (table[0, l, k] - .5) - x
                v = dy + .5 + jitter * (table[1, l, k] - .5) - y
                d = u * u + v * v
                tone = np.where(d < a, table[2, l, k], tone)
                a, b = np.minimum(a, d), np.minimum(b, np.maximum(a, d))
        return np.sqrt(a), np.sqrt(b) - np.sqrt(a), tone

    def scalar(self, field):
        value = np.broadcast_to(np.asarray(field, dtype=np.float32), self.shape)
        if not np.isfinite(value).all():
            raise ValueError("Non-finite texture channel")
        return value

    def normal(self, height):
        """Central differences wrap at every edge. Green points along increasing V."""
        field = self.scalar(height)
        slopes = []
        for axis, length in ((1, self.span[0]), (0, self.span[1])):
            slope = np.roll(field, 1, axis) - np.roll(field, -1, axis)
            slopes.append(slope * float(self.shape[axis] / (2 * length)))
        vector = np.stack([*slopes, np.ones_like(field)], axis=-1)
        return .5 + .5 * vector / np.linalg.norm(vector, axis=-1, keepdims=True)

    def material(self, color, *, roughness=.7, metallic=0., occlusion=1., height=None):
        """Return material slots ready for BinaryScene or separate texture files."""
        base = np.broadcast_to(rgb(color), (*self.shape, 3))
        channels = [self.scalar(x) for x in (occlusion, roughness, metallic)]
        fields = dict(texture=png(base), orm=png(np.stack(channels, axis=-1)), roughness=1., metallic=1.)
        if height is not None:
            fields["normal"] = png(self.normal(height))
        return fields
