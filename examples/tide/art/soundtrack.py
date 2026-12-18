"""Composed for Tidekeeper. 16 bars in D pentatonic at 80 bpm, seamless loop.

No audio samples. Resonant plucks, bowed harmonics, quiet surf and bubble
chirps are synthesized in NumPy, then mixed to signed 16-bit mono PCM WAV.
"""
from __future__ import annotations

import wave
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent.parent
if (ROOT / "toolchain/paths.py").is_file():
    sys.path.insert(0, str(ROOT))
    from toolchain.paths import TOOLS
    sys.path.insert(0, str(TOOLS / "python"))
import numpy as np

TAU = 2*np.pi
RATE = 24000
BEAT = 0.75
SOUNDS = PROJECT / 'assets' / 'sound'


def seconds(duration):
    return np.arange(round(RATE*duration)) / RATE


def hz(midi):
    return 440 * 2**((midi-69)/12)


def fade(t, ramp=.012, tail=.1):
    return (1-np.exp(-t/ramp)) * np.minimum(1, (t[-1]-t)/tail)**2


def pluck(midi, length, moss=False):
    t = seconds(length)
    w = TAU*hz(midi)*t
    noise = np.sin(4.01*w)*np.exp(-16*t)
    if moss:
        voice = np.sin(w)+.34*np.sin(2.002*w)+.11*np.sin(3*w)+.2*noise
        return voice*fade(t,.009,.13)*np.exp(-2.9*t)
    voice = np.sin(w+.15*np.sin(3.01*w)*np.exp(-4*t))
    voice += .38*np.sin(2.003*w)*np.exp(-1.8*t)+.23*noise+.15*np.sin(3.01*w)*np.exp(-5*t)
    return voice*fade(t,.003,.18)*np.exp(-2.4*t)


def breath(midi,length):
    t = seconds(length)
    f = hz(midi)
    bend = 1-.017*np.exp(-17*t)+.0028*np.sin(TAU*t*4.5)*(1-np.exp(-2*t))
    w = TAU*np.cumsum(bend*f)/RATE
    voice = np.sin(w)+.09*np.sin(2*w)+.035*np.sin(3.01*w)
    return voice*fade(t,.11,.35)*(.81+.09*np.sin(TAU*t*3.51))


def wave_pad(midi,length):
    t=seconds(length)
    w=TAU*hz(midi)*t
    swell=np.maximum(0,np.sin(np.pi*t/t[-1]))**1.56
    return (np.sin(w)+.52*np.sin(1.004*w)+.33*np.sin(2*w-.7))*swell


def sparkle(midi,length=.87):
    t=seconds(length)
    w=TAU*hz(midi)*t
    return (np.sin(w)+.26*np.sin(2.008*w)+.23*np.sin(3.147*w)*np.exp(-8*t))*fade(t,.004,.08)*np.exp(-4*t)


def chirp(f1,f2,duration):
    t=seconds(duration)
    w=TAU*np.cumsum(np.linspace(f1,f2,len(t)))/RATE
    return np.sin(w)*np.maximum(0,np.sin(np.pi*t/t[-1]))**1.9


def wash(duration,seed,span):
    rng = np.random.default_rng(seed)
    n = rng.standard_normal(round(RATE*duration))
    shape = np.hanning(span)
    return np.convolve(n,shape/np.linalg.norm(shape),'same')


def add(track,start,voice,amp):
    """Wrap releases into the next loop."""
    offset = round(start*RATE)%len(track)
    end = min(len(track)-offset,len(voice))
    track[offset:offset+end] += amp*voice[:end]
    if end<len(voice):
        track[:len(voice)-end] += amp*voice[end:]


def write(name,voice,gain=.85):
    if not np.isfinite(voice).all() or np.abs(voice).max() < 1.e-8:
        raise ValueError(f'{name} produced invalid or empty samples')
    signal = voice / np.abs(voice).max()
    signal = np.tanh(1.17 * signal)/np.tanh(1.17)*gain
    path = SOUNDS/(name+'.wav')
    with wave.open(str(path),'wb') as output:
        output.setparams((1,2,RATE,0,'NONE','PCM'))
        output.writeframes(np.rint(signal*32767).astype('<i2').tobytes())
    print(f'{name:10}  {len(voice)/RATE:5.2f}s  RMS {np.sqrt(np.mean(signal**2)):.3f}  {path.stat().st_size//1024} KiB')


