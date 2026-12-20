import {$,$$,errorLabel,esc,ptr} from './ui.js';
import {same} from './trial.js';
import {request,mapName} from './surface.js';

const suffix='.material.json',pageSize=6;
const title=file=>file.split('/').at(-1).slice(0,-suffix.length);
const names={color:'染色',roughness:'粗糙度',metallic:'金属度',emission:'自发光',transmission:'薄片背光',mirror:'倒影',
  shading:'光照模式',shadeColor:'暗面染色',inkColor:'线色',shadeThreshold:'明暗分界',shadeSoftness:'过渡宽度',
  highlight:'高光',rimLight:'边光',inkWidth:'描线宽度',matcapStrength:'反光强度',shadowStart:'阴影起点',
  sheenColor:'绒面颜色',sheenRoughness:'绒面粗糙度',
  refraction:'折射透过率',thickness:'模型厚度',attenuationDistance:'衰减距离',attenuationColor:'透射色',
  normalScale:'法线强度',occlusion:'遮蔽',clearcoat:'清漆',clearcoatRoughness:'外层粗糙',clearcoatNormalScale:'外层法线',
  anisotropy:'拉丝',anisotropyRotation:'旋转',ior:'折射率',sway:'风摆',pin:'固定上缘',scroll:'流动',
  uvScale:'平铺',uvOffset:'偏移',...mapName};
const localKeys=value=>Object.keys(value).filter(k=>k!=='source');
const equal=(a,b)=>Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>same(a[k],b[k]));

export async function prepareLibrary(app,tab){
  const s=app.state,library=new Map(),files=new Set();
  for(const id of s.selectedIds){
    const mesh=s.document.values.entities[id]?.mesh;
    for(const slot of Object.values(mesh?.materials||{}))if(slot?.source)files.add(slot.source);
  }
  const list=[...files];
  for(let i=0;i<list.length;i+=64){
    const batch=await request(app,s,'material.read',{files:list.slice(i,i+64)});
    for(const row of batch.items)library.set(row.file,row);
  }
  if(app.state.revision!==s.revision||app.state.copy!==s.copy)throw Error('场景已改变，请重新打开材质。');
  return {tab,library};
}

