import {$,$$,api,esc,errorLabel,icon} from './ui.js';
import {dist,dot,round,sub,unit,lens} from './geometry.js';
import {readPixel} from './pixel.js';
import {drawZone} from './caustic-volume.js';

const levels=[64,128,256,512,1024];
const field=(key,title,min,max,step)=>`<div class="caust-value"><span>${title}</span>
  <input data-caust="${key}" type="range" min="${min}" max="${max}" step="${step}" aria-label="${title}滑块">
  <input data-caust="${key}" type="number" step="any" required aria-label="${title}"></div>`;

export function validateZone(zone){
  if(zone===false||zone==null)return;
  if(typeof zone!=='object'||Object.keys(zone).some(k=>!['at','radius','resolution','blend'].includes(k)))
    throw Error('焦散区域需要 at、radius 和可选的 resolution、blend。');
  if(!Array.isArray(zone.at)||zone.at.length!==3||!zone.at.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e5))
    throw Error('球心每轴应在正负 100000 米内。');
  if(!Number.isFinite(zone.radius)||zone.radius<.01||zone.radius>1000)throw Error('焦散半径应为 0.01 至 1000 米。');
  if('resolution' in zone&&!levels.includes(zone.resolution))throw Error('请指定有效的焦散分辨率。');
  if('blend' in zone&&(!Number.isFinite(zone.blend)||zone.blend<0||zone.blend>1))throw Error('聚焦比例应在 0 到 1 之间。');
}

function inside(zone,point){
  if(!point||!zone)return '';
  const ratio=dist(zone.at,point)/zone.radius;
  return ratio>1?'在区域外':ratio>.82?'在边缘淡出带':'';
}

