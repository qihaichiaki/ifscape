// Baked diffuse lighting stays in the player. These guides describe the
// mounted world-space sample grid and never contribute to a rendered image.
import {$,$$,clamp,num} from './ui.js';
import {add,mul,boxCorners} from './geometry.js';

export const fieldRows=[
  ['irradiance','间接光场'],['irradianceBlend','混合',0,1],['irradianceIntensity','强度',0,8],
  ['irradianceBias','法线偏移',0,.5,.005]
];
export function validateField(env){
  for(const [key,label,,max] of fieldRows.slice(1)){
    const limit=key==='irradianceIntensity'?64:max;
    if(!Number.isFinite(env[key])||env[key]<0||env[key]>limit)throw Error(`${label}需在 0 到 ${limit} 之间。`);
  }
}

const vector=point=>point.map(num).join('　');
const status=field=>{
  if(!field)return '当前播放器未报告间接光状态';
  if(!field.supported)return '此播放器沿用环境光。保存后可在支持的播放器中使用。';
  if(!field.enabled)return '未启用烘焙间接光';
  return `间接光生效　·　显存 ${Math.ceil(field.gpuBytes/1024)} KiB`;
};
// A compressed, display-only swatch of the linear mean radiance, independent
// of the artist's exposure, indirect strength and display grade.
function swatch(rgb){
  return 'rgb('+rgb.map(x=>Math.round(255*(Math.max(x,0)/(1+Math.max(x,0)))**(1/2.2))).join(',')+')';
}

