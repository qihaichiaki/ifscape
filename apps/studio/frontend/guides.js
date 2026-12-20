import {add,sub,mul,unit,len,dist,dot,cross,pose,world,rotation,units,lens,distanceToLine,boxCorners,spriteCorners,rad,bodyFrame} from './geometry.js';
import {bounds,hasParts,selectionBounds} from './staging.js';
import {meshGeometry,meshModel,drawSurface,faceInfo} from './collision-mesh.js';
import {selectedJoints} from './joint-guides.js';

const colors=['#ff747c','#74df8f','#62a6ff'];
const select='#65f1d4';
const edge='#0e1419c9';
const square=(p,r)=>[[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]];
const circle=(fn,n=64)=>Array.from({length:n},(_,i)=>fn(Math.cos(i*2*Math.PI/n),Math.sin(i*2*Math.PI/n)));

// A and B are sphere centres. A zero-length segment is a sphere.
export function capsuleLoops(a,b,r,axis=dist(a,b)>1e-8?unit(sub(b,a)):units[1],side=null){
  const x=side||unit(cross(axis,Math.abs(axis[2])<.9?units[2]:units[0])),z=cross(x,axis);
  const rim=at=>circle((u,v)=>add(at,add(mul(x,u*r),mul(z,v*r))));
  const arc=(direction,sign)=>Array.from({length:33},(_,i)=>{
    const angle=i*Math.PI/32;
    return add(sign>0?b:a,add(mul(direction,r*sign*Math.cos(angle)),mul(axis,r*sign*Math.sin(angle))));
  });
  return [rim(b),rim(a),...[x,z].map(v=>[...arc(v,1),...arc(v,-1)])];
}

// Physics bodies are roots. Mesh geometry follows scale, while primitive
// dimensions and pivot offsets are always measured in metres.
export function colliderGeometry(entity,preview,wire){
  const row=Array.isArray(preview)?preview.find(e=>e.id===entity.id):preview;
  const e=row?.id===entity.id?{...entity,...row}:entity,b=e.body2d||e.body3d;
  if(b.shape==='mesh')return meshGeometry(e,wire);
  const {origin,axes}=e.body2d?{axes:rotation([0,0,e.rotation[2]]),origin:add(e.position,[...b.offset,0])}:bodyFrame(e);
  const point=p=>world({origin,axes},p);
  const s=mul(b.size||[1,1,1],.5),r=s[0];
  if(e.body2d){
    const ring=b.shape==='circle'?circle((x,y)=>point([x*r,y*r,0])):
      [[-1,-1],[1,-1],[1,1],[-1,1]].map(([x,y])=>point([x*r,y*s[1],0]));
    return {loops:[ring]};
  }
  if(b.shape==='sphere'){
    return {loops:[0,1,2].map(i=>
      circle((x,y)=>point(add(mul(units[i],x*r),mul(units[(i+1)%3],y*r)))))};
  }
  if(b.shape==='capsule'){
    const half=s[1]-r;
    return {loops:capsuleLoops(point([0,-half,0]),point([0,half,0]),r,axes[1],axes[0])};
  }
  return {box:boxCorners([mul(s,-1),s]).map(point)};
}

