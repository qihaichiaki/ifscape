// Non-destructive placement at one frozen pose. The pivot may be any point
// on the prop, but the only values written back are its ordinary local TRS.
import {$,$$,num,errorLabel} from './ui.js';
import {add,sub,mul,dot,cross,len,unit,units,mm,world,deg,rad,rotation,combine,inverseVec,round} from './geometry.js';
import {handleMove,handleAngle,turn} from './staging.js';

const zero=[0,0,0];
const gripVector=({rotation:r,grip,scale})=>grip?combine(rotation(r),grip.map((x,i)=>x*scale[i])):zero;
const localPivot=(prop,slot)=>add(slot.offset,gripVector(prop));
export const placeGrip=prop=>prop?.grip?mul(gripVector(prop),-1):[0,0,0];
const slotOf=t=>t.sockets[t.active];
const enabled=t=>t.prop&&t.tab==='bones'&&$('#propTools[open]',t.panel)&&!$('#outfit[open]',t.panel);
export const pickingActor=t=>enabled(t)&&t.pickingGrip==='actor';
const snapshot=(prop,slot)=>({slot,node:slot.node,position:[...slot.offset],rotation:[...prop.rotation],
  scale:[...prop.scale],grip:prop.grip});
function restore(prop,previous){
  const {slot,position,rotation,scale,grip}=previous;
  slot.offset=position;Object.assign(prop,{rotation,scale,grip});
}

export const gripPanel=()=>`<div class="grip-tools">
  <button data-grip-tool="move">移动</button><button data-grip-tool="rotate">旋转</button>
  <select id="gripSpace" aria-label="操纵轴空间"><option value="joint">挂点轴</option>
    <option value="item">道具轴</option><option value="world">世界轴</option></select>
  <button id="gripPick" title="在当前道具上点选握持位置">选握点</button></div>
  <div id="gripActions"><button id="gripAlign" title="将握点移到骨骼原点">贴骨骼</button>
    <button id="gripSurface" title="点选角色手掌等位置，将握点移到该处">贴表面</button>
    <button id="gripClear" title="仅将操作轴心移回道具原点">用原点</button>
    <button id="gripUndo" title="撤回上次微调">撤回</button></div>
  <code id="gripPosition" class="mono" hidden></code>
  <p class="hint" id="gripHint"></p>`;

function refresh(t){
  if(!$('#gripHint',t.panel)||!t.prop)return;
  const prop=t.prop,holding=prop.grip,slot=slotOf(t);
  for(const b of $$('[data-grip-tool],#gripPick,#gripSurface',t.panel)){
    const on=b.dataset.gripTool?b.dataset.gripTool===t.gripTool&&!t.pickingGrip:
      t.pickingGrip===(b.id==='gripSurface'?'actor':'item');
    b.classList.toggle('on',!!on);b.setAttribute('aria-pressed',!!on);
  }
  $('#gripSpace').value=t.gripSpace||'joint';
  $('#gripSurface').hidden=$('#gripAlign').hidden=$('#gripClear').hidden=!holding;
  $('#gripUndo').hidden=prop.previous?.slot!==slot||prop.previous.node!==slot.node;
  $('#gripActions').hidden=!holding&&$('#gripUndo').hidden;
  gripInfo(t);
  $('#gripHint').textContent=t.pickingGrip==='actor'?'道具暂时隐藏，点角色表面放置握点。Esc 取消。':
    t.pickingGrip?'点当前道具表面设置轴心，Esc 取消。':
    t.gripTool?(t.gripTool==='rotate'?'围绕'+(holding?'握点':'原点')+'旋转 · Ctrl 吸附 5°':'拖箭头、平面或中心移动 · Ctrl 吸附 1 cm')+' · 数值为挂点局部。':
    '上方调偏移，下方调局部旋转 (°) 和缩放。';
}
export function gripInfo(t){
  const prop=t.prop,slot=slotOf(t),holding=prop?.grip,info=$('#gripPosition',t.panel);
  if(!info)return;
  info.hidden=!holding;
  if(holding)info.textContent='道具握点 '+JSON.stringify(round(prop.grip))+
    '\n挂点偏移 '+JSON.stringify(round(localPivot(prop,slot)));
}
function update(t){
  const slot=slotOf(t);
  for(const input of $$('[data-offset]',t.panel))input.value=num(slot.offset[+input.dataset.offset]);
  for(const input of $$('[data-prop]',t.panel))input.value=t.prop[input.dataset.prop][+input.dataset.axis];
  // Keep the plot and camera stable during a gesture. Resample the
  // full trajectory once, when the handle is released or cancelled.
  if(t.view.grip.drag){gripInfo(t);t.schedule();}
  else{refresh(t);t.invalidate();}
}

