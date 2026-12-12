import {$,clamp,clock} from './ui.js';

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

export class Player {
  ticks=0;
  playing=false;
  keys=new Map();
  buttons=0;
  events=[];
  timeline=[];
  pending=[];
  traceDirty=false;
  speed=1;
  constructor(app) {
    this.app=app;
    this.game=$('#gamePixels');
    this.scene=$('#scenePixels');
    this.overlay=$('#overlay');
    this.bind();
    new ResizeObserver(()=>this.resize()).observe($('#views'));
    for(const id of ['game','scene']) new ResizeObserver(()=>this.resize()).observe($('#'+id));
  }
  async load(state, path='game/') {
    this.close();
    this.copy=state.copy;
    const iframe=document.createElement('iframe');
    iframe.tabIndex=-1;
    iframe.title='WebGL 2 · '+state.title;
    iframe.src=path+'?test=1&source='+state.stamp;
    this.frame=iframe;
    $('#engines').append(iframe);
    const t=performance.now();
    while(this.frame===iframe&&!iframe.contentWindow?.ifscape) {
      if(iframe.contentWindow?.ifscapeError) throw Error(iframe.contentWindow.ifscapeError);
      if(performance.now()-t>90000)throw Error('玩家载入超时。检查 WebGL 2 与构建输出。');
      await new Promise(r=>setTimeout(r,30));
    }
    if(iframe!==this.frame) return;
    this.api=iframe.contentWindow.ifscape;
    this.canvas=iframe.contentDocument.querySelector('#canvas');
    for (const c of [this.game,this.scene,this.overlay]) {
      c.width=this.canvas.width; c.height=this.canvas.height;
    }
    this.resize();
    this.content=null;
    this.resetTrace();
    this.source=state.stamp;
    this.setDocument(state);
    this.frameLoop=window.requestAnimationFrame(t=>this.animate(t));
    this.app.log('WebGL 2  ·  '+state.title+'  ·  '+this.canvas.width+' × '+this.canvas.height+'  ·  '+Math.round(performance.now()-t)+' ms');
  }
  resize(){
    fit(this.game,$('#game'));
    fit(this.scene,$('#scene'));
    this.overlay.style.width=this.scene.style.width;
    this.overlay.style.height=this.scene.style.height;
    this.decorate();
  }
  current() {
    return {...this.last,ticks:this.ticks,playing:this.playing,content:this.content};
  }
  resetTrace(){
    this.keys.clear(); this.buttons=0;
    this.events=[];this.timeline=[];this.pending=[];this.ticks=0;
    this.traceDirty=true;
    this.startGeneration=0;
  }
  trace(){
    return {steps:this.events,recordedTicks:this.ticks,seed:this.seed,scene:this.initialScene,
            recordedWith:this.last?.version,history:this.timeline,content:this.content};
  }
  record(op){
    const prev=this.events.at(-1);
    if(op.op==='advance' && prev?.op==='advance') prev.frames+=op.frames;
    else this.events.push({...op});
    this.traceDirty=true;
  }
  setDocument(state){
    if(!this.api||this.content===state.content)return;
    const t=performance.now();
    const previous=this.content;
    this.playing=false;
    const reply=previous||state.dirty||state.document.saved.length ?
      this.api.patchFiles(state.document.files,'reloadData') : this.api.control({op:'inspect'});
    if(!reply.ok) throw Error(reply.errors?.join('\n')||'预览失败，保留上一次画面。');
    this.content=state.content;
    this.resetTrace();
    this.receive(reply);
    if(previous)this.app.log('预览已更新  ·  从开局重新运行  ·  '+(performance.now()-t).toFixed(1)+' ms');
  }
  receive(reply) {
    if(!reply.ok)throw Error(reply.errors?.join('\n')||'游戏运行失败。');
    const value=reply.final;
    if(!this.startGeneration) {
      this.startGeneration=value.generation;
      this.initialScene=value.scene;this.seed=value.seed;
    }
    this.last={...value,generation:value.generation-this.startGeneration+1};
    if(this.timeline.at(-1)?.generation!==this.last.generation){
      this.timeline.push({ticks:this.ticks,generation:this.last.generation,scene:this.last.scene});
      this.traceDirty=true;
    }
    this.paint();
    this.app.frame(this.current());
  }
  paint(){
    if(!this.canvas||!this.last)return;
    const mode=this.app.state.view.mode;
    if(mode!=='scene') this.game.getContext('2d',{alpha:false}).drawImage(this.canvas,0,0);
    if(mode!=='game')this.scene.getContext('2d',{alpha:false}).drawImage(this.canvas,0,0);
    this.decorate();
  }
  decorate() {
    if(!this.last||!this.app.state)return;
    const ctx=this.overlay.getContext('2d'),{width:w,height:h}=this.overlay;
    ctx.clearRect(0,0,w,h);
    if(this.app.state.view.grid && this.app.state.dimension==='2d') {
      ctx.lineWidth=1;ctx.strokeStyle='rgba(209,245,255,.12)';
      ctx.beginPath();
      for(let x=w/2%64;x<w;x+=64){ctx.moveTo(x+.5,0);ctx.lineTo(x+.5,h);}
      for(let y=h/2%64;y<h;y+=64){ctx.moveTo(0,y+.5);ctx.lineTo(w,y+.5);}
      ctx.stroke();
    }
    const entity=this.last.entities?.[this.app.state.selection];
    if(entity?.sprite&&entity.visible) {
      const [x,y]=entity.worldPosition,[sw,sh]=entity.sprite.size;
      ctx.lineWidth=2;ctx.strokeStyle='#65f4d0';
      ctx.strokeRect(x-sw/2,y-sh/2,sw,sh);
    }
  }
  step(frames=1){
    const steps=this.pending.splice(0);
    if(frames>0)steps.push({op:'advance',frames});
    if(!steps.length)return;
    const result=this.api.control({steps});
    if(!result.ok)throw Error(result.errors.join(' '));
    for(const op of steps)this.record(op);
    this.ticks+=frames;
    this.receive(result);
  }
  release(){
    if(this.keys.size||this.buttons||this.pending.length) {
      this.keys.clear();this.buttons=0;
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
    if(op==='play'){
      this.playing=true;this.previous=performance.now();this.balance=0;
      if(!$('#game').hidden)$('#game').focus({preventScroll:true});
    }else if(op==='pause'){
      this.playing=false;this.release();
    }else if(op==='step'){
      this.playing=false;
      if(!Number.isInteger(a.frames??1)||a.frames<1||a.frames>216000)throw Error('步数超出范围。');
      this.step(a.frames??1);
    }else if(op==='stop'){
      this.playing=false;
      this.resetTrace();
      this.receive(this.api.control({op:'reset'}));
    }else if(op==='capture'){
      const source=a.view==='game'?this.canvas:this.app.state.view.mode==='game'?this.canvas:this.scene;
      return {png:source.toDataURL('image/png')};
    }else throw Error('不支持的播放器操作。');
    this.app.frame(this.current(),true);
    return {frame:this.last.frame,ticks:this.ticks,playing:this.playing};
  }
  animate(now){
    if(!this.api)return;
    this.frameLoop=requestAnimationFrame(t=>this.animate(t));
    if(!this.playing)return;
    const dt=clamp(now-this.previous,0,150);
    this.previous=now;
    this.balance+=dt*60*this.speed/1000;
    const frames=Math.floor(this.balance);
    this.balance-=frames;
    if(!frames)return;
    try{this.step(frames);}
    catch(e){this.playing=false;this.app.error(e);}
  }
  bind(){
    const target=$('#game');
    target.addEventListener('blur',()=>this.release());
    addEventListener('blur',()=>this.release());
    document.addEventListener('visibilitychange',()=>{if(document.hidden)this.release();});
    for(const type of ['keydown','keyup']) target.addEventListener(type,e=>{
      if(e.isComposing||!this.playing)return;
      const key=keyName(e.code);
      if(!key||e.repeat)return;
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
    cancelAnimationFrame(this.frameLoop);
    this.playing=false;
    if(this.api){
      const stats=this.api.stop();
      this.app.released=stats;
    }
    this.frame?.remove();this.frame=this.api=this.canvas=this.last=null;
  }
}
