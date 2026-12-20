import {$,api,errorLabel,icon,ptr} from './ui.js';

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
  }
  dismiss(){
    this.token=null;
    this.pair.disabled=this.toggle.disabled=false;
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
    const token=this.token={};
    const ticks=t.player.ticks;
    this.pair.disabled=this.toggle.disabled=true;
    const current=()=>this.token===token&&t.desk.isConnected&&!t.stale();
    try{
      const result=await api('ui',{v:1,op:'material.compare',session:t.app.session,copy:s.copy,base:s.revision,
        args:{scene:s.editorScene,content:s.content,stamp:s.stamp,generation:t.live.generation,frame:t.live.frame,ticks,
          changes,camera3d,hidden,timeOffset,image}});
      if(!current())return;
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
      if(this.token===token)this.pair.disabled=this.toggle.disabled=false;
    }
  }
}
