// A world-space lattice. No radiance is estimated in the editor. The
// trial and Agent operation both resolve the actual player lighting pass.
import {$,$$,num} from './ui.js';
import {checkStaging,invalid} from './move-in-view.js';
import {checkSample} from './sequence-data.js';
import {same} from './annotations.js';
import {bounds} from './staging.js';
import {validateZone} from './caustics.js';
import {validateTemporal} from './resolution.js';
import {patchSky,sunFields} from './atmosphere.js';

const permitted=(value,fields)=>value&&typeof value==='object'&&!Array.isArray(value)&&
  Object.keys(value).every(k=>fields.includes(k));
const triple=a=>Array.isArray(a)&&a.length===3&&a.every(Number.isFinite);
const fields=['irradiance','irradianceIntensity','irradianceBlend','irradianceBias','diffuseGI','caustics',
  'renderScale','temporalAA','temporalSharpness','atmosphere',...sunFields];
const defaults={grid:[8,3,8],spacing:[1,1,1],response:.18};
const timing={scroll:'fixed',period:1};
const axes=['X','Y','Z'];
const fail=message=>invalid(message,'invalid_field');
export function validateLive(value){
  if(value===null||value===false||value===undefined)return;
  if(!permitted(value,['at','grid','spacing','response','scroll','period']))fail('实时光场需要基准点、点数、间距，可选跟随方式、轮换周期和响应时间。');
  const {at,grid,spacing,response=.18,scroll='fixed',period=1}=value;
  if(!triple(at)||at.some(n=>Math.abs(n)>100000))fail('光场首点的每个分量应在 ±100000 m 以内。');
  if(!triple(grid)||grid.some(n=>!Number.isInteger(n)||n<1||n>128)||grid[0]*grid[1]*grid[2]>8192)
    fail('各轴采样点数须为 1 到 128 的整数，总数不超过 8192。');
  if(!triple(spacing)||spacing.some(n=>n<.025||n>100))fail('各轴光场间距须在 0.025 到 100 m 之间。');
  if(!Number.isFinite(response)||response<0||response>2)fail('响应时间须在 0 到 2 秒之间。');
  if(!['fixed','xz','xyz'].includes(scroll))fail('光场跟随方式须为 fixed、xz 或 xyz。');
  if(!Number.isInteger(period)||period<1||period>8)fail('光场轮换周期须为 1～8 的整数。');
}

// Center a fixed number of cells in an assembly's world bounds. Keeping
// the authored resolution is deliberate: fitting a larger room cannot
// multiply the ray count. A floor gets the same XZ lattice above its top.
async function fitField(scene,frame,options,current){
  if(!permitted(options,['ids','mode','grid','height','scroll','period']))fail('按选区布点需要 ids，可选 mode、grid、height、scroll 和 period。');
  const {ids,mode='room',grid=current?.grid??defaults.grid,height}=options;
  if(!Array.isArray(ids)||!ids.length||ids.some(id=>typeof id!=='string'||!Object.hasOwn(frame.entities,id)))
    fail('请先选择现场中的房间、边墙或地板。');
  if(!['room','floor'].includes(mode)||height!==undefined&&(mode!=='floor'||!Number.isFinite(height)||height<=0))
    fail('mode 可选 room 或 floor。仅 floor 可给出正数高度 height。');
  const source={...(current||defaults)};
  for(const k of Object.keys(timing))if(Object.hasOwn(options,k))source[k]=options[k];
  validateLive({...source,at:[0,0,0],grid});
  if(!await scene.instances.ready(frame.entities,ids)||scene.player.last!==frame)
    fail('选区已刷新或实例边界无法读取，请重新选择。');
  const {lo,hi,size,center,approximate}=bounds(scene,frame.entities,ids);
  if(size[0]<=0||size[2]<=0||mode==='room'&&size[1]<=0)fail('选区要有实际宽度和深度。平面请使用「地板上方」。');
  if(mode==='floor'){
    size[1]=height??source.spacing[1]*grid[1];
    center[1]=hi[1]+size[1]*.5;
  }
  const spacing=size.map((n,i)=>{
    const width=+(n/grid[i]).toFixed(6);
    if(width>100)fail(axes[i]+' 轴每格不能超过 100 米。请提高该轴点数或缩小选区。');
    if(width<.025&&grid[i]>1)fail(axes[i]+' 轴每格不能小于 0.025 米。请减少该轴点数或扩大选区。');
    return Math.max(.025,width);
  });
  const value=recenter({...source,grid,spacing},center);
  validateLive(value);
  return {value,details:{mode,lo,hi,approximate}};
}