export class Caustics{
  constructor(trial,pin){
    this.t=trial;
    this.chosen=!!pin;
    this.reset();
    this.available=trial.s.host?.features?.includes('pixel');
    trial.frame.addEventListener('pointerdown',e=>{
      if(!this.active||!this.pick||!e.isPrimary||e.button!==0||e.target.closest('#lightWipe input'))return;
      e.preventDefault();e.stopImmediatePropagation();
      this.sample(e);
    },true);
    $('#lightSplit').addEventListener('click',()=>{
      if(this.active&&this.zone)this.show=trial.frame.classList.contains('compare');
    });
  }
  reset(){
    this.saved=null;
    this.show=true;
    this.pick='';
    this.pending=null;
    this.glass=this.t.causticPin?.samples[0]||null;
    this.receiver=null;
    this.axis=null;
    this.problem='';
  }
  get active(){return this.t.tab==='sun'&&this.chosen;}
  get zone(){return this.t.values.environment.caustics;}
  get isolating(){return this.active&&!!this.zone&&this.t.frame.classList.contains('compare');}
  reference({request}){
    if(this.isolating)return {...request,environment:{...request.environment,caustics:false}};
  }
  tabs(){
    return `<div class="field-tabs" aria-label="日光" role="group">
      <button data-sun="sky" aria-pressed="${!this.chosen}">日月与阴影</button>
      <button data-sun="caustics" aria-pressed="${this.chosen}">玻璃焦散</button></div>`;
  }
  context(){
    this.pick='';this.pending=null;
    this.resetProbe(this.ready);
    this.t.frame.classList.remove('caust-pick');
  }
  mount(){
    if(!this.active)return;
    const t=this.t;
    const mesh=t.s.document.values.entities[t.id]?.mesh;
    const object=mesh&&!mesh.instances;
    const section=$('.field-tabs',t.panel);
    section.insertAdjacentHTML('afterend',`<section id="caustics">
      <div class="field-controls">
        <label><input id="caustEnabled" type="checkbox">开启焦散</label>
        <button id="caustCompare">直透 / 聚焦</button>
        <label class="push"><input id="caustShow" type="checkbox">范围</label>
      </div>
      <p class="hint">用一个球同时罩住玻璃和落点。绿色实线内全效，至虚线处淡出。</p>
      <div class="caust-tools">
        ${this.available?'<button data-zone="glass">① 点玻璃</button><button data-zone="receiver">② 点受光面</button>':''}
        ${object?`<button id="caustFit" title="按草稿中 ${esc(t.id)} 的整个模型范围定位">包住选中</button>`:''}
      </div>
      <div id="caustHint" role="status"></div>
      <button id="caustAim" hidden title="用玻璃中心和受光点估计入光方向。折射后的实际光斑随形状变化。">估计整幕日光方向</button>
      <div id="caustParams">
        <div class="caust-at"><span>球心 m</span>${['X','Y','Z'].map((axis,i)=>`<label>${axis}
          <input type="number" data-caust-axis="${i}" step="any" required aria-label="焦散球心 ${axis}"></label>`).join('')}</div>
        ${field('radius','半径 m',.01,12,.01)}
        ${field('blend','聚焦比例',0,1,.01)}
        <label class="caust-value"><span>分辨率</span><select id="caustLevel" aria-label="焦散分辨率">
          ${levels.map(n=>`<option value="${n}">${n} × ${n}</option>`).join('')}</select>
          <button type="button" id="caustReset" title="恢复场景中的焦散设置">${icon('reset',13)}还原</button></label>
        <p id="caustSpacing" class="hint"></p>
      </div>
      <div id="caustStats" role="status"></div>
      <div id="caustProbe" hidden>
        <div class="caust-tools">
          <button id="caustRead" title="用同一材质和日光，单独测量聚焦前后的受光点">复测受光点</button>
          <select id="caustAngle" aria-label="试光偏角">
            ${[2,6,12,20].map(a=>`<option value="${a}" ${a===6?'selected':''}>偏 ${a}°</option>`).join('')}
          </select>
          <button id="caustSearch" title="试原方向与周围 6 个方向。暂停绘制 8～10 次，比较受光点与邻点，扣除直透的直接光。">试 7 个方向</button>
        </div>
        <output></output>
        <button id="caustUse" hidden>预览建议日光方向</button>
      </div>
      <div id="caustDelta" hidden><canvas></canvas><p class="hint"></p></div>
      </section>`);
    this.root=$('#caustics',t.panel);
    $('#caustEnabled').onchange=e=>{
      if(!e.target.checked){
        this.saved=this.zone;
        this.set(false);
      }else{
        const center=this.glass?.position||t.camera.target;
        this.set(this.saved||{at:round(center),radius:2,resolution:256,blend:1});
      }
    };
    $('#caustShow').onchange=e=>{this.show=e.target.checked;this.overlay();};
    $('#caustCompare').onclick=()=>$('#lightSplit').click();
    $('#caustRead').onclick=()=>this.measure();
    $('#caustAngle').onchange=()=>this.resetProbe(this.ready);
    $('#caustSearch').onclick=()=>this.measure(true);
    $('#caustUse').onclick=()=>{
      if(this.proposed&&!t.stale()&&!t.rendering&&!t.pending&&!this.pending)t.aimSun(this.proposed);
    };
    $('#caustAim').onclick=()=>t.aimSun(this.axis);
    $('#caustReset').onclick=()=>{this.reset();this.set(structuredClone(t.original.environment.caustics));};
    this.root.oninput=e=>{
      const el=e.target,k=el.dataset.caust,i=el.dataset.caustAxis;
      if(!k&&i==null&&el.id!=='caustLevel')return;
      if(el.type==='number'&&!Number.isFinite(el.valueAsNumber)){t.schedule();return;}
      const copy=structuredClone(this.zone);
      if(el.id==='caustLevel')copy.resolution=+el.value;
      else if(i!=null)copy.at[+i]=el.valueAsNumber;
      else copy[k]=el.valueAsNumber;
      this.set(copy,el);
    };
    for(const item of $$('[data-zone]',this.root)){
      item.onclick=()=>this.arm(this.pick===item.dataset.zone?'':item.dataset.zone);
    }
    if(object)$('#caustFit').onclick=()=>{
      this.glass=null;this.receiver=null;this.axis=null;
      this.fit({id:t.id});
    };
  }
  set(zone,active=null){
    this.context();this.problem='';
    this.t.change('caustics',zone,active);
  }
  arm(tool){
    this.context();
    this.pick=tool;
    if(tool)this.t.stopClock();
    this.t.frame.classList.toggle('caust-pick',!!tool);
    this.problem='';
    this.refresh();this.overlay();
  }
  async sample(e){
    const t=this.t,b=t.frame.getBoundingClientRect(),tool=this.pick;
    const x=Math.floor((e.clientX-b.left)*t.after.width/b.width),y=Math.floor((e.clientY-b.top)*t.after.height/b.height);
    if(this.pending||t.stale()||t.rendering||t.pending||x<0||y<0||x>=t.after.width||y>=t.after.height)return;
    const token=this.pending={},camera=t.camera;
    this.refresh();
    try{
      const r=await readPixel(t.app,{view:'scene',camera3d:camera,point:[x,y],hidden:t.hidden,timeOffset:t.timeOffset});
      if(this.pending!==token||!this.active||t.stale()||!this.root.isConnected||camera!==t.camera)return;
      const sample=r.samples[0],a=sample.surface;
      if(!sample.hit)throw Error('请点选不透明或镂空网格。');
      if(tool==='glass'){
        if(!(a.finish?.refraction>0))throw Error('该处没有折射材质。请先在试调材质中设置透过率。');
        if(t.live.entities[a.entity]?.mesh?.castShadow===false)throw Error('此网格未开启投影。请先开启投影。');
        this.glass=sample;
        this.receiver=null;
        this.axis=null;
        this.arm('receiver');
        return;
      }
      if(!a.receiveShadow||a.unlit)throw Error('此表面不接收阴影或未参与着色，请换一个受光点。');
      this.axis=null;
      this.receiver=sample;
      const first=this.glass,entity=first?.surface.entity;
      const mesh=t.s.document.values.entities[entity]?.mesh;
      const object=mesh&&!mesh.instances&&mesh.model===first?.surface.model&&first?.source.editable;
      await this.fit({glass:first.position,receiver:sample.position,...object&&{id:entity}});
    }catch(error){
      if(this.pending===token)this.problem=errorLabel(error);
    }finally{
      if(this.pending===token){this.pending=null;this.refresh();this.overlay();}
    }
  }
  async fit(points){
    const t=this.t,token=this.pending={};
    const zone=this.zone||this.saved||{};
    const args={only:'caustics',...points,resolution:zone.resolution??256,blend:zone.blend??1};
    const fit=()=>api('ui',{v:1,op:'lighting',session:t.app.session,copy:t.s.copy,base:t.s.revision,args});
    this.refresh();
    try{
      let result;
      try{result=await fit();}
      catch(error){
        if(!args.glass||!args.id||this.pending!==token||
           !['moved_glass','unknown_model','attachment_frame'].includes(error.info?.code))throw error;
        delete args.id;
        result=await fit();
      }
      if(this.pending===token&&this.active&&this.root.isConnected&&!t.stale()){
        this.axis=result.sunDirection;
        this.set(result.caustics);
        this.overlay();
      }
    }catch(error){
      if(this.pending===token){this.pending=null;this.problem=errorLabel(error);this.refresh();}
    }
  }
  async measure(search=false){
    const t=this.t,camera=t.camera,receiver=this.receiver;
    if(t.stale()||t.playClock||t.pending||t.rendering||this.pending||!this.zone||!receiver)return;
    this.context();
    const {width,height}=t.after;
    const p=lens(camera,width,height).project(receiver.position);
    const panel=$('#caustProbe output');
    if(!p||p[0]<0||p[1]<0||p[0]>=width||p[1]>=height){
      panel.textContent='受光点已离开当前视口。';return;
    }
    const key=this.probeKey={};
    try{
      const {request}=t.proposal();
      const {caustics,...sun}=request.environment||{};
      if(request.previews||request.ocean||Object.keys(sun).some(k=>
         !['direction','intensity','shadows','sun','sunSize','shadowSoftness'].includes(k))){
        panel.textContent='请先应用其它环境或灯具调整，再复测。';return;
      }
      this.buttons(false);
      const degrees=+$('#caustAngle').value;
      panel.textContent=search?'正在试光，最多绘制 10 次…':'正在复测…';
      const result=await readPixel(t.app,{view:'scene',camera3d:camera,point:p.map(Math.floor),hidden:t.hidden,
        timeOffset:t.timeOffset,caustics:this.zone,compare:true,sun,...search&&{searchSun:{degrees}}});
      if(key!==this.probeKey||t.stale()||!panel.isConnected)return;
      const a=result.before.samples[0],b=result.samples[0];
      if([a,b].some(x=>!x.hit||x.surface.entity!==receiver.surface.entity||x.surface.nodeIndex!==receiver.surface.nodeIndex||
          x.instance!==receiver.instance||x.surface.material!==receiver.surface.material||
          dist(x.position,receiver.position)>Math.max(.001,lens(camera,width,height).pixel(receiver.position)*3))){
        panel.textContent='该处命中已变化，请重新点受光面。';return;
      }
      const values=v=>v.direct.map(x=>+x.toPrecision(4)).join('  ');
      if(search){
        const {initial,best,draws,improved,points}=result.searchSun;
        const n=v=>+v.toPrecision(4);
        const gain=improved?`${n(initial.gain)} → ${n(best.gain)}`:`${n(initial.gain)}　保留原方向`;
        panel.textContent=`聚焦增量　${gain}\n${points.length} 点加权 · 聚焦减直透 · ${draws} 次绘制`;
        if(improved){
          this.proposed=best.direction;
          $('#caustUse').hidden=false;
          $('#caustUse').title=`预览整幕日光方向 ${best.direction.map(n).join('  ')}。点击应用后才写入草稿。`;
        }
        return;
      }
      panel.textContent=`直接光 · 线性 RGB\n直透　${values(a)}\n聚焦　${values(b)}`;
    }catch(error){
      if(key===this.probeKey)panel.textContent=errorLabel(error);
    }finally{
      if(key===this.probeKey&&panel.isConnected)this.buttons(this.ready);
    }
  }
  buttons(active){
    for(const el of $$('#caustProbe button,#caustAngle',this.root))el.disabled=!active;
  }
  resetProbe(ready=false){
    this.probeKey=null;
    this.proposed=null;
    this.ready=ready;
    if(!this.active||!this.root?.isConnected)return;
    $('#caustProbe output').textContent='';
    $('#caustUse').hidden=true;
    this.buttons(ready);
  }
  refresh(active){
    if(!this.active||!this.root?.isConnected)return;
    const t=this.t,zone=this.zone,env=t.values.environment;
    $('#caustEnabled').checked=!!zone;
    $('#caustShow').checked=this.show;
    $('#caustCompare').disabled=!zone;
    $('#caustProbe').hidden=!zone||!this.receiver;
    $('#caustCompare').classList.toggle('on',this.isolating);
    const [left,right]=$$('#lightWipe span',t.frame);
    left.textContent=this.isolating?'直透':t.beforeName;
    right.textContent=this.isolating?'聚焦':'试调';
    for(const button of $$('[data-zone]',this.root)){
      button.disabled=!!this.pending||(!this.glass&&button.dataset.zone==='receiver');
      button.setAttribute('aria-pressed',String(this.pick===button.dataset.zone));
    }
    const fit=$('#caustFit');
    if(fit)fit.disabled=!!this.pending;
    $('#caustAim').hidden=!this.axis||!zone;
    $('#caustAim').disabled=!!this.axis&&dist(unit(env.direction),this.axis)<.000001;
    $('#caustParams').hidden=!zone;
    if(zone){
      $('#caustLevel').value=zone.resolution??256;
      for(const el of $$('[data-caust],[data-caust-axis]',this.root)){
        const k=el.dataset.caust;
        if(el!==active&&(el!==document.activeElement||el.type==='range'))el.value=k?zone[k]??1:zone.at[+el.dataset.caustAxis];
      }
      const spacing=4*zone.radius/(zone.resolution??256);
      $('#caustSpacing').textContent=`全效半径 ${+(zone.radius*.82).toFixed(3)} m　·　最细间距 ${+spacing.toPrecision(3)} m`;
    }
    for(const el of $$('#caustParams input',this.root))el.disabled=!zone;
    const hint=$('#caustHint');
    const glass=this.glass?.position,receiver=this.receiver?.position;
    const casts=t.live.entities[this.glass?.surface.entity]?.mesh?.castShadow;
    const warning=glass&&casts===false?'玻璃没有开启投影。':inside(zone,glass)?'玻璃点'+inside(zone,glass):inside(zone,receiver)?'受光点'+inside(zone,receiver):
      glass&&receiver&&dot(sub(glass,receiver),unit(env.direction))<=0?'受光点位于玻璃的迎光侧，请核对日光方向。':'';
    hint.textContent=this.problem||(this.pending?'正在取样…':this.pick==='glass'?'请在预览中点折射表面。':
       this.pick==='receiver'?'请点玻璃投影处的受光表面。':warning||
       (glass?`玻璃 · ${this.glass.surface.entity||'模型'}　${receiver?'受光 · '+(this.receiver.surface.entity||'表面'):'接着点受光面'}`:
         '玻璃需有透过率并投影，落点需接收阴影。'));
    hint.classList.toggle('warning',!!(this.problem||!this.pick&&warning));
    $('#caustDelta').hidden=true;
  }
  overlay(){
    if(!this.active)return;
    const g=this.t.guides;
    if(!this.show||!this.zone&&!this.glass){g.canvas.hidden=true;return;}
    drawZone(g,this.t.camera,this.t.values.environment.direction,this.zone,this.glass?.position,this.receiver?.position);
  }
  render(stats){
    if(!this.active)return;
    this.refresh(document.activeElement);
    this.overlay();
    const t=this.t,info=stats?.caustics,env=t.values.environment;
    const note=$('#caustStats');
    note.textContent=!info?'当前播放器未提供日光焦散，需要 D3D12 与 DXR。':
       !this.zone?'尚未启用。可在预览中依次点选玻璃和受光面。':
       !env.shadows?'请开启太阳阴影。':!env.intensity?'请增加日光强度。':
       this.zone.blend===0?'聚焦比例为 0，仅有直透光。':
       !info.enabled?'本帧未产生聚焦。请检查日光与能投影的折射材质。':
       `日光 · ${info.rays.toLocaleString('zh-CN')} 条光线　·　${+(info.targetBytes/1048576).toFixed(2)} MiB`;
    note.classList.toggle('warning',!!this.zone&&!info?.enabled);
    this.ready=!!info?.enabled&&!this.t.playClock;
    this.buttons(this.ready);
    if(this.isolating&&info?.enabled&&!t.playClock)this.delta();
  }
  delta(){
    const panel=$('#caustDelta');
    panel.hidden=false;
    const {before,after}=this.t,canvas=$('canvas',panel);
    const w=canvas.width=264,h=canvas.height=Math.max(2,Math.min(148,Math.round(w*after.height/after.width)));
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    function read(source){ctx.drawImage(source,0,0,w,h);return ctx.getImageData(0,0,w,h);}
    const a=read(before).data,b=read(after);let bright=0,dark=0;
    for(let i=0;i<a.length;i+=4){
      const d=(b.data[i]-a[i])*.2126+(b.data[i+1]-a[i+1])*.7152+(b.data[i+2]-a[i+2])*.0722;
      if(d>2)bright++;else if(d< -2)dark++;
      const k=Math.min(1,Math.abs(d)/46);
      b.data[i]=19+k*(d>0?236:54);b.data[i+1]=24+k*(d>0?174:164);b.data[i+2]=31+k*(d>0?64:224);
    }
    ctx.putImageData(b,0,0);
    $('p',panel).textContent=bright+dark?'金色变亮　·　蓝色变暗　·　缩略图差异增强':'此镜头没有明显差异，请查看受光面。';
  }
}