export function bindGrip(t){
  t.pickingGrip=false;
  if(!t.prop)return;
  const cancel=()=>{if(t.pickingGrip){t.pickingGrip=false;refresh(t);t.schedule();}};
  const tools=$('#propTools',t.panel),recipe=$('#outfit',t.panel);
  tools.addEventListener('toggle',()=>{if(tools.isConnected&&!tools.open)cancel();});
  recipe.addEventListener('toggle',()=>{if(recipe.isConnected&&recipe.open)cancel();});
  for(const b of $$('[data-grip-tool]',t.panel))b.onclick=()=>{
    t.stopClock();t.pickingGrip=false;
    t.gripTool=t.gripTool===b.dataset.gripTool?null:b.dataset.gripTool;
    refresh(t);t.schedule();
  };
  $('#gripSpace').onchange=e=>{
    t.stopClock();t.gripSpace=e.target.value;t.gripTool||='move';refresh(t);t.schedule();
  };
  for(const [key,mode] of [['#gripPick','item'],['#gripSurface','actor']])$(key).onclick=()=>{
    t.stopClock();t.pickingGrip=t.pickingGrip===mode?false:mode;refresh(t);t.schedule();
  };
  for(const id of ['gripAlign','gripClear','gripUndo'])$('#'+id).onclick=()=>{
    t.stopClock();t.pickingGrip=false;
    const prop=t.prop,slot=slotOf(t);
    if(id==='gripUndo'){
      restore(prop,prop.previous);prop.previous=null;
    }else{
      prop.previous=snapshot(prop,slot);
      if(id==='gripClear')prop.grip=null;
      else slot.offset=placeGrip(prop);
    }
    update(t);
  };
  refresh(t);
}

export function editProp(t,key,i,value){
  const prop=t.prop,slot=slotOf(t),pivot=localPivot(prop,slot);
  prop[key][i]=value;
  if(!prop.grip){t.schedule();return;}
  slot.offset=sub(pivot,gripVector(prop));
  for(const input of $$('[data-offset]',t.panel))input.value=num(slot.offset[+input.dataset.offset]);
  t.invalidate();
}

function basis(columns){
  const axes=columns.slice(0,3),orientation=axes.map(unit);
  const volume=dot(orientation[0],cross(orientation[1],orientation[2]));
  const uniform=Math.abs(volume-1)<1e-6&&axes.every(v=>Math.abs(len(v)/len(axes[0])-1)<1e-5);
  return {axes,orientation,origin:columns[3],uniform};
}

