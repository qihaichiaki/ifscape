// Preview a cut as a fresh controller, or replay its original source to
// the same tick. Both run in a separate player with isolated saves.
import {trialPlayer} from './trial-player.js';
import {controls,batch,sampleInput,sampleRecording,invalid} from './controller-data.js';

const nextTask=()=>new Promise(resolve=>setTimeout(resolve,0));

function checked(result){
  if(!result?.ok)invalid(result?.errors?.join(' ')||'输入试播失败。','replay_failed');
  return result;
}

export class ControllerPlayer{
  constructor(app){
    this.app=app;
    this.s=app.state;
    this.anchor=app.player.last;
    this.abort=new AbortController();
  }
  check(){
    const {app,s}=this;
    if(this.abort.signal.aborted||app.closed||app.state.copy!==s.copy||app.state.revision!==s.revision||
      app.player.last!==this.anchor||app.player.playing||app.review.playing||app.review.compare.active)
      invalid('工作区或帧已变化。请关闭后重新取样。','stale_revision');
  }
  close(){this.abort.abort();}
  async mount(){
    this.mountPlayer=await trialPlayer(this.app,this.s,'输入轨道',()=>this.check(),this.abort.signal);
    this.api=this.mountPlayer.endpoint;
    this.canvas=this.mountPlayer.canvas;
  }
  async start(source){
    const {s}=this;
    const {scene=s.editorScene,seed=s.document.files['game.json'].seed??1,arrival=s.editorArrival}=source;
    const reset=checked(await this.api.control({op:'replayTo',mounted:true,deferPreview:true,
      script:{scene,seed,arrival,steps:[],trackSessions:true}}));
    if(source.initial?.length)
      checked(await this.api.control({op:'primeInput',recording:{initial:source.initial,steps:source.steps}}));
    this.source=source;
    this.events=controls(source.steps);
    this.initial=reset.final.generation;
    this.state={frame:0,generation:1,scene:reset.final.scene,tick:0};
  }
  async seek(source,tick,current=()=>true,progress=null){
    this.check();
    if(this.source!==source||this.state.tick>tick)await this.start(source);
    const deadline=performance.now()+65000;
    let pause=performance.now()+40;
    do{
      const prev=this.state,to=Math.min(tick,prev.tick+240);
      const reply=checked(await this.api.control({steps:batch(this.events,prev.tick,to),
        deferPreview:to!==tick,studioPlayback:true,trackSessions:true}));
      const result=reply.progress||reply.final;
      const generation=result.generation-this.initial+1;
      const elapsed=generation===prev.generation?result.frame-prev.frame:result.frame+reply.sessionTicks.at(-1);
      if(elapsed!==to-prev.tick)
        invalid('试播在第 '+(prev.tick+elapsed)+' 步提前结束。','replay_failed');
      this.state={frame:result.frame,generation,scene:result.scene||prev.scene,tick:to};
      if(to===tick)break;
      if(performance.now()>deadline)invalid('试播超时，请缩短轨道。','input_limit');
      if(performance.now()>pause){
        progress?.(to,tick);
        await nextTask();
        this.check();
        if(!current())return null;
        pause=performance.now()+40;
      }
    }while(true);
    if(source.history){
      const known=source.history[this.state.generation-1];
      if(!known||known.scene!==this.state.scene||known.ticks+this.state.frame!==tick)
        invalid('重播场景与原记录不同，请核对开局和入场参数。','state_drift');
    }
    return this.state;
  }
}

export async function readController(app,args){
  const data=await sampleRecording(app,args);
  if(!args.image)return data;
  const tick=args.at??0;
  if(!Number.isInteger(tick)||tick<0||tick>data.duration||tick>216000)
    invalid('试播步数需在录制内，最多一小时。','interval_bounds');
  const {recording}=await sampleInput(app.player.api,args.recording,{start:0},app.player);
  const viewer=new ControllerPlayer(app);
  try{
    await viewer.mount();
    data.preview=await viewer.seek(recording,tick);
    data.png=viewer.canvas.toDataURL('image/png');
    return data;
  }finally{viewer.close();}
}
