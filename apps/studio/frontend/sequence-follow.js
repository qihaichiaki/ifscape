// An ordinary camera track fitted to an immutable input clip. The auxiliary
// player stays alive only while the artist is actually watching that clip.
import {add,sub,mul,dist,dot,unit,lens} from './geometry.js';
import {clamp} from './ui.js';
import {cameraKey,checkFrame,sample,viewExtras} from './sequence-data.js';
import {replayMotion} from './motion-replay.js';
import {hz,requireKeys,motionError,sample as motion} from './motion-data.js';

const vector=p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite);
const time=(origin,i)=>origin+i/hz;
const fail=(text,code='invalid_follow')=>motionError(text,code);

// A symmetric triangular window removes footstep oscillation without
// lagging a running subject. Shrink it equally at both ends of the take.
function filtered(points,i,radius){
  const n=Math.min(i,points.length-1-i,radius);
  let sum=mul(points[i],n+1);
  for(let j=1;j<=n;j++)sum=add(sum,mul(add(points[i-j],points[i+j]),n+1-j));
  return mul(sum,1/((n+1)*(n+1)));
}

function path(replay,options){
  const {points,start}=replay,{camera3d:camera,mode,offset,smooth,stride,at}=options;
  const boom=sub(camera.eye,camera.target),generated=[];
  for(let i=0;;i=Math.min(points.length-1,i+stride)){
    const target=add(filtered(points,i,smooth),offset);
    const eye=mode==='track'?add(target,boom):camera.eye;
    const dir=unit(sub(target,eye)),focus=dot(dir,sub(points[i],eye));
    if(!(focus>0&&focus<=1e6)||Math.abs(dot(dir,unit(camera.up)))>.99999)
      fail('T'+(start+i)+' 的跟拍目标在机位后方或正上方。请调整机位或切换到跟移。','bad_framing');
    const pose={eye,target,focus};
    generated.push({at:time(at,i),ease:'spline',camera3d:i?pose:{...cameraKey(camera),...pose}});
    if(i===points.length-1)break;
  }
  return generated;
}

// Measure framing on every native sample, including the intervals between
// sparse keys. A projected anchor may be occluded by scenery.
async function measure(app,replay,options,keys){
  const {points,start}=replay,{offset,at}=options;
  const {width,height}=app.state.document.files['game.json'];
  let inside=0,worst=null,distance=0;
  const errors=[];
  for(let i=0;i<points.length;i+=64){
    const times=points.slice(i,i+64).map((_,j)=>time(at,i+j));
    const {sequence}=await sample(app.player.api,{keys,times,cameraOnly:true});
    replay.check();
    sequence.samples.forEach(({camera3d:c},j)=>{
      const index=i+j,p=points[index],camera=lens(c,width,height);
      if(index)distance+=dist(p,points[index-1]);
      const pixel=camera.project(p),goal=camera.project(sub(c.target,offset));
      if(!pixel||pixel[0]<0||pixel[0]>=width||pixel[1]<0||pixel[1]>=height)return;
      inside++;
      if(!goal)return;
      const px=dist(pixel,goal);
      errors.push(px);
      if(!worst||worst.px<px)worst={tick:start+index,px};
    });
  }
  errors.sort((a,b)=>a-b);
  return {steps:points.length,inside,distance,medianPx:errors[Math.floor(errors.length/2)]??null,worst};
}

class Take{
  constructor(replay,options){
    this.replay=replay;
    this.options=options;
    this.queue=Promise.resolve();
  }
  tick(at){
    const {start,end}=this.replay;
    return clamp(start+Math.round((at-this.options.at)*hz),start,end);
  }
  run(at,action,query){
    const request=this.queue.then(async()=>{
      const r=this.replay;
      r.check();
      const tick=this.tick(at);
      const drawn=await r.seek(tick,query);
      return action(r,tick,drawn);
    });
    this.queue=request.catch(()=>{});
    return request;
  }
  point(at,id,node){
    return this.run(at,async r=>{
      const {motion:m}=await motion(r.endpoint,{id},{sockets:node?[{node}]:[]});
      return node?m.points[0]:m.origin;
    });
  }
  observe(query,canvas){
    return this.run(query.sequence.at,async (r,tick,drawn)=>{
      const res=drawn??await r.endpoint.control(query);
      if(!res.ok)fail(res.errors?.join(' ')||'画面渲染失败。','replay_failed');
      if(res.frame!==tick-r.room.start||res.generation!==r.generation)
        fail('回放帧已变化，请重新生成跟拍。','state_drift');
      if(canvas)canvas.getContext('2d',{alpha:false}).drawImage(r.canvas,0,0);
      return res;
    },query);
  }
  close(){this.replay.close();}
}

export async function follow(app,args,signal){
  checkFrame(app,args);
  requireKeys(args,['id','scene','generation','ticks','node','replay','tick','at','mode','offset',
    'smooth','stride','camera3d','image','previewCells','clearFog']);
  const {id,scene,generation,ticks,node='',replay,tick,at=0,mode='track',offset=[0,0,0],smooth=9,stride=6,
    image=false,camera3d={}}=args;
  if(!replay||!Number.isFinite(at)||Math.abs(at)>86400||
     !['track','tripod'].includes(mode)||!vector(offset)||typeof node!=='string'||
     !Number.isInteger(smooth)||smooth<0||smooth>30||!Number.isInteger(stride)||stride<1||stride>60||
     typeof image!=='boolean')fail('请检查录制区间、跟拍机位、目标偏移、平滑半径 0–30 步和键距 1–60 步。');
  const extras=viewExtras(app.player.observer,args,image);
  if(Math.ceil((replay.end-replay.start)/stride)>511||time(at,replay.end-replay.start)>86400)
    fail('镜头键超过 512 个或时间超出范围。请增大键距或缩短区间。','sequence_limit');
  requireKeys(camera3d,Object.keys(cameraKey({})));
  const state=app.state,base=state.view.mode==='game'?app.player.last.camera3d:state.editorCamera;
  const {sequence}=await sample(app.player.api,{keys:[{at:0,camera3d:{...cameraKey(base),...camera3d}}]});
  const options={mode,at,offset,smooth,stride,camera3d:sequence.camera3d};
  const query={id,scene,generation,ticks,tick,replay,sockets:node?[{node}]:[]};
  const r=await replayMotion(app,query,signal||new AbortController().signal,true);
  try{
    const take=new Take(r,options);
    const keys=path(r,options);
    const framing=await measure(app,r,options,keys);
    const data=take.report={...r.target,node,replay,scene:r.room.scene,generation:r.room.generation,ticks:r.current,
      tick:r.tick,hz,...options,generated:keys,framing};
    if(image){
      const sequence={keys,at:time(at,r.tick-r.start)};
      const reply=await take.observe({op:'observe',sequence,...extras,
        hidden:state.view.mode==='game'?[]:app.player.observer.hidden()});
      data.frame=reply.frame;
      data.sample=reply.sequence;
      data.png=r.canvas.toDataURL('image/png');
    }
    if(signal)return take;
    r.close();
    return data;
  }catch(error){r.close();throw error;}
}
