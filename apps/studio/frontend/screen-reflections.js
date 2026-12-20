// Keep the image pair at the player's pixel size. The optional small
// difference map is an inspection aid and is never composited into either.
import {$,$$} from './ui.js';

export const screenRows=[
  ['screenReflections','反射强度',0,1],
  ['reflectionDistance','追踪距离 m',.1,100,.1],
  ['reflectionThickness','厚度容差 m',.005,1,.005],
  ['reflectionRoughness','粗糙度上限',.1,1]
];

export function validateReflections(env){
  for(const [key,label,min,max] of screenRows){
    const value=env[key],positive=key==='reflectionDistance'||key==='reflectionThickness';
    if(!Number.isFinite(value)||(positive?value<=0:value<min||value>max)){
      throw Error(label+(positive?' 需大于 0。':`需在 ${min} 到 ${max} 之间。`));
    }
  }
}

function explain(data){
  if(!data)return '播放器未报告屏幕反射状态。';
  if(!data.supported)return '当前播放器不支持屏幕反射，沿用环境光与探针。可保存，换用支持的 Windows 播放器查看。';
  if(!data.requested)return '当前播放器支持屏幕反射，强度为 0 时关闭。';
  if(!data.enabled)return '已请求屏幕反射，本帧未生效。请检查渲染路径与设备资源。';
  const bytes=data.targetBytes;
  const amount=bytes>=1048576?(bytes/1048576).toFixed(1)+' MiB':Math.ceil(bytes/1024)+' KiB';
  return `本帧已启用　·　反射缓冲 ${amount}`;
}

export class ScreenReflections {
  constructor(desk){
    this.desk=desk;
  }
  get active(){return this.desk.environmentTab==='screen'&&this.desk.tab==='ibl';}
  get isolating(){return this.active&&!!this.only&&this.desk.writeCamera;}
  reference({request}){
    if(!this.isolating)return;
    const environment={...request.environment,screenReflections:0};
    // These controls are inert at zero strength. While dragging any one
    // of them, only the right-hand frame needs to be rendered again.
    for(const [key] of screenRows.slice(1))delete environment[key];
    return {...request,environment};
  }
  mount(){
    if(!this.active)return;
    const {panel,writeCamera,frame}=this.desk;
    if(writeCamera&&!this.split){
      this.split=$('#lightSplit');
      this.split.addEventListener('click',()=>{
        if(frame.classList.contains('compare'))return;
        this.only=false;
        if(this.active)this.refresh();
      });
    }
    panel.insertAdjacentHTML('beforeend',`<div class="field-controls">
      <button id="reflectionSwitch"></button>
      ${writeCamera?'<label><input id="reflectionOnly" type="checkbox">只对比屏幕反射</label>':''}
      </div>
      <div id="reflectionStatus" role="status"></div>
      <div id="reflectionDelta" hidden>
        <canvas aria-label="屏幕反射对画面颜色的影响"></canvas>
        <p class="field-readout"></p>
      </div>
      <p class="hint">适合湿路面、抛光石材和金属。只追踪画面内的不透明物体，屏外沿用探针或环境光。指定的平面镜优先。</p>
      <p class="hint">反射断裂可略增厚度容差，倒影穿帮则减小。增大粗糙度上限，让较粗糙的材质也参与。</p>`);
    $('#reflectionSwitch').onclick=()=>{
      const strength=this.desk.values.environment.screenReflections;
      if(strength>0)this.saved=strength;
      this.desk.change('screenReflections',strength>0?0:this.saved||.8);
    };
    if(writeCamera)$('#reflectionOnly').onchange=e=>{
      this.only=e.target.checked;
      if(this.only&&!this.desk.frame.classList.contains('compare'))this.split.click();
      this.refresh();this.desk.schedule();
    };
  }
  refresh(){
    if(!this.active)return;
    const strength=this.desk.values.environment.screenReflections;
    $('#reflectionSwitch').textContent=strength>0?'关闭反射':this.saved?'恢复强度':'试用 80%';
    if(!this.desk.writeCamera)return;
    const [left,right]=$$('#lightWipe span',this.desk.frame);
    left.textContent=this.isolating?'关闭屏幕反射':this.desk.beforeName;
    right.textContent=this.isolating?'反射试调':'试调';
    $('#reflectionOnly').checked=this.isolating;
    if(!this.isolating)$('#reflectionDelta').hidden=true;
  }
  render(stats){
    if(!this.active)return;
    const info=stats?.screenReflections,note=$('#reflectionStatus');
    note.textContent=explain(info);
    note.classList.toggle('fallback',!info?.supported||info.requested&&!info.enabled);
    const delta=$('#reflectionDelta');
    delta.hidden=!this.isolating||!info?.supported||!!this.desk.playClock;
    if(delta.hidden)return;
    const {before,after}=this.desk,canvas=$('canvas',delta);
    const scale=Math.min(1,300/after.width,152/after.height);
    canvas.width=Math.max(1,Math.round(after.width*scale));
    canvas.height=Math.max(1,Math.round(after.height*scale));
    const {width,height}=canvas,ctx=canvas.getContext('2d',{willReadFrequently:true});
    const sample=source=>{
      ctx.drawImage(source,0,0,width,height);
      return ctx.getImageData(0,0,width,height);
    };
    const base=sample(before).data,patch=sample(after);
    let count=0;
    for(let i=0;i<base.length;i+=4){
      let peak=0;
      for(let c=i;c<i+3;c++){
        const diff=Math.abs(patch.data[c]-base[c]);
        patch.data[c]=diff*4;peak=Math.max(peak,diff);
      }
      if(peak>=3)count++;
      patch.data[i+3]=255;
    }
    ctx.putImageData(patch,0,0);
    const text=$('p',delta);
    text.title='缩略图任一颜色通道变化至少 3 级（0–255）的像素占比。';
    text.textContent=`差异放大 4 倍　·　缩略图变化 ${(100*count/(width*height)).toFixed(1)}%`;
  }
}
