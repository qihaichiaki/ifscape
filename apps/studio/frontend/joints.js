// Edit a scene constraint against one frozen pose. Ask the same planner as
// the CLI for every candidate, including any requested rotation unlocks.
import {$,$$,esc,errorLabel,icon} from './ui.js';
import {add,bodyExtent,bodyFrame,boxCorners,midpoint,mul,round,sub,unit,units} from './geometry.js';
import {Guides} from './guides.js';
import {axial,types,drawJoint,anchorHandle} from './joint-guides.js';
import {fields,issue,stats} from './joint-fields.js';
import {Trial,same,showTrial} from './trial.js';

export function showJoints(app){
  if(app.scenes.foreign)return app.toast('请先打开当前关节的源场景。');
  return showTrial(app,JointDesk);
}

function selectable(e){return e?.body3d&&!e.body3d.sensor&&!e.parent;}
const dynamic=e=>e?.body3d?.type==='dynamic';
const both=(row,a,b)=>row.a===a&&row.b===b||row.a===b&&row.b===a;
const rowLabel=row=>types[row.type]+' · '+row.id;
const liveHint='仅查看暂停现场。切到开局姿态调整关节。';

class JointDesk extends Trial{
  title='调整三维关节';
  beforeName='开局原值';
  aimHint='拖动圆心移动锚点 · Alt 单击贴面';
  canFrame=true;
  tabs=[['link','连接'],['drive','行程与电机'],['force','受力与断开']];
  tab='link';