export class Guides {
  constructor(scene,canvas=scene.player.overlay){
    this.scene=scene;
    this.canvas=canvas;
    this.ctx=this.canvas.getContext('2d');
  }
  path(points,color,width=1,close=false,fill=''){
    if(!points.length||points.some(v=>!v))return;
    const c=this.ctx;
    c.beginPath();
    c.moveTo(...points[0]);
    for(const p of points.slice(1))c.lineTo(...p);
    if(close)c.closePath();
    if(fill){c.fillStyle=fill;c.fill();}
    if(width){c.lineWidth=width*this.u;c.strokeStyle=color;c.stroke();}
  }
  segment(a,b){
    if(!this.lens.flat){
      const {depth}=this.lens,near=this.camera.near+.0001,far=this.camera.far;
      const x=depth(a),y=depth(b);
      if(Math.max(x,y)<near||Math.min(x,y)>far)return;
      const at=d=>add(a,mul(sub(b,a),(d-x)/(y-x)));
      const a1=x<near?at(near):x>far?at(far):a;
      b=y<near?at(near):y>far?at(far):b;a=a1;
    }
    const p=this.lens.project(a),q=this.lens.project(b);
    if(p&&q)return [p,q];
  }
  line(a,b,color,width=1){
    const segment=this.segment(a,b);
    if(segment)this.path(segment,color,width);
  }
  box(corners,color,width=1){
    for(let i=0;i<8;i++)for(const bit of [1,2,4])if(!(i&bit))this.line(corners[i],corners[i|bit],color,width);
  }
  dot(p,r,fill,stroke=edge){
    const c=this.ctx;if(!p)return;
    c.beginPath();c.arc(...p,r*this.u,0,Math.PI*2);
    c.fillStyle=fill;c.fill();c.strokeStyle=stroke;c.lineWidth=this.u;c.stroke();
  }
  skeleton(nodes,skeleton,active){
    const points=skeleton.map(this.lens.project);
    for(const [i,[parent,,joint]] of nodes.entries())
      if(parent>=0)this.path([points[parent],points[i]],joint?'#8de0ffc9':'#c1d3ec69',joint?1.4:1);
    for(const [i,[parent,key,joint]] of nodes.entries()){
      if(parent===-2)continue;
      if(active&&key===active)this.dot(points[i],5,select);
      else this.dot(points[i],joint?2.8:2,key.startsWith('#')?'#676f7c':joint?'#e3f4ff':'#91a2b1');
    }
  }
  nearestBone(event,nodes,skeleton){
    if(!skeleton||!this.lens)return;
    const r=this.canvas.getBoundingClientRect(),scale=this.canvas.width/r.width;
    const pointer=[(event.clientX-r.left)*scale,(event.clientY-r.top)*scale];
    let distance=16*scale,best;
    for(const [index,point] of skeleton.entries()){
      if(nodes[index][0]===-2)continue;
      const q=this.lens.project(point);
      if(!q)continue;
      const d=dist(pointer,q);
      if(d<distance){distance=d;best=index;}
    }
    return best;
  }
  text(p,text,color){
    const c=this.ctx;
    c.font=`600 ${11*this.u}px 'Segoe UI',sans-serif`;c.textAlign='center';c.textBaseline='middle';
    c.lineWidth=this.u*2.5;c.strokeStyle=edge;c.strokeText(text,...p);
    c.fillStyle=color;c.fillText(text,...p);
  }
  grid(){
    const {camera,width:w,height:h,lens:l}=this;
    if(l.flat){
      const pitch=2**Math.round(Math.log2(60*this.u/camera.zoom)),gap=pitch*camera.zoom;
      const o=l.project([0,0,0]);
      for(let i=0;i<2;i++){
        const end=i?h:w,first=Math.ceil(-o[i]/gap);
        for(let k=first;k<first+end/gap+1;k++){
          const d=o[i]+k*gap;
          this.path(i?[[0,d],[w,d]]:[[d,0],[d,h]],!k?colors[1-i]+'8a':k%4?'#d4eeff25':'#d4eeff45',.8);
        }
      }
    }else{
      const [x,,z]=camera.target,step=10**Math.floor(Math.log10(l.pixel(camera.target)*100*this.u));
      const x0=Math.floor(x/step)*step,z0=Math.floor(z/step)*step,range=step*24;
      for(let i=-24;i<=24;i++){
        const xx=x0+i*step,zz=z0+i*step;
        const ink=i%5?'#afcfef29':'#ccedff48';
        this.line([xx,0,z0-range],[xx,0,z0+range],Math.abs(xx)<1e-6?colors[2]+'ad':ink,.85);
        this.line([x0-range,0,zz],[x0+range,0,zz],Math.abs(zz)<1e-6?colors[0]+'ad':ink,.85);
      }
    }
  }
  boundary(game){
    const w=this.width,h=this.height,player=lens(game,w,h);
    const quad=[[0,0],[w,0],[w,h],[0,h]];
    const c=this.ctx;
    c.setLineDash([6*this.u,4*this.u]);
    if(player.flat)this.path(quad.map(p=>this.lens.project(player.unproject(p))),'#ffd982',1.3,true);
    else {
      const far=Math.min(game.far,dist(game.eye,game.target));
      const points=[Math.max(game.near,far*.05),far].map(z=>quad.map(p=>player.unproject(p,z)));
      for(let i=0;i<4;i++){
        for(const v of points)this.line(v[i],v[(i+1)%4],'#f6cf71df',1.3);
        this.line(points[0][i],points[1][i],'#f6cf71cf');
      }
      if(!game.ortho)for(const p of points[0])this.line(game.eye,p,'#f6cf71');
    }
    c.setLineDash([]);
  }
  viewpoint(camera,u=1){
    this.width=this.canvas.width;this.height=this.canvas.height;
    this.camera=camera;this.u=u;
    this.lens=lens(camera,this.width,this.height);
  }
  colliders(entities,hidden,selected=[],preview=this.scene.preview){
    this.bodyCenters=[];
    const wires=this.scene.meshWires.collect(entities,hidden,selected);
    for(const [k,e] of Object.entries(entities)){
      const b=e.body2d||e.body3d;
      if(!b||hidden.has(k))continue;
      const active=e.body3d&&selected.includes(k);
      const color=b.sensor?(active?'#ffce73':'#ffd880c5'):(active?'#81ffe4':'#8ff455db');
      const geometry=colliderGeometry(e,preview,wires.get(k));
      const {loops,box,faces,envelope}=geometry,w=e.body2d?1.3:active?2.4:1.2;
      if(faces){
        drawSurface(this,geometry,color,active,this.focusMesh?.id===k?this.focusMesh:null);
      }else if(box){
        if(envelope)this.ctx.setLineDash([6*this.u,4*this.u]);
        this.box(box,color,w);
        if(envelope)this.ctx.setLineDash([]);
      }
      else for(const points of loops){
        const projected=points.map(this.lens.project);
        if(projected.some(p=>!p))points.forEach((p,i)=>this.line(p,points[(i+1)%points.length],color,w));
        else this.path(projected,color,w,true,e.body2d?color.slice(0,7)+'12':'');
      }
      if(e.body3d&&!this.lens.flat){
        const edit=preview?.find?.(v=>v.id===k);
        const center=bodyFrame(edit?{...e,...edit}:e).origin,p=this.lens.project(center);
        if(!p)continue;
        this.bodyCenters.push({id:k,p,center});
        if(!e.mesh||active)this.dot(p,active?4:3,color);
      }
    }
  }
  // Deliberately test the displayed wire, not the interior of a large
  // trigger or floor. Only pay for this projection on a pointer press.
  colliderAt(point,entities,hidden){
    if(this.lens.flat)return;
    let best=6*this.u,depth=Infinity,hit;
    const wires=this.scene.meshWires.collect(entities,hidden,this.scene.app.state.selectedIds);
    for(const [id,e] of Object.entries(entities)){
      if(!e.body3d||hidden.has(id))continue;
      const center=bodyFrame(e).origin,p=this.lens.project(center);
      let d=!e.mesh&&p?dist(point,p):Infinity,nearest;
      const edge=(a,b,face)=>{
        const s=this.segment(a,b);
        const distance=s?distanceToLine(point,...s):Infinity;
        if(distance<d){d=distance;nearest=face;}
      };
      const {loops,box,faces,envelope}=colliderGeometry(e,null,wires.get(id));
      if(box){
        for(let i=0;i<8;i++)for(const bit of [1,2,4])if(!(i&bit))edge(box[i],box[i|bit]);
      }else loops.forEach((loop,j)=>loop.forEach((q,i)=>edge(q,loop[(i+1)%loop.length],j)));
      if(d>best)continue;
      const z=this.lens.depth(center);
      if(d<best||z<depth){
        hit={id,center,body3d:e.body3d,kind:'collider'};
        if(faces&&nearest!=null){
          const {face,material}=faces[nearest];
          Object.assign(hit,{model:meshModel(e),sourceFace:face,material,...faceInfo(loops[nearest])});
        }
        if(envelope)hit.approximate=true;
        best=d;depth=z;
      }
    }
    return hit;
  }
  volume(tr,e){
    const {origin,axes}=tr,u=this.u;
    if(e.probe){
      const half=mul(e.probe.size||[10,10,10],.5),fade=e.probe.fade??1;
      const box=(v,ink)=>this.box(boxCorners([mul(v,-1),v]).map(q=>world(tr,q)),ink,1.25);
      box(half,'#75c7ffdf');
      // The renderer normalizes the columns of the world matrix. The
      // blend distance is in metres, even on non-uniformly scaled rooms.
      const full=half.map((v,i)=>v-fade/len(axes[i]));
      if(fade>0&&full.every(v=>v>0)){
        this.ctx.setLineDash([5*u,4*u]);
        box(full,'#a4eaffae');
        this.ctx.setLineDash([]);
      }
      this.line(origin,world(tr,[0,0,-half[2]]),'#c2f5ffbb',1.5);
    }
    if(!e.light)return;
    const {range=8,cone=0,softness=.3}=e.light;
    const gold='#ffda86';
    const loop=(points,ink)=>points.forEach((q,i)=>this.line(q,points[(i+1)%points.length],ink));
    if(!cone){
      for(let i=0;i<3;i++)loop(circle((c,s)=>
        add(origin,mul(add(mul(units[i],c),mul(units[(i+1)%3],s)),range))),gold+'c0');
      return;
    }
    // Match the projector's local -Z, normalized even under a scaled parent.
    // Inverse-square light cuts off on a sphere, not on the far plane.
    const axis=unit(mul(axes[2],-1)),right=unit(cross(axis,axes[1])),up=cross(right,axis);
    const point=(dir,angle)=>add(origin,mul(add(mul(axis,Math.cos(angle)),mul(dir,Math.sin(angle))),range));
    const rim=half=>circle((c,s)=>point(add(mul(right,c),mul(up,s)),rad(half)));
    const outer=rim(cone);
    loop(outer,gold+'df');
    for(const dir of [right,up]){
      for(const sign of [-1,1])this.line(origin,point(dir,rad(cone)*sign),gold+'c0');
      let last=point(dir,-rad(cone));
      for(let i=1;i<=24;i++){
        const next=point(dir,rad(cone)*(i/12-1));
        this.line(last,next,gold+'84');last=next;
      }
    }
    if(softness>0&&softness<1){
      this.ctx.setLineDash([4*u,4*u]);
      loop(rim(cone*(1-softness)),gold+'99');
      this.ctx.setLineDash([]);
    }
    const top=outer[16],center=add(origin,mul(axis,range*Math.cos(rad(cone))));
    this.line(center,top,'#ffeeb5cc',1.5);
    this.dot(this.lens.project(top),3,gold);
  }
  previewVolume(camera,tr,entity){
    const {width,height}=this.canvas;
    this.camera=camera;
    this.lens=lens(camera,width,height);
    this.u=width/(this.canvas.clientWidth||width);
    this.ctx.clearRect(0,0,width,height);
    this.volume(tr,entity);
    this.dot(this.lens.project(tr.origin),4,entity.probe?'#75c7ff':'#ffda86');
  }
  lights(entities,hidden,active,preview){
    const gold='#ffda86',u=this.u;
    const s=this.scene.app.state;
    const list=s.view.lightIcons?Object.values(entities):s.selectedIds.map(id=>entities[id]);
    for(const e of list){
      if(!(e?.light||e?.probe)||!e.visible||hidden.has(e.id))continue;
      const tr=pose(entities,e.id,preview),p=this.lens.project(tr.origin);
      if(active===e.id)this.volume(tr,e);
      if(!p)continue;
      this.lamps.push({id:e.id,p});
      if(e.probe){
        this.path(square(p,u*8),'#9ddaff',1.5,true,'#112137db');
        this.dot(p,4,e.light?gold:'#75c7ff');
      }else{
        this.dot(p,10,'#24212ad8',gold+'b5');
        this.dot(p,3.5,gold);
        for(let i=0;i<8;i++){
          const dir=[Math.cos(i*Math.PI/4)*u,Math.sin(i*Math.PI/4)*u];
          this.path([add(p,mul(dir,5.5)),add(p,mul(dir,7.5))],gold,1.3);
        }
      }
    }
  }
  lampAt(point){return this.lamps.find(row=>dist(row.p,point)<=11*this.u);}
  axes(){
    const l=this.lens,u=this.u,o=[this.width-u*46,46*u];
    this.dot(o,32,'#1219229c','#c7e8ff30');
    const tips=units.map((v,i)=>({i,z:dot(v,l.front),p:[dot(v,l.right),-dot(v,l.up)]}));
    for(const {i,p} of tips.sort((a,b)=>b.z-a.z)){
      if(l.flat&&i===2)continue;
      const step=mul(p,22*u);
      this.path([sub(o,mul(step,.65)),o],colors[i]+'73',1.5);
      this.path([o,add(o,step)],colors[i],2);
      this.text(add(o,step),'XYZ'[i],colors[i]);
    }
  }
  snapshot(){
    const scene=this.scene;
    const drag=scene.drag?.kind==='moveXZ'?scene.drag:scene.overhead?.drag?.box;
    // Each pointer move replaces preview and delta, but mutates the grip.
    return {camera:scene.camera(),preview:scene.preview||null,drag:drag&&{...drag}};
  }
  clearTarget(){
    cancelAnimationFrame(this.targetFrame);
    this.targetFrame=null;
    if(this.target)this.target.canvas.hidden=true;
  }
  // A pending cursor position is not a rendered frame or a new pick target.
  // Keep the regular guides with the pixels they describe. This separate
  // layer only visits the selected objects, at most once per display frame.
  trackTarget(){
    if(this.targetFrame)return;
    const {scene}=this;
    if(!scene.gesture()||!scene.preview)return;
    this.targetFrame=requestAnimationFrame(()=>{
      this.targetFrame=null;
      const {canvas}=this,{preview,player}=scene,d=scene.gesture();
      if(!d||!preview||!this.camera||!canvas.clientWidth||player.last?.scene!==scene.app.state.scene||
         JSON.stringify(this.camera)!==JSON.stringify(scene.camera()))return this.clearTarget();
      const g=this.target??=new Guides(scene,document.getElementById('dragTarget'));
      const {ctx:c,canvas:layer}=g,entities=player.last.entities;
      if(layer.width!==canvas.width)layer.width=canvas.width;
      if(layer.height!==canvas.height)layer.height=canvas.height;
      g.viewpoint(this.camera,canvas.width/canvas.clientWidth);
      c.clearRect(0,0,layer.width,layer.height);
      if(!d.targetIds){
        const ids=d.entries.map(e=>e.id);
        d.targetIds=selectionBounds(scene,entities,ids).slice(0,64);
      }
      const ink='#ffe195';
      c.setLineDash([5*g.u,3*g.u]);
      for(const id of d.targetIds){
        const row=entities[id];
        if(!row)continue;
        const tr=pose(entities,id,preview),box=scene.box(row);
        if(box)g.box(boxCorners(box).map(v=>world(tr,v)),ink,1.5);
        else if(row.sprite)g.path(spriteCorners(row.sprite).map(v=>g.lens.project(world(tr,v))),ink,1.5,true);
        else g.dot(g.lens.project(scene.anchor(row,tr)),4,ink);
      }
      c.setLineDash([]);
      if(d.delta){
        const to=add(d.anchor,d.delta),p=g.lens.project(to);
        g.line(d.anchor,to,edge,3);
        g.line(d.anchor,to,ink,1.3);
        g.dot(p,5,ink);
      }
      layer.hidden=false;
    });
  }
  draw(frame){
    const {canvas,ctx:c,scene}=this,{width:w,height:h}=canvas;
    c.clearRect(0,0,w,h);
    this.handles=[];this.lamps=[];this.bodyCenters=[];this.pivot=null;
    const s=scene.app.state,player=scene.player;
    if(!s||!player.last||!canvas.clientWidth||s.view.mode==='game')return;
    const {camera,preview,drag}=frame||this.snapshot();
    this.viewpoint(camera,w/canvas.clientWidth);
    const v=s.view,entities=player.last.entities,id=drag?.id??s.selection,e=entities[id];
    const ids=drag?.ids||s.selectedIds;
    const hidden=new Set(scene.hidden());
    c.lineCap='round';c.lineJoin='round';
    if(v.grid)this.grid();
    if(v.frustum)this.boundary(player.last['camera'+s.dimension]);
    if(v.colliders)this.colliders(entities,hidden,s.selectedIds,preview);
    else if(!this.lens.flat){
      const volumes=s.selectedIds.filter(k=>entities[k]?.body3d&&!entities[k].mesh);
      if(volumes.length)this.colliders(Object.fromEntries(volumes.map(k=>[k,entities[k]])),hidden,volumes,preview);
    }
    if(v.axes&&canvas.clientWidth>290)this.axes();
    if(player.last.scene!==s.scene)return;
    if(scene.placement.active){scene.placement.guide(this);return;}
    if(!this.lens.flat&&v.colliders&&!preview)selectedJoints(this,s,player.last,hidden);
    if(!this.lens.flat)this.lights(entities,hidden,id,preview);
    const many=ids.length>1;
    const group=many||!this.lens.flat&&hasParts(scene,id)?bounds(scene,entities,ids,preview):null;
    if(group){
      for(const key of ids){
        const obj=entities[key];
        if(!obj||hidden.has(key))continue;
        const b=scene.box(obj),poseNow=pose(entities,key,preview);
        const ink=key===id?'#ffdb86':select;
        if(b)this.box(boxCorners(b).map(q=>world(poseNow,q)),ink+'d4',1.2);
        this.dot(this.lens.project(poseNow.origin),3.5,ink);
      }
      c.setLineDash([5*this.u,4*this.u]);
      this.box(boxCorners([group.lo,group.hi]),'#f5fcff99');
      c.setLineDash([]);
    }
    if(scene.drag?.kind==='marquee'){
      const {start:[x,y],p:[a,b],subtract}=scene.drag,ink=subtract?'#ffb58d':select;
      this.path([[x,y],[a,y],[a,b],[x,b]],ink,1.3,true,ink+'26');
      const caption=(a>x?'按中心':'按相交')+(subtract?'移出':'加入');
      this.text([(x+a)/2,Math.max(13*this.u,Math.min(y,b)-11*this.u)],caption,ink);
      return;
    }
    if(!e||hidden.has(id))return;
    const tr=pose(entities,id,preview),box=scene.box(e);
    if(!group&&e.sprite)this.path(spriteCorners(e.sprite).map(v=>this.lens.project(world(tr,v))),select,1.5,true,select+'12');
    else if(!group&&box&&(!e.probe||e.mesh))this.box(boxCorners(box).map(v=>world(tr,v)),select+'c4',1.1);
    if(s.tool==='moveXZ'||drag){
      if(drag?.delta)this.dragPath(drag);
      return;
    }
    const anchor=many&&group?group.center:scene.anchor(e,tr),pivot=this.lens.project(anchor);
    if(!pivot)return;
    this.pivot={pivot,tr,anchor,box};
    if(!scene.app.scenes.foreign&&s.tool!=='hand'&&s.document.values.entities[id]&&!scene.app.review.active){
      this.gizmo(s.tool,anchor,pivot,s.view.space==='local'?tr.orientation:units,s.selectedIds.length>1);
    }
    else this.dot(pivot,4,select);
  }
  dragPath({anchor,foot,delta}){
    // Trace along the base of the selection, which can be far above Y=0.
    // The dashed drops show the actual grip without covering it with handles.
    const base=[anchor[0],foot??anchor[1],anchor[2]],next=add(base,delta);
    const old='#ffd280',now=select,u=this.u,c=this.ctx;
    this.line(base,next,edge,4);
    this.line(base,next,now,2);
    for(const [p,q,ink] of [[base,anchor,old],[next,add(anchor,delta),now]]){
      const radius=this.lens.pixel(p)*u*13;
      const ring=circle((x,z)=>this.lens.project(add(p,[x*radius,0,z*radius])),28);
      this.path(ring,edge,3,true);
      this.path(ring,ink,1.3,true,ink+'47');
      c.setLineDash([4*u,4*u]);
      this.line(p,q,edge,3);this.line(p,q,ink,1.2);
      c.setLineDash([]);
      this.dot(this.lens.project(q),4.5,ink);
    }
  }
  gizmo(tool,anchor,pivot,directions,group=false){
    const l=this.lens,u=this.u;
    const size=l.pixel(anchor)*u;
    const axisColor=i=>i===this.hover?'#ffdc78':colors[i];
    if(tool==='rotate'){
      for(const i of (l.flat?[2]:[0,1,2])){
        const a=directions[(i+1)%3],b=directions[(i+2)%3];
        const ring=circle((x,y)=>l.project(add(anchor,mul(add(mul(a,x),mul(b,y)),54*size))));
        this.path(ring,edge,4,true);this.path(ring,axisColor(i),2,true);
        if(ring.every(Boolean))this.handles.push({index:i,dir:directions[i],points:[...ring,ring[0]]});
      }
    }else {
      if(!l.flat&&tool==='move'){
        const facing=unit(sub(anchor,this.camera.eye));
        for(let i=0;i<3;i++){
          if(Math.abs(dot(directions[i],this.camera.ortho?l.front:facing))<.2)continue;
          const a=directions[(i+1)%3],b=directions[(i+2)%3];
          const points=[[15,15],[33,15],[33,33],[15,33]].map(([x,y])=>
            l.project(add(anchor,mul(add(mul(a,x),mul(b,y)),size))));
          if(!points.every(Boolean))continue;
          const ink=this.hover===3+i?'#ffcf60':colors[i];
          this.path(points,edge,2.6,true);
          this.path(points,ink,1.1,true,ink+(this.hover===3+i?'bd':'6b'));
          this.handles.push({index:3+i,dir:directions[i],plane:[a,b],points});
        }
      }
      const all=tool==='scale'&&group;
      for(const i of (all?[]:l.flat?[0,1]:[0,1,2])){
        const dir=directions[i];
        let tip=l.project(add(anchor,mul(dir,76*size)));
        if(!tip)continue;
        const fallback=dist(tip,pivot)<25*u;
        if(fallback)tip=add(pivot,mul([-.68,.68],55*u*Math.sign(-dot(dir,l.front)||1)));
        const v=unit(sub(tip,pivot)),side=[v[1],-v[0]],p=sub(tip,mul(v,11*u));
        this.path([pivot,tip],edge,4);this.path([pivot,tip],axisColor(i),2);
        this.path(tool==='move'?[tip,add(p,mul(side,5*u)),sub(p,mul(side,5*u))]:square(tip,5*u),edge,.7,true,axisColor(i));
        this.handles.push({index:i,dir,points:[pivot,tip],fallback});
      }
      const handle=tool==='move'?'#f1f8ff':'#f5db82';
      this.path(square(pivot,(all?9:6)*u),edge,1.2,true,this.hover===-1?'#ffcf60':handle);
    }
  }
  hit(p,tool=this.scene.app.state.tool){
    if(!this.pivot||tool==='moveXZ')return null;
    if(tool!=='rotate'&&dist(p,this.pivot.pivot)<=9*this.u)return {index:-1};
    let min=8*this.u,found=null;
    for(const handle of this.handles){
      const pts=handle.points;
      if(handle.plane){
        const sides=pts.map((a,i)=>{
          const b=pts[(i+1)%4];
          return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]);
        });
        if(sides.every(n=>n>=0)||sides.every(n=>n<=0))return handle;
        continue;
      }
      for(let i=1;i<pts.length;i++){
        const d=distanceToLine(p,pts[i-1],pts[i]);
        if(d<min){min=d;found=handle;}
      }
    }
    return found;
  }
}
