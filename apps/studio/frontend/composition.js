// The browser asks the same planner as the CLI for stable IDs, copied
// descendants and local transforms. Only the final compose changes the draft.
import {$,btn,esc,errorLabel} from './ui.js';
import {array} from './arrays.js';
import {scatter} from './scatter.js';

function errorText(error){
  const info=error.info;
  if(info?.code==='too_many_entities'&&info.limit!=null)return '所选组展开后有 '+info.nodes+' 个节点，最多新增 '+info.limit+' 份。';
  if(info?.code==='too_many_entities'&&info.size)return errorLabel(error)+' 每份有 '+info.size+' 个对象。';
  return errorLabel(error);
}

export async function compose(app,action,drop){
  const {player}=app,scene=player.observer;
  if(!player.api||!player.last||scene.drag||$('#modal').open)return;
  if(app.review.active){app.toast('先结束回看，再编辑场景。');return;}
  scene.cancelPlace();scene.exitFlight();
  await scene.finishView();
  await app.queue;
  await app.mounting;
  if(drop&&(drop.revision!==app.state.revision||drop.copy!==app.state.copy)){
    app.toast('拖动期间工作区已刷新，请重新挂接。',true);return;
  }
  if(app.state.view.mode==='game'&&!await app.op('view',{mode:'scene'}))return;
  const s=app.state,ids=drop?.ids||s.selectedIds;
  if(s.dimension!=='3d'||!ids.length||!ids.every(id=>Object.hasOwn(s.document.values.entities,id))){
    app.toast('请先选择场景中的三维对象。');return;
  }
  if(s.content!==player.content||player.last.scene!==s.editorScene){
    app.toast('请先回到当前草稿的开局场景。',true);return;
  }
  const child=ids.map(id=>s.document.instances?.[id]).find(m=>m?.path&&!ids.includes(m.root));
  if(child){
    app.toast('请在检查器返回实例根 '+child.root+'，再调整整个实例。');
    return;
  }
  if(!player.native||player.playing||player.stopped)await player.operate('pause');
  if((action==='array'||action==='scatter')&&!await scene.instances.ready(s.document.values.entities,ids))return;
  if(['group','ungroup','detach','reparent'].includes(action)){
    if(action==='ungroup'&&ids.length!==1){app.toast('请选择一个要解散的空父级。');return;}
    const args=action==='group'?{group:{ids}}:action==='ungroup'?{ungroup:{id:ids[0]}}:
      {reparent:{ids,parent:drop?.parent||''}};
    if(action==='ungroup'&&Object.hasOwn(s.document.source.entities,ids[0])){
      const plan=await app.op('plan',args);
      if(!plan||app.state.revision!==s.revision||plan.revision!==s.revision||$('#modal').open)return;
      app.modal('解散已保存的组',`<p class="wrap">移除空父级 <code>${esc(ids[0])}</code>，保留 ${plan.moved.length} 个直接子对象和它们的后代。</p>
        <p>如果脚本按 ID 引用这个组，请先将子对象拖出并保留父级。</p>`,
        btn('dismiss','','取消','取消')+btn('confirmUngroup','','保留所有子级','解散组','primary'));
      let confirmed=false;
      const dialog=$('#modal');
      await new Promise(resolve=>{
        dialog.addEventListener('close',resolve,{once:true});
        $('[data-action="confirmUngroup"]',dialog).onclick=()=>{confirmed=true;dialog.close();};
      });
      if(!confirmed)return;
    }
    const result=await app.op('compose',args,s.revision);
    if(result&&!player.failure){
      const label=action==='group'?'已编组 '+result.parent:action==='ungroup'?'已解散 '+ids[0]:
        result.parent?'已挂到 '+result.parent:'已移至场景根';
      app.toast(label+' · 已保留世界姿态，Ctrl + Z 撤销。');
    }
  }else if(action==='duplicate'){
    const result=await app.op('compose',{copy:{ids}},s.revision);
    if(result&&!player.failure){
      app.docks.show('inspector');
      const joints=result.createdJoints?' 和 '+result.createdJoints.length+' 个关节':'';
      app.toast('已原位复制 '+result.created.length+' 个对象'+joints+'。当前选中副本。');
    }
  }else if(action==='remove')await remove(app,s);
  else if(action==='redrawBrush'){
    const saved=await app.op('instances.read',{id:s.selection},s.revision);
    if(!saved||app.state.revision!==s.revision||saved.revision!==s.revision||$('#modal').open)return;
    scatter(app,s,errorText,saved);
  }
  else if(action==='scatter')scatter(app,s,errorText);
  else array(app,s,errorText);
}

async function remove(app,s){
  const args={remove:{ids:s.selectedIds,subtree:true}},plan=await app.op('plan',args);
  if(!plan||app.state.revision!==s.revision||plan.revision!==s.revision||$('#modal').open)return;
  const n=plan.removals.length,extra=n-s.selectedIds.length;
  const linked=plan.jointRemovals||[];
  if(linked.length)args.remove.joints=true;
  const list=plan.removals.map(id=>`<li><code>${esc(id)}</code>${s.selectedIds.includes(id)?'':' <small>子对象</small>'}</li>`).join('');
  app.modal('从场景草稿移除 '+n+' 个对象',`
      ${extra?`<p class="warning">包含 ${extra} 个未直接选中的子对象。</p>`:''}
      <ul class="remove-list scroll">${list}</ul>
      ${linked.length?`<p class="warning">一并移除 ${linked.length} 个关节</p>
      <ul class="remove-list scroll">${linked.map(id=>'<li>'+esc(id)+'</li>').join('')}</ul>`:''}
      <p>资源文件和预制体定义会保留。脚本和自定义属性中的 ID 引用需另行核对。</p>
      <p class="hint">Ctrl + Z 可恢复。保存前请检查试玩结果。</p><div class="error" id="removeError"></div>`,
    btn('dismiss','','取消','取消')+btn('confirmRemove','','确认从草稿移除','移除 '+n+' 项','danger'));
  const apply=$('#modal [data-action="confirmRemove"]'),error=$('#removeError');
  apply.onclick=async()=>{
    apply.disabled=true;
    if(await app.op('compose',args,s.revision,e=>error.textContent=errorText(e)))$('#modal').close();
  };
}