  constructor(app){
    super(app);
    const doc=this.s.document;
    this.entities=doc.values.entities;
    const selected=this.s.selectedIds.filter(key=>selectable(this.entities[key]));
    if(!selected.length)throw Error('先选中带三维刚体的根对象。触发区不能连接。');
    const all=doc.files[this.s.editorScene].joints3d||[];
    const wanted=new Set(selected);
    this.links=all.filter(j=>wanted.has(j.a)||wanted.has(j.b));
    this.bodies=Object.values(this.entities).filter(selectable);
    if(this.bodies.length<2)throw Error('至少需要两个根刚体。请先为另一个对象添加碰撞体。');
    if(!this.bodies.some(dynamic))throw Error('请先在「碰撞体 → 动力学」里把其中一个对象设为动态。');
    let [a,b]=selected;
    b??=this.bodies.find(e=>e.id!==a&&(dynamic(this.entities[a])||dynamic(e)))?.id;
    if(!b)throw Error('请先选择两个不同的根刚体。');
    if(selected.length===1&&dynamic(this.entities[a]))[a,b]=[b,a];
    const ids=new Set(all.map(j=>j.id));
    let id='joint',n=1;
    while(ids.has(id))id='joint_'+String(++n).padStart(2,'0');
    this.fresh={id,type:'hinge',a,b,anchor:this.anchor(a,b)};
    this.header=`<div class="body-header">${icon('joint')}
      <select id="jointSource" aria-label="选中刚体的关节">
      ${this.links.map((row,i)=>`<option value="${i}">${esc(rowLabel(row))}</option>`).join('')}
      <option value="new">＋ 新建关节</option></select></div>
      <datalist id="jointBodies"></datalist>`;
    this.begin(selected.length>1?this.links.find(j=>both(j,a,b)):this.links[0]);
  }
  get liveJoint(){
    const rows=this.live.joints3d;
    return this.original&&rows&&Object.hasOwn(rows,this.original.id)?rows[this.original.id]:null;
  }
  anchor(a,b){
    return round(midpoint(bodyFrame(this.entities[a]).origin,bodyFrame(this.entities[b]).origin));
  }
  begin(original){
    this.original=original;
    this.reset();
    this.camera=this.initialCamera=this.focusCamera();
    this.initialSource='custom';
    this.baseCamera=null;
  }
  reset(){
    this.row=structuredClone(this.original||this.fresh);
    this.unlock=this.removing=this.follow=false;
    this.plan=null;
  }
  focusCamera(){
    const {row,entities}=this.pose();
    if(!row||!row.anchor?.every(Number.isFinite))return this.camera;
    const p=row.worldAnchor||row.anchor,points=[p];
    for(const key of [row.a,row.b]){
      const e=entities[key];
      if(!selectable(e))continue;
      const {origin:center,axes}=bodyFrame(e);
      const half=bodyExtent(e.body3d,axes).map(x=>Math.min(3,Math.max(.45,x)));
      points.push(...boxCorners([sub(center,half),add(center,half)]));
    }
    if(row.type==='slider'&&row.limits)
      for(const v of row.limits)points.push(add(p,mul(unit(row.worldAxis||row.axis||units[1]),v)));
    const lo=units.map((_,i)=>Math.min(...points.map(a=>a[i]))),hi=units.map((_,i)=>Math.max(...points.map(a=>a[i])));
    return this.player.observer.fitCamera(this.camera,midpoint(lo,hi),points);
  }
  pose(before=false){
    if(this.follow&&!before)return {row:this.liveJoint,entities:this.live.entities,live:true};
    return {row:before?this.original:this.row,entities:this.entities,live:false};
  }
  suggestions(query=''){
    const options=$('#jointBodies'),text=query.toLowerCase();
    options.replaceChildren();
    for(const e of this.bodies){
      if(!e.id.toLowerCase().includes(text))continue;
      const label=dynamic(e)?'动态':e.body3d.type==='kinematic'?'运动学':'静态';
      options.append(new Option(label,e.id));
      if(options.options.length>=96)break;
    }
  }
  bindFields(){
    this.desk.classList.add('body-desk','joint-desk');
    this.handle=anchorHandle(this);
    $('.trial-motion',this.desk).insertAdjacentHTML('beforeend',`<div class="body-tools">
      <select id="jointPose" aria-label="关节姿态"><option value="source">开局姿态</option>
      <option value="live">现场姿态</option></select>
      <span id="jointStatus" class="mono clip"></span></div>`);
    this.backdrop=document.createElement('canvas');
    this.backdrop.width=this.after.width;this.backdrop.height=this.after.height;
    for(const b of $$('[data-light-tab]',this.desk))b.onclick=()=>this.fields(b.dataset.lightTab);
    $('#jointSource').onchange=e=>{
      this.begin(this.links[e.target.value]);
      this.fields('link');
      this.setCamera(this.camera);
    };
    $('#jointPose').onchange=e=>{
      this.follow=e.target.value==='live';
      this.fields(this.tab);
      this.setCamera(this.focusCamera());
    };
    this.panel.onclick=e=>{
      const key=e.target.closest('button')?.dataset.jointAction;
      if(key)this.action(key);
    };
    this.panel.oninput=e=>this.change(e.target);
    this.panel.onfocusin=e=>{if(['a','b'].includes(e.target.dataset.joint))this.suggestions();};
    this.suggestions();
  }
  fields(tab){
    const row=this.pose().row;
    this.tab=tab==='drive'&&!axial(row.type)||this.removing?'link':tab;
    for(const el of $$('[data-light-tab]',this.desk)){
      const name=el.dataset.lightTab,on=name===this.tab;
      el.disabled=name==='drive'&&!axial(row.type)||this.removing;
      el.classList.toggle('on',on);
      el.setAttribute('aria-pressed',on);
    }
    $('#jointSource').value=this.original?String(this.links.indexOf(this.original)):'new';
    $('#jointPose').value=this.follow?'live':'source';
    $('#jointPose').disabled=!this.liveJoint||this.removing;
    $('#jointStatus').textContent=this.original?stats(this.liveJoint):'蓝色 A 端　·　金色 B 端';
    this.panel.innerHTML=fields(this);
    this.notes();
    for(const el of $$('input,button,select',this.panel))el.disabled=this.follow;
    this.schedule();
  }
  notes(){
    const r=this.row,unlock=$('[data-joint="unlock"]',this.panel),changed=$('#jointRename',this.panel);
    if(changed)changed.hidden=this.follow||r.id===this.original.id;
    if(unlock){
      unlock.checked=this.unlock;
      unlock.parentElement.hidden=this.follow||![r.a,r.b].some(id=>dynamic(this.entities[id])&&this.entities[id].body3d.lockRotation!==false);
    }
  }
  change(input){
    const name=input.dataset.joint;
    if(!name)return;
    const [key,part]=name.split('.'),r=this.row;
    const value=input.type==='checkbox'?input.checked:input.type==='number'?input.valueAsNumber:input.value;
    if(input.type==='number'&&!Number.isFinite(value)){this.schedule();return;}
    if(part!==undefined){
      if(key==='axis')r.axis??=[0,1,0];
      r[key][part]=value;
    }else if(key==='unlock')this.unlock=value;
    else if(key==='type'){
      r.type=value;
      if(!axial(value))delete r.axis;
      delete r.limits;delete r.motor;
      this.fields(this.tab);return;
    }else if(key==='limits'||key==='motor'){
      if(!value)delete r[key];
      else if(key==='limits')r.limits=r.type==='hinge'?[-90,90]:[-1,1];
      else r.motor={speed:r.type==='hinge'?45:1,maxForce:100};
      this.fields(this.tab);return;
    }else{
      r[key]=value;
      if(key==='a'||key==='b'){this.unlock=false;this.suggestions(value);}
      this.notes();
    }
    this.schedule();
  }
  action(key){
    const r=this.row;
    if(key==='swap'){[r.a,r.b]=[r.b,r.a];this.unlock=false;}
    else if(key==='remove'||key==='restore')this.removing=key==='remove';
    else if(key==='flip')r.axis=mul(r.axis||units[1],-1);
    else if(['x','y','z'].includes(key))r.axis=units['xyz'.indexOf(key)].slice();
    else{
      if(!selectable(this.entities[r.a])||!selectable(this.entities[r.b]))return this.fail('请先选好两端的刚体。');
      r.anchor=key==='mid'?this.anchor(r.a,r.b):this.entities[key==='anchorA'?r.a:r.b].position.slice();
    }
    this.fields(this.tab);
  }
  async pickAt(event){
    if(this.follow||this.removing)return;
    const row=this.row;
    try{
      const hit=await this.pickSamples(event)();
      if(!this.desk.isConnected||row!==this.row)return;
      if(!hit?.surface?.world)throw Error('请点选模型表面。');
      row.anchor=round(hit.surface.world);
      this.fields('link');
    }catch(e){this.app.toast(errorLabel(e),true);}
  }
  request(before=false){
    const request=super.baseRequest(),{row,entities,live}=this.pose(before);
    if(!row)return request;
    const ids=[...new Set([row.a,row.b])].filter(id=>selectable(entities[id]));
    request.hidden=this.hidden.filter(id=>!ids.includes(id));
    if(!live)request.previews=ids.filter(id=>Object.hasOwn(this.live.entities,id)).map(id=>{
      const {position,rotation,scale}=entities[id];return {id,position,rotation,scale};
    });
    return request;
  }
  referenceRequest(){return this.request(true);}
  proposal(){
    const changes=this.follow||this.dragging||!this.plan?[]:this.plan.changes;
    const hint=this.follow?liveHint:this.plan?.issue||
      (this.removing?'应用后移除该关节，保留两端刚体。':'开局姿态 · 应用后按 F5 试玩，按 F8 查看受力。');
    return {changes,request:this.request(),hint};
  }
  async draw(){
    if(this.dragging||!this.desk.isConnected||this.saving||this.stale())return super.draw();
    const args=this.removing?{remove:this.original.id}:
      {put:this.row,unlock:this.unlock,...(this.original?{replace:this.original.id}:{})};
    const key=JSON.stringify(args);
    if(!this.follow&&this.plan?.key!==key){
      let problem=this.removing?'':issue(this.row);
      const reply=problem?null:await this.app.op('joints',structuredClone(args),this.s.revision,e=>problem=errorLabel(e));
      if(this.again||!this.desk.isConnected)return;
      this.plan={key,changes:reply?.changes||[],issue:problem};
    }
    $('#jointSource').disabled=this.removing||this.unlock||!same(this.row,this.original||this.fresh);
    const result=await super.draw();
    if(!this.follow&&this.plan?.issue&&this.desk.isConnected&&!this.again)this.fail(this.plan.issue);
    return result;
  }
  async render(request,canvas){
    // Camera, transform and simulation are frozen while moving the handles.
    const key=JSON.stringify(request);
    if(this.under!==key){
      await super.render(request,this.backdrop);
      if(!this.desk.isConnected)return;
      this.under=key;
    }
    const g=new Guides(this.player.observer,canvas);
    g.viewpoint(this.camera,canvas.width/(this.frame.clientWidth||canvas.width));
    g.ctx.drawImage(this.backdrop,0,0);
    const before=canvas===this.before,{row,entities,live}=this.pose(before);
    if(row&&(!this.removing||before))drawJoint(g,row,entities,{labels:true,live});
    if(!before)this.handle(g);
  }
}