export class MotionGrip{
  constructor(t,g){
    this.t=t;this.g=g;
    const frame=t.frame,stop=new AbortController();
    this.stop=stop;
    const listen=(target,key,fn)=>target.addEventListener(key,fn,{capture:true,signal:stop.signal,passive:false});
    listen(frame,'pointerdown',e=>this.start(e));
    listen(frame,'pointermove',e=>this.move(e));
    listen(frame,'pointerup',e=>{if(this.drag?.id===e.pointerId)this.end(true);});
    for(const key of ['lostpointercapture','pointercancel'])listen(frame,key,()=>this.end(false));
    listen(window,'blur',()=>this.end(false));
    listen(frame,'wheel',e=>{if(this.drag){e.preventDefault();e.stopImmediatePropagation();}});
    listen(t.dialog,'keydown',e=>{
      if(!this.drag&&!(e.key==='Escape'&&enabled(t)&&t.pickingGrip))return;
      e.preventDefault();e.stopImmediatePropagation();
      if(e.key==='Escape'){
        this.end(false);t.pickingGrip=false;refresh(t);t.schedule();
      }
    });
  }
  close(){this.stop.abort();}
  draw(pose){
    const {t,g}=this;
    g.handles=[];g.pivot=null;
    if(!enabled(t)||!t.gripTool||t.pickingGrip)return;
    const slot=slotOf(t),frame=pose.nodeFrames?.[slot.node];
    if(!frame)return;
    const parent=basis(frame),space=t.gripSpace||'joint';
    if(!parent.uniform&&(space!=='world'||t.gripTool!=='move')){
      $('#gripHint').textContent='骨骼存在镜像、剪切或非等比缩放。可用世界轴移动，旋转请改局部数值。';return;
    }
    const tr={orientation:mm(parent.orientation,rotation(t.prop.rotation))};
    const anchor=world(parent,localPivot(t.prop,slot)),pivot=g.lens.project(anchor);
    if(!pivot)return;
    const directions=space==='world'?units:space==='item'?tr.orientation:parent.orientation;
    g.pivot={pivot,anchor,tr,parent,slot,prop:t.prop};
    if(t.prop.grip){
      g.line(parent.origin,anchor,'#ffdc78',1.4);
      g.dot(g.lens.project(parent.origin),4,'#ffdc78');
    }
    g.gizmo(t.gripTool,anchor,pivot,directions);
    if(t.gripTool==='rotate')g.dot(pivot,4,'#ffdc78');
    else for(const h of g.handles)if(h.index<3){
      const tip=h.points[1];
      g.text(add(tip,mul(unit(sub(tip,pivot)),12*g.u)),'XYZ'[h.index],'#fff');
    }
  }
  point(e){
    const c=this.g.canvas,r=c.getBoundingClientRect();
    return [(e.clientX-r.left)*c.width/r.width,(e.clientY-r.top)*c.height/r.height];
  }
  async pick(point){
    const {t}=this,prop=t.prop,slot=slotOf(t),request=t.proposal().request;
    const token=this.pickToken={},tick=t.tick,camera=t.camera,local=JSON.stringify(request.additions),mode=t.pickingGrip;
    const hit=await t.player.observe({...request,point,image:false});
    if(this.pickToken!==token||!enabled(t)||mode!==t.pickingGrip||prop!==t.prop||slot!==slotOf(t)||t.stale()||!t.desk.isConnected)return;
    if(t.camera!==camera||tick!==t.tick||JSON.stringify(t.proposal().request.additions)!==local){
      throw Error('姿势或视角已变动，请重新拾取。');
    }
    if(!hit.ok)throw Error(hit.errors?.join(' ')||'无法拾取。');
    const root=prop.temp+(prop.existing?'0':''),pick=hit.pick;
    if(mode==='actor'){
      if(!pick?.surface?.world||pick.id!==t.id)throw Error('请点中当前角色的表面。可换个镜头再试。');
    }else{
      const parents=new Map(request.additions.map(row=>[row.id,row.parent]));
      let id=pick?.id;
      while(id&&id!==root&&parents.has(id))id=parents.get(id);
      if(!pick?.surface?.world||id!==root)throw Error('请点中当前试挂的道具。可旋转镜头或近看挂点。');
    }
    const parent=basis(hit.motion.nodeFrames[slot.node]);
    const relative=inverseVec(parent.axes,sub(pick.surface.world,parent.origin));
    const values=mode==='actor'?sub(relative,gripVector(prop)):
      inverseVec(rotation(prop.rotation),sub(relative,slot.offset)).map((x,i)=>x/prop.scale[i]);
    if(!values.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e9))throw Error('道具缩放无效，请先检查局部数值。');
    prop.previous=snapshot(prop,slot);
    if(mode==='actor')slot.offset=values;
    else prop.grip=values;
    t.pickingGrip=false;t.gripTool||='move';update(t);
  }
  start(e){
    const {t,g}=this;
    if(e.target.closest('#lightWipe')||e.shiftKey||e.altKey||e.button!==0||!e.isPrimary||!enabled(t))return;
    const p=this.point(e),handle=t.gripTool&&g.hit(p,t.gripTool);
    if(!t.pickingGrip&&!handle)return;
    e.preventDefault();e.stopImmediatePropagation();t.stopClock();
    if(t.stale())return;
    if(t.frame.classList.contains('compare')&&p[0]<g.canvas.width*+$('#lightWipe input').value/100){
      t.app.toast('请在对比线右侧操作。');return;
    }
    if(t.rendering||t.pending){t.app.toast('请等画面更新后再操作。');return;}
    if(t.pickingGrip){this.pick(p).catch(err=>t.app.toast(errorLabel(err)));return;}
    const target=g.pivot;
    if(target.slot!==slotOf(t)||target.prop!==t.prop)return;
    t.frame.setPointerCapture(e.pointerId);
    this.drag={...target,handle,start:p,lens:g.lens,u:g.u,id:e.pointerId,camera:t.camera,original:snapshot(t.prop,target.slot)};
    t.desk.classList.add('grip-drag');
    g.hover=handle.index;
  }
  move(e){
    const {t,g,drag:d}=this;
    if(!d||e.pointerId!==d.id)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(!enabled(t)||t.camera!==d.camera||t.prop!==d.prop||slotOf(t)!==d.slot||t.stale()){this.end(false);return;}
    const point=this.point(e);
    if(point.some(v=>!Number.isFinite(v)))return;
    try{
      if(t.gripTool==='move'){
        const delta=handleMove(d,point,d.u,e.ctrlKey,.01);
        d.slot.offset=add(d.original.position,inverseVec(d.parent.axes,delta));
      }else{
        let angle=handleAngle(d,point,d.u);
        if(e.ctrlKey)angle=rad(Math.round(deg(angle)/5)*5);
        d.prop.rotation=turn([d],d.handle.dir,angle)[0].rotation;
        const before=gripVector(d.original);
        d.slot.offset=add(d.original.position,sub(before,gripVector(d.prop)));
      }
      if(!d.slot.offset.every(v=>Number.isFinite(v)&&Math.abs(v)<1e9))throw Error('挂点偏移超出范围。');
      d.moved=true;update(t);
      if(t.lastPose)t.view.draw(t.lastPose);
    }catch(err){this.end(false);t.app.toast(errorLabel(err));}
  }
  end(keep){
    const {t,g,drag:d}=this;
    if(!d)return;
    this.drag=null;g.hover=null;t.desk.classList.remove('grip-drag');
    if(t.frame.hasPointerCapture(d.id))t.frame.releasePointerCapture(d.id);
    if(!keep||t.stale())restore(d.prop,d.original);
    else if(d.moved)d.prop.previous=d.original;
    if(t.desk.isConnected&&enabled(t)&&t.prop===d.prop)update(t);
  }
}
