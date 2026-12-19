import {fileUrl} from './ui.js';

// Match the engine's two-channel balance. Browser decoding preserves a
// mono source, so upmix it before splitting into discrete left and right.
function balance(ctx,volume,pan){
  volume.channelCount=2;
  volume.channelCountMode='explicit';
  if(!pan)return [];
  const side=pan>0?0:1,split=ctx.createChannelSplitter(2);
  const trim=ctx.createGain(),merge=ctx.createChannelMerger(2);
  trim.gain.value=1-Math.min(1,Math.abs(pan));
  volume.connect(split);
  split.connect(trim,side);
  trim.connect(merge,0,side);
  split.connect(merge,1-side,1-side);
  return [split,trim,merge];
}

// Integrate pitch in 48 kHz source frames, as the game does when skipping
// an unplayed prefix. Each simulation tick spans exactly 800 output frames.
function loopState(v,tick){
  const n=(tick-v.step)*800, m=Math.min(n,v.span), t=v.span?m/v.span:1;
  const a=v.from[2],b=v.to[2];
  const frames=(n-m)*b+m*a+(m?(b-a)*m*(m-1)/(2*v.span):0);
  return {offset:v.phase+frames/48000,remaining:(v.span-m)/48000,
    values:v.from.map((start,i)=>start+(v.to[i]-start)*t)};
}

