import {$,api,errorLabel,icon,ptr} from './ui.js';

function spotReport(pin,a,b){
  const rgb=row=>'#'+row.finalRGB.map(c=>c.toString(16).padStart(2,'0')).join('');
  const matches=row=>row.hit&&row.surface.entity===pin.surface.entity&&row.surface.material===pin.surface.material&&
    row.instance===pin.instance&&row.surface.model===pin.surface.model&&row.surface.nodeIndex===pin.surface.nodeIndex;
  const delta=(f,d=3)=>`${f(a).toFixed(d)} → ${f(b).toFixed(d)}`;
  const label=`${pin.pixel.join(', ')} · 成片（无界面）`;
  const tint=row=>`<i style="background:${rgb(row)}"></i>${rgb(row)}`;
  const same=matches(a)&&matches(b);
  return `<div>${label}　${tint(a)} → ${tint(b)}</div>
    <div>${same?`粗糙度 ${delta(v=>v.roughness)}　金属度 ${delta(v=>v.metallic)}`:
       '当前像素命中的表面已改变，请检查镜头或遮挡。'}</div>`;
}

// Use the same paused-player operation as Studio CLI. Never subtract a
// canvas copied during a drag from the later uncompressed render.
export class MaterialComparison{
  constructor(trial){
    this.t=trial;
    $('#lightSplit').insertAdjacentHTML('afterend',`<button id="matDelta" aria-pressed="false"
      title="看原画与试调的像素差异" aria-label="材质差异">${icon('layers',14)}差异</button>
      <button id="matPair" title="导出左右并排的原尺寸 PNG" aria-label="导出同帧材质对比 PNG">${icon('image',14)} PNG</button>`);
    trial.frame.insertAdjacentHTML('beforeend',`<div id="matDeltaLayer" hidden>
      <img alt="材质像素差异"><span></span><output></output></div>`);
    this.layer=$('#matDeltaLayer');
    this.toggle=$('#matDelta');
    this.pair=$('#matPair');
    this.toggle.onclick=()=>this.layer.hidden?this.capture('difference'):this.dismiss();
    this.pair.onclick=()=>this.capture('pair');
    if(trial.pin){
      const [x,y]=trial.pin.pixel,{width,height}=trial.player.canvas;
      this.toggle.insertAdjacentHTML('beforebegin',`<button id="matPixel" title="在当前镜头用原材质和试调材质分别复测像素 ${x}, ${y}">${icon('focus',14)}复测</button>`);
      trial.frame.insertAdjacentHTML('beforeend',`<i id="matPixelMark" style="left:${100*(x+.5)/width}%;top:${100*(y+.5)/height}%"></i>
        <output id="matPixelResult" ${y>=height/2?'class="top"':''} hidden></output>`);
      this.spot=$('#matPixel');
      this.report=$('#matPixelResult');
      this.spot.onclick=()=>this.report.hidden?this.capture('pixel'):this.dismiss();
    }
  }
  busy(state){
    this.pair.disabled=this.toggle.disabled=state;
    if(this.spot)this.spot.disabled=state;
  }
  dismiss(){
    this.token=null;
    this.busy(false);
    if(this.spot){
      this.report.hidden=true;
      this.spot.classList.remove('on');
      this.spot.setAttribute('aria-pressed','false');
    }
    this.toggle.classList.remove('on');
    this.toggle.setAttribute('aria-pressed','false');
    this.layer.hidden=true;
    $('img',this.layer).removeAttribute('src');
  }
  async capture(image){
    const t=this.t,s=t.s;
    if(t.saving||t.stale()||t.flash||t.playClock||t.rendering||t.pending||t.notice.classList.contains('error')){
      t.app.toast('请先暂停动态预览，等试调画面更新完毕。');return;
    }
    const plan=t.proposal();
    t.mirror.prepare(plan);
    const {camera3d,hidden,timeOffset,previews,environment}=plan.request;
    if(environment){
      t.app.toast('此处仅比较材质，请先还原或应用平面镜调整。');return;
    }
    const changes=previews.flatMap(({id,materials})=>Object.entries(materials).map(([slot,value])=>
      ({path:'/entities/'+ptr(id)+'/mesh/materials/'+ptr(slot),value})));
    if(!changes.length){t.app.toast('先试调一个材质参数，再与原画比较。');return;}
    if(image!=='pair')this.dismiss();
    const token=this.token={};
    const ticks=t.player.ticks;
    this.busy(true);
    const current=()=>this.token===token&&t.desk.isConnected&&!t.stale();
    try{
      const pixel=image==='pixel';
      const result=await api('ui',{v:1,op:pixel?'pixel':'material.compare',session:t.app.session,copy:s.copy,base:s.revision,
        args:{scene:s.editorScene,content:s.content,stamp:s.stamp,generation:t.live.generation,frame:t.live.frame,ticks,
          changes,camera3d,hidden,timeOffset,...(pixel?{point:t.pin.pixel,view:'scene',compare:true}:{image})}});
      if(!current())return;
      if(pixel){
        this.report.innerHTML=spotReport(t.pin,result.before.samples[0],result.samples[0]);
        this.report.hidden=false;
        this.spot.classList.add('on');
        this.spot.setAttribute('aria-pressed','true');
        return;
      }
      if(image==='pair'){
        const link=document.createElement('a');
        link.download=`Ifscape-material-${ticks}.png`;
        link.href=result.png;
        link.click();
        return;
      }
      const {pixels,ratio,bounds}=result.difference;
      const img=$('img',this.layer);
      img.src=result.png;
      await img.decode();
      if(!current())return;
      $('output',this.layer).textContent=pixels?
        `变化 ${(ratio*100).toFixed(2)}% · ${pixels.toLocaleString('zh-CN')} 像素 · 差值 ×4`:
        '当前画面没有明显差异。请检查表面可见性、光照和局部覆盖。';
      const box=$('span',this.layer);
      box.hidden=!bounds;
      if(bounds){
        const [x,y,w,h]=bounds;
        const horizontal=v=>100*v/result.width+'%',vertical=v=>100*v/result.height+'%';
        Object.assign(box.style,{left:horizontal(x),top:vertical(y),width:horizontal(w),height:vertical(h)});
      }
      this.layer.hidden=false;
      this.toggle.classList.add('on');
      this.toggle.setAttribute('aria-pressed','true');
    }catch(error){
      if(current())t.app.toast(errorLabel(error),true);
    }finally{
      if(this.token===token)this.busy(false);
    }
  }
}
