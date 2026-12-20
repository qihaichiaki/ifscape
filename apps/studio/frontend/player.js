import {$,clamp} from './ui.js';
import {sample} from './timing.js';
import {Scene} from './scene.js';
import {prefix,segment} from './timeline.js';

const special = {ArrowUp:'UP',ArrowDown:'DOWN',ArrowLeft:'LEFT',ArrowRight:'RIGHT',Space:'SPACE',
  Enter:'ENTER',NumpadEnter:'ENTER',Escape:'ESCAPE',Tab:'TAB',Backspace:'BACKSPACE',Delete:'DELETE',
  ShiftLeft:'SHIFT',ShiftRight:'SHIFT',ControlLeft:'CTRL',ControlRight:'CTRL',AltLeft:'ALT',AltRight:'ALT'};
export const keyName = code=> special[code] || (/^(Key[A-Z]|Digit[0-9])$/.test(code)? code.at(-1) : '');
export const buttons = [[1,'LEFT'],[2,'RIGHT'],[4,'MIDDLE']];
export function mapPoint(canvas,event){
  const b=canvas.getBoundingClientRect();
  return [(event.clientX-b.left)*canvas.width/b.width,(event.clientY-b.top)*canvas.height/b.height];
}
export function fit(canvas,container) {
  const w=container.clientWidth,h=container.clientHeight;
  if (!w||!h) return;
  const scale=Math.min(w/canvas.width,h/canvas.height);
  Object.assign(canvas.style,{width:Math.round(scale*canvas.width)+'px',height:Math.round(scale*canvas.height)+'px'});
}

export function openFrame(title,stamp,path) {
  const iframe=document.createElement('iframe');
  iframe.tabIndex=-1;iframe.inert=true;
  iframe.title='WebGL 2 · '+title;
  iframe.src=path+'?test=1&studio=1&source='+stamp;
  $('#engines').append(iframe);
  return iframe;
}

export async function waitForPlayer(iframe){
  const started=performance.now();
  while(iframe.isConnected&&!iframe.contentWindow?.ifscape){
    if(iframe.contentWindow?.ifscapeError)throw Error(iframe.contentWindow.ifscapeError);
    if(performance.now()-started>90000)throw Error('玩家载入超时。检查 WebGL 2 与构建输出。');
    await new Promise(r=>setTimeout(r,30));
  }
  return iframe.contentWindow?.ifscape;
}

