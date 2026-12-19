// One paused player and two transient renders. Only Apply reaches Document.
import {$,$$,btn,esc,icon,clamp,num,ptr,errorLabel} from './ui.js';
import {sub,mul,unit,dist,deg,rad,round,navigateCamera,cameraBasis,lens} from './geometry.js';

const presets=[
  {name:'朝霞',azimuth:-59,elevation:12,sun:'#f9dbab',horizon:'#fde2bf',sky:'#6f92bc',ambient:'#a0b0d7',
    intensity:2.35,sunSize:1.25,clouds:.33,shafts:.28,haze:.17},
  {name:'晴昼',azimuth:-35,elevation:53,sun:'#fff1d6',horizon:'#fff3de',sky:'#73abe1',ambient:'#b6cae5',
    intensity:2.7,sunSize:1,clouds:.12,shafts:.08,haze:.06},
  {name:'暮金',azimuth:104,elevation:8,sun:'#ffbc76',horizon:'#ffb384',sky:'#78649d',ambient:'#8e82bc',
    intensity:3.1,sunSize:1.6,clouds:.4,shafts:.45,haze:.24},
  {name:'月夜',azimuth:-155,elevation:12,sun:'#90bcff',horizon:'#354362',sky:'#111a3b',ambient:'#536896',
    intensity:.65,sunSize:2.2,clouds:.14,shafts:.05,haze:.13,stars:1.3,moon:1,nebula:.7,aurora:.55}
];
// The slider covers a useful working range. Its numeric partner also
// accepts more extreme values, checked by the regular scene decoder.
const tabs=[
  ['sun','日光','environment',[
    '日月', ['azimuth','方位 °',-180,180,1],['elevation','高度 °',-90,90,1],
    ['intensity','强度',0,8],['sunSize','日月大小',.1,6],['sun','光源色'],['ambient','环境色'],
    '天空与地面',['sky','天顶色'],['horizon','地平线'],['ground','地面色'],
    '阴影',['shadows','开启阴影'],['shadowSize','覆盖范围',1,120,.1],['shadowCascades','阴影级数',1,3,1],
    ['shadowSoftness','阴影柔度',0,1]
  ]],
  ['air','大气','environment',[
    '云层',['clouds','云量',0,1],['cloudScale','云尺度',.05,5],['cloudSpeed','云速',-4,4],
    '空气透视',['fogStart','起雾距离',0,100,.1],['fogEnd','雾尽距离',1,300,.1],
    ['haze','薄雾',0,2],['shafts','光束',0,2],
    '夜空',['moon','月面',0,1],['stars','星光',0,3],['nebula','星云',0,2],['aurora','极光',0,2]
  ]],
  ['grade','成像','environment',[
    '色调',['exposure','曝光 EV',-4,4,.05],['saturation','饱和度',0,2],['vignette','暗角',0,1],
    '泛光',['bloom','强度',0,1],['bloomThreshold','亮度阈值',0,3],
    '环境遮蔽',['ambientOcclusion','强度',0,1],['occlusionRadius','半径',.05,3],['fxaa','边缘抗锯齿']
  ]],
  ['ocean','海面','ocean',[
    '水色',['shallow','浅水色'],['deep','深水色'],['foam','浪花色'],['clarity','透光深度',.1,20],
    ['reflection','反射',0,1],'波浪',['height','海拔',-10,10],['waveHeight','浪高',0,2],
    ['waveScale','尺度',.05,5],['speed','速度',-4,4],['foamWidth','浪花宽度',0,5]
  ]],
  ['light','灯光','light',[
    '选中灯光',['color','灯色'],['intensity','强度',0,60,.1],['range','半径',.1,30,.1],
    ['cone','半锥角 °',0,89,.5],['softness','边缘柔度',0,1]
  ]]
];
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const towards=(a,h)=>round([Math.cos(rad(h))*Math.sin(rad(a)),Math.sin(rad(h)),Math.cos(rad(h))*Math.cos(rad(a))]);
const angles=v=>({azimuth:num(deg(Math.atan2(v[0],v[2]))),elevation:num(deg(Math.asin(unit(v)[1])))});
const rgb=color=>typeof color==='string'?color.slice(0,7).toLowerCase():
  '#'+color.slice(0,3).map(x=>Math.round(clamp(x,0,1)*255).toString(16).padStart(2,'0')).join('');
function tint(original,color){
  if(rgb(original)===color.toLowerCase())return original;
  if(typeof original==='string')return color+original.slice(7);
  return [...round([1,3,5].map(i=>parseInt(color.slice(i,i+2),16)/255)),original[3]];
}

