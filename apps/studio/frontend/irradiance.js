// Diffuse lighting stays in the player. These guides describe the
// mounted world-space sample grid and never contribute to a rendered image.
import {$,$$,clamp,num} from './ui.js';
import {add,mul,boxCorners} from './geometry.js';
import {LiveControls,liveInfo,livePoints,validateLive} from './live-field.js';
import {probeSamples,probeLabel,mapProbe,projectProbe} from './probe-markers.js';

export const fieldRows=[
  ['irradiance','烘焙文件'],['irradianceBlend','混合',0,1],['irradianceIntensity','强度',0,8],
  ['irradianceBias','法线偏移',0,.5,.005]
];
export function validateField(env){
  validateLive(env.diffuseGI);
  for(const [key,label,,max] of fieldRows.slice(1)){
    const limit=key==='irradianceIntensity'?64:max;
    if(!Number.isFinite(env[key])||env[key]<0||env[key]>limit)throw Error(`${label}需在 0 到 ${limit} 之间。`);
  }
}

const vector=point=>point.map(num).join('　');

export class Irradiance {
  constructor(desk){
    this.desk=desk;
    this.split=$('#lightSplit');
    this.live=new LiveControls(this);
  }
  get env(){return this.desk.values.environment;}
  get active(){return this.desk.environmentTab==='field'&&this.desk.tab==='ibl';}
  get auditing(){return this.active&&this.info?.live&&this.live.dxr&&this.visible&&this.audit&&!this.desk.playClock;}
  get isolating(){return this.active&&this.only&&!!this.info;}
  reference({request}){
    if(!this.isolating)return;
    const patch=this.baked&&this.live.baked?{diffuseGI:false,irradiance:this.env.irradiance}:
      {diffuseGI:false,irradiance:'',irradianceBlend:0};
    return {...request,environment:{...request.environment,...patch}};
  }
  mount(){
    const {panel}=this.desk;
    if(!this.active)return;
    this.live.mount();
    if(!this.entered){
      this.entered=true;
      this.desk.frame.addEventListener('pointerdown',e=>this.pickProbe(e),true);
      this.split.addEventListener('click',()=>{
        if(!this.desk.frame.classList.contains('compare')){
          this.only=false;
          if(this.active)this.labels();
        }
      });
    }
    panel.insertAdjacentHTML('beforeend',`
      <div id="fieldInfo" hidden>
        <div class="field-readout" id="fieldBias"></div>
        <div class="field-controls">
          <button id="fieldFrame" aria-pressed="false" title="斜视网格全貌，再按一次返回。仅切换试调取景。">查看范围</button>
          <label><input id="fieldOnly" type="checkbox">只对比间接光</label>
        </div>
        <label class="field-controls" id="fieldBaked"><input type="checkbox">左侧使用烘焙文件</label>
        <div id="fieldStatus" role="status"></div>
        <div id="fieldExtent"></div>
        <label class="field-controls"><input id="fieldShow" type="checkbox">显示范围与分层采样</label>
        <div id="fieldSlice" hidden>
          <label class="field-controls" id="fieldAudit" hidden title="只在查看实时采样点的静止画面中读取显卡布局">
            <input type="checkbox">检查偏移与失效点 · 读取显卡</label>
          <div class="field-readout" id="fieldAuditNote" role="status"></div>
          <label class="field-controls">高度层<input id="fieldLayer" type="range" min="0" step="1"><code></code></label>
          <div class="field-controls" id="fieldChecks" hidden>
            <button data-probe="relocated" title="跳到下一个偏移点，跨层循环"></button>
            <button data-probe="inactive" title="跳到下一个失效点，跨层循环"></button>
          </div>
          <canvas id="fieldMap" width="560" height="168" tabindex="0" role="group"
            aria-label="俯视采样图。方向键移动采样点，横向为 X，纵向为 Z"></canvas>
          <div class="field-readout" id="fieldSample"></div>
          <p class="hint" id="fieldLegend"></p>
        </div>
      </div>
      <p id="fieldHelp" class="hint"></p>`);
    $('#fieldFrame').onclick=()=>this.frame();
    $('#fieldBaked input').onchange=e=>{
      this.baked=e.target.checked;this.labels();this.desk.schedule();
    };
    $('#fieldOnly').onchange=e=>{
      this.only=e.target.checked;
      if(this.only&&!this.desk.frame.classList.contains('compare'))this.split.click();
      this.labels();this.desk.schedule();
    };
    $('#fieldShow').onchange=e=>{
      this.show(e.target.checked);
      if(this.audit)this.desk.schedule();
      if(e.target.checked)$('#fieldSlice').scrollIntoView({block:'nearest'});
    };
    $('#fieldAudit input').onchange=e=>{this.audit=e.target.checked;this.desk.schedule();};
    $('#fieldLayer').oninput=e=>{this.y=e.target.valueAsNumber;this.draw();};
    for(const button of $$('[data-probe]',panel))button.onclick=()=>this.nextProbe(button.dataset.probe);
    const map=$('#fieldMap');
    map.onclick=e=>{
      const rect=map.getBoundingClientRect(),[nx,,nz]=this.info.grid;
      this.x=clamp(Math.floor((e.clientX-rect.left)/rect.width*nx),0,nx-1);
      this.z=clamp(Math.floor((e.clientY-rect.top)/rect.height*nz),0,nz-1);
      this.readProbe();
    };
    map.onkeydown=e=>{
      const step={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!step)return;
      e.preventDefault();e.stopPropagation();
      const [nx,,nz]=this.info.grid;
      this.x=clamp(this.x+step[0],0,nx-1);
      this.z=clamp(this.z+step[1],0,nz-1);
      this.readProbe();
    };
    this.rebuild=true;
  }
  frame(){
    if(!this.info&&!this.saved)return;
    const {camera,player,frame}=this.desk,compare=frame.classList.contains('compare');
    if(this.saved){
      const {view,source,split,only,visible}=this.saved;
      this.saved=null;
      if(split!==compare)this.split.click();
      this.only=only;
      this.desk.setCamera(view,source);
      this.show(visible);
    }else{
      this.saved={view:camera,source:$('#lightSource').value,split:compare,only:this.only,visible:!!this.visible};
      if(compare)this.split.click();
      // Looking along a grid axis collapses a whole row of samples into one
      // dot in an orthographic camera. Inspect from a diagonal above the grid.
      const target=mul(add(...this.bounds),.5);
      const view={...camera,eye:add(target,[.85,.8,1.35]),target,up:[0,1,0],ortho:true};
      this.desk.setCamera(player.observer.fitCamera(view,target,boxCorners(this.bounds)));
      this.show(true);
      $('#fieldSlice').scrollIntoView({block:'nearest'});
    }
    this.labels();
  }
  labels(){
    const [left,right]=$$('#lightWipe span',this.desk.frame);
    left.textContent=this.isolating?this.baked&&this.live.baked?'烘焙间接光':'原环境漫反射':this.desk.beforeName;
    right.textContent=this.isolating?'间接光试调':'试调';
    $('#fieldOnly').checked=this.isolating;
    $('#fieldBaked').hidden=!this.isolating||!this.live.baked;
    $('#fieldBaked input').checked=!!this.baked;
    const view=$('#fieldFrame');
    view.setAttribute('aria-pressed',String(!!this.saved));
    view.textContent=this.saved?'还原取景':'查看范围';
  }
  refresh(active){
    if(!this.active)return;
    if(this.live.refresh(active)===false)return;
    const path=this.env.irradiance,volume=this.env.diffuseGI;
    const signature=JSON.stringify([path,volume?.grid,volume?.spacing,volume?.at,volume?.scroll]);
    const changed=signature!==this.signature;
    if(changed){
      this.signature=signature;
      this.path=path;this.info=volume?liveInfo(volume):this.live.file;
      this.samples=null;this.issue='';this.loading=null;this.adjustments=null;
      if(this.info){
        this.setOrigin(this.info.origin);
        [this.x,this.y,this.z]=this.info.grid.map(n=>Math.floor((n-1)/2));
      }else{
        if(this.saved)this.frame();
        this.only=false;
      }
    }
    this.labels();
    const info=this.info;
    if(changed||this.rebuild){
      this.rebuild=false;
      $('#fieldInfo').hidden=!info;
      $('#fieldAudit').hidden=!volume||!this.live.dxr;
      $('#fieldAudit input').checked=!!this.audit;
      $('#fieldAuditNote').textContent='';
      for(const [key] of fieldRows.slice(1))$(`[data-key="${key}"]`,this.desk.panel).hidden=!info;
      $('#fieldHelp').textContent=volume?'DXR 优先实时光场，其他播放器沿用烘焙结果或环境光。试调仅显示首帧，响应时间请在试玩中核对。':
        info?'混合为 0 时使用原环境光。静态几何或灯光改变后需重新烘焙。':
        path?'找不到已挂载的光场，请检查资源更新。':
        '勾选实时光场，或用 bake 烘焙后选择工程中的 .irradiance 文件。';
      if(info){
        const {grid}=info;
        this.extent();
        const slider=$('#fieldLayer');
        slider.max=grid[1]-1;slider.disabled=grid[1]===1;slider.value=this.y;
        this.show(!!this.visible);
      }else this.desk.guides.canvas.hidden=true;
    }
    if(info){
      const fallback=volume&&!this.live.dxr&&this.live.file;
      const distance=Math.min(...(fallback||info).spacing)*this.env.irradianceBias;
      $('#fieldBias').textContent=`${fallback?'烘焙场 · ':''}沿法线偏移最短格距的 ${num(100*this.env.irradianceBias)}% · ${num(distance)} m`;
    }
  }
  setOrigin(origin){
    const {spacing,grid}=this.info;
    this.info={...this.info,origin};
    this.bounds=[origin,origin.map((v,i)=>v+spacing[i]*(grid[i]-1))];
  }
  extent(){
    const {grid,origin,spacing,points}=this.info;
    const {relocated=0,inactive=0}=this.info;
    const state=relocated||inactive?`\n偏移 ${relocated} 点　·　失效 ${inactive} 点`:'';
    $('#fieldExtent').textContent=`世界空间　${grid.join(' × ')}　·　${points} 点\n起始格点　${vector(origin)} m\n末尾格点　${vector(this.bounds[1])} m\n间距　${vector(spacing)} m${state}`;
    $('#fieldChecks').hidden=!state;
    for(const button of $$('[data-probe]',this.desk.panel)){
      const kind=button.dataset.probe,n=this.info[kind];
      button.hidden=!n;
      button.textContent=(kind==='relocated'?'偏移':'失效')+` · ${n||0} 点　下一个`;
    }
    $('#fieldLegend').textContent='向右为 +X，向下为 +Z。点击或用方向键选点，也可 Ctrl + 单击三维标记。'+
      (this.info.live?'青点标记网格。开启检查后显示实际偏移。':'颜色示意平均入射光，橙框提示邻近表面。')+
      (state?'青环表示偏移，红叉表示失效。分层图保留原格号，三维视图显示实际位置。':'');
  }
  nextProbe(kind){
    if(!this.samples)return;
    const {grid:[nx,ny],points}=this.info,start=(this.z*ny+this.y)*nx+this.x;
    for(let i=1;i<=points;i++){
      const index=(start+i)%points;
      if(this.samples[index][kind])return this.readProbe(index);
    }
  }
  readProbe(index){
    if(index!==undefined){
      const [nx,ny]=this.info.grid;
      this.x=index%nx;
      this.y=Math.floor(index/nx)%ny;
      this.z=Math.floor(index/(nx*ny));
      $('#fieldLayer').value=this.y;
    }
    this.draw();
    $('#fieldSample').scrollIntoView({block:'nearest'});
  }
  *markers(){
    // Very dense layers retain every sample in the plan view. Picking and
    // drawing use exactly the same subset of markers in the camera view.
    const [nx,ny,nz]=this.info.grid,stride=Math.ceil(Math.sqrt(nx*nz/1024));
    const selected=(this.z*ny+this.y)*nx+this.x;
    for(let z=0;z<nz;z+=stride)for(let x=0;x<nx;x+=stride){
      const index=(z*ny+this.y)*nx+x;
      if(index!==selected)yield this.samples[index];
    }
    yield this.samples[selected];
  }
  pickProbe(e){
    if(!this.active||!this.visible||!this.samples||!e.ctrlKey||e.altKey||e.shiftKey||!e.isPrimary||
        e.button!==0||e.target.closest('input'))return;
    const {guides:g,frame}=this.desk;
    if(g.canvas.hidden||this.desk.pending||this.desk.rendering||this.desk.playClock||this.desk.stale())return;
    const rect=g.canvas.getBoundingClientRect(),u=(e.clientX-rect.left)/rect.width;
    if(frame.matches('.compare.paired')&&u<+$('#lightWipe input').value/100)return;
    const x=u*g.canvas.width,y=(e.clientY-rect.top)/rect.height*g.canvas.height;
    let best=9*g.u,depth=Infinity,index;
    for(const p of this.markers()){
      const at=g.lens.project(p.position);
      if(!at)continue;
      const d=Math.hypot(at[0]-x,at[1]-y),z=g.lens.depth(p.position);
      if(d<best||d===best&&z<depth){best=d;depth=z;index=p.index;}
    }
    if(index===undefined)return;
    e.preventDefault();e.stopImmediatePropagation();
    this.readProbe(index);
  }
  show(visible){
    this.visible=visible;
    $('#fieldShow').checked=visible;$('#fieldSlice').hidden=!visible;
    if(visible&&this.info&&!this.samples&&!this.loading){
      if(this.info.live)this.samples=livePoints(this.info,this.adjustments);
      else this.load();
    }
    this.draw();
  }
  async load(){
    const token=this.loading={},file=this.path;
    this.issue='';
    const result=await this.desk.app.op('lighting',{only:'irradiance',file,limit:8192},undefined,e=>{
      if(this.loading===token)this.issue=e.message;
    });
    if(this.loading!==token||!this.desk.desk.isConnected)return;
    this.loading=null;
    if(result?.revision===this.desk.s.revision&&result.items?.length===this.info.points){
      this.samples=probeSamples(result.items,this.info.spacing);
    }else this.issue||='资源已更新，请重新打开试调。';
    if(this.active&&this.visible)this.draw();
  }
  render(stats){
    if(!this.active||this.desk.again&&!this.desk.playClock)return;
    const note=$('#fieldStatus'),data=stats?.irradiance;
    note.textContent=this.live.status(data);
    note.classList.toggle('fallback',!data?.supported||!!(this.env.diffuseGI&&!this.live.dxr));
    this.camera=this.desk.camera;
    if(this.info?.live){
      // The player decides when the window crosses a cell boundary. The
      // authored base stays intact and the selected grid index follows it.
      this.live.tracking(data);
      const origin=data?.live&&(this.live.moving||this.auditing)&&data.origin||this.env.diffuseGI.at;
      const rows=this.auditing&&data?.live&&Array.isArray(data.adjustments)?data.adjustments:null;
      $('#fieldAuditNote').textContent= !this.audit||!this.live.dxr?'':this.desk.playClock?
        '播放时暂停读取布局。':!rows?'当前画面未提供实时布局。':!rows.length?'本次未检测到偏移或失效点。':'';
      if(rows!==this.adjustments||origin.some((v,i)=>v!==this.info.origin[i])){
        this.adjustments=rows;
        this.info.relocated=rows?data.relocated:0;
        this.info.inactive=rows?data.inactive:0;
        this.setOrigin(origin);
        this.extent();
        this.samples=null;
        this.show(!!this.visible);
        return;
      }
    }
    this.overlay();
  }
  draw(){
    this.overlay();
    if(!this.visible||!this.info)return;
    const [nx,ny,nz]=this.info.grid,slider=$('#fieldLayer');
    slider.nextElementSibling.textContent=`${this.y+1}/${ny}`;
    const map=$('#fieldMap'),note=$('#fieldSample');
    for(const button of $$('[data-probe]',this.desk.panel))button.disabled=!this.samples;
    map.hidden=!this.samples;
    if(!this.samples){note.textContent=this.issue||'正在读取采样点…';return;}
    const ctx=map.getContext('2d'),w=map.width/nx,h=map.height/nz;
    ctx.clearRect(0,0,map.width,map.height);
    for(let z=0;z<nz;z++)for(let x=0;x<nx;x++){
      mapProbe(ctx,this.samples[(z*ny+this.y)*nx+x],x,z,w,h,this.info.live);
    }
    const p=this.samples[(this.z*ny+this.y)*nx+this.x];
    for(const [stroke,size] of [['#0b1624',5],['#fff',2]]){
      ctx.strokeStyle=stroke;ctx.lineWidth=size;
      ctx.strokeRect(this.x*w,this.z*h,w,h);
    }
    note.textContent=probeLabel(p,this.info.live);
    note.title=this.info.live||p.inactive?'':'可视距离来自方向图，最大为 1.25 倍格对角。最近值小于最短格距的 5% 时提示邻近表面。';
  }
  overlay(){
    const g=this.desk.guides;
    g.canvas.hidden=!this.visible||!this.info||!this.camera;
    if(g.canvas.hidden)return;
    g.ctx.clearRect(0,0,g.canvas.width,g.canvas.height);
    g.viewpoint(this.camera,g.canvas.width/(g.canvas.clientWidth||g.canvas.width));
    g.box(boxCorners(this.bounds),'#8cdeffae',1);
    const {grid:[nx,ny],spacing,origin}=this.info,y=origin[1]+this.y*spacing[1];
    const plane=boxCorners(this.bounds.map(([x,,z])=>[x,y,z]));
    for(const [a,b] of [[0,1],[1,5],[5,4],[4,0]])g.line(plane[a],plane[b],'#64f4c2dc',1.5);
    if(!this.samples)return;
    const selected=(this.z*ny+this.y)*nx+this.x;
    for(const p of this.markers())projectProbe(g,p,p.index===selected);
  }
}
