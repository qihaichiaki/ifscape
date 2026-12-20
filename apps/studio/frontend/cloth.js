import {$,$$,api,esc,num} from './ui.js';
import {showTrial,Trial} from './trial.js';
import {dist} from './geometry.js';
import {ClothOverlay,fitCapsules,frameRegion,pickCapsule} from './cloth-guides.js';
import {CapsuleEdit,rigFor} from './cloth-edit.js';

const length=v=>num(v*1000)+' mm';
const name=(c,i)=>c.nodeA?c.nodeA+(c.nodeB&&c.nodeA!==c.nodeB?' → '+c.nodeB:''):'局部胶囊 '+(i+1);
const cell=(label,value)=>`<div class="cloth-value"><span>${label}</span><strong>${esc(value)}</strong></div>`;
const hitLabel=hit=>hit.body!=null?esc(hit.body):hit.hull!=null?'蒙皮凸体 '+(hit.hull+1):hit.capsule<0?'地面':'胶囊 '+(hit.capsule+1);

export const showCloth=(app,id)=>showTrial(app,ClothTrial,id);

class ClothTrial extends Trial{
  static liveInspection=true;
  static reviewInspection=true;
  static async prepare(app,id){
    const s=app.state,p=app.player,live=p.last;
    const data=await api('ui',{v:1,op:'cloth.sample',session:app.session,copy:s.copy,base:s.revision,
      args:{id:id||s.selection,scene:live.scene,stamp:s.stamp,content:s.content,
        generation:live.generation,frame:live.frame,ticks:p.ticks,hulls:true}});
    const rig=await rigFor(app,data);
    if(live!==p.last||s.revision!==app.state.revision)throw Error('画面已变化，请重新检查。');
    return {data,rig};
  }
  constructor(app,{data,rig}){
    super(app);
    this.data=data;this.id=data.id;this.volumes=data.capsules;this.active=-1;
    this.title='布料与碰撞';
    this.aimHint='点击胶囊轮廓选中';
    this.canFrame=true;
    this.showCapsules=this.showMarkers=true;
    this.showHulls=!!data.hulls?.length;
    this.selectedHull=-1;
    if(rig)this.edit=new CapsuleEdit(this,rig);
    this.tabs=[['stats','求解现场'],['volumes','碰撞胶囊 · '+this.volumes.length]];
    this.tab='stats';
    this.header=`<div class="cloth-head"><b class="clip">${esc(data.id)}</b>
      <span class="clip">${esc([data.parent,data.parentNode].filter(Boolean).join(' / ')||data.model)}</span></div>`;
    const focus=this.focusCamera();
    if(focus){this.camera=this.initialCamera=focus;this.initialSource='custom';}
  }
  focusCamera(){
    return fitCapsules(this.camera,this.volumes)||super.focusCamera();
  }
  bindFields(){
    this.desk.classList.add('cloth-desk');
    if(this.edit){this.desk.classList.add('cloth-author');this.edit.bind();}
    this.overlay=new ClothOverlay(this);
    for(const tab of $$('[data-light-tab]',this.desk))tab.onclick=()=>this.fields(tab.dataset.lightTab);
    const motion=$('.trial-motion',this.desk);
    motion.removeAttribute('title');
    motion.insertAdjacentHTML('beforeend',`<label><input id="clothVolumes" type="checkbox" checked>碰撞胶囊</label>
      ${this.showHulls?'<label><input id="clothHulls" type="checkbox" checked>蒙皮凸体</label>':''}
      <label><input id="clothStress" type="checkbox" checked>伸长与穿透</label>
      <span class="push clip">辅助线穿透遮挡 · 半径为世界米</span>`);
    $('#clothVolumes').onchange=e=>{this.showCapsules=e.target.checked;this.overlay.draw();};
    if(this.showHulls)$('#clothHulls').onchange=e=>{this.showHulls=e.target.checked;this.overlay.draw();};
    $('#clothStress').onchange=e=>{this.showMarkers=e.target.checked;this.overlay.draw();};
    this.panel.onclick=e=>{
      const b=e.target.closest('button');
      if(!b)return;
      if(b.dataset.mark)this.mark(b.dataset.mark);
      if(b.dataset.hull!=null){
        const i=+b.dataset.hull;
        this.showHulls=$('#clothHulls').checked=true;
        this.selectedHull=i;
        this.setCamera(fitCapsules(this.camera,this.data.hulls[i].map(a=>({a,b:a,radius:.04}))));
      }
      if(b.dataset.volume!=null)this.choose(+b.dataset.volume);
      if(b.id==='clothCloseUp')this.setCamera(fitCapsules(this.camera,[this.volumes[this.active]]));
    };
    const finish=$('.dialog-actions [data-action="dismiss"]',this.dialog);
    if(finish&&!this.edit){finish.textContent='关闭';finish.setAttribute('aria-label','关闭');}
  }
  bindFrame(){
    super.bindFrame();
    let start;
    this.frame.addEventListener('pointerdown',e=>{
      start=e.button===0&&!e.altKey&&!e.shiftKey?[e.clientX,e.clientY]:null;
    });
    this.frame.addEventListener('pointerup',e=>{
      if(start&&dist(start,[e.clientX,e.clientY])<4)this.pickAt(e);
      start=null;
    });
  }
  pickAt(e){
    if(!this.showCapsules||this.camera!==this.drawnCamera)return;
    if(this.edit?.picking){this.edit.pick(e);return;}
    const index=pickCapsule(this.overlay.g,this.overlay.hits||[],e);
    if(index>=0)this.choose(index);
  }
  choose(index){
    if(this.edit)this.edit.end='A';
    this.active=index;this.showCapsules=$('#clothVolumes').checked=true;
    this.fields('volumes');
    if(this.edit)this.panel.scrollTop=0;
    else $('[data-volume].on',this.panel)?.scrollIntoView({block:'nearest'});
  }
  mark(kind){
    const point=this.data.markers.find(m=>m.kind===kind).position;
    const hit=this.data.stats[kind];
    this.active=this.edit?.dirty?-1:hit?.capsule??-1;
    this.showMarkers=$('#clothStress').checked=true;
    this.setCamera(frameRegion(this.camera,point,.24));
  }
  stats(){
    const {stats:s,solved}=this.data;
    if(!solved)return '<p class="hint">还没有布料求解记录。请先步进一帧。</p>';
    const gap=key=>{
      const hit=s[key];
      const label=key==='pinOverlap'?'固定点':'自由点';
      return hit?`<button class="cloth-hit" data-mark="${key}">${label} #${hit.point} · ${hitLabel(hit)} <b>${length(hit.depth)}</b></button>`:
        cell(label+'穿透','未检出');
    };
    return `<h3>最大相对伸长</h3>
      <button class="cloth-peak" data-mark="edgeCenter" ${s.stretch>0?'':'disabled'}>
        <b>${(s.stretch*100).toFixed(2)}%</b>${s.stretch>0?'边 '+s.edge.join(' → ')+' · 定位':'没有拉长的边'}</button>
      <p class="hint">对比静止边长，表示几何拉伸。亮线标出该边。</p>
      <h3>穿透最深处</h3>${gap('pinOverlap')}${gap('overlap')}
      ${cell('接触投影次数',s.contacts)}
      ${s.worldContacts!=null?cell('场景接触投影',s.worldContacts):''}
      ${this.data.hulls?.length?`<h3>蒙皮凸体 · 含布料厚度</h3>
        ${s.hullSamples.map((count,i)=>`<button class="cloth-hit" data-hull="${i}">
        <span class="clip">${i+1} · ${esc(this.data.settings.hulls[i].join(' + '))}</span> <b>${count} 点</b></button>`).join('')}`:''}
      <h3>模拟网格</h3>
      ${cell('模拟点 / 固定点',s.points+' / '+s.pins)}${cell('约束边 / 弯折铰链',s.edges+' / '+s.hinges)}
      ${cell('峰值速度',num(s.peakSpeed)+' m/s')}${cell('质量',num(s.mass)+' kg')}
      ${s.proxy?cell('渲染点',s.visualPoints)+cell('最大绑定距离',length(s.maxBindDistance)):''}
      ${cell('重置次数',s.resets)}<p class="hint">${esc(s.proxy||this.data.model)}</p>`;
  }
  capsules(){
    const c=this.volumes[this.active],controls=this.edit?.controls()||'';
    if(!this.volumes.length)return controls+'<p class="hint">这件布料没有配置碰撞胶囊。</p>';
    const list=this.volumes.map((v,i)=>`<button class="cloth-item ${i===this.active?'on':''}" data-volume="${i}">
      <b>${i+1}</b><span class="clip">${esc(name(v,i))}</span><span>${length(v.radius)}</span></button>`).join('');
    return controls+(c?`<h3>胶囊 ${c.index+1} <button id="clothCloseUp">聚焦</button></h3>
        <div id="capMetrics">${this.metrics(c)}</div>`:
        '<p class="hint">选中胶囊查看世界坐标。序号从 1 起。</p>')+list;
  }
  metrics(c){
    return `
        ${cell('半径',length(c.radius))}${cell('两端距离',length(dist(c.a,c.b)))}
        ${cell('A · m',c.a.map(num).join('　'))}${cell('B · m',c.b.map(num).join('　'))}`;
  }
  fields(tab){
    this.tab=tab;
    this.selectedHull=-1;
    if(tab==='stats'){this.active=-1;if(this.edit)this.edit.picking=false;}
    this.frame.classList.toggle('sampling',!!this.edit?.picking);
    $('#lightAim').textContent=this.edit?.picking?' · 点骨骼原点吸附':' · '+this.aimHint;
    $('[data-light-tab="volumes"]',this.desk).textContent='碰撞胶囊 · '+this.volumes.length;
    for(const b of $$('[data-light-tab]',this.desk)){
      const on=b.dataset.lightTab===tab;
      b.classList.toggle('on',on);b.setAttribute('aria-pressed',on);
    }
    this.panel.innerHTML=tab==='stats'?this.stats():this.capsules();
    this.overlay.draw();
  }
  reset(){this.edit?.reset();}
  proposal(){
    const hint=this.edit?.dirty?'胶囊试调 · 布面与伸长仍为原现场，应用后请重跑核对。':
      '冻结帧 · '+(this.edit?'场景布料 · 选中胶囊可试调':'运行时布料 · 仅观察，不推进模拟');
    return {request:this.baseRequest(),changes:this.edit?.changes||[],hint};
  }
  async render(request,canvas){
    // Editing a guide never advances the cloth or changes the game image.
    if(this.drawnCamera===request.camera3d)return this.frameResult;
    const result=await super.render(request,canvas);
    if(this.desk.isConnected){this.frameResult=result;this.drawnCamera=request.camera3d;this.overlay.draw();}
    return result;
  }
  histogram(){}
  close(){this.overlay.close();super.close();}
}
