"""Audio cues, persistent emitters, crossfades, pitched one-shots and Studio seeks."""

import argparse
import math
from pathlib import Path
import struct
import wave
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import browser, require
from tests.support.studio_audio import evaluate_monitor
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.sessions.runner import execute


def fixture(folder):
    (folder / "assets/scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id":"music_probe", "title":"Fade", "width":320, "height":180,
                                     "scene":"scenes/start.json", "script":"assets/scripts/main.lua",
                                     "preload":["assets/tone.wav"]})
    write_json(folder / "scenes/start.json", {"name":"fade","entities":[]})
    (folder / "assets/scripts/main.lua").write_text("""return {update=function(c)
        if c.pressed("A") then c.music("assets/tone.wav",.6,true) end
        if c.pressed("B") then c.music("assets/tone.wav",.4,true,.5) end
        if c.pressed("S") then c.stopMusic(.25) end
        if c.pressed("M") then c.stopMusic() end
        if c.pressed("N") then c.play("assets/tone.wav",.6,0) end
        if c.pressed("H") then c.play("assets/tone.wav",.6,0,.5) end
        if c.pressed("F") then c.play("assets/tone.wav",.6,0,2) end
        if c.pressed("L") then c.loop(0,"assets/tone.wav",.8,.5,.5,0) end
        if c.pressed("R") then c.loop(0,"assets/tone.wav",.5,-1,1.5,.5) end
        if c.pressed("T") then c.loop(0,"assets/wind.wav",.7,1,1,.5) end
        if c.pressed("X") then c.stopLoop(0,.5) end
        if c.pressed("Y") then c.stopLoop(0,0) end
        if c.pressed("P") then c.spatial("assets/tone.wav",8,4,8,.6,16) end
    end}
""", encoding="utf-8")
    with wave.open(str(folder / "assets/tone.wav"),"wb") as source:
        source.setparams((1,2,48000,0,"NONE","NONE"))
        source.writeframes(b"".join(struct.pack("<h",int(8100*math.sin(i*math.tau/100))) for i in range(4800)))
    (folder / "assets/wind.wav").write_bytes((folder / "assets/tone.wav").read_bytes())
    return Project.load(str(folder))


MEASURE = """async () => {
    const context=Module.audioContext, m=Module.mixers.values().next().value;
    const meter=context.createAnalyser(), pcm=new Float32Array(meter.fftSize);
    m.gain.connect(meter);
    async function wait(d) {
        const until=context.currentTime+d, deadline=performance.now()+3500;
        while (context.currentTime<until && performance.now()<deadline)
            await new Promise(resolve=>requestAnimationFrame(resolve));
    }
    function levels(){
        meter.getFloatTimeDomainData(pcm);
        return {levels:[...m.music].map(s=>s.ifscapeGain.value),peak:Math.max(...pcm.map(Math.abs))};
    }
    function key(key) {
        const result=ifscape.control({steps:[{op:'tap',key}]});
        if (!result.ok) throw Error(result.errors.join(' '));
    }
    key('A');await wait(.14);
    const initial=levels();
    key('B');await wait(.20);
    const middle=levels();
    await wait(.42);
    const end=levels();
    key('S');await wait(.10);
    const fall=levels();
    await wait(.32);
    const silence=levels();
    for(const k of 'ABBB')key(k);
    const burst=levels();key('M');
    await wait(.08);
    key('H');
    const rate=[...m.active].at(-1).playbackRate.value;
    await wait(.095);
    meter.getFloatTimeDomainData(pcm);
    const crossings=[];
    for(let i=1;i<pcm.length;i++)if(pcm[i-1]<=0&&pcm[i]>0)crossings.push(i);
    const hz=(crossings.length-1)*context.sampleRate/(crossings.at(-1)-crossings[0]);
    await wait(.18);
    const oneShot={rate,hz,voices:m.active.size,peak:levels().peak};
    // Capture individual channels at the mixer, including a slot change.
    const split=context.createChannelSplitter(2), meters=[context.createAnalyser(),context.createAnalyser()];
    m.gain.connect(split);
    meters.forEach((node,i)=>split.connect(node,i));
    function peaks(){
        return meters.map(node=>{
            node.getFloatTimeDomainData(pcm);
            return Math.max(...pcm.map(Math.abs));
        });
    }
    key('L');await wait(.12);
    const initialLoop=peaks(), source=m.loops[0].source;
    key('R');await wait(.62);
    const movedLoop=peaks(),retained=m.loops[0].source===source;
    key('T');await wait(.25);
    const mix=peaks();
    await wait(.38);
    const replacement=peaks();
    key('X');await wait(.2);
    const fading=peaks();
    key('Y');await wait(.10);
    const muted=peaks();
    key('P');await wait(.05);
    const spatial=peaks();
    m.gain.disconnect(split);
    split.disconnect();
    m.gain.disconnect(meter);
    return {initial,middle,end,fall,silence,burst,oneShot,stopped:m.music.size,sampleRate:context.sampleRate,
            initialLoop,movedLoop,retained,mix,replacement,fading,muted,spatial};
}"""

