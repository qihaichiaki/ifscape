// One shared world-space plane, independent of any per-material blend.
import {$,$$,icon,clamp,num,errorLabel} from './ui.js';
import {add,sub,unit,cross,mul,dot,len,round,lens,units} from './geometry.js';
import {Guides} from './guides.js';

const keys=['mirrorPoint','mirrorNormal','mirrorScale'];
const offsets=[[1,0],[1,-1],[0,-1],[-1,-1],[-1,0],[-1,1],[0,1],[1,1]];
const flat='请在一块平坦表面的内部取点，避开边缘、曲面和遮挡。';

// Reconstruct an oriented geometric plane from the visible depth, not a
// shading normal (which may be interpolated or contain normal-map detail).
export async function samplePlane(pick,radius,eye,model){
  const {id,surface:s}=await pick();
  if(s?.kind!=='mesh')throw Error(flat);
  if(model){
    if(id!==model.id)throw Error('请在主对象 '+model.id+' 上取点。');
    const mesh=model.primary.mesh;
    if(typeof s.material!=='string'||![mesh.model,mesh.lodModel].includes(s.usedModel))
      throw Error('无法确认此处使用的材质，请改用光照试调的「环境」页取面。');
    const slot=s.material||'*';
    if(model.slot!==slot&&(model.slot!=='*'||model.override(model.primary,slot)))
      throw Error('此处使用其他材质。请先按住 Alt 单击目标材质。');
  }
  const point=s.world;
  const ring=await Promise.all(offsets.map(async([x,y])=>{
    const hit=await pick(radius*x,radius*y),q=hit.surface;
    if(hit.id!==id||q?.kind!=='mesh'||q.usedModel!==s.usedModel||q.material!==s.material)throw Error(flat);
    return sub(q.world,point);
  }));
  const span=Math.min(...ring.map(len));
  const x=sub(ring[0],ring[4]),y=sub(ring[2],ring[6]);
  let n=unit(cross(x,y));
  if(span<1e-5||len(n)<.99||ring.some(v=>Math.abs(dot(n,v))>span*.004+.00015))throw Error(flat);
  if(dot(n,sub(eye,point))<0)n=mul(n,-1);
  // Suppress round-off on exact floors and walls, preserving oblique planes.
  const cardinal=units.find(axis=>len(cross(n,axis))<.0006);
  if(cardinal)n=mul(cardinal,Math.sign(dot(n,cardinal)));
  return {mirrorPoint:point.map(num),mirrorNormal:round(n)};
}

function row(key,label){
  const inputs='XYZ'.split('').map((axis,i)=>`<label class="component"><span>${axis}</span>
    <input type="number" required step="any" data-plane="${key}" data-axis="${i}" aria-label="镜面${label} ${axis}"></label>`);
  return `<div class="plane-row"><span>${label}</span><div class="material-vector">${inputs.join('')}</div></div>`;
}

