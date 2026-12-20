// A fixed world-space grid. No radiance is estimated in the editor. The
// trial and Agent operation both resolve the actual player lighting pass.
import {$,$$,num} from './ui.js';
import {checkStaging,invalid} from './move-in-view.js';
import {checkSample} from './sequence-data.js';
import {same} from './annotations.js';

const permitted=(value,fields)=>value&&typeof value==='object'&&!Array.isArray(value)&&
  Object.keys(value).every(k=>fields.includes(k));
const triple=a=>Array.isArray(a)&&a.length===3&&a.every(Number.isFinite);
const fields=['irradiance','irradianceIntensity','irradianceBlend','irradianceBias','diffuseGI'];
const defaults={grid:[8,3,8],spacing:[1,1,1],response:.18};
const axes=['X','Y','Z'];
const fail=message=>invalid(message,'invalid_field');
export function validateLive(value){
  if(value===null||value===false||value===undefined)return;
  if(!permitted(value,['at','grid','spacing','response']))fail('实时光场需要首点、点数、间距和可选的响应时间。');
  const {at,grid,spacing,response=.18}=value;
  if(!triple(at)||at.some(n=>Math.abs(n)>100000))fail('光场首点的每个分量应在 ±100000 m 以内。');
  if(!triple(grid)||grid.some(n=>!Number.isInteger(n)||n<1||n>128)||grid[0]*grid[1]*grid[2]>8192)
    fail('各轴采样点数须为 1 到 128 的整数，总数不超过 8192。');
  if(!triple(spacing)||spacing.some(n=>n<.025||n>100))fail('各轴光场间距须在 0.025 到 100 m 之间。');
  if(!Number.isFinite(response)||response<0||response>2)fail('响应时间须在 0 到 2 秒之间。');
}

export async function sampleField(scene,args){
  const {app,player}=scene,s=app.state,frame=player.last;
  checkStaging(scene,args);
  const {view='game',environment={},image=false}=args;
  if(!permitted(args,['view','environment','image','scene','ticks','generation'])||
      !permitted(environment,fields)||!['game','scene'].includes(view)||typeof image!=='boolean')
    fail('请选择 game 或 scene 视图，仅传入间接光参数。');
  const {irradiance:path,diffuseGI}=environment;
  validateLive(diffuseGI);
  if(path!==undefined&&path!==''&&!s.assets.some(f=>f.path===path&&f.irradiance))fail('请选择已挂载的间接光场。');
  for(const [key,max] of [['irradianceIntensity',64],['irradianceBlend',1],['irradianceBias',.5]]){
    const n=environment[key];
    if(n!==undefined&&(!Number.isFinite(n)||n<0||n>max))fail(key+' 需要 0 到 '+max+' 之间的数值。');
  }
  const camera3d=view==='game'?frame.camera3d:scene.camera(),hidden=view==='game'?[]:scene.hidden();
  const reply=await player.observe({op:'observe',camera3d,hidden,environment,image,lightingStats:true});
  checkStaging(scene,args);
  if(frame!==player.last||s.revision!==app.state.revision)invalid('画面已更新，请重新取样。','stale_revision');
  if(!reply.ok)fail(reply.errors?.join(' ')||'光场试调失败。');
  checkSample(player,reply);
  const changes=Object.entries(environment)
    .filter(([k,v])=>!same(s.document.values.environment[k],v))
    .map(([k,value])=>({path:'/environment/'+k,value}));
  return {scene:frame.scene,ticks:player.ticks,frame:frame.frame,generation:frame.generation,view,
    lighting:reply.lighting,changes,...(image?{png:reply.image||player.canvas.toDataURL('image/png')}: {})};
}

export function liveInfo({at,spacing,grid}){
  return {live:true,origin:at,spacing,grid,points:grid[0]*grid[1]*grid[2]};
}
export function livePoints(info){
  const {origin,grid:[nx,ny],spacing}=info;
  return Array.from({length:info.points},(_,index)=>{
    const cell=[index%nx,Math.floor(index/nx)%ny,Math.floor(index/(nx*ny))];
    const position=cell.map((n,i)=>origin[i]+spacing[i]*n);
    return {index,position,color:'#39ae9c'};
  });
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
        ${tripleControl('at','首点 m')}${tripleControl('grid','点数')}${tripleControl('spacing','间距 m')}
        <label id="liveResponse">响应时间 s<input type="number" required step="any" data-live="response">
          <span>缩短可减轻拖影</span></label>
        <div id="liveCost"></div>
      </div></section>`);
    $('#liveEnable').onchange=e=>{
      if(!e.target.checked)this.last=this.env.diffuseGI;
      this.set(e.target.checked?this.last||(this.file?fromFile(this.file):recenter(structuredClone(defaults),this.desk.camera.target)):
        this.desk.original.environment.diffuseGI===null?null:false);
    };
    $('#liveReset').onclick=()=>{this.last=null;this.set(this.desk.original.environment.diffuseGI);};
    $('#liveCenter').onclick=()=>this.set(recenter(this.env.diffuseGI,this.desk.camera.target));
    $('#liveMatch').onclick=()=>this.set({...fromFile(this.file),response:this.env.diffuseGI.response??.18});
    for(const input of $$('[data-live]',panel))input.oninput=()=>{
      if(!input.checkValidity()){this.desk.schedule();return;}
      const value=structuredClone(this.env.diffuseGI),{live:key,axis}=input.dataset;
      if(axis===undefined)value[key]=input.valueAsNumber;
      else value[key][+axis]=input.valueAsNumber;
      this.set(value,input);
    };
  }
  set(value,input){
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
      input.value=axis===undefined?value[key]??.18:value[key][+axis];
    }
    const cost=$('#liveCost');
    try{validateLive(value);}catch(error){cost.textContent=error.message;return false;}
    const {points}=liveInfo(value);
    cost.textContent=`${points} 点 · 连续更新每帧 ${(points*256).toLocaleString('zh-CN')} 条射线`;
    cost.title='第一帧有两轮追踪。试调固定在同一帧，响应延迟须在连续试玩中判断。';
    return true;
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
    const history=live?.live&&live.history?` · 现场累计 ${live.history} 帧`:'';
    return `DXR 本次试调 ${num(data.rays)} 条射线 · 显存 ${size}${history}`;
  }
}
