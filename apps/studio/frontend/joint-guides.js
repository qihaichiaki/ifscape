// Draw in the same camera and metre space as the collision guides.
import {add,sub,mul,len,dot,unit,rad,cross,rotate,bodyFrame,round} from './geometry.js';
import {num} from './ui.js';

export const types={fixed:'固定',ball:'球窝',hinge:'铰链',slider:'滑轨'};
export const axial=type=>type==='hinge'||type==='slider';
const mint='#69f8d1',gold='#ffcf77',blue='#83c5ff';

// Keep depth and lens fixed throughout a drag. No physics samples or
// validation round trips are needed until the pointer is released.
export function anchorHandle(desk){
  const button=document.createElement('button');
  button.id='jointHandle';
  button.title='拖动锚点 · Ctrl 吸附 5 cm · 方向键微调 1 cm';
  button.setAttribute('aria-label','在取景平面拖动锚点');
  button.hidden=true;
  desk.frame.append(button);
  let lens,drag;
  function set(value){
    desk.row.anchor=round(value);
    desk.row.anchor.forEach((v,i)=>{
      const input=desk.panel.querySelector('[data-joint="anchor.'+i+'"]');
      if(input)input.value=v;
    });
    desk.schedule();
  }
  button.onpointerdown=e=>{
    if(e.button||e.altKey||e.shiftKey||!e.isPrimary||!lens||desk.saving||desk.stale())return;
    e.preventDefault();
    e.stopPropagation();
    button.focus({preventScroll:true});
    button.setPointerCapture(e.pointerId);
    const point=desk.row.anchor,unit=lens.pixel(point)*desk.after.width/desk.frame.clientWidth;
    drag={point,unit,x:e.clientX,y:e.clientY,lens,id:e.pointerId};
    desk.dragging=true;
    desk.apply.disabled=true;
  };
  button.onpointermove=e=>{
    if(!drag||!button.hasPointerCapture(e.pointerId))return;
    const {point,unit,x,y,lens}=drag;
    const delta=add(mul(lens.right,(e.clientX-x)*unit),mul(lens.up,(y-e.clientY)*unit));
    const next=add(point,delta);
    set(e.ctrlKey?next.map(v=>Math.round(v*20)/20):next);
  };
  button.onpointercancel=()=>{if(drag)set(drag.point);};
  button.onlostpointercapture=()=>{
    if(!drag)return;
    desk.dragging=false;drag=null;desk.schedule();
  };
  button.onkeydown=e=>{
    if(e.key==='Escape'&&drag){
      e.preventDefault();e.stopPropagation();
      const {point,id}=drag;
      if(button.hasPointerCapture(id))button.releasePointerCapture(id);
      desk.dragging=false;drag=null;set(point);return;
    }
    if(!lens||desk.saving||desk.stale()||drag||!e.key.startsWith('Arrow'))return;
    e.preventDefault();e.stopPropagation();
    const axis=e.key==='ArrowUp'||e.key==='ArrowDown'?lens.up:lens.right;
    const sign=e.key==='ArrowLeft'||e.key==='ArrowDown'?-1:1;
    set(add(desk.row.anchor,mul(axis,sign*(e.shiftKey ? .1 : .01))));
  };
  return g=>{
    lens=g.lens;
    const p=lens.project(desk.row.anchor);
    button.hidden=!drag&&(!p||desk.follow||desk.removing||desk.tab!=='link'||desk.frame.classList.contains('compare')||
      p[0]<0||p[0]>g.width||p[1]<0||p[1]>g.height);
    if(!button.hidden&&p){
      button.style.left=(p[0]/g.width*100)+'%';
      button.style.top=(p[1]/g.height*100)+'%';
    }
  };
}