// One listener, one clock. Seek from the logged simulation calls, including
// clips started before the in point. Muted sides never reach the destination.
export class Monitor {
  side='original';
  buffers=new Map();
  nodes=new Set();
  loops=new Map();
  tails=new Map();
  faders=new Map();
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
    const hit=this.buffers.get(url);
    if(hit){
      this.buffers.delete(url);
      this.buffers.set(url,hit);
      return hit.promise;
    }
    const ctx=this.ctx,entry={bytes:0};
    entry.promise=fetch(url).then(r=>{
      if(!r.ok)throw Error('声音资源版本不符或无法读取。');
      return r.arrayBuffer();
    }).then(data=>ctx.decodeAudioData(data)).then(buffer=>{
      entry.bytes=buffer.length*buffer.numberOfChannels*4;
      this.trim();
      return buffer;
    }).catch(err=>{
      if(this.buffers.get(url)===entry){
        this.buffers.delete(url);
        this.app.log('无法解码声音 · '+err.message,true);
      }
      return null;
    });
    this.buffers.set(url,entry);
    return entry.promise;
  }
  trim(){
    // Voice nodes retain their own buffers. Limit the pool available for
    // seeking back and forth instead of holding an entire two-sided session.
    const active=new Set([...this.nodes].map(v=>v.url));
    let idle=0,count=0;
    for(const [url,entry] of [...this.buffers].reverse()){
      if(active.has(url)||!entry.bytes)continue;
      if(idle+entry.bytes>16*1024*1024||++count>48)this.buffers.delete(url);
      else idle+=entry.bytes;
    }
  }
  readVoice(p,v){
    v.url=p.media+fileUrl(v.cue.file);
    if(v.cue.tick===this.tick)return this.read(v.url);
    // A seek may replace a voice before this batch of cues finishes.
    return Promise.resolve().then(()=>this.nodes.has(v)?this.read(v.url):null);
  }
  warm(p,events){
    if(!this.ctx)return;
    if(events.some(e=>e.kind==='reverb'&&e.gain))this.acoustics(p)?.prime(this.ctx);
    const paths=new Set(events.filter(e=>e.file&&e.kind!=='prepare'&&e.tick<=120).map(e=>e.file));
    for(const path of [...paths].slice(0,8))this.read(p.media+fileUrl(path));
  }
  choose(side){
    if(!['original','proposal','mute'].includes(side))throw Error('请选择原版、提案或静音。');
    this.silence();this.side=side;this.peak=0;
  }
  end(voice){
    if(!this.nodes.delete(voice))return;
    try{voice.node?.stop();}catch{}
    voice.node?.disconnect();voice.volume?.disconnect();
    voice.route?.close();
    for(const node of voice.balance||[])node.disconnect();
    if(this.song===voice)this.song=null;
    const slot=voice.cue.slot;
    if(this.loops.get(slot)===voice)this.loops.delete(slot);
    if(this.tails.get(slot)===voice)this.tails.delete(slot);
    this.trim();
  }
  reset(){
    for(const v of this.nodes)this.end(v);
    this.graph?.close();
    this.graph=null;
    this.faders.clear();
    if(this.output)this.output.gain.value=1;
  }
  // Use the mounted player's graph, including for a candidate from another
  // build. Older players have no bus controls and can still be reviewed dry.
  acoustics(p){
    return p.frame?.contentWindow?.IfscapeAcoustics??globalThis.IfscapeAcoustics;
  }
  connect(node,voice,bus,send=0,occlusion=0,dry=1){
    if(this.graph)voice.route=this.graph.route(node,bus,send,occlusion,dry);
    else node.connect(this.output);
  }
  fader(e){
    if(!this.graph)return;
    const key=e.bus||'reverb',old=this.faders.get(key);
    const level=(v,t)=>v.from+(v.to-v.from)*(v.span?Math.min(1,(t-v.tick)/v.span):1);
    const from=old?level(old,e.tick):(e.bus?1:0);
    const f={tick:e.tick,from,to:e.gain,span:e.fade*60};
    this.faders.set(key,f);
    const start=level(f,this.tick),fade=Math.max(0,e.fade-(this.tick-e.tick)/60)/this.speed;
    if(e.bus)this.graph.bus(e.bus,e.gain,fade,start);
    else this.graph.room({...e,fade},start);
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
  loopRamp(v){
    const state=loopState(v,this.tick);
    if(v.tail&&!state.remaining){this.end(v);return;}
    if(!v.node)return;
    const at=this.ctx.currentTime,until=at+state.remaining/this.speed;
    const params=[v.left.gain,v.right.gain,v.node.playbackRate];
    v.route?.update(v.bus,v.to[3],v.to[4],state.remaining/this.speed,v.to[5],
                    {send:state.values[3],occlusion:state.values[4],dry:state.values[5]});
    params.forEach((param,i)=>{
      const factor=i===2?this.speed:1;
      param.cancelScheduledValues(at);
      param.setValueAtTime(state.values[i]*factor,at);
      if(state.remaining)param.linearRampToValueAtTime(v.to[i]*factor,until);
    });
    if(v.tail)v.node.stop(until);
  }
  loopCue(p,e){
    const slot=e.slot,old=this.loops.get(slot),tail=this.tails.get(slot);
    const span=Math.round((e.fade||0)*48000),rate=e.rate??1,pan=e.pan??0,gain=e.gain??0;
    const to=[gain*(1-Math.max(pan,0)),gain*(1+Math.min(pan,0)),rate,e.send??0,e.occlusion??0,e.dry??1];
    if(old){
      const {offset,values}=loopState(old,e.tick);
      Object.assign(old,{step:e.tick,phase:offset,from:values,span});
      if(e.kind==='loop'&&e.file===old.cue.file){
        old.bus=e.bus??'effects';
        old.to=to;
        this.loopRamp(old);
        return;
      }
    }
    if(tail&&(!span||old))this.end(tail);
    if(old){
      if(!span)this.end(old);
      else{
        this.loops.delete(slot);
        this.tails.set(slot,old);
        old.tail=true;
        old.to=[0,0,...old.from.slice(2)];
        this.loopRamp(old);
      }
    }
    if(e.kind==='stopLoop')return;
    const v={cue:e,step:e.tick,phase:0,from:[0,0,...to.slice(2)],to,span,bus:e.bus??'effects'};
    this.loops.set(slot,v);
    this.nodes.add(v);
    this.readVoice(p,v).then(buffer=>{
      if(!this.nodes.has(v))return;
      if(!buffer){this.end(v);return;}
      const ctx=this.ctx,node=v.node=ctx.createBufferSource();
      node.buffer=buffer;node.loop=true;
      const split=ctx.createChannelSplitter(2),merge=ctx.createChannelMerger(2);
      const volume=v.volume=ctx.createGain();
      volume.channelCount=2;volume.channelCountMode='explicit';
      const left=v.left=ctx.createGain(),right=v.right=ctx.createGain();
      node.connect(volume).connect(split);
      split.connect(left,0);split.connect(right,1);
      left.connect(merge,0,0);right.connect(merge,0,1);
      this.connect(merge,v,v.bus,v.from[3],v.from[4],v.from[5]);
      v.balance=[split,merge,left,right];
      node.onended=()=>this.end(v);
      v.offset=loopState(v,this.tick).offset;
      node.start(0,v.offset%buffer.duration);
      this.loopRamp(v);
    }).catch(error=>{this.end(v);this.app.log(error.message,true);});
  }
  cue(p,e){
    if(e.kind==='prepare')return;
    if(e.kind==='reset'){this.reset();return;}
    if(!this.graph){
      const Graph=this.acoustics(p);
      if(Graph)this.graph=new Graph(this.ctx,this.output);
    }
    if(e.kind==='bus'||e.kind==='reverb'){this.fader(e);return;}
    if(e.kind==='volume'){this.output.gain.value=e.gain;return;}
    if(e.kind==='loop'||e.kind==='stopLoop'){this.loopCue(p,e);return;}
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
      const effects=Array.from(this.nodes).filter(v=>v.cue.kind==='play');
      if(effects.length>=32)this.end(effects[0]);
    }
    const voice={cue:e};
    if(e.kind==='music')this.song=voice;
    this.nodes.add(voice);
    this.readVoice(p,voice).then(buffer=>{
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
      voice.balance=balance(this.ctx,volume,e.pan||0);
      this.connect(voice.balance.at(-1)||volume,voice,e.bus??(e.kind==='music'?'music':'effects'),
                   e.send,e.occlusion,e.dry);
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
