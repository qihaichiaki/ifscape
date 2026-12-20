import {$,$$,esc,ptr,icon,clamp} from './ui.js';
import {add,sub,dist,rad,navigateCamera} from './geometry.js';
import {Trial,showTrial} from './trial.js';
import {hz,windowLimit,motionFields,sample,measure,targetFor} from './motion-data.js';
import {MotionView,letter} from './motion-view.js';
import {showPanel,updatePanel,bindPanel} from './motion-panel.js';
import {MotionTake} from './motion-take.js';
import {previewProp} from './motion-prop.js';
import {placeGrip} from './motion-grip.js';

const matches=(a,b)=>typeof a==='number'?Math.fround(a)===Math.fround(b):a===b;
const changes=(source,values)=>Object.keys(values).filter(k=>!matches(source[k],values[k]));

function hierarchy(nodes){
  const children=nodes.map(()=>[]),roots=[];
  for(const [i,[parent]] of nodes.entries())if(parent!==-2)(parent<0?roots:children[parent]).push(i);
  const stack=roots.reverse().map(index=>({index,level:0})),tree=[];
  while(stack.length){
    const item=stack.pop();
    tree.push(item);
    for(const index of children[item.index].reverse())stack.push({index,level:item.level+1});
  }
  return tree;
}

function initialSockets({nodes,nodeLabels}){
  // Prefer a named extremity and its parent. No assumptions about any
  // particular exporter, joint order or character are required.
  let tip=-1;
  for(const term of [/(^|[._: -])(tip|end|edge)([._: -]|$)|尖端|刀尖|剑尖/i,/hand|grip|socket|palm|手腕/i,/./]){
    tip=nodes.findIndex(([parent,key])=>parent>=0&&term.test(key.startsWith('#')?nodeLabels?.[key]||key:key));
    if(tip>=0)break;
  }
  if(tip<0)tip=nodes.findIndex(([,name])=>name);
  if(tip<0)return [];
  let root=nodes[tip][0];
  while(root>=0&&!nodes[root][1])root=nodes[root][0];
  return (root<0?[tip]:[root,tip]).map(index=>({node:nodes[index][1],offset:[0,0,0]}));
}

export function showMotion(app,options={}){return showTrial(app,Motion,options);}

