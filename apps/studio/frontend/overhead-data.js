// Ground-plane sections of the actual camera frustum, plus static model
// envelopes projected onto XZ. These are planning aids, not occlusion tests.
import {add,sub,mul,lens,boxCorners,pose,world,bodyFrame,bodyExtent} from './geometry.js';
import {edits} from './staging.js';
import {checkStaging,moveRoots,offsetXZ,invalid} from './move-in-view.js';

const xz=p=>[p[0],p[2]];
function hull(points){
  const side=(a,b,p)=>(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]);
  function half(list){
    const line=[];
    for(const p of list){
      while(line.length>1&&side(line.at(-2),line.at(-1),p)<=0)line.pop();
      line.push(p);
    }
    line.pop();
    return line;
  }
  if(points.length<3)return points;
  points.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
  return [...half(points),...half(points.reverse())];
}

export function section(camera,canvas,y){
  const {width:w,height:h}=canvas,l=lens(camera,w,h);
  // Numbering uses one bit per axis. Every edge flips exactly one bit.
  const corners=Array.from({length:8},(_,i)=>l.unproject([i&1?w:0,i&2?h:0],i&4?camera.far:camera.near));
  const points=[];
  for(let i=0;i<8;i++){
    const p=corners[i];
    if(p[1]===y)points.push(xz(p));
    for(const bit of [1,2,4]){
      if(i&bit)continue;
      const q=corners[i|bit];
      if((y-p[1])*(y-q[1])<0)points.push(xz(add(p,mul(sub(q,p),(y-p[1])/(q[1]-p[1])))));
    }
  }
  return {eye:xz(camera.eye),target:xz(camera.target),polygon:hull(points)};
}

export function footprint(scene,entities,id,preview=null,selected=false){
  const e=entities[id];
  // Opening a map must never request every instance stream from disk.
  const box=!e.mesh?.instances||selected?scene.box(e):null;
  if(box&&!e.parent&&!preview&&e.rotation.every(n=>!n)){
    // The common unrotated case does not need 8 transformed corners
    // or an orientation matrix. Signed scale may swap either end.
    const o=e.worldPosition||e.position,s=e.scale;
    const a=i=>o[i]+s[i]*box[s[i]<0?1:0][i],b=i=>o[i]+s[i]*box[s[i]<0?0:1][i];
    const left=a(0),right=b(0),top=a(2),bottom=b(2);
    return {id,origin:o,low:a(1),high:b(1),polygon:[[left,top],[right,top],[right,bottom],[left,bottom]]};
  }
  const tr=pose(entities,id,preview);
  let points;
  if(box)points=boxCorners(box).map(q=>world(tr,q));
  else if(!e.mesh&&e.body3d&&e.body3d.shape!=='mesh'){
    const frame=bodyFrame(e,tr),half=bodyExtent(e.body3d,frame.axes);
    points=boxCorners([sub(frame.origin,half),add(frame.origin,half)]);
  }else points=[tr.origin];
  const vertical=points.map(p=>p[1]);
  return {id,origin:tr.origin,low:Math.min(...vertical),high:Math.max(...vertical),polygon:hull(points.map(xz))};
}

export function inLayer(shape,y){
  // Include the support surface and the first metre of a prop above it.
  return shape.high>=y-.1&&shape.low<=y+1;
}

export async function readOverhead(scene,args){
  checkStaging(scene,args);
  const {app,player,canvas}=scene,{state:s}=app,frame=player.last;
  const keys=['ids','offset','snap','axis','y','scene','ticks','generation'];
  const {ids=s.selectedIds,snap=false,axis='',offset}=args;
  if(Object.keys(args).some(k=>!keys.includes(k))||!Array.isArray(ids)||
     !['','x','z'].includes(axis)||typeof snap!=='boolean'||('y' in args&&!Number.isFinite(args.y))||
     ('offset' in args&&(!Array.isArray(offset)||offset.length!==2||!offset.every(Number.isFinite))))
    invalid('请提供对象列表、可选世界高度 y 及水平偏移 offset [X,Z]。axis 可限制为 x 或 z。');
  const entries=ids.length||offset?moveRoots(scene,ids):[];
  if(!ids.every(id=>Object.hasOwn(frame.entities,id)))invalid('请选择现场中仍可见的源对象。','wrong_selection');
  const ready=await scene.instances.ready(frame.entities,ids);
  checkStaging(scene,args);
  if(!ready||frame!==player.last||app.state.revision!==s.revision)
    invalid('包围盒不可用或现场已变化，请重新取样。','stale_revision');
  const shapes=ids.map(id=>footprint(scene,frame.entities,id,null,true));
  const camera=scene.camera(),y=args.y??shapes.at(-1)?.low??camera.target[1];
  const result={scene:frame.scene,generation:frame.generation,ticks:player.ticks,frame:frame.frame,y,
    observer:section(camera,canvas,y),game:section(frame.camera3d,canvas,y),
    objects:shapes.map(row=>({...row,inLayer:inLayer(row,y)}))};
  if(offset){
    const {items,delta}=offsetXZ(entries,...offset,snap,axis);
    result.delta=delta;
    result.changes=edits(items,s.document.values.entities);
  }
  return result;
}
