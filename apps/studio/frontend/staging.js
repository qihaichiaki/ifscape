// All group edits go back to the root instances in the source document.
// A child of another selected instance already inherits that transform.
import {ptr} from './ui.js';
import {meshModel,meshCorners} from './collision-mesh.js';
import {add,sub,mul,unit,dot,cross,len,pose,world,boxCorners,midpoint,round,
        inverseVec,rotate,angles,mm,transpose,bodyFrame,bodyExtent} from './geometry.js';

export function roots(doc,ids){
  const all=new Set(ids);
  return ids.filter(id=>{
    if(!Object.hasOwn(doc,id))return false;
    for(let p=doc[id].parent;p;p=doc[p].parent)if(all.has(p))return false;
    return true;
  }).map(id=>({id,initial:doc[id],parent:pose(doc,doc[id].parent),tr:pose(doc,id)}));
}

export function bounds(scene,entities,ids,preview=null){
  const s=scene.app?.state,members=s?.scene===s?.editorScene&&s?.document?.instances;
  if(members&&(entities===s.document.values.entities||entities===scene.player?.last?.entities)){
    const selected=new Set(ids.filter(id=>members[id]&&!members[id].path));
    if(selected.size){
      const included=new Set(ids);
      for(const [id,member] of Object.entries(members)){
        if(member.path&&selected.has(member.root)&&entities[id]?.mesh)included.add(id);
      }
      ids=[...included];
    }
  }
  let lo,hi;
  const include=p=>{
    lo=lo?p.map((v,i)=>Math.min(v,lo[i])):p;
    hi=hi?p.map((v,i)=>Math.max(v,hi[i])):p;
  };
  let approximate=false;
  for(const id of ids){
    if(!Object.hasOwn(entities,id))continue;
    const e=entities[id],tr=pose(entities,id,preview),box=scene.box(e);
    if(e.mesh?.model==='@sphere'){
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

const translated=(row,delta)=>round(add(row.initial.position,inverseVec(row.parent.axes,delta)));
export const moveBy=(rows,v)=>rows.map(row=>({id:row.id,position:translated(row,v)}));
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

export function planeMove(d,p,amount){
  const {lens,handle,anchor,start}=d;
  const a=intersect(lens,start,anchor,handle.dir),b=intersect(lens,p,anchor,handle.dir);
  if(!a||!b)return [0,0,0];
  const delta=sub(b,a),[u,v]=handle.plane;
  return add(mul(u,amount(dot(u,delta),.25)),mul(v,amount(dot(v,delta),.25)));
}

export function ringAngle(d,p){
  const {lens,handle,anchor,start}=d;
  if(!handle.points)return null;
  const a=intersect(lens,start,anchor,handle.dir),b=intersect(lens,p,anchor,handle.dir);
  if(!a||!b)return null;
  const u=sub(a,anchor),v=sub(b,anchor);
  return Math.atan2(dot(handle.dir,cross(u,v)),dot(u,v));
}
