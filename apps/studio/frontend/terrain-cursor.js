// Hover and stroke samples use the same native visible surface. A single
// in-flight pick is enough; preserve the first and last point of a drag.
import {clamp} from './ui.js';
import {add,cameraBasis,dist,lens,mul,navigateCamera,sub} from './geometry.js';
import {mapPoint} from './player.js';

export function cursor(canvas,ctx,ops){
  const {width,height}=canvas;
  let drag,picking=false,serial=0,hover,last,flight;
  const pending=[];
  const coords=e=>mapPoint(canvas,e);
  const inside=([x,y])=>x>=0&&y>=0&&x<width&&y<height;
  function mark(hit){
    ctx.clearRect(0,0,width,height);
    if(!hit)return;
    const cam=lens(ops.camera(),width,height),size=width/canvas.clientWidth;
    const line=(points,color,close)=>{
      ctx.beginPath();
      let last=false;
      for(const p of points){
        const uv=p&&cam.project(p);
        if(uv)last?ctx.lineTo(...uv):ctx.moveTo(...uv);
        last=!!uv;
      }
      if(close&&points.every(Boolean))ctx.closePath();
      ctx.lineWidth=3.5*size;ctx.strokeStyle='#071116b0';ctx.stroke();
      ctx.lineWidth=1.7*size;ctx.strokeStyle=color;ctx.stroke();
    };
    if(drag?.path)line(drag.path.map(p=>p.position),'#fff3b2');
    if(hit.outline)line(hit.outline,drag?'#fff3b2':'#92ffe3',true);
    const point=cam.project(hit.position);
    if(point){
      ctx.beginPath();ctx.arc(...point,2.8*size,0,Math.PI*2);
      ctx.fillStyle='white';ctx.fill();ctx.lineWidth=size;ctx.strokeStyle='#11302b';ctx.stroke();
    }
  }
  function clear(){
    serial++;
    pending.length=0;hover=last=null;
    mark(null);
  }
  function finish(){
    const stroke=drag;
    drag=null;
    clear();
    ops.drag(false);
    if(stroke?.path?.length){
      const points=stroke.path.map(h=>h.point);
      ops.commit({...stroke.params,points});
    }
  }
  function cancel(){
    drag=null;
    clear();
    ops.drag(false);
  }
  async function advance(){
    if(picking)return;
    picking=true;
    try{
      while(pending.length){
        const {at,key}=pending.shift();
        flight=key;
        const result=await ops.pick(at);
        flight=null;
        if(key!==serial)continue;
        const hit=result?.hit;
        if(!hit){
          const painting=!!drag;
          cancel();
          if(result)ops.miss(result.id,painting);
          continue;
        }
        if(drag?.path){
          const prior=drag.path.at(-1);
          if(!prior||dist(prior.point,hit.point)>1e-6)drag.path.push(hit);
        }
        last={at,hit};
        mark(hit);ops.read(hit);
        if(drag?.done&&!pending.length)finish();
      }
    }finally{picking=false;}
  }
  function locate(at,first=false){
    if(!inside(at)){
      if(drag?.path)drag.done=true;
      if(drag?.done&&!picking)finish();
      return;
    }
    hover=at;
    if(pending.length&&!pending.at(-1).first)pending.pop();
    pending.push({at,key:serial,first});
    advance();
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{
    if(drag||!ops.ready()||!e.isPrimary)return;
    e.preventDefault();
    canvas.focus({preventScroll:true});
    const at=coords(e);
    if(e.button!==0||e.shiftKey||e.altKey){
      clear();
      drag={at,cam:ops.camera(),kind:e.button===1||e.shiftKey||ops.camera().ortho?'pan':'orbit'};
    }else{
      const params=ops.brush();
      if(!params)return;
      drag={path:[],params};
      // A stationary cursor already has a matching GPU pick, or one in flight.
      if(last&&dist(last.at,at)<.01){
        const hit=last.hit;
        clear();hover=at;
        drag.path.push(hit);mark(hit);
      }else if(hover&&dist(hover,at)<.01){
        if(pending.length)pending.at(-1).first=true;
      }else{
        clear();locate(at,true);
      }
    }
    ops.drag(true);
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove=e=>{
    if(!e.isPrimary||drag?.done)return;
    const p=coords(e);
    if(drag?.cam){
      const [dx,dy]=sub(p,drag.at);
      ops.move(navigateCamera(drag.cam,drag.kind,dx,dy,width,height,width/canvas.clientWidth));
    }else if((drag||ops.ready()&&!ops.original())&&(!hover||dist(hover,p)>.01))locate(p);
  };
  canvas.onpointerup=e=>{
    if(!drag||!e.isPrimary)return;
    if(drag.cam){cancel();return;}
    drag.done=true;
    if(!hover||dist(coords(e),hover)>.1)locate(coords(e));
    else if(flight!==serial&&!pending.length)finish();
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
  return {clear,cancel,update(){if(hover&&!drag&&ops.ready())locate(hover);}};
}
