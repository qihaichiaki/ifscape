"""Synthesize the short rubber-sole contact sound using only Python's standard library."""

import argparse
import math
from pathlib import Path
import random
import struct
import wave


def render():
    rate = 44100
    rng = random.Random(409)
    lo, hi, values = 0.0, 0.0, []
    for i in range(round(0.23 * rate)):
        t = i / rate
        white = rng.uniform(-1, 1)
        lo += 0.043 * (white - lo)
        hi += 0.34 * (white - hi)
        front = max(0, t - 0.033)
        hit = (1 - math.exp(-900 * t)) * math.exp(-31 * t)
        roll = (1 - math.exp(-470 * front)) * math.exp(-26 * front)
        thump = math.sin(math.tau * (91 * t + 0.73 * (1 - math.exp(-92 * t))))
        heel = 0.21 * thump + 0.07 * math.sin(math.tau * 187 * t)
        brush = (hi - lo) * (0.34 * math.exp(-85 * t) + 0.16 * roll)
        values.append((heel + 0.87 * lo) * hit + 0.51 * lo * roll + brush)
    scale = 25500 / max(map(abs, values))
    return rate, struct.pack(f"<{len(values)}h", *(round(x * scale) for x in values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    hz, pcm = render()
    with args.output.open("xb") as stream, wave.open(stream, "wb") as sound:
        sound.setparams((1, 2, hz, 0, "NONE", "NONE"))
        sound.writeframes(pcm)
