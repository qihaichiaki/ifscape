// The browser displays inspection frames. Timing, input, rendering,
// playback and device audio belong to the standalone native process.
import {api,errorLabel} from './ui.js';
import {Player} from './player.js';
import {prefix} from './timeline.js';

async function paint(canvas,source){
  if(!source)return;
  const frame=new Image();
  frame.src=source;
  await frame.decode();
  canvas.getContext('2d',{alpha:false}).drawImage(frame,0,0,canvas.width,canvas.height);
}

export class NativePlayer extends Player {
  native=true;
  pendingRPC=Promise.resolve();
  bind(){
    // Physical events only enter through the actual Windows game window.
    this.target.addEventListener('contextmenu',e=>e.preventDefault());
  }
  release(){}
  flush(){}
  trace(){return this.recording||super.trace();}
  call(kind,args={}){
    const {session,copy,stamp,content}=this.app.state;
    const run=async()=>{
      if(this.app.closed||copy!==this.app.state.copy)throw Error('工作台已切换工程。');
      return api('ui',{v:1,op:'player',session,copy,args:{kind,content,stamp,...args}});
    };
    const task=this.pendingRPC.then(run);
    this.pendingRPC=task.catch(()=>{});
    return task;
  }
  async load(state){
    this.close();
    this.copy=state.copy;
    this.canvas=document.createElement('canvas');
    const {width,height}=state.document.files['game.json'];
    for(const c of [this.canvas,this.game,this.scene,this.overlay]){
      c.width=width;c.height=height;
    }
    this.textureScale(state);
    this.resize();
    await this.setDocument(state,true);
    this.app.log('Windows 原生玩家  ·  '+state.title+'  ·  '+width+' × '+height);
    const run=t=>{
      this.frameLoop=requestAnimationFrame(run);
      this.observer.fly(t);
      if(this.app.review.active&&!this.seeking)this.app.review.animate(t);
    };
    this.frameLoop=requestAnimationFrame(run);
    this.monitor=setInterval(()=>this.poll(),400);
  }
  async setDocument(s,force=false){
    if(!force&&this.content===s.content&&!this.failure)return;
    if(this.recording?.recordedTicks)this.lastClip=this.recording;
    this.source=s.stamp;this.content=null;this.failure='';
    this.stopped=this.panel=false;
    try{
      const reply=await this.call('mount');
      if(s.content!==this.app.state.content)return;
      this.api={};
      this.attached=reply.attached;
      this.content=s.content;this.opening=reply.session.ticks?null:reply;
      await this.accept(reply);
      this.app.previewIssue('');
    }catch(error){
      this.failure=errorLabel(error);this.playing=false;
      this.app.previewIssue(this.failure);
      if(!this.last&&!s.dirty)throw error;
    }
  }
  async accept(reply){
    if(this.last?.scene!==reply.final.scene)this.observer.reset();
    this.last=reply.final;
    this.pid=reply.pid;
    this.ticks=reply.session.ticks;
    this.playing=false;
    this.stopped=false;
    this.panel=reply.session.opened;
    this.recording={...reply.recording,content:this.content,recordedTicks:this.ticks,
      history:reply.sessionTicks.map((ticks,i)=>({ticks,generation:i+1,scene:reply.sessionScenes[i]}))};
    this.traceDirty=true;
    this.events=this.recording.steps;
    this.timeline=this.recording.history;
    this.seed=this.recording.seed;this.initialScene=this.recording.scene;this.arrival=this.recording.arrival;
    await paint(this.canvas,reply.image);
    this.copySurface();
    await this.observer.render();
    this.app.frame(this.current(),true);
  }
  async poll(){
    if(!this.api||this.polling||this.app.closed||this.stopped||this.failure||this.seeking||
       this.app.trial||(!this.playing&&!this.panel))return;
    this.polling=true;
    try{
      const {status}=await this.call('status');
      if(this.app.closed||this.stopped)return;
      if(!status.running){
        this.playing=this.panel=false;this.stopped=true;
        this.app.frame(this.current(),true);this.app.toast('原生窗口已关闭。按 F5 重新启动。');return;
      }
      if(status.lastSaved&&status.lastSaved!==this.lastSaved){
        this.lastSaved=status.lastSaved;
        this.app.log('已在原生窗口保存反馈 · '+this.lastSaved);
      }
      if(status.opened&&!this.panel){
        await this.operate('pause',{panel:true});
        if(!this.app.review.active)await this.app.review.freeze(true,true);
      }else if(this.panel&&!status.opened){
        this.panel=false;
        if(this.app.review.active)this.app.review.reset();
        this.playing=!status.paused;
        if(!this.playing)await this.operate('pause');
      }else if(this.playing&&status.paused)await this.operate('pause');
      else if(this.playing)this.app.showTime({...this.last,...status,playing:true});
    }catch(e){if(!this.app.closed){this.playing=this.panel=false;this.app.error(e);}}
    finally{this.polling=false;}
  }
  observe(query){return this.call('observe',{query});}
  async draw(query,canvas){
    const result=await this.observe(query);
    await paint(canvas,result.image);
    return result;
  }
  sceneFrame(query){
    // A slow readback must not queue a full render for every pointer event.
    this.latestView=query;
    if(!this.drawing)this.drawing=(async()=>{
      while(this.latestView&&!this.stopped){
        const next=this.latestView;
        this.latestView=null;
        await this.draw(next,this.scene);
        this.observer.guides.draw();this.observer.labels();
      }
    })().catch(e=>{if(!this.app.closed&&!this.stopped)this.app.error(e);}).finally(()=>{this.drawing=null;});
    return this.drawing;
  }
  async jump(clip,tick){
    const seek=++this.seekSerial;
    this.seeking=true;
    try{
      await this.pendingRPC;
      if(seek!==this.seekSerial)return;
      const reply=await this.call('seek',{recording:prefix(clip,tick)});
      if(seek===this.seekSerial)await this.accept(reply);
    }finally{if(seek===this.seekSerial)this.seeking=false;}
  }
  async replay(clip){
    if(!clip)throw Error('还没有可重播的输入。');
    return this.jump(clip,clip.recordedTicks);
  }
  async operate(op,a={}){
    if(op==='capture'||op==='pick'){
      if(a.view==='collision'){
        if(op==='pick'&&(!a.point||a.rect))throw Error('碰撞层拾取需要单个像素点。');
        return this.observer.collisionView(op==='pick'?a.point:undefined);
      }
      if(op==='pick')return this.observer.pick(a.point,a.rect,a.view);
      if(this.stopped)return {png:(a.view==='game'?this.game:this.scene).toDataURL('image/png')};
      const {image,session}=await this.observe(this.observer.request(a.view==='game'));
      return {png:image,source:session};
    }
    if(op==='play'){
      const {session}=await this.call('play',{releaseInput:a.releaseInput});
      this.panel=this.stopped=false;this.playing=!session.paused;
      this.app.frame(this.current(),true);
      if(this.playing)this.app.toast('正在独立 Windows 窗口试玩。按 F8 标记，回到工作台按 F6 暂停。');
    }else if(op==='stop'){
      if(!this.opening&&!this.stopped){
        this.opening=await this.call('seek',{recording:{steps:[],scene:this.app.state.editorScene,arrival:this.app.state.editorArrival}});
      }
      const {released}=await this.call('stop');
      this.app.released=released;
      this.playing=false;this.stopped=true;
      if(this.opening){
        this.last=this.opening.final;this.ticks=0;this.recording=null;
        this.resetTrace();
        await paint(this.canvas,this.opening.image);
        this.copySurface();
        this.scene.getContext('2d').drawImage(this.canvas,0,0);
        this.observer.guides.draw();
      }
      this.app.frame(this.current(),true);
    }else if(op==='pause')await this.accept(await this.call('hold',{closePanel:!a.panel}));
    else if(op==='drive'||op==='step')await this.accept(await this.call(op,a));
    else if(op==='replay')await this.replay(this.lastClip);
    else throw Error('此操作暂未接入原生播放器。');
    return {frame:this.last.frame,ticks:this.ticks,playing:this.playing,pid:this.pid};
  }
  close(){
    clearInterval(this.monitor);
    this.seekSerial=0;
    this.opening=this.recording=this.latestView=null;
    this.stopped=true;this.api=null;
    super.close();
  }
}
