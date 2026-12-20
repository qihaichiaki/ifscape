"""Measure independent stereo gain, one cue per step and unclipped monitor levels."""
import argparse
import json
from pathlib import Path
import struct
import wave
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import browser, released, require
from tests.support.studio_audio import evaluate_monitor
from tests.support.cli import cli
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.sessions.runner import execute


def fixture(folder):
    (folder / "assets/scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id": "balance_probe", "title": "Stereo", "width": 320,
                                     "height": 180, "scene": "scenes/main.json",
                                     "script": "assets/scripts/main.lua", "preload": ["assets/stereo.wav"]})
    write_json(folder / "scenes/main.json", {"name": "test", "entities": []})
    (folder / "assets/scripts/main.lua").write_text("""local file="assets/stereo.wav"
return {
    update=function(c)
        if c.pressed("L") then c.play(file,1,-1) end
        if c.pressed("R") then c.play(file,1,.5) end
        if c.pressed("C") then c.play(file,1,0) end
        if c.pressed("B") then for i=1,6 do c.play(file) end end
        c.state.group=c.held("G")
        if c.state.group then
            c.state.first=c.playOnce("bell",file,.5,-.3,1.25)
            c.state.second=c.playOnce("bell",file,.9,1)
            c.state.alongside=c.playOnce("wind",file,.25)
        end
    end,
    afterPhysics=function(c)
        if c.state.group then c.state.nextCallback=c.playOnce("bell",file,.9) end
    end
}
""", encoding="utf-8")
    # A flat interior is independent of device sample rate and callback alignment.
    with wave.open(str(folder / "assets/stereo.wav"), "wb") as f:
        f.setparams((2, 2, 48000, 0, "NONE", "NONE"))
        f.writeframes(struct.pack("<hh", 8192, 4096) * 16000)
    return Project.load(str(folder))


# The test sends no sound to the system. The meters observe the two actual
# Web Audio channels before any downmix. Use the engine's own control API.
PLAYER = """async () => {
    const c=Module.audioContext, m=Module.mixers.values().next().value;
    const split=c.createChannelSplitter(2), mute=c.createGain(), meters=[];
    mute.gain.value=0;
    m.gain.disconnect();
    m.gain.connect(split);
    mute.connect(c.destination);
    for(let n=0;n<2;n++){
      const meter=c.createAnalyser();
      meter.fftSize=512;
      split.connect(meter,n);
      meter.connect(mute);
      meters.push(meter);
    }
    async function wait(seconds) {
      const at=c.currentTime+seconds, deadline=performance.now()+2500;
      while(c.currentTime<at&&performance.now()<deadline)
        await new Promise(resolve=>requestAnimationFrame(resolve));
    }
    const peaks={};
    for(const key of 'CLR'){
      const report=ifscape.control({steps:[{op:'tap',key}]});
      if(!report.ok)throw Error(report.errors.join(' '));
      await wait(.12);
      peaks[key]=meters.map(meter=>{
        const data=new Float32Array(meter.fftSize);
        meter.getFloatTimeDomainData(data);
        return Math.max(...data.map(Math.abs));
      });
      await wait(.32);
    }
    return peaks;
}"""


STUDIO = """async () => {
    const {Monitor}=await import('./sound.js');
    const peaks={};
    for(const channels of [1,2])for(const [key,pan] of [['C',0],['L',-1],['R',.5]]){
      const m=new Monitor({log:message=>{throw Error(message);}});
      const c=m.ctx=new OfflineAudioContext(2,2048,48000);
      m.output=c.createGain(); m.output.connect(c.destination);
      const clip=c.createBuffer(channels,2048,48000);
      clip.getChannelData(0).fill(.25);
      if(channels===2)clip.getChannelData(1).fill(.125);
      m.tick=0;m.speed=1;m.read=async()=>clip;
      m.cue({media:''},{tick:0,kind:'play',file:'bell.wav',gain:1,pan});
      await Promise.resolve();
      const mix=await c.startRendering();
      peaks[channels+key]=[mix.getChannelData(0)[900],mix.getChannelData(1)[900]];
      m.silence();
    }
    return peaks;
}"""


def web_mix(binary):
    with browser(binary, test=False) as player:
        player.send({"op": "pause", "value": True})
        page = player.page
        page.keyboard.press("Enter")
        page.wait_for_function("()=>window.ifscape.inspect().audio.activated && Module.audioContext.state==='running'")
        measured = page.evaluate(PLAYER)
        studio = evaluate_monitor(page.context.browser, STUDIO)
    return {"web": measured, "studio": studio}


LEVELS = {"C": (.25, .125), "L": (.25, 0), "R": (.125, .125), "B": (1.5, .75)}


def match(actual, expected):
    require(len(actual) == 2 and all(abs(a - b) < .004 for a, b in zip(actual, expected)),
            (actual, expected))


