// Re-simulate the original inputs on a separate testing mount. The game
// canvas, controller state, unsaved edits and F8 cursor remain untouched.
import {api,clamp,errorLabel} from './ui.js';
import {openFrame,waitForPlayer} from './player.js';
import {prefix,segment} from './timeline.js';
import {hz,measure,requireKeys,motionError,motionSession,inspectMotion,sample,windowLimit} from './motion-data.js';

export function recordedRoom(app){
  const {player,review}=app,clip=review.active?review.clip:player.trace();
  const generation=player.last.generation;
  const history=clip.history||[],room=history[generation-1];
  if(!room||room.scene!==player.last.scene||room.ticks+player.last.frame!==player.ticks)return;
  const start=room.ticks,end=(history[generation]?.ticks??clip.recordedTicks+1)-1;
  return {clip,start,end,scene:room.scene,generation};
}

function validate(app,args){
  requireKeys(args,['id','scene','generation','ticks','sockets','replay','tick','samples','skeleton','nodes']);
  requireKeys(args.replay,['start','end']);
  const context=motionSession(app,args),room=recordedRoom(app);
  if(!room||app.state.content!==app.player.content)motionError('当前场景没有可核对的输入记录。','missing_history');
  const {start,end}=args.replay,tick=args.tick??clamp(app.player.ticks,start,end);
  if(![start,end,tick].every(Number.isInteger)||end<start||tick<start||tick>end||end-start>windowLimit)
    motionError('请提供同一场景的起点、终点和游标，跨度最多 600 步。','interval_bounds');
  if(start<room.start||end>room.end)
    motionError(`请在当前场景的第 ${room.start} 至 ${room.end} 步内取样，不能跨越换场或重试。`,'wrong_generation');
  if(!context.sockets.length)motionError('请先选择一个或两个可查询的挂点。');
  return {...context,room,start,end,tick};
}

// A recording can contain many inputs at the same tick. Match Studio's
// seek boundary exactly: step, then include every edge stamped at that step.
function batches(steps,from,to){
  const result=[];
  for(const e of segment(steps,from,to)){
    if(e.op==='advance')for(let i=0;i<e.frames;i++)result.push([{op:'advance',frames:1}]);
    else result.at(-1).push(e);
  }
  if(result.length!==to-from)motionError('所选时段的输入记录不完整。','missing_history');
  return result;
}

const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
function confirmPose(actual,expected,tick){
  if(actual.instance!==expected.instance||actual.model!==expected.model)
    motionError('第 '+tick+' 步的同名对象已换成其他实例，请缩短取样范围。','wrong_instance');
  if(expected.points&&(!same(actual.points,expected.points)||!same(actual.pose,expected.pose)||
    !same(actual.layers,expected.layers)||!same(actual.constraints,expected.constraints)||
    !same(actual.origin,expected.origin)||actual.worldTime!==expected.worldTime||actual.frozen!==expected.frozen))
    motionError('第 '+tick+' 步的挂点、动作、约束或时钟与现场不一致。','state_drift');
}

// Report branch or clip changes, not the continuously varying weights,
// targets and times. Each selected pose still carries its exact layers.
const stackOf=r=>[
  r.layers?.map(l=>[l.animation,l.root,l.exclude,l.additive,l.reference,l.modelSpaceRotation]),
  r.constraints?.map(c=>[c.type,c.node])
];