export function drawJoint(g,joint,entities,{labels=false,id='',live=false}={}){
  const a=entities[joint.a],b=entities[joint.b];
  if(!a?.body3d||!b?.body3d)return;
  const p=live&&joint.worldAnchor||joint.anchor;
  const q=live&&joint.worldAnchorB||p;
  const dir=unit(live&&joint.worldAxis||joint.axis||[0,1,0]);
  const ca=bodyFrame(a).origin,cb=bodyFrame(b).origin;
  const {ctx:c,lens:l,u}=g,screen=l.project(p);
  const ink=joint.broken?'#ff867b':joint.enabled===false?'#acb7c4':mint;
  const notes=[];
  const label=(point,value,color,offset=-15)=>{
    const xy=l.project(point);
    if(xy)notes.push([add(xy,[0,offset*u]),value,color]);
  };
  c.save();
  c.lineCap='round';
  c.setLineDash([4*u,4*u]);
  g.line(ca,p,blue,1.6);
  g.line(q,cb,gold,1.6);
  c.setLineDash([]);
  if(labels){
    label(ca,'A · '+joint.a,blue,joint.type==='slider'?17:-16);
    label(cb,'B · '+joint.b,gold);
    g.dot(l.project(ca),3,blue);
    g.dot(l.project(cb),3,gold);
  }
  const radius=Math.max(.01,Math.abs(l.pixel(p))*u*(labels?84:55));
  const at=d=>add(p,mul(dir,d));
  if(joint.type==='slider'){
    const [lo,hi]=joint.limits||[-radius,radius];
    const start=at(lo),end=at(hi);
    g.line(start,end,'#0a1826b0',6);
    g.line(start,end,ink,2.7);
    const right=unit(cross(dir,Math.abs(dot(dir,l.front))>.97?l.up:l.front));
    if(joint.limits){
      const tick=mul(right,.12*radius);
      for(const point of [start,end])g.line(sub(point,tick),add(point,tick),ink,2.5);
      if(labels){label(start,num(lo)+' m',ink,16);label(end,(hi>0?'+':'')+num(hi)+' m',ink,16);}
    }
    if(live)g.dot(l.project(q),4.5,gold);
  }else if(joint.type==='hinge'){
    g.line(at(-radius),at(radius),'#0a1826a0',5);
    g.line(at(-radius),at(radius),ink,2.2);
    g.dot(l.project(at(radius)),3.5,ink);
    const arm=sub(cb,p),flat=sub(arm,mul(dir,dot(dir,arm)));
    const axis=len(flat)>1e-6?unit(flat):unit(cross(dir,Math.abs(dir[1])<.95?[0,1,0]:[1,0,0]));
    const angle=live&&joint.angle||0;
    const tip=degrees=>add(p,mul(rotate(axis,dir,rad(degrees-angle)),radius*.8));
    const [lo,hi]=joint.limits||[-180,180],steps=Math.ceil((hi-lo)/6);
    let last=tip(lo);
    for(let i=1;i<=steps;i++){
      const next=tip(lo+(hi-lo)*i/steps);g.line(last,next,ink,2);last=next;
    }
    if(joint.limits){
      for(const d of [lo,hi]){g.line(p,tip(d),ink,1);g.dot(l.project(tip(d)),2,ink);}
      if(labels){label(tip(lo),num(lo)+'°',ink,16);label(tip(hi),num(hi)+'°',ink,-16);}
    }
    g.line(p,tip(angle),gold,2.6);
  }
  if(screen){
    g.dot(screen,6,'#11202d',ink);
    g.dot(screen,2.5,ink);
    if(id)label(p,id,ink,-21);
  }
  // Draw annotations last so an axis or a highly foreshortened arc cannot
  // pass through the displayed endpoint name or travel limit.
  const boxes=[];
  c.font=`600 ${11*u}px 'Segoe UI',sans-serif`;
  for(const [point,text,color] of notes){
    const w=c.measureText(text).width+10*u,h=17*u;
    const left=point[0]-w*.5;
    let top=point[1]-h*.5;
    for(const [x,y,width] of boxes){
      if(left<x+width&&left+w>x&&Math.abs(top-y)<h)top=y+h+2*u;
    }
    boxes.push([left,top,w]);
    c.fillStyle='#11202de0';c.fillRect(left,top,w,h);
    g.text([point[0],top+h*.5],text,color);
  }
  c.restore();
}

export function selectedJoints(g,state,snapshot,hidden){
  if(!snapshot.joints3d||!state.selectedIds.length)return {};
  const selected=new Set(state.selectedIds);
  let jointCount=0;
  const joints=[];
  for(const [id,row] of Object.entries(snapshot.joints3d)){
    if(!selected.has(row.a)&&!selected.has(row.b)||hidden.has(row.a)||hidden.has(row.b))continue;
    if(++jointCount>12)continue;
    drawJoint(g,row,snapshot.entities,{id,live:true});
    const point=g.lens.project(row.worldAnchor||row.anchor);
    joints.push({id,point:point?.map(Math.floor)??null});
  }
  return jointCount?{jointCount,joints}:{};
}