export class Player {
  get host(){return this.app.state?.host||this.app.host;}
  supports(feature){return this.host.features.includes(feature);}
  ticks=0;
  playing=false;
  keys=new Map();
  gamepads=new Set();
  buttons=0;
  events=[];
  timeline=[];
  pending=[];
  traceDirty=false;
  speed=1;
  cues=[];
  media='';
  constructor(app,secondary=false) {
    this.app=app;this.secondary=secondary;
    this.side=secondary?'proposal':'original';
    this.target=$(secondary?'#candidate':'#game');
    this.game=$('.surface',this.target);
    if(secondary){
      this.bind();new ResizeObserver(()=>this.resize()).observe(this.target);return;
    }
    this.scene=$('#scenePixels');
    this.overlay=$('#overlay');
    this.observer=new Scene(this);
    this.bind();
    new ResizeObserver(()=>this.resize()).observe($('#views'));
    for(const id of ['game','scene']) new ResizeObserver(()=>this.resize()).observe($('#'+id));
  }
  async load(state,path='game/',prepared=null) {
    this.close();
    this.copy=state.copy;this.media=this.secondary?path:'';
    const t=performance.now(),iframe=prepared?.frame||openFrame(state.title,state.stamp,path);
    this.frame=iframe;
    const endpoint=prepared?.endpoint||await waitForPlayer(iframe);
    if(iframe!==this.frame)return;
    this.api=endpoint;
    this.canvas=iframe.contentDocument.querySelector('#canvas');
    for (const c of this.secondary?[this.game]:[this.game,this.scene,this.overlay]) {
      c.width=this.canvas.width; c.height=this.canvas.height;
    }
    this.textureScale(state);
    this.resize();
    this.content=null;
    this.resetTrace();
    this.lastClip=null;
    this.source=state.stamp;
    if(this.secondary)return;
    if(prepared){
      this.content=state.content;
      this.lastClip=prepared.lastClip;
      this.acceptReplay(prepared.reply,prepared.clip,true);
      this.app.previewIssue('');
    }else this.setDocument(state);
    $(state.view.mode==='game'?'#game':'#scene').focus({preventScroll:true});
    this.frameLoop=window.requestAnimationFrame(t=>this.animate(t));
    this.app.log('WebGL 2  ·  '+state.title+'  ·  '+this.canvas.width+' × '+this.canvas.height+'  ·  '+Math.round(performance.now()-t)+' ms');
  }
  resize(){
    fit(this.game,this.target);
    if(this.secondary)return;
    fit(this.scene,$('#scene'));
    this.overlay.style.width=this.scene.style.width;
    this.overlay.style.height=this.scene.style.height;
    $('#dragTarget').style.width=this.scene.style.width;
    $('#dragTarget').style.height=this.scene.style.height;
    this.observer.guides.draw();
    this.app.review?.resize();
  }
  current() {
    this.ensureSnapshot();
    return {...this.last,ticks:this.ticks,playing:this.playing,content:this.content};
  }
  resetTrace(){
    this.keys.clear(); this.gamepads.clear(); this.buttons=0;
    this.events=[];this.timeline=[];this.pending=[];this.ticks=0;this.cues=[];
    this.traceDirty=true;
    this.startGeneration=0;this.arrival=undefined;
    this.needsSnapshot=false;
  }
  trace(){
    return {steps:this.events,recordedTicks:this.ticks,seed:this.seed,scene:this.initialScene,
            ...(this.arrival?{arrival:this.arrival}:{}),
            recordedWith:this.last?.version,history:this.timeline,content:this.content};
  }
  record(op){
    const prev=this.events.at(-1);
    if(op.op==='advance' && prev?.op==='advance') prev.frames+=op.frames;
    else this.events.push({...op});
    this.traceDirty=true;
  }
  textureScale(state){
    const mode=state.document?.files?.['game.json']?.pixelArt?'pixelated':'auto';
    this.game.style.imageRendering=mode;
    if(!this.secondary)this.scene.style.imageRendering=mode;
  }
  setDocument(state,force=false){
    if(!this.api||!force&&this.content===state.content&&!this.failure)return;
    const retry=!!this.failure;
    this.failure='';
    try{
      this.mount(state,retry);
    }catch(error){
      // A valid scene can still be rejected by the startup script. Never
      // attribute the previous frame to that draft or stop the sync loop.
      if(!state.dirty&&!this.last&&!state.editorArrival&&state.editorScene===state.entryScene)throw error;
      this.content=null;
      this.failure=String(error.message||error).slice(0,4096);
      this.app.log(this.failure,true);
      if(!this.last||state.editorScene!==state.entryScene){
        // On recovery the rejected edit may be the first thing attempted.
        // A failed patch leaves the original game files mounted.
        const base=this.api.control({op:'replayTo',mounted:true,script:{steps:[],trackAudio:true}});
        if(base.ok){this.resetTrace();this.receive(base);}
      }
    }
    this.app.previewIssue(this.failure);
  }
  mount(state,retry){
    const t=performance.now();
    const previous=this.content;
    if(previous&&this.ticks)this.lastClip=structuredClone(this.trace());
    this.playing=false;
    this.app.mix.silence();
    if(retry||previous||state.dirty||state.document.saved.length||Object.keys(state.savedFiles||{}).length){
      const reload=this.api.patchFiles({...state.savedFiles,...state.document.files},'reloadData');
      if(!reload.ok||!reload.reload?.accepted)throw Error(reload.errors?.join('\n')||'预览失败，保留上一次画面。');
    }
    // reloadData has validated the mounted data. Rebuild the simulation
    // from its configured origin without decoding these same assets twice.
    this.textureScale(state);
    const scene=state.editorScene,{seed=1}=state.document.files['game.json'];
    const reply=this.api.control({op:'replayTo',mounted:true,
      script:{scene,seed,arrival:state.editorArrival,steps:[],trackAudio:true}});
    if(!reply.ok)throw Error(reply.errors?.join('\n')||'开局预览失败。');
    this.content=state.content;
    this.resetTrace();
    this.receive(reply);
    if(previous||retry){
      this.app.log('预览已更新  ·  '+scene+'  ·  '+(performance.now()-t).toFixed(1)+' ms');
      this.app.panels.inspector();
    }
  }
  snapshot(value){
    this.needsSnapshot=false;
    if(!this.secondary&&this.last?.scene!==value.scene)this.observer.reset();
    if(!this.startGeneration) {
      this.startGeneration=value.generation;
      this.initialScene=value.scene;this.seed=value.seed;this.arrival=value.arrival;
    }
    this.last={...value,generation:value.generation-this.startGeneration+1};
    if(this.timeline.at(-1)?.generation!==this.last.generation){
      this.timeline.push({ticks:this.ticks,generation:this.last.generation,scene:this.last.scene});
      this.traceDirty=true;
    }
  }
  ensureSnapshot(){
    // Keep the full graph off intermediate frames. Sampling for the live
    // inspector, pausing or freezing must read the exact current world.
    if(!this.needsSnapshot||!this.api)return;
    const state=this.api.inspect();
    if(state.ok===false)throw Error(state.errors?.join('\n')||'读取游戏现场失败。');
    this.snapshot(state);
  }
  receive(reply,base=0,draw=true,advanced=0) {
    if(!reply.ok)throw Error(reply.errors?.join('\n')||'游戏运行失败。');
    if(reply.audioOverflow)throw Error('声音事件超过 65536 条，请缩短录制。');
    for(const event of reply.audioEvents||[])this.cues.push({...event,tick:event.tick+base});
    if(reply.sessionScenes?.length&&reply.final&&this.startGeneration){
      // A single frame, seek or drive can traverse several scenes. Use the
      // engine's transition ticks instead of the end of the input batch.
      const first=reply.final.generation-this.startGeneration+2-reply.sessionTicks.length;
      for(const [i,scene] of reply.sessionScenes.entries()){
        const generation=first+i;
        if(generation>(this.timeline.at(-1)?.generation||0))
          this.timeline.push({generation,scene,ticks:base+reply.sessionTicks[i]});
      }
    }
    if(reply.progress)this.needsSnapshot=true;
    else this.snapshot(reply.final);
    this.deferred=!draw;
    if(draw)this.copySurface();
    this.app.preview.progress(this,advanced,draw);
    if(this.playing)this.app.mix.move(this);
    if(reply.progress){
      if(performance.now()-this.app.lastFrame>90){
        this.app.lastFrame=performance.now();
        this.app.showTime({...reply.progress,ticks:this.ticks,playing:this.playing});
      }
    }else if(!this.secondary){
      this.paint();
      this.app.frame(this.current());
    }
  }
  copySurface(){
    this.game.getContext('2d',{alpha:false}).drawImage(this.canvas,0,0);
    this.displayed=this.ticks;
    this.deferred=false;
  }
  flush(){
    if(!this.api)return;
    if(!this.deferred){this.ensureSnapshot();return;}
    // A stop, screenshot or precise seek needs this tick, even if playback
    // skipped its draw. An empty batch presents without touching the input.
    const reply=this.api.control({steps:[]});
    if(!reply.ok)throw Error(reply.errors.join(' '));
    this.snapshot(reply.final);
    this.copySurface();
  }
  paint(){
    if(!this.canvas||!this.last)return;
    this.observer.render();
  }
  observe(query){return this.api.control(query);}
  draw(query,canvas,crop=[0,0]){
    const reply=this.observe(query);
    if(!reply.ok)throw Error(reply.errors?.join(' ')||'无法预览，请检查参数。');
    canvas.getContext('2d',{alpha:false}).drawImage(this.canvas,...crop);
    return reply;
  }
  replay(clip,quiet=false,mounted=false,draw=true){
    if(!clip||!Array.isArray(clip.steps))throw Error('尚无可重复的片段。');
    const t=performance.now();
    this.playing=false;
    const reply=this.api.control({op:'replayTo',mounted,deferPreview:!draw,
      script:{scene:clip.scene,seed:clip.seed,arrival:clip.arrival,steps:clip.steps,trackSessions:true,trackAudio:true}});
    if(!reply.ok)throw Error(reply.errors?.join(' '));
    this.acceptReplay(reply,clip,draw);
    this.seekMs=performance.now()-t;
    if(!quiet)this.app.log('从开局定位到 '+this.ticks+' 步 · '+this.seekMs.toFixed(1)+' ms');
  }
  acceptReplay(reply,clip,draw){
    this.resetTrace();
    this.timeline=reply.sessionTicks.map((ticks,i)=>({generation:i+1,ticks,scene:reply.sessionScenes?.[i]}));
    this.startGeneration=reply.final.generation-this.timeline.length+1;
    this.seed=clip.seed;this.initialScene=clip.scene;this.arrival=clip.arrival;
    this.events=structuredClone(clip.steps);this.ticks=clip.recordedTicks;
    this.receive(reply,0,draw);
  }
  jump(clip,tick,force=false,draw=true){
    if(force||tick<this.ticks||!this.last?.running){
      this.replay(prefix(clip,tick),true,!force,draw);
    }else if(tick>this.ticks){
      const base=this.ticks,steps=segment(clip.steps,base,tick);
      const reply=this.api.control({steps,trackAudio:true,trackSessions:true,deferPreview:!draw});
      if(!reply.ok)throw Error(reply.errors.join(' '));
      for(const op of steps)this.record(op);
      this.ticks=tick;
      this.receive(reply,base,draw,tick-base);
    }else if(draw)this.flush();
  }
  step(frames=1,draw=frames>0||!this.playing,studioPlayback=false){
    const steps=this.pending.splice(0);
    if(frames>0)steps.push({op:'advance',frames});
    if(!steps.length)return;
    const sampleGamepads=frames>0&&this.playing&&document.hasFocus()&&document.activeElement===this.target;
    const result=this.api.control({steps,trackAudio:true,trackSessions:true,deferPreview:!draw,sampleGamepads,studioPlayback});
    if(!result.ok)throw Error(result.errors.join(' '));
    if(result.padSteps?.length){
      steps.splice(steps.length-1,0,...result.padSteps);
      for(const pad of result.padSteps){
        if(pad.connected===false)this.gamepads.delete(pad.player??1);
        else this.gamepads.add(pad.player??1);
      }
    }
    for(const op of steps)this.record(op);
    this.ticks+=frames;
    this.receive(result,this.ticks-frames,draw,frames);
  }
  release(){
    if(this.keys.size||this.gamepads.size||this.buttons||this.pending.length) {
      this.keys.clear();this.gamepads.clear();this.buttons=0;
      this.pending.push({op:'clear'});
      if(this.api)this.step(0);
    }
  }
  input(op){
    if(!this.playing)return;
    this.pending.push(op);
    if(this.pending.length>256)this.step(0);
  }
  operate(op,a={}){
    if(!this.api)throw Error('游戏正在载入。');
    if(op!=='play'&&op!=='pick'&&op!=='capture')this.app.mix.silence();
    if(op==='play'){
      this.app.mix.move(this);this.playing=true;this.previous=performance.now();this.balance=0;
      if(!this.target.hidden)this.target.focus({preventScroll:true});
    }else if(op==='pause'){
      this.playing=false;this.release();this.flush();
    }else if(op==='step'){
      this.playing=false;
      if(!Number.isInteger(a.frames??1)||a.frames<1||a.frames>216000)throw Error('步数超出范围。');
      this.step(a.frames??1);
    }else if(op==='stop'){
      this.playing=false;
      const arrival=this.secondary?this.arrival:this.app.state.editorArrival;
      this.resetTrace();
      const scene=this.secondary?this.initialScene:this.app.state.editorScene;
      this.receive(this.api.control({op:'replayTo',script:{scene,arrival,steps:[],trackAudio:true}}));
    }else if(op==='drive'){
      this.playing=false;this.release();
      const base=this.ticks;
      const reply=this.api.control({steps:a.steps,trackAudio:true,trackSessions:true});
      if(!reply.ok)throw Error(reply.errors?.join(' '));
      for(const event of a.steps){
        this.record(event);
        if(event.op==='advance')this.ticks+=event.frames;
      }
      this.receive(reply,base);
    }else if(op==='pick'){
      if(a.view==='collision'){
        if(!a.point||a.rect)throw Error('碰撞层拾取需要单个像素点。');
        this.ensureSnapshot();
        return this.observer.collisionView(a.point);
      }
      return this.observer.pick(a.point,a.rect,a.view);
    }else if(op==='replay'){
      this.replay(this.lastClip);
    }else if(op==='capture'){
      if(a.view==='collision'){
        this.ensureSnapshot();
        return this.observer.collisionView();
      }
      const source=a.view==='game'?this.game:this.scene;
      if(source===this.game)this.flush();
      if(source===this.scene&&this.app.state.view.mode==='game')this.observer.render(true);
      return {png:source.toDataURL('image/png')};
    }else throw Error('不支持的播放器操作。');
    if(!this.secondary)this.app.frame(this.current(),true);
    return {frame:this.last.frame,ticks:this.ticks,playing:this.playing};
  }
  animate(now){
    if(!this.api)return;
    this.frameLoop=requestAnimationFrame(t=>this.animate(t));
    if(document.hidden)return;
    this.observer.fly(now);
    if(this.app.review.active){this.app.review.animate(now);return;}
    this.pump(now);
  }
  pump(now){
    if(!this.playing)return;
    const dt=clamp(now-this.previous,0,150);
    this.previous=now;
    this.balance+=dt*60*this.speed/1000;
    const frames=Math.floor(this.balance);
    this.balance-=frames;
    if(!frames)return;
    const gameOnly=!this.secondary&&!this.app.review.active&&this.app.state.view.mode==='game';
    try{this.step(frames,this.app.preview.due(frames),gameOnly);}
    catch(e){this.playing=false;this.app.error(e);}
  }
  bind(){
    const target=this.target;
    target.addEventListener('blur',()=>this.release());
    addEventListener('blur',()=>this.release());
    document.addEventListener('visibilitychange',()=>{if(document.hidden)this.release();});
    for(const type of ['keydown','keyup']) target.addEventListener(type,e=>{
      if(e.isComposing||!this.playing)return;
      const key=keyName(e.code);
      if(!key)return;
      if(e.repeat){e.preventDefault();e.stopPropagation();return;}
      e.preventDefault(); e.stopPropagation();
      const down=type==='keydown';
      const before=Array.from(this.keys.values()).includes(key);
      if(down)this.keys.set(e.code,key);else this.keys.delete(e.code);
      if(before!==Array.from(this.keys.values()).includes(key))this.input({op:'key',key,down});
    });
    for(const type of ['pointerdown','pointermove','pointerup']) target.addEventListener(type,e=>{
      if(!e.isPrimary)return;
      const [x,y]=mapPoint(this.game,e);
      if(type==='pointerdown'){
        target.focus({preventScroll:true});target.setPointerCapture(e.pointerId);
      }
      if(!this.playing||document.activeElement!==target)return;
      const changed=(this.buttons^e.buttons)&7;
      if(!changed)this.input({op:'mouse',x,y});
      for(const [mask,key] of buttons) if(changed&mask)this.input({op:'mouse',x,y,button:key,down:!!(e.buttons&mask)});
      this.buttons=e.buttons&7;
    });
    target.addEventListener('pointercancel',()=>this.release());
    target.addEventListener('wheel',e=>{
      if(document.activeElement!==target)return;
      const [x,y]=mapPoint(this.game,e);
      e.preventDefault();this.input({op:'mouse',x,y,wheel:-e.deltaY/100});
    },{passive:false});
    target.addEventListener('contextmenu',e=>e.preventDefault());
  }
  close(){
    this.failure='';
    this.observer?.reset();
    this.app.mix.unload(this);
    cancelAnimationFrame(this.frameLoop);
    this.playing=false;
    if(this.api){
      const t=performance.now(),stats=this.api.stop();
      sample('release',t,{side:this.side,stats});
      if(this.secondary)this.app.releasedProposal=stats;
      else this.app.released=stats;
    }
    this.frame?.remove();this.frame=this.api=this.canvas=this.last=null;this.deferred=false;
  }
}
