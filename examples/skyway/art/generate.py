"""Rebuild original Skyway illustrations and bell sounds with Python and Pillow."""
from math import exp, sin, tau
from io import BytesIO
import argparse
import json
import random
import struct
import wave

from inks import ASSETS, GENERATED
from post import gates, stationery
from clouds import paint_sky
from stations import lighthouse, mill, orchard


def cue(name, notes):
    # Round soft-attack brass chimes with a fifth and two detuned partials.
    rate = 22050
    data = bytearray()
    rng = random.Random(947)
    end = max(start for start, _ in notes) + .57
    wind = 0.
    for i in range(int(rate * end)):
        t = i / rate
        value = 0.
        for delay, semitones in notes:
            u = t-delay
            if u < 0:
                continue
            f = 440 * 2**(semitones / 12)
            p = tau * f * u
            hit = (1-exp(-u*250)) * exp(-u*7.4)
            value += hit*(sin(p) + .28*sin(1.5*p) + exp(-u*8)*(.14*sin(2.003*p) + .12*sin(4.01*p)))
        if name == "gust":
            wind = .83*wind + .17*rng.uniform(-1, 1)
            value += sin(t*tau*.5/end)**3 * (.68*wind + .17*sin(tau*(460*t+450*t*t)))
        value *= max(0, min(1, (end-t)*16))
        data.extend(struct.pack("<h", round(11100*value)))
    out = BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        sound.writeframes(data)
    GENERATED[ASSETS / "audio" / (name + ".wav")] = out.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare bytes in memory and leave every file untouched")
    args = parser.parse_args()
    paint_sky()
    lighthouse()
    orchard()
    mill()
    gates()
    stationery()
    cue("gust", [(0, 2), (.06, 9), (.13, 14)])
    cue("post", [(0, -3), (.11, 4)])
    cue("gold", [(0, 2), (.09, 6), (.18, 9)])
    cue("finale", [(0, -3), (.1, 2), (.2, 6), (.3, 9), (.48, 14), (.68, 21)])
    different = []
    for path, data in GENERATED.items():
        if path.is_file() and path.read_bytes() == data:
            continue
        different.append(str(path.relative_to(ASSETS)))
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    if args.check and different:
        raise SystemExit("Different or missing files: " + ", ".join(different))
    print(json.dumps({"ok": not different or not args.check, "files": len(GENERATED),
                      "bytes": sum(map(len, GENERATED.values())), "mismatch": different}))
