// Mesh vertices inherit signed scale, unlike primitive dimensions. The
// two body offsets always stay in metres. Source faces precede the
// runtime's degenerate-face filter and are never presented as hit IDs.
import {api} from './ui.js';
import {bodyFrame,boxCorners,mul,world,sub,cross,dot,len,deg,unit} from './geometry.js';

export const meshModel=e=>e?.body3d?.shape==='mesh'&&(e.body3d.model||e.mesh?.model)||'';

function frame(e,tr){
  const {origin,axes}=bodyFrame(e,tr);
  return {origin,axes:tr?.axes||axes.map((a,i)=>mul(a,e.scale?.[i]??1))};
}

export function meshCorners(e,box,tr){
  const transform=frame(e,tr);
  return box?boxCorners(box).map(p=>world(transform,p)):[transform.origin];
}

export function meshGeometry(e,wire){
  if(!wire?.triangles)return {loops:[],envelope:true,box:wire?.box?meshCorners(e,wire.box):null};
  const tr=frame(e);
  // Navigation and physics correct winding on both the source nodes
  // (already done in colliders.mesh) and a mirrored entity transform.
  const [x,y,z]=tr.axes,flip=dot(x,cross(y,z))<0;
  const loops=wire.triangles.map(t=>{
    const [a,b,c]=t.points.map(p=>world(tr,p));
    return flip?[a,c,b]:[a,b,c];
  });
  return {loops,faces:wire.triangles,sampled:wire.sampled};
}

export function faceInfo([a,b,c]){
  const n=cross(sub(b,a),sub(c,a));
  const size=len(n);
  if(!size)return {degenerate:true};
  const normal=mul(n,1/size);
  return {normal,slope:deg(Math.acos(Math.min(1,Math.abs(normal[1]))))};
}

const palette=['#67e7d2','#ffbf74','#98b6ff','#e698f2','#b4e179','#ec9494'];
export function drawSurface(g,geometry,color,active,focus){
  const c=g.ctx,{loops,faces,sampled}=geometry;
  const groups=new Map();
  if(focus)g.surface=geometry;
  for(const [index,points] of loops.entries()){
    const material=focus?faces[index].material:'';
    if(!groups.has(material))groups.set(material,new Path2D());
    const path=groups.get(material);
    const projected=points.map(g.lens.project);
    if(projected.every(Boolean)){
      path.moveTo(...projected[0]);path.lineTo(...projected[1]);path.lineTo(...projected[2]);path.closePath();
    }else{
      for(let i=0;i<3;i++){
        const edge=g.segment(points[i],points[(i+1)%3]);
        if(edge){path.moveTo(...edge[0]);path.lineTo(...edge[1]);}
      }
    }
  }
  let index=0;
  for(const [material,path] of groups){
    const tint=focus?palette[index++%palette.length]:color;
    c.save();
    if(focus){
      if(focus.material!=null&&material!==focus.material)c.globalAlpha*=.16;
      c.fillStyle=tint+'42';c.fill(path);
    }
    if(sampled)c.setLineDash([4*g.u,2*g.u]);
    if(active){
      c.lineWidth=3*g.u;c.strokeStyle='#09212788';c.stroke(path);
    }
    c.lineWidth=(active?1.45:1)*g.u;c.strokeStyle=tint;c.stroke(path);
    c.restore();
  }
  if(focus?.face!=null){
    const points=loops[focus.face];
    if(points)g.path(points.map(g.lens.project),'#ffffff',1.8,true,'#ffffff35');
  }
}

