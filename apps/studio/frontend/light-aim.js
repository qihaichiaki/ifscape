// One frozen target in world space. Only the ordinary lamp transform and
// light fields are authored. A target is never a runtime attachment.
import {ptr,uid} from './ui.js';
import {sub,add,mul,unit,dot,cross,dist,len,units,cameraBasis,deg,rad,rotate,rotation,
        pose,parentPose,angles,inverseVec,world,combine} from './geometry.js';
import {bounds} from './staging.js';
import {checkStaging,invalid} from './move-in-view.js';
import {surface} from './focus-data.js';

const vector=(v,n=3)=>Array.isArray(v)&&v.length===n&&v.every(Number.isFinite);
const fields=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).every(k=>keys.includes(k));
const fail=message=>invalid(message,'invalid_light');
export const defaultArm={azimuth:-32,elevation:28,distance:2.5};
export const wrap=a=>a-360*Math.floor((a+180)/360);

export function fillLight(state){
  const spot=state.catalog.find(row=>row.source==='@spot').visual.light;
  return {...spot,cone:18,range:5,intensity:10,softness:.45};
}

export function atSurface(hit){
  if(hit?.surface?.kind!=='mesh')invalid('请点选画面里可见的模型表面。','missing_surface');
  const {node,material,sample}=hit.surface;
  return {...surface(hit),kind:'surface',node,material,sample};
}

export function atObject(scene,id){
  const rows=scene.player.last.entities;
  if(typeof id!=='string'||!Object.hasOwn(rows,id))invalid('画面里找不到该对象。','missing_subject');
  const box=bounds(scene,rows,[id]);
  return {id,kind:'center',world:box.center,approximate:box.approximate};
}

// Offset along the eye ray, not the normal (which a raster pick does not
// expose). Keep the lamp on the visible side, including in ortho views.
export function sourcePoint(camera,hit,offset=.08){
  if(!Number.isFinite(offset)||offset<0)fail('沿视线偏移须为非负米数。');
  const back=camera.ortho?mul(cameraBasis(camera).front,-1):unit(sub(camera.eye,hit.world));
  const p=add(hit.world,mul(back,offset));
  if(dot(sub(p,camera.eye),cameraBasis(camera).front)<camera.near-1e-5)
    fail('沿视线偏移已越过近裁剪面。请减小偏移或拉远镜头。');
  return p;
}

// Zero azimuth faces the lens. In a vertical or orthographic shot use the
// camera basis, so "left" stays meaningful even above the target.
export function facing(camera,point){
  const {front,right}=cameraBasis(camera);
  let v=camera.ortho?mul(front,-1):sub(camera.eye,point);
  if(Math.hypot(v[0],v[2])<1e-7)v=cross(right,units[1]);
  return deg(Math.atan2(v[0],v[2]));
}
export function armOf(origin,point,base){
  const [x,y,z]=sub(origin,point);
  return {azimuth:wrap(deg(Math.atan2(x,z))-base),elevation:deg(Math.atan2(y,Math.hypot(x,z))),distance:dist(origin,point)};
}
export function armPoint(point,base,arm){
  const {azimuth,elevation,distance}=arm;
  if(!fields(arm,Object.keys(defaultArm))||!vector([azimuth,elevation,distance])||
      Math.abs(azimuth)>180||Math.abs(elevation)>90||distance<.01||distance>1e6)
    fail('方位须为 ±180° 以内，高度角 ±90° 以内，灯距为 0.01 到 100 万米。');
  const a=rad(base+azimuth),e=rad(elevation),r=distance*Math.cos(e);
  return add(point,[r*Math.sin(a),distance*Math.sin(e),r*Math.cos(a)]);
}