export async function sampleField(scene,args){
  const {app,player}=scene,s=app.state,frame=player.last;
  checkStaging(scene,args);
  const {view='game',environment:patch={},image=false,lightingLayout=false,fit}=args;
  if(!permitted(args,['view','environment','fit','image','lightingLayout','scene','ticks','generation','previewCells','clearFog'])||
      !permitted(patch,fields)||!['game','scene'].includes(view)||typeof image!=='boolean'||typeof lightingLayout!=='boolean')
    fail('请选择 game 或 scene 视图，仅传入间接光、日光、大气、焦散、渲染比例或时序参数。');
  const environment={...patch};
  const preview={previewCells:s.view.previewCells,clearFog:s.view.clearFog};
  for(const [k,feature] of [['previewCells','cells'],['clearFog','clearFog']]){
    if(!Object.hasOwn(args,k))continue;
    if(view!=='scene'||typeof args[k]!=='boolean')fail('请在场景视角使用布尔值 '+k+'。');
    if(args[k]&&!scene.previewOption(feature))fail('当前宿主不支持 '+k+'。');
    preview[k]=args[k];
  }
  let fitted;
  if(fit!==undefined){
    if('diffuseGI' in environment)fail('请使用 fit 自动布点，或提交 diffuseGI 的完整网格。');
    const authored=s.document.values.environment,source=patch.irradiance??authored.irradiance;
    const file=source&&s.assets.find(f=>f.path===source)?.irradiance;
    fitted=await fitField(scene,frame,fit,authored.diffuseGI||(file?fromFile(file):defaults));
    checkStaging(scene,args);
    if(s.revision!==app.state.revision)invalid('选区已刷新。','stale_revision');
    environment.diffuseGI=fitted.value;
  }
  const {irradiance:path,diffuseGI}=environment;
  validateLive(diffuseGI);
  try{
    validateZone(environment.caustics);
    validateTemporal(environment);
    patchSky(environment,s.document.values.environment);
  }catch(error){fail(error.message);}
  if(path!==undefined&&path!==''&&!s.assets.some(f=>f.path===path&&f.irradiance))fail('请选择已挂载的间接光场。');
  for(const [key,max] of [['irradianceIntensity',64],['irradianceBlend',1],['irradianceBias',.5]]){
    const n=environment[key];
    if(n!==undefined&&(!Number.isFinite(n)||n<0||n>max))fail(key+' 需要 0 到 '+max+' 之间的数值。');
  }
  const camera3d=view==='game'?frame.camera3d:scene.camera(),hidden=view==='game'?[]:scene.hidden();
  const reply=await player.observe({op:'observe',camera3d,hidden,environment,image,lightingStats:true,
    ...(view==='scene'?scene.previewExtras(preview):{}),
    ...lightingLayout&&{lightingLayout:true}});
  checkStaging(scene,args);
  if(frame!==player.last||s.revision!==app.state.revision)invalid('画面已更新，请重新取样。','stale_revision');
  if(!reply.ok)fail(reply.errors?.join(' ')||'画面试调失败。');
  checkSample(player,reply);
  const changes=Object.entries(environment)
    .filter(([k,v])=>!same(s.document.values.environment[k],v))
    .map(([k,value])=>({path:'/environment/'+k,value}));
  return {scene:frame.scene,ticks:player.ticks,frame:frame.frame,generation:frame.generation,view,
    lighting:reply.lighting,changes,...(reply.cells?{cells:reply.cells}:{}),...(fitted?{fit:fitted.details,diffuseGI:fitted.value}:{}),
    ...(image?{png:reply.image||player.canvas.toDataURL('image/png')}: {})};
}

