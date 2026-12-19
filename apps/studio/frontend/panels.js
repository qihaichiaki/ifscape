import {$,$$,esc,icon,btn,titles,ptr,num,clock,fileUrl} from './ui.js';
import {bounds,roots} from './staging.js';
const kinds={glb:'cube',gltf:'cube',png:'image',wav:'audio',cpp:'code',hpp:'code',h:'code',lua:'code',json:'file'};
export const propNames={position:'位置',rotation:'旋转',scale:'缩放',visible:'可见',speed:'速度',strideCm:'步长 (cm)',ringCm:'鸣钟距离 (cm)'};
export class Panels{
  query='';collapsed=new Set();assetFilter='';assetType='all';logRows=[];hiddenGroups=new Set();
  constructor(app){
    this.app=app;
    this.roots=app.docks.panels;
    const tree=this.roots.get('tree');
    tree.innerHTML=`<div class="filter"><label>${icon('search',14)}<input id="find" placeholder="搜索对象" aria-label="搜索场景对象" autocomplete="off"></label><button title="展开所有层级" data-action="unfold">${icon('layers',15)}</button></div><div class="treebody scroll" role="tree"></div><div class="treefoot"></div>`;
    $('#find',tree).oninput=e=>{this.query=e.target.value;this.tree();};
    this.treeSize=new ResizeObserver(()=>this.revealSelection());
    this.treeSize.observe($('.treebody',tree));
    const assets=this.roots.get('assets');
    assets.innerHTML=`<div class="assetbar"><span class="crumb">${icon('folder',14)} 工程 <i>›</i> <span id="assetFolder">全部资源</span></span><div class="filter push"><label>${icon('search',14)}<input id="assetSearch" placeholder="筛选资源" aria-label="筛选资源"></label></div></div><div class="assetbody"><div class="assetnav scroll"></div><div class="assetgrid scroll"></div></div>`;
    $('#assetSearch',assets).oninput=e=>{this.assetFilter=e.target.value;this.assets();};
    const inspector=this.roots.get('inspector');
    inspector.classList.add('scroll');
    inspector.addEventListener('change',e=>this.commitInput(e.target));
    inspector.addEventListener('keydown',e=>{
      const input=e.target;
      if(input.hasAttribute('data-offset')&&e.key==='Enter'&&!e.isComposing){
        e.preventDefault();this.app.player.observer.arrange('offset');return;
      }
      if(!input.dataset.path||e.isComposing)return;
      if(e.key==='Enter'){e.preventDefault();input.blur();}
      if(e.key==='Escape'){input.value=input.defaultValue;input.blur();}
    });
    const consolePanel=this.roots.get('console');
    consolePanel.innerHTML=`<nav class="assetbar"><span class="muted">本机会话</span>${btn('clearLog','close','清空控制台','清空','push')}</nav><div class="log scroll"></div>`;
    const feedback=this.roots.get('feedback');
    feedback.classList.add('scroll');
    this.roots.get('history').classList.add('scroll');
  }
  refresh(prev){
    const s=this.app.state;
    if(!prev||prev.copy!==s.copy){
      this.query='';$('#find',this.roots.get('tree')).value='';
      this.collapsed.clear();this.assetType='all';this.assets();
    }
    const changed=!prev||prev.content!==s.content||prev.copy!==s.copy||prev.dirty!==s.dirty;
    const selected=!prev||prev.copy!==s.copy||JSON.stringify(prev.selectedIds)!==JSON.stringify(s.selectedIds);
    if(selected && s.selection){
      const all=s.document.values.entities,seen=new Set();
      for(let id=all[s.selection]?.parent;id&&!seen.has(id);id=all[id]?.parent){
        seen.add(id);this.collapsed.delete(id);
      }
    }
    if(changed||selected||prev.view.space!==s.view.space||
        JSON.stringify(prev.view.hidden)!==JSON.stringify(s.view.hidden)){
      this.tree();this.inspector();
      if(selected)this.revealSelection();
    }
    if(changed)this.history();
    this.time(this.app.player?.current()||{},true);
  }
  revealSelection(){
    const list=$('.treebody',this.roots.get('tree')),item=$('.node.primary-node',list);
    if(!item||!list.clientHeight)return;
    const row=item.getBoundingClientRect(),box=list.getBoundingClientRect();
    if(row.top<box.top)list.scrollTop-=Math.ceil(box.top-row.top);
    else if(row.bottom>box.bottom)list.scrollTop+=Math.ceil(row.bottom-box.bottom);
  }
  tree(){
    const s=this.app.state,root=this.roots.get('tree'),doc=s.document;
    const entities=Object.values(doc.values.entities),q=this.query.trim().toLowerCase();
    const groups=new Map();
    for(const e of entities){
      const k=e.parent||'';
      if(!groups.has(k))groups.set(k,[]);
      groups.get(k).push(e);
    }
    const label=e=>e.properties?.name||e.id;
    const direct=e=>!q||(label(e)+' '+e.id+' '+(e.prefab||'')).toLowerCase().includes(q);
    const match=e=>direct(e)||groups.get(e.id)?.some(match);
    const selected=s.selection;
    const render=(e,indent)=>{
      if(!match(e))return '';
      const children=groups.get(e.id)||[],open=!this.collapsed.has(e.id)||q;
      const type=e.light?'sun':e.prefab?'prefab':e.mesh?'cube':e.sprite?'image':'axis';
      const hidden=s.view.hidden.includes(e.id),isSelected=s.selectedIds.includes(e.id);
      const id=esc(e.id),name=esc(label(e));
      const changed=doc.changes.some(c=>c.path.startsWith('/entities/'+ptr(e.id)+'/'));
      const named=label(e)!==e.id;
      const row=`<div role="treeitem" tabindex="0" aria-selected="${isSelected}" class="node ${isSelected?'selected':''} ${selected===e.id?'primary-node':''} ${hidden?'dim':''} ${named?'named':''}" data-node="${id}" style="--indent:${indent}" title="${named?name+' · '+id:id}"><button class="fold" data-action="fold:${id}" aria-label="展开或折叠" ${children.length?'':'disabled'}>${children.length?icon(open?'down':'right',12):''}</button><span class="node-icon ${type}">${icon(type,15)}</span><span class="node-label clip"><span class="clip">${name}</span>${named?`<small class="clip">${id}</small>`:''}</span>${changed?'<i class="changed-dot"></i>':''}<span class="push"></span>${btn('eye:'+e.id,hidden?'invisible':'visible',hidden?'在场景中显示':'在场景中隐藏','','eye')}</div>`;
      return row+(open?children.map(v=>render(v,indent+1)).join(''):'');
    };
    const scene=doc.files[doc.files['game.json'].scene];
    const rows=(groups.get('')||[]).map(e=>render(e,1)).join('');
    $('.treebody',root).innerHTML=`<button class="root-node ${selected?'':'selected'}" data-action="root">${icon('scene',16)}<strong class="clip">${esc(scene.name)}</strong>${s.dirty?'<span class="changed-dot"></span>':''}<span class="push counter">${entities.length}</span></button>${rows||'<div class="empty">没有匹配的对象</div>'}`;
    $('.treebody',root).setAttribute('aria-multiselectable',String(s.dimension==='3d'));
    $('.treefoot',root).textContent=entities.filter(direct).length+' 个对象'+(q?' · 已筛选':'')+(s.view.hidden.length?' · 已隐藏 '+s.view.hidden.length:'')+
      (s.dimension==='3d'?(s.selectedIds.length>1?'　·　已选 '+s.selectedIds.length:'　·　Shift 加选或拖框'):'');
  }
  toggle(id){
    this.collapsed.has(id)?this.collapsed.delete(id):this.collapsed.add(id);this.tree();
  }
  field(path,label,value,source,unit='',space='local'){
    const changed=JSON.stringify(value)!==JSON.stringify(source),escPath=esc(path);
    const input=(v,i)=>{
      const type=typeof v==='number'?'number':typeof v==='boolean'?'checkbox':'text';
      const attr=type==='checkbox'?(v?'checked':''):`value="${esc(num(v))}"`;
      return `<label class="component ${i!=null?'axis-'+i:''}">${i!=null?'<span>'+'XYZW'[i]+'</span>':''}<input data-space="${space}" data-path="${escPath}" aria-label="${esc(label+(i==null?'':' '+'XYZW'[i]))}" ${i!=null?'data-index="'+i+'"':''} title="${esc(path)} · 源值 ${esc(JSON.stringify(source))}" type="${type}" ${attr} step="any" autocomplete="off"></label>`;
    };
    return `<div class="field ${changed?'modified':''}"><span class="field-label" title="${escPath}">${esc(label)}${esc(unit)}</span><div class="components">${Array.isArray(value)?value.map(input).join(''):input(value)}</div>${btn('restore:'+path,'reset','恢复源值','','restore',changed?'':'disabled')}</div>`;
  }
  commitInput(input){
    if(!input.dataset.path)return;
    if(!input.checkValidity()||input.type==='number'&&!Number.isFinite(input.valueAsNumber)){
      input.value=input.defaultValue;this.app.toast('请填写有效数值。',true);return;
    }
    let value=input.type==='number'?input.valueAsNumber:input.type==='checkbox'?input.checked:input.value;
    const path=input.dataset.path,space=input.dataset.space;
    if(input.dataset.index!==undefined){
      const doc=this.app.state.document;
      const values=space==='world'?doc.world[this.app.state.selection][path.split('/').at(-1)]:
        path.split('/').slice(1).reduce((v,k)=>v[k.replace(/~1/g,'/').replace(/~0/g,'~')],doc.values);
      value=values.map((v,i)=>i===+input.dataset.index?value:v);
    }
    this.app.op('edit',{path,value,space,label:(propNames[path.split('/').at(-1)]||path.split('/').at(-1))+' · '+(this.app.state.selection||'场景')});
  }
  arrangement(s,group){
    const ids=s.selectedIds,doc=s.document.values.entities,observer=this.app.player.observer;
    const box=bounds(observer,doc,ids),entries=roots(doc,ids),many=ids.length>1;
    const xyz=v=>v.map(num).join('　');
    const axis=['X','Y','Z'];
    let html='';
    if(many){
      html+=`<div class="kv"><span>包围中心</span><code>${xyz(box.center)}</code><span>整体尺寸</span><code>${xyz(box.size)}</code></div>
        <div class="stage-caption">世界坐标偏移</div><div class="components stage-offset">
          ${axis.map((name,i)=>`<label class="component axis-${i}"><span>${name}</span><input type="number" data-offset="${i}" aria-label="整体偏移 ${name}" value="0" step="any"></label>`).join('')}
          ${btn('arrange:offset','move','应用偏移')}</div>
        <div class="stage-caption">按主对象原点对齐</div><div class="stage-row">
          ${axis.map(name=>btn('arrange:'+name.toLowerCase(),'','对齐世界 '+name,name)).join('')}
        </div>`;
    }
    html+=`<div class="stage-row">${btn('arrange:floor','grid','底部对齐世界 Y = 0','落地')}
      ${btn('arrange:surface','focus','选择另一个模型的表面放置','贴放')}
      ${many?btn('only','','只选择主对象','只选主项'):''}</div>
      <div class="hint">${box.approximate?'部分对象缺少包围盒，按原点估算。':'贴放以包围盒底面中心为准。'}
      ${many?'以整组中心旋转和等比缩放。'+(entries.length<ids.length?'选中的子对象跟随父级。':''):''}</div>`;
    return group(many?'整体变换':'布景','move',html);
  }
  inspector(){
    const panel=this.roots.get('inspector'),s=this.app.state,doc=s.document,game=doc.files['game.json'];
    const id=s.selection,e=doc.values.entities[id],src=doc.source.entities[id];
    const runtime=this.app.player?.last;
    const scene=doc.files[game.scene];
    const title=e?(e.properties?.name||id):id||scene.name;
    const objectKind=e?(e.light?'灯光':e.mesh?'网格':e.sprite?'精灵':'空对象'):'场景';
    const group=(title,ic,body)=>`<details class="property" open><summary>${icon('down',13)}${icon(ic,15)} ${title}</summary><div class="section">${body}</div></details>`;
    let html=`<div class="object-head"><span class="object-icon">${icon(e?.mesh?'cube':e?.sprite?'image':'scene',20)}</span><div class="clip"><strong class="clip" title="${esc(title)}">${esc(title)}</strong><small class="clip">${objectKind} · ${esc(id||game.scene)}</small></div>${e?.prefab?'<span class="tag push" title="预制体">'+esc(e.prefab)+'</span>':''}</div>`;
    if(e&&s.selectedIds.length>1){
      html=`<div class="object-head"><span class="object-icon">${icon('layers',20)}</span><div class="clip"><strong>已选 ${s.selectedIds.length} 个对象</strong><small class="clip">主对象　${esc(id)}</small></div></div>`;
      html+=this.arrangement(s,group);
    }else if(e){
      const global=s.view.space==='world';
      const values=global?doc.world[id]:e,original=global?doc.originalWorld[id]:src;
      const fields=['position','rotation','scale'].map(k=>this.field('/entities/'+ptr(id)+'/'+k,propNames[k],values[k],original[k],k==='rotation'?' °':'',s.view.space)).join('')+this.field('/entities/'+ptr(id)+'/visible','可见',e.visible,src.visible);
      html+=group('变换','axis',fields+`<div class="hint">${global?'世界坐标':'局部坐标'} · Enter 预览 · Esc 取消</div><div id="driverHint" class="hint"></div>`);
      if(e.light)html+=group(e.light.cone?'聚光灯':'点光源','sun',
        `<div class="kv"><span>强度</span><code>${num(e.light.intensity)}</code><span>范围</span><code>${num(e.light.range)}</code></div>`+
        btn('lighting','sun','试调选中灯光','调整灯光','stage-link'));
      if(s.dimension==='3d')html+=this.arrangement(s,group);
      const res=e.sprite?.texture||e.mesh?.model;
      if(res)html+=group(objectKind,e.mesh?'cube':'image',`<div class="kv"><span>资源</span><span title="${esc(res)}">${esc(res.split('/').at(-1))}</span>${e.sprite?`<span>图层</span><span>${e.sprite.layer??0}</span><span>尺寸</span><span>${e.sprite.size?.join(' × ')??'自动'}</span>`:''}${e.parent?`<span>父级</span><span>${esc(e.parent)}</span>`:''}</div>`);
    }else if(id){
      html+=group('运行时对象','info','由游戏动态生成。请从脚本或玩法代码修改，不能写回场景。');
    }else{
      html+=group('场景信息','scene',`<div class="kv"><span>设计分辨率</span><span>${game.width} × ${game.height}</span><span>种子</span><span>${game.seed??0}</span><span>入口</span><span>${esc(game.script?.split('/').at(-1)||'C++')}</span><span>对象</span><span>${scene.entities.length}</span></div>`);
    }
    const config=[];
    const params=(vals,source,path)=>Object.entries(vals).forEach(([k,v])=>{
      if(v===null)return;
      const p=path+'/'+ptr(k);
      if(Array.isArray(v)&&(!v.every(Number.isFinite)||v.length>4||!v.length))return;
      if(!Array.isArray(v)&&typeof v==='object')params(v,source[k],p);
      else config.push(this.field(p,game.studio?.parameters?.[p]?.label||propNames[k]||k,v,source[k]));
    });
    params(doc.values.config,doc.source.config,'/config');
    if(config.length)html+=group('玩法参数','inspector',config.join('')+
      '<div class="hint">来自 game.json · 修改后重载并预览开局</div>'+
      (this.app.player.lastClip?btn('replay','loop','在当前修改下重播上次输入','重播上次输入 · '+this.app.player.lastClip.recordedTicks+' 步','replay-last'):''));
    if(!id){
      const camera='camera'+s.dimension;
      const fields=Object.entries(doc.values[camera]).map(([k,v])=>this.field('/'+camera+'/'+k,k,v,doc.source[camera][k])).join('');
      html+=group('游戏镜头','camera',fields+'<div class="hint">场景源值 · 运行时脚本可能接管镜头</div>');
      const env=Object.entries(scene.environment||{}).filter(([,v])=>typeof v!=='object'||Array.isArray(v));
      if(s.dimension==='3d'||env.length)html+=group('光照与环境','scene',
        (s.dimension==='3d'?btn('lighting','sun','试调镜头、光照和环境','打开镜头与光照','stage-link'):'')+
        env.map(([k,v])=>this.field('/environment/'+ptr(k),k,v,doc.source.environment[k])).join(''));
    }
    html+=group('运行时','console','<div id="runtimeFields" class="kv"></div><pre id="linkedState"></pre>');
    const closed=$$('details',panel).filter(el=>!el.open).map(el=>el.querySelector('summary').textContent);
    panel.innerHTML=html;
    for(const el of $$('details',panel)) if(closed.includes(el.querySelector('summary').textContent))el.open=false;
    this.time(this.app.player?.current()||{},true);
  }
  time(r,force=false){
    if(!this.app.state||!r.entities)return;
    const s=this.app.state,now=performance.now();
    if(!force&&this.lastRefresh&&now-this.lastRefresh<130)return;
    this.lastRefresh=now;
    const inspector=this.roots.get('inspector'),fields=$('#runtimeFields',inspector);
    const e=r.entities[s.selection];
    const driven=$('#driverHint',inspector);
    if(driven){
      const source=s.document.values.entities[s.selection];
      const changes=e&&source?['position','rotation','scale','visible'].filter(k=>Array.isArray(e[k])?
        e[k].some((v,i)=>Math.abs(v-source[k][i])>.0001):e[k]!==source[k]):[];
      driven.textContent=!e?'对象已离开现场。':changes.length?'运行时已改变'+changes.map(k=>propNames[k]).join('、')+' · 请检查脚本、动画或物理。':'';
      driven.hidden=!driven.textContent;
    }
    if(fields){
      fields.innerHTML=e?`<span>世界位置</span><span>${e.worldPosition.map(num).join(' , ')}</span><span>可见</span><span>${e.visible?'是':'否'}</span>`:`<span>帧</span><span>${r.frame}</span><span>代次</span><span>${r.generation}</span>`;
      const sub=$('#linkedState',inspector);
      sub.textContent=JSON.stringify((s.selection?r.state?.entities?.[s.selection]:Object.fromEntries(Object.entries(r.state||{}).filter(([,v])=>typeof v!=='object').slice(0,9)))||{},null,2);
      sub.hidden=sub.textContent==='{}';
    }

  }
  assets(){
    const s=this.app.state,root=this.roots.get('assets');
    const groups={all:['全部资源','folder'],image:['图像','image'],cube:['模型','cube'],audio:['音频','audio'],code:['代码','code'],file:['数据','file']};
    const items=s.assets.filter(f=>(this.assetType==='all'||kinds[f.type]===this.assetType)&&f.path.toLowerCase().includes(this.assetFilter.toLowerCase()));
    $('.assetnav',root).innerHTML=Object.entries(groups).filter(([k])=>k==='all'||s.assets.some(f=>kinds[f.type]===k)).map(([k,[label,ic]])=>btn('filter:'+k,ic,label,label,this.assetType===k?'selected':'')).join('');
    $('#assetFolder',root).textContent=groups[this.assetType][0]+'  ('+items.length+')';
    $('.assetgrid',root).innerHTML=items.map(f=>`<button class="asset" data-action="asset:${esc(f.path)}" title="${esc(f.path)} · ${(f.bytes/1024).toFixed(1)} KB"><span class="thumb ${kinds[f.type]}">${f.type==='png'?`<img loading="lazy" alt="" src="${esc(fileUrl(f.path))}">`:icon(kinds[f.type],32)}</span><span class="clip">${esc(f.path.split('/').at(-1))}</span></button>`).join('')||'<div class="empty">没有匹配资源</div>';
  }
  preview(path){
    const file=this.app.state.assets.find(f=>f.path===path);
    const kind=kinds[file.type];
    let html=kind==='image'?`<img class="large-preview" src="${esc(fileUrl(path))}" alt="">`:kind==='audio'?`<audio controls src="${esc(fileUrl(path))}"></audio>`:icon(kind,42);
    const uses=Object.values(this.app.state.document.values.entities).filter(e=>e.sprite?.texture===path||e.mesh?.model===path||e.mesh?.texture===path);
    html+=`<p class="wrap">${esc(path)}</p><span class="muted">${(file.bytes/1024).toFixed(1)} KB</span>`;
    if(uses.length)html+='<h3>场景中的引用</h3>'+uses.map(e=>btn('jump:'+e.id,'focus',e.id,e.id)).join('');
    this.app.modal('资源信息',html);
  }
  history(){
    const d=this.app.state.document;
    this.roots.get('history').innerHTML=`<div class="assetbar">${btn('undo','undo','撤销 Ctrl+Z','撤销','',d.history.length?'':'disabled')}${btn('redo','redo','重做 Ctrl+Y','重做','',d.redo?'':'disabled')}<span class="muted push">${d.changes.length} 项临时修改</span></div>`+
      d.history.map((row,i)=>`<div class="logrow"><code>${i+1}</code>${esc(row.label)} <span class="muted">${row.actor==='ui'?'工作台':esc(row.actor)}</span></div>`).reverse().join('')+
      '<div class="logrow muted">'+icon('file',14)+' 打开工程</div>';
  }
  log(text,error=false){
    const root=$('.log',this.roots.get('console'));
    this.logRows.push({text,error,time:new Date().toLocaleTimeString('zh-CN',{hour12:false})});
    if(this.logRows.length>150)this.logRows.shift();
    root.innerHTML=this.logRows.map(r=>`<div class="logrow ${r.error?'error':''}">${icon(r.error?'warning':'info',14)}<code>${r.time}</code><span>${esc(r.text)}</span></div>`).join('');
    root.scrollTop=root.scrollHeight;
  }
}
