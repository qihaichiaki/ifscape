import {$,$$,esc,icon,num,ptr,fileUrl,uid} from './ui.js';
import {sub,unit,deg,rad,round,lens,pose,len} from './geometry.js';
import {Trial,showTrial,same,rgb,tint} from './trial.js';
import {Guides} from './guides.js';
import {Optics} from './focus.js';
import {Grading,validateGrade} from './grading.js';
import {Irradiance,fieldRows,validateField} from './irradiance.js';
import {Reflections,validateReflections} from './reflections.js';
import {Caustics,validateZone} from './caustics.js';
import {Sky,airHint,airKey,airValue,validateAir} from './atmosphere.js';
import {fillLight} from './light-aim.js';
import {LightRig} from './light-rig.js';

// Runtime cameras contain single-precision numbers. Preserve the source's
// authored decimal whenever the player would render the same value.
function cameraValue(live,original){
  if(Array.isArray(live))return live.map((v,i)=>cameraValue(v,original[i]));
  if(typeof live!=='number')return live;
  if(Math.fround(live)===Math.fround(original))return original;
  const short=+live.toFixed(6);
  return Math.fround(live)===Math.fround(short)?short:live;
}

const presets=[
  {name:'朝霞',azimuth:-59,elevation:12,sun:'#f9dbab',horizon:'#fde2bf',sky:'#6f92bc',ambient:'#a0b0d7',
    intensity:2.35,sunSize:1.25,clouds:.33,shafts:.28,haze:.17},
  {name:'晴昼',azimuth:-35,elevation:53,sun:'#fff1d6',horizon:'#fff3de',sky:'#73abe1',ambient:'#b6cae5',
    intensity:2.7,sunSize:1,clouds:.12,shafts:.08,haze:.06},
  {name:'暮金',azimuth:104,elevation:8,sun:'#ffbc76',horizon:'#ffb384',sky:'#78649d',ambient:'#8e82bc',
    intensity:3.1,sunSize:1.6,clouds:.4,shafts:.45,haze:.24},
  {name:'月夜',azimuth:-155,elevation:12,sun:'#90bcff',horizon:'#354362',sky:'#111a3b',ambient:'#536896',
    intensity:.65,sunSize:2.2,clouds:.14,shafts:.05,haze:.13,stars:1.3,moon:1,nebula:.7,aurora:.55}
];
// The slider covers a useful working range. Its numeric partner also
// accepts more extreme values, checked by the regular scene decoder.
export const lightingTabs=[
  ['sun','日光','environment',[
    '日月', ['azimuth','方位 °',-180,180,1],['elevation','高度 °',-90,90,1],
    ['intensity','强度',0,16],['sunSize','日月大小',.1,6],['sun','光源色'],['ambient','环境色'],
    '天空与地面',['sky','天顶色'],['horizon','地平线'],['ground','地面色'],
    '太阳阴影',['shadows','开启阴影'],['shadowSize','覆盖范围',1,120,.1],['shadowCascades','阴影级数',1,3,1],
    ['shadowSoftness','阴影柔度',0,1]
  ]],
  ['ibl','环境','environment',[
    '全景照明',['ibl','光照图'],['iblIntensity','强度',0,4],['iblRotation','转向 °',-180,180,1],
    ['iblBackground','背景混合',0,1]
  ]],
  ['air','大气','environment',[
    '水平风',['windX','风速 X',-3,3],['windZ','风速 Z',-3,3],
    '云层',['clouds','云量',0,1],['cloudScale','云尺度',.05,5],['cloudSpeed','云速',-4,4],
    ['cloudBands','云层分色',0,1],['cloudShade','云底色'],
    '空气透视',['fogStart','起雾距离',0,100,.1],['fogEnd','雾尽距离',1,300,.1],
    ['haze','薄雾',0,2],['shafts','光束',0,2],
    '高度雾',['mistDensity','消光 / m',0,.1,.0005],['mistHeight','基准高度 m',-20,20,.1],
    ['mistHalfHeight','半浓度高差 m',.001,30,.001],['mistColor','雾色'],['mistSun','向日散射',0,1],
    '夜空',['moon','月面',0,1],['stars','星光',0,3],['nebula','星云',0,2],['aurora','极光',0,2]
  ]],
  ['grade','调色','environment',[
    '调色与成像',['look','查色表'],['lookStrength','混合强度',0,1],
    ['rampPhase','色带行',0,1,.005],
    ['filmic','电影映射'],['exposure','曝光 EV',-4,4,.05],
    ['warmth','冷暖',-1,1],['tint','色调',-1,1],['contrast','对比度',.25,2],
    ['saturation','饱和度',0,2],['vignette','暗角',0,1],
    '泛光',['bloom','强度',0,1],['bloomThreshold','亮度阈值',0,3],
    '环境遮蔽',['ambientOcclusion','强度',0,1],['occlusionRadius','半径',.05,3],['horizonOcclusion','原生地平线遮蔽'],
    '原生连续试玩',['adaptiveRays','自适应光线采样'],['renderScale','渲染比例',.5,1],
    ['temporalAA','时间抗锯齿'],['temporalSharpness','锐化',0,1],['shadowCache','复用阴影'],
    '单帧与回退',['samples','多重采样'],['fxaa','边缘平滑']
  ]],
  ['ocean','海面','ocean',[
    '水色',['shallow','浅水色'],['deep','深水色'],['foam','浪花色'],['clarity','透光深度',.1,20],
    ['reflection','反射',0,1],'波浪',['height','海拔',-10,10],['waveHeight','浪高',0,2],
    ['waveScale','尺度',.05,5],['speed','速度',-4,4],['foamWidth','浪花宽度',0,5],['waveBands','波峰分色',0,1]
  ]],
  ['light','灯光','light',[
    '灯具',['color','灯色'],['intensity','强度',0,160,.1],['range','半径 m',.1,30,.1],
    ['scatter','体积散射',0,.08,.001],['priority','优先级',-10,10,1],
    '投影',['cone','半锥角 °',0,89,.5],['softness','边缘柔度',0,1],['shadows','开启阴影'],['sourceRadius','光源半径 m · DXR',0,.5,.001],['cookie','灯片']
  ]],
  ['probe','探针','probe',[
    '区域照明',['map','光照图'],['intensity','强度',0,4],['projected','盒投影'],['priority','优先级',-10,10,1],
    '局部尺寸',['sizeX','宽 X',.1,30,.1],['sizeY','高 Y',.1,30,.1],['sizeZ','深 Z',.1,30,.1],['fade','过渡带 m',0,5]
  ]]
];
const towards=(a,h)=>round([Math.cos(rad(h))*Math.sin(rad(a)),Math.sin(rad(h)),Math.cos(rad(h))*Math.cos(rad(a))]);
export const angles=v=>({azimuth:num(deg(Math.atan2(v[0],v[2]))),elevation:num(deg(Math.asin(unit(v)[1])))});

