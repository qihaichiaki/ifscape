import {add,sub,mul,unit,len,dist,dot,pose,world,rotation,units,lens,distanceToLine,boxCorners,spriteCorners,rad} from './geometry.js';
import {bounds} from './staging.js';

const colors=['#ff747c','#74df8f','#62a6ff'];
const select='#65f1d4';
const edge='#0e1419c9';
const square=(p,r)=>[[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]];
const circle=(fn,n=64)=>Array.from({length:n},(_,i)=>fn(Math.cos(i*2*Math.PI/n),Math.sin(i*2*Math.PI/n)));

// Physics bodies are roots. Their offsets are in world axes and their
// dimensions are independent of visual scale in both physics backends.
export function colliderGeometry(entity,preview){
  const row=Array.isArray(preview)?preview.find(e=>e.id===entity.id):preview;
  const e=row?.id===entity.id?{...entity,...row}:entity,b=e.body2d||e.body3d;
  const origin=add(e.position,e.body2d?[...b.offset,0]:b.offset);
  const axes=rotation(e.body2d?[0,0,e.rotation[2]]:e.rotation);
  const point=p=>world({origin,axes},p);
  const s=mul(b.size,.5),r=s[0];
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
    const rim=y=>circle((x,z)=>point([x*r,y,z*r]));
    const arc=(axis,sign)=>Array.from({length:33},(_,i)=>{
      const a=i*Math.PI/32;
      const p=mul(axis,r*sign*Math.cos(a));
      p[1]=sign*(half+r*Math.sin(a));
      return point(p);
    });
    return {loops:[rim(half),rim(-half),...[units[0],units[2]].map(axis=>[...arc(axis,1),...arc(axis,-1)])]};
  }
  return {box:boxCorners([mul(s,-1),s]).map(point)};
}

