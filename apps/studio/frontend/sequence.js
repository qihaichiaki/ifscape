import {$,$$,icon,errorLabel} from './ui.js';
import {showTrial,same} from './trial.js';
import {Lighting,angles,lightingTabs} from './lighting.js';
import {airKey} from './atmosphere.js';
import {sample,SequenceDraft,startKeys,cameraKey,initial} from './sequence-data.js';
import {SequencePane,editorHead} from './sequence-pane.js';
import {SequenceTime,drawPlot} from './sequence-time.js';
import {Tracking} from './sequence-tracking.js';

export const showSequence=(app,file)=>showTrial(app,SequenceEditor,{file});
const delta=(a,b)=>Object.fromEntries(Object.entries(b).filter(([k,v])=>!same(a[k],v)));
const warn=e=>{e.preventDefault();e.returnValue='';};

class SequenceEditor extends Lighting{
  static reviewInspection=true;
  title='镜头序列';
  beforeName='首帧';
  writeCamera=false;
  editPlane=false;
  header=editorHead;
  tab='camera';
  static async prepare(app,options){
    const sources={};
    for(const basis of ['scene','live']){
      const r=await sample(app.player.api,{...initial(app,basis),keys:[{at:0,environment:{},ocean:{}}]});
      sources[basis]=r.sequence;
    }
    return {...options,sources};
  }
  constructor(app,{file,sources}){
    super(app);
    this.openFile=file;this.sources=sources;
    this.basis='scene';
    this.seq=new SequenceDraft(startKeys(this.camera));
    this.tracking=new Tracking(this);
    this.setup();
  }
  setup(){
    this.optics?.reset();
    this.base=initial(this.app,this.basis);
    const source=this.sources[this.basis];
    this.initialOcean=!!(this.base.initial?this.base.initial.ocean:this.live.ocean);
    this.original={environment:source.environment,ocean:source.ocean};
    this.values=structuredClone(this.original);
    this.sun=this.startSun=angles(this.original.environment.direction);
    this.tabs=[['camera','运镜','camera3d'],...lightingTabs.filter(([,,key])=>this.original[key])];
    this.readBack=true;
    this.plot=[];
  }
  open(){
    super.open();
    this.ready=true;
    this.desk.classList.add('sequence-desk');
    this.apply.textContent='保存序列';
    $('#lightWipe span:last-of-type').textContent='当前';
    $('#lightRevert').hidden=true;
    const source=$('#lightSource');
    source.add(new Option('序列取景','sequence'));
    source.lastChild.disabled=true;
    const original=source.onchange;
    this.s.bookmarks.forEach((b,i)=>source.add(new Option('书签 · '+b.name,'book'+i)));
    source.onchange=e=>{
      const value=e.target.value;
      if(value.startsWith('book'))this.setCamera(this.s.bookmarks[+value.slice(4)].camera,value);
      else original(e);
    };
    this.time=new SequenceTime(this);
    this.useScene=true;
    this.mountPreview($('#seqPreview'),()=>{this.reference=null;});
    this.installKeys();
    // Feedback keeps the original player and its manifest intact. Move
    // only keys across the review boundary, never a file overwrite token.
    const draft=this.app.sequenceDraft;
    if(!this.openFile&&draft?.scene===this.s.editorScene){
      this.seq.change(draft.keys,draft.at);
      this.seq.initial={text:null};
      this.seq.seek(draft.at);
      if(!this.files.has(draft.file))this.pane.name.value=draft.name;
      this.pane.updateCode();
      this.app.sequenceDraft=null;
      window.removeEventListener('beforeunload',warn);
      this.message('已取回镜头草稿 · 另存为新文件。原反馈和原序列不变。');
    }
    this.draw();
    if(this.openFile)this.pane.load(this.openFile);
  }
  installKeys(){
    const events=new AbortController();
    this.events=events;
    const listen=(elem,name,fn,capture=false)=>elem.addEventListener(name,fn,{capture,signal:events.signal});
    for(const b of $$('[data-action="dismiss"]',this.dialog))b.onclick=e=>{
      e.stopPropagation();this.confirm(()=>this.dialog.close());
    };
    const cancel=$('.dialog-actions [data-action="dismiss"]');
    cancel.textContent='关闭';
    cancel.insertAdjacentHTML('beforebegin',`<button id="seqCopy" title="复制纯 JSON。版本冲突时可先保留草稿。">
      ${icon('code',13)}复制键</button>`);
    $('#seqCopy').onclick=async()=>{
      try{await navigator.clipboard.writeText(this.seq.current.text);this.message('已复制序列 JSON。');}
      catch{
        if(!this.desk.isConnected)return;
        this.fields('camera');
        const raw=document.createElement('textarea');
        raw.readOnly=true;raw.spellcheck=false;raw.value=this.seq.current.text;
        raw.setAttribute('aria-label','复制序列 JSON');
        this.panel.prepend(raw);
        raw.focus();raw.select();
        this.message('剪贴板不可用，已选中 JSON。请按 Ctrl + C。');
      }
    };
    listen(this.dialog,'cancel',e=>{e.preventDefault();this.confirm(()=>this.dialog.close());});
    listen(window,'beforeunload',e=>{if(this.pane.dirty)warn(e);});
    listen(this.dialog,'pointerdown',e=>{
      this.gesture={};this.lastWheel=0;
      if(!e.target.closest('#trialPlay')&&this.playClock){this.stopClock();this.draw();}
    },true);
    listen(this.dialog,'change',()=>{this.gesture=null;});
    listen(this.frame,'pointerdown',e=>{
      if(!(this.aiming||e.ctrlKey||e.metaKey)||e.target.closest('input')||e.button!==0)return;
      e.preventDefault();e.stopImmediatePropagation();
      this.aimMode(false);
      this.targetAt(e);
    },true);
    listen(this.frame,'wheel',()=>{
      const now=performance.now();
      if(!this.lastWheel||now-this.lastWheel>350)this.gesture={};
      this.lastWheel=now;
    },true);
    listen(this.dialog,'keydown',e=>{
      if(e.isComposing)return;
      if(e.code==='Escape'&&this.aiming){e.preventDefault();this.aimMode(false);return;}
      if(e.code==='Escape'&&this.question){e.preventDefault();this.question.cancel();return;}
      if(this.saving||this.desk.inert)return;
      const command=e.ctrlKey||e.metaKey;
      if(command&&e.code==='KeyS'){e.preventDefault();e.stopPropagation();e.target.blur();this.commit();return;}
      if(e.target.closest('input,select,textarea'))return;
      if(command&&['KeyZ','KeyY'].includes(e.code))this.travel(!e.shiftKey&&e.code==='KeyZ');
      else if(e.code==='Space')this.time.play();
      else if(['ArrowLeft','ArrowRight'].includes(e.code))this.time.jump(e.code==='ArrowLeft'?-1:1,!e.shiftKey);
      else return;
      e.preventDefault();
    });
  }
  confirm(proceed){
    if(this.saving||this.desk.inert)return;
    this.stopClock();
    if(!this.pane.dirty){proceed();return;}
    const strip=this.question=document.createElement('div');
    strip.className='seq-confirm';
    strip.innerHTML='<strong>放弃尚未保存的序列修改？</strong><button class="push">继续编辑</button><button id="seqDiscard">放弃修改</button>';
    const actions=$('.dialog-actions',this.dialog);
    this.desk.inert=actions.inert=true;
    actions.after(strip);
    strip.cancel=()=>{this.desk.inert=actions.inert=false;strip.remove();this.question=null;};
    $('button',strip).onclick=strip.cancel;
    $('#seqDiscard').onclick=()=>{strip.cancel();proceed();};
    $('button',strip).focus();
  }
  close(){
    this.tracking.cancel();
    this.tracking.release();
    this.events.abort();
    this.time.resize.disconnect();
    super.close();
  }
  bindFields(){
    super.bindFields();
    this.pane=new SequencePane(this);
  }
  aimMode(on){
    if(on)this.optics.mode(false);
    this.aiming=on;
    this.frame.classList.toggle('sampling',on);
    const button=$('#seqAim',this.panel);
    if(button){
      button.setAttribute('aria-pressed',String(on));
      button.textContent=on?'取消取点':'取目标';
    }
    if(on)this.message('单击可见的模型表面，将该处设为当前镜头的注视目标。');
  }
  referenceSample(){
    const {seq}=this;
    return seq.active?.cutFrom?{keys:seq.keys,at:seq.at,side:seq.before?'after':'before'}:{keys:seq.keys,at:seq.begin};
  }
  async surfaceAt(e){
    const r=this.frame.getBoundingClientRect(),{width,height}=this.s.document.files['game.json'];
    const x=(e.clientX-r.left)/r.width,y=(e.clientY-r.top)/r.height;
    const before=this.frame.matches('.compare.paired')&&x<+$('#lightWipe input').value/100;
    const {seq}=this,{at,current,before:side}=seq;
    const sequence={...this.base,...(before?this.referenceSample():seq.sample)};
    const clock=$('#seqClock');
    const query={op:'observe',hidden:this.hidden,...this.previewOptions(),sequence,point:[x*width,y*height],
      sequenceClock:clock.checked&&!clock.disabled};
    const hit=await (this.cameraReplay?.observe(query)??this.player.observe(query));
    if(!hit.ok)throw Error(hit.errors?.join(' ')||'无法读取画面。');
    if(this.seq!==seq||at!==seq.at||current!==seq.current||side!==seq.before)throw Error('取景已改变，请在当前机位重新取点。');
    return hit.pick;
  }
  async targetAt(e){
    try{
      if(this.stale()){this.guard();return;}
      const {current,at}=this.seq,hit=await this.surfaceAt(e),point=hit?.surface?.world;
      if(!this.desk.isConnected||current!==this.seq.current||at!==this.seq.at)return;
      if(!point)throw Error('没有命中可取点的模型表面。');
      this.setCamera({...this.camera,target:point});
      this.message('已对准 '+hit.id+(hit.cell?.preview?' · 记录补入分区的世界坐标，未绑定对象':' 表面 · 环绕将以该处为中心'));
    }catch(error){this.message(errorLabel(error),true);}
  }
  fields(tab){
    if(this.aiming)this.aimMode(false);
    if(tab!=='camera'){
      super.fields(tab);
      if(tab==='ocean'&&!this.initialOcean)
        this.panel.insertAdjacentHTML('afterbegin','<p class="hint">只要存在海面键，整段序列都会开启海面。所有海面键都移除后恢复现场。</p>');
      return;
    }
    this.tab=tab;this.section='camera3d';
    this.mirror.mount(false);
    for(const button of $$('[data-light-tab]')){
      const on=button.dataset.lightTab===tab;
      button.classList.toggle('on',on);button.setAttribute('aria-pressed',on);
    }
    this.pane.camera();
    this.panel.scrollTop=0;
    this.schedule();
  }
  replace(keys){
    this.tracking.detach();
    this.seq=new SequenceDraft(keys);
    this.setup();
    $('.lighting-tabs').innerHTML=this.tabs.map(([id,label])=>`<button data-light-tab="${id}">${label}</button>`).join('');
    for(const b of $$('[data-light-tab]'))b.onclick=()=>this.fields(b.dataset.lightTab);
    this.fields('camera');
    this.draw();
  }
  message(text,error=false){
    this.notice.classList.toggle('error',error);
    this.notice.textContent=this.notice.title=text;
    this.noteUntil=performance.now()+4600;
  }
  seek(at,playing=false){
    if(!playing)this.stopClock();
    try{this.seq.seek(at);}catch(error){this.message(errorLabel(error),true);this.time.update();return;}
    this.readBack=true;
    this.schedule();
  }
  side(before){
    const {seq}=this;
    if(!seq.active?.cutFrom||seq.before===before)return;
    this.stopClock();
    seq.group=this.gesture=null;
    seq.before=before;
    this.readBack=true;
    this.schedule();
    this.message(before?'正在编辑切换前的终点 · 该时刻播放后镜':'正在编辑切换后的第一帧');
  }
  retime(at,ease){this.edit(()=>this.seq.retime(at,ease));}
  travel(back=true){this.edit(()=>this.seq.travel(back));}
  stamp(append=false){
    const key=append?'camera3d':this.section,camera=key==='camera3d';
    const at=append?Math.max(this.seq.end,this.seq.at)+1:this.seq.at;
    this.edit(()=>this.seq.record(key,camera?cameraKey(this.camera):{},camera?this.camera:this.values[key],null,at));
  }
  edit(fn,note){
    this.stopClock();
    try{
      fn();
      this.noteUntil=0;
      if(note)this.message(note);
      this.readBack=true;
      this.schedule();
    }catch(error){this.time.update();this.pane.update();this.message(errorLabel(error),true);}
  }
  capture(channel,patch){
    if(!Object.keys(patch).length)return;
    this.stopClock();
    try{
      const current=channel==='camera3d'?this.camera:this.values[channel];
      const group=this.gesture??={};
      this.seq.record(channel,patch,current,group);
      this.noteUntil=0;
      this.schedule();
    }catch(error){this.message(errorLabel(error),true);this.readBack=true;this.schedule();}
  }
  setCamera(view,source='custom',active=null){
    const before=this.camera;
    super.setCamera(view,source,active);
    if(!this.ready)return;
    this.pane.coordinates(active);
    this.capture('camera3d',source==='custom'?delta(cameraKey(before),cameraKey(this.camera)):cameraKey(this.camera));
  }
  input(field){
    if(this.tab!=='camera')return super.input(field);
    if(field.id==='seqOrtho')this.setCamera({...this.camera,ortho:field.checked});
    const vector=field.dataset.camera;
    if(!vector)return;
    const n=field.valueAsNumber;
    if(!Number.isFinite(n)){this.schedule();return;}
    const v=[...this.camera[vector]];v[+field.dataset.axis]=n;
    this.setCamera({...this.camera,[vector]:v},'custom',field);
  }
  change(key,value,active){
    const channel=this.section,before=structuredClone(this.values[channel]);
    super.change(key,value,active);
    this.capture(channel,airKey(key)?{atmosphere:{[key]:value}}:delta(before,this.values[channel]));
  }
  preset(index){
    const before=structuredClone(this.values.environment);
    super.preset(index);
    this.capture('environment',delta(before,this.values.environment));
  }
  pointSun(e){
    super.pointSun(e);
    this.capture('environment',{direction:this.values.environment.direction});
  }
  schedule(){
    if(this.refreshing)return;
    // The cursor and undo state are local. They must remain responsive
    // during a pending readback of an older native frame.
    if(this.time&&this.desk.isConnected){this.time.update();this.pane.update();}
    super.schedule();
  }
  syncSample(row){
    this.refreshing=true;
    try{
      const mode=this.sky.active;
      this.values={environment:row.environment,ocean:row.ocean||structuredClone(this.original.ocean)};
      this.sun=angles(row.environment.direction);
      super.setCamera(row.camera3d,'sequence');
      if(this.tab==='camera')this.pane.coordinates();
      else if(mode!==this.sky.active&&['sun','air'].includes(this.tab))this.fields(this.tab);
      else this.refresh();
      this.readBack=false;
    }finally{this.refreshing=false;}
  }
  async draw(){
    if(!this.ready||!this.desk.isConnected||this.saving)return;
    if(this.stale()){this.guard();return;}
    const {seq,pane,cameraReplay}=this,{current,at,before}=seq;
    const stale=()=>!this.desk.isConnected||!this.dialog.open||seq!==this.seq||seq.current!==current||
      at!==seq.at||before!==seq.before||this.cameraReplay!==cameraReplay;
    this.time.update();
    pane.update();
    try{
      if(!this.readBack&&$('input:invalid:not(#seqFollow input)',this.desk))throw Error('请检查输入的数值。');
      const clock=$('#seqClock');
      clock.disabled=seq.begin<0||seq.at<0;
      const request={op:'observe',hidden:this.hidden,...this.previewOptions(),sequenceClock:clock.checked&&!clock.disabled,
        sequence:{...this.base,...seq.sample}};
      if(this.reflections.active||['sun','air'].includes(this.tab))request.lightingStats=true;
      const plot=this.tab==='camera'&&seq.current!==this.plotted&&!this.playClock;
      if(plot){
        const n=seq.end===seq.begin?1:41;
        request.sequence.cameraOnly=true;
        request.sequence.times=Array.from({length:n},(_,i)=>seq.begin+(seq.end-seq.begin)*i/40);
      }
      const ref=this.referenceSample(),prior=this.reference;
      if(this.frame.classList.contains('compare')&&(!prior||prior.keys!==ref.keys||prior.at!==ref.at||
        prior.side!==ref.side||prior.clock!==request.sequenceClock)){
        this.frame.classList.remove('paired');
        await this.render({...request,sequence:{...this.base,...ref}},this.before);
        if(stale())return;
        this.reference={...ref,clock:request.sequenceClock};
        $('#lightWipe span:first-of-type').textContent=ref.side?(before?'后镜':'前镜'):'首帧';
        $('#lightWipe span:last-of-type').textContent=ref.side?(before?'前镜':'后镜'):'当前';
      }
      const {sequence:row,lighting}=await this.render(request,this.after);
      if(stale())return;
      if(this.reference&&this.frame.classList.contains('compare'))this.frame.classList.add('paired');
      if(this.readBack){this.syncSample(row);pane.update();}
      this.sky.render(lighting);
      if(plot){
        this.plotted=seq.current;
        this.plotTimes=request.sequence.times;
        this.plot=row.samples.map(s=>s.camera3d);
        const cameraKeys=seq.keys.filter(k=>k.camera3d);
        this.cuts=new Set(cameraKeys.filter((k,i)=>k.cutFrom||cameraKeys[i-1]?.ease==='hold')
          .map(k=>this.plotTimes.findIndex(at=>at>=k.at)));
      }
      drawPlot($('#seqPlot'),this.plot,row.camera3d,this.cuts);
      if(!this.playClock){
        clearTimeout(this.meter);
        this.meter=setTimeout(()=>this.histogram(),120);
      }
      this.apply.disabled=!pane.changed||!pane.name.value.trim()||!!this.playClock||!!this.tracking.pending;
      this.apply.textContent=this.reviewClip?'带回编辑':
        pane.file!==pane.destination?(pane.file?'另存序列':'保存序列'):pane.changed?'更新序列':'已保存';
      if(!(performance.now()<this.noteUntil)){
        const text=this.reviewClip?'回看中 · 带回编辑仅暂存到本页。结束回看并暂停，再打开「序列」保存。':
          '调整自动记键 · '+pane.destination+(this.hidden.length?' · 已隐藏 '+this.hidden.length+' 个对象':'');
        this.notice.textContent=this.notice.title=text;
        this.notice.classList.remove('error');
      }
      return true;
    }catch(error){if(!stale())this.fail(errorLabel(error));}
  }
  async commit(){
    if(this.saving||this.desk.inert||this.tracking.pending)return;
    this.stopClock();
    if(!await this.draw()||this.apply.disabled||this.saving)return;
    if(this.reviewClip){
      if(this.app.sequenceDraft){
        this.message('还有一份待取回的草稿。请先在 '+this.app.sequenceDraft.scene+' 打开「序列」。',true);
        return;
      }
      this.app.sequenceDraft={scene:this.s.editorScene,keys:this.seq.keys,at:this.seq.at,
        file:this.pane.destination,name:this.pane.name.value};
      window.addEventListener('beforeunload',warn);
      this.dialog.close();
      this.app.toast('已暂存到当前页面。结束回看并暂停后，再打开「序列」保存。');
      return;
    }
    this.tracking.cancel();this.tracking.release();this.tracking.refresh();
    const file=this.pendingFile=this.pane.destination,{keys}=this.seq;
    this.desk.inert=this.saving=this.apply.disabled=true;
    this.message('正在试载候选序列并重播原输入…');
    const source=file===this.pane.file?this.pane.source:null;
    try{
      const expected={scene:this.live.scene,ticks:this.player.ticks,generation:this.live.generation};
      const reply=await this.app.op('sequence.save',{file,keys,source,stamp:this.s.stamp,...expected},
        this.s.revision,e=>this.message(errorLabel(e),true));
      if(!reply||!this.desk.isConnected)return;
      this.s=this.app.state;
      this.live=this.player.last;
      this.files=new Map(this.s.assets.map(a=>[a.path,a]));
      this.pane.choose(file,reply.result.source);
      this.seq.initial=this.seq.current;
      this.seq.group=null;
      this.setup();
      this.reference=this.plotted=null;
      this.message('已保存 '+file+' · 保留序列撤销历史');
    }finally{
      this.pendingFile=null;
      this.desk.inert=this.saving=false;
      if(this.desk.isConnected)this.draw();
    }
  }
}
