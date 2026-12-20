import {$,clamp,num} from './ui.js';
import {add,sub,dist,lens} from './geometry.js';
import {Guides} from './guides.js';
import {socketAxes} from './motion-prop.js';

export const colors=['#6eebcd','#ffbf64'];
export const letter=i=>i===0?'A':'B';
const ink='#0c101daf';

export class MotionView{
  constructor(trial){
    this.trial=trial;
    const canvas=document.createElement('canvas');
    canvas.id='motionOverlay';
    canvas.width=trial.after.width;canvas.height=trial.after.height;
    trial.after.after(canvas);
    this.g=new Guides(trial.player.observer,canvas);
    this.plot=$('#motionPlot');
    const move=e=>{
      const r=this.plot.getBoundingClientRect();
      const k=clamp((e.clientX-r.left-8)/Math.max(1,r.width-16),0,1);
      trial.clock(Math.round(k*trial.end));
    };
    this.plot.onpointerdown=e=>{
      if(e.button!==0||!e.isPrimary)return;
      e.preventDefault();trial.stopClock();
      this.plot.setPointerCapture(e.pointerId);
      move(e);
    };
    this.plot.onpointermove=e=>{if(this.plot.hasPointerCapture(e.pointerId))move(e);};
    this.plot.onlostpointercapture=()=>trial.schedule();
    this.watch=new ResizeObserver(()=>{if(trial.lastPose)this.draw(trial.lastPose);});
    this.watch.observe(trial.frame);
    this.watch.observe(this.plot);
  }
  close(){this.watch.disconnect();}
  draw(pose){
    const t=this.trial,g=this.g,c=g.ctx,{width:w,height:h}=g.canvas;
    g.u=w/Math.max(240,t.frame.clientWidth);
    g.camera=t.camera;g.lens=lens(g.camera,w,h);
    c.clearRect(0,0,w,h);c.lineJoin=c.lineCap='round';
    if(t.guides.trail&&t.trace)this.path();
    if(t.guides.skeleton&&pose.skeleton){
      const points=pose.skeleton.map(g.lens.project);
      for(const [i,[parent,,joint]] of t.meta.nodes.entries())
        if(parent>=0)g.path([points[parent],points[i]],joint?'#8de0ffc9':'#c1d3ec69',joint?1.4:1);
      for(const [i,[parent,key,joint]] of t.meta.nodes.entries())
        if(parent!==-2)g.dot(points[i],joint?2.8:2,key.startsWith('#')?'#676f7c':joint?'#e3f4ff':'#91a2b1');
      if(t.prop)socketAxes(t,g,pose);
    }
    const points=pose.points||[];
    if(points.length===2){
      g.line(...points,ink,4.5);
      g.line(...points,'#fff2ce',2.1);
    }
    if(t.guides.radius&&points[t.active])this.radius(pose.origin,points[t.active]);
    const markers=points.map(g.lens.project);
    const near=markers.length===2&&markers.every(Boolean)&&dist(...markers)<26*g.u;
    for(const [i,xy] of markers.entries()){
      if(!xy)continue;
      g.dot(xy,i===t.active?5.5:4,colors[i]);
      const x=near?(xy[0]<markers[1-i][0]||xy[0]===markers[1-i][0]&&i===0?-13:13):0;
      g.text([xy[0]+x*g.u,xy[1]-15*g.u],letter(i),colors[i]);
    }
    this.chart();
  }
  path(){
    const {trace,tick}=this.trial,{points}=trace,g=this.g;
    let last;
    for(let i=0;i<points.length;i++){
      const row=points[i].map(g.lens.project);
      if(last){
        const active=i<=tick&&i>tick-5;
        if(row.length===2)g.path([last[0],last[1],row[1],row[0]],'',0,true,active?'#ffd58b36':'#fed9950a');
        for(let j=0;j<row.length;j++)
          g.path([last[j],row[j]],colors[j]+(active?'ff':i<=tick?'b9':'76'),active?2.8:1.25);
      }
      if(i%5===0)for(const [j,p] of row.entries())g.dot(p,1.7,colors[j]);
      last=row;
    }
  }
  radius(origin,p){
    const g=this.g,c=g.ctx,v=sub(p,origin),r=Math.hypot(v[0],v[2]),end=[p[0],origin[1],p[2]];
    const color=colors[this.trial.active];
    c.setLineDash([4*g.u,4*g.u]);
    const at=i=>add(origin,[r*Math.cos(i*Math.PI/36),0,r*Math.sin(i*Math.PI/36)]);
    for(let i=0;i<72;i++)g.line(at(i),at(i+1),color+'bf',1);
    g.line(end,p,color+'e6');c.setLineDash([]);
    g.line(origin,end,ink,3.5);g.line(origin,end,color,1.4);
    g.dot(g.lens.project(origin),3,color);
    const label=g.lens.project(end);
    if(label)g.text(add(label,[0,12*g.u]),r.toFixed(2)+' m',color);
  }
  nearest(e,skeleton){
    if(!skeleton||!this.g.lens)return;
    const r=this.trial.frame.getBoundingClientRect(),scale=this.g.canvas.width/r.width;
    const pointer=[(e.clientX-r.left)*scale,(e.clientY-r.top)*scale];
    let distance=16*scale,best;
    for(const [index,point] of skeleton.entries()){
      if(this.trial.meta.nodes[index][0]===-2)continue;
      const q=this.g.lens.project(point);
      if(!q)continue;
      const d=dist(pointer,q);
      if(d<distance){distance=d;best=index;}
    }
    return best;
  }
  chart(){
    const t=this.trial;
    if(!t.trace||!this.plot.clientWidth)return;
    const width=this.plot.clientWidth,height=this.plot.clientHeight,scale=Math.min(2,devicePixelRatio);
    const w=Math.round(width*scale),h=Math.round(height*scale);
    if(this.plot.width!==w||this.plot.height!==h){this.plot.width=w;this.plot.height=h;}
    const c=this.plot.getContext('2d');
    c.setTransform(scale,0,0,scale,0,0);
    c.clearRect(0,0,width,height);
    const {values,peaks}=t.trace,key=t.graph;
    const peak=Math.max(.001,...peaks[key].map(x=>x?.value||0));
    const x=i=>8+(width-16)*(i/t.end),y=n=>height-6-(height-14)*(n/peak);
    const line=(a,b,color,weight=1)=>{
      c.beginPath();c.moveTo(...a);c.lineTo(...b);c.strokeStyle=color;c.lineWidth=weight;c.stroke();
    };
    for(const value of [0,peak/2,peak])line([8,y(value)],[width-8,y(value)],'#37404c');
    const every=t.end<12?1:t.end<70?5:Math.ceil(t.end/16/10)*10;
    for(let i=0;i<=t.end;i+=every)line([x(i),6],[x(i),height-4],'#2a333d');
    const run=t.take?.run;
    if(run){
      c.fillStyle='#60a7ff31';
      for(const [i,r] of run.rows.entries())if(r.frozen){
        const from=x(Math.max(0,i-1));c.fillRect(from,0,Math.max(1,x(i)-from),height);
      }
    }
    for(const [j,p] of peaks[key].entries()){
      c.lineJoin=c.lineCap='round';
      c.beginPath();
      for(const [i,row] of values.entries()){
        const value=row[key][j];
        if(value!==null)c.lineTo(x(i),y(value));
      }
      c.strokeStyle=colors[j]+(t.active===j?'ff':'ac');c.lineWidth=t.active===j?2:1.4;c.stroke();
      if(!p)continue;
      c.beginPath();c.arc(x(p.tick-values[0].tick),y(p.value),3.4,0,Math.PI*2);
      c.fillStyle=colors[j];c.fill();
    }
    line([x(t.tick),1],[x(t.tick),height-1],'#fff',1.2);
    c.fillStyle='#edf4ff';
    c.textAlign=t.tick>t.end/2?'right':'left';
    c.font='11px Consolas,monospace';
    c.fillText('T'+values[t.tick].tick,x(t.tick)+(t.tick>t.end/2?-5:5),13);
  }
}

export function formatPoint(point){return point?.map(x=>num(x)).join('   ')||'—';}
