// Display what the player actually drew. The capture, crop and pick coordinates
// always address the final output, never the internal reconstruction buffer.
import {$,$$,clamp} from './ui.js';

export function validateTemporal({renderScale,temporalAA,temporalSharpness}){
  if(renderScale!==undefined&&(!Number.isFinite(renderScale)||renderScale<.5||renderScale>1))
    throw Error('渲染比例须为 0.5 到 1 之间的数值。');
  if(temporalAA!==undefined&&typeof temporalAA!=='boolean')throw Error('时间抗锯齿应为 true 或 false。');
  if(temporalSharpness!==undefined&&(!Number.isFinite(temporalSharpness)||temporalSharpness<0||temporalSharpness>1))
    throw Error('时序锐化须为 0 到 1 之间的数值。');
}

const percent=n=>Math.round(n*1000)/10+'%';
function sizes(t){
  if(!t?.inputSize||!t.outputSize)return '';
  return t.inputSize.join('×')+' → '+t.outputSize.join('×');
}

// Take the same rectangle from both unscaled, unadorned output canvases.
// Near a corner, slide the rectangle inwards instead of stretching its contents.
function crop(canvas,source,x,y,w,h,dpr){
  const left=clamp(x-Math.floor(w/2),0,source.width-w);
  const top=clamp(y-Math.floor(h/2),0,source.height-h);
  if(canvas.width!==w)canvas.width=w;
  if(canvas.height!==h)canvas.height=h;
  canvas.style.width=w/dpr+'px';canvas.style.height=h/dpr+'px';
  const ctx=canvas.getContext('2d');
  ctx.imageSmoothingEnabled=false;
  ctx.drawImage(source,left,top,w,h,0,0,w,h);
  canvas.title=`左上角 [${left}, ${top}]　${w} × ${h} px`;
}

export class Resolution {
  constructor(grade){
    this.grade=grade;
    this.desk=grade.desk;
    this.watch=new ResizeObserver(()=>this.draw());
    this.desk.dialog.addEventListener('close',()=>this.watch.disconnect(),{once:true});
  }
  mount(){
    this.watch.disconnect();
    if(!this.grade.active)return;
    const {panel,live}=this.desk;
    const current=live.resources?.gpu?.stage?.temporal;
    $('.grade-presets',panel).insertAdjacentHTML('afterend',`
      <button id="resolutionJump" title="跳到渲染比例和原尺寸细节对照">
        <span>渲染比例和细节</span><span></span>↓</button>`);
    const row=$('[data-key="renderScale"]',panel);
    row.insertAdjacentHTML('afterend',`
      <div class="grade-presets scale-presets">${[.5,.67,.75,1].map(n=>
        `<button data-scale="${n}">${percent(n)}</button>`).join('')}</div>
      <div class="scale-info">
        <div title="试调画面的内部输入 → 最终输出">试调 <code id="scaleTrial"></code></div>
        <div><span id="scaleMode"></span><code id="scaleLive"></code></div>
        <p id="scaleStatus"></p>
        <label title="固定当前镜头、光照、调色，左图只重置渲染比例">
          <input type="checkbox" id="scaleOnly">对照 100% 输入 · 1:1 细节</label>
        <div id="scalePair" hidden>
          <figure><canvas id="scaleBefore"></canvas><figcaption>100% 输入</figcaption></figure>
          <figure><canvas id="scaleAfter"></canvas><figcaption>当前试调</figcaption></figure>
          <div>Ctrl + 单击画面定位 <code id="scalePixel"></code></div>
        </div>
      </div>`);
    $('#resolutionJump',panel).onclick=()=>row.scrollIntoView({block:'start'});
    for(const button of $$('[data-scale]',panel))button.onclick=()=>this.desk.change('renderScale',+button.dataset.scale);
    const status=$('#scaleLive',panel);
    $('#scaleMode',panel).textContent=current?.upscaling?'现场 · 重建':current?.enabled?'现场 · 抗锯齿':'现场';
    status.textContent=sizes(current)||'播放器未报告尺寸';
    status.title='现场的内部输入 → 最终输出'+(current?.samples?`　时序历史 ${current.samples} 帧`:'');
    $('#scaleOnly',panel).onchange=e=>this.grade.compare(e.target.checked?'scale':null);
    this.pair=$('#scalePair',panel);
    this.watch.observe(this.pair);
    this.point=null;
    this.reset('读取中…');
  }
  reset(label){
    this.ready=false;
    this.pair.hidden=true;
    $('#scaleTrial',this.desk.panel).textContent=label;
    $('#resolutionJump span:last-child',this.desk.panel).textContent='';
    $('#scaleStatus',this.desk.panel).textContent='';
  }
  refresh(){
    const {panel,values}=this.desk,scale=values.environment.renderScale;
    for(const button of $$('[data-scale]',panel))button.setAttribute('aria-pressed',String(scale===+button.dataset.scale));
    const active=this.grade.mode==='scale';
    $('#scaleOnly',panel).checked=active;
    if(!active)this.pair.hidden=true;
  }
  stats(lighting){
    this.ready=true;
    this.pair.hidden=this.grade.mode!=='scale';
    const {panel}=this.desk,t=lighting?.temporal,actual=sizes(t);
    $('#scaleTrial',panel).textContent=actual||'播放器未报告尺寸';
    const aa=$('[data-key="temporalAA"]',panel);
    $('span',aa).textContent=t?.upscaling?'原尺寸 TAA':'时间抗锯齿';
    aa.title=t?.upscaling?'低于 100% 自动使用时序重建。此开关控制回到原尺寸后的时间抗锯齿。':'';
    $('#resolutionJump span:last-child',panel).textContent=actual?`${percent(t.inputSize[0]/t.outputSize[0])} · ${t.inputSize.join('×')}`:'';
    const note=$('#scaleStatus',panel);
    if(actual&&t.upscaling){
      const [w,h]=t.inputSize,[ow,oh]=t.outputSize;
      note.textContent=`输入像素量 ${percent(w*h/(ow*oh))}。试调仅重建静帧，应用后按 F5 看连续时序效果。`;
    }else if(lighting&&lighting.shadowMethod!=='dxr'){
      note.textContent='渲染比例仅在 D3D12 生效。可保存设置，当前播放器保持原尺寸。';
    }else{
      note.textContent='D3D12 低于 100% 时自动使用时序重建。试调仅显示静帧。';
    }
  }
  draw(){
    if(!this.point||!this.pair?.isConnected||this.pair.hidden)return;
    const [x,y]=this.point,{before,after}=this.desk;
    const dpr=window.devicePixelRatio||1;
    const w=Math.min(after.width,Math.floor($('figure',this.pair).clientWidth*dpr));
    const h=Math.min(after.height,Math.round(84*dpr));
    if(!w||!h)return;
    crop($('#scaleBefore',this.pair),before,x,y,w,h,dpr);
    crop($('#scaleAfter',this.pair),after,x,y,w,h,dpr);
    $('#scalePixel',this.pair).textContent=`[${x}, ${y}]`;
  }
}
