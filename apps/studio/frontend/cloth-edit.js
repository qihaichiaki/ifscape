// Author only the sparse instance's capsule array. All geometry here is a
// preview; strains, contact counts and cloth vertices stay at the held tick.
import {$,esc,num,errorLabel} from './ui.js';
import {same} from './trial.js';
import {sample} from './motion-data.js';
import {pose,world,combine,add} from './geometry.js';

const node=(c,end)=>end==='A'?c.nodeA||'':c.nodeB??c.nodeA??'';
const offset=(c,end)=>end==='A'?c.a:c.b||c.a;
const vector=v=>v.map(Math.fround);
const normalized=c=>[node(c,'A'),node(c,'B'),vector(c.a),vector(c.b||c.a),Math.fround(c.radius)];
const names=caps=>[...new Set(caps.flatMap(c=>[c.nodeA,c.nodeB]).filter(Boolean))];

export async function rigFor(app,data){
  if(!data.path||app.review.active)return;
  if(!same(data.authored.map(normalized),data.settings.capsules?.map(normalized)||[]))return;
  const mesh=app.player.last.entities[data.parent]?.mesh;
  if(!mesh||mesh.model?.startsWith('@')||mesh.instances)return {};
  const query={info:true,skeleton:true,nodeFrames:names(data.authored)};
  const {motion}=await sample(app.player.api,{id:data.parent},query);
  return motion;
}

export function worldCapsules(caps,origin,frames){
  const at=(key,v)=>{
    if(!key)return world(origin,v);
    const m=frames.get(key);
    if(!m)throw Error('找不到骨骼 '+key+'。');
    return add(m[3],combine(m,v));
  };
  return caps.map((item,index)=>{
    const nodeA=node(item,'A'),nodeB=node(item,'B');
    return {index,nodeA,nodeB,radius:item.radius,a:at(nodeA,item.a),b:at(nodeB,item.b||item.a)};
  });
}

