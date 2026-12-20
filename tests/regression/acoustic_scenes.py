"""Check scene authoring, microphone travel, voice culling and real Web audio transitions."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.regression.audio_streams import MONITOR
from tests.support.host import browser, released, require
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

TONE = "assets/tone.wav"
ROOM = {
    "name": "hall", "camera3d": {"eye": [0, 0, 0], "target": [0, 0, -1]},
    "prefabs": {"fixture": {"emitter3d": {"file": TONE, "range": 8, "gain": 1, "mask": 1, "send": 0}}},
    "entities": [
        {"id": "carrier", "position": [0, 0, -4]},
        {"id": "bell", "parent": "carrier", "prefab": "fixture"},
        {"id": "glass", "position": [4, 0, -2], "body3d": {"size": [1, 4, .2]}},
        {"id": "mist", "position": [0, 0, -1], "body3d": {"sensor": True, "size": [15, 4, .2]}},
        {"id": "room", "acousticZone": {"size": [8, 8, 8], "fade": 2, "dry": .5,
                                         "reverb": {"gain": .75, "decay": 2.5, "hfRatio": .5}}},
    ]}
GAME = """local function travel(c,x)
    c.camera3D({eye={x,0,0},target={x,0,-1}})
    c.set('carrier',{position={x,0,-4}})
