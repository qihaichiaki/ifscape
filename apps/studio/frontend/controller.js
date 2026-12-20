import {$,$$,icon,errorLabel,clamp} from './ui.js';
import {ControllerPlayer} from './controller-preview.js';
import {TrimRail} from './controller-trim.js';
import {controllerBody,controllerActions,inspector,graph,nearby,left,right} from './controller-pane.js';
import {directory,commandLimit,recordingOf,count,sampleInput,controls,roomSlice,roomsOf,defaultRange,
  capacity,destinationIssue,timeline,adjacent} from './controller-data.js';

const leaf=file=>file.slice(directory.length,-5);
const step=tick=>tick+' 步';

export async function showController(app,file=''){
  const p=app.player;
  if(!p.api||!p.last||app.review.compare.active||p.failure){
    app.toast('请先结束对比，并确认游戏预览已就绪。',true);return;
  }
  try{
    p.observer.exitFlight();p.observer.cancelPlace();
    await p.observer.finishView();
    await app.queue;
    if(app.review.active)app.review.pause();else if(!p.native||p.playing||p.stopped)await p.operate('pause');
    if(app.state.content!==p.content)throw Error('请等待当前草稿完成预览。');
    const desk=new ControllerDesk(app);
    desk.open(file);
  }catch(error){app.toast(errorLabel(error),true);}
}