export function liveInfo({at,spacing,grid}){
  return {live:true,origin:at,spacing,grid,points:grid[0]*grid[1]*grid[2]};
}
export function livePoints(info,adjustments){
  const {origin,grid:[nx,ny],spacing}=info;
  const samples=Array.from({length:info.points},(_,index)=>{
    const cell=[index%nx,Math.floor(index/nx)%ny,Math.floor(index/(nx*ny))];
    const position=cell.map((n,i)=>origin[i]+spacing[i]*n);
    return {index,position,color:'#39ae9c'};
  });
  for(const [index,dx,dy,dz,inactive] of adjustments||[]){
    const p=samples[index],offset=[dx,dy,dz];
    if(!Number.isInteger(index)||!p||!triple(offset)||typeof inactive!=='boolean')fail('实时光场点位无效，请重新取样。');
    p.nominal=p.position;p.offset=offset;p.inactive=inactive;
    p.position=p.nominal.map((v,i)=>v+offset[i]);
    p.relocated=!inactive&&offset.some(v=>v!==0);
  }
  return samples;
}
const recenter=(volume,center)=>{
  const {grid,spacing}=volume;
  return {...volume,at:center.map((n,i)=>+(n-spacing[i]*(grid[i]-1)*.5).toFixed(6))};
};
// The file stores float32 positions. Keep compact author values whenever
// they name exactly the same point in the renderer.
function authored(n){
  for(let digits=1;digits<=9;digits++){
    const value=+n.toPrecision(digits);
    if(Math.fround(value)===n)return value;
  }
  return n;
}
const fromFile=({origin,grid,spacing})=>({at:origin.map(authored),grid:[...grid],spacing:spacing.map(authored),response:.18});
const tripleControl=(key,label)=>`<div class="live-vector"><span>${label}</span>${axes.map((axis,i)=>`
    <label>${axis}<input type="number" step="any" required data-live="${key}" data-axis="${i}"
     aria-label="${label} ${axis}"></label>`).join('')}</div>`;

