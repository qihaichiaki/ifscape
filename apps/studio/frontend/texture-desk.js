import {$,$$,esc,errorLabel,icon,num} from './ui.js';
import {maps,layerMaps,volumeMaps,illustrationMaps} from './material-values.js';
import {describe,images,refKey,short,title,originName,imageThumb,mapName} from './surface.js';

const PAGE=12;
const editKey=key=>key==='occlusion'?'orm':key;
const label={r:'R',g:'G',b:'B',a:'A',rgba:'原图'};

export class TextureDesk{
  constructor(trial){
    this.trial=trial;
    this.assets=trial.s.assets.filter(a=>a.path.startsWith('assets/')&&['png','jpg','jpeg'].includes(a.type));
  }
  cancel=e=>{
    if(!this.key||!this.root?.isConnected)return;
    e.preventDefault();
    this.overview();
  };
  close(){
    clearTimeout(this.delay);
    this.trial.dialog.removeEventListener('cancel',this.cancel);
  }
  async mount(root,index){
    this.root=root;
    const pending=this.pending={};
    this.key=null;
    this.detail=null;
    clearTimeout(this.delay);
    if(!root)return;
    const {app,s,id,model:m}=this.trial;
    this.trial.dialog.addEventListener('cancel',this.cancel);
    root.textContent='正在读取材质…';
    root.onclick=e=>{
      e.stopPropagation();
      const button=e.target.closest('button');
      if(button)this.click(button.dataset);
    };
    try{
      const file=m.meta()?.file||m.primary.mesh.model;
      const info=await describe(app,s,id,file,m.slot,m.nodeIndex,index);
      if(!root.isConnected||this.pending!==pending)return;
      this.detail=info;
      this.error='';
    }catch(error){
      if(!root.isConnected||this.pending!==pending)return;
      this.error=errorLabel(error);
    }
    this.overview();
  }
  click(data){
    const m=this.trial.model;
    if(data.openMap)this.browse(data.openMap);
    else if('back' in data)this.overview();
    else if(data.resetMap){
      m.resetField(editKey(data.resetMap));
      this.trial.refresh();
    }else if('chooseMap' in data){
      this.key=editKey(this.key);
      m.set({[this.key]:data.chooseMap});
      this.channel='rgba';
      this.trial.refresh();
    }else if(data.channel){
      this.channel=data.channel;
      this.hero();
    }else if(data.texturePage){
      this.page+=Number(data.texturePage);
      this.list();
    }
  }
  resolve(key){
    const m=this.trial.model,ref=this.detail?.maps[key],file=m.effective()[editKey(key)];
    if(ref?.via==='terrain')return {ref:ref.model,origin:'地形权重'};
    if(file){
      const original=ref?.current;
      const same=original?.file===file&&original.image===undefined;
      return {ref:{file},origin:same?originName[ref.via]:'试调'};
    }
    if(key==='albedo'&&m.primary.mesh.texture)return {ref:{file:m.primary.mesh.texture},origin:'网格'};
    return {ref:ref?.model,origin:ref?.model?'模型':this.error?'未知':'无贴图'};
  }
  overview(){
    this.key=null;
    clearTimeout(this.delay);
    const root=this.root,d=this.detail;
    delete root.dataset.browse;
    const meta=d?.materialIndices.length>1?
      `<label class="same-surface">同名底图 <select aria-label="同名底图">${d.materialIndices.map(i=>
          `<option value="${i}" ${d.materialIndex===i?'selected':''}>${i==null?'默认材质':'材质 #'+i}</option>`).join('')}</select></label>`:'';
    const properties=d?[d.model.alphaMode,d.model.doubleSided?'双面':'单面',d.model.unlit?'无光照':'',
      d.primitives?`UV0 ${d.uvPrimitives}/${d.primitives}`:'',d.terrain?'地形图集':''].filter(Boolean).join(' · '):'';
    root.innerHTML=`<h3>纹理来源</h3>${meta}<div class="hint ${this.error?'error':''}">${esc(this.error||properties)}</div>
      <div class="map-table"></div>`;
    const selector=$('select',root);
    if(selector)selector.onchange=()=>this.mount(root,selector.value==='null'?null:Number(selector.value));
    this.signature='';
    this.sync();
    this.trial.panel.scrollTop=0;
  }
  sync(){
    const root=this.root;
    if(!root?.isConnected)return;
    if(this.key){
      this.hero();
      this.chosen();
      return;
    }
    const table=$('.map-table',root);
    if(!table)return;
    const m=this.trial.model,initial=m.original(),current=m.effective();
    const keys=this.trial.tab==='layers'?layerMaps:this.trial.tab==='glass'?volumeMaps:
      this.trial.tab==='illustration'?illustrationMaps:
      ['albedo','normal','orm','occlusion','emissionMap',...[...layerMaps,...volumeMaps,...illustrationMaps].filter(key=>this.resolve(key).ref)];
    const rows=Object.fromEntries(keys.map(key=>[key,this.resolve(key)]));
    const separate=rows.occlusion?.ref&&refKey(rows.occlusion.ref)!==refKey(rows.orm.ref);
    const signature=JSON.stringify(maps.map(k=>current[k]||''));
    if(signature===this.signature)return;
    this.signature=signature;
    table.innerHTML=keys.filter(k=>k!=='occlusion'||separate).map(key=>{
      const field=editKey(key),{ref,origin}=rows[key];
      const changed=(initial[field]||'')!==(current[field]||'');
      const name=key==='orm'&&rows.occlusion.ref&&!separate?'ORM':mapName[key];
      const tip=ref?title(ref):'选择贴图';
      return `<div class="map-line ${changed?'touched':''}">
        <button data-open-map="${key}" title="${esc(tip)}"><i>${icon('image',16)}</i>
          <span class="clip">${name}<small>${origin}</small></span>
          <small class="clip">${ref?esc(short(ref)):'选择…'}</small>
        </button>
        <button data-reset-map="${key}" title="还原${name}" ${changed?'':'disabled'}>${icon('reset',13)}</button>
      </div>`;
    }).join('');
    const cells=$$('[data-open-map]',table);
    this.load(cells.map(b=>rows[b.dataset.openMap].ref),cells);
  }
  async load(refs,cells){
    const {app,s}=this.trial;
    try{
      const result=await images(app,s,refs);
      cells.forEach((button,i)=>{
        if(!button.isConnected||!refs[i])return;
        const row=result.get(refKey(refs[i]));
        $('i',button).innerHTML=imageThumb(row,mapName[button.dataset.openMap]||short(row));
        if(!row.preview){
          button.title=row.reason;
          button.classList.add('unreadable');
          if('chooseMap' in button.dataset)button.disabled=true;
        }else{
          button.title=title(row)+' · '+row.width+' × '+row.height;
          const size=$('.map-size',button);
          if(size)size.textContent=row.width+' × '+row.height;
        }
      });
    }catch(error){
      for(const button of cells)if(button.isConnected){
        button.title=errorLabel(error);
        button.classList.add('unreadable');
      }
    }
  }
  browse(key){
    this.key=key;
    const root=this.root;
    root.dataset.browse=key;
    this.channel='rgba';
    this.page=0;
    const control=key==='occlusion'&&this.detail?.terrain;
    root.innerHTML=`<div class="map-nav"><button data-back>‹ 全部贴图</button>
      <button data-reset-map="${key}">还原</button>
      ${control?'':'<button data-choose-map="">沿用'+(key==='albedo'&&this.trial.model.primary.mesh.texture?'网格':'模型')+'</button>'}</div>
      <div class="map-hero"></div>${control?'<p class="hint">用于地形分层，请从地形配方编辑。</p>':`
      <div class="map-search"><input type="search" aria-label="搜索贴图" placeholder="搜索工程贴图">
      <button data-texture-page="-1" aria-label="上一页">‹</button><small></small>
      <button data-texture-page="1" aria-label="下一页">›</button></div>
      <div class="texture-grid"></div>`}`;
    this.hero();
    if(!control){
      $('input',root).oninput=()=>{
        this.page=0;
        clearTimeout(this.delay);
        this.delay=setTimeout(()=>{if(this.key&&root.isConnected)this.list();},100);
      };
      this.list();
    }
    this.trial.panel.scrollTop=0;
  }
  chosen(){
    const file=this.trial.model.effective()[editKey(this.key)]||'';
    for(const button of $$('[data-choose-map]',this.root)){
      button.setAttribute('aria-pressed',button.dataset.chooseMap===file);
    }
  }
  list(){
    const root=this.root,input=$('input',root),query=input.value.trim().toLocaleLowerCase();
    const rows=this.assets.filter(a=>a.path.toLocaleLowerCase().includes(query));
    const pages=Math.ceil(rows.length/PAGE);
    this.page=Math.max(0,Math.min(pages-1,this.page));
    const items=rows.slice(this.page*PAGE,this.page*PAGE+PAGE);
    $('.map-search small',root).textContent=pages?`${this.page+1}/${pages}`:'0';
    $('[data-texture-page="-1"]',root).disabled=this.page===0;
    $('[data-texture-page="1"]',root).disabled=this.page+1>=pages;
    const grid=$('.texture-grid',root);
    grid.innerHTML=items.map(a=>`<button data-choose-map="${esc(a.path)}" title="${esc(a.path)}">
      <i>${icon('image')}</i><span class="clip">${esc(a.path.split('/').at(-1))}</span><small class="map-size"></small>
      </button>`).join('')||'<span class="hint">没有匹配的 PNG 或 JPEG。</span>';
    this.chosen();
    this.load(items.map(a=>({file:a.path})),$$('button',grid));
  }
  async hero(){
    const root=this.root,key=this.key,{ref,origin}=this.resolve(key),{app,s}=this.trial;
    root.dataset.browse=key;
    const heading=key==='orm'?'粗糙 / 金属':mapName[key];
    const hint=editKey(key)==='orm'&&!this.detail?.terrain?
      'R 遮蔽 · G 粗糙度 · B 金属度。替换 ORM 会同时接管三个通道。':
      ({albedo:'RGB 为基色，A 为透明度。',normal:'RGB 切线空间法线。',emissionMap:'RGB 发光色。',
        shadeMap:'线性遮罩。脸部 R、G 控制左右来光阈值。发丝 G 控制亮带偏移。B 调节高光。',
        shadeRamp:'从左到右依次为背光、过渡和亮面。多行时在「调色」用色带行插值。',
        matcapMap:'用视图空间法线取样。检查转动镜头时的反光位置。',
        refractionMap:'R 乘以透过率。黑色区域不透光，白色区域保持原值。',
        sheenColorMap:'RGB 按 sRGB 解码后乘绒面颜色。黑色区域不显示绒面。',
        sheenRoughnessMap:'用 A 通道乘绒面粗糙度，可与绒面颜色共用一张图。',
        clearcoatMap:'用 R 通道调制清漆强度。',clearcoatRoughnessMap:'用 G 通道调制清漆粗糙度。',
        clearcoatNormal:'清漆层独立的切线空间法线。',anisotropyMap:'RG 表示切平面方向，B 乘拉丝强度。'}[key]||'');
    const box=$('.map-hero',root);
    box.innerHTML=`<div class="map-detail"><strong>${heading}</strong>
        <span>${origin} · ${this.detail?.maps[key]?.space==='srgb'?'sRGB':'线性'}</span></div>
      ${ref?`<i></i><div class="map-detail"><span class="clip" title="${esc(title(ref))}">${esc(short(ref))}</span><small></small></div>
        <div class="map-channels">${Object.keys(label).map(c=>`<button data-channel="${c}" aria-pressed="${this.channel===c}">${label[c]}</button>`).join('')}</div>`:''}
        <div class="hint">${hint}</div>`;
    if(!ref)return;
    const image=$('i',box);
    try{
      const result=await images(app,s,[ref],320,this.channel);
      if(!image.isConnected)return;
      const row=result.get(refKey(ref));
      if(!row.preview)throw Error(row.reason);
      image.innerHTML=imageThumb(row,heading);
      $('small',box).textContent=`${row.width} × ${row.height} · ${row.format}`;
    }catch(error){image.textContent=errorLabel(error);}
  }
}
