// An independent testing mount for controller and motion replay. It
// receives this draft's data, never the active player's save state.
import {api,errorLabel} from './ui.js';
import {openFrame,waitForPlayer} from './player.js';
import {paint} from './native-player.js';

async function nativeTrial(app,check,signal){
  const p=app.player,canvas=document.createElement('canvas');
  canvas.width=p.canvas.width;canvas.height=p.canvas.height;
  const {token}=await p.call('trial',{action:'open'});
  const call=(action,args)=>p.call('trial',{token,action,...args});
  let closed=false;
  const close=()=>{
    if(closed)return;
    closed=true;
    signal?.removeEventListener('abort',close);
    call('close').catch(()=>{}); // The host also releases trials on stop and reload.
  };
  const endpoint={canAdvance:true,async control(query){
    check();
    let result;
    if(query.op==='replayTo')result=await call('seek',{recording:query.script});
    else if(query.op==='primeInput')result=await call('primeInput',{recording:query.recording});
    else if(query.op==='observe'){
      const pixels=query.image!==false&&!query.point&&!query.onlyMotion&&!query.onlySequence&&!query.inputTrack;
      const {advance,...view}=query;
      result=await call('observe',{query:view,advance,...(pixels?p.frameOptions():{})});
    }
    else if(query.steps)result=await call('move',{steps:query.steps,image:!query.deferPreview,
      progress:query.studioPlayback&&query.deferPreview});
    else throw Error('独立预览仅支持重播和观察。');
    check();
    if(closed)throw Error('试播已结束。');
    await paint(canvas,result.image);
    return result;
  }};
  if(p.host.session?.ownerPreview?.includes('poseTrace')){
    endpoint.follow=async args=>{
      check();
      const result=await call('follow',args);
      check();
      return result;
    };
  }
  try{
    check();
    signal?.addEventListener('abort',close,{once:true});
    return {endpoint,canvas,close};
  }catch(error){
    close();
    throw error;
  }
}

export async function trialPlayer(app,s,label,check,signal){
  if(app.player.native)return nativeTrial(app,check,signal);
  const result=await api('ui',{v:1,op:'trial.source',session:s.session,copy:s.copy,base:s.revision,args:{stamp:s.stamp}});
  check();
  const frame=openFrame(label,s.stamp,'game/');
  let endpoint;
  const close=()=>{
    signal?.removeEventListener('abort',close);
    try{endpoint?.stop();}catch(e){app.log(errorLabel(e),true);}
    endpoint=null;frame.remove();
  };
  signal?.addEventListener('abort',close,{once:true});
  try{
    endpoint=await waitForPlayer(frame);
    check();
    if(!endpoint)throw Error('无法载入独立回放。');
    if(s.dirty||s.document.saved.length||Object.keys(result.files).length){
      const patch=endpoint.patchFiles({...result.files,...s.document.files},'reloadData');
      if(!patch.ok||!patch.reload?.accepted)throw Error(patch.errors?.join(' ')||'无法载入当前草稿。');
    }
    return {endpoint,canvas:frame.contentDocument.querySelector('#canvas'),close};
  }catch(error){
    close();
    throw error;
  }
}
