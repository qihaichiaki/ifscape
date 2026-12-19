// An independent testing mount for controller and motion replay. It
// receives this draft's data, never the active player's save state.
import {api,errorLabel} from './ui.js';
import {openFrame,waitForPlayer} from './player.js';

export async function trialPlayer(app,s,label,check,signal){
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
