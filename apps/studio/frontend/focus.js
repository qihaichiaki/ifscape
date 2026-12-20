import {$,$$,icon,num,clamp,errorLabel} from './ui.js';
import {dist,lens} from './geometry.js';
import {sample} from './motion-data.js';
import {bakeFocus,focusDepth,locate,surface} from './focus-data.js';

const row=(key,name,max,stop,step=1)=>`<label class="optics-row"><span>${name}</span>
  <input data-lens-slide="${key}" type="range" min="0" max="${stop}" step="${step}" aria-label="${name} 滑块">
  <input data-lens="${key}" type="number" min="0" max="${max}" step="any" required aria-label="${name}"></label>`;

export function choices(list,all,query='',labels){
  const q=query.toLowerCase(),rows=[];
  for(const name of all){
    const label=labels&&Object.hasOwn(labels,name)?labels[name]+' · '+name:name;
    if(q&&!label.toLowerCase().includes(q))continue;
    rows.push(new Option(label,name));
    if(rows.length===96)break;
  }
  list.replaceChildren(...rows);
}

// The lock only steers this editing gesture at a frozen instant. A scene or
// cinematic file contains ordinary Camera3D numbers, never viewport state.
export class Optics{
  constructor(t){
    this.t=t;
    this.overlay=document.createElement('div');
    this.overlay.className='focus-layer';
    this.overlay.hidden=true;
    this.overlay.innerHTML='<span></span>';
    t.after.after(this.overlay);
    t.frame.addEventListener('pointerdown',async e=>{
      if(!this.picking||e.button!==0||!e.isPrimary||e.target.closest('input'))return;
      e.preventDefault();e.stopImmediatePropagation();t.stopClock();
      if(t.stale()){t.guard();return;}
      try{
        const {world,id}=surface(await t.surfaceAt(e));
        this.subject=id;
        this.node='';
        if(this.subjectBox){
          this.subjectBox.value=id;
          this.loadNodes();
        }
        this.setPoint(world,id+' 表面');
      }catch(error){this.report(errorLabel(error));}
    },true);
    const stop=e=>{
      if(e.key!=='Escape'||!this.picking)return;
      e.preventDefault();e.stopImmediatePropagation();this.mode(false);
    };
    t.dialog.addEventListener('keydown',stop,true);
    t.dialog.addEventListener('close',()=>t.dialog.removeEventListener('keydown',stop,true),{once:true});
  }
  reset(){
    this.lock=null;this.mark=null;
    this.subject=this.node='';
    this.mode(false);
  }
  mount(host){
    this.mode(false);
    this.subjectBox=null;
    this.host=host;
    this.overlay.hidden=true;
    if(!host)return;
    const {t}=this;
    host.classList.add('optics');
    host.innerHTML=`<h3>景深 <span id="lensDistance"></span></h3>
      <div class="optics-tools">
        <button id="lensPick" aria-pressed="false" title="点击画面中的模型表面，设为清晰平面">${icon('focus',14)}点选对焦</button>
        <button id="lensAuto" title="随当前镜头的注视距离调整焦平面">跟随目标</button>
        <button id="lensOff">关闭景深</button>
      </div>
      ${row('focus','对焦 m',1000000,1000)}
      ${row('focusRadius','清晰半径 m',1000000,1,.005)}
      ${row('aperture','入瞳 mm',256,256)}
      <div id="lensPoint" hidden>
        <label><input id="lensHold" type="checkbox">调整机位时锁定</label>
        <span id="lensSubject" class="clip"></span>
        ${t.seq?'<button id="lensBake" title="将同一世界点写入各镜头键的焦平面距离，可一次撤销">写入全部镜头键</button>':''}
      </div>
      <p id="lensStatus" class="hint" role="status"></p>
      <details id="lensAnchor">
        <summary>对准对象或骨骼</summary>
        <div><input id="lensId" list="lensActors" aria-label="对焦对象 ID" placeholder="对象 ID" autocomplete="off">
          <button id="lensRoot">对象原点</button></div>
        <datalist id="lensActors"></datalist>
        <div><input id="lensNode" list="lensNodes" aria-label="对焦挂点" placeholder="搜索命名节点" autocomplete="off" disabled>
          <button id="lensJoint" disabled>挂点对焦</button></div>
        <datalist id="lensNodes"></datalist>
        <p class="hint">取当前画面时刻的挂点位置。重名节点请用 #序号 区分。</p>
      </details>
      <p class="hint">对焦距离沿视轴测量，0 表示跟随镜头目标。清晰半径让焦点前后各一段距离保持清晰。入瞳越大，焦外越模糊。点选时若景深关闭，将从 24 mm 开始。</p>
      <p class="hint">锁定只辅助当前取景。${t.seq?'序列只保存各键的对焦距离，键间由引擎插值。':'修改景深会勾选写入完整开局镜头，请核对机位。'}</p>
      <h3>运动模糊</h3>
      ${row('shutter','快门角 °',360,360)}
      <p class="hint">0 关闭，180° 约为每秒 60 帧时曝光半帧。请在 D3D12 连续试玩中检查，单帧取景和硬切首帧不产生拖影。</p>`;
    const id=$('#lensId'),node=$('#lensNode');
    host.oninput=e=>{
      const input=e.target,key=input.dataset.lens||input.dataset.lensSlide;
      if(!key)return;
      const n=input.valueAsNumber;
      if(!input.validity.valid||!Number.isFinite(n)){t.schedule();return;}
      if(key==='focus')this.mark=this.lock=null;
      const value=key==='focus'&&input.type==='range'?this.distance(n):n;
      this.apply({[key]:value},input);
    };
    $('#lensPick').onclick=()=>this.mode(!this.picking);
    $('#lensAuto').onclick=()=>{this.mark=this.lock=null;this.apply({focus:0});};
    $('#lensOff').onclick=()=>this.apply({aperture:0});
    $('#lensHold').onchange=e=>{
      this.lock=e.target.checked?this.mark:null;
      if(this.lock)this.setPoint(this.lock.world,this.lock.label);else this.refresh();
    };
    if(t.seq)$('#lensBake').onclick=async()=>{
      try{
        const {world}=this.mark,{seq}=t;
        const change=await bakeFocus(t.player.api,t.base,seq,world);
        if(t.seq===seq&&t.desk.isConnected)t.edit(change,'已将当前世界点的对焦距离写入镜头键。可整体撤销。');
      }catch(error){this.report(errorLabel(error));}
    };
    id.value=this.subject||t.id||'';
    $('#lensAnchor').ontoggle=e=>{
      if(!e.currentTarget.open||!host.isConnected)return;
      this.subjectBox=id;
      this.actors=Object.keys(t.live.entities);
      choices($('#lensActors'),this.actors);
      this.loadNodes();
    };
    id.oninput=()=>{
      this.node='';
      this.subject=id.value;
      node.disabled=$('#lensJoint').disabled=true;
      choices($('#lensActors'),this.actors||[],id.value);
    };
    id.onchange=()=>this.loadNodes();
    node.oninput=()=>choices($('#lensNodes'),this.nodes||[],node.value,this.nodeLabels);
    const set=async anchor=>{
      try{
        const key=id.value,joint=anchor?node.value:'';
        if(anchor&&!joint)throw Error('请先选择一个命名节点。');
        const replay=t.cameraReplay,at=t.seq?.at;
        const point=await (replay?.point(at,key,joint)??locate(t.player,key,joint));
        if(t.cameraReplay!==replay||at!==t.seq?.at)return;
        if(!id.isConnected||id.value!==key)return;
        this.subject=key;this.node=joint;
        this.setPoint(point,joint?key+' · '+joint:key+' 原点');
      }catch(error){this.report(errorLabel(error));}
    };
    $('#lensRoot').onclick=()=>set(false);
    $('#lensJoint').onclick=()=>set(true);
    this.refresh();
  }
  async loadNodes(){
    const id=$('#lensId').value,input=$('#lensNode'),e=this.t.live.entities[id];
    input.disabled=$('#lensJoint').disabled=true;
    let names=[];
    this.nodeLabels=null;
    this.subject=id;
    try{
      if(e?.mesh?.model&&!e.mesh.model.startsWith('@')){
        const result=await sample(this.t.player.api,{id},{info:true});
        if(!input.isConnected||this.subject!==id)return;
        names=[...new Set(result.motion.nodes.map(n=>n[1]).filter(Boolean))];
        this.nodeLabels=result.motion.nodeLabels;
      }
    }catch(error){this.report(errorLabel(error));}
    this.nodes=names;
    choices($('#lensNodes'),names,'',this.nodeLabels);
    input.value=names.includes(this.node)?this.node:'';
    input.placeholder=names.length?'搜索 '+names.length+' 个命名节点':'无可用命名节点';
    input.disabled=$('#lensJoint').disabled=!names.length;
  }
  // Keep the zero sentinel reachable. Use logarithmic travel to give a
  // close portrait as much room on the slider as a distant landscape.
  span(){
    const {near,far}=this.t.camera;
    const lo=clamp(near,.001,1e5),hi=clamp(far,lo*1.001,1e6);
    return {lo,k:Math.log(hi/lo)};
  }
  distance(step){
    const {lo,k}=this.span();
    return step?Math.min(1e6,lo*Math.exp(k*(step-1)/999)):0;
  }
  step(metres){
    const {lo,k}=this.span();
    return metres?1+999*clamp(Math.log(metres/lo)/k,0,1):0;
  }
  mode(on){
    const {t}=this;
    if(on){
      t.stopClock();
      t.aimMode?.(false);
    }
    this.picking=on;
    t.frame.classList.toggle('picking-focus',on);
    this.refresh();
  }
  report(message){
    const label=$('#lensStatus',this.host);
    label.textContent=message;
    label.classList.add('error');
  }
  setPoint(world,label){
    const focus=focusDepth(this.t.camera,world);
    this.lock=this.mark={world,label};
    this.mode(false);
    this.apply({focus,aperture:this.t.camera.aperture||24});
  }
  apply(patch,active=null){
    const {t}=this;
    if(t.write)t.write.checked=true;
    t.setCamera({...t.camera,...patch},'custom',active);
  }
  project(camera,source){
    if(source==='sequence')return camera;
    if(source!=='custom'){
      this.mark=this.lock=null;
      return camera;
    }
    // Seeking shows the sequence's own focus. Editing aperture on a
    // different key must not silently replace that key's focal plane.
    if(this.lock&&(camera.eye!==this.t.camera.eye||camera.target!==this.t.camera.target)){
      try{return {...camera,focus:focusDepth(camera,this.lock.world)};}
      catch{return camera;}
    }
    return camera;
  }
  refresh(active){
    const {host,t,mark}=this;
    this.overlay.hidden=true;
    if(!host?.isConnected)return;
    const c=t.camera,f=c.focus||dist(c.eye,c.target);
    for(const input of $$('[data-lens],[data-lens-slide]',host)){
      if(input===active)continue;
      const k=input.dataset.lens||input.dataset.lensSlide;
      input.value=k==='focus'&&input.type==='range'?this.step(c.focus):
        k==='focus'?+(c.focus||0).toPrecision(7):num(c[k]||0);
    }
    $('#lensDistance').textContent=(c.focus?'':'目标 ')+num(f)+' m';
    $('#lensPick').setAttribute('aria-pressed',this.picking);
    $('#lensPoint').hidden=!mark;
    const status=$('#lensStatus');
    status.classList.remove('error');
    status.textContent=this.picking?'请单击模型表面，按 Esc 取消。':
      c.ortho?'正交投影不显示景深。':!c.aperture?'景深已关闭。':
      f<c.near?'焦平面近于裁剪面，实际按近裁剪面渲染。':'';
    if(!mark)return;
    $('#lensHold').checked=!!this.lock;
    $('#lensSubject').textContent=$('#lensSubject').title=mark.label;
    try{
      const target=focusDepth(c,mark.world);
      const d=target-f;
      const hit=Math.abs(d)<Math.max(.0001,f*.00001);
      if(!this.picking&&!status.textContent&&!hit)
        status.textContent='标记深度 '+num(target)+' m，偏离焦平面 '+num(Math.abs(d))+' m。';
      const p=lens(c,t.after.width,t.after.height).project(mark.world);
      if(!p||p[0]<0||p[0]>=t.after.width||p[1]<0||p[1]>=t.after.height){
        if(!this.picking)status.textContent='标记已在画面外。'+status.textContent;
        return;
      }
      const cursor=$('span',this.overlay);
      cursor.style.left=(p[0]/t.after.width*100)+'%';
      cursor.style.top=(p[1]/t.after.height*100)+'%';
      cursor.classList.toggle('focused',hit);
      this.overlay.hidden=false;
    }catch(error){this.report(errorLabel(error));}
  }
}