class ControllerDesk{
  constructor(app){
    this.app=app;this.s=app.state;this.p=app.player;this.anchor=this.p.last;
    this.clip=recordingOf(app);
    this.sourceEvents=controls(this.clip.steps);
    this.rooms=roomsOf(this.clip);
    this.range=defaultRange(app,this.clip);
    this.viewer=new ControllerPlayer(app);
    this.tick=0;
    this.ticket=0;
    this.events=new AbortController();
    this.cached=app.lastInput?.copy===this.s.copy?app.lastInput:null;
  }
  open(file){
    const {app}=this;
    app.modal('输入轨道　·　独立静音试播',controllerBody,controllerActions);
    app.trial=this;
    this.dialog=$('#modal');
    this.desk=$('.controller-desk');
    this.canvas=$('#inputFrame');this.graph=$('#inputGraph');
    this.select=$('#inputSource');this.name=$('#inputName');this.apply=$('#inputApply');
    this.status=$('#inputStatus');
    this.dialog.addEventListener('close',()=>this.close(),{once:true});
    this.rail=new TrimRail(this);
    this.dialog.addEventListener('cancel',e=>{
      if(this.saving||this.rail.drag){e.preventDefault();this.rail.cancel();}
    },{signal:this.events.signal});
    this.observe=new ResizeObserver(()=>this.plot());
    this.observe.observe(this.graph);
    this.bind();
    this.choices();
    const preferred=this.rooms.find(r=>r.start<=this.range.start&&r.end>this.range.start);
    const first=file||(this.cached&&!app.review.active?'last':preferred?'room'+preferred.generation:this.select.value);
    if(first)this.choose(first);
    else this.notice('用 F5 试玩后暂停，或选择上方的「导入 JSON」。');
    this.availability();
  }
  choices(){
    const options=[];
    if(this.cached)options.push(new Option('暂存 · '+this.cached.name,'last'));
    for(const r of this.rooms){
      options.push(new Option('试玩 '+r.generation+'　'+r.scene+'　'+r.start+' – '+r.end,'room'+r.generation));
    }
    if(this.upload)options.push(new Option('导入 · '+this.upload.name,'upload'));
    for(const f of this.s.assets){
      if(f.path.startsWith(directory)&&f.path.endsWith('.json')&&!f.path.slice(directory.length).includes('/'))
        options.push(new Option(f.path.slice(7),f.path));
    }
    this.select.replaceChildren(...options);
    this.select.disabled=!options.length;
  }
  availableName(){
    const paths=new Set(this.s.assets.map(f=>f.path.toLowerCase()));
    let name='demo';
    for(let i=2;paths.has(directory+name+'.json');i++)name='demo-'+i;
    return name;
  }
  bind(){
    this.select.onchange=()=>this.choose(this.select.value);
    $('#inputImport').onclick=()=>$('#inputUpload').click();
    $('#inputUpload').onchange=e=>this.import(e.target.files[0]);
    $('#inputMode').onclick=()=>{
      this.pause();this.original=!this.original;this.mode();this.seek(this.tick);
    };
    $('#inputPlay').onclick=()=>this.play();
    $('#inputBack').onclick=()=>this.jump(this.tick-1);
    $('#inputNext').onclick=()=>this.jump(this.tick+1);
    $('#inputAt').onchange=e=>this.jump(e.target.valueAsNumber);
    $('#inputRate').onchange=()=>{if(this.playing){this.pause();this.play();}};
    $('#inputLog').onclick=e=>{
      const b=e.target.closest('[data-input-jump]');
      if(b)this.jump(+b.dataset.inputJump);
    };
    for(const id of ['inputStart','inputEnd']){
      $('#'+id).onchange=()=>this.rail.commit($('#inputStart').valueAsNumber,$('#inputEnd').valueAsNumber);
    }
    $('#inputIn').onclick=()=>this.rail.commit(this.start+this.tick,this.end);
    $('#inputOut').onclick=()=>this.rail.commit(this.start,this.start+this.tick);
    $('#inputFull').onclick=()=>this.rail.commit(this.source.min,this.source.max);
    this.name.oninput=()=>{this.disarm();this.availability();};
    $('#inputApply').onclick=()=>this.save();
    $('#inputCopy').onclick=()=>this.copy();
    $('#inputKeep').onclick=()=>this.keep();
    $('#inputCode textarea').onfocus=e=>e.target.select();
    const scrub=e=>{
      const r=this.graph.getBoundingClientRect();
      if(this.cut)this.jump(Math.round((e.clientX-r.left-left)*this.duration/(r.width-left-right)));
    };
    this.graph.onpointerdown=e=>{
      if(e.button!==0||!e.isPrimary)return;
      this.graph.setPointerCapture(e.pointerId);scrub(e);
    };
    this.graph.onpointermove=e=>{if(this.graph.hasPointerCapture(e.pointerId))scrub(e);};
    this.dialog.addEventListener('keydown',e=>{
      if(!this.cut||this.saving||this.loading||this.rail.drag||e.isComposing)return;
      const meta=e.metaKey||e.ctrlKey;
      if(meta&&e.code==='KeyS'){
        e.preventDefault();
        if(!e.repeat){
          const invalid=e.target.matches('input[type=number]')&&(!e.target.validity.valid||!e.target.value);
          e.target.blur();if(!invalid&&!this.apply.disabled)this.save();
        }
        return;
      }
      if(e.target.closest('input,textarea,select')){
        if(e.code==='Enter')e.target.blur();
        return;
      }
      if(meta&&(e.code==='KeyZ'||e.code==='KeyY'))this.rail.restore(e.code==='KeyY'||e.shiftKey);
      else if(meta||e.altKey)return;
      else if(e.code==='Space'){if(!e.repeat)this.play();}
      else if(e.code==='Home'||e.code==='End')this.jump(e.code==='Home'?0:this.duration);
      else if(e.code==='KeyI')$('#inputIn').click();
      else if(e.code==='KeyO')$('#inputOut').click();
      else if(e.code==='ArrowRight'||e.code==='ArrowLeft'){
        const dir=e.code==='ArrowLeft'?-1:1;
        this.jump(e.shiftKey?adjacent(this.sliced.actions,this.tick,dir,this.duration):this.tick+dir);
      }
      else return;
      e.preventDefault();
    },{signal:this.events.signal});
  }
  async import(file){
    if(!file||this.saving)return;
    this.pause();
    try{
      if(file.size>512*1024)throw Error('导入文件不能超过 512 KiB。');
      const data=JSON.parse(await file.text());
      if(this.guard())return;
      if(!Array.isArray(data)&&!Array.isArray(data?.steps))throw Error('需要输入指令数组，或含 steps 的录制文件。');
      const recording=Array.isArray(data)?data:{initial:data.initial,steps:data.steps};
      if(count(recording)>commandLimit)throw Error('请输入最多 8192 条指令。');
      await sampleInput(this.p.api,recording);
      if(this.guard())return;
      this.upload={name:file.name,recording};
      this.choices();
      await this.choose('upload');
    }catch(error){this.notice(error instanceof SyntaxError?'无法解析 JSON，请检查文件格式。':errorLabel(error),true);}
    finally{if(this.desk.isConnected)$('#inputUpload').value='';}
  }
  async choose(key){
    if(this.loading||this.saving||this.guard())return;
    this.pause();
    this.loading=true;this.desk.inert=true;
    try{
      const room=this.rooms.find(r=>key==='room'+r.generation);
      let source={key,room},start,end;
      if(room){
        start=Math.max(room.start,this.range.start);end=Math.min(room.end,this.range.end);
        if(start>=end){start=room.start;end=room.end;}
        Object.assign(source,{min:room.start,max:room.end});
      }else{
        let entry;
        if(key==='last')entry=this.cached;
        else if(key==='upload')entry=this.upload;
        else{
          let problem;
          entry=await this.app.op('input.read',{file:key},undefined,e=>{problem=e;});
          if(!entry)throw problem||Error('无法读取该文件。');
          if(entry.stamp!==this.s.stamp||entry.revision!==this.s.revision)throw Error('工程已变动，请重新打开。');
          source.file=entry.file;source.digest=entry.source;
        }
        if(this.guard())return;
        const {recording}=entry;
        const {duration}=await sampleInput(this.p.api,recording,{},this.p);
        start=0;end=duration;
        Object.assign(source,{min:0,max:duration,recording});
      }
      await this.load(source,start,end);
      if(this.guard())return;
      this.select.value=key;
      this.name.value=source.file?leaf(source.file):key==='last'?this.cached.name:this.availableName();
      this.availability();
      this.notice(room?'片段包含起点之后至终点的更新。初始按住的键不会再次触发按下。':
        '从当前编辑场景开局试播。只保留控制指令，原文件的其他字段、开局参数和存档不会写入轨道。');
    }catch(error){
      this.select.value=this.source?.key||'';
      this.notice(errorLabel(error),true);
    }finally{
      this.loading=false;this.desk.inert=false;
    }
  }
  async load(source,start,end,cursor=0){
    const {min,max,room}=source;
    if(!Number.isInteger(start)||!Number.isInteger(end)||start<min||end>max||start>=end)
      throw Error('请选择 '+min+' 到 '+max+' 之间的非空区间。');
    const {recording}=room?await roomSlice(this.p,this.sourceEvents,room,start,end):
      await sampleInput(this.p.api,source.recording,{start,end},this.p);
    if(this.guard())return;
    this.original=!!room&&(this.source!==source||this.original);
    this.source=source;
    this.cut=recording;
    this.start=start;this.end=end;this.duration=end-start;
    this.sliced=timeline(recording,this.duration);
    this.issue=capacity(recording);
    this.cache=new Map();
    this.disarm();
    this.mode();
    $('#inputAt').max=this.duration;
    $('#inputCount').textContent=count(recording)+' 条指令';
    $('#inputCount').classList.toggle('error',!!this.issue);
    $('#inputCapacity').textContent=this.issue;
    $('#inputCapacity').hidden=!this.issue;
    $('#inputJSON').hidden=true;
    $('#inputDuration').textContent='/ '+this.duration+' · '+(this.duration/60).toFixed(2)+' s';
    $('#inputLimit').textContent=min+' – '+max+' 步';
    this.rail.refresh();
    this.availability();
    this.seek(clamp(cursor,0,this.duration));
  }
  async trim(start,end,cursor=this.start+this.tick-start){
    if(this.loading||this.saving)return;
    this.pause();
    const focused=this.desk.contains(document.activeElement)?document.activeElement:null;
    try{
      if(!this.source||this.guard())return;
      this.loading=this.desk.inert=true;
      await this.load(this.source,start,end,cursor);
      if(this.guard())return;
      this.notice('已截取原第 '+start+' 步之后至第 '+end+' 步。原件未变。');
      return true;
    }catch(error){
      this.rail.refresh();
      this.notice(errorLabel(error),true);
    }finally{
      this.loading=this.desk.inert=false;
      if(focused?.isConnected)focused.focus({preventScroll:true});
    }
  }
  mode(){
    const b=$('#inputMode');
    b.hidden=!this.source.room;
    b.setAttribute('aria-pressed',!this.original);
    b.textContent=this.original?'从开局试播':'回到原录制';
    $('#inputRange').textContent=this.original?'按原输入从头重现。更换为开局试播可检查导出片段能否独立使用。':
      '只使用选中片段的控制指令，从当前编辑场景开始。角色位置等由游戏决定。';
  }
  availability(){
    const usable=!!this.cut;
    const disabled=!usable||this.saving||this.stale;
    for(const node of $$('#inputTools button,#inputAt,.ctrl-trim button,.ctrl-trim input',this.desk))node.disabled=!!disabled;
    this.rail.enable(!disabled);
    $('#inputMode').disabled=!!disabled;
    $('#inputImport').disabled=!!this.stale;
    if(this.stale)this.select.disabled=true;
    $('#inputCopy').disabled=$('#inputKeep').disabled=!usable;
    const blocked=this.blocked=this.app.review.active||this.app.scenes.foreign;
    const same=this.source?.file===this.destination;
    const unchanged=same&&this.start===this.source.min&&this.end===this.source.max;
    const problem=usable?destinationIssue(this.name.value.trim(),this.source.file,this.s.assets):'';
    const reason=problem||(usable&&blocked?'此处仅可暂存。结束回看并回到编辑场景后即可保存。':'');
    this.name.setAttribute('aria-invalid',!!problem);
    const hint=$('#inputDestination');
    hint.hidden=!reason;hint.textContent=reason;hint.classList.toggle('error',!!problem);
    this.apply.disabled=!!disabled||blocked||!!problem||!!this.issue||unchanged;
    this.apply.textContent=this.armed?'确定更新':same?(unchanged?'已保存':'更新轨道'):'保存轨道';
    this.apply.title=reason||this.issue||'在独立播放器中试载资源后更新工程';
    const code=$('#inputCode textarea');
    code.value='-- start(c)\nc.inputTrack("intro", c.readJson('+JSON.stringify(this.destination)+'))\n\n'+
      '-- update(c)\nlocal a = c.playInput("intro")\nif not a.ended and a.pressed.E then c.post("reach") end';
    if(!disabled){
      $('#inputIn').disabled=this.tick>=this.duration;
      $('#inputOut').disabled=this.tick<=0;
    }
  }
  get destination(){return directory+this.name.value.trim()+'.json';}
  disarm(){this.armed=false;}
  notice(message,error=false){
    this.status.textContent=this.status.title=message;
    this.status.classList.toggle('error',error);
  }
  guard(){
    if(this.saving)return false;
    if(!this.desk.isConnected)return true;
    if(!this.stale)try{this.viewer.check();}catch(error){
      this.stale=true;this.pause();this.viewer.close();this.availability();
      this.notice(errorLabel(error),true);
    }
    return this.stale;
  }
  seek(tick){
    if(!this.cut||this.guard())return;
    this.tick=tick;
    $('#inputAt').value=tick;
    $('#inputOriginal').textContent='原第 '+step(this.start+tick);
    $('#inputIn').disabled=tick>=this.duration;$('#inputOut').disabled=tick<=0;
    this.plot();
    this.ticket++;
    if(!this.working)this.paint();
  }
  plot(){graph(this.graph,this.sliced,this.tick,this.duration);}
  async sample(tick){
    if(!this.cache.has(tick)){
      const length=this.playing?Math.min(24,this.duration-tick+1):1;
      const times=Array.from({length},(_,i)=>tick+i);
      const {cache}=this,{samples}=await sampleInput(this.p.api,this.cut,{times},this.p);
      if(this.cache!==cache)return;
      if(this.cache.size>100)this.cache.clear();
      for(const row of samples)this.cache.set(row.frame,row);
    }
    return this.cache.get(tick);
  }
  async paint(){
    this.working=true;
    try{
      if(!this.viewer.api){
        $('#inputEmpty').textContent='载入独立播放器…';
        await this.viewer.mount();
      }
      while(!this.guard()&&!this.saving){
        const {ticket,tick}=this;
        const snapshot=await this.sample(tick);
        if(ticket!==this.ticket||!snapshot||this.guard()||this.saving)continue;
        inspector(snapshot);nearby(this.sliced,tick);
        const source=this.original?this.clip:this.cut;
        const state=await this.viewer.seek(source,this.original?this.start+tick:tick,
          ()=>this.ticket===ticket,(pos,end)=>this.notice('正在还原开局输入　'+pos+' / '+end));
        if(!state||ticket!==this.ticket||this.guard()||this.saving)continue;
        const canvas=this.canvas,view=this.viewer.canvas;
        if(canvas.width!==view.width||canvas.height!==view.height){canvas.width=view.width;canvas.height=view.height;}
        canvas.getContext('2d',{alpha:false}).drawImage(view,0,0);
        canvas.hidden=false;
        $('#inputEmpty').hidden=true;
        const label=$('#inputFrameLabel');
        label.hidden=false;
        label.textContent=(this.original?'原录制':'开局试播')+'　·　'+state.scene+'　第 '+state.frame+' 帧';
        break;
      }
    }catch(error){
      if(!this.guard()&&!this.saving){
        this.pause();this.notice(errorLabel(error),true);
        this.canvas.hidden=true;$('#inputFrameLabel').hidden=true;
        $('#inputEmpty').hidden=false;$('#inputEmpty').textContent='无法还原这一帧';
      }
    }finally{this.working=false;}
  }
  jump(tick){
    this.pause();this.seek(Number.isInteger(tick)?clamp(tick,0,this.duration):this.tick);
  }
  pause(){
    if(!this.playing)return;
    this.playing=false;
    cancelAnimationFrame(this.raf);
    const button=$('#inputPlay',this.desk);
    button.innerHTML=icon('play',16);button.setAttribute('aria-pressed','false');
  }
  play(){
    if(this.playing){this.pause();return;}
    if(!this.cut||this.guard()||this.saving)return;
    if(this.tick>=this.duration)this.seek(0);
    this.playing=true;
    const button=$('#inputPlay');
    button.innerHTML=icon('pause',16);button.setAttribute('aria-pressed','true');
    let start=performance.now(),base=this.tick;
    const next=now=>{
      if(!this.playing||this.guard())return;
      if(this.working){start=now;base=this.tick;}
      const t=clamp(Math.floor((now-start)*.06*+$('#inputRate').value)+base,0,this.duration);
      if(t!==this.tick)this.seek(t);
      if(this.tick===this.duration){
        if(!$('#inputLoop').checked){this.pause();return;}
        start=now;base=0;
      }
      this.raf=requestAnimationFrame(next);
    };
    this.raf=requestAnimationFrame(next);
  }
  keep(){
    if(!this.cut)return;
    this.cached=this.app.lastInput={copy:this.s.copy,recording:this.cut,name:this.name.value.trim()||this.availableName()};
    this.choices();this.select.value=this.source.key;
    this.notice('已暂存在本页。可在来源列表中恢复，也可结束回看后再打开「运行 → 输入轨道」。刷新页面会清除暂存。');
  }
  async copy(){
    const text=JSON.stringify(this.cut);
    try{await navigator.clipboard.writeText(text);this.notice('已复制输入轨道 JSON。');}
    catch{
      if(!this.desk.isConnected)return;
      const details=$('#inputJSON');
      details.hidden=false;details.open=true;
      const area=$('textarea',details);
      area.value=text;area.focus();area.select();
      this.notice('剪贴板不可用，已选中轨道 JSON。请按 Ctrl + C。');
    }
  }
  async save(){
    if(this.apply.disabled||this.saving||this.loading||this.guard())return;
    this.pause();
    const file=this.destination,replace=this.source.file===file;
    if(replace&&!this.armed){
      this.armed=true;this.availability();
      this.notice('将更新 '+file+'（'+this.source.digest.slice(0,10)+'），保留历史备份。请再次确认。');
      return;
    }
    this.pendingFile=file;this.saving=true;this.dialog.inert=true;
    this.notice('正在试载并核对原输入…');
    this.viewer.close();
    let published=false;
    try{
      const expected={scene:this.anchor.scene,generation:this.anchor.generation,ticks:this.p.ticks};
      const request={file,source:replace?this.source.digest:null,recording:this.cut,stamp:this.s.stamp,...expected};
      const result=await this.app.op('input.save',request,this.s.revision,e=>{
        const reason=e.info?.code==='source_conflict'?
          '工程或文件已在外部变更。请暂存当前片段并检查资源更新，也可改名后重试。':errorLabel(e);
        this.notice('未保存 '+file+'。'+reason,true);
      });
      if(!result)return;
      this.s=this.app.state;this.anchor=this.p.last;
      this.clip=recordingOf(this.app);
      this.sourceEvents=controls(this.clip.steps);this.rooms=roomsOf(this.clip);
      if(this.source.key==='last'||this.cached?.recording===this.cut){this.cached=null;this.app.lastInput=null;}
      this.source={file,key:file,min:0,max:this.duration,digest:result.result.source,recording:this.cut};
      this.start=0;this.end=this.duration;
      this.choices();this.select.value=file;
      published=true;
    }finally{
      this.saving=false;this.pendingFile=null;this.disarm();
      try{
        if(this.desk.isConnected){
          this.viewer=new ControllerPlayer(this.app);
          if(!this.guard()){
            await this.load(this.source,this.start,this.end,this.tick);
            if(this.guard())return;
            this.availability();
            if(published)this.notice('已保存 '+file+'。输入轨道已随新工程资源载入。');
          }
        }
      }catch(error){this.notice((published?'已保存，但无法试播。':'')+errorLabel(error),true);}
      finally{this.dialog.inert=false;}
    }
  }
  close(){
    this.pause();this.observe.disconnect();this.events.abort();this.viewer.close();
    if(this.app.trial===this)this.app.trial=null;
  }
}