export class CapsuleEdit{
  constructor(trial,rig){
    this.t=trial;this.rig=rig;
    this.origin=pose(trial.live.entities,trial.id);
    this.frames=new Map(Object.entries(rig.nodeFrames||{}));
    this.original=trial.data.authored;
    this.reset();
  }
  reset(){
    this.caps=structuredClone(this.original);
    this.t.volumes=this.t.data.capsules;
    this.t.active=-1;
    this.end='A';this.picking=false;this.pending=null;
  }
  get selected(){return this.caps[this.t.active];}
  get dirty(){return !same(this.caps,this.original);}
  get changes(){
    if(this.pending)throw Error('正在读取骨骼，请稍后。');
    return this.dirty?[{path:this.t.data.path,value:this.caps}]:[];
  }
  options(){
    if(!this.rig.nodes)return '';
    const key=node(this.selected,this.end);
    const rows=this.rig.nodes.filter(([parent])=>parent!==-2).map(([,id])=>id);
    if(key&&!rows.includes(key))rows.unshift(key);
    return `<div class="cap-row"><select id="capNode" aria-label="端点挂骨">
      <option value="">布料局部</option>${rows.map(id=>{
        const label=this.rig.nodeLabels?.[id];
        return `<option value="${esc(id)}" ${key===id?'selected':''}>${esc(label?id+' '+label:id)}</option>`;
      }).join('')}</select>
      <button id="capPick" aria-pressed="${this.picking}" class="${this.picking?'on':''}">${this.picking?'取消拾取':'点选骨骼'}</button></div>`;
  }
  controls(){
    const c=this.selected;
    const head=`<div class="cap-row"><button id="capAdd" ${this.caps.length>=32?'disabled':''}>＋ 胶囊</button>
      ${c?'<button id="capRemove">删除所选</button>':''}
      <span class="push">${this.caps.length} / 32</span></div>`;
    if(!c)return head;
    return head+`<div id="capEdit">
      <label class="cap-row">半径 · mm
        <input type="number" required step="any" min="0.001" max="100000" id="capRadius"
          aria-label="半径 mm" value="${num(c.radius*1000)}"></label>
      <div class="cap-row">${['A','B'].map(k=>`<button data-end="${k}" aria-pressed="${this.end===k}"
        class="${this.end===k?'on':''}">端点 ${k}</button>`).join('')}
        <button id="capPoint">归零偏移</button></div>
      ${this.options()}
      <div class="motion-vectors">${offset(c,this.end).map((n,i)=>`<label>${'XYZ'[i]}
        <input data-cap-axis="${i}" aria-label="端点局部偏移 ${'XYZ'[i]}" type="number" required step="any" value="${num(n)}"></label>`).join('')}</div>
      <p class="hint">${this.picking?'点画面里的节点，端点会吸附到骨骼原点。':
        '偏移用局部坐标。选骨会归零偏移。只有 A 时是球。'}</p></div>`;
  }
  draw(g){
    if(!this.picking||!this.selected)return;
    const {nodes,skeleton}=this.rig;
    g.skeleton(nodes,skeleton,node(this.selected,this.end));
    const i=this.hover;
    if(i==null)return;
    const p=g.lens.project(skeleton[i]);
    if(p){
      g.dot(p,5,'#fdc973');
      g.text(add(p,[0,-15*g.u]),nodes[i][1],'#fdc973');
    }
  }
  pick(e){
    const {nodes,skeleton}=this.rig;
    const index=this.t.overlay.g.nearestBone(e,nodes,skeleton);
    if(index===undefined){this.t.fail('请点选骨骼上的亮点。');return;}
    this.attach(nodes[index][1]);
  }
  assign(c,end,xyz,key=node(c,end)){
    // Editing A of a segment must not move an implicit B. A single
    // sphere, however, stays spherical until B is explicitly placed.
    if(end==='A'&&(c.b||c.nodeB!==undefined)){
      if(!c.b&&!same(xyz,c.a))c.b=[...c.a];
      if(c.nodeB===undefined&&key!==node(c,end))c.nodeB=node(c,end);
    }
    if(node(c,end)!==key)c['node'+end]=key;
    c[end.toLowerCase()]=xyz;
  }
  async attach(key){
    const t=this.t,c=this.selected,end=this.end,token=this.pending={};
    t.apply.disabled=true;
    try{
      if(key&&!this.frames.has(key)){
        const {motion}=await sample(t.player.api,{id:t.data.parent},{nodeFrames:[key]});
        this.frames.set(key,motion.nodeFrames[key]);
      }
      if(!t.desk.isConnected||t.stale()||this.pending!==token||c!==this.selected||end!==this.end)return;
      this.pending=null;this.picking=false;
      this.assign(c,end,[0,0,0],key);
      this.update();
    }catch(e){t.fail(errorLabel(e));}
    finally{if(this.pending===token)this.pending=null;}
  }
  update(fields=true){
    const t=this.t;
    t.volumes=worldCapsules(this.caps,this.origin,this.frames);
    t.showCapsules=$('#clothVolumes').checked=true;
    if(fields)t.fields('volumes');
    else{
      const active=t.volumes[t.active];
      $('#capMetrics').innerHTML=t.metrics(active);
      $('.cloth-item.on span:last-child',t.panel).textContent=num(active.radius*1000)+' mm';
      t.overlay.draw();
    }
    t.schedule();
  }
  bind(){
    const t=this.t;
    t.frame.addEventListener('pointermove',e=>{
      if(!this.picking||e.buttons)return;
      const i=t.overlay.g.nearestBone(e,this.rig.nodes,this.rig.skeleton);
      if(this.hover!==i){this.hover=i;t.overlay.draw();}
    });
    t.frame.addEventListener('pointerleave',()=>{
      if(this.hover!=null){this.hover=null;t.overlay.draw();}
    });
    t.panel.onchange=e=>{
      if(e.target.id==='capNode')this.attach(e.target.value);
    };
    t.panel.oninput=e=>{
      const input=e.target,c=this.selected;
      if(!c||input.type!=='number')return;
      if(!input.validity.valid){t.schedule();return;}
      if(input.id==='capRadius')c.radius=input.valueAsNumber/1000;
      else if(input.dataset.capAxis!=null){
        const value=[...offset(c,this.end)];
        value[+input.dataset.capAxis]=input.valueAsNumber;
        this.assign(c,this.end,value);
      }else return;
      this.update(false);
    };
    t.panel.addEventListener('click',e=>{
      const b=e.target.closest('button');
      if(!b)return;
      const c=this.selected;
      if(b.id==='capAdd'&&this.caps.length<32){
        this.caps.push({a:[0,0,0],radius:.06});t.active=this.caps.length-1;
        this.end='A';this.picking=!!this.rig.nodes;
      }else if(!c)return;
      else if(b.id==='capRemove'){
        this.caps.splice(t.active,1);t.active=Math.min(t.active,this.caps.length-1);this.picking=false;
      }else if(b.id==='capPoint')this.assign(c,this.end,[0,0,0]);
      else if(b.id==='capPick')this.picking=!this.picking;
      else if(b.dataset.end)this.end=b.dataset.end;
      else return;
      this.update();
    });
  }
}
