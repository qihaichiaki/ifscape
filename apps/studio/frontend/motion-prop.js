// A visual ghost uses the exact local TRS sent to compose. No scene,
// actor animation or asset is changed by selecting and scrubbing a prop.
import {$,esc,errorLabel,uid} from './ui.js';
import {add,sub,mul,unit,dist,rad,cameraBasis,midpoint} from './geometry.js';

const axes=['X','Y','Z'];
const vectors=(key,name,values)=>`<div class="motion-vectors">${axes.map((axis,i)=>`
  <label>${axis}<input type="number" step="any" required data-prop="${key}" data-axis="${i}"
  aria-label="道具${name} ${axis}" value="${values[i]}"></label>`).join('')}</div>`;

export function propPanel(t){
  if(!t.source||t.take?.run||t.s.document.instances?.[t.id]?.path||
     t.s.document.values.entities[t.id]?.mesh?.instances)return '';
  const prop=t.prop;
  return `<details id="propTools" ${t.showProps?'open':''}>
    <summary>试挂道具${prop?' · '+esc(prop.key.split('/').at(-1)):''}</summary>
    <div><button id="propSolo" aria-pressed="${!!t.propHidden}" class="${t.propHidden?'on':''}">单看角色</button>
      <button id="propDetail">近看挂点</button></div>
    <input type="search" id="propFilter" autocomplete="off" placeholder="搜索模型或场景对象"
      aria-label="搜索道具" value="${esc(t.propSearch)}">
    <select id="propSource" aria-label="道具来源"></select>
    ${prop?`<p class="hint">上方调偏移，下方调局部旋转 (°) 和缩放。</p>
      ${vectors('rotation','旋转',prop.rotation)}${vectors('scale','缩放',prop.scale)}
      <div>${prop.existing?'<button id="propKeep" title="换算当前开局世界姿态所需的偏移、旋转和缩放">沿用原姿态</button>':''}
      <button id="propApply" class="primary">挂到 ${esc(t.sockets[t.active].node)}</button></div>
      <small>只提交道具，动作试调另行应用。</small>`:
      '<p class="hint">新建模型或改挂场景对象。随动作预览，确认后才改动草稿。</p>'}
  </details>`;
}

function choices(t){
  const {document:doc,assets}=t.s,rows=doc.values.entities;
  const forbidden=new Set();
  for(let p=t.id;p;p=rows[p].parent)forbidden.add(p);
  const matches=(t.propSearch||'').toLowerCase().split(/\s+/);
  const match=(kind,key)=>t.prop?.value===kind+key||matches.every(q=>key.toLowerCase().includes(q));
  const group=(label,kind,keys)=>{
    const selected=t.prop?.value||'',items=[];
    for(const key of keys){
      if(items.length===48)break;
      if(!match(kind,key))continue;
      items.push(key);
    }
    if(selected.startsWith(kind)&&!items.includes(t.prop.key))items.unshift(t.prop.key);
    if(!items.length)return '';
    return `<optgroup label="${label}">${items.map(k=>
      `<option value="${esc(kind+k)}" title="${esc(k)}" ${kind+k===selected?'selected':''}>${esc(kind==='+'?k.slice(7):k)}</option>`
    ).join('')}</optgroup>`;
  };
  function* existing(){
    for(const id in rows){
      const row=rows[id];
      if(!forbidden.has(id)&&row.visible&&!row.body3d&&!row.body2d&&!doc.instances?.[id]?.path&&
         (row.mesh||row.light)&&!row.mesh?.instances)yield id;
    }
  }
  const models=assets.filter(f=>['glb','gltf'].includes(f.type)&&f.path.startsWith('assets/')).map(f=>f.path);
  const options=group('新模型','+',models)+group('已有对象','=',existing());
  $('#propSource').innerHTML=`<option value="">${options?'不挂道具':'没有匹配的道具'}</option>`+options;
}

function assembly(rows,key){
  const ids=new Map([[key,0]]),children=new Map();
  for(const id in rows){
    const parent=rows[id].parent;
    if(parent){
      if(!children.has(parent))children.set(parent,[]);
      children.get(parent).push(id);
    }
  }
  for(const id of ids.keys())for(const child of children.get(id)||[]){
    if(ids.size>=64)throw Error('试挂一次最多预览含 64 个对象的层级。');
    ids.set(child,ids.size);
  }
  return ids;
}

function choose(t,value){
  t.prop=null;
  if(value){
    const key=value.slice(1),rows=t.s.document.values.entities,existing=value.startsWith('=');
    const prop={value,key,existing,temp:'prop_'+uid(),rotation:[0,0,0],scale:[1,1,1]};
    if(existing){
      const object=rows[key],socket=t.sockets[t.active];
      prop.ids=assembly(rows,key);
      prop.scale=[...object.scale];
      if(object.parent===t.id&&object.parentNode===socket.node){
        socket.offset=[...object.position];prop.rotation=[...object.rotation];
      }
    }
    t.prop=prop;
  }
  t.invalidate();t.fields('bones');
}

function placement(t){
  const socket=t.sockets[t.active],{rotation,scale}=t.prop;
  return {parent:t.id,parentNode:socket.node,local:{position:socket.offset,rotation,scale}};
}

