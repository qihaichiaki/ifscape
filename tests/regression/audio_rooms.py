"""Exercise room sends, gameplay occlusion, bus automation and the Studio review graph."""
import argparse
from pathlib import Path
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.support.host import browser, require, released
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.sessions.runner import execute


GAME = """local tone,shot='assets/tone.wav','assets/shot.wav'
return {
    start=function(c)
        c.reverb({gain=1,decay=3.2,hfRatio=.42,preDelay=.019},0)
        c.bus('music',.5,0)
        c.bus('dialogue',.8,0)
    end,
    update=function() end,
    afterPhysics=function(c)
        if c.frame==1 then
            local ray=c.soundOcclusion
            assert(ray(0,0,-6)==1 and ray(0,0,-6,0)==1)
            assert(ray(0,0,-6,2)==.5)
            assert(ray(0,0,-6,.2,'wall')==0 and ray(0,0,-6,.2,nil,2)==0)
            assert(ray(4,0,-6)==0 and ray(0,0,0)==0)
        end
        if c.pressed('H') then c.loop(0,tone,.5,0,1,0,{bus='music'}) end
        if c.pressed('D') then c.bus('music',.2,.06) end
        if c.pressed('W') then c.loop(0,tone,.5,0,1,.06,{bus='music',occlusion=c.soundOcclusion(0,0,-6)}) end
        if c.pressed('P') then c.loop(0,tone,.5,0,1,.2,{bus='music',occlusion=.5,send=.5}) end
        if c.pressed('F') then
            local options={bus='dialogue',send=1,occlusion=.75}
            assert(c.playOnce('call',shot,1,0,1,options) and not c.playOnce('call',shot,1))
        end
        if c.pressed('S') then c.stopLoop(0,0) end
        if c.pressed('Q') then c.reverb({gain=0},.09) end
        if c.pressed('Y') then c.reverb({gain=.7},.03) end
        if c.pressed('A') then
            c.spatial(shot,1,0,-4,.2,18,1,{send=.3})
            c.spatialLoop(1,tone,1,0,-4,.2,18,1,0,{bus='dialogue',occlusion=.5})
            c.music(tone,.1,true,.1,{send=.2})
            c.play(shot,.2,0,1,{bus='ui'})
        end
    end
}
"""


def fixture(path):
    assets = path / "assets"
    (assets / "scripts").mkdir(parents=True)
    write_json(path / "game.json", {"id": "sound_room", "title": "Room", "width": 320, "height": 180,
                                    "scene": "scenes/main.json", "script": "assets/scripts/room.lua",
                                    "preload": ["assets/tone.wav", "assets/shot.wav"]})
    write_json(path / "scenes/main.json", {
        "name": "hall", "camera3d": {"eye": [0, 0, 0], "target": [0, 0, -1]},
        "entities": [
            {"id": "wall", "position": [0, 0, -3], "body3d": {"size": [1, 4, .1], "category": 1}},
            {"id": "mist", "position": [0, 0, -1], "body3d": {"size": [10, 4, .1], "category": 2, "sensor": True}},
        ]})
    (assets / "scripts/room.lua").write_text(GAME, encoding="utf8")
    for stem in ("tone", "shot"):
        with wave.open(str(assets / (stem + ".wav")), "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            stream.writeframes(struct.pack("<h", 8192) * 48000 if stem == "tone"
                               else struct.pack("<h", 16384) + bytes(9598))
    return Project.load(str(path))


def tap(k):
    return {"op": "tap", "key": k}


def test_player(project, platform, binary, folder):
    record = {"steps": [tap(k) for k in "HDWSF"] + [{"op": "advance", "frames": 58}, tap("A")],
              "trackAudio": True}
    if platform == "windows":
        record["mixAudio"] = True
    report = execute(project, platform, binary, record, folder / "events", timeout=60, render=False)
    require(report["ok"], report.get("errors"))
    released(report["released"])
    cues = report["audioEvents"]
    require([e["kind"] for e in cues] == ["reset", "reverb", "bus", "bus", "loop", "bus", "loop",
            "stopLoop", "play", "play", "loop", "music", "play"], cues)
    require(cues[8].get("bus") == "dialogue" and cues[8].get("send") == 1 and
            cues[8].get("occlusion") == .75 and cues[-1].get("bus") == "ui", cues)
    state = report["final"]["audio"]
    if platform == "windows":
        require(not report["audioMix"]["clippedSamples"] and state["reverb"]["peak"] > .005 and
                state["buses"]["ui"]["peak"] > .09, state)
    steps = [tap("H"), tap("P"), {"op": "advance", "frames": 21}]
    seek = execute(project, platform, binary, {"steps": steps, "pace": {"start": 10, "end": 24}},
                   folder / "seek", timeout=60, render=True)
    require(seek["ok"], seek.get("errors"))
    released(seek["released"])
    voices = seek["pace"]["audioStart"]
    require(len(voices) == 1 and voices[0]["bus"] == "music" and voices[0]["occlusion"] == .25 and
            voices[0]["send"] == .25 and voices[0]["sourceFrame"] == 6400, voices)
    return {"cues": cues, "voices": voices, "room": state["reverb"]}


