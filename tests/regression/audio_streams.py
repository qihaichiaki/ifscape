"""Compare paged audio requests, sample clocks, Web preparation, reuse and release."""
import argparse
from pathlib import Path
import shutil
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.support.host import browser, released, require
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute


def fixture(folder):
    assets = folder / "assets"
    (assets / "scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id": "audio_probe", "title": "Streams", "width": 320,
                                     "height": 180, "scene": "scenes/main.json",
                                     "script": "assets/scripts/main.lua",
                                     "preload": ["assets/pair.OGG", "assets/long.wav"]})
    write_json(folder / "scenes/main.json", {"name": "test", "entities": []})
    shutil.copyfile(ROOT / "tests/fixtures/media/pair.ogg", assets / "pair.OGG")
    with wave.open(str(assets / "long.wav"), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        f.writeframes(struct.pack("<h", 4096) * (8 * 16000))
    (assets / "scripts/main.lua").write_text("""local ogg,wav='assets/pair.OGG','assets/long.wav'
return {update=function(c)
    if c.pressed("P") then c.prepareAudio(ogg) c.prepareAudio(wav) end
    if c.pressed("L") then c.loop(0,ogg,.46,0,1,0) end
    if c.pressed("R") then c.loop(0,ogg,.24,.5,1.35,.22) end
    if c.pressed("A") then c.spatialLoop(1,ogg,0,1,0,.16,100,1,0) end
    if c.pressed("W") then c.loop(0,wav,.3,0,1,.1) end
    if c.pressed("F") then
        c.play(ogg,.12,.3,1.5)
        c.playOnce('reply',ogg,.17,-.6,.75)
        c.spatial(ogg,1,1,0,.09,100)
    end
    if c.pressed("M") then c.music(ogg,.22,true,.1) end
    if c.pressed("X") then
        for i=1,4 do c.music(ogg,.22,true,0) end
        c.stopMusic(0)
        c.music(ogg,.22,true,.1)
    end
    if c.pressed("S") then c.stopLoop(0,.1) c.stopLoop(1,.1) c.stopMusic(.1) end
end}
""", encoding="utf-8")
    project = Project.load(str(folder))
    report = validate(project)
    require(report["ok"], report)
    return project


def track(project, platform, binary, folder):
    def tap(key):
        return {"op": "tap", "key": key}

    steps = [tap("P"), tap("L"), {"op": "advance", "frames": 128}]
    replay = {"steps": steps + [tap(k) for k in "RAFMWS"], "trackAudio": True}
    if platform == "windows":
        replay["mixAudio"] = True
    report = execute(project, platform, binary, replay, folder / "trace", render=False, timeout=60)
    require(report["ok"], report.get("errors"))
    released(report["released"])
    cues = report["audioEvents"]
    require([e["kind"] for e in cues] == ["reset", "prepare", "prepare", "loop", "loop", "loop",
            "play", "play", "play", "music", "loop", "stopLoop", "stopLoop", "stopMusic"], cues)
    if platform == "windows":
        mix = report["audioMix"]
        require(not mix["clippedSamples"] and min(mix["channelPeaks"]) > .08, mix)
    seek = {"steps": steps, "pace": {"start": 102, "end": 122}}
    played = execute(project, platform, binary, seek, folder / "seek", render=True, timeout=60)
    require(played["ok"], played.get("errors"))
    released(played["released"])
    voices = played["pace"]["audioStart"]
    # The seek stops immediately after tick 101. Tick 3 introduced the
    # voice, so its cursor has advanced through 98 intervening ticks.
    require(len(voices) == 1 and voices[0]["sourceFrame"] == (98 * 800) % 61440, voices)
    audio = played["pace"]["audio"]
    require(audio["pagedClips"] == 2 and audio["pageFaults"] == 0 and audio["decodedBytes"] < 200000, audio)
    if audio["activated"]:
        peaks = audio.get("channelPeaks", audio.get("sampledChannelPeaks"))
        require(audio["monitorMuted"] and .125 < peaks[0] < .19 and .079 < peaks[1] < .12, audio)
    return {"cues": cues, "voices": voices, "audio": audio}


def cache(binary):
    with browser(binary, test=False) as host:
        host.send({"op": "pause", "value": True}, {"op": "tap", "key": "P"})
        page = host.page
        page.wait_for_function("()=>ifscape.inspect().audio.preparedClips===2")
        reserved = page.evaluate("()=>ifscape.inspect().audio")
        expected = 8 * (28224 + 128000)
        require(reserved["pendingBufferBytes"] == expected and not reserved["activated"], reserved)
        page.keyboard.press("Enter")
        page.wait_for_function("()=>ifscape.inspect().audio.activated")
        # Replace a queued source before Web Audio has rendered a quantum.
        host.send({"op": "tap", "key": "X"})
        count = page.evaluate("()=>Module.mixers.values().next().value.music.size")
        require(count == 1, count)
        host.send({"op": "tap", "key": "L"}, {"op": "tap", "key": "A"}, {"op": "tap", "key": "M"})
        held = page.evaluate("()=>ifscape.inspect().audio")
        require(held["bufferBytes"] == 28224 * 8 and held["preparedClips"] == 1, held)
        host.send({"op": "tap", "key": "W"})
        cross = page.evaluate("()=>ifscape.inspect().audio")
        require(cross["bufferBytes"] == expected and not cross["pendingBufferBytes"], cross)
        host.send({"op": "tap", "key": "S"})
        page.wait_for_function("()=>ifscape.inspect().audio.bufferBytes===0")
        stopped = page.evaluate("()=>ifscape.inspect().audio")
        require(not stopped["idleBufferBytes"] and not stopped["pageFaults"], stopped)
    return {"reserved": reserved, "cross": cross, "stopped": stopped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    project = fixture(args.work / "fixture")
    results = {"version": VERSION}
    for platform in ("windows", "web"):
        binary = build(project, platform, args.work.resolve() / platform, clean=False,
                       no_build=False, quiet=True, jobs=args.jobs)
        results[platform] = track(project, platform, binary, args.reports / platform)
        if platform == "web":
            results["cache"] = cache(binary)
    for field in ("cues", "voices"):
        require(results["windows"][field] == results["web"][field], f"Paged {field} differed")
    write_json(args.reports / "streams.json", results)
    print("Verified paged Vorbis and PCM, synchronized seeking, preparation and Web cache release")


if __name__ == "__main__":
    main()
