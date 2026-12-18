"""Original interface silhouettes and a looping score synthesized from analytic envelopes."""
from io import BytesIO
from math import cos, sin, tau
import wave

import numpy as np
from PIL import Image, ImageDraw


def artwork():
    # One supersampled drawing surface. No installed fonts or source images.
    def start(width, height):
        nonlocal image, draw
        image = Image.new("RGBA", (width*4, height*4))
        draw = ImageDraw.Draw(image)

    def done(path):
        out = BytesIO()
        image.resize((image.width//4, image.height//4), Image.Resampling.LANCZOS).save(out, format="PNG")
        files["ui/" + path + ".png"] = out.getvalue()

    def polygon(points, color):
        draw.polygon([(round(x*4), round(y*4)) for x, y in points], fill=color)

    def circle(x, y, r, color):
        draw.ellipse(((x-r)*4, (y-r)*4, (x+r)*4, (y+r)*4), fill=color)

    def blade(origin, length, width, theta, color):
        def xy(u, v):
            return (origin[0] + u*cos(theta) - v*sin(theta), origin[1] + u*sin(theta) + v*cos(theta))
        polygon([xy(a*length, b*width) for a, b in [(0,0), (.26,-.75), (.56,-1), (.82,-.57), (1,0),
                                                      (.74,.77), (.5,1), (.2,.71)]], color)

    files = {}
    image = draw = None
    start(96, 96)
    for i in range(8):
        blade((48,48), 44, 14, i*tau/8, "#ff805c")
    for i in range(8):
        blade((48,48), 35, 10, (i+.5)*tau/8, "#ffce73")
    circle(48,48,17,"#f0953e")
    circle(48,48,11,"#fff6bd")
    done("bloom")
    icon = Image.new("RGBA", (384, 384))
    ImageDraw.Draw(icon).rounded_rectangle((0,0,383,383), radius=100, fill="#123f50")
    icon.alpha_composite(image)
    out = BytesIO()
    icon.save(out, format="ICO", sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    files["icon.ico"] = out.getvalue()

    start(104, 42)
    spine = [(6+90*i/24, 8+18*sin(i/24*1.97)) for i in range(25)]
    draw.line([(x*4, y*4) for x, y in spine], fill="#ffffff", width=6)
    for i in (3, 7, 11, 15, 19):
        blade(spine[i], 17, 4+i*.074, -1.49+i*.023, "#ffffff")
        blade(spine[i], 14, 3+i*.064, 2.63-i*.013, "#ffffff")
    circle(96, 24.7, 2.6, "#ffffff")
    done("branch")

    start(64, 64)
    polygon([(7,24), (19,24), (31,13), (31,51), (19,40), (7,40)], "#ffffff")
    for radius in (13,24):
        draw.arc(((32-radius)*4,(32-radius)*4,(32+radius)*4,(32+radius)*4), -46, 46, fill="white", width=17)
    done("music")

    start(64,64)
    polygon([(32,0),(38,25),(56,32),(38,38),(32,64),(26,38),(8,32),(26,25)], "#ffffff")
    circle(32,32,8,"#ffffff")
    done("shine")

    start(256,256)
    for i in range(4):
        for radius, width in ((122,11),(116,4)):
            draw.arc(((128-radius)*4,(128-radius)*4,(128+radius)*4,(128+radius)*4),
                     90*i+5, 90*i+85, fill="white", width=width)
        a = i*tau/4
        x, y = 128+120*cos(a), 128+120*sin(a)
        polygon([(x,y-7), (x+7,y), (x,y+7), (x-7,y)], "#ffffff")
    done("halo")
    start(48,48)
    blade((5,39), 46, 12, -.719, "#ffffff")
    done("fall")
    return files


RATE = 16000


def tone(note, duration, decay, soft=False):
    t = np.arange(round(duration*RATE), dtype=np.float64) / RATE
    phase = tau * 440 * 2**((note-69)/12) * t
    attack = 1 - np.exp(-t * (3 if soft else 145))
    release = np.minimum(1, (duration-t) / .12)
    body = np.sin(phase) + .23*np.sin(phase*2.002)*np.exp(-5*t)
    if soft:
        body += .42*np.sin(phase*1.005) + .15*np.sin(phase*3)
    else:
        body += .25*np.sin(phase*3.01)*np.exp(-7*t) + .09*np.sin(phase*5.21)*np.exp(-12*t)
    return body * attack * release * np.exp(-t/decay)


def wav(signal, peak):
    samples = np.rint(signal * (peak*32767/np.abs(signal).max())).astype("<i2")
    result = BytesIO()
    with wave.open(result, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(RATE)
        target.writeframes(samples.tobytes())
    return result.getvalue()


def score():
    length = RATE*24
    indexes = np.arange(length)
    t = indexes / RATE
    noise = np.random.default_rng(37921).standard_normal(length)
    surf = np.convolve(noise, np.hanning(31)/15, "same")
    music = surf * (.056+.046*np.sin(t*tau/8 + .37*np.sin(t*tau/12)))
    chords = [(50,57,66),(47,54,62),(43,50,59),(45,52,59),
              (50,57,66),(42,49,61),(43,50,59),(45,52,64)]
    # Notes that ring across the seam are mixed into the beginning as well.
    def play(start, note, gain, background=False):
        voice = tone(note, 5.5 if background else 2.4, 1.9 if background else .59, background)
        pos = (round(start*RATE)+np.arange(len(voice))) % length
        music[pos] += voice*gain
    for i, chord in enumerate(chords):
        for j, note in enumerate(chord):
            play(3*i + j*.125, note, (.17,.119,.091)[j], True)
    for beat, note in [(0,74),(2,78),(3,81),(6,83),(7,81),(10,78),(12,76),(13,78),(15,74),
                       (18,69),(21,71),(22,74),(24,76),(29,81),(32,78),(34,81),(35,86),(39,83),
                       (42,81),(44,78),(46,74),(49,71),(52,69),(54,74),(55,78),(58,76)]:
        play(beat*.375, note, .223)
    return wav(music + .16*np.roll(music, round(.56*RATE)), .66)


def soundtrack():
    files = {"audio/shore.wav": score()}
    for i, note in enumerate((74, 76, 78, 81, 83)):
        bell = tone(note, .846, .234)
        files[f"audio/{i+1}.wav"] = wav(bell + .156*np.roll(bell, round(.128*RATE)), .62)
    flourish = np.zeros(RATE*2)
    for i, note in enumerate((62,69,74,78,81,86)):
        offset = round((.096*i + .004*i*i) * RATE)
        voice = tone(note, 1.28, .46)
        flourish[offset:offset+len(voice)] += voice*(1-.08*i)
    files["audio/swell.wav"] = wav(flourish, .69)
    files["audio/undo.wav"] = wav(tone(66, .46, .14) + .61*tone(54, .46, .17), .48)
    return files
