// Draw tangent circles of the two world-space spheres. Their projected
// silhouettes remain aligned when the inspected region is off-axis.
import {add,sub,mul,unit,dist,cross,dot} from './geometry.js';

const amber='#ffd173',mint='#66efd2',white='#f7fafb',outline='#152432d9';

function shell(g,at,radius,tone){
  const {camera,lens}=g;
  const eye=sub(camera.eye,at),d=dist(camera.eye,at);
  const axis=camera.ortho?lens.front:unit(eye);
  const aux=Math.abs(dot(axis,lens.up))>.95?lens.right:lens.up;
  const x=unit(cross(axis,aux)),y=unit(cross(axis,x));
  const t=camera.ortho?0:radius/d;
  if(t>=1)return false;
  const center=add(at,mul(axis,radius*t)),r=radius*Math.sqrt(1-t*t);
  const world=Array.from({length:96},(_,i)=>{
    const a=i*Math.PI/48;
    return add(center,add(mul(x,r*Math.cos(a)),mul(y,r*Math.sin(a))));
  });
  const points=world.map(lens.project);
  if(points.every(Boolean))g.path(points,tone,1.25,true);
  else world.forEach((v,i)=>g.line(v,world[(i+1)%world.length],tone,1.25));
  return true;
}

function incoming(g,origin,sun,r){
  const a=g.lens.project(add(origin,mul(sun,r*.95))),b=g.lens.project(add(origin,mul(sun,r*.32)));
  if(!a||!b||dist(a,b)<18*g.u)return;
  const dir=unit(sub(b,a)),p=add(b,mul(dir,-10*g.u)),n=mul([-dir[1],dir[0]],4*g.u);
  g.path([a,p],amber,2);
  g.path([b,add(p,n),sub(p,n)],amber,1,true,amber);
  g.text(add(a,[0,-12*g.u]),'入光',amber);
}

export function drawZone(g,camera,sun,zone,glass,receiver){
  const {ctx:c,canvas}=g;
  canvas.hidden=false;
  g.viewpoint(camera,Math.max(1,canvas.width/1050));
  c.clearRect(0,0,canvas.width,canvas.height);
  c.save();
  c.shadowColor=outline;c.shadowBlur=2*g.u;
  if(zone){
    const {at,radius}=zone;
    c.setLineDash([6*g.u,5*g.u]);
    shell(g,at,radius,white);
    c.setLineDash([]);
    shell(g,at,radius*.82,mint);
    incoming(g,at,unit(sun),radius);
    const p=g.lens.project(at);
    if(p){
      g.path([add(p,[-5*g.u,0]),add(p,[5*g.u,0])],white,1.5);
      g.path([add(p,[0,-5*g.u]),add(p,[0,5*g.u])],white,1.5);
    }
  }
  for(const [point,label,color] of [[glass,'玻璃',mint],[receiver,'受光',amber]]){
    const p=point&&g.lens.project(point);
    if(!p)continue;
    g.dot(p,6,'#0000',outline);g.dot(p,5,'#0000',color);
    g.text(add(p,[0,16*g.u]),label,color);
  }
  c.restore();
}