class Motion extends Trial{
  static liveInspection=true;
  static reviewInspection=true;
  title='动作与挂点';
  aimHint='Alt 单击挂点';
  canFrame=true;
  tabs=[['clips','动作试调'],['bones','骨架与挂点'],['query','取样数据']];
  guides={skeleton:false,trail:true,radius:false};
  graph='speed';
  static async prepare(app,options){
    const target=targetFor(app,options.model?{model:options.model}:{id:app.state.selection});
    const {motion}=await sample(app.player.api,target,{info:true});
    return {...options,target,meta:motion};
  }
  constructor(app,{model,request,target,meta,opening,returnMotion}){
    super(app);
    this.target=target;
    this.isolated=request;
    this.opening=opening;
    this.returnMotion=returnMotion;
    this.id=request?'subject':this.target.id;
    this.meta=meta;
    this.tree=hierarchy(this.meta.nodes);
    this.limit=Math.min(windowLimit,Math.max(1,Math.floor(1500000/Math.max(1,this.meta.nodes.length))-1));
    this.beforeName=request?'绑定姿势':'现场动作';
    const entity=this.s.document.values.entities[this.id];
    if(!request&&!this.reviewClip&&this.live.scene===this.s.editorScene&&entity?.mesh?.model===this.meta.model)
      this.source=motionFields(entity.mesh);
    this.initialMode=this.source&&!changes(this.source,this.meta.pose).length?'source':'live';
    const name=request?model.split('/').at(-1):this.id;
    this.header=`<div class="motion-meta"><b class="clip" title="${esc(this.meta.model)}">${esc(name)}</b>
      <span>${this.meta.clips.length} 片段 · ${this.tree.length} 节点</span></div>`;
    this.tab=this.meta.clips.length?'clips':'bones';
    this.reset();
    if(!request)this.take=new MotionTake(this);
    if(request)this.camera=this.initialCamera=request.camera3d;
    else{
      const camera=navigateCamera({...this.camera,fov:36,ortho:false},'orbit',-146,-42,1,1,1);
      this.camera=this.initialCamera=this.player.observer.framedCamera(this.id,camera,[this.id])||camera;
      this.hidden=this.hidden.filter(k=>k!==this.id);
    }
    this.initialSource='custom';
  }
  reset(){
    this.take?.leave();
    this.propChoice=null;this.prop=null;this.props=[];this.propIssue='';
    this.showProps=false;this.propSearch='';this.propHidden=null;this.baseCamera=null;
    this.advanceFrozen=false;
    this.mode=this.initialMode;
    this.settings=this.initialSettings(this.mode);
    this.tick=0;this.end=this.duration();this.trace=null;
    this.sockets=initialSockets(this.meta);
    this.active=Math.max(0,this.sockets.length-1);
    this.guides.skeleton=this.tab==='bones';
    if(this.desk)this.syncGuides();
  }
  get held(){return this.meta.frozen&&!this.advanceFrozen&&!this.take?.run;}
  initialSettings(mode){
    const settings={...(mode==='source'?this.source:this.meta.pose)};
    if(this.isolated){
      if(this.opening?.animation||this.opening?.blendAnimation)return {...this.opening};
      settings.animation=this.meta.clips[0]?.name||'';
    }
    return settings;
  }
  resetSettings(mode,values=this.initialSettings(mode)){
    this.mode=mode;this.settings={...values};
    this.tick=0;this.setEnd(this.duration());this.fields('clips');
  }
  setCamera(camera,source,active){
    const row=this.take?.run?.rows[this.tick];
    if(row){
      if(source===undefined&&$('#lightSource').value==='follow')source='follow';
      if(source==='game'&&row.camera)camera=row.camera;
      if(source==='follow'){
        // Translation only, so direction changes do not swing the camera.
        if(!camera){camera=this.initialCamera;this.followAt=null;}
        const delta=sub(row.origin,this.followAt||this.meta.origin);
        camera={...camera,eye:add(camera.eye,delta),target:add(camera.target,delta)};
        this.followAt=row.origin;
      }
    }
    super.setCamera(camera||this.camera,source,active);
  }
  duration(){
    const m=this.settings;
    const length=(name,speed)=>this.meta.clips.find(c=>c.name===name)?.duration/(Math.abs(speed)||1)||0;
    const duration=Math.max(length(m.animation,m.speed),length(m.blendAnimation,m.blendSpeed),m.fadeSeconds,
      ...(this.meta.layers||[]).map(l=>length(l.animation,l.speed)));
    return clamp(Math.ceil((duration||1)*hz-.0001),1,this.limit);
  }
  focusCamera(){
    const cam=this.isolated?this.initialCamera:super.focusCamera()||this.initialCamera;
    if(this.take?.run&&$('#lightSource').value==='follow'){
      this.followAt=null;
      return cam;
    }
    if(!this.trace)return cam;
    const {eye,target}=cam;
    const fit=this.player.observer.fitCamera(cam,target,this.trace.points.flat());
    return {...cam,height:Math.max(fit.height,cam.height||0),far:Math.max(fit.far,cam.far),
      eye:dist(eye,target)<dist(fit.eye,target)?fit.eye:eye};
  }
  top(){
    const cam=this.camera,{target}=cam,d=dist(cam.eye,target);
    const height=cam.ortho?cam.height:2*d*Math.tan(rad(cam.fov)/2);
    const extent=this.trace?Math.max(...this.trace.values.flatMap(v=>v.reach))*2.3:0;
    this.setCamera({...cam,ortho:true,height:Math.max(height,extent),
      eye:add(target,[0,d,0]),up:[0,0,-1]});
  }
  fields(tab){showPanel(this,tab);}
  bindFields(){
    this.desk.classList.add('motion-desk');
    this.caption=$('.dialog-head strong',this.dialog);
    if(!this.source){
      this.apply.hidden=true;
      $('#modal .dialog-actions [data-action="dismiss"]').textContent='关闭';
    }
    if(this.returnMotion){
      this.apply.insertAdjacentHTML('beforebegin','<button id="returnMotion" class="primary">带回动作设置</button>');
      const done=$('#returnMotion');
      done.title='将试调的开局动作带回模型预览，不写入模型或场景';
      done.onclick=async()=>{
        this.stopClock();
        done.disabled=true;
        try{
          // Only validated settings travel back. The viewer tick is not an
          // implicit choice of initial time, even if playback was running.
          if(!await this.draw()||!this.desk.isConnected||this.stale())return;
          const settings={...this.settings};
          this.dialog.addEventListener('close',()=>this.returnMotion(settings),{once:true});
          this.dialog.close();
        }finally{done.disabled=false;}
      };
    }
    const source=$('#lightSource');
    $('option[value="custom"]',source).textContent=this.isolated?'模型取景':'自由取景';
    if(this.isolated)source.hidden=true;
    $('#trialFocus').insertAdjacentHTML('afterend',
      `<button id="motionTop" title="切换到正交俯视镜头">${icon('axis',14)}俯视</button>`);
    $('#motionTop').onclick=()=>this.top();
    const bar=$('.trial-motion',this.desk);
    bar.title='空格播放或暂停 · 方向键逐帧 · Shift 加速';
    bar.lastElementChild.remove();
    bar.insertAdjacentHTML('beforebegin',`<section class="motion-monitor">
      <div class="motion-stats">
        <span id="motionCurrent"></span><span class="push"></span>
        <button data-peak="speed"></button><button data-peak="reach"></button>
      </div>
      <canvas id="motionPlot" aria-label="挂点速度曲线，点击以查看该帧"></canvas>
    </section>`);
    $('#trialPlay').setAttribute('aria-label','播放或暂停动作');
    $('#trialPlay').insertAdjacentHTML('beforebegin',`<button id="motionPrev" title="上一帧 ←">${icon('back',13)}</button>`);
    $('#trialPlay').insertAdjacentHTML('afterend',`<button id="motionNext" title="下一帧 →">${icon('step',13)}</button>`);
    $('#trialTime').step=1;
    $('#trialTime').setAttribute('aria-label','动作预览帧');
    bar.insertAdjacentHTML('beforeend',`<select id="motionRate" aria-label="预览速度" title="只改变预览速度">
      ${[.1,.25,.5,1,1.5,2].map(n=>`<option value="${n}" ${n===1?'selected':''}>${n}×</option>`).join('')}
      </select>`);
    const info=$('.lighting-info',this.desk);
    info.insertAdjacentHTML('afterbegin',`<div class="motion-guides">
      <button data-guide="skeleton">骨架</button><button data-guide="trail">轨迹</button>
      <button data-guide="radius" title="当前挂点的水平触及距离">半径</button>
    </div>`);
    this.view=new MotionView(this);
    this.syncGuides();
    for(const b of $$('[data-guide]',this.desk))b.onclick=()=>{
      const k=b.dataset.guide;
      this.guides[k]=!this.guides[k];this.syncGuides();this.schedule();
    };
    for(const b of $$('[data-peak]',this.desk))b.onclick=()=>{
      this.stopClock();this.graph=b.dataset.peak;
      const peak=this.trace?.peaks[this.graph][this.active];
      if(peak)this.clock(peak.tick-this.trace.values[0].tick);
    };
    $('#motionCurrent').onclick=e=>{
      const item=e.target.closest('[data-track]');
      if(item){this.active=+item.dataset.track;this.fields(this.tab);}
    };
    $('#motionRate').onchange=()=>{if(this.playClock){this.stopClock();this.toggleClock();}};
    $('#motionPrev').onclick=()=>this.step(-1);
    $('#motionNext').onclick=()=>this.step(1);
    this.dialog.addEventListener('keydown',this.key=e=>{
      if(e.ctrlKey||e.altKey||e.metaKey||e.isComposing||e.target.closest('input,select,textarea'))return;
      if(e.code==='Space'&&!e.repeat){e.preventDefault();this.toggleClock();}
      if(e.code==='ArrowLeft'||e.code==='ArrowRight'){
        e.preventDefault();this.step((e.shiftKey?10:1)*(e.code==='ArrowLeft'?-1:1));
      }
    });
    bindPanel(this);
    this.clock(0);
  }
  syncGuides(){
    for(const b of $$('[data-guide]',this.desk)){
      const on=this.guides[b.dataset.guide];
      b.classList.toggle('on',on);b.setAttribute('aria-pressed',on);
    }
  }
  showSkeleton(){this.guides.skeleton=true;this.syncGuides();}
  chooseBone(index,byIndex=false){
    if(!this.sockets.length)return;
    const outfit=$('#propTools[open] #outfit[open]',this.panel);
    if(outfit){outfit.assignBone(index,byIndex);return;}
    this.sockets[this.active]={node:!byIndex&&this.meta.nodes[index][1]||'#'+index,offset:placeGrip(this.prop)};
    this.invalidate();this.fields('bones');
  }
  async pickAt(e){
    if(!this.lastPose||this.stale())return;
    if(this.frame.classList.contains('compare')){
      const rect=this.frame.getBoundingClientRect();
      if((e.clientX-rect.left)/rect.width<+$('#lightWipe input').value/100){
        this.app.toast('请在对比线右侧的试调画面选点。');return;
      }
    }
    this.showSkeleton();this.schedule();
    let skeleton=this.lastPose.skeleton;
    if(!skeleton)try{
      skeleton=(await sample(this.take?.run?.endpoint||this.player.api,this.target,{
        settings:this.lastPose.pose,skeleton:true
      })).motion.skeleton;
    }catch(error){this.app.error(error);return;}
    if(!this.desk.isConnected||this.stale())return;
    const index=this.view.nearest(e,skeleton);
    if(index===undefined){this.app.toast('请靠近骨骼节点再试。');return;}
    this.chooseBone(index);
  }
  setEnd(end){this.end=clamp(Math.round(end),1,this.limit);this.trace=null;this.clock(this.tick);}
  invalidate(){
    if(this.take?.run){
      this.take.leave();this.app.toast('挂点已变动，请在「实战」重新取样。');
    }
    this.trace=null;this.schedule();
  }
  step(delta){this.stopClock();this.clock(this.tick+delta);}
  clock(value){
    this.tick=this.held?0:clamp(Math.round(value),0,this.end);
    const take=this.take?.run,absolute=take?take.start+this.tick:this.tick;
    const source=$('#lightSource').value;
    if(take&&['game','follow'].includes(source))this.setCamera(this.camera,source);
    const label=take?'实战 T'+absolute+(take.rows[this.tick].frozen?' · 冻结':''):
      this.held?'现场冻结':'预览 +'+this.tick+' 帧';
    this.caption.textContent=this.title+'　·　'+(this.isolated?'独立模型':'现场 T'+this.player.ticks)+'　·　'+label;
    const slider=$('#trialTime');
    slider.max=this.end;slider.value=this.tick;
    for(const el of $$('#motionPrev,#motionNext,#trialTime,#trialPlay',this.desk))el.disabled=!!this.held;
    $('#trialTimeValue').textContent=take?'T'+absolute+' / '+take.end:
      `${this.tick} / ${this.end}　${(this.tick/hz).toFixed(3)} s`;
    this.schedule();
  }
  toggleClock(){
    if(this.held)return;
    if(this.playClock){this.stopClock();this.schedule();return;}
    if(this.tick>=this.end)this.clock(0);
    const now=performance.now(),start=this.tick,rate=Number($('#motionRate').value);
    const run=time=>{
      if(!this.dialog.open||!this.desk.isConnected){this.stopClock();return;}
      const raw=start+Math.floor(Math.max(0,time-now)*hz*rate/1000);
      if(raw>this.end&&(!this.settings.loop||this.take?.run)){this.stopClock();this.clock(this.end);return;}
      const tick=raw>this.end?raw%this.end:raw;
      if(this.tick!==tick)this.clock(tick);
      this.playClock=requestAnimationFrame(run);
    };
    this.playClock=requestAnimationFrame(run);
    $('#trialPlay').innerHTML=icon('pause',14);
    $('#trialPlay').setAttribute('aria-pressed','true');
  }
  baseRequest(){
    if(this.isolated)return {...this.isolated,camera3d:this.camera};
    const request=super.baseRequest();
    if(this.propHidden&&!this.take?.run)request.hidden=this.propHidden;
    return request;
  }
  proposal(){
    if(this.take?.run){
      const motion={id:this.id,sockets:this.sockets,skeleton:this.guides.skeleton};
      return {request:{...this.baseRequest(),motion},changes:[],
        hint:'原输入实战轨迹 · 只读 · 第 '+this.live.generation+' 次载入 · 挂点按主模型测量'};
    }
    const editable=this.source&&this.mode==='source';
    const edits=editable?changes(this.source,this.settings).map(key=>({
      file:this.s.editorScene,path:'/entities/'+ptr(this.id)+'/mesh/'+key,value:this.settings[key]
    })):[];
    const hint=this.isolated?'独立模型 · 不写入资源':this.held?'现场冻结 · 如需推进，请在「动作试调」单独启用预览':
      (editable?'开局动作 · 会重载草稿':'现场动作 · 只读')+' · 固定实体位置和朝向 · 主模型';
    const motion={id:this.id,primary:true,settings:this.settings,sockets:this.sockets,tick:this.tick,advanceFrozen:this.advanceFrozen,
      skeleton:this.guides.skeleton};
    if(!this.trace&&this.sockets.length&&!this.view?.grip.drag)motion.range={start:0,end:this.end};
    if(this.prop&&(motion.skeleton||this.gripTool||this.pickingGrip))motion.nodeFrames=[this.sockets[this.active].node];
    const request={...this.baseRequest(),motion};
    previewProp(this,request);
    const count=this.props.length+(this.prop?1:0);
    return {request,changes:edits,hint:count?'正在试挂 '+count+' 件 · 仅在「骨架与挂点」中提交道具':hint};
  }
  async render(request,canvas){
    const {tick}=this,take=this.take?.run;
    const result=take&&canvas===this.after?
      await take.draw(tick,request,canvas):await super.render(request,canvas);
    if(canvas!==this.after||!this.desk.isConnected||tick!==this.tick||take!==this.take?.run)return result;
    const pose=this.lastPose=result.motion;
    if(pose.samples){
      this.trace={points:pose.samples,...measure(pose.samples,pose.origin,0)};
    }
    this.view.draw(pose);
    this.readout();
    updatePanel(this,pose);
    return result;
  }
  readout(){
    $('.motion-monitor',this.desk).hidden=!this.trace;
    if(!this.trace)return;
    const {values,peaks}=this.trace,now=values[this.tick],k=this.active;
    const speed=now.speed[k]===null?'—':now.speed[k].toFixed(2);
    const buttons=this.sockets.map(({node},i)=>`<button data-track="${i}" class="${k===i?'on':''}" title="${esc(node)}">
        <b>${letter(i)}</b><span class="clip">${esc(node)}</span></button>`).join('');
    $('#motionCurrent').innerHTML=buttons+`<span class="mono">${speed} m/s　${now.reach[k].toFixed(2)} m</span>`+
      (now.span===null?'':`<span class="motion-span">间距 ${now.span.toFixed(2)} m</span>`);
    for(const b of $$('[data-peak]',this.desk)){
      const key=b.dataset.peak,p=peaks[key][k],speed=key==='speed';
      b.textContent=p?`${speed?'峰速':'最远'} ${p.value.toFixed(2)} ${speed?'m/s':'m'} · T${p.tick}`:'—';
      b.title='绘制 '+letter(k)+(speed?' 速度':' 水平距离')+' 并定位最大值';
      b.classList.toggle('on',key===this.graph);
    }
  }
  close(){
    this.take?.close();
    this.dialog.removeEventListener('keydown',this.key);
    this.view?.close();super.close();
  }
}
