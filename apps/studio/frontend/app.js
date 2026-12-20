import {$,$$,esc,icon,btn,titles,clock,api,clientId,errorLabel,clamp} from './ui.js';
import {Player} from './player.js';
import {NativePlayer} from './native-player.js';
import {Preview} from './preview.js';
import {Monitor} from './sound.js';
import {Panels} from './panels.js';
import {Docks} from './docks.js';
import {Review} from './review.js';
import {sample,timings,clearTiming} from './timing.js';
import {resolveBindings,validateBindings,formatKey,editAction,flightHint} from './shortcuts.js';
import {readOverhead} from './overhead-data.js';
import {placeInView} from './place-in-view.js';
import {aimLight} from './light-aim.js';
import {sampleField} from './live-field.js';
import {showShortcutPanel} from './shortcut-panel.js';
import {showLighting} from './lighting.js';
import {readMotion} from './motion-replay.js';
import {readSequence} from './sequence-data.js';
import {follow} from './sequence-follow.js';
import {showSequence} from './sequence.js';
import {showMotion} from './motion.js';
import {showCloth} from './cloth.js';
import {showMaterials} from './materials.js';
import {PixelLens} from './pixel.js';
import {showCollision} from './collision.js';
import {showJoints} from './joints.js';
import {openAssets} from './asset-desk.js';
import {readFocus} from './focus-data.js';
import {extractInput} from './controller-data.js';
import {readController} from './controller-preview.js';
import {showController} from './controller.js';
import {compose} from './composition.js';
import {Scenes} from './scenes.js';
import {partitionChanges,showPartition} from './partition.js';
import {showTerrain} from './terrain.js';
import {canSculpt} from './terrain-sculpt.js';
import {reviewResources,reloadResources} from './resources.js';

