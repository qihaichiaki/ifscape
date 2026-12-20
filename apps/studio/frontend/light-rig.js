import {$,$$,clamp,num,icon,errorLabel,ptr} from './ui.js';
import {add,mul,sub,unit,cross,pose,units,lens} from './geometry.js';
import {atSurface,atObject,sourcePoint,defaultArm,facing,armOf,armPoint,solve,placement,wrap} from './light-aim.js';

const controls=[['azimuth','方位 °',-180,180],['elevation','仰角 °',-90,90],['distance','灯距 m',.01,1e6]];
const outline='#151921cc';

// Coordinates on this overlay are never baked into the viewport or PNG.
// This is a section of the beam perpendicular to its axis at the picked
// depth. It does not imply that a tilted surface is lit in a circle.
function guide(g,origin,target,result,spot){
  const {inRange,diameter,coreDiameter}=result,ink=inRange?'#ffdf87':'#ff917d';
  const z=unit(sub(origin,target)),x=unit(cross(Math.abs(z[1])<.98?units[1]:units[2],z)),y=cross(z,x);
  const c=g.ctx;
  c.save();
  const stroke=(a,b)=>{
    g.line(a,b,outline,2.6);g.line(a,b,ink,1.2);
  };
  stroke(origin,target);
  if(spot&&inRange)for(const d of [diameter,coreDiameter]){
    if(!d)continue;
    let last;
    for(let i=0;i<=64;i++){
      const a=Math.PI*i/32,point=add(target,add(mul(x,d*.5*Math.cos(a)),mul(y,d*.5*Math.sin(a))));
      if(last){
        if(d===diameter)stroke(last,point);
        else if(i%2)g.line(last,point,ink+'da',1.4);
      }
      last=point;
    }
    if(coreDiameter===diameter)break;
  }
  g.dot(g.lens.project(target),6,'#141a21a0',ink);
  g.dot(g.lens.project(target),2,ink,ink);
  g.dot(g.lens.project(origin),5,ink);
  c.restore();
}

