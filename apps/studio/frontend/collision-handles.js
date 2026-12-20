// Drag in the body's unscaled axes. Freeze the lens and starting values
// for an entire gesture, including when snapping or changing symmetry.
import {$,clamp} from './ui.js';
import {add,sub,mul,dist,round,bodyFrame,inverseVec} from './geometry.js';
import {slide} from './staging.js';

const colors=['#ff858b','#91ed9b','#75b6ff'];
export function dimension(shape,size,i,value){
  const v=size.slice();
  if(shape==='sphere')return [value,value,value];
  if(shape==='capsule'&&i!==1)return [value,v[1],value];
  v[i]=value;
  return v;
}

export class BodyHandles{
  constructor(desk){
    this.desk=desk;
    const frame=desk.frame;
    frame.addEventListener('pointerdown',e=>this.start(e),true);
    frame.addEventListener('pointermove',e=>this.move(e),true);
    frame.addEventListener('pointerup',e=>this.stop(e),true);
    frame.addEventListener('pointercancel',e=>this.stop(e,true),true);
    frame.addEventListener('lostpointercapture',e=>this.stop(e,true),true);
    frame.addEventListener('wheel',e=>{
      if(this.drag){e.stopImmediatePropagation();e.preventDefault();}
    },{capture:true,passive:false});
  }
  draw(g,e){
    this.points=[];
    if(!e||this.desk.tab!=='shape')return;
    const {origin,axes}=bodyFrame(e),p=g.lens.project(origin),u=g.u;
    if(!p)return;
    const {shape,size}=e.body3d;
    this.guides=g;
    this.points.push({p,axes,anchor:origin});
    g.dot(p,6,'#fff','#24404d');
    g.dot(p,2,'#284f59');
    if(shape==='mesh')return;
    const tips=[];
    axes.forEach((a,i)=>{
      const span=shape==='sphere'||shape==='capsule'&&i===2?size[0]:size[i];
      for(const sign of [-1,1]){
        const dir=mul(a,sign),anchor=add(origin,mul(dir,span/2)),q=g.lens.project(anchor);
        if(q)tips.push({i,sign,p:q,axes,dir,anchor});
      }
    });
    tips.sort((a,b)=>g.lens.depth(a.anchor)-g.lens.depth(b.anchor));
    for(const tip of tips){
      if(this.points.some(h=>dist(tip.p,h.p)<14*u))continue;
      this.points.push(tip);
      const color=colors[tip.i];
      g.path([p,tip.p],color+'a6',1.05);
      g.dot(tip.p,5.4,tip.sign===1?color:'#142432',color);
      g.dot(tip.p,2.1,tip.sign===1?'#132537':color,color);
    }
  }
  pixel(e){
    const rect=this.desk.frame.getBoundingClientRect(),c=this.desk.after;
    return [(e.clientX-rect.left)*c.width/rect.width,(e.clientY-rect.top)*c.height/rect.height];
  }
  at(e){
    if(e.altKey||!this.points?.length||e.target.closest('#lightWipe'))return;
    const p=this.pixel(e);
    if(this.desk.frame.classList.contains('compare')&&p[0]<this.desk.after.width*$('#lightWipe input').value/100)return;
    return this.points.find(h=>dist(h.p,p)<9*this.guides.u);
  }
  start(e){
    const desk=this.desk,handle=this.at(e);
    if(e.button!==0||!e.isPrimary||!handle||desk.pending||desk.saving||desk.underCamera!==desk.camera||
        desk.notice.classList.contains('error')||!desk.single)return;
    e.preventDefault();e.stopImmediatePropagation();
    desk.frame.setPointerCapture(e.pointerId);
    this.drag={id:e.pointerId,lens:this.guides.lens,handle,anchor:handle.anchor,start:this.pixel(e),
      row:desk.primary,initial:desk.primary.draft,body:desk.values(desk.primary)};
  }
  stop(e,cancel=false){
    if(this.drag?.id!==e.pointerId)return;
    e.stopImmediatePropagation();
    if(cancel){
      this.drag.row.draft=this.drag.initial;
      this.desk.fields(this.desk.tab);
    }
    this.drag=null;
    this.desk.frame.style.cursor='';
  }
  move(e){
    const d=this.drag,desk=this.desk;
    if(!d){
      if(!e.buttons)desk.frame.style.cursor=this.at(e)?'move':'';
      return;
    }
    if(d.id!==e.pointerId)return;
    e.stopImmediatePropagation();
    const {lens,start,anchor,body,row,handle:{i,sign,axes}}=d,p=this.pixel(e);
    const snap=x=>e.ctrlKey?Math.round(x*20)/20:x;
    const patch={};
    if(i===undefined){
      const z=lens.depth(anchor);
      const shift=inverseVec(axes,sub(lens.unproject(p,z),lens.unproject(start,z)));
      patch.localOffset=round(add(body.localOffset,shift).map(snap));
    }else{
      const amount=slide(d,p);
      if(amount===null)return;
      const {size,shape}=body,symmetric=e.shiftKey||shape!=='box';
      const startSize=shape==='sphere'||shape==='capsule'&&i===2?size[0]:size[i];
      const min=shape==='capsule'&&i===1?size[0]+.001:.001;
      const max=shape==='capsule'&&i!==1?Math.max(.001,size[1]-.001):1e9;
      const value=clamp(snap(startSize+amount*(symmetric?2:1)),min,max);
      patch.size=round(dimension(shape,size,i,value));
      if(!symmetric){
        patch.localOffset=body.localOffset.slice();
        patch.localOffset[i]+=sign*(value-startSize)/2;
        patch.localOffset=round(patch.localOffset);
      }
    }
    row.draft=d.initial;
    desk.writeBody(row,patch);
    desk.fillValues();
    desk.schedule();
  }
}