export class Guides {
  constructor(scene){
    this.scene=scene;
    this.canvas=scene.player.overlay;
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
  line(a,b,color,width=1){
    if(!this.lens.flat){
      const {depth}=this.lens,near=this.camera.near+.0001,far=this.camera.far;
      const x=depth(a),y=depth(b);
      if(Math.max(x,y)<near||Math.min(x,y)>far)return;
      const at=d=>add(a,mul(sub(b,a),(d-x)/(y-x)));
      const a1=x<near?at(near):x>far?at(far):a;
      b=y<near?at(near):y>far?at(far):b;a=a1;
    }
    this.path([this.lens.project(a),this.lens.project(b)],color,width);
  }
  box(corners,color,width=1){
    for(let i=0;i<8;i++)for(const bit of [1,2,4])if(!(i&bit))this.line(corners[i],corners[i|bit],color,width);
  }
  dot(p,r,fill,stroke=edge){
    const c=this.ctx;if(!p)return;
    c.beginPath();c.arc(...p,r*this.u,0,Math.PI*2);
    c.fillStyle=fill;c.fill();c.strokeStyle=stroke;c.lineWidth=this.u;c.stroke();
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
  colliders(entities,hidden){
    for(const [k,e] of Object.entries(entities)){
      const b=e.body2d||e.body3d;
      if(!b||hidden.has(k))continue;
      const color=b.sensor?'#ffd880ec':'#8ff455ef';
      const {loops,box}=colliderGeometry(e,this.scene.preview);
      if(box)this.box(box,color,1.2);
      else for(const points of loops){
        const projected=points.map(this.lens.project);
        if(projected.some(p=>!p))points.forEach((p,i)=>this.line(p,points[(i+1)%points.length],color,1.2));
        else this.path(projected,color,1.3,true,e.body2d?color.slice(0,7)+'12':'');
      }
    }
  }
  lights(entities,hidden,active){
    const gold='#ffda86',u=this.u;
    const s=this.scene.app.state;
    const list=s.view.lightIcons?Object.values(entities):s.selectedIds.map(id=>entities[id]);
    for(const e of list){
      if(!e?.light||!e.visible||hidden.has(e.id))continue;
      const tr=pose(entities,e.id,this.scene.preview),p=this.lens.project(tr.origin);
      if(!p)continue;
      this.lamps.push({id:e.id,p});
      if(active===e.id){
        const {range,cone}=e.light;
        const [a,b,v]=tr.orientation;
        const at=cone?sub(tr.origin,mul(v,range)):tr.origin;
        const ring=(x,y,r)=>circle((c,s)=>add(at,mul(add(mul(x,c),mul(y,s)),r)));
        const rings=cone?[ring(a,b,range*Math.tan(rad(cone)))]:[ring(a,b,range),ring(b,v,range),ring(v,a,range)];
        for(const points of rings)points.forEach((q,i)=>{
          this.line(q,points[(i+1)%points.length],gold+'c0');
          if(cone&&i%16===0)this.line(tr.origin,q,gold+'98');
        });
      }
      this.dot(p,10,'#24212ad8',gold+'b5');
      this.dot(p,3.5,gold);
      for(let i=0;i<8;i++){
        const dir=[Math.cos(i*Math.PI/4)*u,Math.sin(i*Math.PI/4)*u];
        this.path([add(p,mul(dir,5.5)),add(p,mul(dir,7.5))],gold,1.3);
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
  draw(){
    const {canvas,ctx:c,scene}=this,{width:w,height:h}=canvas;
    c.clearRect(0,0,w,h);
    this.handles=[];this.lamps=[];this.pivot=null;
    const s=scene.app.state,player=scene.player;
    if(!s||!player.last||!canvas.clientWidth||s.view.mode==='game')return;
    this.u=w/canvas.clientWidth;
    this.width=w;this.height=h;
    this.camera=scene.camera();
    this.lens=lens(this.camera,w,h);
    const v=s.view,entities=player.last.entities,id=s.selection,e=entities[id];
    const hidden=new Set(scene.hidden());
    c.lineCap='round';c.lineJoin='round';
    if(v.grid)this.grid();
    if(v.frustum)this.boundary(player.last['camera'+s.dimension]);
    if(v.colliders)this.colliders(entities,hidden);
    if(v.axes&&canvas.clientWidth>290)this.axes();
    if(player.last.scene!==s.scene)return;
    if(scene.placement.active){scene.placement.guide(this);return;}
    if(!this.lens.flat)this.lights(entities,hidden,id);
    const group=s.selectedIds.length>1?bounds(scene,entities,s.selectedIds,scene.preview):null;
    if(group){
      for(const key of s.selectedIds){
        const obj=entities[key];
        if(!obj||hidden.has(key))continue;
        const b=scene.box(obj),poseNow=pose(entities,key,scene.preview);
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
    const tr=pose(entities,id,scene.preview),box=scene.box(e);
    if(!group&&e.sprite)this.path(spriteCorners(e.sprite).map(v=>this.lens.project(world(tr,v))),select,1.5,true,select+'12');
    else if(!group&&box)this.box(boxCorners(box).map(v=>world(tr,v)),select+'c4',1.1);
    const anchor=group?.center||scene.anchor(e,tr),pivot=this.lens.project(anchor);
    if(!pivot)return;
    this.pivot={pivot,tr,anchor,box};
    if(!scene.app.scenes.foreign&&s.tool!=='hand'&&s.document.values.entities[id]&&!scene.app.review.active)this.gizmo(s,anchor,pivot,tr);
    else this.dot(pivot,4,select);
  }
  gizmo(s,anchor,pivot,tr){
    const l=this.lens,u=this.u,tool=s.tool;
    const directions=s.view.space==='local'?tr.orientation:units;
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
      const all=tool==='scale'&&s.selectedIds.length>1;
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
  hit(p){
    if(!this.pivot)return null;
    if(this.scene.app.state.tool!=='rotate'&&dist(p,this.pivot.pivot)<=9*this.u)return {index:-1};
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
