"""Original loops for The Echo Walk. No external sample libraries."""

from math import tau
import wave

import numpy as np

RATE = 24000


def render(folder):
    folder.mkdir()
    rng = np.random.default_rng(8305)

    def save(name, samples):
        data = (.81 * 32767 * samples / np.max(np.abs(samples))).round().astype("<i2")
        with wave.open(str(folder / (name + ".wav")), "wb") as stream:
            stream.setparams((1, 2, RATE, 0, "NONE", "NONE"))
            stream.writeframes(data.tobytes())

    def line(name, notes, spectra, attack, length):
        # Time since the most recent strike, wrapped so each tail crosses the loop intact.
        t = np.arange(length * RATE) / RATE
        result = np.zeros_like(t)
        for beat, midi, power in notes:
            age = (t - beat) % length
            stretch = .00043 if name == "bell" else .00017
            phase = (age + stretch * (1 - np.exp(-age / .038))) * tau * 440 * 2 ** ((midi - 69) / 12)
            tone = np.zeros_like(t)
            for ratio, level, decay in spectra:
                tone += level * np.sin(phase * ratio) * np.exp(-age / decay)
            breath = rng.normal(size=t.shape)
            breath = np.convolve(breath, np.hanning(16), "same") / 8
            tone += breath * (.31 if name == "bell" else .19) * np.exp(-age / .037)
            result += power * tone * (1 - np.exp(-age / attack))
        save(name, result)

    line("bell", [(0.13, 50, 1), (.87, 57, .73), (1.35, 62, .48), (3.12, 65, .68), (4.12, 62, .72),
                  (5.61, 60, .49), (6.11, 55, .92), (7.57, 62, .54), (7.89, 64, .62), (9.1, 57, .82),
                  (10.62, 52, .72)],
         [(1, .42, .68), (2, 1, .45), (2.006, .43, .55), (2.97, .31, .4), (4.13, .16, .29),
          (5.39, .14, .16), (7.25, .21, .1), (9.51, .16, .067), (13.03, .09, .036)], .003, 12)
    line("lantern", [(.57, 81, .67), (.79, 79, .53), (1.59, 77, .5), (2.1, 76, .62), (2.37, 74, .81),
                     (3.62, 69, 1), (4.5, 72, .52), (4.61, 74, .78), (5.02, 69, .57)],
         [(1, 1, .23), (1.004, .48, .26), (2, .52, .12), (3, .21, .071), (4.025, .11, .04)], .012, 6)

    length = 9
    t = np.arange(length * RATE) / RATE
    frequency = np.fft.rfftfreq(len(t), 1 / RATE)
    air = np.fft.rfft(rng.normal(size=t.shape))
    air *= (1 - np.exp(-(frequency / 130) ** 2)) / (1 + (frequency / 800) ** 2)
    breeze = np.fft.irfft(air) * (1 + .42 * np.sin(t * tau / length) + .24 * np.cos(t * 3 * tau / length))
    for pitch, level in [(73.4, .16), (110, .1), (146.8, .17), (147.1, .12), (220, .04), (329.6, .04)]:
        f = round(pitch * length) / length
        breeze += level * np.sin(t * f * tau + .17 * np.sin(t * 4 * tau / length))
    save("breeze", breeze)
