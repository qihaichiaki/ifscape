// All group edits go back to the root instances in the source document.
// A child of another selected instance already inherits that transform.
import {ptr} from './ui.js';
import {meshModel,meshCorners} from './collision-mesh.js';
import {add,sub,mul,unit,dot,cross,len,lens,pose,parentPose,world,boxCorners,midpoint,round,
        inverseVec,rotate,angles,mm,transpose,bodyFrame,bodyExtent} from './geometry.js';

export function roots(doc,ids){
  const all=new Set(ids);
  return ids.filter(id=>{
    if(!Object.hasOwn(doc,id))return false;
    for(let p=doc[id].parent;p;p=doc[p].parent)if(all.has(p))return false;
    return true;
  }).map(id=>({id,initial:doc[id],parent:parentPose(doc,doc[id]),tr:pose(doc,id)}));
}

// Prefabs and editor groups may contain empty pivots at any depth. Follow the
// resolved parent links instead of parsing IDs or rescanning the scene
// for every pointer event. New document snapshots invalidate the cache.
const subtrees=new WeakMap();
function treeIndex(scene){
  const s=scene.app?.state,rows=s?.scene===s?.editorScene&&s?.document?.values.entities;
  if(!rows)return;
  if(!subtrees.has(rows)){
    const tree=new Map();
    for(const id of Object.keys(rows)){
      const parent=rows[id].parent;
      if(!parent)continue;
      if(!tree.has(parent))tree.set(parent,[]);
      tree.get(parent).push(id);
    }
    subtrees.set(rows,tree);
  }
  return subtrees.get(rows);
}

export const hasParts=(scene,id)=>!!treeIndex(scene)?.has(id);

// A layout camera can be hundreds of metres from the work. Keep the
// authored atmosphere on the regular camera, and whenever the artist asks
// for it. Only the temporary observer receives this request.
export function layoutFog(button,canvas,redraw){
  let show=false;
  button.onclick=()=>{show=!show;redraw();};
  return (view,camera)=>{
    button.disabled=view==='current';
    const enabled=button.disabled||show;
    button.title=button.disabled?'当前镜头沿用场景雾效':'切换布景预览中的距离雾和体积雾，不修改场景';
    button.setAttribute('aria-pressed',String(enabled));
    if(enabled)return {};
    const corner=lens(camera,canvas.width,canvas.height).unproject([0,0],camera.far);
    const distance=Math.ceil(len(sub(corner,camera.eye)))+1;
    return {environment:{fogStart:distance,fogEnd:2*distance,mistDensity:0}};
  };
}

export function selectionBounds(scene,entities,ids){
  const s=scene.app?.state;
  if(entities!==s?.document?.values.entities&&entities!==scene.player?.last?.entities)return ids;
  const tree=treeIndex(scene);
  if(!tree||!ids.some(id=>tree.has(id)))return ids;
  const included=new Set(ids);
  for(const id of included)for(const part of tree.get(id)||[])included.add(part);
  const selected=new Set(ids),measured=[];
  for(const id of included){
    const row=entities[id];
    if(!row)continue;
    if(selected.has(id)&&!tree.has(id)||row.visible!==false&&(row.mesh||row.body3d||row.light||row.probe))measured.push(id);
  }
  return measured.length?measured:ids;
}

export function bounds(scene,entities,ids,preview=null){
  ids=selectionBounds(scene,entities,ids);
  let lo,hi;
  const include=p=>{
    lo=lo?p.map((v,i)=>Math.min(v,lo[i])):p;
    hi=hi?p.map((v,i)=>Math.max(v,hi[i])):p;
  };
  let approximate=false;
  for(const id of ids){
    if(!Object.hasOwn(entities,id))continue;
    const e=entities[id],tr=pose(entities,id,preview),box=scene.box(e);
    if(e.mesh?.instances&&!box)approximate=true;
    if(e.mesh?.model==='@sphere'&&!e.mesh.instances){
      const extent=transpose(tr.axes).map(v=>.5*len(v));
      include(add(tr.origin,extent));include(sub(tr.origin,extent));
    }else if(box){
      for(const p of boxCorners(box))include(world(tr,p));
    }else if(e.body3d?.shape==='mesh'){
      const envelope=scene.meshWires.source(meshModel(e))?.box;
      for(const p of meshCorners(e,envelope,tr))include(p);
      approximate||=!envelope;
    }else if(e.body3d){
      const body=bodyFrame(e,tr),extent=bodyExtent(e.body3d,body.axes);
      include(add(body.origin,extent));include(sub(body.origin,extent));
    }else{include(tr.origin);approximate=true;}
  }
  return lo?{lo,hi,center:midpoint(lo,hi),size:sub(hi,lo),approximate}:null;
}

