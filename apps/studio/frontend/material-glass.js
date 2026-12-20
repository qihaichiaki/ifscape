// KHR transmission and volume. Alpha remains opaque and the renderer measures solid path length.
import {$,num} from './ui.js';
import {rgb} from './trial.js';

const base={color:'#ffffff',metallic:0,roughness:.04,transmission:0,refraction:1,ior:1.5,thickness:.1,attenuationDistance:0};
export const glassLooks=[
  ['薄窗','#e1eef6',{...base,thickness:0}],
  ['磨砂','#d7dce6',{...base,roughness:.56}],
  ['海蓝','#50c7d5',{...base,attenuationColor:[.1,.65,.8],attenuationDistance:1}],
  ['琥珀','#ed932e',{...base,attenuationColor:[.92,.35,.04],attenuationDistance:1,ior:1.54}]
];
export const glassColor=linear=>rgb(linear.map(x=>x<=.0031308?12.92*x:1.055*x**(1/2.4)-.055));
export const glassLinear=hex=>[1,3,5].map(i=>{
  const c=parseInt(hex.slice(i,i+2),16)/255;
  return +(c<=.04045?c/12.92:((c+.055)/1.055)**2.4).toFixed(7);
});

function reason(trial,data,read){
  const {mesh}=trial.model.primary,meta=trial.model.meta();
  if(!trial.mirror.viaRays)return '当前播放器只显示基础表面。请用 D3D12 预览玻璃折射。';
  if(mesh.unlit||meta?.unlit)return '此表面未启用光照。请先开启光照。';
  if(meta?.alphaMode==='BLEND')return '模型使用 BLEND 混合。请将源材质改为 OPAQUE 或 MASK 后再试。';
  const tint=mesh.color??'#ffffff',opacity=typeof tint==='string'?parseInt(tint.replace(/^#/,'').slice(6)||'ff',16)/255:tint[3]??1;
  if(opacity<1||data.alpha<1)return '网格和材质的不透明度都需为 1。用透过率控制玻璃透光。';
  if(!read('refraction'))return '提高透过率或选用上方预设。叶片和旗帜可改用「表面」中的薄片背光。';
  if(read('metallic')===1)return '纯金属不透光。请降低金属度。';
  if(data.refractionMap&&meta?.uv===false)return '模型缺少 UV 坐标，透过率贴图可能不起作用。';
  return '';
}

export function glassHint(trial,data){
  const root=trial.panel,notice=$('#glassHint',root);
  if(!notice)return;
  const read=k=>data[k]==null||data[k]===-1?trial.auto(k):data[k];
  const warning=reason(trial,data,read),solid=read('thickness')>0;
  notice.classList.toggle('error',!!warning);
  notice.textContent=warning||(solid?'封闭体按实际光程折射，厚度取正值即可。粗糙度越高，透过的景物越模糊。':
    '薄片模式，透射方向保持不变。封闭体请把模型厚度调到正值。');
  const samples=$('#glassSamples',root),distance=read('attenuationDistance');
  samples.hidden=!solid||!distance;
  if(!samples.hidden){
    const values=read('attenuationColor');
    samples.innerHTML=[.5,1,2].map(k=>{
      const color=glassColor(values.map(x=>x**k));
      return `<span><i style="background:${color}"></i>${num(k*distance)} m</span>`;
    }).join('');
  }
  $('#glassDistance',root).textContent=!solid?'薄片不计算体吸收。':distance?
    '线性 RGB 表示白光走过指定距离后的剩余比例。下方色带仅预估体吸收。':
    '距离为 0 时关闭吸收。调高距离后，白光在介质中走得越远，颜色越深。';
}
