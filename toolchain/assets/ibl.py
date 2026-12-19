"""Offline GGX prefilter, correlated Smith DFG and diffuse spherical harmonics."""
from __future__ import annotations

from functools import lru_cache
from math import log2, pi
from pathlib import Path

import numpy as np

from .iblfile import HEADER, LUT, MAGIC, SIZES


def directions(width, height, start=0, stop=None):
    """Centre faces -Z. Longitude increases towards +X, row zero is north."""
    lon = ((np.arange(width)+.5)/width-.5)*2*pi
    lat = (.5-(np.arange(start, stop if stop is not None else height)+.5)/height)*pi
    c = np.cos(lat[:, None])
    x = c*np.sin(lon)
    y = np.broadcast_to(np.sin(lat[:, None]), x.shape)
    z = -c*np.cos(lon)
    return np.stack((x, y, z), axis=-1).astype(np.float32)


def _diffuse(image):
    # Project onto the real SH basis with exact row solid angles. Fold
    # the clamped-cosine kernel, 1/pi and basis normalizations into storage.
    h, w = image.shape[:2]
    solid = -np.diff(np.cos(np.linspace(0, pi, h+1)))*(2*pi/w)
    coeff = np.zeros((9, 3), np.float64)
    for i in range(0, h, 32):
        top = min(i+32, h)
        x, y, z = directions(w, h, i, top).transpose(2, 0, 1)
        basis = np.stack((np.ones_like(y), y, z, x, x*y, y*z, 3*z*z-1, z*x, x*x-y*y))
        irradiance = image[i:top]*solid[i:top, None, None]
        coeff += np.einsum("iyx,yxc->ic", basis, irradiance)
    weights = np.array([1, 2, 2, 2, 15/4, 15/4, 5/16, 15/4, 15/16])/(4*pi)
    return (coeff*weights[:, None]).astype(np.float32)


def _half_vectors(count, roughness):
    # A fixed low-discrepancy pattern over the GGX half-vector distribution.
    i = np.arange(count)
    radical = sum(((i >> k) & 1)*2.**(-k-1) for k in range(count.bit_length()))
    phi = 2*pi*radical
    t = (i+.5)/count
    z = np.sqrt((1-t)/(1+(roughness**4-1)*t))
    ring = np.sqrt(np.maximum(0, 1-z*z))
    return np.cos(phi)*ring, np.sin(phi)*ring, z


@lru_cache(maxsize=1)
def _integration():
    # At each (NoV, perceptual roughness) store the coefficients of F0
    # and F90 for Schlick Fresnel with height-correlated Smith visibility.
    samples = 1024
    grid = (np.arange(LUT)+.5)/LUT
    nv = grid[:, None]
    vx = np.sqrt(1-nv*nv)
    table = np.empty((LUT, LUT, 2), np.float32)
    for row, rough in enumerate(grid):
        hx, _, nh = _half_vectors(samples, rough)
        vh = np.maximum(0, vx*hx+nv*nh)
        nl = np.maximum(0, 2*vh*nh-nv)
        a2 = rough**4
        denominator = nl*np.sqrt(nv*nv*(1-a2)+a2)+nv*np.sqrt(nl*nl*(1-a2)+a2)
        weight = 2*nl*vh/(denominator*nh)
        grazing = (1-np.minimum(1, vh))**5
        table[row, :, 0] = (weight*(1-grazing)).mean(axis=1)
        table[row, :, 1] = (weight*grazing).mean(axis=1)
    return table.astype("<f2").tobytes()


def _cube(face, n):
    # OpenGL cube lookup. The first uploaded row is t=0.
    v, u = np.mgrid[0:n, 0:n].astype(np.float32)
    u = (u+.5)*(2/n)-1
    v = (v+.5)*(2/n)-1
    o = np.ones_like(u)
    axes = ((o, -v, -u), (-o, -v, u), (u, o, v), (u, -o, -v), (u, -v, o), (-u, -v, -o))
    points = np.stack(axes[face], -1)
    return (points/np.sqrt(1+u*u+v*v)[..., None]).reshape(-1, 3)


def _latlong(image, vectors):
    h, w = image.shape[:2]
    x, y, z = np.moveaxis(vectors, -1, 0)
    u = np.arctan2(x, -z)*np.float32(w/(2*pi)) + (w-1)*.5
    v = np.clip(np.arccos(np.clip(y, -1, 1))*np.float32(h/pi)-.5, 0, h-1)
    i = np.floor(u).astype(np.int32)
    j = np.floor(v).astype(np.int32)
    a, b = (u-i).astype(np.float32)[..., None], (v-j).astype(np.float32)[..., None]
    i1, j1 = (i+1) % w, np.minimum(j+1, h-1)
    i %= w
    return (image[j, i]*(1-a)+image[j, i1]*a)*(1-b)+(image[j1, i]*(1-a)+image[j1, i1]*a)*b