// Aim the renderer's normalized -Z through the full inverse parent basis.
// Shortest-arc rotation keeps cookie roll stable and allows negative scale.
function aimed(parent,row,out){
  const z=mul(unit(inverseVec(parent.axes,out)),Math.sign(row.scale[2]));
  const [,up,old]=rotation(row.rotation),axis=cross(old,z),s=len(axis);
  const y=s<1e-10?up:rotate(up,mul(axis,1/s),Math.atan2(s,dot(old,z)));
  const x=unit(cross(y,z));
  return angles([x,cross(z,x),z]);
}

export function beam(light,distance){
  const {range,cone,softness}=light;
  const radius=Math.sqrt(Math.max(0,range*range-distance*distance));
  const spread=angle=>Math.min(radius,Math.tan(rad(angle))*distance);
  return {distance,inRange:distance<range,diameter:2*(cone?spread(cone):radius),
    coreDiameter:2*(cone?spread(cone*(1-softness)):radius)};
}

export function solve(scene,id,target,position,light){
  const rows=scene.player.last.entities,doc=scene.app.state.document.values.entities;
  if(id!==undefined&&(!Object.hasOwn(doc,id)||!doc[id].light||!rows[id]?.light))
    invalid('请选择开局场景和当前画面中都有的灯。','missing_light');
  const row=id===undefined?{position:[0,0,0],rotation:[0,0,0],scale:[1,1,1]}:doc[id];
  if(id!==undefined){
    for(let k=target.id;k&&Object.hasOwn(rows,k);k=rows[k].parent)
      if(k===id)fail('灯具和它的子对象会跟着转动。请选择独立的受光点。');
    for(let k=id;k;k=doc[k].parent){
      const live=rows[k],item=doc[k];
      if(!live||(live.parent||'')!==(item.parent||'')||(live.parentNode||'')!==(item.parentNode||'')||
        item.parentNode&&(!live.parentNodeFrame||!item.parentNodeFrame||
          live.parentNodeFrame.some((axis,i)=>dist(axis,item.parentNodeFrame[i])>1e-5))||
        ['position','rotation','scale'].some(field=>
        item[field].some((v,i)=>Math.abs(Math.fround(v)-live[field][i])>1e-5)))
        invalid('灯具或父级已被运行时移动。请返回开局姿态后再摆灯。','moving_light');
    }
  }
  const parent=parentPose(doc,row),move=position!==undefined;
  if(move&&!vector(position))fail('请提供灯具的三维世界坐标。');
  const local=move?inverseVec(parent.axes,sub(position,parent.origin)):row.position;
  if(!local.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e9))fail('灯位超出可编辑范围。');
  const origin=world(parent,local),out=sub(origin,target.world);
  if(!(len(out)>=.00999999))fail('灯距不足 1 厘米，请选择其他受光点或移动灯具。');
  const turn=light.cone?aimed(parent,row,out):row.rotation;
  const axis=combine(parent.axes,mul(rotation(turn)[2],row.scale[2]));
  if(light.cone&&(len(axis)<=1e-6||dot(unit(axis),unit(out))<.999999))
    fail('灯具缩放过小或父级变形过大，无法保持稳定的投影方向。');
  const transform={};
  if(move)transform.position=local;
  if(light.cone)transform.rotation=turn;
  return {transform,origin,...beam(light,len(out))};
}

export function placement(transform,light){
  return {source:light.cone?'@spot':'@point',...transform,light};
}

function options(initial,patch){
  if(!fields(patch,Object.keys(initial))||Object.entries(patch).some(([k,v])=>
    k==='color'?typeof v!=='string'||!/^#?[\da-f]{6}([\da-f]{2})?$/i.test(v):
    typeof v!==typeof initial[k]||typeof v==='number'&&!Number.isFinite(v)))fail('请检查 light 字段名称、类型和十六进制灯色。');
  const values={...initial,...patch};
  const {intensity,range,cone,softness,priority,scatter,sourceRadius,shadows,cookie}=values;
  if(range<=0||cone<0||cone>=90||softness<0||softness>1||intensity<0||scatter<0||sourceRadius<0||
      !Number.isInteger(priority)||priority< -32768||priority>32767||cookie&&!cone||
      (shadows||cookie)&&(range<.01||cone>0&&cone<.1))fail('请检查灯光强度、半径、锥角、边缘和投影参数。');
  return values;
}

