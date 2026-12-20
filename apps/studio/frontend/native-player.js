// The browser displays inspection frames. Timing, input, rendering,
// playback and device audio belong to the standalone native process.
import {api,errorLabel} from './ui.js';
import {Player} from './player.js';
import {prefix} from './timeline.js';

export async function paint(canvas,source,crop,current){
  if(!source)return;
  const ctx=canvas.getContext('2d',{alpha:false});
  if(source instanceof ImageData){
    if(!crop&&canvas.width===source.width&&canvas.height===source.height){
      ctx.putImageData(source,0,0);
      return;
    }
    const bitmap=await createImageBitmap(source);
    try{if(!current||current())ctx.drawImage(bitmap,...(crop||[0,0,canvas.width,canvas.height]));}
    finally{bitmap.close();}
    return;
  }
  const frame=new Image();
  frame.src=source;
  await frame.decode();
  if(current&&!current())return;
  ctx.drawImage(frame,...(crop||[0,0,canvas.width,canvas.height]));
}

export class NativePlayer extends Player {
  native=true;
  pendingRPC=Promise.resolve();
  bind(){
    // Physical events only enter through the actual game window.
    this.target.addEventListener('contextmenu',e=>e.preventDefault());
  }
  release(){}
  flush(){}
  trace(){return this.recording||super.trace();}
  call(kind,args={}){
    const {session,copy,stamp,content}=this.app.state;
    const run=async()=>{
      if(this.app.closed||copy!==this.app.state.copy)throw Error('工作台已切换工程。');
      const previous=this.last?.entities,entityBase=this.runtimeRef;
      const request={v:1,op:'player',session,copy};
      const options={kind,content,stamp,reference:true,...args};
      if(kind==='mount')options.entityBase=previous&&entityBase||'';
      const reply=await api('ui',{...request,args:options});
      if(reply.entityPatch){
        const {base,count}=reply.entityPatch,delta=reply.final.entities;
        if(previous&&base===entityBase&&Object.keys(previous).length===count&&
           Object.keys(delta).every(key=>Object.hasOwn(previous,key))){
          reply.final.entities={...previous,...delta};
        }else{
          // Reread the same inspected sample, never resubmit the mutation.
          const snapshot={kind:'snapshot',content,stamp,id:reply.runtimeRef};
          reply.final=(await api('ui',{...request,args:snapshot})).final;
        }
        delete reply.entityPatch;
      }
      if(reply.host&&copy===this.app.state.copy&&stamp===this.app.state.stamp)this.app.state.host=reply.host;
      return reply;
    };
    const task=this.pendingRPC.then(run);
    this.pendingRPC=task.catch(()=>{});
    return task;
  }
  frameOptions(){
    return this.host.session?.ownerPreview?.includes('rgba8')?{previewFrame:'rgba8'}:{};
  }
  async load(state,path,prepared){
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
    if(prepared)this.lastClip=prepared.lastClip;
    this.app.log(this.host.label+' 原生玩家  ·  '+state.title+'  ·  '+width+' × '+height);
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
      const reply=await this.call('mount',this.frameOptions());
      if(s.content!==this.app.state.content)return;
        if(reply.authorFrames){
          const {frames,world}=reply.authorFrames,doc=this.app.state.document;
          for(const [key,columns] of Object.entries(frames))doc.values.entities[key].parentNodeFrame=columns;
          Object.assign(doc.world,world);
          this.app.panels.inspector();
        }
      this.api={control:query=>this.observe(query)};
      this.attached=reply.attached;
      this.content=s.content;this.opening=reply.session.ticks?null:reply;
      await this.accept(reply);
      this.app.previewIssue('');
    }catch(error){
      this.failure=errorLabel(error);this.playing=false;
      this.app.log(this.failure,true);
      this.app.previewIssue(this.failure);
      // A saved arrival or alternate scene can fail even with clean files.
      // Leave the workspace live so its author can repair it after a refresh.
      if(!this.last&&!s.dirty&&!s.editorArrival&&s.editorScene===s.entryScene)throw error;
    }
  }
  async accept(reply){
    this.dismissPlay?.();
    if(this.last?.scene!==reply.final.scene)this.observer.reset();
    this.last=reply.final;
    this.runtimeRef=reply.runtimeRef;
    this.startGeneration=1;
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
  async observe(query,preview=false){
    try{return await this.call('observe',{query,...(preview?this.frameOptions():{})});}
    catch(error){
      // A bad model in a dormant source must not freeze camera navigation.
      // Report a partial view, so placement will not silently use y=0.
      if(error.info?.code==='player_error'&&query.cells==='camera'){
        const {cells,...safe}=query;
        const result=await this.observe(safe,preview);
        result.cells={extra:{},skipped:0,issues:[{message:error.message}]};
        return result;
      }
      // Let the domain-specific sampler classify malformed requests.
      if(error.info?.code==='player_error'&&(query.onlyMotion||query.onlySequence||query.sequence||query.inputTrack))
        return {ok:false,errors:[error.message]};
      throw error;
    }
  }
  async draw(query,canvas,crop,{preview=false}={}){
    const result=await this.observe(query,preview);
    if(!result.ok)throw Error(result.errors.join(' '));
    await paint(canvas,result.image,crop);
    return result;
  }
  sceneFrame(query){
    // A slow readback must not queue a full render for every pointer event.
    // Keep the projected guides on the frame actually shown, even when
    // the cursor advances several gestures before the readback returns.
    const scene=this.observer,gesture=scene.gesture();
    this.latestView={query,guides:scene.guides.snapshot(),gesture};
    if(gesture)scene.guides.trackTarget();
    if(!this.drawing)this.scene.setAttribute('aria-busy','true');
    if(!this.drawing)this.drawing=(async()=>{
      while(this.latestView&&!this.stopped){
        // Picks and playback can be queued ahead of this draw. Take the
        // newest camera only once the transport is available.
        await this.pendingRPC;
        const next=this.latestView;
        this.latestView=null;
        const {content,stamp}=this.app.state;
        // An older sample of this gesture can still show useful progress.
        // An interrupted gesture must never replace the settled frame.
        const current=()=>!this.stopped&&content===this.app.state.content&&stamp===this.app.state.stamp&&
          (!next.gesture||next.gesture===scene.gesture());
        if(!next||content!==this.content||this.failure||!current())continue;
        let result;
        try{result=await this.observe(next.query,true);}
        catch(error){
          if(!current())continue;
          throw error;
        }
        if(!current())continue;
        await paint(this.scene,result.image,null,current);
        if(!current())continue;
        scene.cells(result.cells);scene.guides.draw(next.guides);scene.labels();
        if(next.guides.preview===scene.preview)scene.guides.clearTarget();
      }
    })().catch(e=>{if(!this.app.closed&&!this.stopped)this.app.error(e);}).finally(()=>{
      this.drawing=null;this.scene.setAttribute('aria-busy','false');
    });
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
      const {image,session,cells}=a.view==='game'
        ? await this.call('observe',{gameOnly:true})
        : await this.observe(this.observer.request());
      return {png:image,source:session,cells};
    }
    if(op==='play'){
      const {session}=await this.call('play',{releaseInput:a.releaseInput});
      this.panel=this.stopped=false;this.playing=!session.paused;
      this.app.frame(this.current(),true);
      if(this.playing)this.dismissPlay=this.app.toast('正在独立 '+this.host.label+' 窗口试玩。按 F8 标记，回到工作台按 F6 暂停。');
    }else if(op==='stop'){
      this.dismissPlay?.();
      if(!this.opening&&!this.stopped){
        this.opening=await this.call('seek',{recording:{steps:[],scene:this.app.state.editorScene,arrival:this.app.state.editorArrival}});
      }
      const {released}=await this.call('stop');
      this.app.released=released;
      this.playing=false;this.stopped=true;
      if(this.opening){
        if(this.last!==this.opening.final)this.runtimeRef=null;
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
    this.dismissPlay?.();
    clearInterval(this.monitor);
    this.seekSerial=0;
    this.opening=this.recording=this.latestView=null;
    this.runtimeRef=null;
    this.stopped=true;this.api=null;
    super.close();
  }
}
