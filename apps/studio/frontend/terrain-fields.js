import {$,$$,esc,icon} from './ui.js';

// Guided controls touch only the edited keys. An omitted key continues to
// inherit the compiler default, including defaults derived from other fields.
const tabs=['地形','材质层','分块与碰撞','JSON'];
const defaults=[{name:'ground',albedo:'#98a17e'}];
const object=v=>!!v&&typeof v==='object'&&!Array.isArray(v);
const vector=v=>Array.isArray(v)&&v.length===3;
const editable=v=>object(v)&&vector(v.size)&&(!('origin' in v)||vector(v.origin))&&
  (!('lod' in v)||object(v.lod))&&(!('partition' in v)||object(v.partition))&&
  (!('layers' in v)||Array.isArray(v.layers)&&v.layers.length>=1&&v.layers.length<=4&&
    v.layers.every(r=>object(r)&&['slope','elevation'].every(k=>!(k in r)||vector(r[k]))));
const choose=(v,name)=>`<option value="${esc(v)}">${esc(name)}</option>`;
const hint=text=>`<small>${text}</small>`;
const text=(key,label,v,example='',list='')=>`<label>${label}
  <input data-field="${key}" value="${esc(v)}" placeholder="${esc(example)}" ${list?'list="'+list+'"':''}></label>`;
const number=(key,label,v,example='')=>`<label>${label}
  <input type="number" data-field="${key}" step="any" value="${esc(v)}" placeholder="${esc(example)}"></label>`;
const check=(key,label,checked)=>`<label class="terrain-toggle"><input type="checkbox" data-flag="${key}" ${checked?'checked':''}>${label}</label>`;
const triple=(key,names,a)=>`<div class="terrain-row">${names.map((name,i)=>number(key+'.'+i,name,a[i])).join('')}</div>`;
const powers=(key,label,current,values)=>`<label>${label}<select data-field="${key}">
  ${values.map(v=>`<option ${current===v?'selected':''}>${v}</option>`).join('')}</select></label>`;
const layers=v=>v.layers??defaults;
const color=value=>/^#[a-f0-9]{6}$/i.test(value)?value:null;

function shape(v){
  return text('height','灰度高度图',v.height,'art/valley/height.png','terrainHeights')+
    hint('单通道 8 或 16 位 PNG。宽、高各减一后都要能整除每块格数。')+
    (v.paint?text('paint','手绘权重 · RGBA',v.paint,'留空恢复自动分层','terrainImages')+
      hint('权重按通道对应材质层。调换层序时请同步调整手绘图。'):'')+
    triple('size',['宽 X · 米','高差 Y','深 Z'],v.size)+check('origin','指定左上角与最低点',v.origin)+
    (v.origin?triple('origin',['起点 X','最低 Y','起点 Z'],v.origin):hint('默认在 XZ 平面居中，黑色高度为 0 米。'))+
    `<div class="terrain-row">${powers('tile','每块格数',v.tile??64,[8,16,32,64,128])}
      ${powers('atlas','图层边长 · 像素',v.atlas??512,[64,128,256,512,1024,2048])}</div>`+
    text('id','对象名前缀',v.id,'terrain')+hint('对象名由前缀与地块下标组成，例如 terrain_0_1。');
}

function material(v,index){
  const all=layers(v),layer=all[index],k='layers.'+index+'.',base=color(layer.albedo);
  const controls=`<div class="terrain-row"><select id="terrainLayer" aria-label="正在编辑的材质层">
    ${all.map((l,i)=>choose(i,(i+1)+'　'+(l.name??'layer'+i))).join('')}</select>
    <button id="terrainAdd" title="新增材质层" ${all.length===4?'disabled':''}>${icon('plus')}新增</button>
    <button id="terrainRemove" aria-label="移除当前叠加层" ${index?'':'disabled'}>${icon('trash')}</button></div>`;
  const textures=`<div class="terrain-row">${text(k+'name','名称',layer.name,'layer'+index)}
    ${number(k+'repeat','重复周期 · 米',layer.repeat,4)}</div>
    <div class="terrain-row">${text(k+'albedo','基色或图像',layer.albedo,'#RRGGBB','terrainImages')}
    ${base?`<input id="terrainColor" type="color" aria-label="选择基色" value="${base}">`:''}</div>`+
    `<div class="terrain-row">${text(k+'normal','法线',layer.normal,'平面','terrainImages')}
      ${text(k+'orm','遮蔽 / 粗糙 / 金属',layer.orm,'默认','terrainImages')}</div>
    <div class="terrain-row">${text(k+'relief','表面起伏',layer.relief,'灰度纹理','terrainImages')}
      ${number(k+'roughness','粗糙度',layer.roughness,'0 … 1')}</div>`;
  const limits=!index?hint('第一层铺满地形。从第二层起，按顺序叠加遮罩与范围限制。'):
    text(k+'mask','覆盖遮罩',layer.mask,'同高度图尺寸，白色覆盖','terrainHeights')+
    ['slope','elevation'].map((key,i)=>check(k+key,i?'按世界高度限制 · 米':'按坡度限制 · 度',layer[key])+
      (layer[key]?triple(k+key,['下限','上限','羽化'],layer[key]):'')).join('');
  return controls+textures+limits+number('heightBlend','全局起伏混合',v.heightBlend,'0.25');
}