export async function aimLight(scene,args){
  const {app,player}=scene,s=app.state,frame=player.last;
  const {view='scene',point,target,at,id,orbit,position,fromPoint,offset,light:patch={},image=false}=args;
  checkStaging(scene,args);
  if(!fields(args,['view','point','target','at','id','orbit','position','fromPoint','offset','light','image','scene','generation','ticks'])||
      !['scene','game'].includes(view)||typeof image!=='boolean'||id!==undefined&&(typeof id!=='string'||!id)||
      [point,target,at].filter(x=>x!==undefined).length!==1||[position,fromPoint,orbit].filter(x=>x!==undefined).length>1||
      at!==undefined&&!vector(at)||point!==undefined&&!vector(point,2)||position!==undefined&&!vector(position)||
      fromPoint!==undefined&&!vector(fromPoint,2)||offset!==undefined&&(!fromPoint||!Number.isFinite(offset)||offset<0)||
      orbit!==undefined&&!fields(orbit,Object.keys(defaultArm)))
    fail('请指定一种目标 point、target 或 at。灯位任选 orbit、fromPoint 或 position，view 为 scene 或 game。');
  const camera=view==='game'?frame.camera3d:scene.camera(),hidden=view==='game'?[]:scene.hidden();
  const verify=()=>{
    checkStaging(scene,args);
    if(frame!==player.last||app.state.revision!==s.revision)invalid('现场已变化，请重新取样。','stale_revision');
  };
  const existing=id!==undefined,item=existing?s.document.values.entities[id]:null;
  if(existing&&!item?.light)invalid('在源场景中找不到该灯。','missing_light');
  const focus=point?atSurface(await scene.pick(point,null,view)):at?{world:at,kind:'world'}:atObject(scene,target);
  verify();
  const light=options(existing?item.light:fillLight(s),patch);
  if(light.cookie&&!s.assets.some(a=>a.path===light.cookie&&a.path.startsWith('assets/')&&['png','jpg','jpeg'].includes(a.type)))
    fail('请选择资源库中已挂载的 PNG 或 JPEG 灯片。');
  let origin=position;
  const source=fromPoint?atSurface(await scene.pick(fromPoint,null,view)):undefined;
  if(source){
    verify();
    origin=sourcePoint(camera,source,offset);
  }else if(!position&&(!existing||orbit)){
    const base=facing(camera,focus.world);
    const start=existing?armOf(pose(frame.entities,id).origin,focus.world,base):defaultArm;
    origin=armPoint(focus.world,base,{...start,...orbit});
  }
  const {transform,...geometry}=solve(scene,id,focus,origin,light);
  const result={scene:frame.scene,generation:frame.generation,ticks:player.ticks,frame:frame.frame,
    view,target:focus,source,...geometry,light};
  const query={op:'observe',camera3d:camera,hidden};
  if(existing){
    const changes=[];
    for(const [prefix,values,initial] of [['',transform,item],['light/',patch,item.light]])for(const [key,value] of Object.entries(values)){
      if(JSON.stringify(value)!==JSON.stringify(initial[key]))changes.push({path:'/entities/'+ptr(id)+'/'+prefix+key,value});
    }
    result.changes=changes;
    query.previews=[{id,...transform,...(Object.keys(patch).length?{light:patch}:{})}];
  }else{
    result.add=[placement(transform,light)];
    query.additions=[{id:uid(),...transform,light}];
  }
  if(image){
    const rendered=await player.observe(query);
    verify();
    if(!rendered.ok)fail(rendered.errors?.join(' ')||'试光失败。');
    result.png=rendered.image||player.canvas.toDataURL('image/png');
  }
  return result;
}
