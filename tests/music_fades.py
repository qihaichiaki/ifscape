"""Cues on both hosts, rendered Web Audio, and a mid-crossfade Studio seek."""
import argparse
import math
from pathlib import Path
import struct
import wave

from host import ROOT, browser, require, serve
from tools.cli.project import Project, VERSION, build, write_json
from tools.cli.runner import execute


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
    end}
""", encoding="utf-8")
    with wave.open(str(folder / "assets/tone.wav"),"wb") as source:
        source.setparams((1,2,48000,0,"NONE","NONE"))
        source.writeframes(b"".join(struct.pack("<h",int(8100*math.sin(i*math.tau/100))) for i in range(4800)))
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
    m.gain.disconnect(meter);
    return {initial,middle,end,fall,silence,burst,stopped:m.music.size,sampleRate:context.sampleRate};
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
    m.close();
    return {midway,before,tail,silent,errors};
}"""


def web_signals(binary):
    with browser(binary,test=False) as player:
        player.send({"op":"pause","value":True})
        page=player.page
        page.keyboard.press("Enter")
        page.wait_for_function("()=>window.ifscape.inspect().audio.activated && Module.audioContext.state==='running'")
        data=page.evaluate(MEASURE)
        require(data["initial"]["peak"]>.04 and data["end"]["peak"]>.04, data)
        a,b=data["middle"]["levels"]
        require(.01<a<.6 and 0<b<.4 and abs(a/.6+b/.4-1)<.08, data)
        require(len(data["end"]["levels"])==1 and 0<data["fall"]["levels"][0]<.4, data)
        require(not data["silence"]["levels"] and data["silence"]["peak"]<.0001 and
                len(data["burst"]["levels"])<=3 and max(data["burst"]["levels"])<.1 and
                data["stopped"]==0, data)
        with serve(ROOT/"studio/web") as url:
            tab=page.context.browser.new_page()
            tab.goto(url+"sound.js")
            studio=tab.evaluate(SEEK)
            tab.close()
            require(not studio["errors"] and [r[0] for r in studio["midway"]]==["a","b"],studio)
            a,b=studio["midway"]
            require(abs(a[1]-(.3-1.2*a[3]))<.04 and abs(b[1]-(.2+.8*b[3]))<.04, studio)
            require(len(studio["before"])==1 and studio["before"][0][0]=="a" and
                    len(studio["tail"])==1 and abs(studio["tail"][0][1]-(.24-1.6*studio["tail"][0][3]))<.04
                    and not studio["silent"], studio)
    return {"webAudio":data,"studio":studio,"released":player.released}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True,help="new disposable working directory")
    parser.add_argument("--reports",type=Path,required=True)
    parser.add_argument("--jobs",type=int,default=4)
    args=parser.parse_args()
    args.work.mkdir(parents=True,exist_ok=False)
    project=fixture(args.work/"fixture")
    report={"version":VERSION,"platforms":{}}
    for platform in ("windows","web"):
        binary=build(project,platform,args.work.resolve()/platform,clean=False,no_build=False,quiet=True,jobs=args.jobs)
        result=execute(project,platform,binary,{"steps":[{"op":"tap","key":k} for k in "ABSM"],"trackAudio":True},
                       args.reports/platform,timeout=90,render=False)
        cues=result.get("audioEvents",[])
        require(result["ok"] and not result["audioOverflow"] and
                [(e["tick"],e["kind"],e.get("fade")) for e in cues]==[
                    (0,"reset",None),(1,"music",None),(3,"music",.5),(5,"stopMusic",.25),(7,"stopMusic",None)],
                (result.get("errors"),cues))
        report["platforms"][platform]=cues
        if platform=="web":
            report.update(web_signals(binary))
    require(report["platforms"]["windows"]==report["platforms"]["web"],"Sound cues diverged")
    write_json(args.reports / "fades.json",report)
    print("Audio cues, Web Audio signal, interruption and Studio seek verified")


if __name__=="__main__":
    main()