class Replay{
  constructor(app,args,signal){
    Object.assign(this,validate(app,args));
    this.app=app;this.state=app.state;this.anchor=this.player.last;
    this.current=this.player.ticks;
    this.signal=signal;
    const source=sample(this.player.api,this.target,{sockets:this.sockets,info:true});
    if(source.frame!==this.anchor.frame||source.generation-this.player.startGeneration+1!==this.room.generation)
      motionError('当前现场时刻已变化。','wrong_tick');
    this.source=source.motion;
    if(this.source.nodes.length*(this.end-this.start+1)>1500000)
      motionError('骨架较大，请缩短取样时间。','interval_bounds');
    this.steps=batches(this.room.clip.steps,this.start,this.end);
  }
  check(){
    if(this.signal?.aborted||this.app.closed||this.app.state.copy!==this.state.copy||
      this.app.state.revision!==this.state.revision||this.player.last!==this.anchor||this.player.playing||
      this.app.review.playing||this.app.review.compare.active)
      motionError('工作区或现场时刻已变化，请重新取样。','stale_revision');
  }
  async mount(){
    const s=this.state;
    const result=await api('ui',{v:1,op:'motion.source',session:s.session,copy:s.copy,base:s.revision,args:{stamp:s.stamp}});
    this.check();
    this.frame=openFrame('动作回放',s.stamp,'game/');
    this.abort=()=>this.close();
    this.signal?.addEventListener('abort',this.abort,{once:true});
    this.endpoint=await waitForPlayer(this.frame);
    this.check();
    if(!this.endpoint)motionError('无法载入独立回放。','preview_failed');
    this.canvas=this.frame.contentDocument.querySelector('#canvas');
    if(s.dirty||s.document.saved.length||Object.keys(result.files).length){
      const patch=this.endpoint.patchFiles({...result.files,...s.document.files},'reloadData');
      if(!patch.ok||!patch.reload?.accepted)
        motionError(patch.errors?.join(' ')||'无法载入当前草稿。','preview_failed');
    }
  }
  close(){
    if(this.abort)this.signal?.removeEventListener('abort',this.abort);
    try{this.endpoint?.stop();}catch(e){this.app.log(errorLabel(e),true);}
    this.frame?.remove();this.endpoint=null;
  }
  seek(tick){
    if(this.cursor===tick)return;
    const {room,start}=this;
    let reply;
    if(this.cursor===undefined||tick<this.cursor){
      const {scene,seed,arrival,steps}=prefix(room.clip,tick);
      reply=this.endpoint.control({op:'replayTo',mounted:true,deferPreview:true,
        script:{scene,seed,arrival,steps,trackSessions:true}});
      if(reply.ok){
        this.generation=reply.final.generation;
        if(reply.sessionTicks.length!==room.generation||reply.sessionTicks.at(-1)!==room.start||
           reply.sessionScenes.at(-1)!==room.scene)
          motionError('重播的场景顺序发生变化。','state_drift');
      }
    }else{
      const steps=this.cursor<start||tick>this.end?segment(room.clip.steps,this.cursor,tick):
        tick===this.cursor+1?this.steps[this.cursor-start]:this.steps.slice(this.cursor-start,tick-start).flat();
      reply=this.endpoint.control({steps,studioPlayback:true,deferPreview:true});
    }
    if(!reply.ok)motionError(reply.errors?.join(' ')||'输入重播失败。','replay_failed');
    const state=reply.progress||reply.final;
    if(!state||state.generation!==this.generation||state.frame!==tick-room.start)
      motionError('第 '+tick+' 步的场景代次或帧号与记录不符。','state_drift');
    this.cursor=tick;
  }
  checkAnchor(){
    // A custom range may skip the visible cursor entirely. Verify that
    // replaying this input still reproduces the pose we started from.
    this.seek(this.current);
    const pose=sample(this.endpoint,this.target,{sockets:this.sockets}).motion;
    confirmPose(pose,this.source,this.current);
  }
  async scan(preview){
    this.rows=[];
    if(this.current<this.start)this.checkAnchor();
    let deadline=performance.now()+35;
    for(let tick=this.start;tick<=this.end;tick++){
      this.seek(tick);
      let pose;
      try{
        const selected=tick===this.tick;
        pose=sample(this.endpoint,this.target,{sockets:this.sockets,camera:preview,skeleton:selected&&this.skeleton}).motion;
      }catch(e){motionError('第 '+tick+' 步无法读取挂点。'+errorLabel(e),'missing_actor');}
      confirmPose(pose,tick===this.current?this.source:{instance:this.source.instance,model:this.source.model},tick);
      this.rows.push(pose);
      if(performance.now()>deadline){
        await new Promise(resolve=>setTimeout(resolve,0));
        this.check();deadline=performance.now()+35;
      }
    }
    if(this.current>this.end)this.checkAnchor();
    const points=this.rows.map(x=>x.points),origins=this.rows.map(x=>x.origin);
    this.trace={points,origins,...measure(points,origins,this.start)};
  }
  report({tick,nodes,skeleton,samples}=this){
    const {rows,trace,source,room,start,end}=this;
    const {camera,...pose}=rows[tick-start];
    const out={...this.target,...pose,space:'replay-world',hz,scene:room.scene,generation:room.generation,
      frame:tick-room.start,ticks:this.current,tick,range:{start,end},sockets:this.sockets,peaks:trace.peaks,
      clips:source.clips,nodeCount:source.nodes.length,changes:[]};
    if(nodes||skeleton)out.nodes=source.nodes;
    for(const [i,row] of rows.entries()){
      const prev=rows[i-1],p=row.pose;
      if(!prev||row.frozen!==prev.frozen||p.animation!==prev.pose.animation||p.blendAnimation!==prev.pose.blendAnimation||
        !same(stackOf(row),stackOf(prev))){
        const change={tick:start+i,animation:p.animation,blend:p.blendAnimation,frozen:row.frozen};
        if(row.layers)change.layers=row.layers.map(l=>l.animation);
        if(row.constraints)change.constraints=row.constraints.map(c=>c.node);
        out.changes.push(change);
      }
    }
    if(samples)Object.assign(out,{samples:trace.points,origins:trace.origins,worldTimes:rows.map(r=>r.worldTime)});
    return out;
  }
  draw(index,request,canvas){
    this.check();
    const tick=this.start+index;
    this.seek(tick);
    const result=this.endpoint.control(request);
    if(!result.ok)motionError(result.errors?.join(' ')||'无法重绘这一帧。','replay_failed');
    confirmPose(result.motion,this.rows[index],tick);
    canvas.getContext('2d',{alpha:false}).drawImage(this.canvas,0,0);
    return result;
  }
}

export async function replayMotion(app,args,signal){
  if(app.motionBusy)motionError('另一段动作正在取样。','viewport_busy');
  // A copied query should not allocate a third WebGL player. The desk
  // already owns a validated sample set. Skeleton requests need a new pose.
  const open=app.trial?.take?.run;
  if(!signal&&open&&!args.skeleton){
    const query=validate(app,args);
    if(query.target.id===open.target.id&&query.start===open.start&&query.end===open.end&&
       same(query.sockets,open.sockets)){
      open.check();
      return open.report(query);
    }
  }
  const replay=new Replay(app,args,signal);
  app.motionBusy=true;
  try{
    await replay.mount();
    await replay.scan(!!signal);
    return signal?replay:replay.report();
  }catch(e){
    if(signal)replay.close();
    throw e;
  }finally{
    if(!signal)replay.close();
    app.motionBusy=false;
  }
}

export function readMotion(app,args){
  return args.replay===undefined?inspectMotion(app,args):replayMotion(app,args);
}