export class MirrorPlane{
  constructor(trial){
    this.trial=trial;
    const env=trial.s.document.values.environment;
    this.source=Object.fromEntries(keys.map(k=>[k,env[k]]));
    this.reset();
  }
  reset(){
    this.values=structuredClone(this.source);
    this.picking=this.grid=false;
  }
  get viaRays(){
    return this.trial.live.resources?.gpu?.stage?.reflections?.method==='dxr';
  }
  mount(active){
    const t=this.trial;
    this.picking=false;
    t.frame.classList.remove('sampling');
    this.box=null;
    if(this.guides)this.guides.canvas.hidden=true;
    if(!active||this.viaRays)return;
    const box=this.box=document.createElement('details');
    box.className='plane-editor';
    box.open=!!this.open;
    box.innerHTML=`<summary>场景共享反射面<span id="planeStatus"></span></summary>
      <div class="plane-controls">
        <button id="planePick" title="按可见表面的位置、朝向校准共享平面">${icon('focus',14)}取面并启用</button>
        <button id="planeFlip" title="反转朝向">翻面</button>
        <button id="planeGrid" title="显示或隐藏参考格网">格网</button>
        <button id="planeReset" title="还原共享平面" aria-label="还原共享平面">${icon('reset',14)}</button>
      </div>
      <div class="plane-row"><span>分辨率</span><div class="plane-scale">
        <input type="range" min="0" max="1" step=".125" data-plane="mirrorScale" aria-label="镜面分辨率滑块">
        <input type="number" min="0" max="1" required step="any" data-plane="mirrorScale" aria-label="镜面分辨率"></div></div>
      ${row('mirrorPoint','世界点')}${row('mirrorNormal','法线')}
      <p class="hint" id="planeHint"></p>
      <p class="hint">每个场景共用一张实时倒影。分辨率为 0 时关闭。${t.model?
        '取面时若本槽未启用，将设倒影比例为 0.9。':'请同时在反光材质的「表面」页调高倒影比例。'}</p>`;
    t.panel.append(box);
    box.ontoggle=()=>{
      if(this.box!==box)return;
      if(box.open&&!this.open)t.panel.scrollTop+=box.getBoundingClientRect().top-t.panel.getBoundingClientRect().top;
      this.open=box.open;
      if(!box.open)this.picking=false;
      this.refresh();
    };
    box.oninput=e=>{
      e.stopPropagation();
      const input=e.target,key=input.dataset.plane,v=input.valueAsNumber;
      if(!Number.isFinite(v)||!input.checkValidity()){t.schedule();return;}
      if(key==='mirrorScale')this.values[key]=v;
      else this.values[key][Number(input.dataset.axis)]=v;
      this.refresh(input);
    };
    box.onclick=e=>{
      e.stopPropagation();
      const button=e.target.closest('button');
      if(!button)return;
      if(button.id==='planePick'){
        this.picking=!this.picking;
        if(this.picking)t.stopClock();
      }
      if(button.id==='planeFlip')this.values.mirrorNormal=mul(this.values.mirrorNormal,-1);
      if(button.id==='planeGrid')this.grid=!this.grid;
      if(button.id==='planeReset')this.reset();
      this.refresh();
    };
    this.refresh();
  }
  refresh(active){
    const {box,values,trial:t}=this;
    t.frame.classList.toggle('sampling',this.picking);
    for(const input of $$('[data-plane]',box)){
      const value=values[input.dataset.plane];
      if(input!==active)input.value=Array.isArray(value)?value[+input.dataset.axis]:value;
    }
    for(const [selector,on] of [['#planeGrid',this.grid],['#planePick',this.picking]]){
      const button=$(selector,box);
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',on);
    }
    $('#planeReset',box).disabled=!this.changed().length;
    t.schedule();
  }
  changed(){
    return keys.filter(k=>JSON.stringify(this.source[k])!==JSON.stringify(this.values[k]));
  }
  prepare(plan){
    if(this.viaRays)return;
    const keys=this.changed(),{changes,request}=plan;
    if(len(this.values.mirrorNormal)<=1e-6)throw Error('镜面法线不能为零。');
    if(keys.length){
      request.environment??={};
      for(const key of keys){
        const value=this.values[key];
        request.environment[key]=value;
        changes.push({path:'/environment/'+key,value});
      }
      plan.hint='将更新整个场景的共享反射面。'+plan.hint;
    }
    if(this.box?.open)request.lightingStats=true;
    if(this.picking)plan.hint='单击平坦区域取面，再按「取面并启用」取消取样。';
    else if(this.trial.model?.effective().mirror&&!this.values.mirrorScale&&!keys.length&&!this.trial.flash)plan.hint='倒影比例已设置，请在「表面」展开并启用共享反射面。';
  }
  async capture(e){
    const t=this.trial;
    try{
      const game=t.s.document.files['game.json'];
      const radius=clamp(Math.round(Math.min(game.width,game.height)*.025),6,28);
      const plane=await samplePlane(t.pickSamples(e),radius,t.camera.eye,t.model);
      if(!t.desk.isConnected||!this.picking||t.stale())return;
      Object.assign(this.values,plane);
      if(!this.values.mirrorScale)this.values.mirrorScale=.5;
      if(t.model&&!t.model.effective().mirror){
        t.model.set({mirror:.9});
        t.refresh();
      }
      this.picking=false;
      this.grid=true;
      this.refresh();
    }catch(error){
      const hint=$('#planeHint',this.box);
      hint.textContent=errorLabel(error);
      hint.classList.add('error');
      t.fail(hint.textContent);
    }
  }
  draw(request,result){
    const {box,trial:t}=this;
    if(!box)return;
    const settings={...t.live.environment,...request.environment};
    const {mirrorNormal:n,mirrorPoint:p,mirrorScale:scale}=settings;
    const back=dot(n,sub(t.camera.eye,p))<=0;
    const status=$('#planeStatus',box);
    status.textContent=scale?back?'背面':Math.round(scale*10000)/100+'%':'关闭';
    status.classList.toggle('error',!!scale&&back);
    const on=box.open&&this.grid;
    if(!on&&this.guides)this.guides.canvas.hidden=true;
    if(!box.open)return;
    const hint=$('#planeHint',box);
    const calls=result.lighting?.reflectionDraws;
    hint.classList.toggle('error',!!scale&&back);
    hint.textContent=this.picking?'选一块没有遮挡的平坦表面。':!scale?'取面将按半分辨率启用共享倒影。':
      back?'当前镜头在平面背面，已跳过镜面渲染。':
      `${Math.ceil(t.after.width*scale)} × ${Math.ceil(t.after.height*scale)}`+
        (calls===undefined?'':` · 倒影绘制 ${calls} 次${t.live.ocean?'（含海面）':''}`);
    if(on)this.plane(p,n,back);
  }
  plane(point,normal,back){
    const t=this.trial;
    if(!this.guides){
      const canvas=document.createElement('canvas');
      canvas.width=t.after.width;canvas.height=t.after.height;
      canvas.id='trialPlane';
      t.after.after(canvas);
      this.guides=new Guides(t.player.observer,canvas);
    }
    const g=this.guides,{width,height}=g.canvas;
    g.canvas.hidden=false;
    g.camera=t.camera;
    g.lens=lens(t.camera,width,height);
    g.u=width/(g.canvas.clientWidth||width);
    g.ctx.clearRect(0,0,width,height);
    const n=unit(normal),x=unit(cross(n,Math.abs(n[1])<.8?units[1]:units[2])),y=cross(x,n);
    const step=2**Math.round(Math.log2(g.lens.pixel(point)*Math.min(width,height)*.07));
    const ink=back?'#ff9b8e':'#68edd4';
    for(const [a,b] of [[x,y],[y,x]])for(let i=-4;i<=4;i++){
      const center=add(point,mul(a,i*step)),v=mul(b,4*step);
      g.line(sub(center,v),add(center,v),ink+(i?'7a':'df'),i?1:1.5);
    }
    const tip=add(point,mul(n,1.8*step));
    g.line(point,tip,ink,2);
    g.dot(g.lens.project(tip),4,ink);
    g.dot(g.lens.project(point),3,'#131c27',ink);
  }
}