const labels={hand:'平移',move:'移动',rotate:'旋转',scale:'缩放'};
const settingsNames={data:'长期数据根目录',feedback:'反馈原件与提案',saves:'Windows 存档',studio:'工作台个人设置',build:'构建产物',cache:'工具缓存',temp:'临时文件',reports:'开发报告',reviews:'独立验收',dist:'发行归档',games:'新建游戏'};
const origins={engine:'引擎默认',local:'本机指定',data:'跟随数据根',cache:'跟随缓存',TMPDIR:'进程临时根'};
const sep='<span class="divider"></span>';
class Workbench{
  sampleId=0;
  queue=Promise.resolve();
  connected=true;
  done=[];
  seen=new Set();
  constructor({target,host}){
    if(host?.version!==1||!Array.isArray(host.features)||!['embedded','process'].includes(host.connection))
      throw Error('工作台与播放器的连接协议不兼容。请刷新或更新工作包。');
    this.host=host;
    this.mix=new Monitor(this);
    this.scenes=new Scenes(this);
    const Host=host.connection==='process'?NativePlayer:Player;
    $('#studio').dataset.target=target;
    this.docks=new Docks(this);this.player=new Host(this);this.panels=new Panels(this);
    this.review=new Review(this);
    this.preview=new Preview(this);
    this.pixels=new PixelLens(this);
    this.wire(document);
    $('#modal').addEventListener('close',()=>{if(!$('#modal').open)$('#modal').replaceChildren();});
    window.addEventListener('pagehide',()=>{
      this.closed=true;
      this.shutdown();
      fetch('leave',{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,body:JSON.stringify({clientId})}).catch(()=>{});
    });
    addEventListener('unhandledrejection',e=>this.error(e.reason));
  }
  shutdown(){
    this.pixels.close();
    this.preview.close();
    this.review.compare.close(false);
    this.player.close();this.mix.close();
  }
  async start(state){
    try {
      this.session=state.session;
      await this.install(state);
      if(state.launch){
        try{
          await this.review.open(state.launch.ref);
          if(state.launch.project)await this.review.compare.attach(state.launch);
        }catch(error){this.error(error);}
      }
      this.sync();
    }catch(e){this.busy('无法载入工程 · '+errorLabel(e),true);this.error(e);}
  }
  async install(s,navigation='',prepared=null,moreEdits=false){
    const prev=this.state,changed=!prev||prev.copy!==s.copy||prev.resourceEpoch!==s.resourceEpoch;
    if(changed)clearTiming();
    const started=prev?performance.now():0;
    if(prev&&s.revision<prev.revision)return;
    if(prev&&prev.revision!==s.revision){
      const scene=this.player.observer;
      scene.cancelPlace();
      // An Agent or another panel can revise the document mid-drag.
      // Never install the incoming world with an old transform on top.
      if(scene.drag?.entries)scene.end(true);
      if(scene.overhead?.drag?.box)scene.overhead.cancel();
    }
    this.state=s;
    if(navigation==='view'&&prev.view.topMap!==s.view.topMap&&
       JSON.stringify({...prev.view,topMap:s.view.topMap})===JSON.stringify(s.view)){
      // No player frame, camera or visibility changed. A plan view only
      // needs the local paused snapshot, even with a very large hierarchy.
      $('.revision').textContent='r'+s.revision;
      this.player.observer.labels();
      this.trial?.guard();
      return;
    }
    if(navigation==='select'||navigation==='tool'){
      $('.revision').textContent='r'+s.revision;
      if(navigation==='tool')this.chrome();
      this.panels.refresh(prev);
      this.player.observer.guides.draw();
      this.player.observer.labels();
      this.trial?.guard();
      return;
    }
    if(!prev)this.preview.configure(s.preview);
    if(!prev||s.shortcuts?.revision!==prev.shortcuts?.revision)this.setBindings(s.shortcuts);
    this.docks.apply(s.layout);
    this.chrome();
    this.panels.refresh(prev);
    if(changed){
      this.deferredEdit=false;
      this.review.reset();
      this.busy('载入 '+s.title+' · '+this.player.host.label);
      try{
        await this.player.load(s,'game/',prepared);
        this.busy();
        sample('ready',started,{project:s.project});
        if(s.notice)this.toast(s.notice,true);
        if(this.player.failure||prepared)return;
        if(s.draft?.stamp===s.stamp&&s.draft.content===s.content){
          await this.review.restore(s.draft,s.interval);
        }else if(!this.player.attached&&s.trace?.recordedTicks&&s.trace.content===s.content){
          await this.player.replay(s.trace);
          this.player.release();
          this.log('已从开局恢复到累计第 '+this.player.ticks+' 步。');
        }
      }catch(e){this.busy('载入失败 · '+errorLabel(e),true);throw e;}
    }else{
      const opened=prev.sceneEpoch!==s.sceneEpoch;
      const mount=prev.content!==s.content||opened||this.deferredEdit;
      if(mount){
        // Every edit still goes through validation, revisioning and undo.
        // Only skip an intermediate frame if another edit is already queued.
        if(moreEdits&&!opened&&!this.player.playing&&!this.review.active&&!this.trial&&!this.player.failure){
          this.deferredEdit=true;
          return;
        }
        this.deferredEdit=false;
        if(this.review.active){this.review.reset();this.toast('工程已修改。请用新内容重播再标注。');}
        this.mounting=this.player.setDocument(s,opened);
        await this.mounting;
        this.scenes.header();
      }
      if(!(mount&&this.player.native)&&(prev.scene!==s.scene||JSON.stringify(prev.view)!==JSON.stringify(s.view)||JSON.stringify(prev.selectedIds)!==JSON.stringify(s.selectedIds)||prev.tool!==s.tool))this.player.paint();
    }
    if(this.player.last)this.frame(this.player.current(),true);
  }
  setBindings(prefs){
    const next=resolveBindings(prefs?.bindings);
    this.bindings=Object.keys(validateBindings(next)).length?resolveBindings():next;
    if(this.bindings!==next)this.toast('快捷键设置有冲突，暂用默认键位。请在设置中检查。',true);
  }
  draftBase(){
    const {document,content,stamp,sceneEpoch,resourceEpoch}=this.state;
    return document?.content===content?{content,stamp,sceneEpoch,resourceEpoch}:undefined;
  }
  mergeEdit(result,copy,revision,base){
    const current=this.state,doc=current.document,patch=result.editPatch;
    if(!base||current.copy!==copy||current.revision!==revision||doc.content!==base.content||
       current.stamp!==base.stamp||current.sceneEpoch!==base.sceneEpoch||current.resourceEpoch!==base.resourceEpoch||
       result.revision!==revision+1||result.copy!==copy||result.content!==patch.content||
       result.stamp!==base.stamp||result.sceneEpoch!==base.sceneEpoch||result.resourceEpoch!==base.resourceEpoch)
      return api('ui',{v:1,session:this.session,copy,op:'state',args:{full:true}});
    const document={...doc,...patch,world:{...doc.world,...patch.world},
      values:{...patch.values,entities:{...doc.values.entities,...patch.values.entities}}};
    const merged={...current,...result,document};
    delete merged.editPatch;
    return merged;
  }
  op(op,args={},base,onError){
    const {copy,editorScene}=this.state,liveScene=this.scenes.live,started=performance.now();
    const edit=op==='edit'&&this.player.native,entry={};
    if(this.tailEdit)this.tailEdit.more=edit;
    this.tailEdit=edit?entry:null;
    const task=async()=>{
      if(copy!==this.state.copy)throw Error('当前工程已切换。');
      const values=typeof args==='function'?args(this.state):args;
      const {revision}=this.state;
      const delta=op==='edit'||this.player.native&&['undo','redo','discard'].includes(op);
      const draftBase=delta&&(base??revision)===revision?this.draftBase():undefined;
      let result=await api('ui',{v:1,session:this.session,copy,editorScene,liveScene,op,base:base??revision,args:values,navigation:true,draftBase});
      if(result.editPatch){
        // A sync reply may have arrived first. Never re-submit the edit.
        if(this.state.copy!==copy||this.state.revision>=result.revision)return this.state;
        result=await this.mergeEdit(result,copy,revision,draftBase);
      }
      if(result.document)await this.install(result,'',null,entry.more);
      else if(result.navigation?.copy===this.state.copy&&result.navigation.revision>this.state.revision)
        await this.install({...this.state,...result.navigation},op);
      else if(op==='shortcuts.get'&&result.revision!==this.state.shortcuts?.revision){
        this.state.shortcuts=result;
        this.setBindings(result);
        this.chrome();
      }
      if(!entry.more&&this.deferredEdit)await this.install(this.state);
      if((result.document||result.navigation)&&['edit','compose','select'].includes(op))sample(op,started,{revision:this.state.revision});
      return result;
    };
    const result=this.queue.then(task);
    this.queue=result.catch(async e=>{
      if(onError)onError(e);else this.error(e);
      if(e.info?.code==='stale_revision'||e.info?.code==='wrong_session')await this.install(await api('bootstrap'));
      else this.panels.inspector();
      // A rejected last edit must still preview the accepted changes.
      if(this.deferredEdit)await this.install(this.state);
    });
    return result.catch(()=>null);
  }
  async sync(routeOnly=false){
    if(this.closed)return;
    const payload={copy:this.state.copy,revision:this.state.revision,done:routeOnly?[]:this.done.slice(),
      route:this.state.scene,epoch:this.state.sceneEpoch,sample:++this.sampleId};
    if(this.player.native)payload.draftBase=this.draftBase();
    try{
      if(this.player.failure)payload.previewError={content:this.state.content,message:this.player.failure};
      else if(this.player.last&&this.player.copy===this.state.copy){
        if(routeOnly||this.fresh||this.player.playing&&this.player.host.clock==='studio'||this.player.traceDirty){
          const sample=this.player.needsSnapshot;
          payload.runtime=this.player.current();
          if(sample)this.panels.time(payload.runtime);
        }
        if(routeOnly||this.player.traceDirty)payload.trace=this.player.trace();
        this.fresh=this.player.traceDirty=false;
      }
      if(!routeOnly){
        this.review.sync(payload);
        payload.metrics={...timings(),preview:this.preview.summary()};
      }
      // The native host already supplied this inspected frame. Keep the
      // browser's copy for an exact retry if another inspection overtook it.
      const runtime=payload.runtime;
      if(runtime&&this.player.runtimeRef){
        const {content,ticks,playing}=runtime;
        payload.runtimeRef={id:this.player.runtimeRef,content,ticks,playing};
        delete payload.runtime;
      }
      let result=await api('sync',payload);
      if(result.resendRuntime&&payload.runtimeRef){
        if(this.player.runtimeRef===payload.runtimeRef.id)this.player.runtimeRef=null;
        delete payload.runtimeRef;
        result=await api('sync',{...payload,runtime});
      }
      this.done.splice(0,payload.done.length);
      if(!this.connected){this.connected=true;this.chrome();this.log('已重新连接到当前会话。');}
      if(result.superseded){this.closed=true;this.shutdown();this.busy('另一窗口已接管此会话。刷新页面可接回。',true);return;}
      if(result.closed){this.closed=true;this.shutdown();this.busy('本机会话已关闭',true);return;}
      this.terrainOffer?.(result.terrainOffer);
      if(result.state&&result.state.revision>this.state.revision){
        const state=result.state.editPatch?
          await this.mergeEdit(result.state,payload.copy,payload.revision,payload.draftBase):result.state;
        if(state.revision>this.state.revision)await this.install(state);
      }
      const nav=result.navigation;
      if(nav&&nav.copy===this.state.copy&&nav.revision===this.state.revision&&
          nav.scene===this.scenes.live&&nav.scene!==this.state.scene)
        await this.install({...this.state,...nav});
      if(routeOnly)return;
      for(const c of result.commands)if(!this.seen.has(c.id)){
        this.seen.add(c.id);
        try{this.done.push({id:c.id,ok:true,result:await this.operate(c.op,c.args)});}
        catch(e){this.done.push({id:c.id,ok:false,code:e.info?.code,message:errorLabel(e)});}
      }
    }catch(e){
      this.fresh=this.player.traceDirty=this.review.dirty=true;
      if(this.connected){this.connected=false;this.player.playing=false;this.player.release();if(this.review.active)this.review.pause();this.mix.silence();this.chrome();this.error(Error('已断开，保留当前画面。正在重连…'));}
    }finally{
      if(!routeOnly&&!this.closed)setTimeout(()=>this.sync(),this.done.length?0:this.connected?135:1300);
    }
  }
  operate(op,args={}){
    if(op==='resources.reload')return reloadResources(this,args);
    if(op==='preview.limit'){
      if(!this.player.supports('previewLimit'))throw Error('当前播放器自行控制帧率。');
      return this.preview.limit(args.limit);
    }
    if(this.player.failure){
      const error=Error(this.player.failure);error.info={code:'preview_failed'};throw error;
    }
    if(op==='motion')return readMotion(this,args);
    if(op==='focus')return readFocus(this,args);
    if(op==='moveInView')return this.player.observer.moveInView(args);
    if(op==='placeInView')return placeInView(this.player.observer,args);
    if(op==='overhead')return readOverhead(this.player.observer,args);
    if(op==='aimLight')return aimLight(this.player.observer,args);
    if(op==='lighting.sample')return sampleField(this.player.observer,args);
    if(op==='input.extract')return extractInput(this,args);
    if(op==='input.sample')return readController(this,args);
    if(op==='sequence.sample')return readSequence(this,args);
    if(op==='sequence.follow')return follow(this,args);
    if(op==='capture'&&this.review.compare.active){
      this.player.flush();this.review.compare.b.flush();
    }
    if(op==='capture'&&args.view==='proposal')return this.review.compare.capture();
    if(this.review.handles(op))return this.review.operate(op,args);
    return this.player.operate(op,args);
  }
  chrome(){
    const s=this.state;
    const withKey=(name,id)=>name+(this.bindings[id]?' ('+formatKey(this.bindings[id])+')':'');
    document.title=(s.dirty?'● ':'')+s.title+' · Ifscape Studio';
    $('#menu').innerHTML=`<div class="brand"><img src="mark.svg" alt=""><b>Ifscape <span>Studio</span></b></div>${['文件','编辑','视图','运行','帮助'].map(k=>btn('menu:'+k,'',k,k)).join('')}<button class="project clip" data-action="open" title="${esc(s.path)}">${icon('folder',14)}<span class="clip">${esc(s.title)}</span> ${s.dirty?'<i class="changed-dot"></i>':''}${icon('down',12)}</button><div class="push"></div>${btn('collaborate','link',s.collaborate?'关闭 CLI 协作':'允许本机 CLI 协作',s.collaborate?'协作中':'本机协作',s.collaborate?'enabled':'')}${btn('settings','gear','设置 · 文件位置与快捷键')}`;
    $('#tools').innerHTML=`<div class="tool-group">${btn('save','save','保存到工程 (Ctrl+S)','','',s.dirty?'':'disabled')}${btn('undo','undo','撤销 (Ctrl+Z)','','',s.document.history.length?'':'disabled')}${btn('redo','redo','重做 (Ctrl+Y)','','',s.document.redo?'':'disabled')}${sep}${Object.entries(labels).map(([id,title])=>btn('tool:'+id,id,withKey(title,'tool:'+id),'',s.tool===id?'on':'')).join('')}${sep}${btn('space',s.view.space==='world'?'globe':'axis','坐标系',s.view.space==='world'?'世界':'局部','spaces')}</div>
    <div class="player-tools">${btn('play','play','播放 (F5)')}${btn('pause','pause','暂停 (F6)')}${btn('step','step','单步 (F7)')}${btn('stop','stop','停止并回到开局 (Shift+F5)')}</div>
    <div class="tool-group push"><span class="dirty">${s.dirty?'● '+s.changes.length+' 项未保存':''}</span>${btn('freeze','feedback','暂停并标记 (F8)','反馈 F8')}${sep}${btn('layouts','split','管理布局','布局')}</div>`;
    $('#viewbar').innerHTML=`<div class="tabs">${[['scene','场景'],['game','游戏'],['split','并排']].map(([id,label])=>btn('view:'+id,id,label,label,'tab '+(s.view.mode===id?'active':''))).join('')}</div><span class="push"></span><span class="dim-label">${s.dimension.toUpperCase()}</span>${btn('focus','focus',withKey('聚焦选择','focus'),'','detail')}${btn('snap','snap','移动、旋转、缩放吸附 (Ctrl)','','detail '+(s.view.snap?'on':''))}${btn('grid','grid',withKey('切换网格','grid'),'','detail '+(s.view.grid?'on':''))}${btn('bookmarks','bookmark','镜头书签','','detail')}${btn('sceneOptions','layers','镜头、图层与辅助显示')}${btn('expand','expand','最大化视口 (Shift+空格)')}`;
    $('#scene').hidden=s.view.mode==='game';$('#game').hidden=s.view.mode==='scene';
    const observer=this.player.observer;
    if(s.dimension==='3d'){
      const level=btn('tool:moveXZ','moveXZ',withKey('等高拖动','tool:moveXZ')+' · 直接拖动物体，保持世界高度','等高',s.tool==='moveXZ'?'on':'');
      $('#tools [data-action="tool:scale"]').insertAdjacentHTML('afterend',level);
      $('#viewbar .dim-label').insertAdjacentHTML('beforebegin',btn('lighting','sun','试调镜头、光照和环境','镜头与光照','lighting')+
        btn('sequence','timeline','编辑镜头、光照与海面序列','序列','sequence-link'));
    }
    if(s.dimension==='3d'&&!$('#scene').hidden){
      const key=this.bindings.fly;
      const fly=document.createElement('button');
      fly.dataset.action='fly';
      fly.title=withKey('自由飞行','fly')+' · '+flightHint(this.bindings);
      fly.setAttribute('aria-label',withKey('自由飞行','fly'));
      fly.innerHTML=icon('fly',15)+'<span>飞行</span>'+(key?'<kbd>'+esc(formatKey(key))+'</kbd>':'');
      // Keep scene focus until the click toggles flight, including on the second click.
      fly.onpointerdown=e=>e.preventDefault();
      $('#viewbar .dim-label').before(fly);
    }
    if(s.view.mode==='game'||!this.connected)observer.exitFlight();
    this.pixels.controls();
    observer.flightUI();
    observer.labels();$('#gameLabel').textContent=s.view.mode==='split'?'游戏':'';
    $('#status').innerHTML=`<span class="health ${this.connected?'':'offline'}"></span><span id="connection">${this.connected?'已连接':'已断开'}</span>${sep}<button id="routeLabel" class="clip" data-action="scenes"></button><span id="statusInfo" class="clip"></span><span class="push"></span><span id="currentTicks" class="mono"></span>${sep}<span class="revision mono" title="副本 ${s.copy}">r${s.revision}</span><span class="version">v${s.version}</span>`;
    this.scenes.header();
    if(this.scenes.foreign){
      for(const key of ['save','undo','redo','lighting']){
        const b=$('#tools [data-action="'+key+'"],#viewbar [data-action="'+key+'"]');
        if(b)b.disabled=true;
      }
    }
    this.review?.compare.decorate();
    this.preview.mount();
    this.player.resize();
    // Rebuilding the toolbar also replaces the footer. A paused player
    // may never draw another frame after opening or closing a comparison.
    const player=this.review?.compare.takeover||this.player;
    if(player.last)this.showTime(player.current());
  }
  frame(r,force){
    this.trial?.guard();
    if(force)this.pixels.controls();
    else if(this.pixels.root)this.pixels.guard();
    this.fresh=true;
    if(!r.entities)return;
    if(this.review.active)r={...r,playing:this.review.playing};
    if(r.scene!==this.shownScene||!!this.review.active!==this.shownReview){
      this.shownScene=r.scene;this.shownReview=!!this.review.active;
      this.scenes.header();
    }
    this.panels.time(r,force);
    this.review.update(r,force);
    if(!force&&performance.now()-this.lastFrame<90)return;
    this.lastFrame=performance.now();
    this.showTime(r);
  }
  showTime(r){
    this.preview.refresh();
    const windowed=this.player.host.surface==='window',label=this.player.host.label;
    if(windowed){
      $('#gameLabel').textContent=this.player.playing?'独立窗口试玩中 · F8 暂停并取回画面':
        label+(this.player.stopped?' · 已停止':' · 原生画面');
    }
    if(this.review?.active)r={...r,playing:this.review.playing};
    $('#currentTicks').textContent=clock(r.ticks)+'  ·  第 '+r.frame+' 帧';
    $('#connection').textContent=!this.connected?'连接已断开':(windowed?label+' · ':'')+
      (r.playing?'运行中':this.player.stopped?'已停止':r.ticks?'已暂停':'就绪');
    $('#studio').classList.toggle('playing',r.playing);
    $('#studio').classList.toggle('paused',!r.playing&&r.ticks>0);
  }
  busy(text,failed=false){
    $('#busy').hidden=!text;
    $('#busy span').textContent=text||'';
    $('#busy progress').hidden=failed;
    this.preview.refresh();
  }
  previewIssue(error){
    $('#mountWarning').hidden=!error;
    const reason=$('#mountReason');
    reason.title=error;
    reason.textContent=error.split('\n')[0];
  }
  toast(text,error=false){
    const node=$('#toast');clearTimeout(this.toastTimer);
    node.textContent=text;node.hidden=false;node.classList.toggle('error',error);
    const timer=this.toastTimer=setTimeout(()=>node.hidden=true,error?5800:2600);
    return ()=>{if(this.toastTimer===timer){clearTimeout(timer);node.hidden=true;}};
  }
  log(text,error){this.panels.log(text,error);}
  error(e){
    const msg=errorLabel(e);this.lastError=msg;this.lastFailure=e;
    this.log(msg+(e.info?.issues?' '+JSON.stringify(e.info.issues):''),true);this.toast(msg,true);
  }
  pop(rows,anchor){
    const doc=anchor.ownerDocument??anchor.target?.ownerDocument??document;
    const view=doc.defaultView,popup=$('#popup',doc);
    popup.replaceChildren();
    for(const row of rows){
      if(!row){popup.append(doc.createElement('hr'));continue;}
      const [label,action,ic,shortcut]=row;
      const b=doc.createElement('button');b.role='menuitem';
      b.innerHTML=`<span class="micon">${ic?icon(ic,14):''}</span><span>${esc(label)}</span><kbd>${esc(shortcut)}</kbd>`;
      b.onclick=()=>{popup.hidden=true;action?.();};popup.append(b);
    }
    popup.hidden=false;
    const rect=anchor.getBoundingClientRect?.();
    popup.style.left=clamp(rect?.left??anchor.clientX,4,view.innerWidth-popup.offsetWidth-6)+'px';
    popup.style.top=clamp(rect?.bottom??anchor.clientY,4,view.innerHeight-popup.offsetHeight-6)+'px';
  }
  modal(title,body,buttons=''){
    const dialog=$('#modal');
    dialog.innerHTML=`<nav class="dialog-head"><strong>${esc(title)}</strong>${btn('dismiss','close','关闭','','push')}</nav><div class="dialog-body scroll">${body}</div>${buttons?'<div class="dialog-actions">'+buttons+'</div>':''}`;
    if(!dialog.open)dialog.showModal();
  }
  menu(name,a){
    const d=this.docks;
    const layoutMenu=[...Object.keys(titles).map(id=>[titles[id],()=>d.show(id),id]),
      null,['恢复默认布局',()=>this.op('resetLayout'),'reset'],['找回独立窗口',()=>{for(const id of [...d.layout.floating])d.move(id,d.home(id));},'float']];
    const act=id=>()=>this.action(id,a);
    const menu={
      文件:[['打开工程…',act('open'),'folder','Ctrl+O'],['打开场景…',act('scenes'),'scene','Ctrl+Shift+O'],['检查资源更新…',act('resources'),'reset','Ctrl+Shift+U'],['保存到工程…',act('save'),'save','Ctrl+S'],['文件位置…',act('settings'),'gear'],null,['关闭工作台',act('quit'),'close']],
      编辑:[['撤销',act('undo'),'undo','Ctrl+Z'],['重做',act('redo'),'redo','Ctrl+Y'],null,['快捷键…',act('shortcuts'),'gear'],['放弃临时修改',act('discard'),'reset']],
      视图:layoutMenu,
      运行:[[this.player.host.surface==='window'?'在 '+this.player.host.label+' 窗口试玩':'播放',act('play'),'play','F5'],['暂停',act('pause'),'pause','F6'],['单步',act('step'),'step','F7'],['停止',act('stop'),'stop','Shift+F5'],['重播修改前的输入',act('replay'),'loop'],null,
        ...(this.player.supports('previewLimit')?[['预览帧率…',act('preview'),'clock']]:[]),['标记这一帧',act('freeze'),'feedback','F8']],
      帮助:[['操作速查',act('help'),'info','?'],['协作会话',act('session'),'link'],['本次性能',act('timings'),'clock']]
    };
    if(this.state.dimension==='3d')menu.编辑.splice(3,0,['添加场景对象',act('catalog'),'plus'],
      ['原位复制',act('duplicate'),'duplicate','Ctrl+D'],['阵列…',act('array'),'layers','Ctrl+Shift+D'],
      ['编组',act('group'),'layers','Ctrl+G'],['解散组',act('ungroup'),'layers','Ctrl+Shift+G'],
      ['表面散布…',act('scatter'),'grid'],
      ['移除所选…',act('remove'),'trash','Delete'],null,['场景分区…',act('partition'),'globe'],
      ['地形…',act('terrain'),'scene'],...(canSculpt(this)?[['雕刻地形…',act('sculpt'),'grid']]:[]),
      ['镜头序列…',act('sequence'),'timeline'],null);
    menu.运行.push(['输入轨道…',act('controller'),'timeline']);
    this.pop(menu[name],a);
  }
  async settings(){
    const data=await this.op('settings');
    if(!data)return;
    this.paths=data;
    this.showLocations(false);
  }
  showLocations(hidden){
    const disabled=hidden?'disabled':'';
    const rows=Object.entries(this.paths.paths).map(([key,v])=>{
      const status=v.writable?'可写':'不可写';
      const effect=v.effective==='next-launch'?'重启生效':'下次命令生效';
      let address=v.path;
      if(hidden){
        const parent={engine:'引擎目录',data:'数据根',cache:'工具缓存'}[v.source];
        address=parent?parent+' / '+v.path.split(/[\\/]/).at(-1):'已隐藏';
      }
      const active=v.pending?`<span class="location-active">
          <span class="wrap"><b>本次启动</b> ${esc(hidden?'已隐藏':v.active)}${v.activeWritable?'':'<strong class="error"> · 不可写</strong>'}</span>
          ${btn('active:'+key,'folder','打开本次启动时的目录','','',disabled)}
        </span>`:'';
      return `<div data-location="${key}">
        <div><b>${settingsNames[key]}</b><small>${origins[v.source]} · ${effect}</small></div>
        <span class="path">${active}<span class="wrap ${v.writable?'':'error'}" title="${esc(hidden?status:v.reason||status)}">${v.pending?'<b>下次启动</b> ':''}${esc(address)}<small>${status}</small></span></span>
        ${btn('path:'+key,'inspector','设置位置','','',disabled)}
        ${btn('explore:'+key,'folder',v.pending?'打开下次启动时的目录':'打开目录','','',disabled)}
        ${btn('default:'+key,'reset','恢复默认','','',v.source==='local'?disabled:'disabled')}
      </div>`;
    }).join('');
    const label=hidden?'显示完整路径':'隐藏本机路径';
    const help=hidden?'仅显示目录关系。要更改或打开目录，请先显示完整路径。':'工作台和玩家沿用各自启动时的长期数据目录。重启后使用新位置，原文件保留。';
    this.modal('设置 · 文件位置',btn('shortcuts','game','设置场景导航、飞行与编辑工具','快捷键…')+`<div class="setting-grid">${rows}</div>`,
      `<span class="muted location-hint">${help}</span>`+btn('togglePaths',hidden?'visible':'invisible',label,label));
    $('#modal [data-action="togglePaths"]').onclick=()=>{
      this.showLocations(!hidden);
      $('#modal [data-action="togglePaths"]').focus();
    };
  }
  pathDialog(key,reset){
    const row=this.paths.paths[key];
    const current=row.pending?`<p class="wrap">本次启动　${esc(row.active)}</p>`:'';
    this.modal(settingsNames[key],current+`<p class="wrap">已设位置　${esc(row.path)}</p>${reset?'':`<label class="file-input"><input id="pathInput" aria-label="新目录" value="${esc(row.path)}">${btn('browse','folder','选择目录')}</label>`}<div id="effects" aria-live="polite"></div>`,btn('settings','','取消','取消')+btn('previewPath','','查看影响','查看影响','primary'));
    const action=$('#modal [data-action="previewPath"]'),effects=$('#effects');
    const input=$('#pathInput'),browse=$('#modal [data-action="browse"]');
    let ready=false;
    const label=ok=>{
      ready=ok;
      const text=ok?'应用设置':'查看影响';
      action.textContent=action.title=text;
      action.setAttribute('aria-label',text);
    };
    const conflicts=items=>items.map(c=>{
      const reason=c.issue==='file'?'已有同名文件，无法用作目录。':'目录不可写，请检查磁盘和权限。';
      const fix=c.key===key?'请选择其他可写目录。':'请另选位置，或先单独设置此项。';
      return `<p class="wrap error"><b>${settingsNames[c.key]}</b>　${esc(c.path)}<br>${reason}${fix}</p>`;
    }).join('');
    const failed=e=>{
      const info=e.info||{};
      const message={stale_settings:'其他会话已修改位置。请返回文件位置列表，核对后再设置。',
        overlap:'此位置与需要隔离的目录重叠。请选择其他目录。',
        protected_path:'此处仍有需要保留的数据。请选择其他目录。',
        invalid_path:'请填写有效的目录。'}[info.code]||errorLabel(e);
      effects.innerHTML=info.conflicts?conflicts(info.conflicts):`<p class="wrap error">${esc(message)}</p>`;
    };
    input?.addEventListener('input',()=>{label(false);effects.replaceChildren();});
    action.onclick=async()=>{
      const args={key,revision:this.paths.revision,preview:!ready};
      if(input){args.path=input.value;input.readOnly=browse.disabled=true;}
      action.disabled=true;
      const reply=await this.op('settings.change',args,undefined,failed);
      if(!action.isConnected)return;
      if(input)input.readOnly=browse.disabled=false;
      action.disabled=false;
      if(!reply){label(false);return;}
      if(!args.preview){this.settings();return;}
      const {changes,canApply,conflicts:issues}=reply.settings;
      effects.innerHTML=conflicts(issues)+Object.entries(changes).map(([k,v])=>
        `<p class="wrap"><b>${settingsNames[k]}</b><br>${esc(v.from)} → ${esc(v.to)}</p>`).join('')+
        (canApply?`<p>${row.effective==='next-launch'?'已运行的工作台和玩家保持原位置，重新启动后生效。':'下次命令生效。'}原文件保留。</p>`:'');
      label(canApply);
    };
  }
  async open(){
    const listing=await this.op('projects');if(!listing)return;
    this.modal('打开本地工程',`<p>选择已信任的若境工程。共创试玩会使用临时存档。</p><div class="file-input"><input id="pathInput" placeholder="工程路径或游戏 ID" aria-label="工程目录">${btn('browse','folder','选择目录')}</div><h3>已有工程</h3>${listing.games.filter(g=>g.id).map(g=>`<button class="project-row" title="${esc(g.path)}" data-action="chooseProject:${esc(g.path)}">${icon('scene')} ${esc(g.title)}<span class="muted push">${esc(g.id)}</span></button>`).join('')}`,btn('dismiss','','取消','取消')+btn('openPath','','打开','打开','primary'));
  }
  async action(id,a){
    if(this.reloading)return;
    const j=id.indexOf(':'),action=j<0?id:id.slice(0,j),key=id.slice(j+1);
    const s=this.state,d=this.docks;
    if(this.player.failure&&['play','step','replay','freeze','save','mountDetails'].includes(action)){
      const arrival=s.editorArrival&&!s.dirty;
      const hint=arrival?'请检查本次入场参数，或清空后从默认入口重试。':'请修复草稿或撤销最近一次修改，再运行和保存。';
      this.modal('草稿未能通过开局预览',
        '<p>'+hint+'下方是引擎返回的错误。</p><pre class="mount-detail">'+esc(this.player.failure)+'</pre>',
        btn('dismiss','','返回草稿','返回草稿')+(arrival?btn('scenes','scene','检查入场参数','检查入场参数','primary'):''));
    }
    else if(action==='compare'){
      try{await this.review.compare.action(key);}catch(e){this.error(e);}
    }
    else if(action==='review'){
      try{await this.review.action(key,a);}catch(e){this.error(e);}
    }
    else if(action==='menu')this.menu(key,a);
    else if(action==='resources')await reviewResources(this);
    else if(action==='assetDesk')openAssets(this,j>=0?key:'');
    else if(action==='fly')this.player.observer.toggleFlight();
    else if(action==='shortcuts')await showShortcutPanel(this);
    else if(action==='layouts')this.menu('视图',a);
    else if(action==='tool'){
      if(key==='moveXZ'&&s.dimension!=='3d')return;
      if(key==='moveXZ'&&s.view.mode==='game'&&!await this.op('view',{mode:'scene'}))return;
      this.op('tool',{name:key});
    }
    else if(action==='arrange')this.player.observer.arrange(key);
    else if(['duplicate','array','scatter','redrawBrush','remove','group','ungroup','detach','reparent'].includes(action))
      await compose(this,action,action==='reparent'?a:null);
    else if(action==='solo'||action==='soloExit')this.player.observer.solo();
    else if(action==='lighting')await showLighting(this,{tab:j>=0?key:'',pin:a?.pin});
    else if(action==='fillLight')await showLighting(this,{newLamp:true});
    else if(action==='materials')await showMaterials(this,key);
    else if(action==='collision')await showCollision(this);
    else if(action==='joints')await showJoints(this);
    else if(action==='colliderLayer')await this.op('view',{colliders:!s.view.colliders,
      mode:s.view.mode==='game'?'scene':s.view.mode});
    else if(action==='motion')await showMotion(this);
    else if(action==='cloth')await showCloth(this,a?.dataset?.cloth);
    else if(action==='sequence')await showSequence(this);
    else if(action==='controller')await showController(this);
    else if(action==='only')this.select(s.selection);
    else if(action==='extractPrefab')await this.panels.catalog.extract();
    else if(action==='instanceRoot'){
      const root=s.document.instances?.[s.selection]?.root;
      if(root)await this.select(root);
    }
    else if(action==='view')this.op('view',{mode:key});
    else if(action==='space')this.op('view',{space:s.view.space==='local'?'world':'local'});
    else if(action==='returnCell')this.op('view',{frameCell:null});
    else if(['grid','snap','lightIcons','topMap','clearFog'].includes(action))this.op('view',{[action]:!s.view[action]});
    else if(action==='find')this.panels.tree.focus();
    else if(action==='sceneOptions')this.player.observer.options(a);
    else if(action==='bookmarks')this.player.observer.bookmarks();
    else if(action==='focus'||action==='projection'){
      if(s.view.mode==='game')await this.op('view',{mode:'scene'});
      this.player.observer[action]();
    }
    else if(action==='save')this.saveDialog();
    else if(action==='expand')d.maximize();
    else if(action==='panelMenu'&&titles[key])this.pop(d.menu(key),a);
    else if(action==='root')this.op('select',{id:''});
    else if(action==='restore')this.op('edit',{path:key,restore:true});
    else if(action==='undo'||action==='redo')this.op(action);
    else if(action==='discard'||action==='quit'){
      const run=async()=>{
        if(action==='discard')await this.op('discard');
        else {this.closed=true;this.shutdown();await this.op('close');this.busy('本机会话已关闭',true);}
      };
      if(!s.dirty)return run();
      this.modal('有未保存的修改',action==='quit'?'关闭后，本机保留恢复记录。':'放弃当前的临时修改？',btn('dismiss','','取消','取消')+btn('confirm','','继续','继续','primary'));
      $('#modal [data-action="confirm"]').onclick=()=>{$('#modal').close();run();};
    }else if(action==='stop'&&s.dirty){
      this.modal('停止试玩','临时修改可以留在工作区继续编辑，也可以恢复到上次保存的内容。',
        btn('dismiss','','取消','取消')+btn('dropStop','','放弃修改','放弃修改')+btn('keepStop','','保留修改','保留修改','primary'));
      for(const key of ['keepStop','dropStop'])$('#modal [data-action="'+key+'"]').onclick=async()=>{
        $('#modal').close();
        if(key==='dropStop'&&!await this.op('discard'))return;
        await this.player.operate('stop');
      };
    }else if(['play','step','stop','pause','replay'].includes(action)){
      if(action==='play'&&s.view.mode==='scene')await this.op('view',{mode:'game'});
      try{await this.operate(action);this.syncSoon();}catch(e){this.error(e);}
    }else if(action==='freeze'){try{if(this.review.compare.takeover)this.review.compare.back();else await this.review.freeze();}catch(e){this.error(e);}}
    else if(action==='fold')this.panels.tree.toggle(key);
    else if(action==='unfold')this.panels.tree.toggle();
    else if(action==='eye'){
      const hidden=new Set(s.view.hidden);
      if(hidden.has(key))hidden.delete(key);else hidden.add(key);
      this.op('view',{hidden:[...hidden]});
    }else if(action==='clearLog'){this.panels.logRows=[];$('.log',this.panels.roots.get('console')).replaceChildren();}
    else if(action==='filter'){this.panels.assetType=key;this.panels.assets();}
    else if(action==='catalog')this.panels.catalog.open();
    else if(action==='asset'){
      if(s.scenes.includes(key))await this.scenes.picker(key);
      else if(/^assets\/inputs\/[^/]+\.json$/.test(key))await showController(this,key);
      else if(s.dimension==='3d'&&/^assets\/sequences\/[^/]+\.json$/.test(key))await showSequence(this,key);
      else if(s.dimension==='3d'&&key.endsWith('.look')&&this.panels.catalog.files.get(key)?.look)
        await showLighting(this,{tab:'grade',look:key});
      else if(s.dimension==='3d'&&key.endsWith('.irradiance')&&this.panels.catalog.files.get(key)?.irradiance)
        await showLighting(this,{tab:'ibl',irradiance:key});
      else await this.panels.preview(key);
    }
    else if(action==='assetSearch'){$('#modal').close();this.panels.tree.asset(key);}
    else if(action==='jump'){$('#modal').close();this.select(key);}
    else if(action==='collaborate'){
      const r=await this.op('collaborate',{enabled:!s.collaborate});
      if(r)this.toast(r.collaborate?'本机协作已开启。可用 studio sessions 查询。':'已关闭本机协作。');
    }
    else if(action==='scenes')await this.scenes.picker();
    else if(action==='openLive')await this.scenes.open(this.scenes.live,true);
    else if(action==='partition')await showPartition(this,j<0?null:key);
    else if(action==='terrain')await showTerrain(this,j<0?null:key);
    else if(action==='sculpt')await showTerrain(this,null,true);
    else if(action==='openCell')await this.scenes.openCell();
    else if(action==='cellHost')await this.scenes.returnToHost();
    else if(action==='backToScene')await this.scenes.back();
    else if(action==='playEntry')await this.scenes.entry();
    else if(action==='open')this.open();
    else if(action==='browse'){
      const input=$('#pathInput'),r=await api('choose',{path:input.value});
      if(r.path){input.value=r.path;input.dispatchEvent(new Event('input'));}
    }else if(action==='chooseProject')$('#pathInput').value=key;
    else if(action==='openPath'){
      const project=$('#pathInput').value.trim();if(!project)return;
      $('#modal').close();this.busy('正在构建 '+project+' …');
      try{await this.op('open',{project});}finally{this.busy();}
    }else if(action==='settings')this.settings();
    else if(action==='explore'||action==='active')this.op('settings.open',{key,active:action==='active',revision:this.paths.revision});
    else if(action==='path'||action==='default')this.pathDialog(key,action==='default');
    else if(action==='dismiss')$('#modal').close();
    else if(action==='session')this.modal('本机协作',`<div class="kv"><span>工程</span><span>${esc(s.path)}</span><span>副本</span><code>${s.copy}</code><span>会话</span><code>${s.session}</code><span>修订号</span><code>${s.revision}</code></div><p>${s.collaborate?'使用 CLI 查询本机会话。':'在顶部开启本机协作后，CLI 才能访问此会话。'}</p><pre>python ifscape.py studio state --session ${s.session} --json</pre>`);
    else if(action==='preview')this.preview.open();
    else if(action==='timings'){
      const rows=Object.values(timings()).map(row=>`<tr><td>${row.name}</td><td>${row.count}</td><td>${row.lastMs}</td><td>${row.medianMs}</td><td>${row.slowMs}</td></tr>`);
      this.modal('本次性能 · 毫秒',`<p id="previewLine"></p><table class="timing"><thead><tr><th>操作</th><th>次数</th><th>最近</th><th>中位</th><th>最慢</th></tr></thead><tbody>${rows.join('')}</tbody></table><p class="muted">各项取最近 120 次。工作区数据从页面载入算起，不含编译。步进计时到画面提交，播放时一次可能推进多个模拟步。</p>`);
      this.preview.render();
    }
    else if(action==='help')this.help();
  }
  async saveDialog(){
    const s=this.state;
    await this.mounting;
    if(s.content!==this.state.content||s.stamp!==this.state.stamp)return;
    if(this.player.failure){this.action('mountDetails');return;}
    if(!s.dirty){this.toast('没有未保存的修改。');return;}
    if(!this.player.native||this.player.playing)await this.player.operate('pause');
    const rows=s.changes.map(x=>{
      if(x.path==='/partition')return partitionChanges(x);
      if(/^\/entities\/[^/]+$/.test(x.path)){
        const adding=x.before===null,row=adding?x.value:x.before,tag=adding?'ins':'del';
        return `<details class="save-row entity-change">
          <summary><${tag}>${adding?'新增':'移除'}</${tag}> <strong>${esc(row.id)}</strong>
          <span class="muted">${esc(row.prefab||row.mesh?.model||x.file)}</span></summary>
          <b>${esc(x.file)}</b> <code>${esc(x.path)}</code><pre>${esc(JSON.stringify(row,null,2))}</pre></details>`;
      }
      return `<div class="save-row"><b>${esc(x.file)}</b><code>${esc(x.path)}</code><div><del>${esc(JSON.stringify(x.before))}</del> → <ins>${esc(JSON.stringify(x.value))}</ins></div></div>`;
    }).join('');
    this.modal('保存到工程 · '+s.changes.length+' 项修改',rows+'<p class="hint">只写回上面的源值。保存前会核对磁盘版本，原文件留在个人设置目录的 history 中。</p><p id="saveError" class="error"></p>',
      btn('dismiss','','取消','取消')+btn('confirmSave','save','确认保存','确认保存','primary'));
    $('#modal [data-action="confirmSave"]').onclick=async e=>{
      const button=e.currentTarget;button.disabled=true;
      // A fast confirm after redo can beat the next periodic publication
      // of a successful preview, including with the embedded player.
      await this.sync(true);
      const result=await this.op('save',{stamp:s.stamp,content:s.content},s.revision);
      if(result){
        $('#modal').close();this.toast('已保存 '+s.changes.length+' 项修改。');this.log('保存成功 · '+result.saved.after.slice(0,12));
      }else if($('#saveError')){
        $('#saveError').textContent=this.lastError||'无法保存。工作区草稿仍保留。';button.disabled=false;
        if(this.lastFailure?.info?.code==='source_conflict'&&!this.review.active){
          $('#saveError').insertAdjacentHTML('beforeend',btn('resolveConflict','reset','检查资源更新','检查资源更新'));
          $('[data-action="resolveConflict"]').onclick=()=>{$('#modal').close();reviewResources(this);};
        }
      }
    };
  }
  select(id,toggle=false){
    if(this.scenes.live!==this.state.scene)return this.scenes.ready().then(ok=>ok&&this.select(id,toggle));
    if(toggle&&!this.scenes.foreign&&this.state.dimension==='3d'&&id&&Object.hasOwn(this.state.document.values.entities,id)){
      const ids=new Set(this.state.selectedIds.filter(key=>Object.hasOwn(this.state.document.values.entities,key)));
      if(ids.has(id))ids.delete(id);else ids.add(id);
      return this.selectMany([...ids]);
    }
    return this.op('select',{id}).then(()=>this.docks.show('inspector'));
  }
  selectMany(ids){
    return this.op('select',{ids},this.state.revision).then(ok=>{if(ok)this.docks.show('inspector');});
  }
  syncSoon(){this.fresh=true;}
  help(){
    const show=id=>esc(formatKey(this.bindings[id]));
    const toolKeys=Object.keys(labels).map(id=>show('tool:'+id)).join(' / ');
    this.modal('若境 Studio · 操作速查',`<div class="kv">
      ${this.player.host.surface==='window'?'<span>'+esc(this.player.host.label)+' 试玩</span><span>F5 打开独立游戏窗口。游戏窗口接收键鼠与手柄。在游戏中按 F8 打开反馈面板，或回工作台按 F8 标记和回看。F6 取回当前画面。</span>':''}
      <span>自由飞行</span><span>3D 场景按 ${show('fly')} 或点击「飞行」。${esc(flightHint(this.bindings))}</span>
      ${this.bindings.holdFly?'<span>按住飞行</span><span>'+show('holdFly')+' 转向，松开退出</span>':''}
      <span>环绕 / 平移</span><span>${show('orbit')} / ${show('pan')}，也可按住 ${show('panKey')} 拖动左键平移。滚轮缩放。</span>
      <span>${toolKeys}</span><span>平移 / 移动 / 旋转 / 缩放</span>
      <span>等高拖动 · ${show('tool:moveXZ')}</span><span>直接抓住模型拖动，保持世界高度。多选一起移动，Ctrl 按 0.25 米吸附。按 Esc 取消。接近地平线时请换用俯视镜头。</span>
      <span>三维多选</span><span>Shift 单击加选或移出，向右拖框按中心加入，向左按相交加入。Ctrl + Shift 拖框移出。拖动彩色方块沿平面移动。</span>
      <span>查找与隔离</span><span>Ctrl + F 搜索对象或资源。↑ ↓ 浏览，Enter 聚焦，Ctrl + Enter 选中所有匹配的三维场景对象。检查器可隔离所选，场景视口按 Esc 退出。</span>
      <span>布景</span><span>检查器中可按主对象对齐，或点「贴放」后点击另一个模型的表面。按 Esc 取消。</span>
      <span>添加对象</span><span>从资源面板拖到场景，或从文件管理器拖入 GLB 并确认导入。放置中按 F 适配画面，再按恢复。Shift 单击可连续放置，Enter 提交，Esc 取消。</span>
      <span>Ctrl + D / Delete</span><span>原位复制 / 移除所选对象及子层级。Ctrl + Shift + D 预览复制阵列。</span>
      <span>Ctrl + G / Ctrl + Shift + G</span><span>编组 / 解散组。层级中拖到另一对象可挂接，拖到场景名可移至根。</span>
      <span>镜头与光照</span><span>在暂停的游戏上试光、对比和构图。选中场景灯光还可调整该灯。应用到草稿后可一次撤销。</span>
      <span>试调材质</span><span>点击物体后在检查器打开材质，Alt 单击可在预览中选取材质。播放画面下方的动态预览可检查摆动和纹理流动。</span>
      <span>${show('focus')} / ${show('grid')} / ${show('projection')}</span><span>聚焦 / 网格 / 正交与透视</span>
      <span>F5 / F6</span><span>运行 / 暂停</span><span>F7 / F8</span><span>前进一帧 / 标记当前帧</span><span>Shift + F5</span><span>停止</span><span>Shift + 空格</span><span>最大化视口</span>
      <span>Ctrl + Shift + U</span><span>检查外部资源更新，试载并重播游戏输入。</span>
      <span>Ctrl + Z / Y</span><span>撤销 / 重做</span><span>Ctrl + S</span><span>检查差异并保存</span><span>面板</span><span>拖动标签停靠，右键拆到独立窗口</span></div>
      <p>单击游戏视口接管键鼠，切出自动释放。按键仅作用于当前模式。</p>`,btn('shortcuts','gear','修改快捷键','修改快捷键'));
  }
  wire(doc){
    const sound=()=>{if(!this.closed)this.mix.unlock();};
    doc.addEventListener('pointerdown',sound,true);
    doc.addEventListener('keydown',sound,true);
    const popup=$('#popup',doc);
    doc.defaultView.addEventListener('blur',()=>popup.hidden=true);
    doc.addEventListener('pointerdown',e=>{if(!e.target.closest('#popup'))popup.hidden=true;});
    doc.addEventListener('click',e=>{
      const action=e.target.closest('[data-action]'),tab=e.target.closest('[data-tab]'),row=e.target.closest('[data-node]');
      if(action){this.action(action.dataset.action,action);return;}
      if(tab)this.docks.show(tab.dataset.tab);
      else if(row)this.select(row.dataset.node,e.shiftKey);
    });
    doc.addEventListener('contextmenu',e=>{
      const tab=e.target.closest('[data-tab]'),row=e.target.closest('[data-node]');
      if(!tab&&!row)return;
      e.preventDefault();
      if(tab)this.pop(this.docks.menu(tab.dataset.tab),e);
      if(row){
        const key=row.dataset.node,rows=[['检查对象',()=>this.select(key),'inspector'],['切换可见性',()=>this.action('eye:'+key),'visible']];
        const run=action=>async()=>{
          if(!this.state.selectedIds.includes(key))await this.select(key);
          if(this.state.selectedIds.includes(key))this.action(action);
        };
        if(!this.scenes.foreign&&this.state.dimension==='3d'&&Object.hasOwn(this.state.document.values.entities,key)&&!this.review.active){
          const s=this.state,obj=s.document.values.entities[key];
          if(!s.document.instances?.[key]?.path){
            if(s.selectedIds.length&&!s.selectedIds.includes(key))rows.push(['把所选挂到此处',()=>
              this.action('reparent',{ids:s.selectedIds,parent:key,revision:s.revision,copy:s.copy}),'link']);
            if(obj.parent)rows.push(['移至场景根',run('detach'),'scene']);
            rows.push(['编组',run('group'),'layers','Ctrl+G']);
            if(!obj.mesh&&!obj.prefab&&!obj.light&&!obj.probe&&!obj.body3d&&row.querySelector('.fold:not(:disabled)'))
              rows.push(['解散组',run('ungroup'),'layers','Ctrl+Shift+G']);
          }
          rows.push(null,['原位复制',run('duplicate'),'duplicate','Ctrl+D'],['阵列…',run('array'),'layers'],
            ['表面散布…',run('scatter'),'grid'],
            ['移除…',run('remove'),'trash','Delete']);
        }
        this.pop(rows,e);
      }
    });
    doc.addEventListener('keydown',e=>{
      if(this.reloading)return;
      if(!e.isComposing&&(e.ctrlKey||e.metaKey)&&e.code==='KeyS'){
        e.preventDefault();
        if(this.state&&!$('#modal').open){e.target.blur?.();this.queue.then(()=>this.saveDialog());}
        return;
      }
      if(e.target.closest('input,textarea,select')&&/^F[5678]$/.test(e.code))e.preventDefault();
      if(e.isComposing||e.repeat||!this.state||e.target.closest('input,textarea,select,[contenteditable=true]'))return;
      if(e.key==='Escape'&&!popup.hidden){popup.hidden=true;return;}
      if($('#modal').open)return;
      if(this.review.keys(e))return;
      let action;
      if(this.state.dimension==='3d'&&!this.review.active&&!e.target.closest('#game,#candidate')&&!e.altKey){
        if((e.ctrlKey||e.metaKey)&&e.code==='KeyD')action=e.shiftKey?'array':'duplicate';
        if((e.ctrlKey||e.metaKey)&&e.code==='KeyG')action=e.shiftKey?'ungroup':'group';
        if(e.code==='Delete'&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey)action='remove';
      }
      if(action){e.preventDefault();this.action(action);return;}
      if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.code==='KeyU')action='resources';
      else if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.code==='KeyO')action='scenes';
      else if(e.ctrlKey||e.metaKey)action=({KeyZ:e.shiftKey?'redo':'undo',KeyY:'redo',KeyO:'open',KeyF:'find'})[e.code];
      else if(!e.altKey){
        action=e.shiftKey?({F5:'stop',Space:'expand',Slash:'help'})[e.code]:
          ({F5:'play',F6:'pause',F7:'step',F8:'freeze'})[e.code];
        if(!action&&!this.review.marking&&!this.review.compare.active&&!e.target.closest('#game,#candidate'))
          action=editAction(this.bindings,e);
      }
      if(action){e.preventDefault();this.action(action);}
      if(e.target.dataset.node&&e.key==='Enter')this.select(e.target.dataset.node,e.shiftKey);
    });
  }
}
try{
  const initial=await api('bootstrap');
  const app=new Workbench(initial);
  app.start(initial);
}catch(error){
  const message=document.createElement('p');
  message.textContent='无法载入工程 · '+errorLabel(error);
  document.body.replaceChildren(message);
}
