// Keep map cells indexed by their lattice point. The viewport marker and
// world-space readout show where transport was actually sampled.
import {num,clamp} from './ui.js';

const vector=v=>v.map(num).join('　');
const shifted='#6fe7e8',blocked='#ff817a';
function tone(rgb){
  // Display-only compression, independent of exposure or display grade.
  return 'rgb('+rgb.map(v=>Math.round(255*(Math.max(v,0)/(1+Math.max(v,0)))**(1/2.2))).join(',')+')';
}

export function probeSamples(rows,spacing){
  const threshold=Math.min(...spacing)*.05;
  return rows.map(p=>({
    ...p,
    relocated:!p.inactive&&p.offset?.some(v=>v!==0),
    close:!p.inactive&&p.near<threshold,
    color:p.inactive?'#39232c':p.rgb?tone(p.rgb):'#39ae9c'
  }));
}

export function probeLabel(p,live){
  const at=`${live?'实时点 ':''}#${p.index}　${vector(p.position)} m`;
  if(p.inactive)return at+'\n失效 · 被几何遮挡，不参与间接光。请检查墙体和网格间距。';
  const move=p.relocated?`\n偏移　${vector(p.offset)} m　·　原格点 ${vector(p.nominal)} m`:'';
  if(live)return at+move;
  return at+(p.close?'　临近表面':'')+move+`\n线性 RGB　${vector(p.rgb)}\n可视距离　最近 ${num(p.near)} · 平均 ${num(p.distance)} m`;
}

function cross(ctx,x,y,r,u){
  ctx.beginPath();
  ctx.moveTo(x-r,y-r);ctx.lineTo(x+r,y+r);
  ctx.moveTo(x-r,y+r);ctx.lineTo(x+r,y-r);
  ctx.strokeStyle='#180f19';ctx.lineWidth=3.5*u;ctx.stroke();
  ctx.strokeStyle=blocked;ctx.lineWidth=1.8*u;ctx.stroke();
}

export function mapProbe(ctx,p,i,j,w,h,live){
  const x=(i+.5)*w,y=(j+.5)*h,r=Math.min(w,h);
  ctx.fillStyle=p.color;
  if(live){
    ctx.beginPath();ctx.arc(x,y,clamp(r*.18,1.5,6),0,Math.PI*2);ctx.fill();
  }else ctx.fillRect(i*w,j*h,Math.ceil(w),Math.ceil(h));
  if(p.inactive)cross(ctx,x,y,clamp(r*.29,1,9),clamp(r*.25,.5,1.2));
  else if(p.relocated){
    ctx.beginPath();ctx.arc(x,y,clamp(r*.18,1.25,6),0,Math.PI*2);
    ctx.lineWidth=3;ctx.strokeStyle='#12323b';ctx.stroke();
    ctx.lineWidth=1.5;ctx.strokeStyle=shifted;ctx.stroke();
  }
  if(p.close&&w>3&&h>3){
    ctx.strokeStyle='#ffae62';ctx.lineWidth=1.5;
    ctx.strokeRect(i*w+1,j*h+1,w-2,h-2);
  }
}

export function projectProbe(g,p,selected=false){
  const at=g.lens.project(p.position);
  if(!at)return;
  if(p.inactive)cross(g.ctx,at[0],at[1],(selected?7:4)*g.u,g.u);
  else{
    if(p.relocated){
      g.line(p.nominal,p.position,shifted,selected?2:1.5);
      g.dot(g.lens.project(p.nominal),selected?3:1.75,'#173947',shifted);
    }
    g.dot(at,selected?6:3,p.color,selected?'#fff':p.relocated?shifted:p.close?'#ffae62':'#e8f4ffbe');
  }
  if(selected)g.text([at[0],at[1]-15*g.u],'#'+p.index+(p.inactive?' 失效':''),p.inactive?blocked:'#fff');
}