export async function showLighting(app){
  const {player}=app,scene=player.observer;
  if(!player.api||!player.last||scene.drag||$('#modal').open)return;
  if(app.review.active){app.toast('请先结束回看，再试调镜头与光照。');return;}
  scene.cancelPlace();scene.exitFlight();
  await scene.finishView();
  await app.queue;
  if($('#modal').open||app.state.dimension!=='3d')return;
  if(app.state.content!==player.content||app.state.document.files['game.json'].scene!==player.last?.scene){
    app.toast('请回到当前草稿的开局场景后再试调。',true);return;
  }
  player.operate('pause');
  app.lighting=new Lighting(app);
  app.lighting.open();
}

class Lighting{
  constructor(app){
    this.app=app;
    this.player=app.player;
    this.s=app.state;
    this.live=this.player.last;
    const game=this.s.view.mode==='game';
    this.hidden=game?[]:this.player.observer.hidden();
    this.id=this.s.selection;
    const {environment,ocean,camera3d,entities}=this.s.document.values;
    this.sourceCamera=camera3d;
    this.initialSource=game?'game':'editor';
    this.camera=this.initialCamera=game?this.live.camera3d:this.s.editorCamera;
    this.original={environment,ocean,light:entities[this.id]?.light};
    this.values=structuredClone(this.original);
    this.sun=this.startSun=angles(environment.direction);
    this.tabs=tabs.filter(([, ,key])=>this.original[key]);
    this.tab=this.original.light?'light':'sun';
    this.dialog=$('#modal');
  }
  open(){
    const {width,height}=this.player.canvas;
    const tabButtons=this.tabs.map(([id,label])=>`<button data-light-tab="${id}">${label}</button>`).join('');
    this.app.modal('镜头与光照　·　第 '+this.player.ticks+' 帧',
      `<div class="lighting-desk">
        <section class="lighting-stage">
          <div class="lighting-toolbar">
            ${icon('camera')}<select id="lightSource" aria-label="取景来源">
              <option value="editor">观察镜头</option><option value="game">玩家镜头</option>
              <option value="source">开局镜头</option><option value="custom" disabled>自由取景</option></select>
            <label id="lightFov"></label>
            <button id="lightGrid" class="push" aria-pressed="false">${icon('grid',14)}三分线</button>
            <button id="lightSplit" aria-pressed="false">${icon('split',14)}对比</button>
          </div>
          <div class="lighting-mat">
            <div id="lightFrame">
              <canvas id="lightBefore" width="${width}" height="${height}"></canvas>
              <canvas id="lightAfter" width="${width}" height="${height}"></canvas>
              <div id="lightRule" hidden></div>
              <div id="lightWipe" hidden>
                <span>原光照</span><span>试调</span>
                <input type="range" min="0" max="100" value="50" aria-label="左右对比位置">
              </div>
            </div>
          </div>
          <div class="lighting-info"><span>拖动环绕 · Shift 平移 · 滚轮推拉<span id="lightAim"> · Alt 拖动日月</span></span>
            <span class="push mono">${width} × ${height}</span>
            <canvas id="lightHistogram" width="144" height="34" title="画面亮度分布 · 不含辅助线和标注"></canvas>
          </div>
        </section>
        <aside>
          <div class="lighting-tabs">${tabButtons}</div>
          <div class="lighting-fields scroll"></div>
          <button id="lightRevert">${icon('reset',14)}还原全部试调</button>
        </aside>
      </div>`,
      `<label class="lighting-write"><input type="checkbox" id="lightWrite">一并写入开局镜头</label>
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
    for(const button of $$('[data-light-tab]'))button.onclick=()=>this.fields(button.dataset.lightTab);
    this.panel.oninput=e=>this.input(e.target);
    this.panel.onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      if(button.dataset.preset)this.preset(+button.dataset.preset);
      else if(button.dataset.restore){
        const key=button.dataset.restore;
        this.change(key,key in this.startSun?this.startSun[key]:this.original[this.section][key]);
      }
    };
    $('#lightRevert').onclick=()=>{
      this.values=structuredClone(this.original);
      this.sun=this.startSun;
      this.setCamera(this.initialCamera,this.initialSource);
      this.write.checked=false;
      this.fields(this.tab);
    };
    this.write.onchange=()=>this.schedule();
    this.apply.onclick=()=>this.commit();
    this.bindFrame();
    this.setCamera(this.camera,this.initialSource);
    this.fields(this.tab);
  }
  fields(tab){
    this.tab=tab;
    const [,,section,rows]=this.tabs.find(([id])=>id===tab);
    this.section=section;
    const set=this.values[section];
    for(const button of $$('[data-light-tab]')){
      const on=button.dataset.lightTab===tab;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',on);
    }
    let html='';
    if(tab==='sun'){
      html='<div class="lighting-presets">'+presets.map(({name,sun,horizon,sky},i)=>
        `<button data-preset="${i}" title="试用${name}的日光和大气设置">
           <i style="background:linear-gradient(to bottom,${sky},${horizon} 80%,${sun})"></i>${name}
         </button>`).join('')+'</div>';
    }
    if(tab==='light'){
      html=`<div class="lighting-lamp clip">${icon('sun')} ${esc(this.id)}</div>`+
        (this.hidden.includes(this.id)||!this.live.entities[this.id]?.visible?
          '<p class="hint">当前视图中该灯已隐藏。</p>':'')+
        '<p class="hint">半锥角为 0 时是点光，其他角度沿局部 −Z 照射。</p>';
    }
    this.panel.innerHTML=html+rows.map(row=>{
      if(typeof row==='string')return '<h3>'+row+'</h3>';
      const [key,label,min,max,step=.01]=row;
      const target=`data-light="${key}" aria-label="${label}"`;
      let input;
      if(typeof set[key]==='boolean')input=`<input type="checkbox" ${target}>`;
      else if(min===undefined)input=`<input type="color" ${target}><code></code>`;
      else input=`<input type="range" min="${min}" max="${max}" step="${step}" data-slide="${key}" aria-label="${label}滑块">
                  <input type="number" step="any" required ${target}>`;
      return `<div class="lighting-row" data-key="${key}"><span>${label}</span>${input}
        <button data-restore="${key}" title="还原${label}" aria-label="还原${label}">${icon('reset',13)}</button></div>`;
    }).join('');
    this.panel.scrollTop=0;
    this.refresh();
  }
  refresh(active=null){
    for(const row of $$('.lighting-row',this.panel)){
      const key=row.dataset.key,input=$('[data-light]',row);
      const value=key in this.sun?this.sun[key]:this.values[this.section][key];
      const original=key in this.startSun?this.startSun[key]:this.original[this.section][key];
      const changed=!same(value,original);
      row.classList.toggle('touched',changed);
      $('button',row).disabled=!changed;
      if(input.type==='checkbox')input.checked=value;
      else if(input.type==='color')$('code',row).textContent=input.value=rgb(value);
      else{
        if(input!==active)input.value=value;
        const slider=$('[data-slide]',row);
        if(slider!==active)slider.value=value;
      }
    }
    this.schedule();
  }
  change(key,value,active){
    if(key in this.startSun){
      this.sun={...this.sun,[key]:value};
      this.values.environment.direction=same(this.sun,this.startSun)?this.original.environment.direction:
        towards(this.sun.azimuth,this.sun.elevation);
    }else this.values[this.section][key]=value;
    this.refresh(active);
  }
  input(input){
    const key=input.dataset.slide||input.dataset.light;
    if(!key)return;
    let value=input.valueAsNumber;
    if(input.type==='checkbox')value=input.checked;
    else if(input.type==='color')value=tint(this.original[this.section][key],input.value);
    else if(!Number.isFinite(value)){this.schedule();return;}
    this.change(key,value,input);
  }
  preset(index){
    const {name,azimuth,elevation,sun,horizon,sky,ambient,...settings}=presets[index];
    this.sun=settings.moon&&!this.camera.ortho?this.aim(.35,.18):{azimuth,elevation};
    this.sun.elevation=Math.max(6,this.sun.elevation);
    const env=this.values.environment;
    Object.assign(env,{direction:towards(this.sun.azimuth,this.sun.elevation),stars:0,moon:0,nebula:0,aurora:0},settings);
    for(const [key,v] of Object.entries({sun,horizon,sky,ambient}))env[key]=tint(this.original.environment[key],v);
    this.refresh();
  }
  aim(x,y){
    const {width,height}=this.after;
    const view=lens(this.camera,width,height);
    return angles(sub(view.unproject([x*width,y*height],1),this.camera.eye));
  }
  pointSun(e){
    const rect=this.frame.getBoundingClientRect();
    this.sun=this.aim((e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height);
    this.values.environment.direction=towards(this.sun.azimuth,this.sun.elevation);
    this.refresh();
  }
  bindFrame(){
    const split=$('#lightSplit'),grid=$('#lightGrid'),wipe=$('#lightWipe'),divider=$('input',wipe);
    divider.oninput=()=>this.frame.style.setProperty('--divide',divider.value+'%');
    split.onclick=()=>{
      wipe.hidden=!wipe.hidden;
      split.classList.toggle('on',!wipe.hidden);
      split.setAttribute('aria-pressed',!wipe.hidden);
      this.frame.classList.toggle('compare',!wipe.hidden);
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
    $('#lightAim').hidden=cam.ortho;
    const lens=$('#lightFov'),label=cam.ortho?'正交高度':'视角 °';
    $('span',lens).textContent=label;
    for(const input of $$('input',lens)){
      const slider=input.type==='range';
      input.setAttribute('aria-label',label+(slider?'滑块':''));
      if(slider)Object.assign(input,cam.ortho?{min:.1,max:100,step:.1}:{min:10,max:120,step:1});
      if(input!==active)input.value=cam.ortho?cam.height:cam.fov;
    }
    this.schedule();
  }
  proposal(){
    const changes=[],request={op:'observe',camera3d:this.camera,hidden:this.hidden};
    for(const [category,values] of Object.entries(this.values)){
      if(!values)continue;
      const diff=Object.fromEntries(Object.entries(values).filter(([k,v])=>!same(this.original[category][k],v)));
      if(!Object.keys(diff).length)continue;
      const light=category==='light';
      if(light)request.previews=[{id:this.id,light:diff}];else request[category]=diff;
      const prefix=light?'/entities/'+ptr(this.id)+'/light/':'/'+category+'/';
      for(const [key,value] of Object.entries(diff))changes.push({path:prefix+key,value});
    }
    if(this.write.checked){
      for(const [key,initial] of Object.entries(this.sourceCamera)){
        if(!Object.hasOwn(this.camera,key))continue;
        const v=this.camera[key],value=Array.isArray(v)&&!same(v,initial)?round(v):v;
        if(!same(value,initial))changes.push({path:'/camera3d/'+key,value});
      }
    }
    return {changes,request};
  }
  stale(){
    return this.app.state.copy!==this.s.copy||this.app.state.revision!==this.s.revision||
      this.live!==this.player.last||this.player.playing||this.app.review.active;
  }
  guard(){
    if(!this.saving&&this.stale())this.fail('工作区或游戏已刷新。请关闭后重新试调。');
  }
  fail(message){
    this.apply.disabled=true;
    this.notice.classList.add('error');
    this.notice.textContent=this.notice.title=message;
  }
  schedule(){
    this.apply.disabled=true;
    if(!this.pending)this.pending=requestAnimationFrame(()=>{
      this.pending=null;
      this.draw();
    });
  }
  render(request,canvas){
    const r=this.player.api.control(request);
    if(!r.ok)throw Error(r.errors?.join(' ')||'无法预览，请检查参数。');
    canvas.getContext('2d',{alpha:false}).drawImage(this.player.canvas,0,0);
  }
  draw(){
    if(!this.desk.isConnected||this.saving)return;
    if(this.stale()){this.guard();return;}
    try{
      const invalid=$('input[type="number"]:invalid',this.desk);
      if(invalid)throw Error('请输入有效数值（'+invalid.getAttribute('aria-label')+'）。');
      const {changes,request}=this.proposal(),env=this.values.environment;
      if(env.fogEnd<=env.fogStart)throw Error('雾尽距离需大于起雾距离。');
      if(this.camera.ortho?this.camera.height<=0:this.camera.fov<=0||this.camera.fov>=179)
        throw Error('视角需在 0° 到 179° 之间，正交高度应大于 0。');
      if(!Number.isInteger(env.shadowCascades))throw Error('阴影级数需为 1、2 或 3。');
      if(this.frame.classList.contains('compare')&&this.baseCamera!==this.camera){
        this.render({op:'observe',camera3d:this.camera,hidden:this.hidden},this.before);
        this.baseCamera=this.camera;
      }
      this.render(request,this.after);
      clearTimeout(this.meter);
      this.meter=setTimeout(()=>this.histogram(),110);
      this.notice.classList.remove('error');
      const hint=this.write.checked?'将更新开局镜头，运行时脚本仍可接管。':
        '仅预览取景。应用后从开局重新运行，可整体撤销。';
      this.notice.textContent=this.notice.title=hint;
      this.apply.disabled=!changes.length;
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
    const changes=this.draw();
    if(!changes?.length)return;
    this.saving=true;
    this.apply.disabled=true;
    const result=await this.app.op('edit',{changes,label:'镜头与光照'},this.s.revision,e=>this.fail(errorLabel(e)));
    this.saving=false;
    if(!result||!this.desk.isConnected)return;
    this.dialog.close();
    this.app.toast('已应用 '+changes.length+' 项到草稿。Ctrl + Z 整体撤销。');
  }
  close(){
    if(this.app.lighting===this)this.app.lighting=null;
    this.watch.disconnect();
    clearTimeout(this.meter);
    cancelAnimationFrame(this.pending);
    if(!this.app.closed&&this.app.state.copy===this.s.copy)this.player.observer.render();
  }
}