export class LiveControls{
  constructor(field){this.field=field;}
  get desk(){return this.field.desk;}
  get env(){return this.field.env;}
  get file(){return this.desk.files.get(this.env.irradiance)?.irradiance;}
  get dxr(){
    const stage=this.desk.live.resources?.gpu?.stage;
    return stage?.shadowMethod==='dxr'||stage?.reflections?.method==='dxr';
  }
  get baked(){return !!(this.dxr&&this.env.diffuseGI&&this.file);}
  mount(){
    const panel=this.desk.panel;
    $('[data-key="irradiance"]',panel).insertAdjacentHTML('beforebegin',`<section id="liveField">
      <div class="field-controls"><label><input type="checkbox" id="liveEnable">实时光场 · DXR</label>
        <button id="liveReset" title="恢复开局的实时光场设置">还原</button></div>
      <div id="liveSetup">
        <div class="field-controls"><button id="liveCenter">居中到镜头目标</button>
        <button id="liveMatch">沿用烘焙范围</button></div>
        <div class="field-controls" id="liveFit"><span>按选区分格</span>
          <button data-field-fit="room" title="在所选房间的世界包围盒内部均匀布点，保留点数">房间内部</button>
          <button data-field-fit="floor" title="覆盖所选地板，在顶面上方布点，保留点数和垂直间距">地板上方</button></div>
        <div id="liveFitNote" class="field-readout" role="status"></div>
        ${tripleControl('at','基准 m')}${tripleControl('grid','点数')}${tripleControl('spacing','间距 m')}
        <div class="field-controls" id="liveMotion">
          <label title="所选轴的网格中心向镜头目标整格移动，基准坐标不变。">跟随
            <select data-live="scroll" aria-label="光场跟随">
              <option value="fixed">固定世界</option><option value="xz">水平 XZ</option><option value="xyz">三轴 XYZ</option>
            </select>
          </label>
          <label title="旧点轮流更新，新点立即采光。周期越长，变化的灯光可能滞后越久。">每点更新
            <select data-live="period" aria-label="光场轮换周期">
              ${Array.from({length:8},(_,i)=>`<option value="${i+1}">${i?'每 '+(i+1)+' 次':'每次'}</option>`).join('')}
            </select>
          </label>
        </div>
        <label id="liveResponse">响应时间 s<input type="number" required step="any" data-live="response">
          <span>缩短可减轻拖影</span></label>
        <div id="liveCost"></div>
        <div id="liveTracking" hidden></div>
      </div></section>`);
    $('#liveEnable').onchange=e=>{
      if(!e.target.checked)this.last=this.env.diffuseGI;
      this.set(e.target.checked?this.last||(this.file?fromFile(this.file):recenter(structuredClone(defaults),this.desk.camera.target)):
        this.desk.original.environment.diffuseGI===null?null:false);
    };
    $('#liveReset').onclick=()=>{this.last=null;this.set(this.desk.original.environment.diffuseGI);};
    $('#liveCenter').onclick=()=>this.set(recenter(this.env.diffuseGI,this.desk.camera.target));
    $('#liveMatch').onclick=()=>this.set({...this.env.diffuseGI,...fromFile(this.file),response:this.env.diffuseGI.response??.18});
    $('#liveFit').hidden=!this.desk.s.selectedIds?.length;
    for(const button of $$('[data-field-fit]',panel))button.onclick=()=>this.fit(button);
    for(const input of $$('[data-live]',panel))input.oninput=()=>{
      if(!input.checkValidity()){this.desk.schedule();return;}
      const value=structuredClone(this.env.diffuseGI),{live:key,axis}=input.dataset;
      if(Object.hasOwn(timing,key)){
        const original=this.desk.original.environment.diffuseGI;
        value[key]=key==='period'?Number(input.value):input.value;
        if(value[key]===timing[key]&&!Object.hasOwn(original||{},key))delete value[key];
      }else if(axis===undefined)value[key]=input.valueAsNumber;
      else value[key][+axis]=input.valueAsNumber;
      this.set(value,input);
    };
  }
  async fit(button){
    const scene=this.desk.player.observer,current=this.env.diffuseGI;
    const note=$('#liveFitNote'),mode=button.dataset.fieldFit;
    const token=this.fitting={};
    note.textContent='正在读取选区范围…';
    try{
      const result=await fitField(scene,this.desk.live,{ids:this.desk.s.selectedIds,mode},current);
      if(this.fitting!==token||current!==this.env.diffuseGI||this.desk.stale()||!button.isConnected)return;
      this.set(result.value);
      this.field.show(true);
      note.textContent=(result.details.approximate?'已按近似范围布点。':'已按世界包围盒布点。')+
        (this.moving?'跟随轴会离开选区，请核对实际范围。':'请核对墙内和遮挡处。');
    }catch(error){if(this.fitting===token)note.textContent=error.message;}
  }
  set(value,input){
    this.fitting=null;
    $('#liveFitNote').textContent='';
    this.env.diffuseGI=structuredClone(value);
    this.desk.refresh(input);
  }
  refresh(active){
    const value=this.env.diffuseGI;
    $('#liveEnable').checked=!!value;$('#liveSetup').hidden=!value;
    $('#liveReset').disabled=same(value,this.desk.original.environment.diffuseGI);
    $('#liveMatch').disabled=!this.file;
    for(const input of $$('[data-live]',this.desk.panel))input.disabled=!value;
    if(!value)return;
    for(const input of $$('[data-live]',this.desk.panel)){
      if(active===input)continue;
      const {live:key,axis}=input.dataset;
      input.value=axis===undefined?value[key]??timing[key]??.18:value[key][+axis];
    }
    const cost=$('#liveCost');
    try{validateLive(value);}catch(error){cost.textContent=error.message;return false;}
    const {points}=liveInfo(value);
    const average=Math.round(points*256/(value.period||1));
    cost.textContent=`${points} 点 · 稳定时平均约 ${average.toLocaleString('zh-CN')} 条射线 / 次`;
    cost.title='第一帧追踪两轮。移动时新点立即采光，实际开销会上升。响应延迟须在连续试玩中判断。';
    const track=$('#liveTracking');
    track.hidden=!this.moving;
    if(this.moving)track.textContent='网格中心以整格跟随镜头目标。';
    return true;
  }
  get moving(){return ['xz','xyz'].includes(this.env.diffuseGI?.scroll);}
  tracking(data){
    if(!this.moving)return;
    const track=$('#liveTracking');
    track.textContent=data?.live&&triple(data.offset)?
      `网格原点　${data.origin.map(num).join('　')} m\n相对基准　${data.offset.join('　')} 格`:
      '尚未启用实时采样，显示基准位置。';
  }
  status(data){
    if(!data)return '当前播放器未报告间接光状态';
    const size=`${Math.ceil((data.gpuBytes||0)/1024)} KiB`;
    if(this.env.diffuseGI&&!this.dxr)
      return '当前播放器不支持实时光场。'+(data.enabled?'使用烘焙光场。':'沿用环境光。');
    if(!data.supported)return '此播放器沿用环境光。可保存供支持的播放器使用。';
    if(!data.enabled)return this.env.irradianceBlend===0?'混合为 0 · 使用环境光':'本帧未启用间接光场';
    if(!data.live)return `烘焙间接光 · 显存 ${size}`;
    const live=this.desk.live.resources?.gpu?.stage?.irradiance;
    const current=live?.live&&live.history&&same(this.env.diffuseGI,this.desk.original.environment.diffuseGI);
    const history=current?`\n现场累计 ${live.history} 帧`+
      (Number.isInteger(live.updated)?` · 保留 ${live.retained} 点 · 更新 ${live.updated} 点\n移动 ${live.shift.join('　')} 格 · ${num(live.rays)} 条射线`:''):'';
    return `DXR 本次试调 ${num(data.rays)} 条射线 · 显存 ${size}${history}`;
  }
}
