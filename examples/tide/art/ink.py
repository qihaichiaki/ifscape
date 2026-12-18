"""Small, deterministic cut-paper drawing helpers for Tidekeeper.

Units in assets are design pixels. All curves, tints and particles are generated
at source resolution with supersampling to avoid vertical seams in the atlas.
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from math import cos, sin, pi, hypot
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent.parent
if (ROOT / "toolchain/paths.py").is_file():
    sys.path.insert(0, str(ROOT))
    from toolchain.paths import TOOLS
    sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image, ImageDraw, ImageColor

ASSETS = PROJECT / 'assets'
TAU = 2 * pi


@lru_cache(None)
def rgba(color):
    return ImageColor.getcolor(color, 'RGBA') if isinstance(color, str) else tuple(color)


def mix(a, b, k):
    return tuple(round(x + k * (y - x)) for x, y in zip(rgba(a), rgba(b)))


def flow(start, *segments, steps=22):
    """Chain cubic Béziers using (cx,cy,cx,cy,x,y) tuples."""
    out = [start]
    for segment in segments:
        if len(segment) == 2:
            out.append(segment)
            continue
        x, y = out[-1]
        a, b, c, d, u, v = segment
        for i in range(1, steps + 1):
            t = i / steps
            w = 1 - t
            out.append((w**3*x + 3*w*t*(w*a + t*c) + t**3*u,
                        w**3*y + 3*w*t*(w*b + t*d) + t**3*v))
    return out


def taper(path, widths):
    """Ribbon outline from a sampled spine and widths interpolated by length."""
    n = len(path)
    l, r = [], []
    for i, (x, y) in enumerate(path):
        a, b = path[max(0, i-1)]
        c, d = path[min(n-1, i+1)]
        j = i * (len(widths) - 1) / (n-1)
        k = min(len(widths)-2, int(j))
        w = widths[k] + (j-k)*(widths[k + 1]-widths[k])
        s = w / max(.001, hypot(d-b, c-a)) / 2
        dx, dy = (d-b)*s, (a-c)*s
        l.append((x + dx, y + dy))
        r.append((x - dx, y - dy))
    return l + r[::-1]


def arc(x, y, rx, ry=None, start=0, end=TAU, steps=72):
    if ry is None:
        ry = rx
    return [(x + rx * cos(t), y + ry * sin(t))
            for t in (start + (end-start)*i/steps for i in range(steps+1))]


def gradient(size, stops, horizontal=False):
    """Stops are fractions, e.g. [(0, '#ffe'), (.4, '#ffcd72'), (1, '#e66')]."""
    n = size[0 if horizontal else 1]
    pos, colors = zip(*stops)
    channels = zip(*(rgba(c) for c in colors))
    data = np.stack([np.interp(np.linspace(0, 1, n), pos, v) for v in channels], -1)
    return Image.fromarray(data.astype('uint8').reshape((1, n, 4) if horizontal else (n, 1, 4))).resize(size)


class Ink:
    """RGBA canvas. Translucent layers use an explicit alpha composite."""

    def __init__(self, w, h, scale=2, background=None):
        self.w, self.h, self.s = w, h, scale
        self.im = Image.new('RGBA', (w*scale, h*scale), background)
        self.pen = ImageDraw.Draw(self.im)
        self.matrix = (scale, 0, 0, scale, 0, 0)
        self.unit = scale

    def pt(self, x, y):
        a, b, c, d, e, f = self.matrix
        return round(x*a+y*c+e), round(x*b+y*d+f)

    @contextmanager
    def at(self, x=0, y=0, sx=1, sy=None, angle=0):
        if sy is None:
            sy = sx
        saved, unit = self.matrix, self.unit
        a, b, c, d, e, f = saved
        u, v = cos(angle), sin(angle)
        self.matrix = (sx*(a*u+c*v), sx*(b*u+d*v),
                       sy*(c*u-a*v), sy*(d*u-b*v), *self.pt(x, y))
        self.unit *= abs(sx)
        yield self
        self.matrix, self.unit = saved, unit

    def path(self, points, color, stroke=None, width=1):
        path = [self.pt(*p) for p in points]
        if color is not None:
            self.pen.polygon(path, fill=rgba(color))
        if stroke is not None:
            self.pen.line(path+[path[0]], fill=rgba(stroke),
                          width=max(1, round(width*self.unit)), joint='curve')

    def shade(self, points, stops, horizontal=False):
        path = [self.pt(*p) for p in points]
        xs, ys = zip(*path)
        x, y = max(0, min(xs)), max(0, min(ys))
        w, h = min(max(xs)+1, self.im.width)-x, min(max(ys)+1, self.im.height)-y
        if w <= 0 or h <= 0:
            return
        mask = Image.new('L', (w, h))
        ImageDraw.Draw(mask).polygon([(u-x, v-y) for u, v in path], 255)
        self.im.paste(gradient((w, h), stops, horizontal), (x, y), mask)

    def line(self, points, color, width=1):
        self.pen.line([self.pt(*p) for p in points], fill=rgba(color),
                      width=max(1, round(width * self.unit)), joint='curve')

    def rect(self, box, color):
        a, b, c, d = box
        self.path([(a, b), (c, b), (c, d), (a, d)], color)

    def dot(self, x, y, r, color, stroke=None, width=1):
        a, b = self.pt(x, y)
        z = max(1, round(abs(r*self.unit)))
        self.pen.ellipse((a-z,b-z,a+z,b+z), fill=rgba(color) if color else None,
                         outline=rgba(stroke) if stroke else None,
                         width=max(1, round(width*self.unit)))

    def glow(self, x, y, r, color, alpha=.55, height=1, sharpness=2):
        a, b = self.pt(x, y)
        w = max(1, round(abs(r*self.unit)))
        h = max(1, round(w * height))
        glow = radial(w, h, rgba(color), round(alpha*255), sharpness)
        self.im.alpha_composite(glow, (a-w, b-h))

    def star(self, x, y, r, color, aspect=.75):
        with self.at(x, y, r*aspect, r):
            self.path(flow((0,-1), (.09,-.13,.16,-.09,1,0),
                           (.16,.09,.09,.13,0,1), (-.09,.13,-.16,.09,-1,0),
                           (-.16,-.09,-.09,-.13,0,-1), steps=6), color)

    def finish(self, size=None):
        return self.im.resize(size or (self.w, self.h), Image.Resampling.LANCZOS)

    def save(self, name, size=None):
        save(self.finish(size), name)


@lru_cache(100)
def radial(w, h, color, a, power):
    xx, yy = np.linspace(-1, 1, 2*w, dtype='float32'), np.linspace(-1, 1, 2*h, dtype='float32')
    strength = np.clip(1 - np.hypot(xx[None,:], yy[:,None]), 0, 1)**power
    glow = Image.new('RGBA', (w*2, h*2), color)
    glow.putalpha(Image.fromarray((strength*a).astype('uint8')))
    return glow


def save(image, name):
    out = ASSETS / (name + '.png')
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, compress_level=8)
    print(f"{name:28} {image.width:4}×{image.height:<4} {out.stat().st_size//1024:4} KiB")


def sheet(name, cols, rows, size, fn):
    w, h = size
    atlas = Image.new('RGBA', (w*cols, h*rows))
    for i in range(cols*rows):
        frame = fn(i*TAU/(cols*rows))
        atlas.paste(frame.resize((w,h), Image.Resampling.LANCZOS),
                    (w*(i%cols), h*(i//cols)))
    save(atlas, name)
