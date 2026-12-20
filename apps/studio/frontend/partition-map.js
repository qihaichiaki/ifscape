// The game streams against 3D bounds. Only the drawing and drag gesture
// use XZ; the distance in the inspector always includes altitude.
import {clamp,num} from './ui.js';

export const zero=[0,0,0];
export function bounds(cell){
  const p=cell.origin||zero,b=cell.center||zero,s=cell.size||zero;
  return {p,c:p.map((n,i)=>n+b[i]),half:s.map(v=>v*.5)};
}
export function nearest(box,points){
  let distance=Infinity,point;
  for(const p of points){
    const gap=box.c.map((v,i)=>Math.max(0,Math.abs(p[i]-v)-box.half[i]));
    const d=Math.hypot(...gap);
    if(d<distance){distance=d;point=p;}
  }
  return {distance,point};
}

// Common world-space controls for plan views of partitions and terrain.
export class GroundMap{
  constructor(canvas){
    this.canvas=canvas;
    this.scale=10;
    this.x=this.z=0;
    const resize=new ResizeObserver(()=>{
      if(!canvas.isConnected){resize.disconnect();return;}
      this.draw();
    });
    resize.observe(canvas);
    canvas.onwheel=e=>{
      e.preventDefault();
      if(this.drag)return;
      const scale=clamp(this.scale*Math.exp(clamp(-e.deltaY*.0015,-1,1)),1e-37,1e5);
      this.x+=(e.offsetX-canvas.clientWidth*.5)*(1/this.scale-1/scale);
      this.z+=(e.offsetY-canvas.clientHeight*.5)*(1/this.scale-1/scale);
      this.scale=scale;
      this.draw();
    };
    canvas.onpointerdown=e=>{
      if(e.button!==0&&e.button!==1||this.drag)return;
      const box=this.grab?.(e);
      if(box===false)return;
      canvas.setPointerCapture(e.pointerId);
      this.drag={id:e.pointerId,x:e.clientX,y:e.clientY,px:this.x,pz:this.z,box};
      canvas.style.cursor=box?'move':'grabbing';
    };
    canvas.onpointermove=e=>{
      const d=this.drag;
      if(!d||d.id!==e.pointerId)return;
      const dx=(e.clientX-d.x)/this.scale,dz=(e.clientY-d.y)/this.scale;
      if(d.box){
        if(!d.moved&&Math.hypot(dx,dz)*this.scale<2)return;
        d.moved=true;
        this.move(e,d,dx,dz);
      }else{
        this.x=d.px-dx;this.z=d.pz-dz;this.draw();
      }
    };
    canvas.onlostpointercapture=()=>{
      if(this.drag?.moved&&canvas.isConnected)this.finishMove();
      this.drag=null;canvas.style.cursor='';
    };
  }
  world(e){
    return [this.x+(e.offsetX-this.canvas.clientWidth*.5)/this.scale,
      this.z+(e.offsetY-this.canvas.clientHeight*.5)/this.scale];
  }
  draw(){
    if(!this.pending)this.pending=requestAnimationFrame(()=>{this.pending=0;if(this.canvas.isConnected)this.paint();});
  }
  paint(){
    const {canvas,scale:s}=this;
    const w=canvas.clientWidth,h=canvas.clientHeight,dpr=Math.min(devicePixelRatio,2);
    if(w<1||h<1)return;
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
    const g=canvas.getContext('2d');
    g.scale(dpr,dpr);
    const X=n=>(n-this.x)*s+w/2,Z=n=>(n-this.z)*s+h/2;
    const pow=10**Math.floor(Math.log10(50/s)),step=pow*[1,2,5,10].find(k=>k*pow*s>=49);
    const spacing=step*s;
    g.font='11px Consolas, monospace';
    g.strokeStyle='#26313a';g.lineWidth=1;g.beginPath();
    for(let x=X(0)%spacing;x<w;x+=spacing){g.moveTo(Math.round(x)+.5,0);g.lineTo(Math.round(x)+.5,h);}
    for(let z=Z(0)%spacing;z<h;z+=spacing){g.moveTo(0,Math.round(z)+.5);g.lineTo(w,Math.round(z)+.5);}
    g.stroke();
    g.strokeStyle='#42515e';g.beginPath();
    g.moveTo(X(0),0);g.lineTo(X(0),h);g.moveTo(0,Z(0));g.lineTo(w,Z(0));g.stroke();
    g.save();this.overlay(g,X,Z,w,h);g.restore();
    g.font='11px Consolas, monospace';g.fillStyle='#aec1d2';g.strokeStyle='#aec1d2';g.lineWidth=1;
    g.fillText('+X →',w-39,18);g.fillText('+Z ↓',w-39,h-10);
    g.beginPath();g.moveTo(12,h-15);g.lineTo(12,h-10);g.lineTo(12+spacing,h-10);
    g.lineTo(12+spacing,h-15);g.stroke();
    g.fillText((num(step)||step.toPrecision(2))+' m',12,h-20);
  }
}

