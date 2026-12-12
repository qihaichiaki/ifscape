import {add,sub,mul,unit,len,dist,dot,midpoint,pose,world,units,lens,distanceToLine,boxCorners,spriteCorners} from './geometry.js';

const colors=['#ff747c','#74df8f','#62a6ff'];
const select='#65f1d4';
const edge='#0e1419c9';
const square=(p,r)=>[[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]];
const circle=(fn,n=64)=>Array.from({length:n},(_,i)=>fn(Math.cos(i*2*Math.PI/n),Math.sin(i*2*Math.PI/n)));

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
  colliders(entities){
    for(const [k,e] of Object.entries(entities)){
      const b=e.body2d||e.body3d;
      if(!b||this.scene.hidden().includes(k))continue;
      const tr=pose(entities,k,this.scene.preview);
      const color=b.sensor?'#ffd880ec':'#8ff455ef',s=mul(b.size,.5);
      const point=p=>world(tr,add([...b.offset,0].slice(0,3),[...p,0].slice(0,3)));
      if(e.body2d){
        const points=b.shape==='circle'?circle((x,y)=>point([x*s[0],y*s[0]])):
          [[-1,-1],[1,-1],[1,1],[-1,1]].map(v=>point(v.map((x,i)=>x*s[i])));
        this.path(points.map(this.lens.project),color,1.4,true,color.slice(0,7)+'12');
      }else if(b.shape==='sphere'){
        for(const i of [0,1,2]){
          const points=circle((x,y)=>point(add(mul(units[i],x*s[0]),mul(units[(i+1)%3],y*s[0]))));
          this.path(points.map(this.lens.project),color,1.2,true);
        }
      }else this.box(boxCorners([mul(s,-1),s]).map(point),color,1.2);
    }
  }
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
    this.handles=[];this.pivot=null;
    const s=scene.app.state,player=scene.player;
    if(!s||!player.last||!canvas.clientWidth||s.view.mode==='game')return;
    this.u=w/canvas.clientWidth;
    this.width=w;this.height=h;
    this.camera=scene.camera();
    this.lens=lens(this.camera,w,h);
    const v=s.view,entities=player.last.entities,id=s.selection,e=entities[id];
    c.lineCap='round';c.lineJoin='round';
    if(v.grid)this.grid();
    if(v.frustum)this.boundary(player.last['camera'+s.dimension]);
    if(v.colliders)this.colliders(entities);
    if(v.axes&&canvas.clientWidth>290)this.axes();
    if(!e||scene.hidden().includes(id))return;
    const tr=pose(entities,id,scene.preview),box=scene.box(e);
    if(e.sprite)this.path(spriteCorners(e.sprite).map(v=>this.lens.project(world(tr,v))),select,1.5,true,select+'12');
    else if(box)this.box(boxCorners(box).map(v=>world(tr,v)),select+'c4',1.1);
    const anchor=scene.anchor(e,tr),pivot=this.lens.project(anchor);
    if(!pivot)return;
    this.pivot={pivot,tr,anchor,box};
    if(s.tool!=='hand'&&s.document.values.entities[id])this.gizmo(s,anchor,pivot,tr);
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
      for(const i of (l.flat?[0,1]:[0,1,2])){
        const dir=directions[i];
        let tip=l.project(add(anchor,mul(dir,76*size)));
        if(!tip)continue;
        if(dist(tip,pivot)<25*u)tip=add(pivot,mul([-.68,.68],55*u*Math.sign(-dot(dir,l.front)||1)));
        const v=unit(sub(tip,pivot)),side=[v[1],-v[0]],p=sub(tip,mul(v,11*u));
        this.path([pivot,tip],edge,4);this.path([pivot,tip],axisColor(i),2);
        this.path(tool==='move'?[tip,add(p,mul(side,5*u)),sub(p,mul(side,5*u))]:square(tip,5*u),edge,.7,true,axisColor(i));
        this.handles.push({index:i,dir,points:[pivot,tip]});
      }
      const handle=tool==='move'?'#f1f8ff':'#f5db82';
      this.path(square(pivot,6*u),edge,1.2,true,this.hover===-1?'#ffcf60':handle);
    }
  }
  hit(p){
    if(!this.pivot)return null;
    if(this.scene.app.state.tool!=='rotate'&&dist(p,this.pivot.pivot)<=9*this.u)return {index:-1};
    let min=8*this.u,found=null;
    for(const handle of this.handles){
      const pts=handle.points;
      for(let i=1;i<pts.length;i++){
        const d=distanceToLine(p,pts[i-1],pts[i]);
        if(d<min){min=d;found=handle;}
      }
    }
    return found;
  }
}