def _pyramid(image):
    levels = [image]
    while min(image.shape[:2]) > 4:
        h, w = image.shape[:2]
        if h % 2 or w % 2:
            # Even out non-power-of-two panoramas before the next 2x box.
            from PIL import Image
            size = (w+w % 2, h+h % 2)
            image = np.stack([np.asarray(Image.fromarray(image[..., i]).resize(size, Image.Resampling.BILINEAR))
                              for i in range(3)], axis=2)
            h, w = image.shape[:2]
        weights = np.sin((np.arange(h)+.5)*pi/h).astype(np.float32)
        s = (weights[0::2]+weights[1::2])[:, None, None]*2
        a = image[0::2, 0::2]+image[0::2, 1::2]
        b = image[1::2, 0::2]+image[1::2, 1::2]
        image = (a*weights[0::2, None, None]+b*weights[1::2, None, None])/s
        levels.append(image)
    return levels


def _specular(pyramid, vectors, rough, samples):
    # For the prefiltered radiance assume V=N=R. The footprint from the
    # GGX pdf selects a filtered source level to preserve small bright lamps.
    hx, hy, nh = _half_vectors(samples, rough)
    nl = 2*nh*nh-1
    ok = nl > 0
    xx, yy, zz = [a[ok].astype(np.float32) for a in (2*hx*nh, 2*hy*nh, nl)]
    alpha2 = rough**4
    pdf = alpha2/(4*pi*((alpha2-1)*nh[ok]**2+1)**2)
    h, w = pyramid[0].shape[:2]
    lod = .5*np.log2(w*h/(4*pi*samples*pdf))
    levels = np.clip(np.rint(lod), 0, len(pyramid)-1).astype(int)
    groups = [(level, np.where(levels == level)[0]) for level in np.unique(levels)]
    weights = zz/zz.sum()
    out = np.zeros_like(vectors)
    batch = max(64, 131072//samples)
    for start in range(0, len(vectors), batch):
        n = vectors[start:start+batch]
        # Closed-form tangent frame, including the negative Z pole.
        x, y, z = n.T
        s = np.copysign(np.float32(1), z)
        a = -1/(s+z)
        tangent = np.stack((1+s*x*x*a, s*x*y*a, -s*x), axis=-1)
        bitangent = np.stack((x*y*a, s+y*y*a, -y), axis=-1)
        tile = out[start:start+batch]
        for level, indices in groups:
            rays = (tangent[:, None]*xx[indices, None]+bitangent[:, None]*yy[indices, None]
                    + n[:, None]*zz[indices, None])
            values = _latlong(pyramid[level], rays)
            tile += np.einsum("nsc,s->nc", values, weights[indices])
    return out


def bake(rgb, size=128, *, samples=192, exposure=0.0, base_faces=None) -> bytes:
    """Bake linear floating-point RGB radiance, clamped to finite RGBA16F."""
    if type(size) is not int or size not in SIZES:
        raise ValueError(f"Cube face size must be one of {SIZES}")
    if type(samples) is not int or not 16 <= samples <= 4096 or not -24 <= exposure <= 24:
        raise ValueError("Expected 16..4096 samples and exposure within +/-24 stops")
    image = np.asarray(rgb, dtype=np.float32)
    if (image.ndim != 3 or image.shape[2] != 3 or image.shape[1] != 2*image.shape[0]
            or not 2 <= image.shape[0] <= 4096 or not np.isfinite(image).all() or image.min() < 0):
        raise ValueError("Expected a finite non-negative 2:1 linear RGB panorama up to 8192 x 4096")
    def expose(values):
        return np.minimum(values, 65504/2.**exposure)*np.float32(2.**exposure)
    image = expose(image)
    if base_faces is not None:
        base_faces = np.asarray(base_faces, dtype=np.float32)
        if (base_faces.shape != (6, size, size, 3) or not np.isfinite(base_faces).all()
                or base_faces.min() < 0):
            raise ValueError("Expected six finite linear RGB cube faces")
        base_faces = expose(base_faces)
    levels = size.bit_length()
    diffuse = _diffuse(image)
    data = bytearray(HEADER.pack(MAGIC, size, levels, LUT, *diffuse.ravel()))
    data.extend(_integration())
    pyramid = _pyramid(image)
    source = pyramid[max(0, int(log2(image.shape[1]/(size*4))))]
    for level in range(levels):
        edge = size >> level
        rough = level/(levels-1)
        rgba = np.ones((edge*edge, 4), np.float32)
        for face in range(6):
            if level:
                rgb = _specular(pyramid, _cube(face, edge), rough, samples)
            elif base_faces is not None:
                rgb = base_faces[face].reshape(-1, 3)
            else:
                rgb = _latlong(source, _cube(face, edge))
            rgba[:, :3] = np.minimum(rgb, 65504)
            data.extend(rgba.astype("<f2").tobytes())
    return bytes(data)


def bake_file(path: Path, out: Path, size, samples, exposure):
    from .panorama import load
    data = bake(load(path), size, samples=samples, exposure=exposure)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        stream.write(data)