def bed():
    bars=[
        (38,45,54,64), (33,45,52,59), (35,42,50,57), (31,43,50,59),
        (38,45,54,64), (40,47,55,62), (31,43,50,59), (33,45,52,62),
        (35,42,50,57), (31,43,50,59), (38,45,54,64), (33,45,52,59),
        (40,47,55,62), (31,43,50,59), (33,45,52,62), (38,45,54,64),
    ]
    # Start, duration in beats and note. A short answer echoes the first motif.
    melody=[
        (0,1.5,74),(1.47,.69,76),(2,1.7,78),(3.5,1.08,81),(4.5,2.2,76),
        (7.5,.63,74),(8,1.47,71),(9.5,1.02,74),(10.5,2.23,78),
        (13,1.8,76),(15.4,.57,71),(16,1.76,69),(18,.72,71),(18.5,1.58,74),
        (20,2.1,76),(22.5,.75,78),(23.2,.74,81),(24,2.26,83),
        (26,1.47,81),(27.5,.72,78),(28,2.12,76),
        (31.5,.87,69),(32,2,71),(34,1.6,74),(35.5,1.22,78),
        (37,2.04,76),(39.25,.77,74),(40,2.54,81),(42.5,.71,78),
        (43,.86,76),(44,2.55,74),(47.5,.59,71),(48,1.76,76),
        (50,1.44,78),(51.5,2.26,83),(54,.78,81),(54.75,1.32,78),
        (56,1.48,76),(57.5,.91,71),(58.5,1.52,69),(60,2.68,74),
    ]
    t=seconds(4*BEAT*len(bars))
    bus=np.zeros_like(t)
    for i,(bass,b,c,d) in enumerate(bars):
        start=4*i*BEAT
        for j,n in enumerate([bass,b,c,d]):
            add(bus,start-.93+j*.021,wave_pad(n,5.1),.098-.013*j)
        for j,n in enumerate([bass+12,c,b+12,d,c+12,d,b+12,c]):
            if j in ((3,6) if i%2==0 else (1,4,7)):
                continue
            add(bus,start+j*BEAT*.5,pluck(n,1.97,True), .18 if j==0 else .094)
        if i%4 in (0,3):
            add(bus,start+BEAT*2.5,sparkle(c+24,1.8),.057)
        if i>=4:
            add(bus,start,chirp(138,48,.29),.091)
            add(bus,start+BEAT*2,chirp(210,91,.19),.064)
    for i,(at,length,note) in enumerate(melody):
        add(bus,at*BEAT,pluck(note,length*BEAT+1),.18+.021*sinus(i))
        if i<12 or i>=25:
            add(bus,at*BEAT+.061,breath(note-12,length*BEAT+.04),.105)
    for dt, strength in ((.375,.18),(.56,.15),(.84,.09), (1.125,.066)):
        bus += strength*np.roll(bus,round(dt*RATE))
    bus += (.011+.006*np.sin(TAU*t/12))*wash(len(t)/RATE,710,123)*fade(t,.18,.39)
    write('ocean',bus,.86)


def sinus(value):
    return float(np.sin(value*4.2))


def effects():
    for n,base in enumerate([74,78,81],1):
        z = np.zeros(round(RATE*1.25))
        add(z,0,chirp(701,1050,.072),.16)
        add(z,0,sparkle(base),.41)
        add(z,.064,sparkle(base+12),.2)
        add(z,.18,sparkle(base+7),.1)
        write('chime'+str(n),z)
    for name,notes in [('awaken',[50,57,62,66,69,74]), ('finish',[62,64,66,69,71,74,78,81]),
                       ('drift',[64,62,59,54,50]),('begin',[57,62,69])]:
        dt = .21 if name=='drift' else .112
        z=np.zeros(round(RATE*(len(notes)*dt+1.94)))
        for j,note in enumerate(notes):
            add(z,j*dt,pluck(note,1.91),.3)
            add(z,j*dt+.061,sparkle(note+12,1.6),.07)
        write(name,z)
    t = seconds(.43)
    dash = chirp(152,680,.43)*.19 + wash(.43,19,39)*.31*np.exp(-4*t)*fade(t,.03,.2)
    for j in range(4):
        add(dash,.17+j*.043,chirp(670+j*70,1171+j*90,.073),.16)
    write('dash',dash)
    hurt = chirp(316,66,.48)+.43*chirp(276,45,.48)
    add(hurt,0,chirp(680,210,.15),.44)
    write('hurt',hurt,.82)
    write('tap',chirp(499,786,.091),.62)


def build():
    SOUNDS.mkdir(parents=True,exist_ok=True)
    bed()
    effects()


if __name__=='__main__':
    build()
