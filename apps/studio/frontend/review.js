import {$,$$,btn,esc,icon,clock,num,clamp} from './ui.js';
import {indexed,instants,Strip,transport as act} from './timeline.js';
import {sample} from './timing.js';
import {Comparison} from './comparison.js';
import {clean,failure,rebuild} from './measure.js';
import {Annotations,target,same} from './annotations.js';

const names={point:'点选',arrow:'箭头',rect:'框选'};
const selection={explicit:'明确点选',arrow:'箭头落点',coverage:'覆盖最多',region:'区域相交最多',manual:'手工指定',screen:'仅屏幕坐标'};
const artifact={open:'待修改',proposed:'待复验',accepted:'已接受',changes:'继续调整'};
const isTick=(t,n)=>Number.isInteger(t)&&t>=0&&t<=n;
import {inputName} from './controller-data.js';

export class Review{
  constructor(app){
    this.app=app;this.p=app.player;
    this.root=app.docks.panels.get('feedback');
    this.strip=new Strip(this,app.docks.panels.get('timeline'));
    this.annotations=new Annotations(this);
    this.compare=new Comparison(this);
    this.reset();
    this.root.addEventListener('input',e=>{
      if(e.target.id==='note'){this.note=e.target.value;this.dirty=true;this.receipt=null;}
    });
    this.root.addEventListener('change',e=>{
      const el=e.target;
      try{
        if(el.dataset.range){
          const k=el.dataset.range;
          this.range({[k]:el.valueAsNumber});
        }
        if(el.dataset.candidate)this.choose(+el.dataset.candidate,el.value||null);
        if(el.id==='feedbackFile'&&el.files[0])this.importFile(el.files[0]).catch(e=>this.app.error(e));
      }catch(e){this.panel();this.app.error(e);}
    });
    this.root.addEventListener('keydown',e=>{if(e.target.dataset.range&&!e.isComposing&&e.key==='Enter')e.target.blur();});
  }
  reset(){
    this.compare.close(false);this.app.mix.silence();
    this.active=false;this.playing=false;this.previewEnd=null;this.dirty=true;
    for(const node of $$('.view'))node.classList.remove('annotating');
    this.note='';this.views=[];this.inputs=[];this.iv={start:0,end:0,focus:0,markers:[],events:[]};
    this.loop=false;this.speed=1;this.ms=null;this.marking='';
    this.clip=this.original=this.meta=this.packet=this.receipt=this.problem=null;
    this.annotations.drag=null;
    this.panel();this.annotations.render();this.strip.zoom=false;
  }
  handles(op){
    return op.startsWith('compare.')||['freeze','interval','seek','mark','choose','event','unmark','feedback.save','feedback.open','resume'].includes(op)||
           this.active&&['play','pause','step','stop','drive','replay'].includes(op);
  }
  async operate(op,args){
    if(op.startsWith('compare.'))return this.compare.operate(op,args);
    if(this.compare.takeover)return this.compare.control(op,args);
    if(this.meta&&['event','choose','mark','unmark','feedback.save'].includes(op))
      throw failure('read_only','原件只读。接管试玩后可标注新意见。');
    if(op==='freeze')await this.freeze();
    else if(op==='feedback.open')await this.open(args.ref);
    else {
      if(!this.active)throw failure('no_interval','请先按 F8 暂停回看。');
      if(op==='interval')this.range(args);
      else if(op==='seek')await this.seek(args.tick);
      else if(op==='mark')await this.mark(args);
      else if(op==='event')this.event(args);
      else if(op==='choose')this.choose(args.index,args.id);
      else if(op==='unmark')this.remove(args.index);
      else if(op==='feedback.save')return await this.save(args.note??this.note);
      else if(op==='play'){this.options(args);this.play();}
      else if(op==='pause')this.pause();
      else if(op==='step'){this.pause();await this.seek(this.p.ticks+(args.frames??1));}
      else if(op==='stop'){this.pause();await this.seek(this.iv.start);}
      else if(op==='resume')await this.resume();
      else throw failure('review_active','先接管或结束回看，再输入新的操作。');
    }
    return this.summary();
  }
  keys(e){
    if(!this.active||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey)return false;
    if(this.compare.takeover){
      if(e.code==='Escape'){e.preventDefault();this.compare.back();return true;}
      return false;
    }
    const id=({KeyI:'in',KeyO:'out',KeyK:'focus',KeyM:'event',Space:'toggle',ArrowLeft:'back',
      ArrowRight:'next',Escape:'cancelMark'})[e.code];
    if(!id)return false;
    e.preventDefault();this.action(id).catch(e=>this.app.error(e));return true;
  }
  limit(){return this.active?this.clip.recordedTicks:this.p.ticks;}
  summary(){
    if(!this.active)return null;
    return {...this.iv,limit:this.limit(),tick:this.p.ticks,playing:this.playing,speed:this.speed,loop:this.loop,
      inputCount:this.inputs.length,views:this.views.map(({screenshot,...rest})=>rest),
      seekMs:this.ms,id:this.meta?.id||this.receipt?.id,status:this.meta?.status||this.receipt?.status,
      verified:this.verified||false,problem:this.problem,compare:this.compare.summary()};
  }
  sync(payload){
    payload.interval=this.summary();
    if(this.dirty){
      this.dirty=false;
      payload.draft=this.active?{stamp:this.app.state.stamp,content:this.app.state.content,
        note:this.note,iv:this.iv,views:this.views,clip:this.clip,original:this.original,meta:this.meta,
        receipt:this.receipt,ref:this.meta?this.ref:null,compare:this.compare.restoreData()}:null;
    }
  }
  async restore(draft,summary){
    if(draft.meta){
      await this.open(draft.ref||draft.meta.id,false);
      if(!this.active)return;
    }else this.begin(draft.clip,draft.original);
    this.iv=draft.iv;this.note=draft.note;this.views=draft.views;this.receipt=draft.receipt;
    this.speed=summary?.speed||1;this.loop=!!summary?.loop;
    await this.seek(summary?.compare?.returnTick??summary?.tick??this.iv.focus,true);this.panel();
    if(draft.compare&&draft.compare.revision===this.packet?.revision?.id){
      try{
        const cursor=summary?.compare?.returnTick??summary?.tick??this.iv.focus;
        await this.compare.attach(draft.compare);
        this.compare.align(draft.compare.alignment||{});
        this.compare.sound(draft.compare.sound||'original');
        this.compare.zoom=draft.compare.zoom||1;
        this.compare.clean=draft.compare.clean!==false;
        this.seek(cursor,true);this.compare.decorate();
      }
      catch(e){this.app.error(e);}
    }
    this.app.log('已恢复区间和标注。');
  }
  begin(clip,original){
    this.reset();
    this.clip=structuredClone(clip);this.original=original;
    this.inputs=indexed(this.clip.steps);
    this.active=true;this.verified=false;
    this.iv={start:Math.max(0,this.limit()-300),end:this.limit(),focus:this.limit(),events:[],markers:[]};
  }
  async freeze(dock=true,held=false){
    this.p.observer.exitFlight();
    if(!this.p.last)throw Error('等待玩家载入。');
    if(!this.active){
      if(!held)await this.p.operate('pause');
      const clip=this.p.trace();
      this.begin(clip,{snapshot:clean(this.p.last),generation:this.p.last.generation});
      this.panel();
    }else this.pause();
    if(dock)this.app.docks.show('timeline','feedback');
    this.changed(false);
  }
  pause(){
    if(this.compare.takeover){this.compare.control('pause',{});return;}
    this.app.mix.silence();
    this.playing=false;this.p.playing=false;this.previewEnd=null;
    this.p.flush();
    if(this.compare.active)this.compare.b.flush();
    this.app.frame(this.p.current(),true);
  }
  play(previewEnd=null){
    if(this.problem)throw failure('state_drift','该现场只能查看证据。');
    this.setTool('');
    if(previewEnd===null){
      if(this.p.ticks<this.iv.start||this.p.ticks>=this.iv.end)this.seek(this.iv.start);
      if(this.iv.start===this.iv.end)return;
    }
    this.previewEnd=previewEnd;
    this.tail=0;
    this.playing=true;this.previous=performance.now();this.balance=0;
    this.compare.listen();
    this.app.frame(this.p.current(),true);
  }
  options(a){
    if(a.speed!==undefined){
      if(![.125,.25,.5,1].includes(a.speed))throw Error('播放速度可选 0.125、0.25、0.5 或 1。');
      this.speed=a.speed;
    }
    if(a.loop!==undefined)this.loop=!!a.loop;
  }
  range(a){
    const start=a.start??this.iv.start,end=a.end??this.iv.end;
    const focus=a.focus??clamp(this.iv.focus,start,end);
    if(!isTick(start,this.limit())||!isTick(end,this.limit())||!isTick(focus,this.limit())||
        start>focus||focus>end)throw failure('interval_bounds','请检查起点、重点和终点是否在录制范围内并依次排列。');
    if([...this.iv.markers,...this.iv.events].some(m=>m.tick<start||m.tick>end))
      throw failure('outside_marker','区间外仍有标注或事件。先移除它们再缩短区间。');
    this.options(a);
    Object.assign(this.iv,{start,end,focus});
    // A change event often comes from clicking the next field. Keep that
    // target in the document until the click has been delivered.
    for(const el of $$('[data-range]',this.root))el.value=this.iv[el.dataset.range];
    this.changed(false);
  }
  changed(panel=true,modified=true){
    this.dirty=true;
    if(modified)this.receipt=null;
    if(panel)this.panel();
    this.update(this.p.current(),true);
  }
  seek(tick,force=false,auto=false,draw=true){
    if(!isTick(tick,this.limit()))throw failure('interval_bounds','累计步超出录制范围。');
    if(this.compare.takeover)throw Error('返回意见后可以拖动游标。');
    if(!auto)this.app.preview.reset();
    const p=this.p,t=performance.now(),from=p.displayed;
    if(p.native)return p.jump(this.clip,tick).then(()=>{
      if(!this.active||p.ticks!==tick)return;
      if(!auto)this.ms=performance.now()-t;
      this.app.frame(p.current(),true);this.annotations.render();
      sample(auto?'single.step':'seek',t,{from,tick,mode:'native',force});
    });
    p.jump(this.clip,tick,force,draw);
    this.compare.seek(tick,force,draw);
    if(this.playing)this.compare.listen();
    if(!draw)return;
    if(!auto)this.ms=performance.now()-t;
    this.app.frame(p.current(),true);
    this.annotations.render();
    const mode=this.compare.active?'double':'single';
    sample(auto?mode+(tick<from?'.loop':'.step'):'seek',t,{from,tick,mode,force});
  }
  animate(now){
    if(this.compare.takeover){this.compare.run(now);return;}
    if(!this.playing)return;
    this.balance+=clamp(now-this.previous,0,120)*.06*this.speed;
    this.previous=now;
    const count=Math.floor(this.balance);if(!count)return;
    this.balance-=count;
    try{
      const end=this.previewEnd===null?this.iv.end:Math.min(this.previewEnd,this.limit());
      if(this.p.ticks>=end){
        // A sound on the very last step still needs time to play. Hold the
        // picture without fabricating additional inputs or changing the range.
        if(this.previewEnd!==null){
          if(!this.tail){
            this.p.flush();
            if(this.compare.active)this.compare.b.flush();
          }
          this.tail+=count;
          if(end+this.tail>=this.previewEnd)this.pause();
          return;
        }
        if(!this.loop){this.pause();return;}
        this.seek(this.iv.start,false,true,this.app.preview.due(count));this.previous=performance.now();
      }else this.seek(Math.min(end,this.p.ticks+count),false,true,this.app.preview.due(count));
    }catch(e){this.pause();this.app.error(e);}
  }
  setTool(tool){
    if(tool)this.p.observer.exitFlight();
    this.marking=tool;this.annotations.render();
    for(const item of $$('[data-mark]',this.root))item.classList.toggle('on',tool===item.dataset.mark);
    for(const node of $$('.view'))node.classList.toggle('annotating',!!tool);
  }
  async mark(args){
    if(this.iv.markers.length>=56)throw Error('此区间已达到 56 个标注的上限。');
    this.pause();
    if(args.tick!==undefined)await this.seek(args.tick);
    const iv=this.iv,m=await this.annotations.make(args);
    if(!this.active||iv!==this.iv||m.tick!==this.p.ticks)throw Error('标注时刻已变化，请重新取样。');
    iv.start=Math.min(iv.start,m.tick);iv.end=Math.max(iv.end,m.tick);iv.markers.push(m);
    this.setTool('');this.changed();
  }
  choose(index,id){
    const m=this.iv.markers[index];
    if(m?.kind!=='rect'||id!==null&&![...(m.regions||[]),...m.candidates].some(x=>x.id===id))
      throw Error('所选位置没有这个候选对象。');
    m.choice=id;this.changed();
  }
  remove(index){
    if(!isTick(index,this.iv.markers.length-1))throw Error('标注不存在。');
    this.iv.markers.splice(index,1);
    const used=[...new Set(this.iv.markers.map(m=>m.view))].sort((a,b)=>a-b);
    this.views=used.map(k=>this.views[k]);
    for(const m of this.iv.markers)m.view=used.indexOf(m.view);
    this.changed();
  }
  event({label,tick=this.p.ticks,index}){
    if(!isTick(tick,this.limit())||!label?.trim()||label.length>120||this.iv.events.length>=32)throw Error('请填写有效的事件时间和名称，最多 32 个事件。');
    if(index!==undefined&&!this.inputs.some(e=>e.index===index&&e.tick===tick))throw Error('输入序号与事件时刻不符。');
    const iv=this.iv;
    iv.start=Math.min(iv.start,tick);iv.end=Math.max(iv.end,tick);
    iv.events.push({label,tick,...(index===undefined?{}:{index})});
    iv.events.sort((a,b)=>a.tick-b.tick);
    this.changed();
  }
  async jump(index){
    this.pause();this.setTool('');
    const m=this.iv.markers[index],view=this.views[m.view];
    if(this.compare.active&&view.origin==='scene')this.compare.close();
    await this.seek(m.tick);
    if(this.p.last.scene!==view.scene||!await this.app.scenes.ready(view.scene))
      throw failure('anchor_mismatch','标注与当前场景不匹配。');
    const mode=this.app.state.view.mode==='split'?'split':view.origin;
    if(view.origin==='scene'){
      await this.app.op('view',{mode,camera:view['camera'+this.app.state.dimension],hidden:view.hidden,hiddenLayers:[],solo:[]});
    }else if(this.app.state.view.mode!==mode)await this.app.op('view',{mode});
    if(this.compare.active){this.compare.clean=false;this.compare.decorate();}
    const id=target(m).id;
    if(id)await this.app.op('select',{id});
    this.annotations.render();
  }
  async resume(){
    if(this.compare.active)return this.compare.take('original');
    this.pause();
    const p=this.p;
    this.reset();
    if(p.native){
      if(this.app.state.view.mode==='scene')await this.app.op('view',{mode:'game'});
      return p.operate('play',{releaseInput:true});
    }
    // Cut the recording at this instant and explicitly release historical
    // holds before handing the controls back to a person.
    p.pending.push({op:'clear'});p.step(0);
    if(this.app.state.view.mode==='scene')this.app.op('view',{mode:'game'}).then(()=>p.operate('play'));
    else p.operate('play');
  }
  async save(note){
    if(this.meta)throw Error('原件只读。接管试玩后可以提交另一条意见。');
    if(typeof note!=='string'||(!note.trim()&&!this.iv.markers.length))throw Error('请写下意见或添加标注。');
    // F8 reveals two dock tabs. Their already queued layout writes can advance
    // the revision before an immediate save reaches the server.
    const clip=this.clip,stamp=this.app.state.stamp;
    await this.app.queue;
    const state=this.app.state;
    if(!clip||this.clip!==clip||this.meta||state.dirty||stamp!==state.stamp||state.content!==clip.content)
      throw failure('unsaved','请先保存工程并重播需要的片段。');
    this.pause();this.setTool('');
    const cursor=this.p.ticks;
    this.note=note;this.dirty=true;
    this.app.busy('核对录制和关键帧…');
    try{
      const {report,checkpoints}=await rebuild(this.p,this.clip,instants(this.iv));
      const snapshot=clean(report.final);
      if(!same(snapshot,this.original.snapshot)||report.sessionTicks.length!==this.original.generation)
        throw failure('state_drift','重播未回到录制现场。原输入和标注仍保留，请检查是否换过内容。');
      if(this.p.native)await this.seek(this.limit(),true);
      const screenshot=this.p.canvas.toDataURL('image/png');
      await this.seek(this.iv.focus,true);
      const views=this.views.slice();
      if(!views.some(v=>v.origin==='game'&&v.tick===this.iv.focus))views.push(this.annotations.capture('game'));
      const payload={stamp:state.stamp,content:state.content,note,screenshot,recording:this.clip,
        sessionTicks:report.sessionTicks,snapshot:{...snapshot,generation:report.sessionTicks.length},
        interval:{...this.iv,checkpoints,views}};
      const saved=await this.app.op('feedback.publish',payload,state.revision);
      if(!saved)throw Error(this.app.lastError||'保存失败，标注和正文仍保留。');
      this.receipt=saved.receipt;this.verified=true;this.dirty=true;
      this.app.log('已保存原件 · '+this.receipt.id);
      this.app.toast('反馈原件已保存。点击编号可复制。');
      this.panel();
      return this.receipt;
    }finally{
      this.app.busy();
      await this.seek(cursor,true);
    }
  }
  async open(ref,dock=true){
    const data=await this.app.op('feedback.get',{ref});
    if(!data)throw Error(this.app.lastError||'无法读取反馈。');
    const packet=data.record,iv=packet.interval;
    if(data.blocked){this.evidence(packet,data.blocked);throw failure(data.blocked.code,data.blocked.message);}
    this.compare.close();
    await this.p.operate('pause');
    const old=this.p.trace();
    const clip={...packet.recording,content:this.app.state.content};
    let result;
    try{result=await rebuild(this.p,clip,iv?instants(iv):[]);}
    catch(err){
      await this.p.replay(old,true);
      this.evidence(packet,{code:err.info?.code||'replay_failed',message:err.message});
      throw err;
    }
    const {report,checkpoints,ms}=result;
    const changed=checkpoints.find((v,i)=>!same(v,iv.checkpoints[i]));
    if(!same(clean(report.final),packet.snapshot)||!same(report.sessionTicks,packet.history.map(s=>s.ticks))||changed){
      await this.p.replay(old,true);
      const err={code:'state_drift',message:changed?'累计第 '+changed.tick+' 步的状态不一致。':'重播与原始现场不一致。'};
      this.evidence(packet,err);throw failure(err.code,err.message);
    }
    clip.history=report.sessionTicks.map((ticks,i)=>({ticks,generation:i+1,scene:report.sessionScenes?.[i]}));
    this.begin(clip,{snapshot:packet.snapshot,generation:packet.anchor.generation});
    this.meta=data.meta;this.packet=packet;this.note=packet.note;this.ref=ref;
    this.app.mix.warm(this.p,report.audioEvents);
    this.verified=true;this.ms=ms;
    if(iv){
      const {start,end,focus,markers,events}=iv;
      this.iv=structuredClone({start,end,focus,markers,events});
      this.views=iv.views;
    }else{
      const a=packet.anchor,tick=a.ticks;
      this.iv.start=this.iv.end=this.iv.focus=tick;
      this.views=[{origin:'game',tick,scene:a.scene,generation:a.generation,frame:a.frame,seed:a.seed,
        camera2d:a.camera2d,camera3d:a.camera3d,hidden:[],screenshot:packet.screenshot,
        mapping:{viewport:a.viewport,fit:a.fit,design:a.design,unit:'framebuffer-pixel'}}];
      this.iv.markers=packet.marks.map(m=>({...m,tick,view:0,hit:null,candidates:[],choice:null,uncertain:'legacy'}));
      const s=packet.selection;
      if(s){
        const [x,y,w,h]=s.bounds,point=[x+w/2,y+h/2];
        this.iv.markers.unshift({kind:'point',from:point,to:point,tick,view:0,candidates:[],choice:null,
          hit:{id:s.id,bounds:s.bounds,surface:s.surface||null,
            ...(s.kind==='region'?{region:{layer:s.layer,order:s.order}}:{})},uncertain:'legacy'});
      }
    }
    await this.seek(this.iv.focus,true);this.panel();
    if(dock){
      await this.app.scenes.ready();
      this.app.docks.show('timeline','feedback');
      await this.app.op('view',{mode:'game'});
    }
    if(iv&&!dock)this.annotations.render();
    if(iv&&dock){
      const matches=iv.markers.filter(m=>{
        const view=iv.views[m.view];
        return view.scene===this.p.last.scene&&view.generation===this.p.last.generation;
      });
      const chosen=matches.find(m=>m.choice)?.choice||matches.find(m=>m.kind==='point'&&m.hit)?.hit.id;
      if(chosen&&this.p.last.entities[chosen])await this.app.op('select',{id:chosen});
    }
    this.app.log('原件复现通过 · '+packet.id+' · '+checkpoints.length+' 个区间检查点');
    this.changed();
  }
  async importFile(file){
    if(file.size>48*1024*1024)throw Error('文件超过 48 MiB。');
    const result=await this.app.op('feedback.import',{text:await file.text()});
    if(result){this.app.toast('已导入并核对文件。');await this.open(result.receipt.id);}
  }
  evidence(packet,problem){
    const msg=({missing_history:'缺少旧版本或场景历史',version_mismatch:'当前工程版本与原件不同',
      incomplete_recording:'输入记录不完整',state_drift:'重播状态有差异',interval_bounds:'区间越界',
      original:'保留的原始画面',anchor_mismatch:'检查点不一致',unsaved:'当前工程有未保存修改'})[problem.code]||'暂时无法精确复现';
    this.app.modal('查看原始证据',`${problem.code==='original'?'':`<p class="error">${msg} · ${esc(problem.code)}</p>
      <p>可查看原文和原图。精确回放需要内容匹配的工程、引擎和完整输入。</p>`}
      <blockquote>${esc(packet.note)}</blockquote><img class="evidence" src="${esc(packet.screenshot)}">
      <p class="muted wrap">${esc(packet.id)} · ${packet.anchor.ticks} 步</p>
      ${(packet.interval?.views||[]).map(v=>`<p>${v.tick} 步 · ${v.origin==='game'?'游戏':'观察镜头'}</p><img class="evidence" src="${esc(v.screenshot)}">`).join('')}`);
  }
  async library(){
    const listing=await this.app.op('feedback.list');
    if(!listing)return;
    this.app.modal('本地反馈 · '+listing.items.length,`<div class="feedback-list">${listing.items.map(row=>`<button data-ref="${esc(row.id)}"><div><span class="tag">${artifact[row.status]}</span>　${row.interval?row.interval.start+' – '+row.interval.end:row.ticks} 步　<small class="muted">${esc(row.updatedUtc)}</small></div>
      <strong class="clip">${esc(row.note||'画面标注')}</strong><code>${esc(row.id)}</code></button>`).join('')||'<div class="empty">本机还没有这个游戏的反馈</div>'}</div>
      ${listing.invalid.length?'<p class="error">另有 '+listing.invalid.length+' 份记录无法解析，请用 CLI 核对。</p>':''}`,
      act('import','folder','导入完整反馈包','导入文件')+btn('dismiss','','关闭','关闭'));
    $('.feedback-list').onclick=async e=>{
      const el=e.target.closest('[data-ref]');if(!el)return;
      $('#modal').close();
      try{await this.open(el.dataset.ref);}catch(error){this.app.error(error);}
    };
  }
  inputsDialog(){
    const entries=this.inputs.filter(e=>e.op!=='mouse'||e.button||e.wheel);
    const around=entries.filter(e=>e.tick>=this.iv.start&&e.tick<=this.iv.end);
    const rows=(entries.length>800?around:entries).slice(0,800);
    this.app.modal('输入事件 · 原始顺序',`<div class="bar"><p class="hint">同一累计步按录制顺序排列，移动保留在记录里。</p><button class="primary push" data-action="controller">提取输入轨道</button></div><div class="input-log">${rows.map(e=>`<div><button data-time="${e.tick}"><code>${e.tick}</code>　${esc(inputName(e))}</button><small class="muted push">#${e.index}</small> <button title="设为区间事件" data-add="${e.index}">标记</button></div>`).join('')||'<p>当前区间没有输入事件。</p>'}</div>`);
    $('.input-log').onclick=e=>{
      const b=e.target.closest('button');if(!b)return;
      $('#modal').close();
      if(b.dataset.time){this.pause();this.seek(+b.dataset.time);}
      else{
        const row=this.inputs.find(x=>x.index===+b.dataset.add);
        this.event({label:inputName(row),tick:row.tick,index:row.index});
      }
    };
  }
  eventDialog(){
    this.pause();
    this.app.modal('标记事件 · 第 '+this.p.ticks+' 步','<div class="file-input"><input id="eventName" maxlength="120" placeholder="例如　睁眼、步伐变化、提示音"></div>',
      btn('dismiss','','取消','取消')+btn('addEvent','bookmark','添加事件','添加','primary'));
    const field=$('#eventName'),add=$('[data-action="addEvent"]');
    add.onclick=()=>{try{this.event({label:field.value});$('#modal').close();}catch(e){this.app.error(e);}};
    field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();e.stopPropagation();add.click();}};
    field.focus();
  }
  async action(key){
    const [name,id]=key.split(':');
    if(name==='library')return this.library();
    if(name==='import'){$('#modal').close();$('#feedbackFile',this.root).click();return;}
    if(name==='copy'){
      const value=this.meta?.id||this.receipt?.id;
      await navigator.clipboard.writeText(value);this.app.toast('反馈编号已复制。');return;
    }
    if(this.compare.takeover)return this.compare.control(name,{});
    if(this.meta&&['event','remove','removeEvent','marker'].includes(name))throw Error('当前为只读复验。');
    if(!this.active&&name==='toggle')return this.app.action(this.p.playing?'pause':'play');
    if(!this.active)await this.freeze(name!=='next'&&name!=='back');
    const iv=this.iv,t=this.p.ticks;
    if(name==='toggle'){if(this.playing)this.pause();else this.play();return;}
    if(name==='fit'){this.strip.zoom=!this.strip.zoom;this.changed(false,false);return;}
    if(name==='loop'){this.loop=!this.loop;this.changed(false,false);return;}
    if(name==='save'){await this.save(this.note);return;}
    if(name==='resume'){await this.resume();return;}
    this.pause();
    if(name==='next'||name==='back')this.seek(clamp(t+(name==='next'?1:-1),0,this.limit()));
    else if(name==='in')this.range({start:t,end:Math.max(iv.end,t)});
    else if(name==='out')this.range({start:Math.min(iv.start,t),end:t});
    else if(name==='focus')this.range({focus:t,start:Math.min(iv.start,t),end:Math.max(iv.end,t)});
    else if(name==='single')this.range({start:t,focus:t,end:t});
    else if(name==='go')this.seek(iv[id]);
    else if(name==='event')this.eventDialog();
    else if(name==='inputs')this.inputsDialog();
    else if(name==='marker')this.setTool(this.marking===id?'':id);
    else if(name==='cancelMark')this.setTool('');
    else if(name==='jump')await this.jump(+id);
    else if(name==='remove')this.remove(+id);
    else if(name==='jumpEvent')this.seek(iv.events[+id].tick);
    else if(name==='removeEvent'){iv.events.splice(+id,1);this.changed();}
    else if(name==='evidence'&&this.packet)this.evidence(this.packet,{code:'original'});
  }
  markerRow(m,i){
    const t=target(m),surface=m.hit?.surface,view=this.views[m.view];
    const region=m.hit?.region||m.regions?.find(r=>r.id===t.id);
    const layer=region?' · 屏幕区域 '+region.layer:surface?.kind==='sprite'?' · 图层 '+surface.layer:'';
    const coords=region?'游戏声明的矩形，可能包含透明部分':surface?'世界 '+surface.world.map(num).join(' , '):m.uncertain==='legacy'?'原件坐标 · 未做新推断':m.uncertain?'未取得表面 · 保留屏幕坐标':'';
    const choices=[...(m.regions||[]),...m.candidates];
    return `<div class="annotation" data-at="${m.tick}">
      <div class="bar">${act('jump:'+i,m.kind==='point'?'focus':m.kind,'定位并匹配视角',`${i+1}. ${names[m.kind]} · ${m.tick} 步`)}
      <small class="muted push">${view.origin==='game'?'游戏':'观察'}</small>${this.meta?'':act('remove:'+i,'close','移除标注')}</div>
      ${this.app.state.scenes.length>1?`<small class="muted wrap">${esc(view.scene)} · 代次 ${view.generation} · 帧 ${view.frame}</small>`:''}
      <div class="annotation-target"><strong class="clip">${esc(t.id||'未命中')}</strong>　${selection[t.by]}${layer}</div>
      ${!region&&surface?.material&&m.hit.id===t.id?`<small class="muted wrap">材质 · ${esc(surface.material)}　${esc(surface.usedModel?.split('/').at(-1))}</small>`:''}
      ${coords?`<small class="muted wrap">${esc(coords)}</small>`:''}
      ${choices.length?`<select aria-label="框内可见对象" data-candidate="${i}" ${this.meta?'disabled':''}><option value="">${m.regions?.length?'按相交区域推荐':'按可见覆盖排序'}</option>${choices.map(row=>`<option value="${esc(row.id)}" ${row.id===m.choice?'selected':''}>${esc(row.id)}　${row.area!==undefined?'区域 '+num(row.area)+' px²':row.pixels+' px'}</option>`).join('')}</select>`:''}
      </div>`;
  }
  panel(){
    const root=this.root,read=!!this.meta,iv=this.iv;
    const top=`<div class="feedback-head bar">${act('library','folder','打开已保存的反馈','本地反馈')}${act('import','float','导入反馈包','导入','push')}
      <input type="file" id="feedbackFile" hidden accept=".json"></div>`;
    if(!this.active){
      root.innerHTML=top+`<div class="section"><div id="sceneStamp"></div>
        <p class="muted">先试玩，按 F8 暂停。拖动时间轴找回刚才的动作，再标出对象或范围。</p>
        ${btn('freeze','feedback','暂停并标记 (F8)','暂停并标记　F8','primary')}</div>`;
      return;
    }
    const row=(key,label)=>`<label>${label}<input data-range="${key}" type="number" value="${iv[key]}" min="0" max="${this.limit()}" step="1" aria-label="${label}步"></label>`;
    const tool=(key,ic)=>btn('review:marker:'+key,ic,names[key],names[key],this.marking===key?'on':'',`data-mark="${key}"`);
    const rec=this.meta||this.receipt;
    const cards=iv.markers.map((m,i)=>this.markerRow(m,i)).join('')+
      iv.events.map((e,i)=>`<div class="bar time-event" data-at="${e.tick}">${act('jumpEvent:'+i,'bookmark','前往事件',e.tick+' · '+e.label,'clip')}
        ${read?'':act('removeEvent:'+i,'close','移除事件','','push')}</div>`).join('');
    root.innerHTML=top+`<div class="review-main">
      ${rec?`<div class="receipt"><strong>${read?'原件已复现 · '+(rec.status==='proposed'&&this.compare.active?'待决定':artifact[rec.status]):'原件已保存'}</strong>
        ${act('copy','','复制反馈编号',rec.id,'mono clip')}</div>`:''}
      ${this.compare.panel()}
      <div class="bar"><strong>${read?'原始意见':'回看区间'}</strong><span class="push"></span>${act('single','focus','仅标记当前帧','单帧')}</div>
      <div class="range-fields">${row('start','起点')}${row('focus','重点')}${row('end','终点')}</div>
      <div id="sceneStamp" class="muted"></div>
      ${read?'':`<div class="mark-tools">${tool('point','focus')}${tool('rect','rect')}${tool('arrow','arrow')}</div>`}
      <textarea id="note" aria-label="反馈正文" maxlength="16000" ${read?'readonly':''} placeholder="想改哪一刻？写下期望保留和调整的部分…">${esc(this.note)}</textarea>
      <div class="bar">${read?'':act('save','save','保存完整反馈包','保存反馈','primary')}${this.compare.active?'':act('resume','play','从游标接管继续试玩','接管试玩','push')}</div>
      <div class="mark-list">${cards}</div>

      </div>`;
    if(this.p.last)this.update(this.p.current(),true);
  }
  resize(){this.annotations.resize();this.strip.draw();this.compare?.magnify();}
  update(s,force){
    if(!s.entities)return;
    // The primary simulation reports before B advances. Leave annotations
    // and both frame labels on the visible pair until the next presentation.
    if(!force&&this.active&&this.p.deferred)return;
    const now=performance.now();
    if(!force&&now-this.lastPaint<65)return;
    this.lastPaint=now;
    const field=$('#sceneStamp',this.root);
    if(field)field.textContent=`${clock(s.ticks)}　${s.ticks} 步 · 代次 ${s.generation} · 帧 ${s.frame}`;
    if(this.active){
      for(const row of $$('[data-at]',this.root))row.classList.toggle('here',+row.dataset.at===s.ticks);
      this.annotations.render();
      this.compare.labels();
    }
    this.strip.update(s);
  }
}