SEEK = """async () => {
    const {Monitor}=await import('./sound.js');
    const errors=[], m=new Monitor({log:message=>errors.push(message)});
    m.unlock();
    await m.ctx.resume();
    // Use an in-memory loop here. Decoding a WAV is already tested by the Web player.
    const clip=m.ctx.createBuffer(2,m.ctx.sampleRate,m.ctx.sampleRate);
    m.read=async()=>clip;
    const p={media:'',side:'original',ticks:75,cues:[
      {tick:0,kind:'reset'},
      {tick:1,kind:'prepare',file:'prefetch-only'},
      {tick:1,kind:'music',file:'a',gain:.6,loop:true},
      {tick:60,kind:'music',file:'b',gain:.4,loop:true,fade:.5},
      {tick:96,kind:'stopMusic',fade:.25}]};
    async function sample(t,rate){
      p.ticks=t;
      const start=m.ctx.currentTime;
      m.move(p,rate);
      // Read the audio parameter after at least one rendered quantum.
      const deadline=performance.now()+1000;
      while(m.ctx.currentTime<start+.012 && performance.now()<deadline)
        await new Promise(resolve=>setTimeout(resolve,4));
      return [...m.nodes].map(v=>[v.cue.file,v.volume.gain.value,v.offset,(m.ctx.currentTime-start)*rate]);
    }
    const midway=await sample(75,.5), before=await sample(30,1), tail=await sample(102,1);
    const silent=await sample(130,.5);
    p.cues=[{tick:5,kind:'play',file:'fast',rate:2},{tick:5,kind:'play',file:'slow',rate:.5}];
    await sample(15,.5);
    const pitched=m.status().voices;
    await sample(36,1);
    const remaining=m.status().voices;
    p.cues=[
        {tick:0,kind:'loop',slot:2,file:'a',gain:.8,pan:.5,rate:.5,fade:0},
        {tick:60,kind:'loop',slot:2,file:'a',gain:.5,pan:-1,rate:1.5,fade:.5},
        {tick:100,kind:'loop',slot:2,file:'b',gain:.7,pan:1,rate:1,fade:.5},
        {tick:150,kind:'stopLoop',slot:2,fade:.5}
    ];
    const ramp=await sample(75,.5),both=await sample(115,1),tailOnly=await sample(165,1),after=await sample(185,1);
    m.close();
    return {midway,before,tail,silent,errors,pitched,remaining,ramp,both,tailOnly,after};
}"""


def web_signals(binary):
    with browser(binary,test=False) as player:
        player.send({"op":"pause","value":True})
        page=player.page
        page.wait_for_function("()=>Module.audioContext?.state==='suspended'")
        require(page.evaluate("()=>!window.ifscape.inspect().audio.activated && !Module.mixers?.size"),
                "Audio was activated before the first gesture")
        context=page.evaluate_handle("()=>Module.audioContext")
        page.keyboard.press("Enter")
        page.wait_for_function("()=>window.ifscape.inspect().audio.activated && Module.audioContext.state==='running'")
        require(page.evaluate("original=>Module.audioContext===original",context),
                "Did not reuse the prepared context on input")
        context.dispose()
        data=page.evaluate(MEASURE)
        shot=data["oneShot"]
        require(shot["rate"]==.5 and shot["hz"] and abs(shot["hz"]-240)<3 and
                shot["voices"]==0 and shot["peak"]<.0001,shot)
        require(data["initial"]["peak"]>.04 and data["end"]["peak"]>.04, data)
        a,b=data["middle"]["levels"]
        require(.01<a<.6 and 0<b<.4 and abs(a/.6+b/.4-1)<.08, data)
        require(len(data["end"]["levels"])==1 and 0<data["fall"]["levels"][0]<.4, data)
        require(not data["silence"]["levels"] and data["silence"]["peak"]<.0001 and
                len(data["burst"]["levels"])<=3 and max(data["burst"]["levels"])<.1 and
                data["stopped"]==0, data)
        require(data["retained"] and .08<data["initialLoop"][0]<.12 and .17<data["initialLoop"][1]<.21
                and data["movedLoop"][0]>.1 and data["movedLoop"][1]<1e-4 and min(data["mix"])>.02
                and data["replacement"][0]<1e-4 and data["replacement"][1]>.15
                and .03<data["fading"][1]<.15 and max(data["muted"])<1e-4
                and data["spatial"][0]<1e-4 and data["spatial"][1]>.04, data)
        studio = evaluate_monitor(page.context.browser, SEEK)
        require(not studio["errors"] and [r[0] for r in studio["midway"]] == ["a", "b"], studio)
        require(abs(studio["ramp"][0][2]-(.6875-.25/48000))<1e-6
                and [r[0] for r in studio["both"]]==["a","b"] and [r[0] for r in studio["tailOnly"]]==["b"]
                and not studio["after"],studio)
        fast, slow = studio["pitched"]
        require(
            fast["rate"] == 1
            and abs(fast["offset"] - 1 / 3) < 1e-5
            and slow["rate"] == 0.25
            and abs(slow["offset"] - 1 / 12) < 1e-5
            and [v["file"] for v in studio["remaining"]] == ["slow"],
            studio,
        )
        a, b = studio["midway"]
        require(abs(a[1] - (0.3 - 1.2 * a[3])) < 0.04 and abs(b[1] - (0.2 + 0.8 * b[3])) < 0.04, studio)
        require(
            len(studio["before"]) == 1
            and studio["before"][0][0] == "a"
            and len(studio["tail"]) == 1
            and abs(studio["tail"][0][1] - (0.24 - 1.6 * studio["tail"][0][3])) < 0.04
            and not studio["silent"],
            studio,
        )
    return {"webAudio":data,"studio":studio,"released":player.released}