export class PartitionMap extends GroundMap{
  constructor(canvas,view){
    super(canvas);
    this.view=view;
  }
  grab(e){
    const {view}=this;
    const [x,z]=this.world(e);
    let box=null;
    if(e.button===0&&view.index>=0){
      const selected=bounds(view.rows[view.index]);
      if(!view.readonly&&Math.hypot(x-selected.c[0],z-selected.c[2])*this.scale<=10)box=selected;
      if(!box){
        let best=Infinity,index=-1;
        for(const [i,cell] of view.rows.entries()){
          const {c,half}=bounds(cell),dx=Math.abs(x-c[0]),dz=Math.abs(z-c[2]);
          const d=dx*dx+dz*dz;
          if(dx<=Math.max(6/this.scale,half[0])&&dz<=Math.max(6/this.scale,half[2])&&d<best){
            index=i;best=d;
          }
        }
        if(index>=0){view.select(index);return false;}
      }
    }
    return box;
  }
  move(e,d,dx,dz){
    const snap=n=>e.shiftKey?Math.round(n):Math.round(n*1000)/1000;
    const [x,y,z]=d.box.p;
    this.view.move([snap(x+dx),y,snap(z+dz)]);
  }
  finishMove(){this.view.finishMove();}
  fit(selection=false){
    const {rows,index,points}=this.view;
    let x0=Infinity,x1=-Infinity,z0=Infinity,z1=-Infinity;
    function include(c,h=zero){
      x0=Math.min(x0,c[0]-h[0]);x1=Math.max(x1,c[0]+h[0]);
      z0=Math.min(z0,c[2]-h[2]);z1=Math.max(z1,c[2]+h[2]);
    }
    for(const row of selection&&index>=0?[rows[index]]:rows){
      const {c,half}=bounds(row);include(c,half);
    }
    if(!selection)for(const p of points)include(p);
    if(!Number.isFinite(x0))include(zero);
    this.x=(x1+x0)*.5;this.z=(z1+z0)*.5;
    const w=Math.max(40,this.canvas.clientWidth-75),h=Math.max(40,this.canvas.clientHeight-75);
    this.scale=Math.min(w/Math.max(selection?10:20,x1-x0),h/Math.max(selection?10:20,z1-z0));
    this.draw();
  }
  overlay(g,X,Z,w,h){
    const {scale:s,view}=this,{rows,index,points}=view;
    const selected=rows[index]&&bounds(rows[index]);
    if(selected&&view.rings){
      const {c,half}=selected;
      const x=X(c[0]),z=Z(c[2]),a=half[0]*s,b=half[2]*s;
      for(const [i,n] of view.radii.entries()){
        const r=n*s;
        if(!Number.isFinite(r)||r<=0||r>1e8)continue;
        g.strokeStyle=['#60b8b9','#6d98ce','#a582c7'][i];
        g.setLineDash(i===0?[]:[5,4]);g.beginPath();
        g.roundRect(x-a-r,z-b-r,(a+r)*2,(b+r)*2,r);g.stroke();
      }
      g.setLineDash([]);
    }
    const draw=(cell,chosen)=>{
      const {c,half,p}=bounds(cell);
      const x=X(c[0]),z=Z(c[2]),a=half[0]*s,b=half[2]*s;
      if(x+a<-8||z+b<-8||x-a>w+8||z-b>h+8)return;
      const live=view.active.has(cell.id)&&!view.changed;
      g.strokeStyle=chosen?'#9ef4df':live?'#51b8aa':'#70869c';
      g.fillStyle=chosen?'#2d806d99':live?'#2968628a':'#394e6580';
      g.lineWidth=chosen?2:1;
      g.fillRect(x-a,z-b,2*a,2*b);
      if(a>1||b>1)g.strokeRect(x-a,z-b,2*a,2*b);
      if(chosen){
        g.setLineDash([3,3]);g.beginPath();g.moveTo(X(p[0]),Z(p[2]));g.lineTo(x,z);g.stroke();
        g.setLineDash([]);
        if(c[0]!==p[0]||c[2]!==p[2])g.strokeRect(X(p[0])-3,Z(p[2])-3,6,6);
      }
      g.fillStyle=chosen?'#8aebd3':live?'#56ccba':'#758aa2';
      g.beginPath();g.arc(x,z,chosen?6:2,0,Math.PI*2);g.fill();
      if(chosen||a>42&&b>16&&rows.length<200){
        g.font='12px "Microsoft YaHei UI",sans-serif';
        const width=Math.min(w-20,g.measureText(cell.id).width+14);
        const left=clamp(x-width/2,5,w-width-5);
        const hasMarker=top=>points.some(p=>X(p[0])>=left-9&&X(p[0])<=left+width+9&&
          Z(p[2])>=top-9&&Z(p[2])<=top+30);
        const top=[z-33,z+12,z-54,z+33].find(t=>t>=6&&t<h-24&&!hasMarker(t));
        if(top===undefined)return;
        g.fillStyle='#121c24e6';g.fillRect(left,top,width,21);
        g.fillStyle=chosen?'#b6ffe7':'#c0d5e4';g.fillText(cell.id,left+7,top+15,width-14);
      }
    };
    rows.forEach((row,i)=>{if(i!==index)draw(row,false);});
    if(selected)draw(rows[index],true);
    for(const p of points){
      const x=X(p[0]),z=Z(p[2]);
      g.strokeStyle='#ffd07d';g.lineWidth=2;g.beginPath();
      g.moveTo(x,z-8);g.lineTo(x+8,z);g.lineTo(x,z+8);g.lineTo(x-8,z);g.closePath();g.stroke();
    }
  }
}
