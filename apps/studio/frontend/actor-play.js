// The rehearsal owns a private Windows player. The editor's player stays
// paused on the same draft until a separately reviewed entry switch succeeds.
import {$,esc,errorLabel,num} from './ui.js';

const op='actor.run';
const vector=point=>point?.map(x=>num(x)).join('，')||'—';

export async function trySpawn(desk,entry,heading,solids){
  const {app}=desk,{player,state}=app,scene=player.observer;
  if(app.review.active||app.scenes.foreign){
    app.toast('请先回到当前源场景，结束回看。',true);return;
  }
  const card=state.catalog.find(v=>v.file===entry);
  if(!card){app.toast('请先刷新资源目录。',true);return;}
  try{
    const item=await app.panels.catalog.prepare(card);
    if(app.state.copy!==desk.copy||state.stamp!==app.state.stamp)return;
    desk.dialog.close();
    await app.scenes.pause();
    await scene.finishView();
    if(app.state.view.mode==='game'&&!await app.op('view',{mode:'scene'}))return;
    await app.queue;
    if(app.state.copy!==desk.copy||state.stamp!==app.state.stamp)return;
    const {target,eye}=scene.camera();
    const angle=heading??(360+Math.round(Math.atan2(target[0]-eye[0],target[2]-eye[2])*12/Math.PI)*15)%360;
    scene.placement.begin(item,{heading:angle,spawn:(args,revision)=>preview(desk,{...args,entry},revision,solids)});
  }catch(error){app.error(error);}
}

function obstacles(state,surface){
  const items=[];
  for(const [id,row] of Object.entries(state.document.values.entities)){
    if(id==='actor'||id===surface||row.parent||row.body3d||row.visible===false)continue;
    const mesh=row.mesh;
    if(!mesh||mesh.instances||mesh.animation||!mesh.model)continue;
    const basic=mesh.model==='@cube'||mesh.model==='@sphere'&&new Set(row.scale||[]).size<=1;
    if(basic||/\.(gltf|glb)$/i.test(mesh.model))items.push({id,basic});
  }
  return items;
}

function collisionControls(items,chosen){
  if(!items.length)return '';
  return `<details id="trialBodies"><summary>补充障碍碰撞 · <span id="trialCount">${chosen.length}</span> 件</summary>
    <p class="hint">保留已有碰撞。可另外选至多 32 个静止物件。模型按三角面，方块和球按外形。</p>
    <input type="search" id="trialSearch" aria-label="搜索障碍" placeholder="搜索根对象">
    <div id="trialSolids" class="scroll"></div>
    <button id="trialRefresh">重新试算</button></details>`;
}

function bindBodies(root,items,selection,refresh){
  const host=$('#trialSolids',root);
  if(!host)return ()=>[];
  const chosen=new Set(selection);
  const render=()=>{
    const term=$('#trialSearch').value.trim().toLowerCase();
    const hits=items.filter(item=>item.id.toLowerCase().includes(term));
    host.innerHTML=hits.slice(0,64).map(({id,basic})=>`<label title="${esc(id)}"><input type="checkbox" value="${esc(id)}"
      ${chosen.has(id)?'checked':''}> <span class="clip">${esc(id)}</span> <small>${basic?'形状':'网格'}</small></label>`).join('')+
      (hits.length>64?'仅列前 64 个，请搜索缩小范围。':'');
  };
  $('#trialSearch').oninput=render;
  host.onchange=e=>{
    if(e.target.checked&&chosen.size>=32){e.target.checked=false;return;}
    if(e.target.checked)chosen.add(e.target.value);else chosen.delete(e.target.value);
    $('#trialCount').textContent=chosen.size;
    $('#trialControls').hidden=true;
    $('#trialStatus').textContent='障碍已改变，请重新试算。';
  };
  $('#trialRefresh').onclick=()=>refresh([...chosen]);
  render();
  return ()=>[...chosen];
}