def check_offsets(project,platform,binary,folder):
    def tap(key): return {"op":"tap","key":key}
    def step(n): return {"op":"advance","frames":n}
    cases={
        "expired":([tap(k) for k in "ABSNHFNHFNHF"]+[step(34)],41,58),
        "pitched":([tap(k) for k in "NHF"]+[step(24),tap("H"),step(22)],37,54),
        "fading":([tap("A"),step(9),tap("B"),step(27)],24,40),
        "loop":([tap("L"),step(7),tap("R"),step(50)],24,55),
    }
    result={}
    for name,(steps,start,end) in cases.items():
        script={"steps":steps, "trackAudio":True, "pace":{"start":start,"end":end}}
        run=execute(project,platform,binary,script,folder/name,render=True,timeout=30)
        require(run["ok"],run["errors"])
        pace=run["pace"]
        voices,audio=pace["audioStart"],pace["audio"]
        peak=audio.get("signalPeak",audio.get("sampledPeak"))
        if name=="expired":
            require(not voices and len(run["audioEvents"])==13, (voices,run["audioEvents"]))
        elif name=="pitched":
            require(len(voices)==1 and voices[0]["kind"]=="play" and voices[0]["rate"]==.5 and
                    voices[0]["sourceFrame"]==2000, voices)
        elif name=="loop":
            require(len(voices)==1 and voices[0]["kind"]=="loop" and voices[0]["slot"]==0
                    and abs(voices[0]["sourceFrame"]-1453.116666667)<.001 and voices[0]["rampFrames"]==13600, voices)
        else:
            require([(v["kind"],v["sourceFrame"],v["rampFrames"]) for v in voices]==
                    [("music",4000,15200),("tail",3200,15200)], voices)
            require(abs(voices[0]["gain"]-.4*11/30)<1e-6 and abs(voices[1]["gain"]-.38)<1e-6,voices)
        if audio["activated"]:
            require(audio["monitorMuted"],audio)
            require(peak==0 if name=="expired" else .07<peak<.18,(name,audio))
        result[name]={"voices":voices,"peak":peak,"activated":audio["activated"]}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True,help="new disposable working directory")
    parser.add_argument("--reports",type=Path,required=True)
    parser.add_argument("--jobs",type=int,default=4)
    args=parser.parse_args()
    args.work.mkdir(parents=True,exist_ok=False)
    project=fixture(args.work/"fixture")
    report={"version":VERSION,"platforms":{},"offsets":{}}
    for platform in ("windows","web"):
        binary=build(project,platform,args.work.resolve()/platform,clean=False,no_build=False,quiet=True,jobs=args.jobs)
        result=execute(project,platform,binary,{"steps":[{"op":"tap","key":k} for k in "ABSMNHF"],"trackAudio":True},
                       args.reports/platform,timeout=90,render=False)
        cues=result.get("audioEvents",[])
        require(result["ok"] and not result["audioOverflow"] and
                [(e["tick"],e["kind"],e.get("fade")) for e in cues]==[
                    (0,"reset",None),(1,"music",None),(3,"music",.5),(5,"stopMusic",.25),(7,"stopMusic",None),
                    (9,"play",None),(11,"play",None),(13,"play",None)] and
                [e.get("rate") for e in cues[-3:]]==[None,.5,2],
                (result.get("errors"),cues))
        report["platforms"][platform]=cues
        report["offsets"][platform]=check_offsets(project,platform,binary,args.reports/platform)
        if platform=="web":
            report.update(web_signals(binary))
    require(report["platforms"]["windows"]==report["platforms"]["web"],"Sound cues diverged")
    for name,case in report["offsets"]["windows"].items():
        require(case["voices"]==report["offsets"]["web"][name]["voices"],("Voice offset diverged",name))
    write_json(args.reports / "fades.json",report)
    print("Audio cues, Web Audio signal, interruption and Studio seek verified")


if __name__=="__main__":
    main()
