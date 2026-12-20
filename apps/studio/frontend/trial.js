// A paused real frame, optionally rendered twice for a same-time comparison.
// Only Apply reaches Document. Camera navigation never moves the player.
import {$,$$,btn,icon,clamp,num,errorLabel} from './ui.js';
import {sub,mul,dist,round,navigateCamera,cameraBasis} from './geometry.js';
import {MirrorPlane} from './mirror.js';

export const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
export const rgb=color=>typeof color==='string'?'#'+color.replace(/^#/,'').slice(0,6).toLowerCase():
  '#'+color.slice(0,3).map(x=>Math.round(clamp(x,0,1)*255).toString(16).padStart(2,'0')).join('');
export const linearToHex=linear=>rgb(linear.map(x=>x<=.0031308?12.92*x:1.055*x**(1/2.4)-.055));
export const hexToLinear=hex=>[1,3,5].map(i=>{
  const c=parseInt(hex.slice(i,i+2),16)/255;
  return +(c<=.04045?c/12.92:((c+.055)/1.055)**2.4).toFixed(7);
});
export function tint(original,color){
  if(rgb(original)===color.toLowerCase())return original;
  if(typeof original==='string')return color+original.replace(/^#/,'').slice(6);
  return [...round([1,3,5].map(i=>parseInt(color.slice(i,i+2),16)/255)),original[3]];
}

export async function showTrial(app,Type,options){
  const {player}=app,scene=player.observer;
  if(!player.api||!player.last||scene.drag||$('#modal').open)return;
  if(app.review.active&&(!Type.reviewInspection||app.review.compare.active)){
    app.toast('请先结束回看或对比。');return;
  }
  scene.cancelPlace();scene.exitFlight();
  await scene.finishView();
  await app.queue;
  // A CLI edit can install its inspector revision before the matching
  // native frame is ready. Start the trial against that same frame.
  await app.mounting;
  if($('#modal').open||app.state.dimension!=='3d')return;
  if(app.state.content!==player.content||(!Type.liveInspection&&app.state.editorScene!==player.last?.scene)){
    app.toast('请回到当前草稿的开局场景后再试调。',true);return;
  }
  if(app.review.active)app.review.pause();
  else if(!player.native||player.playing||player.stopped)await player.operate('pause');
  try{
    if(Type.prepare)options=await Type.prepare(app,options);
    const trial=new Type(app,options);
    trial.open();
    app.trial=trial;
  }catch(error){app.toast(errorLabel(error),true);}
}

export class Trial{
  timeOffset=0;
  header='';
  constructor(app){
    this.app=app;
    this.player=app.player;
    this.s=app.state;
    this.reviewClip=app.review.active?app.review.clip:null;
    this.live=this.player.last;
    const game=this.s.view.mode==='game';
    this.hidden=game?[]:this.player.observer.hidden();
    this.id=this.s.selection;
    this.sourceCamera=this.s.document.values.camera3d;
    this.initialSource=game?'game':'editor';
    this.camera=this.initialCamera=game?this.live.camera3d:this.s.editorCamera;
    this.dialog=$('#modal');
  }
  open(){
    const {width,height}=this.player.canvas;
    const tabButtons=this.tabs.map(([id,label])=>`<button data-light-tab="${id}">${label}</button>`).join('');
    this.app.modal(this.title+'　·　第 '+this.player.ticks+' 帧',
      `<div class="lighting-desk">
        <section class="lighting-stage">
          <div class="lighting-toolbar">
            ${icon('camera')}<select id="lightSource" aria-label="取景来源">
              <option value="editor">观察镜头</option><option value="game">玩家镜头</option>
              <option value="source">开局镜头</option><option value="custom" disabled>自由取景</option></select>
            <label id="lightFov"></label>
            ${this.canFrame?'<button id="trialFocus" title="聚焦主对象">'+icon('focus',14)+'聚焦</button>':''}
            <button id="lightGrid" class="push" title="三分线" aria-pressed="false">${icon('grid',14)}三分线</button>
            <button id="lightSplit" title="对比试调前后" aria-pressed="false">${icon('split',14)}对比</button>
          </div>
          <div class="lighting-mat">
            <div id="lightFrame">
              <canvas id="lightBefore" width="${width}" height="${height}"></canvas>
              <canvas id="lightAfter" width="${width}" height="${height}"></canvas>
              <div id="lightRule" hidden></div>
              <div id="lightWipe" hidden>
                <span>${this.beforeName}</span><span>试调</span>
                <input type="range" min="0" max="100" value="50" aria-label="左右对比位置">
              </div>
            </div>
          </div>
          <div class="trial-motion" title="仅预览风、材质、海面和云层随时间的变化，不会推进游戏。">
            <button id="trialPlay" aria-label="播放或暂停材质与环境动态" aria-pressed="false">${icon('play',14)}</button>
            <input type="range" id="trialTime" min="0" max="12" step=".01" value="0" aria-label="环境预览秒数">
            <span class="mono" id="trialTimeValue">+0.00 s</span>
            <button id="trialZero" title="回到暂停时刻">${icon('reset',14)}</button>
            <span>仅预览动态</span>
          </div>
          <div class="lighting-info"><span><span id="lightNav">拖动环绕 · Shift 平移 · 滚轮推拉</span><span id="lightAim"> · ${this.aimHint}</span></span>
            <span class="push mono">${width} × ${height}</span>
            <canvas id="lightHistogram" width="144" height="34" title="画面亮度分布 · 不含辅助线和标注"></canvas>
          </div>
        </section>
        <aside>${this.header}
          <div class="lighting-tabs">${tabButtons}</div>
          <div class="lighting-fields scroll"></div>
          <button id="lightRevert">${icon('reset',14)}还原全部试调</button>
        </aside>
      </div>`,
      (this.writeCamera?'<label class="lighting-write"><input type="checkbox" id="lightWrite">一并写入开局镜头</label>':'')+`
       <span class="lighting-notice clip" role="status"></span><span class="push"></span>`+
       btn('dismiss','','取消','取消')+'<button id="lightApply" class="primary" disabled>应用到草稿</button>');
    this.desk=$('.lighting-desk');
    this.panel=$('.lighting-fields');
    this.apply=$('#lightApply');
    this.notice=$('.lighting-notice');
    this.write=$('#lightWrite');
    this.frame=$('#lightFrame');
    this.before=$('#lightBefore');this.after=$('#lightAfter');
    this.dialog.addEventListener('close',()=>this.close(),{once:true});
    this.watch=new ResizeObserver(()=>{
      const mat=this.frame.parentElement,scale=Math.min(mat.clientWidth/width,mat.clientHeight/height);
      this.frame.style.width=Math.round(scale*width)+'px';
      this.frame.style.height=Math.round(scale*height)+'px';
    });
    this.watch.observe(this.frame.parentElement);
    this.mirror=new MirrorPlane(this);
    this.bindFields();
    $('#lightRevert').onclick=()=>{
      this.reset();
      this.mirror.reset();
      this.setCamera(this.initialCamera,this.initialSource);
      this.stopClock();
      this.clock(0);
      if(this.write)this.write.checked=false;
      this.fields(this.tab);
    };
    if(this.write)this.write.onchange=()=>this.schedule();
    $('#trialFocus')?.addEventListener('click',()=>{
      const camera=this.focusCamera();
      if(camera)this.setCamera(camera);
    });
    this.apply.onclick=()=>this.commit();
    this.bindFrame();
    this.setCamera(this.camera,this.initialSource);
    this.fields(this.tab);
  }
  focusCamera(){return this.player.observer.framedCamera(this.id,this.camera,[this.id]);}
  clock(value){
    this.timeOffset=value;
    $('#trialTime').value=value;
    $('#trialTimeValue').textContent='+'+value.toFixed(2)+' s';
    this.schedule();
  }
  stopClock(){
    if(!this.playClock)return;
    cancelAnimationFrame(this.playClock);
    this.playClock=0;
    // The shared modal has already detached our desk on the close event.
    const button=$('#trialPlay',this.desk);
    button.innerHTML=icon('play',14);
    button.setAttribute('aria-pressed','false');
  }
  toggleClock(){
    if(this.playClock){this.stopClock();this.schedule();return;}
    const start=performance.now()-this.timeOffset*1000;
    let previous=0;
    const tick=now=>{
      if(!this.dialog.open||!this.desk.isConnected){this.stopClock();return;}
      this.playClock=requestAnimationFrame(tick);
      if(now-previous<1000/24)return;
      previous=now;
      this.clock((Math.max(now-start,0)/1000)%12);
    };
    this.playClock=requestAnimationFrame(tick);
    $('#trialPlay').innerHTML=icon('pause',14);
    $('#trialPlay').setAttribute('aria-pressed','true');
  }
  bindFrame(){
    $('#trialPlay').onclick=()=>this.toggleClock();
    $('#trialTime').oninput=e=>{this.stopClock();this.clock(e.target.valueAsNumber);};
    $('#trialZero').onclick=()=>{this.stopClock();this.clock(0);};
    const split=$('#lightSplit'),grid=$('#lightGrid'),wipe=$('#lightWipe'),divider=$('input',wipe);
    divider.oninput=()=>this.frame.style.setProperty('--divide',divider.value+'%');
    split.onclick=()=>{
      wipe.hidden=!wipe.hidden;
      split.classList.toggle('on',!wipe.hidden);
      split.setAttribute('aria-pressed',!wipe.hidden);
      this.frame.classList.toggle('compare',!wipe.hidden);
      this.frame.classList.remove('paired');
      this.schedule();
    };
    grid.onclick=()=>{
      const rule=$('#lightRule');
      rule.hidden=!rule.hidden;
      grid.classList.toggle('on',!rule.hidden);
      grid.setAttribute('aria-pressed',!rule.hidden);
    };
    $('#lightSource').onchange=e=>{
      const which=e.target.value;
      const cameras={editor:this.s.editorCamera,game:this.live.camera3d,source:this.sourceCamera};
      this.setCamera(cameras[which],which);
    };
    let drag;
    this.frame.onpointerdown=e=>{
      if(e.target===divider||e.button>1||!e.isPrimary)return;
      e.preventDefault();
      this.frame.setPointerCapture(e.pointerId);
      if(this.mirror.picking&&e.button===0){this.stopClock();this.mirror.capture(e);return;}
      if(e.altKey&&this.pickAt){this.stopClock();this.pickAt(e);return;}
      if(e.altKey&&!this.camera.ortho){
        drag={kind:'sun'};
        this.frame.classList.add('aiming');this.pointSun(e);return;
      }
      drag={x:e.clientX,y:e.clientY,kind:e.shiftKey||e.button===1?'pan':'orbit'};
    };
    this.frame.onlostpointercapture=()=>{drag=null;this.frame.classList.remove('aiming');};
    this.frame.onpointermove=e=>{
      if(!drag||!this.frame.hasPointerCapture(e.pointerId))return;
      if(drag.kind==='sun'){this.pointSun(e);return;}
      this.setCamera(navigateCamera(this.camera,drag.kind,e.clientX-drag.x,e.clientY-drag.y,
        this.frame.clientWidth,this.frame.clientHeight,1));
      drag.x=e.clientX;drag.y=e.clientY;
    };
    this.frame.onwheel=e=>{
      e.preventDefault();
      const scale=Math.exp(clamp(e.deltaY*(e.deltaMode?20:1),-360,360)*.0018),cam=this.camera;
      if(cam.ortho)this.setCamera({...cam,height:clamp(cam.height*scale,.01,cam.far*2)});
      else{
        const d=clamp(dist(cam.eye,cam.target)*scale,cam.near*1.5,cam.far*.95);
        this.setCamera({...cam,eye:sub(cam.target,mul(cameraBasis(cam).front,d))});
      }
    };
    const lens=$('#lightFov');
    lens.innerHTML='<span></span><input type="range"><input type="number" step="any" required>';
    lens.oninput=e=>{
      if(!Number.isFinite(e.target.valueAsNumber)){this.schedule();return;}
      const key=this.camera.ortho?'height':'fov';
      this.setCamera({...this.camera,[key]:e.target.valueAsNumber},'custom',e.target);
    };
  }
  setCamera(cam,which='custom',active=null){
    this.camera=cam;
    $('#lightSource').value=which;
    $('#lightAim').hidden=cam.ortho&&!this.pickAt;
    const lens=$('#lightFov'),label=cam.ortho?'正交高度':'视角 °';
    $('span',lens).textContent=label;
    for(const input of $$('input',lens)){
      const slider=input.type==='range';
      input.setAttribute('aria-label',label+(slider?'滑块':''));
      if(slider)Object.assign(input,cam.ortho?{min:.1,max:100,step:.1}:{min:10,max:120,step:1});
      if(input!==active)input.value=num(cam.ortho?cam.height:cam.fov);
    }
    this.schedule();
  }
  baseRequest(){
    return {op:'observe',camera3d:this.camera,hidden:this.hidden,timeOffset:this.timeOffset};
  }
  pickSamples(e){
    const rect=this.frame.getBoundingClientRect(),u=(e.clientX-rect.left)/rect.width,v=(e.clientY-rect.top)/rect.height;
    const before=this.frame.classList.contains('compare')&&u<+$('#lightWipe input').value/100;
    const request=before?this.baseRequest():this.proposal().request;
    const {width,height}=this.s.document.files['game.json'];
    return async(dx=0,dy=0)=>{
      const point=[u*width+dx,v*height+dy];
      if(point[0]<0||point[1]<0||point[0]>=width||point[1]>=height)return {};
      const result=await this.player.observe({...request,point});
      if(!result.ok)throw Error(result.errors?.join(' ')||'无法选取表面。');
      return result.pick;
    };
  }
  stale(){
    return this.app.state.copy!==this.s.copy||this.app.state.revision!==this.s.revision||
      this.live!==this.player.last||this.player.playing||this.app.review.playing||
      (this.app.review.active?this.app.review.clip:null)!==this.reviewClip;
  }
  guard(){
    if(!this.saving&&this.stale())this.fail('工作区或游戏已刷新。请关闭后重新试调。');
  }
  fail(message){
    this.stopClock();
    this.apply.disabled=true;
    this.notice.classList.add('error');
    this.notice.textContent=this.notice.title=message;
  }
  schedule(){
    if(!this.playClock)this.apply.disabled=true;
    this.frame?.setAttribute('aria-busy','true');
    if(this.rendering){this.again=true;return;}
    if(this.pending)return;
    const render=async()=>{
      this.pending=null;
      this.rendering=true;
      try{await this.draw();}
      finally{
        this.rendering=false;
        if(this.again&&this.desk.isConnected){this.again=false;this.schedule();}
        else this.frame?.setAttribute('aria-busy','false');
      }
    };
    // The playback clock is already driven by requestAnimationFrame. Do
    // not spend another display interval waiting to request a native frame.
    if(this.playClock&&this.cameraReplay)render();
    else this.pending=requestAnimationFrame(render);
  }
  render(request,canvas){return this.player.draw(request,canvas);}
  async draw(){
    if(!this.desk.isConnected||this.saving)return;
    if(this.stale()){this.guard();return;}
    try{
      const invalid=$('input[type="number"]:invalid',this.desk);
      if(invalid)throw Error('请输入有效数值（'+invalid.getAttribute('aria-label')+'）。');
      const plan=this.proposal();
      this.mirror.prepare(plan);
      const {changes,request,hint}=plan;
      if(changes.length>128)throw Error('一次最多应用 128 项。请减少选择的材质或对象。');
      if(this.camera.ortho?this.camera.height<=0:this.camera.fov<=0||this.camera.fov>=179)
        throw Error('视角需在 0° 到 179° 之间，正交高度应大于 0。');
      if(this.frame.classList.contains('compare')){
        const reference=this.referenceRequest?.(plan),key=reference?JSON.stringify(reference):'';
        if(this.baseCamera!==this.camera||this.baseTime!==this.timeOffset||this.baseKey!==key){
          this.baseCamera=null;
          await this.render(reference||this.baseRequest(),this.before);
          if(!this.desk.isConnected||this.again)return;
          this.baseCamera=this.camera;
          this.baseTime=this.timeOffset;
          this.baseKey=key;
        }
      }
      const result=await this.render(request,this.after);
      if(!this.desk.isConnected||this.stale()){this.guard();return;}
      if(this.again&&!this.playClock)return;
      if(this.baseCamera&&this.frame.classList.contains('compare'))this.frame.classList.add('paired');
      this.mirror.draw(request,result);
      if(!this.playClock){
        clearTimeout(this.meter);
        this.meter=setTimeout(()=>this.histogram(),110);
      }
      this.notice.classList.remove('error');
      this.notice.textContent=this.notice.title=hint;
      this.apply.disabled=!changes.length||this.mirror.picking;
      this.apply.textContent=changes.length?'应用 '+changes.length+' 项到草稿':'应用到草稿';
      return changes;
    }catch(error){this.fail(errorLabel(error));}
  }
  histogram(){
    // Read a small decimated 2D copy only after the drag pauses. This
    // describes the displayed image, not linear HDR values in the renderer.
    if(!this.desk.isConnected)return;
    if(!this.probe){
      const canvas=document.createElement('canvas');canvas.width=160;canvas.height=90;
      this.probe=canvas.getContext('2d',{willReadFrequently:true});
    }
    this.probe.drawImage(this.after,0,0,160,90);
    const data=this.probe.getImageData(0,0,160,90).data,bins=new Uint32Array(72);
    for(let i=0;i<data.length;i+=4)bins[Math.floor((.2126*data[i]+.7152*data[i+1]+.0722*data[i+2])*72/256)]++;
    const c=$('#lightHistogram').getContext('2d'),peak=Math.sqrt(Math.max(...bins));
    c.clearRect(0,0,144,34);c.fillStyle='#77d6c5';
    bins.forEach((v,i)=>c.fillRect(i*2,34,2,-Math.sqrt(v)*33/peak));
  }
  async commit(){
    if(this.saving||this.committing)return;
    this.stopClock();
    this.committing=true;
    this.apply.disabled=true;
    let changes;
    try{changes=await this.draw();}finally{this.committing=false;}
    if(!changes?.length||this.mirror.picking)return;
    this.saving=true;
    this.apply.disabled=true;
    const result=await this.submit(changes,e=>this.fail(errorLabel(e)));
    this.saving=false;
    if(!result||!this.desk.isConnected)return;
    this.dialog.close();
    this.app.toast('已应用 '+changes.length+' 项到草稿。Ctrl + Z 整体撤销。');
  }
  submit(changes,fail){
    return this.app.op('edit',{changes,label:this.title},this.s.revision,fail);
  }
  close(){
    this.stopClock();
    if(this.app.trial===this)this.app.trial=null;
    this.watch.disconnect();
    clearTimeout(this.meter);
    cancelAnimationFrame(this.pending);
    if(!this.app.closed&&this.app.state.copy===this.s.copy)this.player.observer.render();
  }
}