async function preview(desk,args,revision,solids){
  const {app,dialog}=desk;
  if(revision!==app.state.revision||desk.copy!==app.state.copy){app.toast('工作区已更新，请重新选点。');return;}
  const items=obstacles(app.state,args.surface);
  // Small grayboxes usually want their walls. Never turn an entire imported
  // environment into mesh colliders without an explicit selection.
  const boxes=items.filter(x=>x.basic);
  solids??=boxes.length<=12?boxes.map(x=>x.id):[];
  solids=solids.filter(id=>id!==args.surface);
  app.modal('第三人称试跑 · 独立副本',`<div id="actorTrial"><div id="trialFrame">
    <img hidden alt="试跑暂停画面"><p id="trialLoading">正在检查角色、碰撞与出生点…</p></div>
    <p id="trialStatus" role="status"></p>
    <div id="trialSetup"><span class="wrap">${esc(args.surface)}　·　${esc(vector(args.at))} m　·　朝向 ${args.heading}°</span>
      ${collisionControls(items,solids)}</div>
    <p id="trialHint" class="hint">只在临时副本运行控制器。原入口、存档与场景保持不变。</p>
    <div id="trialWarnings"></div></div>`,`<button id="trialPoint">重选落点</button>
    <div id="trialControls" hidden><button id="actorInstall">设为游戏入口…</button>
    <button id="trialRestart" hidden>重新开始</button>
    <button id="trialPlay" class="primary">开始试跑　F5</button></div>`);
  const root=$('#actorTrial'),image=$('#trialFrame img'),status=$('#trialStatus');
  const play=$('#trialPlay'),again=$('#trialRestart'),install=$('#actorInstall');
  let token,timer,playing=false,busy=false,started=false;
  const current=()=>root.isConnected&&dialog.open&&desk.copy===app.state.copy;
  const release=()=>{
    clearTimeout(timer);
    if(token&&app.state.copy===desk.copy&&!app.closed)app.op(op,{action:'close',token},undefined,()=>{});
    token=null;
  };
  const action=name=>app.op(op,{action:name,token},revision,e=>{
    if(current()){status.textContent=errorLabel(e);$('#trialControls').hidden=true;}
  });
  let selected=()=>solids;
  const choose=()=>trySpawn(desk,args.entry,args.heading,selected());
  $('#trialPoint').onclick=choose;
  const shortcuts=e=>{
    if(!current()||!['F5','F6','F8'].includes(e.code))return;
    e.preventDefault();e.stopPropagation();
    if(!e.repeat&&!$('#trialControls').hidden&&playing===(e.code!=='F5'))play.click();
  };
  // Disabling a focused transport button can move focus to the document.
  // Keep the shortcuts scoped to this live preview even across that move.
  document.addEventListener('keydown',shortcuts,true);
  dialog.addEventListener('close',()=>{document.removeEventListener('keydown',shortcuts,true);release();},{once:true});
  let error;
  const result=await app.op(op,{...args,solids,action:'open'},revision,e=>error=e);
  token=result?.token;
  if(!current()){release();return;}
  if(!result){$('#trialLoading').textContent=errorLabel(error);return;}
  const draw=report=>{
    image.src=report.png;image.hidden=false;
    $('#trialLoading').hidden=true;
    const s=report.sample;
    status.textContent=`第 ${s.ticks} 帧　${s.grounded?'站在 '+s.ground:'离地'}${s.wall?'　碰到 '+s.wall:''}　·　脚点 ${vector(s.feet)} m　·　${num(s.speed)} m/s`;
  };
  const render=()=>{
    play.textContent=playing?'暂停取帧　F8':started?'继续试跑　F5':'开始试跑　F5';
    again.hidden=!started;
    install.hidden=playing||!result.canInstall;
    $('#trialSetup').hidden=playing;
    $('#trialFrame').classList.toggle('running',playing);
    if(playing)status.textContent='独立窗口试玩中。按 F8 暂停，在这里查看游戏画面和脚点。';
  };
  const poll=async()=>{
    if(!current()||!playing||busy)return;
    const live=await action('status');
    if(!current()||!playing||busy||!live)return;
    if(!live.running){
      status.textContent='试跑窗口已关闭，可以重新选点。';$('#trialControls').hidden=true;return;
    }
    if(live.opened||live.paused)change('hold');
    else timer=setTimeout(poll,500);
  };
  async function change(name){
    if(busy||!current())return;
    busy=true;
    clearTimeout(timer);
    play.disabled=again.disabled=install.disabled=true;
    const data=await action(name);
    busy=false;
    if(!current()||!data)return;
    play.disabled=again.disabled=install.disabled=false;
    playing=name!=='hold';started=true;
    if(playing)timer=setTimeout(poll,500);else draw(data);
    render();
  }
  draw(result);
  render();
  const issues=[result.spawn.issue,...result.reasons].filter(Boolean);
  $('#trialWarnings').innerHTML=issues.map(text=>`<p class="warning">${esc(text)}</p>`).join('')+
    (result.replacesStandIn?'<p>试跑副本用可玩角色替换了已放置的同名 actor。</p>':'')+
    (result.canInstall?'':`<details><summary>已有玩法脚本？查看接入步骤</summary>
      <p>1. 将第三人称运动模板的 Lua 模块复制到入口同目录。先把模板 main.lua 改名为 controller.lua，保留自己的脚本。</p>
      <p>2. 复制模板的 assets/sound/step.wav，将它加入 preload。合并下方配置，保留原有按键和玩法。场景中保留地面碰撞。</p>
      <p>3. 在入口加载时写 <code>local movement = require("controller")</code>。在角色所在场景的 start、update、afterPhysics 和 draw 内分别调用 movement 的同名函数，参数不变。</p>
      <details><summary>场景角色与 game.json 控制参数</summary>
        <pre class="scroll">${esc(JSON.stringify({prefabs:{actor:{source:args.entry}},entities:[{id:'actor',prefab:'actor',position:result.at,rotation:[0,args.heading,0]}]},null,2))}</pre>
        <pre class="scroll">${esc(JSON.stringify({config:result.config},null,2))}</pre>
      </details></details>`);
  $('#trialHint').textContent=`WASD 移动 · 空格跳跃 · Shift 冲刺 · 拖动转视角 · R 重来。新增 ${Object.keys(result.addedColliders).length} 个碰撞体，仅在副本生效。`;
  selected=bindBodies(root,items,solids,ids=>{
    release();dialog.close();
    dialog.addEventListener('close',()=>preview(desk,args,revision,ids),{once:true});
  });
  $('#trialControls').hidden=!result.spawn.ok;
  play.onclick=()=>change(playing?'hold':started?'resume':'start');
  again.onclick=()=>change('start');
  install.onclick=()=>reviewEntry(desk,result);
}

