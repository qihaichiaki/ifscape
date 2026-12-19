"""Letters on the Wind. An original little barcarolle, bells, cloth and footsteps."""

from io import BytesIO
from math import tau
import wave

import numpy as np


RATE = 16000


def clock(seconds):
    return np.arange(round(seconds * RATE)) / RATE


def encode(samples):
    file = BytesIO()
    with wave.open(file, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes(np.rint(samples * (25500 / np.max(np.abs(samples)))).astype("<i2").tobytes())
    return file.getvalue()


def bell(note, length, soft=False):
    """Damped non-harmonic overtones, paired strings for each soft note."""
    freq = 440 * 2 ** ((note - 69) / 12)
    t = clock(length)
    samples = t * 0
    partials = (
        [(1, 1), (1.004, 0.36), (2.001, 0.21), (3.008, 0.077), (4.019, 0.045)]
        if soft
        else [(1, 1), (0.995, 0.25), (2.01, 0.33), (2.708, 0.13), (4.08, 0.08), (5.32, 0.052)]
    )
    for n, a in partials:
        if freq * n < RATE * 0.46:
            decay = np.exp(-(3 + n * 0.83) * t / length)
            samples += a * np.sin(tau * freq * n * t) * decay
    return samples * (1 - np.exp(-t * (70 if soft else 380))) * np.minimum(1, (length - t) * 30)


def add(buffer, pos, sound):
    start = round(pos * RATE)
    end = min(len(buffer), start + len(sound))
    buffer[start:end] += sound[: end - start]


def room(samples):
    """Short wooden resonance and a long reflected tail from across the water."""
    source = samples.copy()
    for delay, level in ((0.057, 0.19), (0.093, 0.139), (0.181, 0.143), (0.29, 0.09), (0.473, 0.067), (0.642, 0.032)):
        add(samples, delay, level * source)
    return samples


def reed(note, length, rng):
    """A breathy wooden whistle. The pitch opens from below and settles into vibrato."""
    t = clock(length)
    breath = np.convolve(rng.normal(size=len(t)), np.hanning(9), mode="same")
    pitch = 1 - 0.029 * np.exp(-t * 35) + 0.004 * np.sin(tau * 5.3 * t) * np.minimum(1, t * 5)
    phase = np.cumsum(pitch + breath * 0.0025) * (tau * 440 * 2 ** ((note - 69) / 12) / RATE)
    tone = np.sin(phase) + 0.16 * np.sin(2 * phase) + 0.19 * np.sin(3 * phase)
    air = breath * (0.014 + 0.037 * np.exp(-t * 23))
    return (tone + air) * (1 - np.exp(-t * 30)) * np.minimum(1, (length - t) * 7)


def music():
    eighth = 20 / 96
    chords = [
        (38, 57, 66),
        (42, 61, 69),
        (43, 59, 66),
        (45, 59, 64),
        (47, 62, 66),
        (40, 59, 67),
        (43, 59, 66),
        (45, 61, 64),
        (38, 57, 66),
        (42, 61, 69),
        (43, 62, 66),
        (45, 61, 67),
        (47, 62, 66),
        (40, 62, 67),
        (45, 59, 64),
        (38, 57, 66),
    ]
    melody = [
        (0, 74),
        (2, 76),
        (3, 78),
        (5, 81),
        (7, 76),
        (10, 73),
        (12, 74),
        (15, 71),
        (17, 69),
        (21, 64),
        (24, 74),
        (27, 78),
        (29, 81),
        (30, 83),
        (34, 79),
        (36, 78),
        (39, 74),
        (40, 76),
        (41, 74),
        (42, 73),
        (46, 69),
        (48, 74),
        (50, 76),
        (51, 78),
        (53, 81),
        (55, 85),
        (58, 81),
        (60, 83),
        (63, 78),
        (65, 76),
        (68, 73),
        (72, 74),
        (73, 78),
        (75, 81),
        (78, 79),
        (80, 76),
        (81, 74),
        (84, 71),
        (86, 73),
        (87, 76),
        (90, 74),
    ]
    samples = clock(24) * 0
    for i, chord in enumerate(chords):
        for offset, tone, strength, length in (
            (0, 0, 1.42, 2.7),
            (1.06, 1, 0.52, 1.25),
            (2, 2, 0.34, 1.3),
            (3.04, 1, 0.56, 1.26),
            (4.1, 2, 0.37, 0.91),
        ):
            add(samples, (i * 6 + offset) * eighth, bell(chord[tone], length, True) * strength)
    rng = np.random.default_rng(730)
    for i, (pos, note) in enumerate(melody):
        strength = 0.77 if pos % 3 == 0 else 0.53
        # A music box states the theme. A whistle answers across the water.
        add(samples, pos * eighth, bell(note, 1.56) * strength * (0.48 if pos >= 48 else 1))
        if pos >= 48:
            end = melody[i + 1][0] if i + 1 < len(melody) else 95
            voice = reed(note, (end - pos) * eighth + 0.046, rng)
            add(samples, pos * eighth + 0.02, voice * 0.26)
    for pos, pitch, duration in ((4, 50, 3.4), (13, 54, 4), (20, 52, 3.7), (36, 55, 2.3), (39, 54, 2.4), (43, 57, 4)):
        add(samples, pos * eighth, reed(pitch, duration * eighth, rng) * 0.19)
    # Quiet lapping under the entire phrase. Make the sea continuous at the seam.
    t = clock(24)
    sea = np.convolve(rng.normal(size=len(t)), np.hanning(33), mode="same")
    wash = (0.5 + 0.5 * np.sin(tau * 0.25 * t + 0.7 * np.sin(tau * 0.1 * t))) ** 2
    samples += sea * (0.0037 + wash * 0.0063) * np.minimum(1, t) * np.clip(21 - t, 0, 1)
    room(samples)
    # Wrap natural decays over the loop boundary.
    samples[: 4 * RATE] += samples[20 * RATE :]
    return samples[: 20 * RATE]


def render():
    yield "harbour", encode(music())
    for name, notes, gap in (
        ("letter", [74, 81], 0.086),
        ("signal", [62, 69, 76], 0.145),
        ("arrival", [62, 69, 74, 78, 81, 85, 86], 0.124),
    ):
        samples = clock(2 + gap * len(notes)) * 0
        for i, note in enumerate(notes):
            add(samples, i * gap, bell(note, 1.89))
        yield name, encode(room(samples))

    rng = np.random.default_rng(420)
    for name, start, bend, length in (("hop", 295, 540, 0.46), ("drop", 350, -167, 0.88)):
        t = clock(length)
        air = np.convolve(rng.normal(size=len(t)), np.hanning(16), mode="same")
        tone = np.sin(tau * t * (start + bend * t / length / 2) + 0.21 * np.sin(t * 73))
        rise = (1 - np.exp(-t * 47)) * np.exp(-5 * t / length) * np.minimum(1, (length - t) * 40)
        yield name, encode((air * 0.174 + tone + 0.18 * tone**3) * rise)
    t = clock(0.17)
    boot = np.sin(tau * t * (133 - 137 * t)) + np.sin(tau * t * 265) * 0.42
    knock = np.convolve(rng.normal(size=len(t)), np.hanning(5), mode="same")
    foot = (boot * np.exp(-t * 52) + knock * 0.62 * np.exp(-t * 92)) * (1 - np.exp(-t * 600))
    add(foot, 0.019, foot.copy() * 0.39)
    yield "step", encode(foot)
