"""Original score and spatial effects for Windbell Vale.

All samples are generated from oscillators and filtered noise. The loop wraps
every release and echo through bar one so playback needs no crossfade.
"""

from math import pi
import wave

import numpy as np

from gltf import ASSETS

OUT = ASSETS / "audio"
SR = 22050
TAU = 2 * pi
rng = np.random.default_rng(53791)


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def times(length):
    return np.arange(round(SR * length)) / SR


def env(t, attack, release):
    return np.minimum(1, t / attack) * np.minimum(1, (t[-1] - t) / release)


def bandnoise(t, high, low):
    n = rng.normal(0, 1, len(t))

    def average(width):
        return np.convolve(n, np.ones(width) / width, mode="same")

    noise = average(high) - average(low)
    return noise / noise.std()


def save(name, a, level):
    peak = np.max(abs(a))
    assert np.isfinite(peak) and peak > 0
    pcm = np.round(32767 * level * a / peak).astype("<i2")
    with wave.open(str(OUT / (name + ".wav")), "wb") as out:
        out.setnchannels(1 if len(a.shape) == 1 else a.shape[1])
        out.setframerate(SR)
        out.setsampwidth(2)
        out.writeframes(pcm.tobytes())
    rms = np.sqrt(np.mean((pcm.astype(float) / 32767) ** 2))
    print(f"audio/{name:14} {len(a) / SR:5.2f}s   RMS {20 * np.log10(rms):5.1f} dBFS")


def tone(note, length=2.13, damp=1.0):
    t = times(length)
    w = TAU * hz(note) * t
    sig = np.zeros(len(t))
    for mult, gain, decay in (
        (1, 1, 0.81),
        (2.004, 0.48, 0.51),
        (2.996, 0.29, 0.34),
        (4.011, 0.12, 0.27),
        (5.98, 0.07, 0.19),
    ):
        sig += gain * np.sin(w * mult + 0.17 * np.exp(-51 * t)) * np.exp(-t / (decay * damp))
    return sig * env(t, 0.005, 0.24)


def flute(note, length):
    t = times(length)
    vibrato = 0.097 * np.sin(5.24 * TAU * t + 0.5) * np.minimum(1, t / 0.43)
    w = TAU * hz(note) * t + vibrato + 0.83 * np.exp(-24 * t)
    sig = np.sin(w) + 0.151 * np.sin(2 * w + 0.4) + 0.069 * np.sin(3 * w)
    sig += 0.042 * bandnoise(t, 4, 18) * (0.42 + 0.58 * np.exp(-8 * t))
    return (
        env(t, min(0.15, length * 0.26), min(0.25, length * 0.43)) * sig * (0.88 + 0.12 * np.sin(5.431 * TAU * t))
    )


def pad(notes, length):
    t = times(length)
    sig = np.zeros(len(t))
    for pitch in notes:
        for detune in (-0.003, 0.002):
            phase = TAU * hz(pitch) * (1 + detune) * t + rng.uniform(0, TAU)
            sig += np.sin(phase) + 0.175 * np.sin(phase * 2.001)
    return env(t, 0.68, 1.36) * sig / len(notes)


def bell(note, length):
    t = times(length)
    w = t * hz(note) * TAU
    sig = np.zeros(len(t))
    for f, a, decay in (
        (0.5, 0.17, 0.52),
        (1, 1, 1.26),
        (1.006, 0.4, 1.16),
        (2.015, 0.52, 0.92),
        (2.685, 0.18, 0.65),
        (3.957, 0.115, 0.42),
        (5.417, 0.075, 0.35),
        (8.04, 0.032, 0.13),
    ):
        sig += a * np.sin(w * f) * np.exp(-t / decay)
    sig += 0.108 * bandnoise(t, 2, 8) * np.exp(-105 * t)
    return env(t, 0.0027, 0.48) * sig


def mix(buf, sec, pcm, level, pan=0):
    """Add a note to a circular stereo bus."""
    p = round(sec * SR) % len(buf)
    lr = np.sqrt([0.5 * (1 - pan), 0.5 * (1 + pan)])
    v = pcm[:, None] * lr * level
    split = min(len(v), len(buf) - p)
    buf[p : p + split] += v[:split]
    if split < len(v):
        buf[: len(v) - split] += v[split:]


def space(signal):
    # A stereo scattering tail with different predelay on each side.
    out = signal.copy()
    for i in range(23):
        delay = 0.039 + 0.0354 * i + rng.uniform(-0.011, 0.011)
        out += (
            0.138
            * np.exp(-delay * 3.5)
            * np.roll(signal[:, ::-1] if i % 2 else signal, round(SR * delay), axis=0)
        )
    return out


