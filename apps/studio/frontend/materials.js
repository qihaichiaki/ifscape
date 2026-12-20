// Author named surface overrides without mutating a GLB, a prefab or the live player.
import {$,$$,esc,icon,clamp,num,errorLabel} from './ui.js';
import {Trial,showTrial,same,rgb,tint,linearToHex,hexToLinear} from './trial.js';
import {MaterialEdits,neutral,layerDefaults,shadingNames} from './material-values.js';
import {MaterialLibrary,prepareLibrary} from './material-library.js';
import {MaterialComparison} from './material-compare.js';
import {glassLooks,glassHint} from './material-glass.js';
import {TextureDesk} from './texture-desk.js';
import {mapName} from './surface.js';

export const showMaterials=(app,tab,pin)=>showTrial(app,Materials,{tab,pin});
const looks=[
  ['青瓷',{color:'#88ddd3',roughness:.22,metallic:0,transmission:0}],
  ['暖铜',{color:'#ef995d',roughness:.3,metallic:.9,transmission:0}],
  ['薄叶',{color:'#b1df77',roughness:.73,metallic:0,transmission:.65}],
  ['萤石',{color:'#64cbc2',roughness:.18,metallic:.12,emission:[.15,1.8,1.5]}]
];
const inherited=['roughness','metallic','normalScale','occlusion','clearcoat','clearcoatRoughness',
  'clearcoatNormalScale','anisotropy','ior','refraction','thickness','attenuationDistance','sheenRoughness'];
const linearColors=['sheenColor','attenuationColor'];
const coverage={alpha:'color',inkAlpha:'inkColor',shadeAlpha:'shadeColor'};
const modes={
  pbr:'当前使用物理光照。切换到其他模式预览下方参数，切回物理光照后保留参数。',
  face:'以头部 +Z 为正面。遮罩 R、G 分别存 −X、+X 来光的分界，B 为高光，A 为额前发影。发影需开启描线并将阴影起点调至 0.01 米以上。',
  eye:'遮罩 R 调虹膜亮度，G 控制下部反射，B、A 控制高光和边光。',
  hair:'转动镜头检查发冠亮带。遮罩 R 调受光程度，G 调亮带位置，B 和 A 控制高光与边光。',
  skin:'用较暖的暗色观察明暗交界。遮罩 R 调受光程度，B 和 A 控制高光与边光。',
  foliage:'可在「表面」同时调节薄片背光。遮罩 R 调受光程度，B 和 A 控制高光与边光。',
  cel:'遮罩 R 以 0.5 为中性，越亮越偏向受光。B、A 分别控制高光和边光。'
};
const degrees=radians=>num(radians*180/Math.PI);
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
function scalar(key,label,max=1,step=.01,min=0,bounded=false){
  return row(key,label,`<input type="range" min="${min}" max="${max}" step="${step}" data-slider="${key}" aria-label="${label}滑块">
    <input type="number" ${min>=0||bounded?'min="'+min+'"':''} ${max===1||bounded?'max="'+max+'"':''} step="any" required data-mat="${key}" aria-label="${label}">`);
}
function color(key,label){
  return row(key,label,`<input type="color" data-mat="${key}" aria-label="${label}"><code></code>`);
}
function linearColor(key,label){
  return color(key,label).replace('<span>'+label+'</span>',
    `<button class="mat-inherit" data-inherit-color="${key}" title="恢复共享材质或模型颜色">${label}</button>`);
}
function vector(key,label,axes='UV',bounds=''){
  return row(key,label,'<div class="material-vector">'+[...axes].map((a,i)=>`<label class="component">
    <span>${a}</span><input type="number" data-mat="${key}" data-axis="${i}" step="any" required ${bounds}
      aria-label="${label} ${a}"></label>`).join('')+'</div>');
}
function weight(key,label,high=['normalScale','clearcoatNormalScale','ior'].includes(key)?3:1,step=.01){
  return scalar(key,label,high,step,key==='ior'?1:0).replace('<span>'+label+'</span>',
    `<button class="mat-inherit" data-default="${key}" title="恢复模型或网格原值">${label}</button>`);
}

