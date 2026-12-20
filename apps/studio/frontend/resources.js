// Keep the current player, sound buffers and undo history alive until
// the replacement has actually loaded, replayed and drawn the draft.
import {$,api,btn,esc,errorLabel} from './ui.js';
import {openFrame,waitForPlayer} from './player.js';
import {sample,initial,checkFrame} from './sequence-data.js';
import {sampleInput} from './controller-data.js';

function ready(app,sequence,brush){
  const observer=app.player.observer;
  if(app.review.active)throw Error('请先结束反馈回看。');
  if(app.scenes.foreign)throw Error('请先打开现场源文件，或停止试玩回到编辑场景。');
  const ownSave=sequence?.local&&app.trial?.saving&&app.trial.pendingFile===sequence.file;
  if(($('#modal').open&&!ownSave&&!brush)||observer.placement.active||observer.placing||observer.drag)
    throw Error('请先完成当前试调、放置或拖动。');
}

const names={added:'新增',removed:'移除',changed:'更新'};
const cancel=btn('dismiss','','关闭','关闭');
const wait='<p id="resourceScan" class="muted">正在核对脚本、资源和场景…</p>';

function failure(app,error){
  const details=(error.info?.issues||[]).map(issue=>
    [issue.file,issue.path,issue.message].filter(Boolean).map(esc).join(' ')).join('\n');
  const text=esc(error.message||errorLabel(error));
  app.modal('资源未更新',`<div class="resource-changes">
    <strong>已保留当前画面和草稿</strong><pre class="mount-detail">${text}${details?'\n'+details:''}</pre>
    <p class="hint">修复源文件后可再次检查，工作台不会改写外部文件。</p></div>`,
    cancel+btn('scanAgain','reset','重新检查','重新检查'));
  $('[data-action="scanAgain"]').onclick=()=>{$('#modal').close();reviewResources(app);};
}

export async function reviewResources(app){
  const dialog=$('#modal');
  try{
    ready(app);
    await app.scenes.pause();
    await app.player.observer.finishView();
    app.modal('检查工程资源',wait,cancel);
    const owner=$('#resourceScan');
    const plan=await app.op('resources.scan',{},undefined,e=>{if(owner.isConnected)failure(app,e);});
    if(!plan||!owner.isConnected||!dialog.open)return;
    const {counts,blocked,draft,total,resetHistory,files}=plan;
    if(!blocked&&!total){dialog.close();app.toast('工作台已使用最新的工程资源。');return;}
    const ticks=app.player.failure?0:app.player.ticks;
    const rows=files.map(f=>`<li class="${f.kind}"><span>${names[f.kind]}</span>
      <code class="clip" title="${esc(f.path)}">${esc(f.path)}</code></li>`).join('');
    const message=blocked?blocked.message:resetHistory.length?
      '以下场景的源文件已变动，将从外部重新读取，并重置其撤销历史。':'';
    const {stamp,editorScene:scene,changes}=app.state;
    const patch=blocked&&draft?JSON.stringify({stamp,scene,changes},null,2):'';
    const summary=draft?'保留 '+draft+' 项未保存的修改。':'';
    const confirm=resetHistory.length?'重读并重置历史':'更新资源';
    app.modal('检查工程资源',`<div class="resource-changes">
      <strong>新增 ${counts.added}　更新 ${counts.changed}　移除 ${counts.removed}</strong>
      <small class="mono push" title="工程版本">${plan.stamp.slice(0,7)} → ${plan.target.slice(0,7)}</small>
      ${rows?`<ul class="scroll">${rows}</ul>`:''}
      ${total>files.length?`<p class="hint">仅列出前 ${files.length} 项，共 ${total} 项。</p>`:''}
      ${message?`<p class="resource-warning">${esc(message)}
        ${blocked?'':'<br>'+resetHistory.map(esc).join('<br>')}</p>`:''}
      ${patch?`<details class="draft-copy"><summary>展开草稿差异 · 选中后可复制给协作者</summary>
        <textarea readonly aria-label="草稿差异" spellcheck="false">${esc(patch)}</textarea></details>`:''}
      ${!blocked&&ticks?`<label><input type="checkbox" id="repeatInput" checked>
        重播原输入至第 ${ticks} 步，再暂停</label>`:''}
      <p class="hint">${summary}${blocked?'':'将先在独立画面试载，成功后切换。脚本更新可能改变重播结果。'}</p></div>`,
      cancel+(blocked?'':btn('confirmResources','reset',confirm,confirm,'primary')));
    if(patch)$('.draft-copy textarea').onfocus=e=>e.target.select();
    if(blocked)return;
    $('[data-action="confirmResources"]').onclick=async()=>{
      const replay=!!$('#repeatInput')?.checked;
      dialog.close();
      app.busy('校验并打包工程资源…');
      try{
        await app.op('resources.reload',{target:plan.target,replay,resetHistory:!!resetHistory.length},
          plan.revision,e=>failure(app,e));
      }finally{app.busy();}
    };
  }catch(error){app.error(error);}
}