function layout(v){
  const {lod:l,partition:p}=v;
  return `<div class="terrain-row">${check('collision','生成网格碰撞',v.collision??true)}
    ${v.collision===false?'':number('category','碰撞类别',v.category,1)}</div>`+
    check('lod','简化远景几何',l)+(l?`<div class="terrain-row">
    ${number('lod.distance','切换距离 · 米',l.distance,'2 倍块宽')}
    ${number('lod.fade','淡变距离',l.fade,'切换距离的 20%')}</div><div class="terrain-row">
    ${number('lod.error','最大高差误差',l.error,.1)}
    ${powers('lod.step','最大简化步长',l.step??8,[1,2,4,8,16,32,64,128].filter(n=>n<=(v.tile??64)))}</div>`:'')+
    check('partition','按地块拆分为独立分区',p)+(p?
      `<div class="terrain-row">${number('partition.loadDistance','加载 · 米',p.loadDistance,32)}
        ${number('partition.keepDistance','保留',p.keepDistance,'加载 + 8')}
        ${number('partition.prepareDistance','预备',p.prepareDistance,'保留 + 16')}</div>
      <div class="terrain-row">${text('partition.follow','跟随对象',p.follow,'主镜头')}
        ${number('partition.prefetchMiB','预取预算 · MiB',p.prefetchMiB,64)}</div>`+
      hint('派生时，请选择尚未分区的场景。独立场景默认跟随主镜头。'):
      hint('所有地块放在一个场景，可直接编辑和选择。'));
}

export class TerrainFields{
  constructor(root,changed){
    this.root=root;this.changed=changed;
    this.root.oninput=e=>this.input(e.target);
  }
  load(value){
    this.value=structuredClone(value);
    this.error='';
    this.index=0;
    this.tab=editable(value)?0:3;
    this.render();
  }
  input(el){
    if(el.id==='terrainLayer'){this.index=+el.value;this.render();return;}
    const v=this.value;
    if(el.id==='terrainJSON'){
      try{
        const raw=JSON.parse(el.value);
        if(!object(raw))throw Error('配方需要一个 JSON 对象。');
        this.value=raw;
        this.error='';
      }catch(e){this.error=e.message;}
      for(const b of $$('[data-terrain-tab]',this.root))if(+b.dataset.terrainTab!==3)b.disabled=!!this.error||!editable(this.value);
      this.changed(this.error);
      return;
    }
    if(el.id==='terrainColor'){
      el=$('[data-field$=".albedo"]',this.root);
      el.value=$('#terrainColor',this.root).value;
    }
    const {field,flag}=el.dataset;
    if(!(field||flag))return;
    const parts=(field||flag).split('.'),key=parts.pop();
    if(parts[0]==='layers')v.layers??=structuredClone(defaults);
    const row=parts.reduce((o,k)=>o[k],v);
    if(flag){
      if(key==='collision')row[key]=el.checked;
      else if(!el.checked)delete row[key];
      else if(key==='origin')row.origin=[-v.size[0]/2,0,-v.size[2]/2];
      else if(key==='slope')row.slope=[30,90,5];
      else if(key==='elevation'){
        const y=v.origin?.[1]??0;
        row.elevation=[y+v.size[1]*.7,y+v.size[1],1];
      }else row[key]={};
      this.render();
    }else if(el.value===''){
      if(Array.isArray(row))row[key]=null;
      else delete row[key];
    }else{
      row[key]=el.type==='number'||el.tagName==='SELECT'?+el.value:el.value;
      if(key==='name')$('#terrainLayer',this.root).selectedOptions[0].textContent=(this.index+1)+'　'+el.value;
      if(key==='albedo'){
        const picker=$('#terrainColor',this.root);
        if(picker){picker.hidden=!color(el.value);if(!picker.hidden)picker.value=el.value;}
      }
    }
    this.changed('');
  }
  render(){
    const v=this.value,t=this.tab;
    if(t!==3)this.index=Math.min(this.index,layers(v).length-1);
    const html=t===0?shape(v):t===1?material(v,this.index):t===2?layout(v):
      `<textarea id="terrainJSON" aria-label="完整地形配方" spellcheck="false">${esc(JSON.stringify(v,null,2))}</textarea>`;
    const y=$('.terrain-edit',this.root)?.scrollTop||0;
    this.root.innerHTML=`<nav>${tabs.map((title,i)=>`<button data-terrain-tab="${i}" class="${t===i?'on':''}"
      ${i!==3&&!editable(v)?'disabled':''}>${title}</button>`).join('')}</nav>
      <div class="terrain-edit scroll">${html}</div>`;
    $('.terrain-edit',this.root).scrollTop=y;
    for(const b of $$('[data-terrain-tab]',this.root))b.onclick=()=>{
      if(+b.dataset.terrainTab===this.tab)return;
      this.tab=+b.dataset.terrainTab;this.render();
      $('.terrain-edit',this.root).scrollTop=0;
    };
    if(t!==1)return;
    $('#terrainLayer',this.root).value=this.index;
    $('#terrainAdd',this.root).onclick=()=>{
      v.layers??=structuredClone(defaults);
      let n=v.layers.length+1;
      while(v.layers.some(l=>l.name==='叠加层 '+n))n++;
      this.index=v.layers.length;
      v.layers.push({name:'叠加层 '+n,albedo:'#a69479',slope:[30,90,5]});
      this.render();this.changed('');
    };
    $('#terrainRemove',this.root).onclick=()=>{
      v.layers.splice(this.index,1);
      this.render();this.changed('');
    };
  }
}
