// Keep the comparison in the renderer. These swatches read its final display
// bytes at one chosen pixel, before any guides or the wipe handle are drawn.
import {$,$$,clamp} from './ui.js';

const presets=[
  ['中性',false,0,0,1,1],['暖金',true,.28,.04,1.08,1.04],
  ['冷青',true,-.24,-.12,1.14,.88],['银灰',true,0,0,1.16,0]
];

export function validateGrade(env){
  for(const [key,label,min,max] of [['warmth','冷暖',-1,1],['tint','色调',-1,1],
    ['contrast','对比度',.25,2],['lookStrength','查色表强度',0,1]]){
    if(!Number.isFinite(env[key])||env[key]<min||env[key]>max)throw Error(`${label}需在 ${min} 到 ${max} 之间。`);
  }
}

export class Grading {
  constructor(desk){
    this.desk=desk;
    this.pin=document.createElement('i');
    this.pin.id='gradePin';this.pin.hidden=true;
    desk.frame.append(this.pin);
    desk.frame.addEventListener('pointerdown',e=>{
      if(!this.active||e.button!==0||(!this.picking&&!e.ctrlKey)||e.target.tagName==='INPUT')return;
      e.stopImmediatePropagation();e.preventDefault();
      const {left,top,width,height}=desk.frame.getBoundingClientRect();
      this.point=[(e.clientX-left)/width,(e.clientY-top)/height];
      if(desk.playClock){desk.stopClock();desk.schedule();}
      this.pick(false);this.read();
    },true);
  }
  get active(){return this.desk.tab==='grade';}
  get isolating(){return this.active&&this.only&&!!this.desk.values.environment.look;}
  reference({request}){
    if(this.isolating){
      // Keep the pending lens, lights, atmosphere and grading constant.
      return {...request,environment:{...request.environment,look:'',lookStrength:0}};
    }
  }
  labels(){
    const spans=$$('#lightWipe span',this.desk.frame);
    spans[0].textContent=this.isolating?'不套查色表':this.active?'原画面':this.desk.beforeName;
    spans[1].textContent=this.isolating?'套用查色表':'试调';
  }
  pick(active){
    this.picking=active;
    this.desk.frame.classList.toggle('grade-pick',active);
    const button=$('#gradePick',this.desk.panel);
    if(button){
      button.setAttribute('aria-pressed',String(active));
      button.textContent=active?'点击画面':'取色';
    }
  }
  mount(){
    const {panel}=this.desk;
    this.pick(false);
    this.pin.hidden=true;
    this.labels();
    if(!this.active)return;
    panel.insertAdjacentHTML('afterbegin',`
      <div class="grade-samples">
        <button id="gradePick" aria-pressed="false" title="在画面中选一个固定像素，也可按 Ctrl 单击">取色</button>
        <span title="同一像素 · 左侧参考"><i></i><code id="gradeBefore"></code></span>
        →<span title="同一像素 · 右侧试调"><i></i><code id="gradeAfter"></code></span>
      </div>
      <div class="grade-presets">${presets.map(([name],i)=>
        `<button data-grade="${i}" title="调整电影映射、冷暖、色调、对比度和饱和度">${name}</button>`).join('')}</div>`);
    $('[data-key="lookStrength"]',panel).insertAdjacentHTML('afterend',`<div class="grade-info">
      <small id="lookDetail"></small><label title="保留当前试调中的所有其他设置">
      <input type="checkbox" id="gradeOnly">只对比查色表</label></div>`);
    const split=$('#lightSplit');
    if(!this.entered){
      if(split.getAttribute('aria-pressed')==='false')split.click();
      split.addEventListener('click',()=>{
        if(split.getAttribute('aria-pressed')==='false'){
          this.only=false;
          this.refresh();
        }
      });
    }
    this.entered=true;
    $('#gradePick').onclick=()=>this.pick(!this.picking);
    $('#gradeOnly').onchange=e=>{
      this.only=e.target.checked;
      if(this.only&&split.getAttribute('aria-pressed')==='false')split.click();
      this.labels();this.desk.schedule();
    };
    for(const button of $$('[data-grade]',panel))button.onclick=()=>{
      const [,filmic,warmth,tint,contrast,saturation]=presets[+button.dataset.grade];
      Object.assign(this.desk.values.environment,{filmic,warmth,tint,contrast,saturation});
      this.desk.refresh();
    };
  }
  refresh(){
    if(!this.active)return;
    const env=this.desk.values.environment,file=this.desk.files.get(env.look),info=file?.look;
    const detail=$('#lookDetail',this.desk.panel),only=$('#gradeOnly',this.desk.panel);
    if(!info)this.only=false;
    only.disabled=!info;only.checked=!!this.only;
    detail.textContent=info?`${info.edge}³ · ${info.space==='srgb'?'sRGB':'线性'}${env.lookStrength?'':' · 强度为 0'}`:
      env.look?'查色表未挂载':'从 assets 选择 .look';
    detail.title=info?`${env.look}\n输入下限 ${info.minimum.join(' / ')}\n输入上限 ${info.maximum.join(' / ')}`:
      '用 ifscape asset look 将 .cube 转入 assets 目录，再刷新资源';
    this.labels();
  }
  read(){
    const {frame,panel,after,before}=this.desk;
    if(!this.active||!frame.isConnected)return;
    const now=performance.now();
    if(this.desk.playClock&&now-this.readAt<200)return;
    this.readAt=now;
    const [x,y]=(this.point||[.5,.5]).map((f,i)=>{
      const n=i?after.height:after.width;
      return clamp(Math.floor(f*n),0,n-1);
    });
    this.pin.hidden=!this.point;
    this.pin.style.left=(x+.5)*100/after.width+'%';
    this.pin.style.top=(y+.5)*100/after.height+'%';
    if(!this.reader){
      const sample=document.createElement('canvas');
      sample.width=sample.height=1;
      this.reader=sample.getContext('2d',{willReadFrequently:true});
    }
    const swatch=(source,field)=>{
      const code=$(field,panel);
      let hex='';
      if(source){
        this.reader.drawImage(source,x,y,1,1,0,0,1,1);
        const rgb=this.reader.getImageData(0,0,1,1).data.slice(0,3);
        hex='#'+Array.from(rgb,v=>v.toString(16).padStart(2,'0')).join('').toUpperCase();
      }
      code.textContent=hex||'未对比';
      code.previousElementSibling.style.background=hex||'transparent';
      code.parentElement.title=`画面像素 [${x}, ${y}]　${hex||'开启对比后可见'}`;
    };
    swatch(frame.classList.contains('compare')?before:null,'#gradeBefore');
    swatch(after,'#gradeAfter');
  }
}