export async function reloadResources(app,args){
  const p=app.player,s=app.state;
  if(s.revision!==args.revision||s.editorScene!==(args.fromScene??args.scene))throw Error('工程已变动，请重新检查。');
  const {sequence,input,instances,material}=args,track=sequence||input;
  const brush=instances?.local&&app.brushSave?.file===instances.file?app.brushSave:null;
  if(instances?.local&&!brush)throw Error('已中止烘焙。');
  function checkMaterial(){
    if(!material?.local)return;
    if(!app.trial?.saving||!app.trial.dialog.open||app.trial.pendingFile!==material.file)throw Error('已中止保存材质。');
  }
  checkMaterial();
  ready(app,track||material,brush);
  brush?.check();
  if(track){
    if(p.native&&p.stopped)await p.operate('pause');
    checkFrame(app,track.expected);
    if(p.failure||s.content!==p.content)throw Error('请确认当前草稿可以预览。');
    if(input){
      if(input.previous)await sampleInput(p.api,input.previous);
      await sampleInput(p.api,input.recording);
    }else{
      if(sequence.previous)await sample(p.api,{...initial(app),keys:sequence.previous});
      await sample(p.api,{...initial(app),keys:sequence.keys});
    }
  }
  if(p.observer.flying||p.observer.draft)throw Error('请先完成当前镜头移动。');
  await app.scenes.pause();
  const lastClip=!p.failure&&p.ticks?p.trace():null;
  const clip=args.replay&&lastClip?lastClip:
    {scene:args.scene,seed:args.seed,arrival:args.fromScene?{}:s.editorArrival,steps:[],recordedTicks:0};
  app.busy('试载更新资源…');
  app.reloading=true;
  const frame=p.native?null:openFrame(s.title,args.target,'reload/'+args.key+'/game/');
  let endpoint;
  try{
    if(p.native){
      await p.call('prepare',{key:args.key,recording:clip});
      brush?.check(true);
      checkMaterial();
      const accepted=await api('ui',{v:1,session:s.session,copy:s.copy,base:s.revision,
        op:'resources.accept',args:{key:args.key}});
      await app.install(accepted,'',{lastClip:lastClip||p.lastClip});
      return refreshed(app,args,lastClip,clip,track);
    }
    endpoint=await waitForPlayer(frame);
    if(!endpoint||app.closed)throw Error('工作台已断开。');
    if(s.dirty||args.draftFiles){
      const check=endpoint.patchFiles(args.draftFiles||s.document.files,'reloadData');
      if(!check.ok||!check.reload?.accepted)throw Error(check.errors?.join('\n')||'更新后草稿无法挂载。');
    }
    const {scene,seed,arrival,steps}=clip;
    const reply=endpoint.control({op:'replayTo',mounted:true,script:{scene,seed,arrival,steps,trackAudio:true,trackSessions:true}});
    if(!reply.ok||!reply.final||reply.audioOverflow)throw Error(reply.errors?.join('\n')||'更新后的试玩未通过。');
    const reached=reply.final.frame+(reply.sessionTicks?.at(-1)??0);
    if(reached!==clip.recordedTicks)throw Error('只重播到第 '+reached+' 步。请取消重播后重新试载。');
    if(track){
      if(reply.final.scene!==args.scene)throw Error('更新后重播切换了场景，请回到开局再保存。');
      if(input)await sampleInput(endpoint,input.recording);
      else await sample(endpoint,{...initial(app),keys:sequence.keys},true);
    }
    if(instances&&(reply.final.scene!==args.scene||reply.final.entities[instances.id]?.mesh?.instances!==instances.file))
      throw Error('开局未找到散布组，已中止烘焙。');
    brush?.check(true);
    checkMaterial();
    const accepted=await api('ui',{v:1,session:s.session,copy:s.copy,base:s.revision,
      op:'resources.accept',args:{key:args.key}});
    await app.install(accepted,'',{frame,endpoint,clip,reply,lastClip:lastClip||p.lastClip});
    return refreshed(app,args,lastClip,clip,track);
  }catch(error){
    if(!(error instanceof Error))error=Error(String(error));
    error.info??={code:'resource_preview_failed'};
    throw error;
  }finally{
    if(frame&&frame!==p.frame){
      try{endpoint?.stop();}catch(error){app.log(errorLabel(error),true);}finally{frame.remove();}
    }
    app.reloading=false;
    app.busy();
  }
}

function refreshed(app,args,lastClip,clip,track){
  const p=app.player,message='已更新 '+args.count+' 个文件 · '+p.last.scene+' · 第 '+p.ticks+' 步';
  app.toast(message);app.log(message);
  return {files:args.count,ticks:p.ticks,scene:p.last.scene,replayed:clip===lastClip,
    ...(args.assetOperation?{asset:app.state.assetUpdate}:{}),
    ...(args.instances?{id:args.instances.id,file:args.instances.file,recipeFile:args.instances.recipeFile,
      source:args.instances.source,count:args.instances.count}:{}),
    ...(args.material?{file:args.material.file,source:args.material.source}:{}),
    ...(track?{file:track.file,source:track.source}:{})};
}