function translated(row,delta,precise=false){
  const position=add(row.initial.position,inverseVec(row.parent.axes,delta));
  // Rounding in rotated or scaled parent space can alter world elevation.
  return precise?position:round(position);
}
export const moveBy=(rows,v,precise=false)=>rows.map(row=>({id:row.id,position:translated(row,v,precise)}));
export function align(rows,reference,axis){
  return rows.map(row=>{
    const delta=[0,0,0];
    delta[axis]=reference[axis]-row.tr.origin[axis];
    return {id:row.id,position:translated(row,delta)};
  });
}

export function turn(rows,axis,radians,center){
  return rows.map(row=>{
    const orientation=row.tr.orientation.map(v=>rotate(v,axis,radians));
    const item={id:row.id,rotation:angles(mm(transpose(row.parent.orientation),orientation))};
    if(center){
      const offset=sub(row.tr.origin,center);
      item.position=translated(row,sub(rotate(offset,axis,radians),offset));
    }
    return item;
  });
}

export function stretch(rows,axis,ratio,center){
  // Uniform group scaling avoids silently introducing shear in oriented instances.
  return rows.map(row=>{
    const scale=round(row.initial.scale.map((x,i)=>center||axis===-1||axis===i?x*ratio:x));
    const item={id:row.id,scale};
    if(center)item.position=translated(row,mul(sub(row.tr.origin,center),ratio-1));
    return item;
  });
}

export function edits(previews,doc){
  const changes=[];
  for(const {id,...fields} of previews){
    for(const [key,value] of Object.entries(fields)){
      if(value.every((x,i)=>Math.abs(x-doc[id][key][i])<1e-7))continue;
      changes.push({path:'/entities/'+ptr(id)+'/'+key,value});
    }
  }
  return changes;
}

function ray(lens,p){
  const origin=lens.unproject(p,1);
  return {origin,dir:unit(sub(lens.unproject(p,2),origin))};
}

export function intersect(lens,p,anchor,normal){
  const {origin,dir}=ray(lens,p);
  const k=dot(normal,dir);
  if(Math.abs(k)<.04)return null;
  return add(origin,mul(dir,dot(normal,sub(anchor,origin))/k));
}

// Closest point on the world axis to the cursor ray. Fall back to a screen
// handle for an end-on axis, where the world-space solution is ill-conditioned.
export function slide(d,p){
  const {lens,handle,anchor,start}=d;
  function along(point){
    const {origin,dir}=ray(lens,point),u=dot(dir,handle.dir);
    if(1-u*u<.025)return null;
    const v=sub(origin,anchor);
    return (dot(v,handle.dir)-u*dot(v,dir))/(1-u*u);
  }
  const a=along(start),b=along(p);
  return a!==null&&b!==null?b-a:null;
}

function planeMove(d,p,amount){
  const {lens,handle,anchor,start}=d;
  const a=intersect(lens,start,anchor,handle.dir),b=intersect(lens,p,anchor,handle.dir);
  if(!a||!b)return [0,0,0];
  const delta=sub(b,a),[u,v]=handle.plane;
  return add(mul(u,amount(dot(u,delta))),mul(v,amount(dot(v,delta))));
}

function ringAngle(d,p){
  const {lens,handle,anchor,start}=d;
  if(!handle.points)return null;
  const a=intersect(lens,start,anchor,handle.dir),b=intersect(lens,p,anchor,handle.dir);
  if(!a||!b)return null;
  const u=sub(a,anchor),v=sub(b,anchor);
  return Math.atan2(dot(handle.dir,cross(u,v)),dot(u,v));
}

// Derive a world delta from the frozen camera and original handle geometry.
// Both the scene and isolated trials convert it to their own local space.
export function handleMove(d,p,u,snap,step=d.lens.flat?8:.25){
  const {handle,lens:l,anchor}=d,v=sub(p,d.start);
  const amount=x=>snap?Math.round(x/step)*step:x;
  if(handle.index===-1){
    const delta=mul(sub(mul(l.right,v[0]),mul(l.up,v[1])),l.pixel(anchor));
    return snap?delta.map(amount):delta;
  }
  if(handle.plane)return planeMove(d,p,amount);
  const screen=sub(handle.points[1],handle.points[0]);
  const projected=dot(v,screen)/dot(screen,screen)*76*l.pixel(anchor)*u;
  const k=amount(l.flat||handle.fallback?projected:slide(d,p)??projected);
  return mul(handle.dir,k);
}

export function handleAngle(d,p,u){
  const {pivot,lens:l,handle}=d,start=sub(d.start,pivot),now=sub(p,pivot);
  const diff=Math.atan2(now[1],now[0])-Math.atan2(start[1],start[0]);
  if(l.flat)return diff;
  const facing=dot(handle.dir,l.front);
  if(Math.abs(facing)<.12){
    const v=sub(p,d.start);
    return (v[0]-v[1])/(58*u);
  }
  return ringAngle(d,p)??diff*Math.sign(facing);
}