def probes(project, platform, binary, folder):
    group = {"trackAudio": True, "steps": [
        {"op": "key", "key": "G", "down": True}, {"op": "advance", "frames": 2},
        {"op": "assert", "path": "/state/first", "eq": True},
        {"op": "assert", "path": "/state/second", "eq": False},
        {"op": "assert", "path": "/state/alongside", "eq": True},
        {"op": "assert", "path": "/state/nextCallback", "eq": False},
        {"op": "reset"}, {"op": "tap", "key": "G"}
    ]}
    result = execute(project, platform, binary, group, folder / "group", render=False, timeout=30)
    require(result["ok"], result["errors"])
    released(result["released"])
    cues = result["audioEvents"]
    require(not result["audioOverflow"] and [(e["tick"], e["gain"], e.get("rate", 1))
            for e in cues if e["kind"] == "play"] == [
                (t, g, r) for t in (1, 2, 3) for g, r in ((.5, 1.25), (.25, 1))], cues)
    levels = {}
    for key, expected in LEVELS.items():
        script = {"steps": [{"op": "tap", "key": key}, {"op": "advance", "frames": 17}],
                  "pace": {"start": 1, "end": 19}}
        run = execute(project, platform, binary, script, folder / key, render=True, timeout=30)
        require(run["ok"], run["errors"])
        released(run["released"])
        audio = run["pace"]["audio"]
        require(audio["activated"] and audio["monitorMuted"], "A working audio device is required")
        if platform == "windows":
            callback = audio["callback"]
            require(0 < callback["window"] <= min(256, callback["calls"]), callback)
            require(callback["minFrames"] > 0 and callback["maxFrames"] >= callback["minFrames"], callback)
            require(callback["worst"]["fraction"] >= 0 and 0 <= callback["overBudget"] <= callback["calls"], callback)
            match(audio["channelPeaks"], expected)
            require((audio["clippedSamples"] > 0) == (key == "B") and audio["signalPeak"] <= 1, audio)
        else:
            match(audio["sampledChannelPeaks"], expected)
            require(abs(audio["sampledPeak"] - sum(expected) / 2) < .004, audio)
        levels[key] = audio
    return {"levels": levels, "cues": cues}


def offline(project, build_dir, folder):
    # The fixture holds 16,000 samples of .25/.125. Six simultaneous voices
    # exceed full scale in the left channel only for precisely 20 ticks.
    script = {"steps": [
        {"op": "tap", "key": "B"}, {"op": "pause", "value": True},
        {"op": "advance", "frames": 5}, {"op": "step", "frames": 1},
        {"op": "pause", "value": False}, {"op": "advance", "frames": 18},
        {"op": "reset"}, {"op": "tap", "key": "L"}
    ]}
    data = cli("inspect", project.path, "--build-dir", build_dir, "--no-build", "--headless",
               "--script", "-", "--mix-audio", "--track-audio", "--select", "/frame",
               "--report", folder / "offline.json", stdin=json.dumps(script))
    released(data["released"])
    mix = data["audioMix"]
    require(data["selected"]["/frame"] == 2 and mix["sampleRate"] == 48000 and
            mix["ticks"] == 23 and mix["mixedFrames"] == 18400 and
            mix["clippedSamples"] == 16000 and mix["clippedTicks"] == 20 and
            mix["peakTicks"] == [1, 1] and mix["channelPeaks"] == [1.5, .75], mix)
    require(mix["truncated"] and [x["tick"] for x in mix["overloads"]] == list(range(1, 17))
            and all(x["clippedSamples"] == 800 for x in mix["overloads"]), mix)
    return mix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New disposable directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    args.reports.mkdir(parents=True, exist_ok=False)
    project = fixture(args.work / "fixture")
    record = {"version": VERSION}
    for platform in ("windows", "web"):
        binary = build(project, platform, args.work.resolve() / platform, clean=False,
                       no_build=False, quiet=True, jobs=args.jobs)
        record[platform] = probes(project, platform, binary, args.reports / platform)
        if platform == "windows":
            record["offline"] = offline(project, args.work.resolve() / platform, args.reports / platform)
        if platform == "web":
            measured = web_mix(binary)
            for key in "CLR":
                match(measured["web"][key], LEVELS[key])
                match(measured["studio"]["2" + key], LEVELS[key])
                match(measured["studio"]["1" + key], (LEVELS[key][0], 0 if key == "L" else .25))
            record["measured"] = measured
    require(record["windows"]["cues"] == record["web"]["cues"], "Sound requests differ")
    write_json(args.reports / "balance.json", record)
    print("Verified grouped effects, stereo levels, clipping telemetry and Studio mono/stereo playback")


if __name__ == "__main__":
    main()
