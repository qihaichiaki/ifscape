// The GPU owns hover and both stroke ends. Keep the pointer path local
// during a drag, then project its turns onto the terrain in one request.
import {clamp} from './ui.js';
import {add,cameraBasis,dist,distanceToLine,lens,mul,navigateCamera,sub} from './geometry.js';
import {mapPoint} from './player.js';

function trace(points){
  const result=[];
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i];
    const n=Math.ceil(dist(a,b)/12);
    for(let j=1;j<n;j++)result.push(add(a,mul(sub(b,a),j/n)));
    if(i<points.length-1)result.push(b);
  }
  return result.length<=512?result:Array.from({length:512},(_,i)=>result[Math.round(i*(result.length-1)/511)]);
}

export function cursor(canvas,ctx,ops){
  const {width,height}=canvas;
  let drag,serial=0,pending,flight,last;
  const coords=e=>mapPoint(canvas,e);
  const inside=([x,y])=>x>=0&&y>=0&&x<width&&y<height;
  function mark(hit,path){
    ctx.clearRect(0,0,width,height);
    const cam=lens(ops.camera(),width,height),size=width/canvas.clientWidth;
    function line(points,color,close=false){
      ctx.beginPath();
      let connect=false;
      for(const uv of points){
        if(uv)connect?ctx.lineTo(...uv):ctx.moveTo(...uv);
        connect=!!uv;
      }
      if(close&&points.every(Boolean))ctx.closePath();
      ctx.lineWidth=3.5*size;ctx.strokeStyle='#071116b0';ctx.stroke();
      ctx.lineWidth=1.7*size;ctx.strokeStyle=color;ctx.stroke();
    }
    if(path?.length>1){
      line(path,'#fff3b2');
      if(drag&&ops.camera().ortho&&hit){
        ctx.save();ctx.lineWidth=Math.min(4096,2*drag.params.radius/cam.pixel(hit.position));
        ctx.strokeStyle='#f5e9b638';ctx.lineCap='round';ctx.lineJoin='round';ctx.stroke();ctx.restore();
      }
    }
    if(hit?.outline)line(hit.outline.map(p=>p&&cam.project(p)),'#92ffe3',true);
    const point=path?.at(-1)||(hit&&cam.project(hit.position));
    if(point){
      ctx.beginPath();ctx.arc(...point,2.8*size,0,Math.PI*2);
      ctx.fillStyle='white';ctx.fill();ctx.lineWidth=size;ctx.strokeStyle='#11302b';ctx.stroke();
    }
  }
  function clear(){
    serial++;pending=last=null;
    ctx.clearRect(0,0,width,height);
  }
  function cancel(){
    drag=null;clear();
    ops.drag(false);
  }
  async function hover(at){
    pending=at;
    if(flight)return;
    while(pending){
      const at=pending,key=serial;
      pending=null;
      const promise=ops.pick(at);
      flight={at,promise};
      const result=await promise;
      flight=null;
      if(key!==serial||drag)continue;
      last={at,result};
      mark(result?.hit);
      if(result?.hit)ops.read(result.hit);
      else if(result)ops.miss(result.id,false);
    }
  }
  function append(at,finish=false){
    const path=drag.path;
    if(!inside(at))return;
    if(dist(path.at(-1),at)<(finish?.01:.9))return;
    if(path.length>1&&distanceToLine(path.at(-1),path.at(-2),at)<.55)path.pop();
    path.push(at);
    if(path.length>512)drag.path=path.filter((p,i)=>i%2===0);
    mark(drag.first,drag.path);
  }
  async function finish(row){
    if(!row.first||row.sent||row!==drag)return;
    row.sent=true;
    const {first,path,params}=row;
    const points=[first.point];
    if(path.length>1){
      const result=await ops.pick(path.at(-1),trace(path));
      if(row!==drag)return;
      if(!result?.hit){
        cancel();
        if(result)ops.miss(result.id,true);
        return;
      }
      points.push(...result.hit.path,result.hit.point);
    }
    cancel();
    ops.commit({...params,points});
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=async e=>{
    if(drag||!ops.ready()||!e.isPrimary)return;
    e.preventDefault();
    canvas.focus({preventScroll:true});
    const at=coords(e);
    if(e.button!==0||e.shiftKey||e.altKey){
      clear();
      drag={at,cam:ops.camera(),kind:e.button===1||e.shiftKey||ops.camera().ortho?'pan':'orbit'};
      ops.drag(true);canvas.setPointerCapture(e.pointerId);
      return;
    }
    const params=ops.brush();
    if(!params)return;
    const same=record=>record&&dist(record.at,at)<.01;
    const start=same(last)?last.result:same(flight)?flight.promise:ops.pick(at);
    clear();
    const row=drag={path:[at],params};
    canvas.setPointerCapture(e.pointerId);
    ops.drag(true);
    const result=await start;
    if(row!==drag)return;
    if(!result?.hit){
      cancel();
      if(result)ops.miss(result.id,true);
      return;
    }
    row.first=result.hit;
    mark(row.first,row.path);ops.read(row.first);
    if(row.done)finish(row);
  };
  canvas.onpointermove=e=>{
    if(!e.isPrimary||drag?.done)return;
    const p=coords(e);
    if(drag?.cam){
      const [dx,dy]=sub(p,drag.at);
      ops.move(navigateCamera(drag.cam,drag.kind,dx,dy,width,height,width/canvas.clientWidth));
    }else if(drag){
      if(!inside(p)){drag.done=true;finish(drag);return;}
      for(const sample of e.getCoalescedEvents?.()||[])append(coords(sample));
      append(p);
    }else if(ops.ready()&&!ops.original()&&inside(p))hover(p);
  };
  canvas.onpointerup=e=>{
    if(!drag||!e.isPrimary||drag.done)return;
    if(drag.cam){cancel();return;}
    append(coords(e),true);
    drag.done=true;finish(drag);
  };
  canvas.onlostpointercapture=()=>{if(drag&&!drag.done)cancel();};
  canvas.onpointercancel=cancel;
  canvas.onpointerleave=()=>{if(!drag)clear();};
  canvas.onwheel=e=>{
    e.preventDefault();
    if(drag||!ops.zoomable())return;
    clear();
    const cam=ops.camera(),factor=Math.exp(clamp(e.deltaY*(e.deltaMode?20:1),-280,280)*.0018);
    if(cam.ortho){
      const at=coords(e),next={...cam,height:clamp(cam.height*factor,.2,1e6)};
      const offset=sub(lens(cam,width,height).unproject(at,1),lens(next,width,height).unproject(at,1));
      ops.move({...next,target:add(next.target,offset),eye:add(next.eye,offset)});
    }else{
      const d=clamp(dist(cam.eye,cam.target)*factor,cam.near*2,cam.far*.96);
      ops.move({...cam,eye:sub(cam.target,mul(cameraBasis(cam).front,d))});
    }
  };
  return {clear,cancel,update(){if(last&&!drag&&ops.ready())hover(last.at);}};
}