end
return {
    start=function(c)
        c.state.crowd=c.emitter3D('carrier')~=nil
        if c.state.crowd then c.loop(15,'assets/tone.wav',.125) end
    end,
    update=function(c)
        local state=c.acousticInfo()
        assert(state.rays<=6 and state.queries<=2 and #state.voices<=8)
        if c.state.crowd then
            local x=(c.frame%120-60)/6
            c.camera3D({eye={x,0,0},target={x,0,-1}})
            assert(state.bufferBytes==384000 and state.zones==64 and state.culled==248)
            return
        end
        if c.pressed('D') then travel(c,3) end
        if c.pressed('O') then travel(c,6) end
        if c.pressed('B') then travel(c,0) end
        if c.pressed('W') then c.set('glass',{position={0,0,-2}}) end
        if c.pressed('I') then assert(c.emitter3D('bell',{mask=0}).gain==1) end
        if c.pressed('M') then c.reverb({gain=.125},.03) end
        if c.pressed('Q') then
            local room=c.acousticZone('room',{reverb={gain=.25}})
            assert(room.reverb.decay==2.5 and room.reverb.hfRatio==.5 and room.dry==.5)
        end
        if c.pressed('F') then c.emitter3D('bell',{send=1}) end
        if c.pressed('X') then
            c.emitter3D('bell',false)
            c.acousticZone('room',false)
            assert(not c.emitter3D('bell') and not c.acousticZone('room'))
        end
        if c.pressed('R') then c.reset() end
    end
}
"""


def invalid():
    for key, value in [("file", "assets/../tone.wav"), ("file", "assets/nowhere.ogg"),
                       ("mask", -1), ("mask", 65536), ("mask", True), ("position", [0, 0, 0]),
                       ("rate", .02), ("range", 0), ("priority", 65537)]:
        bad = deepcopy(ROOM)
        bad["prefabs"]["fixture"]["emitter3d"][key] = value
        yield bad, "/prefabs/fixture/emitter3d/" + key
    for key, value in [("size", [2, -1, 5]), ("fade", -.2), ("reverb/decay", 12),
                       ("reverb/dry", .5), ("priority", .5), ("enabled", 1)]:
        bad = deepcopy(ROOM)
        zone = bad["entities"][-1]["acousticZone"]
        if "/" in key:
            zone["reverb"][key.split("/")[-1]] = value
        else:
            zone[key] = value
        yield bad, "/entities/4/acousticZone/" + key


def fixture(folder):
    assets = folder / "assets"
    (assets / "scripts").mkdir(parents=True)
    (assets / "scripts/main.lua").write_text(GAME, encoding="utf8")
    write_json(folder / "game.json", {"id": "audible", "title": "Audible", "width": 320, "height": 180,
                                     "scene": "scenes/main.json", "script": "assets/scripts/main.lua"})
    with wave.open(str(assets / "tone.wav"), "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", "NONE"))
        stream.writeframes(struct.pack("<h", 8192) * 48000)
    main = folder / "scenes/main.json"
    write_json(main, ROOM)
    project = Project.load(str(folder))
    try:
        for scene, expected in invalid():
            write_json(main, scene)
            result = validate(project)
            require(not result["ok"] and expected in str(result["issues"]), (expected, result["issues"]))
    finally:
        write_json(main, ROOM)
    crowd = {"name": "crowd", "camera3d": ROOM["camera3d"], "entities": [
        {"id": f"e{i}" if i else "carrier", "position": [(i-128)/10, 0, -4],
         "emitter3d": {"file": TONE, "priority": i % 4, "range": 36, "send": .05}}
        for i in range(256)] + [
        {"id": f"z{i}", "position": [(i-32)/2, 0, 0],
         "acousticZone": {"size": [4, 8, 8], "fade": 1.5, "priority": i % 3, "dry": .75,
                          "reverb": {"gain": .35 + (i % 4)/16}}}
        for i in range(64)]}
    write_json(folder / "scenes/crowd.json", crowd)
    result = validate(project)
    require(result["ok"], result["issues"])
    expected = [(1, 1, 1, 384000), (256, 64, 1, 384000)]
    require(sorted((a["emitters"], a["zones"], a["media"], a["maxEightBytes"])
                   for a in result["acousticScenes"]) == expected, result)
    return project


def scene(name):
    return {"op": "scene", "path": f"scenes/{name}.json"}


def travel(key, frames=10):
    return [{"op": "tap", "key": key}, {"op": "advance", "frames": frames}]


def test_player(project, platform, binary, folder):
    def run(name, steps, **opts):
        script = {"steps": steps, **opts}
        if platform == "windows" and "pace" not in opts:
            script["mixAudio"] = True
        report = execute(project, platform, binary, script, folder / name, render="pace" in opts, timeout=60)
        require(report["ok"], report.get("errors"))
        released(report["released"])
        if script.get("mixAudio"):
            require(not report["audioMix"]["clippedSamples"], report["audioMix"])
        return report

    steps = []
    for key in "DWOBIQMORX":
        steps.extend([*travel(key), {"op": "snapshot", "name": f"step{len(steps)}"}])
    report = run("travel", steps, trackAudio=True)
    states = [s["state"]["audio"]["acoustics"] for s in report["snapshots"]]
    edge, _, outside, blocked, ignored, adjusted, manual, left, reset, empty = states
    require(edge["dry"] == .75 and edge["wet"] == .375 and edge["voices"][0]["position"] == [3, 0, -4], edge)
    require(outside["roomOwner"] == "outside" and outside["wet"] == 0 and outside["dry"] == 1, outside)
    require(blocked["voices"][0]["occlusion"] == 1 and ignored["voices"][0]["occlusion"] == 0, states)
    require(adjusted["wet"] == .25 and manual["wet"] == left["wet"] == .125 and
            manual["roomOwner"] == "manual" and reset["roomOwner"] == "zone" and reset["wet"] == .75, states)
    require(not empty["voices"] and not empty["zones"] and not empty["wet"] and not empty["emitters"], empty)
    cues = report["audioEvents"]
    require(cues[1]["acousticZone"] == "room" and cues[2]["emitter3d"] == "bell" and
            cues[2]["dry"] == .5 and cues[-1]["kind"] == "stopLoop", cues)
    seek = run("seek", [{"op": "advance", "frames": 23}], pace={"start": 12, "end": 23})
    voices = seek["pace"]["audioStart"]
    require(len(voices) == 1 and voices[0]["dry"] == .5 and voices[0]["slot"] == 16 and
            voices[0]["sourceFrame"] == 11 * 800, voices)
    stress = run("stress", [scene("crowd"), {"op": "advance", "frames": 360}], trackAudio=True)
    state = stress["final"]["audio"]
    info = state["acoustics"]
    require(len(state["loops"]) == 9 and state["loops"][0]["slot"] == 15 and
            info["gainScale"] < .5 and all(v["priority"] == 3 for v in info["voices"]), info)
    active = {e["emitter3d"] for e in stress["audioEvents"] if e["kind"] == "loop" and "emitter3d" in e}
    require(len(active) > 16 and not stress["audioOverflow"], (len(active), info))
    return {"cues": cues, "voices": voices, "stress": info, "active": sorted(active),
            "elapsedMs": stress["elapsedMs"]}


# Measure the audio thread, including cancelled 180 ms fades and active scene changes.
MEASURE = """async () => {
  const ctx=Module.audioContext, graph=Module.mixers.values().next().value.graph;
  const sleep=async seconds=>{
    const until=ctx.currentTime+seconds, deadline=performance.now()+3500;
    while(ctx.currentTime<until && performance.now()<deadline)await new Promise(r=>setTimeout(r,15));
    if(ctx.currentTime<until)throw Error('Audio clock stalled');
  };
  const move=key=>{
    const report=ifscape.control({steps:[{op:'tap',key},{op:'step',frames:10}]});
    if(!report.ok)throw Error(report.errors.join(' '));
  };
  const levels=[];
  for(const key of 'BDOBWI'){
    move(key);
    await sleep(.24);
    levels.push(probe.samples.slice(-5).reduce((v,a)=>v+a[2],0)/5);
  }
  const previous=graph.processor;
  move('O');
  await sleep(.05);
  move('B');
  await sleep(.22);
  if(previous!==graph.processor)throw Error('Room replaced during cancelled fade');
  move('F');
  await sleep(.38);
  const wet=probe.samples.slice(-5).reduce((v,a)=>v+a[2],0)/5;
  const backend=graph.backend;
  if(backend==='convolution'){
    const processor=graph.processor, room=graph.settings;
    graph.room({...room,decay:.7});
    await sleep(.06);
    graph.room(room);
    await sleep(.23);
    if(graph.processor!==processor||graph.spare?.path.gain.value!==0)
      throw Error('Doorway processor rebuilt or outgoing return still audible');
    graph.room({...room,gain:0});
    await sleep(.24);
    if(graph.processor||graph.spare)throw Error('Room processors survived a complete fade');
  }
  return {backend,levels,wet,starts:probe.starts.length};
}"""


REVIEW = """async () => {
  const {Monitor}=await import('./_monitor/sound.js');
  const ctx=new OfflineAudioContext(2,9600,48000), m=new Monitor({log:e=>{throw Error(e)}});
  m.ctx=ctx;m.output=ctx.createGain();m.output.connect(ctx.destination);m.speed=1;m.tick=6;
  const tone=ctx.createBuffer(1,48000,48000);
  tone.getChannelData(0).fill(.5);
  m.read=async()=>tone;
  const p={frame:{contentWindow:window},media:''};
  const loop={kind:'loop',tick:0,file:'tone.wav',slot:16,emitter3d:'bell',gain:.5,dry:.25};
  m.cue(p,loop);
  m.cue(p,{...loop,dry:.75,occlusion:1,fade:.2});
  await new Promise(r=>setTimeout(r,0));
  const phase=m.loops.get(16).offset;
  const buffer=await ctx.startRendering();
  m.silence();
  return {phase,half:buffer.getChannelData(0)[128],end:buffer.getChannelData(1)[8400]};
}"""


def listen(binary):
    results = []
    for backend in ("worklet", "convolution"):
        with browser(binary, test=False) as host:
            page = host.page
            host.send({"op": "pause", "value": True})
            page.evaluate(MONITOR)
            if backend == "convolution":
                page.evaluate("()=>{ window.AudioWorkletNode=undefined; }")
            page.keyboard.press("Enter")
            page.wait_for_function("()=>ifscape.inspect().audio.activated && probe.samples.length>12")
            values = page.evaluate(MEASURE)
            levels = (.0625, .09375, .125, .0625, .02375, .0625)
            require(values["backend"] == backend and values["starts"] == 1 and
                    abs(values["wet"]-.0625) > .002 and
                    all(abs(a-b) < .001 for a, b in zip(levels, values["levels"])), values)
            if backend == "worklet":
                def module(route):
                    file = route.request.url.rsplit("/", 1)[1]
                    require(file in ("ui.js", "sound.js"), file)
                    route.fulfill(path=ROOT / "apps/studio/frontend" / file, content_type="text/javascript")
                page.route("**/_monitor/*.js", module)
                studio = values["studio"] = page.evaluate(REVIEW)
                require(abs(studio["phase"]-.1) < 1e-4 and abs(studio["half"]-.08625) < .002 and
                        abs(studio["end"]-.07125) < 1e-4, studio)
            initial = page.evaluate("()=>[ifscape.inspect().generation,probe.starts.length]")
            bad = deepcopy(ROOM)
            bad["prefabs"]["fixture"]["emitter3d"]["file"] = "assets/missing.wav"
            rejected = host.patch("scenes/main.json", json.dumps(bad).encode())
            require(not rejected["ok"] and "missing.wav" in str(rejected.get("errors")), rejected.get("errors"))
            require(page.evaluate("()=>[ifscape.inspect().generation,probe.starts.length]") == initial,
                    "A bad emitter replaced live room audio")
            manual = host.send({"op": "tap", "key": "M"})["final"]["audio"]["acoustics"]
            require(manual["roomOwner"] == "manual", manual)
            for name in ("crowd", "main", "crowd", "main"):
                response = host.send(scene(name))
                require(response["ok"], response.get("errors"))
                page.wait_for_function("()=>Module.mixers.size===1 && !ifscape.inspect().audio.handoff.active")
                audio = page.evaluate("()=>ifscape.inspect().audio")
                require(len(audio["loops"]) == (9 if name == "crowd" else 1) and audio["bufferBytes"] == 384000 and
                        not audio["acoustics"]["failures"] and audio["acoustics"]["roomOwner"] == "zone", audio)
            results.append(values)
    return results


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
        results[platform] = test_player(project, platform, binary, args.reports / platform)
        if platform == "web":
            results["measured"] = listen(binary)
    for field in ("cues", "voices", "active"):
        require(results["windows"][field] == results["web"][field], f"Divergent {field}")
    write_json(args.reports / "scenes.json", results)
    print("Verified acoustic authoring, room control, moving sources, bounded culling and Web audio")


if __name__ == "__main__":
    main()
