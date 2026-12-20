// Author named surface overrides without mutating a GLB, a prefab or the live player.
import {$,$$,esc,icon,clamp,num,fileUrl,errorLabel} from './ui.js';
import {Trial,showTrial,same,rgb,tint} from './trial.js';
import {MaterialEdits,maps,neutral} from './material-values.js';

export const showMaterials=app=>showTrial(app,Materials);
const looks=[
  ['青瓷',{color:'#88ddd3',roughness:.22,metallic:0,transmission:0}],
  ['暖铜',{color:'#ef995d',roughness:.3,metallic:.9,transmission:0}],
  ['薄叶',{color:'#b1df77',roughness:.73,metallic:0,transmission:.65}],
  ['萤石',{color:'#64cbc2',roughness:.18,metallic:.12,emission:[.15,1.8,1.5]}]
];
const channels=['基色','法线','ORM','发光'];
const inherited=['roughness','metallic','normalScale','occlusion'];
const alpha=color=>typeof color==='string'?
  parseInt(color.replace(/^#/,'').slice(6)||'ff',16)/255:color[3];
const colorAlpha=(color,v)=>typeof color==='string'?
  rgb(color)+Math.round(v*255).toString(16).padStart(2,'0'):[...color.slice(0,3),v];
const hue=emission=>{
  const peak=Math.max(...emission);
  return !peak?'#ffffff':rgb(emission.map(v=>Math.pow(v/peak,1/2.2)));
};
const radiance=(hex,power)=>[1,3,5].map(i=>+(Math.pow(parseInt(hex.slice(i,i+2),16)/255,2.2)*power).toFixed(5));

function row(key,label,body,title=label){
  return `<div class="lighting-row material-row" data-key="${key}" title="${title}"><span>${label}</span>
    ${body}<button data-restore="${key}" title="还原${label}" aria-label="还原${label}">${icon('reset',13)}</button></div>`;
}
function scalar(key,label,max=1,step=.01){
  return row(key,label,`<input type="range" min="0" max="${max}" step="${step}" data-slider="${key}" aria-label="${label}滑块">
    <input type="number" min="0" ${max===1?'max="1"':''} step="any" required data-mat="${key}" aria-label="${label}">`);
}
function color(key,label){
  return row(key,label,`<input type="color" data-mat="${key}" aria-label="${label}"><code></code>`);
}
function vector(key,label,axes='UV'){
  return row(key,label,'<div class="material-vector">'+[...axes].map((a,i)=>`<label class="component">
    <span>${a}</span><input type="number" data-mat="${key}" data-axis="${i}" step="any" required
      aria-label="${label} ${a}"></label>`).join('')+'</div>');
}
function weight(key,label){
  return scalar(key,label,key==='normalScale'?3:1).replace('<span>'+label+'</span>',
    `<button class="mat-inherit" data-default="${key}" title="恢复模型或网格原值">${label}</button>`);
}

class Materials extends Trial{
  title='试调材质';
  beforeName='原材质';
  aimHint='Alt 单击取材质';
  canFrame=true;
  tabs=[['surface','表面'],['glow','发光'],['maps','贴图'],['motion','动态']];
  tab='surface';
  constructor(app){
    super(app);
    this.model=new MaterialEdits(this.s,this.live,this.player.observer.hit);
    const {primary}=this.model;
    this.images=this.s.assets.filter(a=>a.path.startsWith('assets/')&&['png','jpg','jpeg'].includes(a.type));
    this.header=`<div class="material-header">
      <div class="material-title">${icon('cube',15)}<strong class="clip" title="${esc(this.id)}">${esc(this.id)}</strong>
        <span id="matFile" class="clip"></span></div>
      <div class="material-name"><select id="matSlot" aria-label="材质名称"></select>
        <button id="matFlash" title="短暂照亮当前材质" aria-label="短暂照亮当前材质">${icon('sun',16)}</button></div>
      <div id="matSource" class="hint"></div>
      <div class="material-tools">
        <button id="matCopy" title="复制当前效果与覆盖值，保留目标的 glTF 基础材质">复制</button>
        <button id="matPaste">粘贴</button>
        <button id="matReset" title="清除此材质本次的临时修改">还原</button>
        <button id="matRemove" title="移除此名称的场景覆盖，重新使用下一级设置">移除覆盖</button>
      </div>
      ${this.s.selectedIds.length>1?'<label class="material-batch"><input type="checkbox" id="matBatch"><span></span></label>':''}
    </div>`;
    this.modelName=primary.mesh.model;
  }
  bindFields(){
    const m=this.model;
    for(const button of $$('[data-light-tab]'))button.onclick=()=>this.fields(button.dataset.lightTab);
    $('#matSlot').onchange=e=>{m.slot=e.target.value;m.file=null;this.fields(this.tab);};
    $('#matFlash').onclick=()=>{
      this.stopFlash();
      this.flash=setTimeout(()=>{this.stopFlash();this.schedule();},900);
      $('#matFlash').classList.add('on');
      this.schedule();
    };
    $('#matCopy').onclick=()=>{
      this.app.materialSample={project:this.s.copy,slot:m.slot,settings:structuredClone(m.effective())};
      this.refresh();
      $('#matCopy').textContent='已复制';
    };
    $('#matPaste').onclick=()=>{
      const sample=this.app.materialSample;
      if(sample?.project!==this.s.copy)return;
      m.replace(sample.settings);
      this.refresh();
    };
    $('#matReset').onclick=()=>{m.edits.delete(m.slot);this.refresh();};
    $('#matRemove').onclick=()=>{m.remove();this.refresh();};
    if($('#matBatch'))$('#matBatch').onchange=e=>{m.batch=e.target.checked;this.refresh();};
    this.panel.oninput=e=>this.input(e.target);
    this.panel.onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      const {restore,look,default:key}=button.dataset;
      if(restore)m.resetField(this.field(restore));
      if(look)m.set(looks[Number(look)][1]);
      if(key)m.set({[key]:-1});
      this.refresh();
    };
  }
  reset(){
    this.stopFlash();
    this.model.edits.clear();
    this.model.batch=false;
    if($('#matBatch'))$('#matBatch').checked=false;
  }
  stopFlash(){
    clearTimeout(this.flash);
    this.flash=0;
    $('#matFlash')?.classList.remove('on');
  }
  close(){
    this.stopFlash();
    super.close();
  }
  commit(){
    this.stopFlash();
    return super.commit();
  }
  async pickAt(e){
    const m=this.model;
    try{
      const hit=await this.pickSamples(e)();
      if(hit.id!==this.id||!hit.surface||!m.choose(hit.surface)){
        this.notice.textContent=this.notice.title='请单击主对象 '+this.id+' 上的可见表面。';
        return;
      }
      this.fields(this.tab);
    }catch(error){this.fail(errorLabel(error));}
  }
  fields(tab){
    this.tab=tab;
    for(const button of $$('[data-light-tab]')){
      const active=button.dataset.lightTab===tab;
      button.classList.toggle('on',active);
      button.setAttribute('aria-pressed',active);
    }
    let html='';
    if(tab==='surface'){
      html='<div class="mat-looks">'+looks.map(([name,v],i)=>`<button data-look="${i}">
        <i style="--tone:${v.color}"></i>${name}</button>`).join('')+'</div>'+
        color('color','染色')+scalar('alpha','不透明度')+'<h3>高光与透光</h3>'+
        weight('roughness','粗糙度')+weight('metallic','金属度')+scalar('transmission','透光度')+
        scalar('mirror','倒影比例')+
        '<p class="hint">点击粗糙度或金属度标签恢复自动取值。</p>'+
        (this.mirror.viaRays?'<p class="hint" id="materialReflection"></p>':
          '<p class="hint">倒影比例控制共享平面倒影对环境镜面反射的替代程度。</p>');
    }else if(tab==='glow'){
      html='<h3>附加自发光</h3>'+color('hue','发光色')+scalar('power','亮度',15,.05)+
        vector('emission','线性强度','RGB')+
        '<p class="hint">调节亮度保留色相。线性强度可超过 1，叠加到模型本身的发光颜色。贴图可在「贴图」中指定。</p>';
    }else if(tab==='maps'){
      html='<h3>纹理来源</h3>'+maps.map((key,i)=>row(key,channels[i],`<i class="map-preview"></i>
        <select data-mat="${key}" aria-label="${channels[i]}贴图">
          <option value="">沿用模型</option>${this.images.map(f=>`<option value="${esc(f.path)}">${esc(f.path.slice(7))}</option>`).join('')}
        </select>`)).join('')+
        '<p class="hint">'+(this.images.length?'ORM 的 R、G、B 通道依次存放遮蔽、粗糙度和金属度。':'工程 assets 中还没有可用的 PNG 或 JPEG。')+'</p>'+
        weight('normalScale','法线强度')+weight('occlusion','遮蔽强度')+
        '<h3>纹理坐标</h3>'+vector('uvScale','平铺')+vector('uvOffset','偏移');
    }else{
      const wind=this.s.document.values.environment.wind;
      html='<h3>风吹形变</h3>'+scalar('sway','摆幅',2)+
        row('pin','固定上缘','<input type="checkbox" data-mat="pin" aria-label="固定上缘">')+
        `<p class="hint">按原始 UV 的 V 坐标加权，0 固定，1 自由。全局风 X ${num(wind[0])}、Z ${num(wind[1])}，可在「镜头与光照」的「大气」中调整。</p>`+
        '<h3>纹理流动</h3>'+vector('scroll','每秒偏移')+
        '<p class="hint">用画面下方的播放键或滑杆查看变化。试调时间只影响外观，游戏进度保持暂停。</p>';
    }
    this.panel.innerHTML=html+'<p id="matHint" class="hint"></p>';
    this.mirror.mount(tab==='surface');
    this.panel.scrollTop=0;
    this.refresh();
  }
  headerState(){
    const m=this.model,key=m.slot,slot=m.meta(),{source,slots}=m.primary;
    const file=slot?.file||this.modelName;
    $('#matFile').title=file;
    $('#matFile').textContent=(file===this.modelName?'':'远景 · ')+file.split('/').at(-1);
    const selector=$('#matSlot');
    if(selector.options.length!==slots.size){
      selector.replaceChildren(...[...slots].map(([name,records])=>{
        const far=records.length&&records.every(x=>x.file!==this.modelName);
        return new Option(name==='*'?'*　其余材质（通配）':name+(far?'　· 远景':''),name);
      }));
    }
    selector.value=key;
    for(const option of selector.options){
      const changed=m.edits.has(option.value);
      if(!option.dataset.label)option.dataset.label=option.text;
      const label=(changed?'●  ':'')+option.dataset.label;
      if(option.text!==label)option.text=label;
    }
    const edit=m.edits.get(key),batch=$('#matBatch'),sample=this.app.materialSample;
    $('#matReset').disabled=!edit;
    $('#matRemove').disabled=!m.targets().some(id=>m.entries.get(id).source.has(key))||!!edit?.remove;
    $('#matPaste').disabled=sample?.project!==this.s.copy;
    $('#matPaste').title=$('#matPaste').disabled?'请先复制同一工程内的材质':'用 '+sample.slot+' 替换此处的全部材质设置';
    $('#matCopy').textContent='复制';
    if(batch){
      const n=[...m.entries.values()].filter(e=>e.slots.has(key)).length;
      batch.nextElementSibling.textContent='同步到同名材质 · 当前匹配 '+n+' / '+this.s.selectedIds.length+' 个对象';
    }
    const origin=!edit?.remove&&source.has(key)?'场景覆盖':
      key!=='*'&&m.override(m.primary,'*')?'通配覆盖 *':slot?.ifscape?'模型内置效果':'模型基础值';
    $('#matSource').textContent=(edit?.remove?'移除后使用':'来源 · ')+origin+
      (slot?.maps?.length?' · 内置 '+slot.maps.map(v=>channels[maps.indexOf(v)]).join('、'):'');
    const hint=$('#matHint'),alerts=[];
    if(this.hidden.includes(this.id)||!this.live.entities[this.id]?.visible)alerts.push('当前视口已隐藏主对象。');
    if(key==='*')alerts.push('通配覆盖会替换内置效果，已具名覆盖的表面不受影响。');
    if(slot?.uv===false&&(this.tab==='maps'||this.tab==='motion'))
      alerts.push('该表面没有 UV 坐标，纹理变化及按上缘固定的摆动可能不可见。');
    if(slots.get(key).length>1)alerts.push('同名覆盖同时作用于所有使用该名称的表面。');
    hint.textContent=alerts.join(' ');hint.hidden=!alerts.length;
  }
  field(key){
    return key==='alpha'?'color':['hue','power'].includes(key)?'emission':key;
  }
  auto(key){
    const m=this.model,{mesh}=m.primary;
    if(['roughness','metallic'].includes(key)){
      if(mesh[key]>=0)return mesh[key];
      return m.meta()?.[key]??(key==='roughness'?0.85:0);
    }
    const map=key==='normalScale'?'normal':'orm';
    return m.effective()[map]?1:m.meta()?.[key]??1;
  }
  refresh(active){
    const m=this.model,original={...neutral,...m.original()},data={...neutral,...m.effective()};
    data.alpha=num(alpha(data.color));
    data.power=Math.max(...data.emission);
    data.hue=hue(data.emission);
    this.headerState();
    const hint=$('#materialReflection',this.panel);
    if(hint){
      const world=this.live.environment?.reflections??this.s.document.values.environment.reflections;
      const effective=Math.max(world,data.mirror);
      hint.textContent=`DXR 沿真实表面追踪，无需共享平面。倒影比例与全局强度 ${num(world)} 取较大值，当前为 ${num(effective)}。`+
        (world&&world>=data.mirror?'要减弱反射，还需调低「环境 → 动态反射」中的全局强度。':'');
    }
    for(const group of $$('.material-row',this.panel)){
      const key=group.dataset.key,field=this.field(key),changed=!same(data[field],original[field]);
      group.classList.toggle('touched',changed);
      $('[data-restore]',group).disabled=!changed;
      const auto=inherited.includes(key)&&data[key]===-1;
      const value=auto?this.auto(key):data[key];
      const label=$('[data-default]',group);
      if(label){
        label.classList.toggle('auto',auto);
        label.title=auto?'自动取值 · 模型或网格':'点击恢复自动取值';
      }
      for(const el of $$('[data-mat],[data-slider]',group)){
        if(el.tagName==='SELECT'){
          const image=$('.map-preview',group);
          if(value&&!Array.from(el.options).some(o=>o.value===value))el.add(new Option(value,value));
          el.value=value;
          el.title=value||'使用原模型对应纹理';
          if(image.dataset.ref!==value){
            image.dataset.ref=value;
            const img=new Image();
            if(value)img.src=fileUrl(value,this.images.find(f=>f.path===value)?.mediaTag);
            image.replaceChildren(...(value?[img]:[]));
          }
        }else if(el.type==='color'){
          const color=rgb(value);
          if(el!==active)el.value=color;
          $('code',group).textContent=color;
        }else if(el.type==='checkbox')el.checked=value;
        else{
          if(el!==active)el.value=Array.isArray(value)?value[Number(el.dataset.axis)]:value;
          if(el.type==='number')el.classList.toggle('automatic',auto);
        }
      }
    }
    this.schedule();
  }
  input(el){
    const key=el.dataset.mat||el.dataset.slider;
    if(!key)return;
    const m=this.model,current={...neutral,...m.effective()};
    const field=this.field(key);
    let value=el.valueAsNumber;
    if(el.tagName==='SELECT')value=el.value;
    else if(el.type==='checkbox')value=el.checked;
    else if(key==='color')value=tint(current.color,el.value);
    else if(key==='hue')value=radiance(el.value,Math.max(...current.emission)||1);
    else if(!Number.isFinite(value)||!el.checkValidity()){this.schedule();return;}
    else if(key==='alpha')value=colorAlpha(current.color,clamp(value,0,1));
    else if(key==='power'){
      const peak=Math.max(...current.emission);
      value=peak?current.emission.map(v=>+(v*value/peak).toFixed(6)):[value,value,value];
    }else if(el.dataset.axis!==undefined)value=current[field].map((x,i)=>i===Number(el.dataset.axis)?value:x);
    m.set({[field]:value});
    this.refresh(el);
  }
  proposal(){
    const m=this.model,{changes,previews}=m.proposal();
    const scope=previews.length?previews.length+' 个对象 · '+changes.length+' 处覆盖。':'保留原模型。';
    let hint=scope+'应用后从开局重新运行，可整体撤销。';
    if(this.flash){
      // Visual locator only. Never add the highlight to the edit list.
      for(const id of m.targets()){
        const entry=m.entries.get(id),current=m.override(entry)||m.fallback(entry,m.slot);
        let row=previews.find(v=>v.id===id);
        if(!row){row={id,materials:Object.create(null)};previews.push(row);}
        row.materials[m.slot]={...current,emission:[14,5,.2]};
      }
      hint='正在临时照亮当前材质。亮显不会写入草稿。';
    }
    return {changes,request:{...this.baseRequest(),previews},hint};
  }
}
