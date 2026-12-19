"""Rebuild the bubble sprite and synthesise the two notes in a fresh directory."""

import argparse
import struct
import wave
import zlib
from pathlib import Path

import numpy as np


def bubble(path):
    # Film interference wraps around the rim. A narrow highlight catches
    # the same moon as the sky in the scene.
    n = 160
    y, x = np.mgrid[-1:1:n*1j, -1:1:n*1j]
    r = np.hypot(x, y)
    d = .867-r
    hue = 3*np.arctan2(y, x) + 10*d
    film = .76 + .24*np.cos(hue[..., None]+[.36, 2.26, 4.94])
    def bell(v):
        return np.exp(-v*v)
    def gleam(cx, cy, w, h, lean=0.):
        return bell((x-cx)/w)*bell((y-cy+lean*(x-cx))/h)
    light = (1.2*gleam(-.436, -.498, .125, .067, .7)
             + gleam(-.244, -.615, .034, .029)
             + .88*gleam(.315, .596, .166, .039, .57))
    op = .92*bell(d/.019) + .32*bell((d-.06)/.044) + .22*bell(d/.1)
    op += .011*(d > 0) + light
    pixels = np.dstack((film+light[..., None]*.68, op))
    rows = np.rint(np.clip(pixels, 0, 1)*255).astype('u1')
    data = b''.join(b'\0'+row.tobytes() for row in rows)
    def chunk(name, payload):
        return struct.pack('>I', len(payload))+name+payload+struct.pack('>I', zlib.crc32(name+payload))
    path.write_bytes(b'\x89PNG\r\n\x1a\n'
                     + chunk(b'IHDR', struct.pack('>IIBBBBB', n, n, 8, 6, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(data, 9))+chunk(b'IEND', b''))


def note(path, crystal):
    rate = 24000
    t = np.arange(int(rate*(.88 if crystal else .22))) / rate
    if crystal:
        partials = [(1., 1., .20), (.21, 2.01, .128), (.32, 2.697, .088), (.11, 4.07, .064)]
        y = sum(a*np.sin(2*np.pi*523.25*k*t)*np.exp(-t/decay) for a, k, decay in partials)
        y += .135*np.sin(2*np.pi*1045.*t)*np.exp(-t/.18)
    else:
        phi = 2*np.pi*(645*t - 20.*(1.-np.exp(-t/.043)))
        y = (np.sin(phi)+.2*np.sin(1.994*phi))*np.exp(-t/.056)
    y *= (1.-np.exp(-t/.007))*np.minimum(1., (t[-1]-t)*35)
    with wave.open(str(path), 'wb') as f:
        f.setparams((1, 2, rate, 0, 'NONE', 'NONE'))
        f.writeframes(np.rint(y*24500/np.max(np.abs(y))).astype('<i2').tobytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    target = parser.parse_args().out
    target.mkdir(parents=True, exist_ok=True)
    files = [target/f for f in ("bubble.png", "drop.wav", "chime.wav")]
    if any(f.exists() or f.is_symlink() for f in files):
        parser.error("Choose a directory without existing bubble.png, drop.wav and chime.wav")
    bubble(files[0])
    note(files[1], False)
    note(files[2], True)