export async function entryHistory(desk){
  const {app}=desk;
  if(!app.state.host?.features.includes(op))return;
  const info=await app.op(op,{action:'receipt'},undefined,e=>app.log(errorLabel(e),true));
  if(!desk.valid()||!info?.restore)return;
  const button=$('#assetRestoreEntry');
  button.hidden=false;
  button.onclick=()=>reviewEntry(desk,info.restore);
}

function reviewEntry(desk,result){
  const {app,dialog}=desk,restore=!!result.receipt;
  const previous=[...dialog.childNodes];
  const old=result.previous,next=result.next;
  const label=restore?'恢复原入口':'创建并切换入口';
  app.modal(restore?'恢复原入口':'将角色试跑设为游戏入口',`<div class="wrap" id="actorEntry">
    <p>${restore?'把 game.json 恢复到切换之前。保留新场景、控制脚本和所有资源。':
      '把这组出生点、碰撞和朝向保存到新场景，创建独立控制脚本和脚步声，更新 game.json 的入口、控制参数与预载。'}</p>
    <h3>当前</h3><code>${esc(old.scene)}　·　${esc(old.script)}</code>
    <h3>切换后</h3><code>${esc(next.scene)}　·　${esc(next.script)}</code>
    <p>${restore?'后续启动将回到原场景。':'原场景与脚本保持不变。可在「导入与管理」恢复入口，恢复前请保持 game.json 不变。'}</p>
    <details><summary>${restore?'保留':'新建'} ${result.files.length} 个文件</summary>
      <code>${result.files.map(esc).join('<br>')}</code></details>
    ${result.resetHistory.length?`<p class="warning">本次重新载入会重置以下场景的撤销历史<br>${result.resetHistory.map(esc).join('<br>')}</p>`:''}
    ${app.state.dirty?'<p class="warning">请先保存草稿，再切换入口。</p>':''}</div>`,
    `<button id="actorEntryBack">${restore?'返回资源':'返回试跑'}</button><button id="confirmActorEntry" class="primary" ${app.state.dirty?'disabled':''}>${label}</button>`);
  $('#actorEntryBack').onclick=()=>{
    dialog.replaceChildren(...previous);
    $(restore?'#assetRestoreEntry':'#trialPlay')?.focus({preventScroll:true});
  };
  $('#confirmActorEntry').onclick=async event=>{
    if(!event.isTrusted||app.state.copy!==desk.copy)return;
    event.currentTarget.disabled=true;
    const args=restore?{receipt:result.receipt}:{token:result.token,planHash:result.planHash};
    dialog.close();
    app.busy('正在试载新入口…');
    let outcome,error;
    try{
      outcome=await app.op('resources.actor.entry',{...args,resetHistory:!!result.resetHistory.length},result.revision,e=>error=e);
    }finally{app.busy('');}
    if(app.closed||app.state.copy!==desk.copy||dialog.open)return;
    const receipt=outcome?.result?.asset;
    if(!receipt){app.error(error||Error('切换未完成，请检查资源更新。'));return;}
    app.toast(restore?'已恢复原入口 · '+next.scene:'已设为游戏入口 · F5 试玩 · 在「导入与管理」可恢复原入口');
    app.log(label+' · '+receipt.receipt);
  };
}