export class Irradiance {
  constructor(desk,open){
    this.desk=desk;this.open=open;
    this.split=$('#lightSplit');
  }
  get env(){return this.desk.values.environment;}
  get active(){return this.open&&this.desk.tab==='ibl';}
  get isolating(){return this.active&&this.only&&!!this.info;}
  reference({request}){
    if(this.isolating)return {...request,environment:{...request.environment,irradiance:'',irradianceBlend:0}};
  }
  tabs(){
    return `<div class="field-tabs" role="group" aria-label="环境照明">
      <button data-environment="panorama" aria-pressed="${!this.open}">全景与反射</button>
      <button data-environment="field" aria-pressed="${this.open}">烘焙间接光</button></div>`;
  }
  mount(){
    const {panel}=this.desk;
    for(const button of $$('[data-environment]',panel))button.onclick=()=>{
      this.open=button.dataset.environment==='field';
      this.desk.fields('ibl');
    };
    if(!this.active)return;
    if(!this.entered){
      this.entered=true;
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
        <div id="fieldStatus" role="status"></div>
        <div id="fieldExtent"></div>
        <label class="field-controls"><input id="fieldShow" type="checkbox">显示范围与分层采样</label>
        <div id="fieldSlice" hidden>
          <label class="field-controls">高度层<input id="fieldLayer" type="range" min="0" step="1"><code></code></label>
          <canvas id="fieldMap" width="560" height="168" tabindex="0" role="group"
            aria-label="俯视采样图。方向键移动采样点，横向为 X，纵向为 Z"></canvas>
          <div class="field-readout" id="fieldSample"></div>
          <p class="hint">俯视图向右为 +X，向下为 +Z。点击或用方向键选点。颜色示意平均入射光，橙框提示邻近表面。</p>
        </div>
      </div>
      <p id="fieldHelp" class="hint"></p>`);
    $('#fieldFrame').onclick=()=>this.frame();
    $('#fieldOnly').onchange=e=>{
      this.only=e.target.checked;
      if(this.only&&!this.desk.frame.classList.contains('compare'))this.split.click();
      this.labels();this.desk.schedule();
    };
    $('#fieldShow').onchange=e=>this.show(e.target.checked);
    $('#fieldLayer').oninput=e=>{this.y=e.target.valueAsNumber;this.draw();};
    const map=$('#fieldMap');
    map.onclick=e=>{
      const rect=map.getBoundingClientRect(),[nx,,nz]=this.info.grid;
      this.x=clamp(Math.floor((e.clientX-rect.left)/rect.width*nx),0,nx-1);
      this.z=clamp(Math.floor((e.clientY-rect.top)/rect.height*nz),0,nz-1);
      this.draw();
    };
    map.onkeydown=e=>{
      const step={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!step)return;
      e.preventDefault();e.stopPropagation();
      const [nx,,nz]=this.info.grid;
      this.x=clamp(this.x+step[0],0,nx-1);
      this.z=clamp(this.z+step[1],0,nz-1);
      this.draw();
    };
    this.rebuild=true;
  }
  frame(){
    if(!this.info)return;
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
    }
    this.labels();
  }
  labels(){
    const [left,right]=$$('#lightWipe span',this.desk.frame);
    left.textContent=this.isolating?'原环境漫反射':this.desk.beforeName;
    right.textContent=this.isolating?'间接光试调':'试调';
    $('#fieldOnly').checked=this.isolating;
    const view=$('#fieldFrame');
    view.setAttribute('aria-pressed',String(!!this.saved));
    view.textContent=this.saved?'还原取景':'查看范围';
  }
  refresh(){
    if(!this.active)return;
    const path=this.env.irradiance,changed=path!==this.path;
    if(changed){
      this.path=path;this.info=this.desk.files.get(path)?.irradiance;
      this.samples=null;this.issue='';this.loading=null;
      if(this.info){
        const {origin,spacing,grid}=this.info;
        this.bounds=[origin,origin.map((v,i)=>v+spacing[i]*(grid[i]-1))];
        [this.x,this.y,this.z]=grid.map(n=>Math.floor((n-1)/2));
      }else this.only=false;
    }
    this.labels();
    const info=this.info;
    if(changed||this.rebuild){
      this.rebuild=false;
      $('#fieldInfo').hidden=!info;
      for(const [key] of fieldRows.slice(1))$(`[data-key="${key}"]`,this.desk.panel).hidden=!info;
      $('#fieldHelp').textContent=info?'混合为 0 时使用原环境光。静态几何或灯光改变后需重新烘焙。':
        path?'找不到已挂载的光场，请检查资源更新。':
        '用 bake 烘焙场景的间接光。将 .irradiance 放入工程 assets 目录并刷新资源，即可在这里预览。';
      if(info){
        const {grid,origin,spacing,points}=info;
        $('#fieldExtent').textContent=`世界空间　${grid.join(' × ')}　·　${points} 点\n首点　${vector(origin)} m\n末点　${vector(this.bounds[1])} m\n间距　${vector(spacing)} m`;
        const slider=$('#fieldLayer');
        slider.max=grid[1]-1;slider.disabled=grid[1]===1;slider.value=this.y;
        this.show(!!this.visible);
      }else this.desk.guides.canvas.hidden=true;
    }
    if(info)$('#fieldBias').textContent=`沿法线偏移最短格距的 ${num(100*this.env.irradianceBias)}% · ${num(Math.min(...info.spacing)*this.env.irradianceBias)} m`;
  }
  show(visible){
    this.visible=visible;
    $('#fieldShow').checked=visible;$('#fieldSlice').hidden=!visible;
    if(visible&&!this.samples&&!this.loading)this.load();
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
      this.samples=result.items.map(p=>({...p,color:swatch(p.rgb),close:p.near<Math.min(...this.info.spacing)*.05}));
    }else this.issue||='资源已更新，请重新打开试调。';
    if(this.active&&this.visible)this.draw();
  }
  render(stats){
    if(!this.active)return;
    const note=$('#fieldStatus'),data=stats?.irradiance;
    note.textContent=status(data);note.classList.toggle('fallback',!data?.supported);
    this.camera=this.desk.camera;this.overlay();
  }
  draw(){
    this.overlay();
    if(!this.visible)return;
    const [nx,ny,nz]=this.info.grid,slider=$('#fieldLayer');
    slider.nextElementSibling.textContent=`${this.y+1}/${ny}`;
    const map=$('#fieldMap'),note=$('#fieldSample');
    map.hidden=!this.samples;
    if(!this.samples){note.textContent=this.issue||'正在读取采样点…';return;}
    const ctx=map.getContext('2d'),w=map.width/nx,h=map.height/nz;
    ctx.clearRect(0,0,map.width,map.height);
    for(let z=0;z<nz;z++)for(let x=0;x<nx;x++){
      const sample=this.samples[(z*ny+this.y)*nx+x];
      ctx.fillStyle=sample.color;
      ctx.fillRect(x*w,z*h,Math.ceil(w),Math.ceil(h));
      if(sample.close){
        ctx.strokeStyle='#ffae62';ctx.lineWidth=1.5;
        ctx.strokeRect(x*w+1,z*h+1,Math.max(1,w-2),Math.max(1,h-2));
      }
    }
    const p=this.samples[(this.z*ny+this.y)*nx+this.x];
    for(const [stroke,size] of [['#0b1624',5],['#fff',2]]){
      ctx.strokeStyle=stroke;ctx.lineWidth=size;
      ctx.strokeRect(this.x*w,this.z*h,w,h);
    }
    note.textContent=`#${p.index}　${vector(p.position)} m${p.close?'　临近表面':''}\n线性 RGB　${vector(p.rgb)}\n可视距离　最近 ${num(p.near)} · 平均 ${num(p.distance)} m`;
    note.title='可视距离来自方向图，最大为 1.25 倍格对角。最近值小于最短格距的 5% 时提示邻近表面。';
  }
  overlay(){
    const g=this.desk.guides;
    g.canvas.hidden=!this.visible||!this.info||!this.camera;
    if(g.canvas.hidden)return;
    g.ctx.clearRect(0,0,g.canvas.width,g.canvas.height);
    g.viewpoint(this.camera,g.canvas.width/(g.canvas.clientWidth||g.canvas.width));
    g.box(boxCorners(this.bounds),'#8cdeffae',1);
    const {grid:[nx,ny,nz],spacing,origin}=this.info,y=origin[1]+this.y*spacing[1];
    const plane=boxCorners(this.bounds.map(([x,,z])=>[x,y,z]));
    for(const [a,b] of [[0,1],[1,5],[5,4],[4,0]])g.line(plane[a],plane[b],'#64f4c2dc',1.5);
    if(!this.samples)return;
    // The plan view retains every sample even on very dense layers.
    const stride=Math.ceil(Math.sqrt(nx*nz/1024));
    for(let z=0;z<nz;z+=stride)for(let x=0;x<nx;x+=stride){
      const p=this.samples[(z*ny+this.y)*nx+x];
      g.dot(g.lens.project(p.position),3,p.color,p.close?'#ffae62':'#e8f4ffbe');
    }
    const p=this.samples[(this.z*ny+this.y)*nx+this.x],at=g.lens.project(p.position);
    if(at){g.dot(at,6,p.color,'#fff');g.text([at[0],at[1]-15*g.u],'#'+p.index,'#fff');}
  }
}
