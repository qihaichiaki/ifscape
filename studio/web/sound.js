import {fileUrl} from './ui.js';

// Match the engine's two-channel balance. Browser decoding preserves a
// mono source, so upmix it before splitting into discrete left and right.
function balance(ctx,volume,output,pan){
  volume.channelCount=2;
  volume.channelCountMode='explicit';
  if(!pan){volume.connect(output);return [];}
  const side=pan>0?0:1,split=ctx.createChannelSplitter(2);
  const trim=ctx.createGain(),merge=ctx.createChannelMerger(2);
  trim.gain.value=1-Math.min(1,Math.abs(pan));
  volume.connect(split);
  split.connect(trim,side);
  trim.connect(merge,0,side);
  split.connect(merge,1-side,1-side);
  merge.connect(output);
  return [split,trim,merge];
}

// One listener, one clock. Seek from the logged simulation calls, including
// clips started before the in point. Muted sides never reach the destination.
export class Monitor {
  side='original';
  buffers=new Map();
  nodes=new Set();
  constructor(app){this.app=app;}
  unlock(){
    try{
      if(!this.ctx){
        const ctx=this.ctx=new AudioContext();
        this.output=ctx.createGain();
        this.meter=ctx.createAnalyser();
        this.meter.fftSize=1024;
        this.pcm=new Float32Array(this.meter.fftSize);
        this.output.connect(this.meter).connect(ctx.destination);
      }
      if(this.ctx.state==='suspended')this.ctx.resume().catch(()=>{});
    }catch(err){
      if(!this.failed)this.app.log('声音不可用 · '+err.message,true);
      this.failed=true;
    }
  }
  read(url){
    if(!this.buffers.has(url)){
      this.buffers.set(url,fetch(url).then(r=>{
        if(!r.ok)throw Error('声音资源版本不符或无法读取。');
        return r.arrayBuffer();
      }).then(data=>this.ctx.decodeAudioData(data)).catch(err=>{
        this.app.log('无法解码声音 · '+err.message,true);return null;
      }));
    }
    return this.buffers.get(url);
  }
  warm(p,events){
    if(!this.ctx)return;
    const paths=new Set(events.filter(e=>e.file).map(e=>e.file));
    for(const path of [...paths].slice(0,48))this.read(p.media+fileUrl(path));
  }
  choose(side){
    if(!['original','proposal','mute'].includes(side))throw Error('请选择原版、提案或静音。');
    this.silence();this.side=side;this.peak=0;
  }
  end(voice){
    if(!this.nodes.delete(voice))return;
    try{voice.node?.stop();}catch{}
    voice.node?.disconnect();voice.volume?.disconnect();
    for(const node of voice.balance||[])node.disconnect();
    if(this.song===voice)this.song=null;
  }
  reset(){
    for(const v of this.nodes)this.end(v);
    if(this.output)this.output.gain.value=1;
  }
  silence(){
    this.reset();this.current=null;
  }
  unload(p){
    if(this.current===p)this.silence();
    for(const url of this.buffers.keys())if(url.startsWith(p.media+'resource/'))this.buffers.delete(url);
  }
  close(){
    this.silence();this.buffers.clear();
    if(this.ctx&&this.ctx.state!=='closed')this.ctx.close().catch(()=>{});
    this.ctx=null;
  }
  ramp(voice){
    // Reconstruct both sides from simulation timestamps, including a seek
    // into a fade and clips which finished decoding after the cue.
    const e=voice.cue, stop=voice.stop;
    const elapsed=(this.tick-e.tick)/60;
    const current=stop?(stop.tick-e.tick)/60:elapsed;
    const incoming=e.fade?Math.min(1,Math.max(0,current/e.fade)):1;
    const remaining=stop?stop.fade-(this.tick-stop.tick)/60:(e.fade||0)-elapsed;
    if(stop&&remaining<=0){this.end(voice);return;}
    if(!voice.volume)return;
    const gain=voice.volume.gain,at=this.ctx.currentTime;
    gain.cancelScheduledValues(at);
    gain.setValueAtTime(e.gain*incoming*(stop?remaining/stop.fade:1),at);
    if(remaining>0){
      const until=at+remaining/this.speed;
      gain.linearRampToValueAtTime(stop?0:e.gain,until);
      if(stop)voice.node.stop(until);
    }
  }
  cue(p,e){
    if(e.kind==='reset'){this.reset();return;}
    if(e.kind==='volume'){this.output.gain.value=e.gain;return;}
    if(e.kind==='music'||e.kind==='stopMusic'){
      if(!e.fade){
        for(const old of this.nodes)if(old.cue.kind==='music')this.end(old);
      }else if(this.song){
        const old=this.song;
        this.song=null;
        old.stop=e;
        this.ramp(old);
        const tails=[...this.nodes].filter(v=>v.stop);
        if(tails.length>2)this.end(tails[0]);
      }
      if(e.kind==='stopMusic')return;
    }
    if(!e.file)return;
    if(this.nodes.size>=32&&e.kind!=='music'){
      const effects=Array.from(this.nodes).filter(v=>v.cue.kind!=='music');
      if(effects.length>=32)this.end(effects[0]);
    }
    const voice={cue:e};
    if(e.kind==='music')this.song=voice;
    this.nodes.add(voice);
    this.read(p.media+fileUrl(e.file)).then(buffer=>{
      if(!this.nodes.has(voice))return;
      const speed=e.kind==='play'?(e.rate??1):1;
      const offset=(this.tick-e.tick)*speed/60;
      if(!buffer||offset<0||(!e.loop&&offset>=buffer.duration)){this.end(voice);return;}
      const node=voice.node=this.ctx.createBufferSource();
      node.buffer=buffer;
      node.loop=!!e.loop;
      node.playbackRate.value=this.speed*speed;
      const volume=voice.volume=this.ctx.createGain();
      volume.gain.value=e.gain??1;
      node.connect(volume);
      voice.balance=balance(this.ctx,volume,this.output,e.pan||0);
      node.onended=()=>this.end(voice);
      node.start(0,offset%buffer.duration);
      if(e.kind==='music')this.ramp(voice);
      voice.offset=offset;
    }).catch(error=>{this.end(voice);this.app.log(error.message,true);});
  }
  move(p,rate=1){
    if(p.side!==this.side||!this.ctx)return;
    const tick=p.ticks, clock=this.ctx.currentTime;
    const drift=(clock-this.wall)*60*rate-(tick-this.start);
    if(this.current!==p||rate!==this.speed||this.trace!==p.cues||tick<this.tick||Math.abs(drift)>7){
      this.reset();this.current=p;this.speed=rate;
      this.start=tick;this.wall=clock;this.trace=p.cues;
      this.index=0;
      for(let i=p.cues.length-1;i>=0;i--)if(p.cues[i].kind==='reset'&&p.cues[i].tick<=tick){this.index=i;break;}
    }
    this.tick=tick;
    while(this.index<p.cues.length&&p.cues[this.index].tick<=tick)this.cue(p,p.cues[this.index++]);
    this.meter.getFloatTimeDomainData(this.pcm);
    for(const value of this.pcm)this.peak=Math.max(this.peak||0,Math.abs(value));
  }
  status(){
    return {side:this.side,state:this.ctx?.state||'locked',peak:this.peak||0,playing:this.current?.side||null,
      voices:[...this.nodes].filter(v=>v.node).map(v=>({file:v.cue.file,tick:v.cue.tick,offset:v.offset,rate:v.node.playbackRate.value}))};
  }
}