class Materials extends Trial{
  title='试调材质';
  beforeName='原材质';
  aimHint='Alt 单击取材质';
  canFrame=true;
  tabs=[['surface','表面'],['illustration','分色'],['library','共享'],['layers','涂层'],['glass','折射'],['glow','发光'],['maps','贴图'],['motion','动态']];
  tab='surface';
  static async prepare(app,{tab,pin}){return {...await prepareLibrary(app,tab),pin};}
  constructor(app,{tab,library,pin}){
    super(app);
    if(pin){
      this.pin=pin.samples[0];
      this.initialSource=pin.view==='game'?'game':'editor';
      this.camera=this.initialCamera=pin.camera3d;
      this.hidden=pin.hidden;
    }
    this.model=new MaterialEdits(this.s,this.live,this.player.observer.hit,library);
    const {primary}=this.model;
    this.textures=new TextureDesk(this);
    this.library=new MaterialLibrary(this);
    if(tab==='maps'||tab==='library'||tab==='glass')this.tab=tab;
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
    if(this.s.host?.features?.includes('material.compare'))this.comparison=new MaterialComparison(this);
    const m=this.model;
    for(const button of $$('[data-light-tab]'))button.onclick=()=>this.fields(button.dataset.lightTab);
    $('#matSlot').onchange=e=>{m.slot=e.target.value;m.file=null;m.nodeIndex=undefined;this.fields(this.tab);};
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
      const {restore,look,glass,default:key}=button.dataset;
      if(restore)m.resetField(this.field(restore));
      if(look)m.set({...looks[Number(look)][1],refraction:0});
      if(glass)m.set(glassLooks[Number(glass)][2]);
      if(button.dataset.inheritColor)m.inherit(button.dataset.inheritColor);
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
    this.comparison?.dismiss();
    this.textures.close();
    this.library.mount(null);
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
        weight('roughness','粗糙度')+weight('metallic','金属度')+scalar('transmission','薄片背光')+
        scalar('mirror','倒影比例')+
        '<p class="hint">叶片、旗帜用薄片背光。玻璃请用「折射」。点击粗糙度或金属度标签恢复自动取值。</p>'+
        (this.mirror.viaRays?'<p class="hint" id="materialReflection"></p>':
          '<p class="hint">倒影比例控制共享平面倒影对环境镜面反射的替代程度。</p>');
    }else if(tab==='illustration'){
      const mesh=this.model.primary.mesh;
      const reason=mesh.unlit||this.model.meta()?.unlit?'无光照表面不显示分色效果。':
        !this.mirror.viaRays?'分色与描线需要 D3D12 播放器。':'';
      html=(reason?`<p class="hint error">${reason}</p>`:'')+
        row('shading','光照模式','<select data-mat="shading" aria-label="光照模式">'+
          Object.entries(shadingNames).map(([key,label])=>`<option value="${key}">${label} · ${key}</option>`).join('')+'</select>')+
        '<p id="shadeHint" class="hint"></p><h3>明暗</h3>'+
        color('shadeColor','暗面染色')+scalar('shadeAlpha','染色强度')+
        scalar('shadeThreshold','明暗分界',1,.01,-1,true)+scalar('shadeSoftness','过渡宽度',1,.005)+
        scalar('shadowStart','阴影起点 m',2,.001,0,true)+
        '<h3>描线与反光</h3>'+color('inkColor','线色')+scalar('inkAlpha','线条浓度')+
        scalar('inkWidth','线宽 px',4,.05,0,true)+scalar('highlight','高光',4,.01,0,true)+
        scalar('rimLight','边光',4,.01,0,true)+scalar('matcapStrength','反光强度',4,.01,0,true)+
        '<p class="hint">线宽以 1080p 为准。反光图按视线取样，受高光和遮罩 B 共同影响。</p>'+
        '<p class="hint">色带从左到右为背光到受光。A 通道控制替换染色的程度。在「调色」切换色带行。</p><div id="mapDesk"></div>';
    }else if(tab==='library'){
      html='<div id="matLibrary"></div>';
    }else if(tab==='layers'){
      const meta=this.model.meta(),mesh=this.model.primary.mesh;
      const reason=mesh.unlit||meta?.unlit?'此表面不参与光照，无法显示高光。':
        !this.mirror.viaRays?'当前播放器仅显示基础材质。请用 D3D12 预览涂层、绒面与拉丝。':'';
      html=(reason?`<p class="hint error">${reason}</p>`:'')+
        '<h3>清漆</h3>'+weight('clearcoat','强度')+weight('clearcoatRoughness','外层粗糙')+
        weight('clearcoatNormalScale','外层法线')+
        '<p class="hint">清漆覆盖底层纹理。外层法线强度只影响独立清漆法线贴图。</p>'+
        '<h3>绒面</h3>'+linearColor('sheenColor','绒面颜色')+
        vector('fiber','线性绒色','RGB','min="0" max="1"')+weight('sheenRoughness','绒面粗糙')+
        '<p class="hint">黑色关闭绒面。低粗糙度使掠射高光集中在边缘，较高值适合哑光织物。</p>'+
        '<h3>拉丝</h3>'+weight('anisotropy','各向异性')+scalar('anisotropyRotation','旋转 °',180,1,-180)+
        '<p class="hint" id="satinHint"></p><h3>非金属反射</h3>'+weight('ior','折射率')+
        '<p class="hint">折射率也影响非金属反射。玻璃的透过率在「折射」中调整。点击参数名可恢复自动取值。</p>'+
        '<div id="mapDesk"></div>';
    }else if(tab==='glass'){
      html='<div class="mat-looks">'+glassLooks.map(([name,tone],i)=>`<button data-glass="${i}">
        <i style="--tone:${tone}"></i>${name}</button>`).join('')+'</div>'+
        '<p class="hint" id="glassHint"></p>'+
        weight('refraction','透过率')+weight('ior','折射率')+weight('roughness','粗糙度')+weight('metallic','金属度')+
        weight('thickness','模型厚度',2,.001)+
        '<h3>介质吸收</h3>'+weight('attenuationDistance','距离 m',5)+
        linearColor('attenuationColor','透射色')+
        vector('remaining','线性值','RGB','min="0" max="1"')+
        '<p class="hint" id="glassDistance"></p><div id="glassSamples"></div>'+
        '<div id="mapDesk"></div>';
    }else if(tab==='glow'){
      html='<h3>附加自发光</h3>'+color('hue','发光色')+scalar('power','亮度',15,.05)+
        vector('emission','线性强度','RGB')+
        '<p class="hint">调节亮度保留色相。线性强度可超过 1，叠加到模型本身的发光颜色。贴图可在「贴图」中指定。</p>';
    }else if(tab==='maps'){
      html='<div id="mapDesk"></div>'+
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
    this.textures.mount($('#mapDesk',this.panel));
    this.library.mount($('#matLibrary',this.panel));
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
    const shared=m.raw().source;
    $('#matSource').title=shared||'';
    $('#matSource').textContent=shared?'共享 · '+shared.split('/').at(-1):(edit?.remove?'移除后使用':'来源 · ')+origin+
      (slot?.maps?.length?' · 内置 '+slot.maps.map(v=>mapName[v]||v).join('、'):'');
    const hint=$('#matHint'),alerts=[];
    if(this.hidden.includes(this.id)||!this.live.entities[this.id]?.visible)alerts.push('当前视口已隐藏主对象。');
    if(key==='*')alerts.push('通配覆盖会替换内置效果，已具名覆盖的表面不受影响。');
    if(slot?.uv===false&&(this.tab==='maps'||this.tab==='motion'))
      alerts.push('该表面没有 UV 坐标，纹理变化及按上缘固定的摆动可能不可见。');
    if(slots.get(key).length>1)alerts.push('同名覆盖同时作用于所有使用该名称的表面。');
    hint.textContent=alerts.join(' ');hint.hidden=!alerts.length;
  }
  field(key){
    if(key==='fiber')return 'sheenColor';
    return coverage[key]??(key==='remaining'?'attenuationColor':['hue','power'].includes(key)?'emission':key);
  }
  auto(key){
    const m=this.model,{mesh}=m.primary;
    if(key in layerDefaults){
      if(key==='clearcoatNormalScale'&&m.effective().clearcoatNormal)return 1;
      return m.meta()?.[key]??layerDefaults[key];
    }
    if(['roughness','metallic'].includes(key)){
      if(mesh[key]>=0)return mesh[key];
      return m.meta()?.[key]??(key==='roughness'?0.85:0);
    }
    const map=key==='normalScale'?'normal':'orm';
    return m.effective()[map]?1:m.meta()?.[key]??1;
  }
  refresh(active){
    const m=this.model,original={...neutral,...m.original()},data={...neutral,...m.effective()};
    for(const [channel,key] of Object.entries(coverage))data[channel]=num(alpha(data[key]));
    const shade=$('#shadeHint',this.panel);
    if(shade)shade.textContent=modes[data.shading];
    data.power=Math.max(...data.emission);
    data.hue=hue(data.emission);
    this.headerState();
    glassHint(this,data);
    const satin=$('#satinHint',this.panel);
    if(satin){
      const angle=m.meta()?.anisotropyRotation||0;
      satin.textContent=`模型 ${degrees(angle)}° + 局部旋转，合计 ${degrees(angle+data.anisotropyRotation)}°。`+
        (m.meta()?.uv===false?'缺少 UV，请检查模型是否带有切线。':'旋转沿模型切线的高光方向。');
    }
    const hint=$('#materialReflection',this.panel);
    if(hint){
      const world=this.live.environment?.reflections??this.s.document.values.environment.reflections;
      hint.textContent=`DXR 无需共享平面。全局强度 ${num(world)} 与倒影比例 ${num(data.mirror)} 各自按粗糙度衰减，取较强的一项。`+
        (world&&world>=data.mirror?'若倒影仍偏强，可调低「环境 → 动态反射」中的全局强度。':'');
    }
    for(const group of $$('.material-row',this.panel)){
      const key=group.dataset.key,field=this.field(key),changed=!same(data[field],original[field]);
      group.classList.toggle('touched',changed);
      $('[data-restore]',group).disabled=!changed;
      const linear=linearColors.includes(field);
      const auto=linear?data[field]==null:inherited.includes(key)&&data[key]===-1;
      const value=auto?this.auto(field):linear?data[field]:key==='anisotropyRotation'?degrees(data[key]):data[key];
      const inheritColor=$('[data-inherit-color]',group);
      if(inheritColor)inheritColor.classList.toggle('auto',!(field in m.raw()));
      const label=$('[data-default]',group);
      if(label){
        label.classList.toggle('auto',auto);
        label.title=auto?'自动取值 · 模型或网格':'点击恢复自动取值';
      }
      for(const el of $$('[data-mat],[data-slider]',group)){
        if(el.type==='color'){
          const color=linear?linearToHex(value):rgb(value);
          if(el!==active)el.value=color;
          $('code',group).textContent=color;
        }else if(el.type==='checkbox')el.checked=value;
        else{
          if(key==='ior'&&el.type==='number')el.min=auto&&value===0?0:1;
          if(el!==active)el.value=Array.isArray(value)?value[Number(el.dataset.axis)]:value;
          if(el.type==='number')el.classList.toggle('automatic',auto);
        }
      }
    }
    this.textures.sync();
    this.library.sync();
    this.schedule();
  }
  input(el){
    const key=el.dataset.mat||el.dataset.slider;
    if(!key)return;
    const m=this.model,current={...neutral,...m.effective()};
    const field=this.field(key);
    let value=el.valueAsNumber;
    if(el.type==='checkbox')value=el.checked;
    else if(key==='shading')value=el.value;
    else if(['color','shadeColor','inkColor'].includes(key))value=tint(current[key],el.value);
    else if(linearColors.includes(key))value=hexToLinear(el.value);
    else if(key==='hue')value=radiance(el.value,Math.max(...current.emission)||1);
    else if(!Number.isFinite(value)||!el.checkValidity()){this.schedule();return;}
    else if(key==='anisotropyRotation')value=value*Math.PI/180;
    else if(key in coverage)value=colorAlpha(current[field],clamp(value,0,1));
    else if(key==='power'){
      const peak=Math.max(...current.emission);
      value=peak?current.emission.map(v=>+(v*value/peak).toFixed(6)):[value,value,value];
    }else if(el.dataset.axis!==undefined)value=(current[field]??this.auto(field)).map((x,i)=>i===Number(el.dataset.axis)?value:x);
    m.set({[field]:value});
    this.refresh(el);
  }
  schedule(){
    this.comparison?.dismiss();
    super.schedule();
  }
  async draw(){
    const plan=this.library.plan,result=await super.draw();
    if(plan&&plan===this.library.plan&&this.desk.isConnected)$('[data-confirm]',this.library.root).disabled=!result;
    return result;
  }
  proposal(){
    if(this.library.plan){
      const {previews,hint}=this.library.plan;
      return {changes:[],request:{...this.baseRequest(),previews},hint};
    }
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
