// A visual ghost uses the exact local TRS sent to compose. No scene,
// actor animation or asset is changed by selecting and scrubbing a prop.
import {$,esc,errorLabel,uid} from './ui.js';
import {add,sub,mul,unit,dist,midpoint,pose} from './geometry.js';
import {same} from './trial.js';
import {visualGroup} from './placement.js';
import {drawCapsules,frameRegion} from './cloth-guides.js';
import {worldCapsules} from './cloth-edit.js';
import {bindOutfit,outfitPanel} from './motion-outfit.js';
import {bindGrip,editProp,gripPanel,pickingActor,placeGrip} from './motion-grip.js';

const axes=['X','Y','Z'];
const vectors=(key,name,values)=>`<div class="motion-vectors">${axes.map((axis,i)=>`
  <label>${axis}<input type="number" step="any" required data-prop="${key}" data-axis="${i}"
  aria-label="道具${name} ${axis}" value="${values[i]}"></label>`).join('')}</div>`;

export function propPanel(t){
  if(!t.source||t.take?.run||t.s.document.instances?.[t.id]?.path||
     t.s.document.values.entities[t.id]?.mesh?.instances)return '';
  const prop=t.prop,queue=t.props,count=queue.length+(prop?1:0);
  const apply='<button id="propApply" class="primary">'+(count===1&&prop?'挂到 '+esc(t.sockets[t.active].node):'装配 '+count+' 件')+'</button>';
  return `<details id="propTools" ${t.showProps?'open':''}>
    <summary>试挂道具${count?' · '+count+' 件':''}</summary>
    ${queue.length?`<section class="prop-batch">${queue.map(({prop:p,placement:m},i)=>`<div>
      <button class="clip" data-recall="${i}" title="继续调整">${esc(p.key.split('/').at(-1).replace(/^prefab:/,''))} · ${esc(m.parentNode)}</button>
      <button data-discard="${i}" aria-label="移除第 ${i+1} 件">×</button></div>`).join('')}</section>`:''}
    <div><button id="propSolo" aria-pressed="${!!t.propHidden}" class="${t.propHidden?'on':''}">单看角色</button>
      <button id="propDetail">近看挂点</button></div>
    <input type="search" id="propFilter" autocomplete="off" placeholder="搜索预制件、模型或场景对象"
      aria-label="搜索道具" value="${esc(t.propSearch)}">
    <select id="propSource" aria-label="道具来源"></select>
    ${t.propIssue?`<p class="hint error" role="alert">${esc(t.propIssue)}</p>`:''}
    ${prop?`${gripPanel()}
      ${vectors('rotation','旋转',prop.rotation)}${vectors('scale','缩放',prop.scale)}
      <div>${prop.existing?'<button id="propKeep" title="换算当前开局世界姿态所需的偏移、旋转和缩放">沿用原姿态</button>':
      '<button id="propQueue" title="保留这件，继续试挂另一件">＋ 再挂一件</button>'}${apply}</div>
      <small>${prop.entry?.visual.mesh?.cloth?'布料只预览绑定姿势，应用后重跑检查。':'只提交道具，动作试调另行应用。'}</small>`:
      queue.length?`<div>${apply}</div><small>点上方条目继续调整。一起提交，整体撤销。</small>`:
      '<p class="hint">选新道具或改挂场景对象。Alt 点画面上的骨骼更换挂点。</p>'}
    ${outfitPanel()}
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
      `<option value="${esc(kind+k)}" title="${esc(k)}" ${kind+k===selected?'selected':''}>${esc(kind==='='?k:k.slice(7))}</option>`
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
  const prefabs=t.s.catalog.filter(v=>v.kind==='prefab'&&!v.attachment?.rigid).map(v=>v.source);
  const options=group('预制件','*',prefabs)+group('新模型','+',models)+(t.props.length?'':group('已有对象','=',existing()));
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

async function choose(t,value){
  const token=t.propChoice={};
  t.propIssue='';
  let next=null;
  if(value){
    const key=value.slice(1),rows=t.s.document.values.entities,existing=value.startsWith('=');
    const prop={value,key,existing,temp:'prop_'+uid(),rotation:[0,0,0],scale:[1,1,1]};
    if(value.startsWith('*')){
      const book=t.app.panels.catalog,card=book.cards.get(key);
      if(!card)throw Error('布景目录已变化，请重新打开。');
      const entry=await book.prepare(card);
      if(!t.desk.isConnected||t.propChoice!==token)return;
      if(t.stale())throw Error('画面已刷新，请重新打开。');
      if(entry.attachment.rigid)throw Error('刚体必须是根对象，不能挂到骨骼。');
      if(entry.memberCount>=64)throw Error('道具层级过大，一次最多能试挂 64 个节点。');
      prop.entry=entry;
      const socket=t.sockets[t.active],hint=entry.attachment.node||rows[t.id]?.properties?.[entry.label+'Socket'];
      if(hint&&t.meta.nodes.some(([parent,name])=>parent!==-2&&name===hint))socket.node=hint;
      socket.offset=[...entry.attachment.position];
      if(entry.visual.rotation)prop.rotation=[...entry.visual.rotation];
      if(entry.visual.scale)prop.scale=[...entry.visual.scale];
    }else if(existing){
      const object=rows[key],socket=t.sockets[t.active];
      prop.ids=assembly(rows,key);
      prop.scale=[...object.scale];
      if(object.parent===t.id&&object.parentNode===socket.node){
        socket.offset=[...object.position];prop.rotation=[...object.rotation];
      }
    }
    next=prop;
  }
  t.prop=next;
  t.invalidate();t.fields('bones');
}

function placement(t){
  const socket=t.sockets[t.active],{rotation,scale}=t.prop;
  return {parent:t.id,parentNode:socket.node,local:{position:[...socket.offset],rotation:[...rotation],scale:[...scale]}};
}

function batch(t){
  return t.prop?[...t.props,{prop:t.prop,placement:placement(t)}]:t.props;
}

function additions({prop,placement}){
  const {parent,parentNode,local}=placement;
  const transform={id:prop.temp,parent,parentNode,...local};
  if(!prop.entry)return [{...transform,mesh:{model:prop.key}}];
  return visualGroup(prop.entry,{...prop.entry.visual,...transform}).map(row=>{
    const {id,parent,parentNode,position,rotation,scale,mesh,light,probe}=row;
    return {id,parent,parentNode,position,rotation,scale,mesh,light,probe};
  });
}

function stage({prop,placement}){
  const {parent,parentNode,local}=placement,entry=prop.entry;
  const item={source:prop.key,parent,parentNode};
  if(prop.capsules)item.capsules=prop.capsules;
  if(prop.hulls)item.hulls=prop.hulls;
  for(const key of Object.keys(local)){
    const fallback=key==='position'?entry?.attachment.position:entry?.visual[key]||
      (key==='scale'?[1,1,1]:[0,0,0]);
    if(!entry||!same(local[key],fallback))item[key]=local[key];
  }
  if(prop.grip){
    item.grip=prop.grip;
    item.position=sub(local.position,placeGrip(prop));
  }
  return item;
}

export function previewProp(t,request){
  const {prop}=t;
  if(!prop&&!t.props.length||t.take?.run)return;
  if(pickingActor(t)){
    if(prop.existing)request.hidden=[...new Set([...request.hidden,...prop.ids.keys()])];
    return;
  }
  if(!prop?.existing){
    request.additions=batch(t).flatMap(additions);
    if(request.additions.length>64)throw Error('道具及子节点合计最多 64 个。请减少本批件数。');
    const cloth=prop?.entry?.visual.mesh?.cloth;
    if(cloth?.capsules&&request.motion.skeleton){
      const nodes=new Set(request.motion.nodeFrames);
      for(const c of cloth.capsules){
        if(c.nodeA)nodes.add(c.nodeA);
        if(c.nodeB)nodes.add(c.nodeB);
      }
      if(nodes.size<=64)request.motion.nodeFrames=[...nodes];
    }
    return;
  }
  const {parent,parentNode,local}=placement(t);
  const root={parent,parentNode,...local};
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
  if(t.saving||t.committing||!t.prop&&!t.props.length)return;
  if(t.pickingGrip){t.app.toast('请先完成选点，或按 Esc 取消。');return;}
  t.stopClock();t.committing=true;
  try{
    if(!await t.draw()||!t.desk.isConnected||t.stale()||!t.prop&&!t.props.length)return;
    t.saving=true;
    const list=batch(t),{parent,parentNode,local}=list[0].placement;
    const change=t.prop?.existing?{reparent:{ids:[t.prop.key],parent,parentNode,local}}:
      {add:list.map(stage)};
    const result=await t.app.op('compose',{...change,label:'挂接道具'},t.s.revision,
      e=>t.fail(e.info?.issues?.[0]?.message||errorLabel(e)));
    if(!result||!t.desk.isConnected)return;
    t.dialog.close();
    t.app.toast(list.length>1?'已装配 '+list.length+' 件道具。Ctrl + Z 整体撤销。':
      '已挂到 '+parent+' · '+parentNode+'。可在检查器调整偏移或摘下。');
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
  t.setCamera(frameRegion(camera,target,span/2.7));
}

function propVolumes(t,g,nodeFrames){
  const caps=t.prop.entry?.visual.mesh?.cloth?.capsules;
  if(!caps?.length||pickingActor(t))return;
  const frames=new Map(Object.entries(nodeFrames));
  if(caps.some(c=>c.nodeA&&!frames.has(c.nodeA)||c.nodeB&&!frames.has(c.nodeB)))return;
  const {parentNode,local}=placement(t),parentNodeFrame=frames.get(parentNode);
  const origin=pose({item:{parentNode,parentNodeFrame,...local}},'item');
  drawCapsules(g,worldCapsules(caps,origin,frames));
}

export function socketAxes(t,g,pose){
  const point=pose.points?.[t.active],key=t.sockets[t.active]?.node;
  const columns=pose.nodeFrames?.[key];
  if(!columns||!point||!g.lens.project(point))return;
  propVolumes(t,g,pose.nodeFrames);
  if(t.gripTool&&$('#propTools[open]',t.panel))return;
  const size=g.lens.pixel(point)*g.u*46;
  for(const [i,color] of ['#ff8381','#6deb94','#85b8ff'].entries()){
    const end=add(point,mul(unit(columns[i]),size)),label=g.lens.project(end);
    g.line(point,end,'#0d141eae',4);g.line(point,end,color,2);
    if(label)g.text(label,axes[i],color);
  }
}

function queue(t){
  if(!t.prop||t.prop.existing||t.props.length>=63)return;
  const slot=t.sockets[t.active];
  t.props.push({prop:t.prop,placement:placement(t)});
  t.prop=null;t.propSearch='';slot.offset=[0,0,0];
}

async function loadOutfit(t,items,current){
  const rows=[],book=t.app.panels.catalog;
  let count=0;
  for(const item of items){
    const card=book.cards.get(item.source);
    if(!card)throw Error('找不到 '+item.source+'。请刷新资源。');
    let entry=await book.prepare(card);
    if(!current())return;
    count+=1+(entry.memberCount||0);
    if(count>64)throw Error('试挂的物件与子级合计不能超过 64 个。');
    const prefab=entry.kind==='prefab',key=entry.source;
    if(item.capsules||item.hulls){
      const mesh=entry.visual.mesh,cloth={...mesh.cloth};
      if(item.capsules)cloth.capsules=item.capsules;
      if(item.hulls)cloth.hulls=item.hulls;
      entry={...entry,visual:{...entry.visual,mesh:{...mesh,cloth}}};
    }
    const rotation=item.rotation||entry.visual.rotation||[0,0,0],scale=item.scale||entry.visual.scale||[1,1,1];
    const prop={value:(prefab?'*':'+')+key,key,rotation:[...rotation],scale:[...scale],
      existing:false,temp:'prop_'+uid(),entry:prefab?entry:null,capsules:item.capsules,hulls:item.hulls,grip:item.grip};
    const position=item.grip?add(item.position||[0,0,0],placeGrip(prop)):
      item.position||entry.attachment?.position||[0,0,0];
    rows.push({prop,placement:{parent:t.id,parentNode:item.parentNode,local:{position,rotation,scale}}});
  }
  if(!current())return;
  const first=rows.shift();
  t.props=rows;t.prop=first.prop;t.propChoice=null;t.propIssue='';t.propSearch='';
  t.sockets[t.active]={node:first.placement.parentNode,offset:[...first.placement.local.position]};
  t.invalidate();t.fields('bones');
}

export function bindProp(t){
  const tools=$('#propTools',t.panel);
  if(!tools)return;
  bindGrip(t);
  bindOutfit(t,()=>batch(t).map(stage),(items,current)=>loadOutfit(t,items,current));
  const populate=()=>{if(tools.open&&!$('#propSource').options.length)choices(t);};
  tools.ontoggle=()=>{if(tools.isConnected){t.showProps=tools.open;populate();if(t.gripTool)t.schedule();}};
  $('#propSolo').onclick=e=>solo(t,e.currentTarget);
  $('#propDetail').onclick=()=>detail(t);
  tools.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.id==='propQueue'){
      const invalid=$('input[type="number"]:invalid',t.panel);
      if(invalid){invalid.reportValidity();return;}
      if(t.props.length>=63){t.fail('一次最多挂 64 件。');return;}
      queue(t);
    }else if(b.dataset.recall!=null){
      const [row]=t.props.splice(+b.dataset.recall,1);
      queue(t);t.prop=row.prop;
      t.sockets[t.active]={node:row.placement.parentNode,offset:[...row.placement.local.position]};
    }else if(b.dataset.discard!=null)t.props.splice(+b.dataset.discard,1);
    else return;
    t.stopClock();t.invalidate();t.fields('bones');
  };
  populate();
  tools.oninput=e=>{
    const input=e.target;
    e.stopPropagation();
    if(input.id==='propFilter'){t.propSearch=input.value;choices(t);return;}
    t.stopClock();
    if(input.id==='propSource'){
      for(const id of ['#propApply','#propQueue']){
        const button=$(id,tools);
        if(button)button.disabled=true;
      }
      choose(t,input.value).catch(error=>{
        if(t.desk.isConnected){t.propIssue=errorLabel(error);t.fields('bones');}
      });
    }else if(input.dataset.prop){
      if(input.checkValidity())editProp(t,input.dataset.prop,+input.dataset.axis,input.valueAsNumber);
      else t.schedule();
    }
  };
  if($('#propKeep'))$('#propKeep').onclick=()=>keep(t);
  if($('#propApply'))$('#propApply').onclick=()=>commit(t);
}