# Measure the Web player's audible path before a muted destination.
LIVE = """async()=>{
  const m=Module.mixers.values().next().value,c=Module.audioContext;
  const meter=c.createAnalyser(),mute=c.createGain(),data=new Float32Array(meter.fftSize);
  m.gain.disconnect();mute.gain.value=0;m.gain.connect(meter).connect(mute).connect(c.destination);
  const results=[],tap=key=>{
    const report=ifscape.control({steps:[{op:'tap',key}]});
    if(!report.ok)throw Error(report.errors.join(' '));
  };
  for(const key of 'HDWSF'){
    tap(key);
    const at=c.currentTime+.22,until=performance.now()+3000;
    while(c.currentTime<at&&performance.now()<until)await new Promise(r=>requestAnimationFrame(r));
    meter.getFloatTimeDomainData(data);
    results.push(Math.max(...data.map(Math.abs)));
  }
  tap('Q');tap('Y');
  await new Promise(r=>setTimeout(r,210));
  if(m.graph.backend!=='worklet'||Math.abs(m.graph.wet.gain.value-.7)>.002)
    throw Error('A canceled fade stopped the new room');
  await c.suspend();
  tap('Q');
  await new Promise(r=>setTimeout(r,190));
  if(m.graph.backend!=='worklet')throw Error('Paused room was cut off on the wall clock');
  await c.resume();
  const deadline=performance.now()+3000;
  while(m.graph.backend!=='off'&&performance.now()<deadline)await new Promise(r=>setTimeout(r,20));
  if(m.graph.backend!=='off')throw Error('Room was not retired after resuming');
  return results;
}"""

# Recreate the same impulse in Studio, both on the audio thread and on
# origins where audio worklets are unavailable. No audio reaches the device.
REVIEW = """async()=>{
  const {Monitor}=await import('./_monitor/sound.js');
  async function render(fallback,rate){
    const ctx=new OfflineAudioContext(2,2*rate,rate),m=new Monitor({log:e=>{throw Error(e)}});
    if(fallback)Object.defineProperty(ctx,'audioWorklet',{value:null});
    const room={kind:'reverb',tick:0,gain:1,decay:3.2,hfRatio:.42,preDelay:.019,fade:0};
    IfscapeAcoustics.prepare(ctx,room,1);
    await IfscapeAcoustics.prime(ctx);
    m.ctx=ctx;m.output=ctx.createGain();m.output.connect(ctx.destination);m.speed=1;m.tick=30;
    const note=ctx.createBuffer(1,rate/10,rate);note.getChannelData(0)[0]=.5;
    m.read=async()=>note;
    const p={frame:{contentWindow:window},media:''};
    m.cue(p,{kind:'bus',tick:0,bus:'dialogue',gain:0,fade:1});
    m.cue(p,room);
    m.cue(p,{kind:'play',tick:30,file:'shot.wav',bus:'dialogue',send:1,gain:1});
    if(m.graph.backend==='loading')throw Error('Warm room still pending at onset');
    await Promise.resolve();
    const result=await ctx.startRendering(),l=result.getChannelData(0),r=result.getChannelData(1);
    let ll=0,rr=0,lr=0,first=-1;
    for(let i=10;i<l.length;++i){
      if(first<0&&Math.abs(l[i])>1e-5)first=i;
      ll+=l[i]*l[i];rr+=r[i]*r[i];lr+=l[i]*r[i];
    }
    const backend=m.graph.backend;m.silence();
    return {backend,rate,dry:l[0],first,ll,rr,corr:lr/Math.sqrt(ll*rr)};
  }
  const rooms=[];
  for(const rate of [44100,48000])for(const fallback of [false,true])rooms.push(await render(fallback,rate));
  return rooms;
}"""


def listen(binary):
    with browser(binary, test=False) as host:
        page = host.page
        host.send({"op": "pause", "value": True})
        page.keyboard.press("Enter")
        page.wait_for_function("()=>window.ifscape.inspect().audio.reverb.backend==='worklet'", timeout=8000)
        peaks = page.evaluate(LIVE)
        require(all(abs(a-b) < .002 for a, b in zip(peaks[:4], (.0625, .025, .0095, 0))) and peaks[-1] > .0001,
                peaks)
        def module(route):
            file = route.request.url.rsplit("/", 1)[1]
            require(file in ("ui.js", "sound.js"), file)
            route.fulfill(path=ROOT / "apps/studio/frontend" / file, content_type="text/javascript")

        page.route("**/_monitor/*.js", module)
        rooms = page.evaluate(REVIEW)
        require([r["backend"] for r in rooms] == ["worklet", "convolution"]*2, rooms)
        for r in rooms:
            first = round(.019*r["rate"]) + round(743*r["rate"]/48000)
            require(abs(r["dry"]-.25) < .0001 and r["first"] == first and
                    .016 < r["ll"] < .021 and .016 < r["rr"] < .021 and abs(r["corr"]) < .03, rooms)
    return {"levels": peaks, "rooms": rooms}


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
    for field in ("cues", "voices"):
        require(results["windows"][field] == results["web"][field], f"Divergent {field}")
    write_json(args.reports / "rooms.json", results)
    print("Verified bus ramps, camera occlusion, room tails and Studio audio rendering")


if __name__ == "__main__":
    main()
