// A ticket binds the exact evaluated recipe, disk version, destination and
// draft. The player trials it before publishing either of the two new files.
import {$,$$} from './ui.js';

export function baking(app,s,saved,valid,errorText){
  const dialog=$('#modal'),button=$('#brushBake'),apply=$('[data-action="applyBrush"]',dialog);
  const draft=$('#brushDraft'),hint=$('#brushDraftHint'),output=$('#brushOutput'),data=$('#brushInstances');
  const label=$('#brushFile'),explanation=hint.textContent;
  const options=saved?.instances||{};
  let revision=0,proposal,request,working=false,available=false;

  apply.hidden=!!saved;
  if(saved)button.className='primary';

  function report(message,isError=false){
    label.className=isError?'error':'';
    label.textContent=message;
  }
  function refresh(){
    draft.disabled=button.disabled=working||!available;
    button.textContent=proposal?`确认烘焙 ${proposal.count} 份`:saved?'试算新版本…':'烘焙为实例组…';
  }
  function clear(){
    revision++;proposal=request=null;working=available=false;
    hint.textContent=explanation;output.hidden=true;data.value='';
    report(saved?'重绘 '+saved.id+' · 原文件会保留。':'');
    refresh();
  }
  clear();

  async function preview(list){
    if(!valid()||!available||working||!request)return;
    const turn=revision;
    working=true;refresh();
    report('正在校验模型并试算实例…');
    const reply=await app.op('plan',request,s.revision,e=>{
      if(turn===revision)report(errorText(e),true);
    });
    if(turn!==revision)return;
    working=false;refresh();
    if(!reply)return;
    if(!valid()||reply.revision!==s.revision)return report('草稿已变化，请重新打开工具。',true);
    proposal=reply.instanceDraft;
    const {count,source,bytes,mesh,file,recipeFile}=proposal;
    data.value=JSON.stringify(source);
    $('#brushDraftCopy').textContent='复制实例清单';
    output.hidden=false;
    hint.textContent=`${count} 个实例 · ${mesh.model} · 烘焙后 ${bytes} 字节。也可复制清单，交给 asset instances。`;
    report(`确认后新建 ${file} 与 ${recipeFile}。撤销仅还原场景引用。`);
    refresh();
    if(list){data.focus();data.select();}
  }

  draft.onclick=()=>preview(true);
  button.onclick=async()=>{
    if(!proposal)return preview(false);
    if(!valid()||!available||working)return;
    const info=proposal,content=$('.dialog-body',dialog),close=$$('[data-action="dismiss"]',dialog);
    const stop=close.at(-1),oldText=stop.textContent;
    let cancelled=false,committing=false;
    function abort(e){
      if(e.type==='click'&&!e.target.closest('[data-action="dismiss"]'))return;
      e.preventDefault();e.stopPropagation();
      if(committing)return;
      cancelled=true;
      report('正在中止试载，保留本次绘制。');
      for(const b of close)b.disabled=true;
    }
    content.inert=true;working=true;apply.disabled=true;refresh();
    stop.textContent='中止烘焙';
    dialog.addEventListener('click',abort,true);
    dialog.addEventListener('cancel',abort);
    app.brushSave={
      file:info.file,
      check(commit=false){
        if(cancelled||!valid())throw Error('已中止烘焙，保留本次绘制。');
        if(commit){
          committing=true;
          for(const b of close)b.disabled=true;
          report('试载通过，正在写入新文件…');
        }
      }
    };
    report('正用独立播放器试载，尚未写入工程。');
    let result;
    try{
      result=await app.op('instances.bake',{...request,ticket:info.ticket},s.revision,
        e=>report(cancelled?'已中止烘焙，保留本次绘制。':errorText(e),!cancelled));
    }finally{
      delete app.brushSave;
      dialog.removeEventListener('cancel',abort);
      dialog.removeEventListener('click',abort,true);
      for(const b of close)b.disabled=false;
      stop.textContent=oldText;
      content.inert=false;working=false;
      if(!cancelled)proposal=null;
      apply.disabled=!available;refresh();
    }
    if(result){
      dialog.close();
      app.docks.show('inspector');
      app.toast(`已生成 ${info.count} 个实例和绘制配方。保存场景后生效。`);
    }
  };
  return {
    clear,
    set(args,blocked){
      request={...args,instances:options};
      available=!blocked;
      refresh();
    }
  };
}