export class LightRig{
  constructor(t){
    this.t=t;
    this.scene=t.player.observer;
    this.id=t.newLamp?undefined:t.id;
    this.reset();
    t.frame.addEventListener('pointerdown',e=>this.down(e));
    t.frame.addEventListener('pointermove',e=>this.move(e));
    t.frame.addEventListener('pointerup',e=>this.end(e));
    t.frame.addEventListener('lostpointercapture',()=>{this.drag=null;});
    $('#lightWipe input').addEventListener('input',()=>this.manualWipe=true);
    $('#lightSplit').addEventListener('click',()=>{
      if(this.t.frame.classList.contains('compare')){this.isolate=false;this.refresh();}
      else this.alignWipe();
    });
    t.frame.addEventListener('wheel',e=>{
      if(!this.armed||!this.target||this.pending||e.shiftKey)return;
      e.preventDefault();e.stopImmediatePropagation();
      const factor=Math.exp(clamp(e.deltaY*(e.deltaMode?20:1),-360,360)*.0016);
      this.adjust({...this.arm,distance:clamp(this.arm.distance*factor,.01,1e6)});
    },{passive:false});
  }
  get armed(){return this.t.tab==='light'&&this.active;}
  get isolating(){return this.t.tab==='light'&&this.isolate&&this.t.frame.classList.contains('compare');}
  alignWipe(){
    const {t,target}=this;
    if(this.manualWipe||!target||t.tab!=='light')return;
    const {width,height}=t.after,p=lens(t.camera,width,height).project(target.world);
    if(!p)return;
    const divider=$('#lightWipe input');
    divider.value=clamp(100*p[0]/width,5,95);
    divider.oninput();
  }
  cameraChanged(){
    const {t,target}=this;
    if(!target||!this.result)return;
    this.base=facing(t.camera,target.world);
    this.arm=armOf(this.result.origin,target.world,this.base);
    this.refresh();
  }
  reset(){
    const {t}=this;
    this.active=!!t.newLamp;
    this.position=this.target=this.pending=this.drag=this.source=null;
    this.offset=.08;
    this.isolate=false;
    this.kind='surface';
    const key=t.s.selection;
    if(t.newLamp&&key&&t.live.entities[key]?.mesh&&!t.hidden.includes(key)&&t.live.entities[key].visible)
      this.set(atObject(this.scene,key),null,t.initialCamera);
  }
  markup(){
    return `<section class="beam-edit">
      <div class="beam-buttons">
        <button id="aimLight" title="单击画面指定目标，拖动摆灯，滚轮调整灯距">${icon('focus',14)}摆灯</button>
        <select aria-label="瞄准位置" id="aimKind">
          <option value="surface">瞄准表面</option><option value="center">瞄准中心</option>
          <option value="source">点选灯位</option></select>
        ${this.t.newLamp?'':'<button id="aimOff" title="只关掉这盏灯，与试调画面对比">关灯对照</button>'}
      </div>
      <div id="aimHelp"></div>
      <label class="beam-offset" hidden>朝镜头偏移 m
        <input type="number" id="aimOffset" step="any" min="0" required aria-label="朝镜头偏移 m" value="${this.offset}"></label>
      <div class="beam-arm" hidden>${controls.map(([key,label,min,max])=>
        `<label>${label}<input type="number" data-arm="${key}" step="any" min="${min}" max="${max}" required aria-label="${label}"></label>`).join('')}</div>
      <div id="aimReach" role="status"></div>
    </section>`;
  }
  mount(){
    const {t}=this;
    this.pending=this.drag=null;
    this.isolate=false;
    $('#lightNav').textContent='拖动环绕 · Shift 平移 · 滚轮推拉';
    const button=$('#aimLight',t.panel),before=$('#lightWipe span');
    if(before?.textContent==='关闭此灯')before.textContent=t.beforeName;
    if(!button){t.frame.classList.remove('beam-active');$('#lightAim').textContent=' · '+t.aimHint;return;}
    button.onclick=()=>{
      this.active=!this.active;
      this.pending=null;
      this.refresh();
      t.schedule();
    };
    const pick=$('#aimKind');
    pick.value=this.kind;
    pick.onchange=()=>{this.kind=pick.value;this.active=true;this.refresh();t.schedule();};
    const offset=$('#aimOffset');
    offset.oninput=()=>{
      if(!offset.validity.valid){t.schedule();return;}
      const previous=this.offset;
      this.offset=offset.valueAsNumber;
      try{
        if(this.source)this.set(this.target,this.source);
        this.refresh();t.schedule();
      }catch(error){
        offset.value=this.offset=previous;
        t.app.toast(errorLabel(error),true);t.schedule();
      }
    };
    const reference=$('#aimOff');
    if(reference)reference.onclick=()=>{
      this.isolate=!this.isolating;
      if(this.isolate&&!t.frame.classList.contains('compare'))$('#lightSplit').click();
      else if(this.isolate)this.alignWipe();
      this.refresh();t.schedule();
    };
    for(const input of $$('[data-arm]',t.panel))input.oninput=()=>{
      if(!input.validity.valid){t.schedule();return;}
      this.adjust({...this.arm,[input.dataset.arm]:input.valueAsNumber},input);
    };
    this.refresh();
  }
  set(target,source=this.source,camera=this.t.camera){
    const {t}=this;
    const base=facing(camera,target.world);
    let position=this.position;
    if(source)position=sourcePoint(source.camera,source.hit,this.offset);
    else if(t.newLamp)position=armPoint(target.world,base,this.arm&&this.target?this.arm:defaultArm);
    const lamp=t.values.light;
    // A point light keeps its own direction until explicitly converted.
    const result=solve(this.scene,this.id,target,position??undefined,lamp);
    this.target=target;
    this.source=source;
    this.position=position;
    this.base=base;
    this.arm=armOf(result.origin,target.world,base);
    this.result=result;
  }
  adjust(arm,active=null){
    if(!this.target||this.pending)return;
    const {t}=this;
    try{
      const position=armPoint(this.target.world,this.base,arm);
      solve(this.scene,this.id,this.target,position,t.values.light);
      this.position=position;
      this.source=null;
      this.arm=arm;
      this.refresh(active);
      t.schedule();
    }catch(error){this.refresh();t.app.toast(errorLabel(error),true);t.schedule();}
  }
  refresh(active=null){
    const {t,target,arm}=this;
    if(t.tab!=='light'||!$('#aimLight',t.panel))return;
    const enabled=this.armed,spot=!!t.values.light.cone,placing=this.kind==='source';
    t.frame.classList.toggle('beam-active',enabled);
    $('#aimLight').setAttribute('aria-pressed',enabled);
    $('#aimLight').classList.toggle('on',enabled);
    const ref=$('#aimOff');
    if(ref){
      ref.setAttribute('aria-pressed',!!this.isolating);
      ref.classList.toggle('on',!!this.isolating);
      $('#lightWipe span').textContent=this.isolating?'关闭此灯':t.beforeName;
    }
    $('#lightAim').hidden=false;
    $('#lightNav').textContent=enabled?'Shift 平移 · 退出摆灯可转动镜头':'拖动环绕 · Shift 平移 · 滚轮推拉';
    const action=placing?'选灯位':'选目标';
    $('#lightAim').textContent=enabled?' · 单击'+action+' · 拖动摆灯 · 滚轮调灯距':' · Alt 单击'+action;
    const help=$('#aimHelp'),status=$('#aimReach');
    $('#aimKind option[value=source]').disabled=!target;
    $('.beam-offset').hidden=!placing;
    $('#aimOffset').disabled=!placing;
    help.textContent=this.pending?'正在读取表面…':!enabled?'开启摆灯可在画面中调整灯位。':
      placing?'单击灯座等表面放灯，保留目标。偏移沿点选时的视线。':
      !target?'单击要照亮的模型。':spot?'实线标光束截面，虚线标柔边起点。实际受光请看对比。':
      '点光源向四周发光。转为聚光灯可照向此处。';
    const group=$('.beam-arm');
    group.hidden=!target;
    status.hidden=!target;
    for(const input of $$('[data-arm]',group))input.disabled=!target;
    if(!target)return;
    for(const input of $$('[data-arm]',group))if(input!==active)input.value=num(arm[input.dataset.arm]);
    const label=(this.source?this.source.hit.id+' → ':'')+
      [target.id,target.kind==='center'?(target.approximate?'近似中心':'中心'):target.material||'表面'].join(' · ');
    const result=solve(this.scene,this.id,target,this.position??undefined,t.values.light);
    this.result=result;
    status.textContent=label+' ｜ '+(!result.inRange?'已达或超出半径 '+num(t.values.light.range)+' m':
      spot?'光束直径 '+Number(result.diameter.toPrecision(3))+' m':'点光源 · 四周发光');
    status.classList.toggle('error',!result.inRange);
    status.title='目标 '+target.world.map(num).join(', ')+' m。'+(spot?'过目标且垂直于灯轴的截面，已计入球形范围。内圈直径 '+num(result.coreDiameter)+' m。':'')+
      '实际受光取决于表面方向、距离衰减、遮挡和材质。';
  }
  down(e){
    const {t}=this;
    if(t.tab!=='light'||!$('#aimLight',t.panel)||!this.armed&&!e.altKey||e.button!==0||!e.isPrimary||e.shiftKey||e.target.closest('input'))return;
    e.preventDefault();e.stopImmediatePropagation();
    if(t.stale()){t.guard();return;}
    if(this.pending||t.saving)return;
    t.stopClock();
    this.drag={start:[e.clientX,e.clientY],arm:this.arm,id:e.pointerId};
    t.frame.setPointerCapture(e.pointerId);
  }
  move(e){
    const d=this.drag;
    if(!d||e.pointerId!==d.id)return;
    const dx=e.clientX-d.start[0],dy=e.clientY-d.start[1];
    if(!d.moved&&Math.hypot(dx,dy)<4)return;
    d.moved=true;
    if(!this.target)return;
    const s=270/this.t.frame.clientWidth;
    this.adjust({...d.arm,azimuth:wrap(d.arm.azimuth+dx*s),elevation:clamp(d.arm.elevation-dy*s,-90,90)});
  }
  async end(e){
    const {t,drag}=this;
    if(!drag||e.pointerId!==drag.id)return;
    this.drag=null;
    if(drag.moved){if(!this.target)t.app.toast('请先单击要照亮的模型。');return;}
    if(t.frame.getAttribute('aria-busy')==='true'){t.app.toast('请等画面更新完再点选。');return;}
    const token=this.pending={},kind=this.kind,camera=t.camera;
    t.apply.disabled=true;
    try{
      this.refresh();
      const hit=await t.surfaceAt(e);
      if(!t.desk.isConnected||token!==this.pending||t.stale()||camera!==t.camera||kind!==this.kind)return;
      const target=atSurface(hit);
      if(kind==='source')this.set(this.target,{hit:target,camera});
      else this.set(kind==='center'?atObject(this.scene,target.id):target);
      this.active=true;
      if(t.frame.classList.contains('compare'))this.alignWipe();
    }catch(error){
      if(token===this.pending&&t.desk.isConnected)t.app.toast(errorLabel(error),true);
    }finally{
      if(token===this.pending&&t.desk.isConnected){this.pending=null;this.refresh();t.schedule();}
    }
  }
  plan(request,changes){
    const {t,target}=this;
    if(!target)return;
    const {transform}=solve(this.scene,this.id,target,this.position??undefined,t.values.light);
    if(t.newLamp){
      const light=t.values.light;
      request.additions=[{id:t.id,...transform,light}];
      changes.push(placement(transform,light));
    }else if(Object.keys(transform).length){
      request.previews??=[{id:this.id}];
      Object.assign(request.previews[0],transform);
      for(const [key,value] of Object.entries(transform))
        if(JSON.stringify(value)!==JSON.stringify(t.s.document.values.entities[this.id][key]))
          changes.push({path:'/entities/'+ptr(this.id)+'/'+key,value});
    }
  }
  reference(plan){
    if(!this.isolating)return;
    const {previews,...rest}=plan.request;
    return {...rest,previews:[{...previews?.[0],id:this.id,light:{...previews?.[0]?.light,intensity:0}}]};
  }
  overlay(request){
    const {t,target}=this;
    if(t.tab!=='light'||!target)return false;
    const guides=t.guides;
    const show=t.volumeOn||this.armed&&!t.frame.classList.contains('compare');
    guides.canvas.hidden=!show;
    if(show){
      const tr=t.newLamp?pose({[t.id]:{...request.additions[0],scale:[1,1,1]}},t.id):
        pose(t.live.entities,t.id,request.previews);
      guides.previewVolume(t.camera,tr,t.volumeOn?{light:t.values.light}:{});
      guide(guides,tr.origin,target.world,this.result,t.values.light.cone>0);
    }
    return true;
  }
}