export class MaterialLibrary{
  constructor(trial){
    this.t=trial;
    this.files=trial.s.assets.map(a=>a.path).filter(file=>file.endsWith(suffix));
    this.hasImages=trial.s.host?.features?.includes('material.swatches');
  }
  term='';page=0;shape='sphere';angle=0;keep=false;
  destination='';
  mount(root){
    this.root=root;
    this.plan=null;
    clearTimeout(this.timer);
    if(!root)return;
    root.onclick=e=>{
      e.stopPropagation();
      const button=e.target.closest('button');
      if(button)this.click(button.dataset).catch(error=>this.report(error));
    };
    root.oninput=e=>e.stopPropagation();
    root.innerHTML=`<div class="mat-shelf">
      <div class="mat-command">
        <input type="search" id="matSearch" placeholder="搜索共享材质" aria-label="搜索共享材质">
        ${this.hasImages?' <button data-shape>球体</button><button data-turn title="旋转样品 45°">0°</button>':''}
      </div>
      <div class="mat-swatches"></div><div class="mat-command mat-pages"></div>
      <div class="mat-current"></div>
      <h3>将当前效果另存为共享材质</h3>
      <div class="mat-command">
        <input type="text" id="matDestination" aria-label="共享材质名称" placeholder="如 白釉 或 工坊/白釉">
        <button data-save-as>新建并引用</button>
      </div>
      <p class="hint">短名称保存在 assets/materials/。仅保存材质设置，模型内嵌纹理和网格属性留在原物体。</p>
    </div><div class="mat-confirm" hidden></div><p class="hint error" role="alert"></p>`;
    const query=$('#matSearch'),file=$('#matDestination');
    query.value=this.term;
    query.oninput=()=>{this.term=query.value;this.page=0;this.list();};
    file.value=this.destination;
    file.oninput=()=>{this.destination=file.value;};
    this.list();
  }
  report(error){
    if(this.root?.isConnected)$('[role=alert]',this.root).textContent=error?errorLabel(error):'';
  }
  list(){
    const words=this.term.trim().toLowerCase().split(/\s+/);
    const files=this.files.filter(file=>words.every(w=>file.toLowerCase().includes(w)));
    const pages=Math.ceil(files.length/pageSize);
    const visible=files.slice(this.page*pageSize,(this.page+1)*pageSize);
    const grid=$('.mat-swatches',this.root),nav=$('.mat-pages',this.root);
    if(this.hasImages){
      $('[data-shape]',this.root).textContent=this.shape==='sphere'?'球体':'平板';
      $('[data-turn]',this.root).textContent=this.angle+'°';
    }
    grid.innerHTML=visible.map(file=>`<button data-bind="${esc(file)}" title="试用 ${esc(file)}">
      <i></i><span class="clip">${esc(title(file))}</span></button>`).join('');
    nav.innerHTML=`<span>${files.length?'点击试用 · '+files.length+' 份':this.files.length?'没有匹配项':'还没有共享材质'}</span>
      ${pages>1?`<button data-page="-1" ${this.page?'':'disabled'}>‹</button>${this.page+1} / ${pages}
      <button data-page="1" ${this.page+1<pages?'':'disabled'}>›</button>`:''}`;
    this.mark();
    clearTimeout(this.timer);
    if(this.hasImages&&visible.length){
      const cells=$$('button',grid);
      this.timer=setTimeout(async()=>{
        try{
          const {items}=await request(this.t.app,this.t.s,'material.swatches',{
            items:visible.map(file=>({file})),shape:this.shape,angle:this.angle
          });
          items.forEach((row,i)=>{
            const cell=cells[i];
            if(!cell.isConnected)return;
            const {file,source,material}=row,library=this.t.model.library;
            if(material&&!library.has(file))library.set(file,{file,source,material});
            if(row.image)$('i',cell).innerHTML=`<img src="${row.image}" alt="${esc(title(row.file))}">`;
            else cell.title=row.reason||'样品不可用';
          });
        }catch(error){if(grid.isConnected)this.report(error);}
      },100);
    }
  }
  mark(){
    const selected=this.t.model.raw().source;
    for(const card of $$('[data-bind]',this.root))card.setAttribute('aria-pressed',card.dataset.bind===selected);
  }
  async details(file){
    const t=this.t,m=t.model;
    let info=m.library.get(file);
    if(!info?.usage){
      info=await request(t.app,t.s,'material.read',{file});
      m.library.set(file,info);
    }
    return info;
  }
  sync(){
    const root=this.root;
    if(!root?.isConnected)return;
    this.plan=null;
    $('.mat-shelf',root).hidden=false;
    $('.mat-confirm',root).hidden=true;
    this.mark();
    const t=this.t,m=t.model,raw=m.raw(),slots=localKeys(raw),file=raw.source;
    const box=$('.mat-current',root);
    box.innerHTML=`<label><input type="checkbox" data-keep ${this.keep?'checked':''}>
      试用时保留当前槽的局部设置</label><section></section>`;
    const area=$('section',box);
    $('[data-keep]',box).onchange=e=>{this.keep=e.target.checked;};
    if(!file){
      area.innerHTML='<p class="hint">选择材质即可在实际物体上预览。应用到草稿后可整体撤销。</p>';
      return;
    }
    area.textContent=file;
    this.details(file).then(info=>{
      if(!area.isConnected)return;
      const usages=info.usage.map(({id,slot})=>id+' · '+slot).join('\n');
      const inherited=m.primary.source.get(m.slot)?.source===file;
      const unchanged=equal(info.material,m.effective());
      area.innerHTML=`<h3 title="${esc(file)}">${esc(title(file))} · 共享</h3>
        <p class="hint" title="${esc(usages)}">本场景已引用 ${info.total} 个槽 · ${slots.length?'点击下方属性还原为共享值':'无局部设置'}</p>
        <div class="mat-command mat-local">${slots.map(key=>`<button data-inherit="${esc(key)}"
          title="还原 ${esc(key)} 的共享值">${esc(names[key]||key)} ×</button>`).join('')}</div>
        <div class="mat-command mat-local">
          <button data-unlink title="将当前效果复制到场景中，停止跟随共享文件">解除引用</button>
          ${inherited&&!unchanged?'<button data-update>更新共享…</button>':''}
          ${info.previous&&inherited?'<button data-backup>还原文件…</button>':''}
        </div>`;
    }).catch(error=>this.report(error));
  }
  async click(d){
    const t=this.t,m=t.model;
    this.report();
    if('page' in d){this.page+=Number(d.page);this.list();return;}
    if('shape' in d){this.shape=this.shape==='sphere'?'tile':'sphere';this.list();return;}
    if('turn' in d){this.angle=(this.angle+45)%360;this.list();return;}
    if('confirm' in d)return this.publish();
    if('cancel' in d){this.plan=null;t.refresh();return;}
    if('saveAs' in d||'update' in d||'backup' in d)return this.confirm(d);
    if(d.bind){
      if(!m.library.has(d.bind)){
        // The user may click before the thumbnail arrives. Keep the slot
        // stable while reading only its recipe, not the full usage list.
        t.desk.inert=true;
        try{
          const {items}=await request(t.app,t.s,'material.read',{files:[d.bind]});
          if(!t.desk.isConnected||t.stale())return;
          if(!m.library.has(d.bind))m.library.set(d.bind,items[0]);
        }finally{t.desk.inert=false;}
      }
      if(this.keep)m.alter((_,entry,local)=>({...local,source:d.bind}));
      else m.replace({source:d.bind});
    }else if(d.inherit)m.inherit(d.inherit,true);
    else if('unlink' in d)m.alter((raw,entry,local)=>raw.source?m.resolve(raw):local);
    else return;
    t.refresh();
  }
  confirm(d){
    const t=this.t,m=t.model;
    if([...m.edits.keys()].some(k=>k!==m.slot))throw Error('请先应用或还原其他槽的试调。');
    if(m.targets().length>128)throw Error('一次最多引用 128 个槽，请减少选择。');
    const create='saveAs' in d,restore='backup' in d;
    if(restore&&m.edits.size)throw Error('请先应用或还原当前试调。');
    let file=m.raw().source;
    if(create){
      const name=this.destination.trim();
      if(!name)throw Error('请填写新的共享材质名称。');
      file=(name.startsWith('assets/')?'':'assets/materials/')+name+(name.endsWith(suffix)?'':suffix);
      if(this.files.includes(file))throw Error('名称已存在，请换一个新名称。');
    }
    const info=m.library.get(file);
    const material=restore?info.previous.material:m.effective();
    const current=t.s.document.values.entities,targets=restore?[]:m.targets(),edits=new Map(),changes=[];
    function preview(id,slot,value){
      if(!t.live.entities[id]?.mesh)return;
      if(!edits.has(id))edits.set(id,Object.create(null));
      edits.get(id)[slot]=value;
    }
    for(const id of targets){
      const value={source:file},old=m.entries.get(id).source.get(m.slot);
      if(!old||!equal(old,value))changes.push({path:'/entities/'+ptr(id)+'/mesh/materials/'+ptr(m.slot),value});
      preview(id,m.slot,material);
    }
    if(!create){
      for(const [id,row] of Object.entries(current)){
        for(const [slot,value] of Object.entries(row.mesh?.materials||{})){
          if(value?.source!==file||edits.get(id)?.[slot])continue;
          const {source,...local}=value;
          preview(id,slot,{...material,...local});
        }
      }
    }
    const previews=[...edits].slice(0,128).map(([id,materials])=>({id,materials}));
    const args={file,stamp:t.s.stamp,source:create?null:info.source,
      ...(restore?{restore:info.previous.receipt}:{material}),...(changes.length?{changes}:{})};
    const action=create?'新建共享材质':restore?'还原上一版文件':'更新共享材质';
    const detail=create?'新文件会立即写入工程。撤销场景引用时文件保留。':
      '影响所有场景和预制件。其他物体的局部设置优先。可在这里还原上一版文件。';
    const note=changes.length?'同时将 '+changes.length+' 个槽改为纯引用，可在场景中撤销。':'不改动场景文件。';
    this.plan={args,previews,hint:action+' · 当前镜头试用 '+previews.length+' 个对象'+
      (edits.size>128?'，仅预览前 128 个。':'。')};
    t.stopFlash();t.stopClock();
    $('.mat-shelf',this.root).hidden=true;
    const pane=$('.mat-confirm',this.root);
    pane.hidden=false;
    pane.innerHTML=`<h3>${action}</h3><code>${esc(file)}</code>
      <p>${detail}${note}</p>
      ${create?'':`<p>本场景引用 ${info.total} 个槽</p>
      <div class="mat-uses">${info.usage.map(u=>`<div>${esc(u.id)} · ${esc(u.slot)}</div>`).join('')}</div>`}
      <div class="mat-command"><button data-cancel>返回</button>
      <button class="primary" data-confirm disabled>确认${restore?'还原':'写入'}</button></div>`;
    t.panel.scrollTop=0;
    t.schedule();
  }
  async publish(){
    const t=this.t,plan=this.plan;
    if(!plan||t.saving||t.stale())throw Error('场景已更改，请重新预览。');
    t.pendingFile=plan.args.file;
    t.dialog.inert=t.saving=true;
    try{
      const reply=await t.app.op('material.save',plan.args,t.s.revision,e=>this.report(e));
      if(reply&&t.desk.isConnected){
        t.dialog.close();
        t.app.toast('已写入 '+plan.args.file+(plan.args.changes?' · Ctrl + Z 撤销场景中的引用。':''));
      }
    }finally{
      t.saving=t.dialog.inert=false;
      t.pendingFile=null;
    }
  }
}