// Inspect both sides of the actual preview triangles, including mirrored
// or non-uniformly scaled ones. No physics query or simulation is issued.
export function surfaceAt(g,point,material){
  if(!g?.surface)return;
  const {lens,camera,surface:{loops,faces}}=g;
  const origin=lens.unproject(point,camera.near);
  const direction=unit(sub(lens.unproject(point,camera.far),origin));
  let best=(camera.far-camera.near)/dot(direction,lens.front),hit;
  for(const [i,[a,b,c]] of loops.entries()){
    if(material!=null&&material!==faces[i].material)continue;
    const ab=sub(b,a),ac=sub(c,a),p=cross(direction,ac),d=dot(ab,p);
    if(Math.abs(d)<1e-12)continue;
    const offset=sub(origin,a),u=dot(offset,p)/d;
    if(u<0||u>1)continue;
    const q=cross(offset,ab),v=dot(direction,q)/d;
    if(v<0||u+v>1)continue;
    const distance=dot(ac,q)/d;
    if(distance<0||distance>=best)continue;
    best=distance;
    hit={index:i,face:faces[i].face,material:faces[i].material,...faceInfo(loops[i])};
  }
  return hit;
}

export const modelLimit=8;
const faceLimit=2048,pageSize=512;

export class MeshWires{
  constructor(scene){this.scene=scene;}
  source(model){
    const s=this.scene.app.state;
    if(this.copy!==s.copy||this.stamp!==s.stamp){
      this.copy=s.copy;this.stamp=s.stamp;
      this.loaded=new Set();
      this.models=new Map(s.assets.filter(f=>f.type==='glb'||f.type==='gltf').map(f=>[f.path,{box:f.box,model:f.path}]));
    }
    return this.models.get(model);
  }
  request(model){
    const entry=this.source(model);
    if(!entry)return;
    this.loaded.delete(entry);
    this.loaded.add(entry);
    if(entry.promise)return entry;
    if(this.loaded.size>32){
      const oldest=this.loaded.values().next().value;
      this.loaded.delete(oldest);
      this.models.set(oldest.model,{model:oldest.model,box:oldest.box});
    }
    const {session,copy,stamp}=this.scene.app.state;
    entry.promise=api('ui',{v:1,op:'colliders.mesh',session,copy,args:{model,stamp,limit:pageSize,sample:true}})
      .then(result=>Object.assign(entry,result))
      .catch(e=>{
        entry.problem=e.message;
        entry.code=e.info?.code;
      }).finally(()=>{
        const {app}=this.scene;
        if(app.closed||app.state.copy!==copy||app.state.stamp!==stamp)return;
        this.scene.guides.draw();
        app.trial?.meshReady?.(model);
      });
    return entry;
  }
  collect(entities,hidden,selected){
    // Keep big levels responsive. Prefer the selection, use dashed
    // source bounds for overflow, and share one response per model.
    const wanted=new Set(selected),main=[],other=[];
    for(const [id,e] of Object.entries(entities)){
      if(e.body3d?.shape==='mesh'&&!hidden.has(id))(wanted.has(id)?main:other).push([id,meshModel(e)]);
    }
    const models=new Set(),wires=new Map();
    let remaining=faceLimit;
    for(const [id,model] of [...main,...other]){
      const entry=this.source(model);
      if(!entry){wires.set(id,{model,problem:'没有可预览的文件网格。'});continue;}
      if(remaining>0&&(models.has(model)||models.size<modelLimit)){
        models.add(model);
        this.request(model);
        if((entry.triangles?.length||0)<=remaining){
          wires.set(id,entry);
          remaining-=entry.triangles?.length||0;
          continue;
        }
      }
      wires.set(id,{model,box:entry.box});
    }
    return wires;
  }
  async ready(entities,hidden,selected){
    const wires=this.collect(entities,hidden,selected);
    await Promise.all([...new Set([...wires.values()].map(v=>v.promise).filter(Boolean))]);
    const list=this.collect(entities,hidden,selected);
    const rows=[];
    for(const [id,entry] of list){
      if(rows.length===32)break;
      const {model,total,triangles,sampled,problem}=entry;
      const mode=triangles?sampled?'sample':'faces':entry.box?'bounds':'origin';
      rows.push({id,model,mode,total,shown:triangles?.length||0,problem});
    }
    return rows.length?{meshCount:list.size,meshes:rows}:{};
  }
}