export function previewProp(t,request){
  const {prop}=t;
  if(!prop||t.take?.run)return;
  const {parent,parentNode,local}=placement(t);
  const root={parent,parentNode,...local};
  if(!prop.existing){
    request.additions=[{id:prop.temp,...root,mesh:{model:prop.key}}];return;
  }
  const rows=t.s.document.values.entities;
  request.hidden=[...new Set([...request.hidden,...prop.ids.keys()])];
  request.additions=Array.from(prop.ids,([key,index])=>{
    const {parent,position,rotation,scale,parentNode,mesh,light,probe,visible}=rows[key];
    const tr=index?{parent:prop.temp+prop.ids.get(parent),position,rotation,scale,parentNode}:root;
    return {id:prop.temp+index,...tr,...(visible?{mesh,light,probe}:{})};
  });
}

async function keep(t){
  const prop=t.prop,slot=t.sockets[t.active];
  const args={reparent:{ids:[prop.key],parent:t.id,parentNode:slot.node}};
  const plan=await t.app.op('plan',args,t.s.revision,e=>t.fail(errorLabel(e)));
  if(plan&&t.prop===prop&&slot===t.sockets[t.active]&&t.desk.isConnected&&!t.stale()){
    const row=plan.moved[0];
    slot.offset=row.position;prop.rotation=row.rotation;prop.scale=row.scale;
    t.invalidate();t.fields('bones');
  }
}

async function commit(t){
  if(t.saving||t.committing||!t.prop)return;
  t.stopClock();t.committing=true;
  try{
    if(!await t.draw()||!t.desk.isConnected||t.stale()||!t.prop)return;
    t.saving=true;
    const {parent,parentNode,local}=placement(t),prop=t.prop;
    const change=prop.existing?{reparent:{ids:[prop.key],parent,parentNode,local}}:
      {add:[{source:prop.key,parent,parentNode,...local}]};
    const result=await t.app.op('compose',{...change,label:'挂接道具'},t.s.revision,
      e=>t.fail(e.info?.issues?.[0]?.message||errorLabel(e)));
    if(!result||!t.desk.isConnected)return;
    t.dialog.close();
    t.app.toast('已挂到 '+parent+' · '+parentNode+'。可在检查器调整偏移或摘下。');
  }finally{t.saving=t.committing=false;}
}

function solo(t,button){
  if(t.propHidden)t.propHidden=null;
  else{
    const rows=t.live.entities,hidden=new Set(t.hidden);
    for(const id in rows){
      if(!rows[id].mesh)continue;
      let parent=id;
      while(parent&&parent!==t.id)parent=rows[parent]?.parent;
      if(!parent)hidden.add(id);
      if(hidden.size>4096){t.fail('同屏模型过多，请在分区源场景中试挂。');return;}
    }
    t.propHidden=[...hidden];
  }
  button.classList.toggle('on',!!t.propHidden);
  button.setAttribute('aria-pressed',!!t.propHidden);
  t.baseCamera=null;t.schedule();
}

async function detail(t){
  t.stopClock();
  if((!t.lastPose||t.rendering||t.pending)&&!await t.draw())return;
  const point=t.lastPose.points[t.active],camera=t.camera;
  const origin=t.lastPose.nodeFrames?.[t.sockets[t.active].node]?.[3]||point;
  const target=midpoint(point,origin),span=Math.max(.65,dist(point,origin)*1.8);
  const d=Math.max(camera.near*1.5,camera.ortho?dist(camera.eye,camera.target):span*.5/Math.tan(rad(camera.fov)/2));
  t.setCamera({...camera,target,height:span,eye:sub(target,mul(cameraBasis(camera).front,d))});
}

export function socketAxes(t,g,pose){
  const point=pose.points?.[t.active],key=t.sockets[t.active]?.node;
  const columns=pose.nodeFrames?.[key];
  if(!columns||!point||!g.lens.project(point))return;
  const size=g.lens.pixel(point)*g.u*46;
  for(const [i,color] of ['#ff8381','#6deb94','#85b8ff'].entries()){
    const end=add(point,mul(unit(columns[i]),size)),label=g.lens.project(end);
    g.line(point,end,'#0d141eae',4);g.line(point,end,color,2);
    if(label)g.text(label,axes[i],color);
  }
}

export function bindProp(t){
  const tools=$('#propTools',t.panel);
  if(!tools)return;
  const populate=()=>{if(tools.open&&!$('#propSource').options.length)choices(t);};
  tools.ontoggle=()=>{if(tools.isConnected){t.showProps=tools.open;populate();}};
  $('#propSolo').onclick=e=>solo(t,e.currentTarget);
  $('#propDetail').onclick=()=>detail(t);
  populate();
  tools.oninput=e=>{
    const input=e.target;
    e.stopPropagation();
    if(input.id==='propFilter'){t.propSearch=input.value;choices(t);return;}
    t.stopClock();
    if(input.id==='propSource'){
      try{choose(t,input.value);}catch(error){t.fields('bones');t.fail(errorLabel(error));}
    }else if(input.dataset.prop){
      if(input.checkValidity())t.prop[input.dataset.prop][+input.dataset.axis]=input.valueAsNumber;
      t.schedule();
    }
  };
  if($('#propKeep'))$('#propKeep').onclick=()=>keep(t);
  if($('#propApply'))$('#propApply').onclick=()=>commit(t);
}
