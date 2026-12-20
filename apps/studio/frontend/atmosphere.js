// Physical sky controls share the player's world-space sun and the lighting trial.
// Editing one coefficient must not materialize the seven untouched defaults.
import {$,num} from './ui.js';
import {tint} from './trial.js';

export const sunFields=['sun','direction','intensity','ground','sunSize','clouds','cloudScale'];
const coefficients={
  scale:[1,.01,1000,'光学尺度',.01,100,.01,'1 世界米对应的光学米数。山脉可用 1，小场景可从 28 试起。'],
  seaLevel:[0,-1e6,1e6,'海平面 Y',-50,120,.1,'世界坐标，低于该高度按地面密度计算。'],
  skyLight:[1,0,16,'天空光',0,8,.01,'缩放默认天空环境光，保留太阳直射和可见天空。'],
  mie:[1,0,64,'气溶胶',0,8,.01,'增大时远处更白，逆光对比减弱。'],
  anisotropy:[.8,0,.95,'前向散射',0,.95,.005,'增大时光晕向太阳集中。'],
  rayleigh:[1,0,8,'分子散射',0,4,.01,'调节晴空蓝色与远景散射。'],
  ozone:[1,0,8,'臭氧',0,4,.01,'影响低角度日光颜色。'],
  multipleScattering:[1,0,2,'多次散射',0,2,.01,'设为 0 可单看单次散射。']
};
export const airKey=key=>Object.hasOwn(coefficients,key);
export const airValue=(env,key)=>env.atmosphere?.[key]??coefficients[key][0];
export const airHint=key=>coefficients[key]?.[7]||'';

export function validateAir(value){
  if(value==null||value===false)return;
  if(typeof value!=='object'||Array.isArray(value))throw Error('物理大气需要参数对象，关闭请用 false。');
  for(const [key,n] of Object.entries(value)){
    if(!airKey(key))throw Error('未知大气参数 '+key+'。');
    const [,lo,hi,label]=coefficients[key];
    if(!Number.isFinite(n)||n<lo||n>hi)throw Error(`${label} (${key}) 需要 ${lo} 到 ${hi} 之间的数值。`);
  }
}

export function patchSky(environment,authored){
  validateAir(environment.atmosphere);
  if(environment.atmosphere)environment.atmosphere={...authored.atmosphere,...environment.atmosphere};
  const direction=environment.direction;
  if(direction!==undefined&&(!Array.isArray(direction)||direction.length!==3||!direction.every(Number.isFinite)||
      !(Math.hypot(...direction)>0)))throw Error('请为日光提供非零方向 [X, Y, Z]。');
  for(const key of ['intensity','sunSize','cloudScale','clouds']){
    if(!Object.hasOwn(environment,key))continue;
    const n=environment[key];
    if(!Number.isFinite(n)||n<0||(!n&&['sunSize','cloudScale'].includes(key))||key==='clouds'&&n>1)
      throw Error('请检查日光或云层参数 '+key+'。');
  }
  for(const key of ['sun','ground']){
    if(!Object.hasOwn(environment,key))continue;
    const color=environment[key];
    if(typeof color==='string'&&/^#?[a-f0-9]{6}([a-f0-9]{2})?$/i.test(color))continue;
    if(Array.isArray(color)&&color.length===4&&color.every(Number.isFinite))continue;
    throw Error(key+' 颜色可用 #RRGGBB。');
  }
}

export class Sky{
  constructor(desk){this.desk=desk;}
  get env(){return this.desk.values.environment;}
  get active(){return !!this.env.atmosphere;}
  fields(tab,rows){
    if(!this.active)return rows;
    if(tab==='sun')return rows.filter(row=>!['sky','horizon','ambient'].includes(row[0]))
      .map(row=>row==='天空与地面'?'地表反照':row);
    if(tab!=='air')return rows;
    const air=Object.entries(coefficients).map(([k,[,,,label,min,max,step]])=>[k,label,min,max,step]);
    return ['日照',['elevation','高度 °',-12,90,.1],['intensity','强度',0,16],...air.slice(0,3),
      '散射与吸收',...air.slice(3),...rows];
  }
  header(tab){
    const physical=this.active;
    const mode=(id,label,on)=>`<button data-sky="${id}" aria-pressed="${on}">${label}</button>`;
    const tabs=`<div class="field-tabs sky-mode" role="group" aria-label="天空模型">
      ${mode('manual','手工天空',!physical)}${mode('physical','物理大气',physical)}</div>`;
    if(!physical)return tabs+(tab==='air'?'<p class="hint">开启物理大气，用阳光角度和空气密度塑造远景。</p>':'');
    return tabs+`<div class="sky-actions">
      <button id="skyWhite" title="设白色日光和大气顶端强度 9，保留太阳方向">白光 ×9</button>
      ${[[55,'晴昼'],[10,'斜阳'],[2,'日落'],[-3,'暮光']].map(([el,label])=>
        `<button data-elevation="${el}" title="仅调整太阳仰角到 ${el}°，保留方位">${label}</button>`).join('')}
      </div><p id="skyReport" class="hint" role="status"></p>
      ${tab==='sun'?'<button id="skyAir" class="sky-link">调节尺度与散射 →</button>':
       '<p class="hint">海拔与距离随尺度放大。用 Alt 拖动太阳。</p>'}`;
  }
  click(button){
    const d=this.desk;
    if(button.dataset.sky){
      const enable=button.dataset.sky==='physical';
      if(enable===this.active)return true;
      if(!enable&&d.writeCamera)this.saved=this.env.atmosphere;
      d.change('atmosphere',enable?this.saved||{}:false);
    }else if(button.id==='skyWhite'){
      d.change('sun',tint(d.original.environment.sun,'#ffffff'));
      d.change('intensity',9);
    }else if(button.dataset.elevation)d.change('elevation',+button.dataset.elevation);
    else if(button.id==='skyAir')d.fields('air');
    else return false;
    return true;
  }
  set(key,value){
    const original=this.desk.original.environment.atmosphere;
    const next={...this.env.atmosphere,[key]:value};
    if(value===coefficients[key][0]&&!Object.hasOwn(original||{},key))delete next[key];
    this.env.atmosphere=next;
  }
  render(stats){
    const node=$('#skyReport',this.desk.panel);
    if(!node)return;
    const a=stats?.atmosphere;
    node.classList.toggle('error',!a?.enabled);
    if(!a?.enabled){
      node.textContent=a?'此帧物理大气未启用。':'当前宿主保留手工天空。物理大气需 D3D12，参数仍可保存。';
      node.title='';
      return;
    }
    node.textContent=`太阳 ${num(a.sunElevation)}° · 光学海拔 ${num(a.altitudeKm)} km`;
    const updates=[a.transmittanceUpdated&&'透射',a.multipleScatteringUpdated&&'多次散射',a.viewUpdated&&'视图'].filter(Boolean);
    node.title=`D3D12 · ${(a.bytes/1048576).toFixed(2)} MiB · ${a.view.join(' × ')} · ${updates.length?'已更新 '+updates.join('、'):'复用预计算'}`;
  }
}