export const showLighting=(app,options)=>showTrial(app,Lighting,options);

export class Lighting extends Trial{
  title='镜头与光照';
  beforeName='原画面';
  aimHint='Alt 拖动日月';
  writeCamera=true;
  constructor(app,{tab,map,look,irradiance,newLamp=false,pin}={}){
    super(app);
    if(pin){
      this.causticPin=pin;
      this.initialSource=pin.view==='game'?'game':'editor';
      this.camera=this.initialCamera=pin.camera3d;
      this.hidden=pin.hidden;
    }
    const {environment,ocean,entities}=this.s.document.values;
    const entity=entities[this.id];
    this.original={environment,ocean,light:entity?.light,probe:entity?.probe};
    if(newLamp){
      this.newLamp=true;
      this.title='新增补光';
      this.id=uid();
      this.writeCamera=false;
      this.original={environment,light:fillLight(this.s)};
    }
    this.values=structuredClone(this.original);
    if(map)this.values.environment.ibl=map;
    if(look)this.values.environment.look=look;
    if(irradiance)this.values.environment.irradiance=irradiance;
    this.environmentTab=irradiance||(!map&&!environment.ibl&&(environment.irradiance||environment.diffuseGI))?'field':'panorama';
    this.canFrame=!!(entity&&this.live.entities[this.id]);
    this.files=new Map(this.s.assets.map(a=>[a.path,a]));
    this.header='<div class="lighting-budget" hidden></div>';
    this.sun=this.startSun=angles(environment.direction);
    this.tabs=lightingTabs.filter(([, ,key])=>this.original[key]);
    this.tabs.unshift(['lens','镜头','camera3d',[]]);
    if(newLamp)this.tabs=this.tabs.filter(([id])=>id==='light');
    this.tab=this.tabs.some(t=>t[0]===tab)?tab:this.original.light?'light':this.original.probe?'probe':'sun';
  }
  reset(){
    this.values=structuredClone(this.original);
    this.sun=this.startSun;
    if(this.field){this.field.saved=null;this.field.live.last=null;}
    this.rig?.reset();
    this.caustics?.reset();
    this.sky.saved=null;
    this.optics.reset();
  }
  bindFields(){
    this.optics=new Optics(this);
    this.sky=new Sky(this);
    if(this.writeCamera){
      this.grade=new Grading(this);
      this.field=new Irradiance(this);
      this.caustics=new Caustics(this,this.causticPin);
    }else this.environmentTab='panorama';
    if(this.writeCamera||this.newLamp){
      this.mountPreview($('.trial-motion',this.desk));
      const split=$('#lightSplit');
      split.insertAdjacentHTML('afterend',`<button id="lightPair" title="下载左右两幅原尺寸画面，不含辅助线"
        aria-label="下载对比 PNG">${icon('image',14)} PNG</button>`);
      this.pair=$('#lightPair');
      this.pair.onclick=()=>this.exportPair();
    }
    this.reflections=new Reflections(this);
    const canvas=document.createElement('canvas');
    canvas.width=this.after.width;canvas.height=this.after.height;
    canvas.id='trialVolume';canvas.hidden=true;
    this.after.after(canvas);
    this.guides=new Guides(this.player.observer,canvas);
    if(this.original.light&&(this.writeCamera||this.newLamp))this.rig=new LightRig(this);
    this.budget=$('.lighting-budget',this.desk);
    for(const button of $$('[data-light-tab]'))button.onclick=()=>this.fields(button.dataset.lightTab);
    this.panel.oninput=e=>this.input(e.target);
    this.panel.onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      if(this.sky.click(button))return;
      if(button.dataset.sun){
        this.caustics.chosen=button.dataset.sun==='caustics';
        this.fields('sun');
      }else if(button.dataset.environment){
        this.environmentTab=button.dataset.environment;
        this.fields('ibl');
      }else if(button.id==='volumeToggle'){
        this.volumeOn=!this.volumeOn;
        button.classList.toggle('on',this.volumeOn);
        button.setAttribute('aria-pressed',this.volumeOn);
        this.schedule();
      }else if(button.id==='spotPreset'){
        this.change('cone',28);
      }else if(button.id==='pointPreset'){
        this.change('cone',0);
      }else if(button.dataset.preset)this.preset(+button.dataset.preset);
      else if(button.dataset.restore){
        const key=button.dataset.restore;
        this.change(key,this.value(key,true));
      }
    };
  }
  surfaceAt(e){return this.pickSamples(e)();}
  async exportPair(){
    if(!this.frame.classList.contains('compare')||this.stale()||this.playClock||
      this.frame.getAttribute('aria-busy')!=='false'||this.notice.classList.contains('error')){
      this.app.toast('请先暂停动态预览，等两侧画面更新完毕。');return;
    }
    const canvas=document.createElement('canvas'),{width,height}=this.after;
    const tick=this.player.ticks;
    this.pair.disabled=true;
    try{
      canvas.width=2*width;canvas.height=height;
      const ctx=canvas.getContext('2d');
      ctx.drawImage(this.before,0,0);
      ctx.drawImage(this.after,width,0);
      const bytes=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
      if(!bytes)throw Error();
      const link=document.createElement('a');
      link.download=`Ifscape-AB-${tick}.png`;
      link.href=URL.createObjectURL(bytes);
      try{link.click();}finally{setTimeout(()=>URL.revokeObjectURL(link.href),1500);}
    }catch{
      this.app.toast('对比 PNG 生成失败，请检查浏览器导出权限与画面尺寸。',true);
    }finally{
      canvas.width=0;
      this.pair.disabled=false;
    }
  }
  setCamera(view,source='custom',active=null){
    if((this.writeCamera||this.newLamp)&&source!=='custom')this.useScene=source==='editor';
    if(this.writeCamera&&source!=='custom')this.baseline={focus:view.focus||0,focusRadius:view.focusRadius||0,
      aperture:view.aperture||0,shutter:view.shutter||0};
    super.setCamera(this.optics.project(view,source),source,active);
    this.optics.refresh(active);
    this.rig?.cameraChanged();
  }
  mountPreview(bar,invalidate){
    this.preview={previewCells:this.s.view.previewCells,clearFog:this.s.view.clearFog};
    bar.insertAdjacentHTML('beforeend',`<button id="lightCells" hidden></button>
      <button id="lightFog" title="只切换本次试调的距离雾与高度雾，保留草稿和外部视口的设置。" hidden></button>`);
    for(const [id,key] of [['#lightCells','previewCells'],['#lightFog','clearFog']])
      $(id,bar).onclick=()=>{
        this.preview[key]=!this.preview[key];
        this.baseCamera=this.lastReference=null;
        invalidate?.();
        this.schedule();
      };
  }
  previewOptions(){
    return this.useScene&&this.preview?this.player.observer.previewExtras(this.preview):{};
  }
  baseRequest(){
    return {...super.baseRequest(),...this.previewOptions()};
  }
  previewBadges(report){
    if(!this.preview)return;
    const scene=this.player.observer,cell=$('#lightCells',this.desk),fog=$('#lightFog',this.desk);
    cell.hidden=!this.useScene||!scene.canPreviewCells();
    fog.hidden=!this.useScene||!this.s.view.clearFog||!scene.previewOption('clearFog');
    if(!fog.hidden){
      fog.textContent=this.preview.clearFog?'雾已隐藏':'场景雾';
      fog.classList.toggle('alert',this.preview.clearFog);
    }
    if(cell.hidden)return;
    const n=Object.keys(report?.extra||{}).length,issue=report?.issues?.[0];
    cell.textContent=this.preview.previewCells?'补入 '+n+' 区'+(report?.skipped?' · 省略 '+report.skipped:issue?' · 异常':''):'仅玩家分区';
    cell.classList.toggle('alert',!!issue||!!report?.skipped);
    cell.title=issue?.message||'仅在本次试调中切换。补入的分区保持原始姿态，不运行脚本和物理。';
  }
  fields(tab){
    this.caustics?.context();
    this.tab=tab;
    this.frame.classList.toggle('caust-active',!!this.caustics?.active);
    const [,,section,entries]=this.tabs.find(([id])=>id===tab);
    const zone=this.caustics?.active;
    const lampPanel=this.writeCamera&&!zone&&['sun','light'].includes(tab);
    const budget=lampPanel&&Number.isInteger(this.live.resources?.gpu?.stage?.pointShadowLimit);
    const rows=zone?['主方向光',...entries.filter(v=>['azimuth','elevation','intensity','shadows'].includes(v[0]))]:
      budget?[...entries,'点光阴影 · 场景共用',['pointShadowLimit','上限 / 盏',0,8,1]]:
      this.field?.active?fieldRows:this.reflections.active?this.reflections.rows:entries;
    this.section=section;
    const set=this.values[section];
    for(const button of $$('[data-light-tab]')){
      const on=button.dataset.lightTab===tab;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',on);
    }
    if(tab==='lens'){
      this.grade?.mount();
      this.mirror.mount(false);
      this.panel.innerHTML='<section></section>';
      this.rig?.mount();
      this.optics.mount($('section',this.panel));
      this.panel.scrollTop=0;
      this.schedule();
      return;
    }
    this.optics.mount(null);
    let html='';
    if(tab==='sun'&&this.caustics)html+=this.caustics.tabs();
    const skyPanel=!zone&&['sun','air'].includes(tab);
    if(skyPanel)html+=this.sky.header(tab);
    if(tab==='sun'&&!zone&&!this.sky.active){
      html+='<div class="lighting-presets">'+presets.map(({name,sun,horizon,sky},i)=>
        `<button data-preset="${i}" title="试用${name}的日光和大气设置">
           <i style="background:linear-gradient(to bottom,${sky},${horizon} 80%,${sun})"></i>${name}
         </button>`).join('')+'</div>';
    }
    if(tab==='light'||tab==='probe'){
      const object=this.live.entities[this.id];
      html=`<div class="lighting-lamp">${icon(tab==='light'?'sun':'probe')}<span class="clip">${this.newLamp?'新灯 · 应用后创建':esc(this.id)}</span>
        <button id="volumeToggle" class="push ${this.volumeOn?'on':''}" aria-pressed="${!!this.volumeOn}"
          title="显示或隐藏此处试调的范围与过渡带">${icon('cube',13)}范围</button></div>`;
      if(this.newLamp)html+=this.rig.markup();
      else if(!object?.[tab])html+='<p class="hint">当前时刻没有该组件，请停止播放回到开局。</p>';
      else if(this.hidden.includes(this.id)||!object.visible)html+='<p class="hint">该对象在当前视图中已隐藏。</p>';
      else if(tab==='light'&&this.rig)html+=this.rig.markup();
      if(tab==='light')html+='<p class="hint"><span id="lampAdvice"></span>'+
        '<button id="spotPreset">转为聚光灯</button><button id="pointPreset">转为点光源</button></p>';
      else html+='<p class="hint">盒投影适合室内。实体原点是采集中心，尺寸随实体缩放。</p>';
    }
    if(tab==='ibl'){
      const tabs=[['panorama',this.mirror.viaRays?'全景照明':'全景与镜面'],['reflections','动态反射']];
      if(this.field)tabs.push(['field','间接光场']);
      html+=`<div class="field-tabs" role="group" aria-label="环境照明">${tabs.map(([id,label])=>
        `<button data-environment="${id}" aria-pressed="${id===this.environmentTab}">${label}</button>`).join('')}</div>`;
    }
    const panorama=tab==='ibl'&&this.environmentTab==='panorama';
    if(panorama)html+=[...this.files.values()].some(f=>f.probe)?
      '<p class="hint">光照图替代半球环境光。背景混合为 0 时，光照依旧生效。</p>':
      '<p class="hint">将烘焙好的 .ibl 光照图放入工程 assets 目录，即可试用全景照明。</p>';
    this.panel.innerHTML=html+(skyPanel?this.sky.fields(tab,rows):rows).map(row=>{
      if(typeof row==='string')return '<h3>'+row+'</h3>';
      const [key,label,min,max,step=.01]=row;
      if(key==='renderScale'&&!this.grade)return '';
      const target=`data-light="${key}" aria-label="${label}"`;
      let input;
      if(key==='samples')input=`<select ${target}><option value="1">关闭</option>
        <option value="2">2× MSAA</option><option value="4">4× MSAA</option></select>`;
      else if(['ibl','map','cookie','look','irradiance'].includes(key)){
        const image=key==='cookie';
        const asset=key==='look'||key==='irradiance';
        const options=[...this.files.values()].filter(f=>asset?f[key]:image?
          f.path.startsWith('assets/')&&['png','jpg','jpeg'].includes(f.type):f.probe);
        const empty=key==='map'?'':`<option value="">${asset?'不使用':image?'无灯片':'半球环境光'}</option>`;
        input=`<select ${target}>${empty}${options.map(f=>
          `<option value="${esc(f.path)}">${esc(f.path.slice(7))}</option>`).join('')}</select>`;
      }else if(typeof set[key]==='boolean')input=`<input type="checkbox" ${target}>`;
      else if(min===undefined)input=`<input type="color" ${target}><code></code>`;
      else input=`<input type="range" min="${min}" max="${max}" step="${step}" data-slide="${key}" aria-label="${label}滑块">
                  <input type="number" step="any" required ${target}>`;
      return `<div class="lighting-row" data-key="${key}"><span title="${airHint(key)}">${label}</span>${input}
        <button data-restore="${key}" title="还原${label}" aria-label="还原${label}">${icon('reset',13)}</button></div>`;
    }).join('');
    const file=$('[data-key="cookie"],[data-key="map"],[data-key="ibl"]',this.panel);
    if(file)file.insertAdjacentHTML('afterend','<div class="lighting-map"></div>');
    if(lampPanel)this.panel.insertAdjacentHTML('beforeend','<p id="pointShadowInfo" class="hint" role="status"></p>');
    if(tab==='probe')this.panel.insertAdjacentHTML('beforeend','<p class="hint" id="probeExtent"></p>');
    this.grade?.mount();
    this.field?.mount();
    this.reflections.mount();
    this.caustics?.mount();
    this.mirror.mount(panorama&&this.editPlane!==false);
    this.rig?.mount();
    this.panel.scrollTop=0;
    this.refresh();
  }
  value(key,original=false){
    if(airKey(key))return airValue((original?this.original:this.values).environment,key);
    const sun=original?this.startSun:this.sun;
    const set=(original?this.original:this.values)[key==='pointShadowLimit'?'environment':this.section];
    if(key==='windX'||key==='windZ')return set.wind[key==='windX'?0:1];
    if(key.startsWith('size'))return set.size['XYZ'.indexOf(key.at(-1))];
    return key in sun?sun[key]:set[key];
  }
  refresh(active=null){
    for(const row of $$('.lighting-row',this.panel)){
      const key=row.dataset.key,input=$('[data-light]',row);
      const value=this.value(key),changed=!same(value,this.value(key,true));
      row.classList.toggle('touched',changed);
      $('button',row).disabled=!changed;
      if(input.type==='checkbox')input.checked=value;
      else if(input.tagName==='SELECT'){
        input.value=value;
        input.title=input.selectedOptions[0]?.textContent||value;
      }
      else if(input.type==='color')$('code',row).textContent=input.value=rgb(value);
      else{
        // Sequence values are sampled from float32 runtime fields. Keep the
        // exact value in the trial and only shorten the visible decimal.
        if(input!==active)input.value=this.writeCamera?value:cameraValue(value);
        const slider=$('[data-slide]',row);
        if(slider!==active)slider.value=value;
      }
    }
    const file=$('.lighting-map',this.panel);
    if(file){
      const path=this.value(this.tab==='light'?'cookie':this.tab==='probe'?'map':'ibl');
      if(file.dataset.path!==path){
        file.dataset.path=path;
        const source=this.files.get(path),probe=source?.probe;
        file.hidden=!path;
        file.innerHTML=path?(probe?`<span>${probe.size}² · ${probe.levels} 级</span>`:
          `<img alt="" src="${esc(fileUrl(path,source?.mediaTag))}">`)+`<code class="wrap">${esc(path)}</code>`:'';
      }
    }
    const spot=$('#spotPreset',this.panel);
    this.grade?.refresh();
    this.field?.refresh(active);
    this.reflections.refresh();
    this.caustics?.refresh(active);
    this.rig?.refresh();
    if(spot){
      const point=$('#pointPreset',this.panel),omni=this.value('cone')===0,cookie=!!this.value('cookie');
      spot.hidden=!omni;point.hidden=omni;point.disabled=cookie;
      point.title=cookie?'先将灯片设为「无灯片」':'设为向四周发光，保留阴影设置';
      $('[data-light="cookie"]',this.panel).disabled=omni&&!cookie;
      $('[data-key="softness"]',this.panel).hidden=omni;
      $('#lampAdvice',this.panel).textContent=omni?'点光源向四周发光。灯片仅供聚光灯使用。':
        '沿局部 −Z 投影，+Y 朝上。'+(cookie?'转为点光前请先移除灯片。':'');
    }
    const extent=$('#probeExtent',this.panel);
    if(extent&&this.live.entities[this.id]){
      const tr=pose(this.live.entities,this.id);
      const size=this.values.probe.size.map((v,i)=>v*len(tr.axes[i]));
      const soft=this.value('fade')*2>Math.min(...size);
      extent.textContent='世界尺寸 '+size.map(num).join(' × ')+' m'+
        (soft?'。过渡带超过最短边的一半，中心也会混入其他光照。':'');
      extent.classList.toggle('error',soft);
    }
    this.schedule();
  }
  change(key,value,active){
    if(key==='atmosphere'){
      this.values.environment.atmosphere=value;
      this.fields(this.tab);
      return;
    }
    if(key in this.startSun){
      this.sun={...this.sun,[key]:value};
      this.values.environment.direction=same(this.sun,this.startSun)?this.original.environment.direction:
        towards(this.sun.azimuth,this.sun.elevation);
    }else if(key==='windX'||key==='windZ')this.values.environment.wind[key==='windX'?0:1]=value;
    else if(key==='pointShadowLimit')this.values.environment.pointShadowLimit=value;
    else if(airKey(key))this.sky.set(key,value);
    else if(key.startsWith('size'))this.values.probe.size['XYZ'.indexOf(key.at(-1))]=value;
    else this.values[this.section][key]=value;
    this.refresh(active);
  }
  aimSun(direction){
    this.sun=angles(direction);
    this.values.environment.direction=direction;
    this.refresh();
  }
  input(input){
    const key=input.dataset.slide||input.dataset.light;
    if(!key)return;
    let value=input.valueAsNumber;
    if(input.tagName==='SELECT')value=key==='samples'?Number(input.value):input.value;
    else if(input.type==='checkbox')value=input.checked;
    else if(input.type==='color')value=tint(this.original[this.section][key],input.value);
    else if(!Number.isFinite(value)){this.schedule();return;}
    this.change(key,value,input);
  }
  preset(index){
    const {name,azimuth,elevation,sun,horizon,sky,ambient,...settings}=presets[index];
    this.sun=settings.moon&&!this.camera.ortho?this.aim(.35,.18):{azimuth,elevation};
    this.sun.elevation=Math.max(6,this.sun.elevation);
    const env=this.values.environment;
    Object.assign(env,{direction:towards(this.sun.azimuth,this.sun.elevation),stars:0,moon:0,nebula:0,aurora:0},settings);
    for(const [key,v] of Object.entries({sun,horizon,sky,ambient}))env[key]=tint(this.original.environment[key],v);
    this.refresh();
  }
  aim(x,y){
    const {width,height}=this.after;
    const view=lens(this.camera,width,height);
    return angles(sub(view.unproject([x*width,y*height],1),this.camera.eye));
  }
  pointSun(e){
    const rect=this.frame.getBoundingClientRect();
    this.sun=this.aim((e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height);
    this.values.environment.direction=towards(this.sun.azimuth,this.sun.elevation);
    this.refresh();
  }
  referenceRequest(plan){return this.rig?.reference(plan)??this.caustics?.reference(plan)??this.reflections.reference(plan)??this.field?.reference(plan)??this.grade?.reference(plan);}
  fail(message){
    super.fail(message);
    this.grade?.fail();
  }
  schedule(){
    this.caustics?.resetProbe();
    super.schedule();
  }
  async render(request,canvas){
    if(this.writeCamera&&canvas===this.before){
      if(this.rig?.isolating||this.caustics?.isolating||this.grade.isolating||this.field.isolating||this.reflections.isolating){
        this.lastReference=null;
        return super.render(request,canvas);
      }
      const camera3d={...request.camera3d,...this.baseline};
      const identity=JSON.stringify([camera3d,request.timeOffset,request.cells,request.clearFog]);
      // Avoid switching the GPU's lens buffers off and back on for each
      // aperture slider event. Only the right image changed.
      if(identity===this.lastReference)return;
      await super.render({...request,camera3d},canvas);
      this.lastReference=identity;
      return;
    }
    if(canvas===this.after&&this.field?.auditing)request={...request,lightingLayout:true};
    const result=await (this.cameraReplay?.observe(request,canvas)??super.render(request,canvas));
    if(canvas!==this.after||!this.desk.isConnected)return result;
    if(!this.again||this.playClock)this.previewBadges(result.cells);
    if(!this.again||this.playClock)this.grade?.read(result.lighting||{});
    const stats=this.tab==='grade'?null:result.lighting;
    this.budget.hidden=!stats;
    if(stats){
      const {localLights,probeVolumes,projectors,volumeLights,lightOverflow,projectorOverflow,volumeOverflow}=stats;
      const {clusters:c,indirectOverflow}=stats;
      const {pointShadowSupported:supported,pointShadows:points,pointShadowLimit:limit,
        pointShadowOverflow:dropped,pointShadowSize:edge}=stats;
      const pointPanel=$('#pointShadowInfo',this.panel);
      const dxr=stats.shadowMethod==='dxr';
      const usage=dxr?`DXR 投影 ${stats.shadowLights} 盏 · 点光 ${points}`:
        supported===undefined?'':supported?`点光阴影 ${points}/${limit}`:'点光阴影不可用';
      const issue=dropped?(supported?`点光阴影超限 ${dropped} 盏`:`播放器省略 ${dropped} 盏点光阴影`):'';
      if(pointPanel){
        pointPanel.classList.toggle('error',!!dropped);
        pointPanel.textContent=dxr?`本帧 ${usage} 盏。逐光源追踪，投影成本随覆盖像素和灯数增加。光源半径为 0 时沿用环境柔度。`:
          supported===undefined?'当前播放器未报告点光阴影状态。':
          supported?`本帧${usage}，每盏 6 面 × ${edge}²。${dropped?'可提高场景上限或关键灯优先级。':'不受太阳阴影开关影响。'}`:
          '当前播放器保留点光，省略点光阴影。可继续编辑并保存供支持的播放器使用。';
      }
      const overflow=lightOverflow||projectorOverflow||volumeOverflow||indirectOverflow||dropped;
      this.budget.classList.toggle('error',!!overflow);
      const counts=[['灯光',localLights??stats.lights],['聚光投影',projectors],['散射',volumeLights??stats.scatteringLights],
        ['探针',probeVolumes],['光照图',stats.probes]];
      const text=counts.filter(([,v])=>Number.isFinite(v)).map(([label,v])=>label+' '+v).join('　');
      const compute=c?.method==='compute';
      const grid=compute?`计算着色器 · 分区峰值 ${c.peakLights}/${c.lightsPerCell}`:
        c?.method==='texture'?`纹理分区 · 每区上限 ${c.lightsPerCell}`:
        c?.method==='axes'?`三轴分区 ${c.columns} × ${c.rows} × ${c.depth}`:
        c?.method==='direct'?'直接遍历':'';
      const alert=[compute&&c.droppedSources&&'舍弃光源 '+c.droppedSources,
        compute&&c.droppedLightLinks&&'舍弃分区引用 '+c.droppedLightLinks,
        !compute&&lightOverflow&&'灯光超限 '+lightOverflow,projectorOverflow&&'聚光投影舍弃 '+projectorOverflow,issue,
        volumeOverflow&&'散射舍弃 '+volumeOverflow,indirectOverflow&&'胶囊超限 '+indirectOverflow].filter(Boolean);
      this.budget.textContent=overflow?alert.join(' · '):[text,points||dxr?usage:grid].filter(Boolean).join('　');
      this.budget.hidden=!this.budget.textContent;
      this.budget.title=[text,usage,grid,c?.activeLimit&&`候选灯 ${stats.gridLights}/${c.activeLimit}，胶囊 ${stats.indirectShadows}/${c.contactLimit}`,
        Number.isFinite(stats.lightUploadBytes)&&`本帧光照数据上传 ${stats.lightUploadBytes} 字节`,
        c?.method==='axes'&&`光照分区占用 ${c.bytes} 字节`,compute&&'同一盏灯可能在多个分区超限。'].filter(Boolean).join('\n');
    }
    const show=this.volumeOn&&['light','probe'].includes(this.tab)&&this.live.entities[this.id]?.[this.tab];
    if(!this.again&&!this.rig?.overlay(request)){
      this.guides.canvas.hidden=!show;
      if(show)this.guides.previewVolume(this.camera,pose(this.live.entities,this.id),{[this.tab]:this.values[this.tab]});
    }
    this.field?.render(stats);
    if(!this.again||this.playClock)this.caustics?.render(stats);
    if(!this.again||this.playClock)this.sky.render(stats);
    if(!this.again||this.playClock)this.reflections.render(stats);
    return result;
  }
  proposal(){
    const changes=[],request=this.baseRequest(),env=this.values.environment;
    validateGrade(env);
    validateField(env);
    validateReflections(env);
    validateZone(env.caustics);
    validateAir(env.atmosphere);
    request.lightingStats=['sun','air','light','probe','ibl','grade'].includes(this.tab);
    const {light,probe}=this.values;
    if(!Number.isInteger(env.pointShadowLimit)||env.pointShadowLimit<0||env.pointShadowLimit>8)
      throw Error('点光阴影上限须为 0 到 8 之间的整数。');
    if(light){
      if(light.cone<0||light.cone>=90)throw Error('点光的半锥角为 0°，聚光灯的半锥角须小于 90°。');
      if(light.cookie&&!light.cone)throw Error('点光源不支持灯片。请移除灯片，或转为聚光灯。');
      if(light.shadows||light.cookie){
        if(light.range<.01)throw Error('开启阴影或使用灯片时，半径至少为 0.01 米。');
        if(light.cone>0&&light.cone<.1)throw Error('聚光投影的半锥角至少为 0.1°。点光请设为 0°。');
      }
    }
    if(probe&&probe.size.some(v=>v<=0))throw Error('探针尺寸须为正数。');
    for(const obj of [light,probe])if(obj&&(!Number.isInteger(obj.priority)||obj.priority< -32768||obj.priority>32767))
      throw Error('优先级须为 −32768 到 32767 之间的整数。');
    if(env.fogEnd<=env.fogStart)throw Error('雾尽距离需大于起雾距离。');
    if(!Number.isInteger(env.shadowCascades))throw Error('阴影级数需为 1、2 或 3。');
    for(const [category,values] of Object.entries(this.values)){
      if(!values||this.newLamp&&category==='light')continue;
      const diff=Object.fromEntries(Object.entries(values).filter(([k,v])=>!same(this.original[category][k],v)));
      if(!Object.keys(diff).length)continue;
      const local=category==='light'||category==='probe';
      if(local){
        request.previews??=[{id:this.id}];
        request.previews[0][category]=diff;
      }else request[category]=diff;
      const prefix=(local?'/entities/'+ptr(this.id):'')+'/'+category+'/';
      for(const [key,value] of Object.entries(diff))changes.push({path:prefix+key,value});
    }
    this.rig?.plan(request,changes);
    if(this.rig?.pending)changes.length=0;
    if(this.newLamp)return {request,changes,hint:changes.length?'只新建一盏灯，目标和取景不写入场景。':'单击模型表面选择受光点。'};
    if(this.write.checked){
      for(const [key,initial] of Object.entries(this.sourceCamera)){
        if(!Object.hasOwn(this.camera,key))continue;
        const value=cameraValue(this.camera[key],initial);
        if(!same(value,initial))changes.push({path:'/camera3d/'+key,value});
      }
    }
    const hint=this.write.checked?'将更新完整开局镜头（含机位），运行时脚本仍可接管。':
      '仅预览取景。应用后从开局重新运行，可整体撤销。';
    return {changes,request,hint};
  }
  submit(changes,fail){
    if(this.newLamp)return this.app.op('compose',{add:changes,label:this.title},this.s.revision,fail);
    return super.submit(changes,fail);
  }
}