def music():
    beat = 0.625
    chords = [
        (43, 55, 59, 62, 69),
        (38, 57, 62, 66, 69),
        (40, 55, 59, 64, 71),
        (36, 55, 60, 64, 67),
        (43, 55, 59, 62, 71),
        (45, 57, 60, 64, 67),
        (38, 57, 62, 67, 69),
        (38, 57, 62, 66, 69),
        (40, 52, 59, 64, 67),
        (36, 55, 60, 64, 69),
        (43, 55, 59, 62, 71),
        (38, 57, 62, 66, 69),
        (36, 55, 60, 64, 71),
        (40, 55, 59, 64, 69),
        (38, 57, 62, 67, 69),
        (43, 55, 59, 62, 67),
    ]
    # Loose answer phrases from flute to high pluck. Each tuple is bar offset,
    # pitch, sustained beats. Cadences intentionally leave room for footsteps.
    melody = [
        [(0, 71, 1.46), (1.5, 69, 0.47), (2, 67, 1.65)],
        [(0, 69, 0.89), (1, 74, 1.8)],
        [(0.5, 76, 1.29), (2, 74, 0.98), (3, 71, 0.75)],
        [(0, 67, 1.67), (2, 64, 1.71)],
        [(0, 62, 0.89), (1, 67, 1.17), (2.5, 71, 0.82)],
        [(0, 69, 1.85), (2, 67, 0.49), (2.5, 64, 1.36)],
        [(0, 62, 1.69), (2, 67, 1.91)],
        [],
        [],
        [(0, 76, 1.31), (1.5, 74, 0.72), (2.5, 71, 1.47)],
        [(0, 74, 1.89), (2, 71, 1.67)],
        [(0, 69, 1.16), (1.5, 67, 0.78), (2.5, 62, 1.41)],
        [(0, 64, 1.12), (1.5, 67, 0.61), (2.5, 69, 1.37)],
        [(0, 71, 1.14), (1.49, 74, 0.73), (2.5, 76, 1.35)],
        [(0, 74, 1.64), (2, 69, 1.65)],
        [(0, 67, 2.77)],
    ]
    buf = np.zeros((round(SR * 4 * len(chords) * beat), 2))
    accents = (1, 0.56, 0.7, 0.54, 0.8, 0.61, 0.71, 0.45)
    for i, chord in enumerate(chords):
        start = i * 4 * beat
        mix(buf, start - 0.23, pad((chord[1], chord[2], chord[3]), 4 * beat + 1.59), 0.182, 0.236)
        mix(buf, start, tone(chord[0], 2.94, 1.68), 0.31, -0.121)
        pattern = (1, 2, 3, 2, 4, 3, 2, 3) if i % 2 == 0 else (1, 2, 4, 3, 1, 2, 3, 4)
        for j, k in enumerate(pattern):
            if j == 7 and i % 4 in (1, 3):
                continue
            hit = start + j * beat * 0.5 + rng.uniform(-0.012, 0.012)
            mix(buf, hit, tone(chord[k], 1.9, 0.89), 0.179 * accents[j], -0.479 + 0.092 * j)
        for when, pitch, length in melody[i]:
            if i < 8 or i > 11:
                wave = flute(pitch, (length + 0.117) * beat)
                gain = 0.252
            else:
                wave = tone(pitch, 2.29, 1.28)
                gain = 0.267
            mix(buf, start + when * beat + 0.023, wave, gain, 0.26)
        if i in (3, 7, 8, 11, 15):
            for j, pitch in enumerate((chord[2] + 12, chord[3] + 12, chord[4] + 12)):
                mix(buf, start + beat * (2.51 + j * 0.5), bell(pitch, 2.271), 0.076, -0.36)
    t = np.arange(len(buf)) / SR
    n = bandnoise(t, 48, 166)
    mix(buf, 0, n * (0.741 + 0.259 * np.cos(TAU * t * 0.125)), 0.016, -0.126)
    buf = np.tanh(space(buf) * 1.374)
    # The seam must be within the normal slew rate of this signal.
    assert abs(buf[-1] - buf[0]).max() < np.percentile(abs(np.diff(buf, axis=0)), 99.96)
    save("silk_wind", buf, 0.736)


def effects():
    for i, pitch in enumerate((67, 71, 74)):
        save(f"bell_{i + 1}", bell(pitch, 3.52), 0.86)
    for name, pitches, timing, level in [
        ("feather", (83, 86, 91), 0.063, 0.67),
        ("page", (74, 79), 0.043, 0.48),
        ("retry", (57, 55), 0.141, 0.39),
        ("open", (67, 71, 74, 79, 83, 86, 91), 0.138, 0.74),
    ]:
        length = 1.91 if name == "open" else 0.79
        out = np.zeros(round(SR * (len(pitches) * timing + length)))
        for i, pitch in enumerate(pitches):
            wave = tone(pitch, length, 0.543 if length < 1 else 1)
            start = round(i * timing * SR)
            out[start : start + len(wave)] += wave * (1 - 0.091 * i)
        save(name, out, level)
    for i in range(2):
        t = times(0.223)
        noise = bandnoise(t, 5 + i * 3, 29)
        body = np.sin(TAU * (133 * t - 197 * t * t)) * 0.58
        save(f"step_{i}", (noise * 0.31 + body) * env(t, 0.008, 0.065) * np.exp(-22 * t), 0.536)
    t = times(0.17)
    plank = np.sin(TAU * 187 * t) + 0.31 * np.sin(TAU * 339 * t) + 0.238 * bandnoise(t, 3, 17)
    save("plank", plank * env(t, 0.005, 0.079) * np.exp(-27 * t), 0.451)
    for name, duration in [("wind", 0.743), ("lift", 1.08)]:
        t = times(duration)
        surge = bandnoise(t, 14, 106)
        chuff = bandnoise(t, 3, 11)
        slide = np.sin(TAU * (223 * t + 191 * t * t))
        out = (0.49 * surge + 0.127 * chuff + (0.248 * slide if name == "lift" else 0)) * env(
            t, 0.18, duration * 0.75
        ) ** 1.51
        save(name, out, 0.585)


def make():
    global rng
    rng = np.random.default_rng(53791)
    OUT.mkdir(parents=True, exist_ok=True)
    music()
    effects()


if __name__ == "__main__":
    make()
