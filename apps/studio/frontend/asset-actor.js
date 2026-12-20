// A GLB stays in place. Only the server's reviewed JSON set can be published.
import {$,$$,esc,errorLabel} from './ui.js';

const operation='resources.actor';

export function actorNotice(state,file,data){
  if(!file.endsWith('.prefab.json')||!data.dependencies.some(v=>v.kind==='locomotion'))return '';
  const active=state.document?.files?.[state.editorScene]?.prefabs?.actor?.source;
  if(!active||active===file&&!state.document?.files?.['game.json']?.config?.motion)
    return state.host?.features.includes('actor.run')?
    '<p class="fbx-receipt"><button id="actorRun" class="primary">在此场景试跑</button>　选地面与朝向，原场景保持不变。</p>':
    '<p class="hint">请在 Windows 三维工作台选择地面试跑，或在第三人称运动场景换用此角色。</p>';
  if(active===file)return '<p class="fbx-receipt">当前场景正在使用该角色。</p>';
  return '<p class="fbx-receipt"><button id="actorTry">换用此角色…</button>　预演当前场景草稿中的主角变更</p>';
}

export async function tryActor(desk,entry){
  const back=()=>desk.inspect(entry);
  const plan=await desk.read(operation,{entry},'正在核对角色、挂点与动作图',back);
  if(!plan)return;
  const {app}=desk;
  desk.paint(`<div class="scroll fbx-preview" id="actorSwitch">
    <h2>试用角色<small>${esc(plan.scene)} · 草稿</small></h2>
    <h3>当前来源</h3><code>${esc(plan.previous)}</code><p>${esc(plan.previousModel)}</p>
    <h3>新来源</h3><code>${esc(plan.entry)}</code><p>${esc(plan.model)}</p>
    <p>${plan.hit?'包含受击与起身':'不含受击物理'}　${plan.clips.length} 个控制动作</p>
    <code>${plan.clips.map(esc).join(' · ')}</code>
    ${plan.jabRoot?`<p>出拳根骨　<code>${esc(plan.jabRoot)}</code></p>`:''}
    ${plan.mantle?.next?`<p>披风挂点　<code>${esc(plan.mantle.next)}</code>　请检查肩部与腿部碰撞。</p>`:
      plan.mantle?.previous?'<p class="warning">新角色没有配置披风挂点，试穿快捷键将停用。其他控制不受影响。</p>':''}
    ${plan.sockets.length?`<p class="warning">请复核挂点位置 · ${plan.sockets.map(esc).join('、')}</p>`:''}
    <p>只调整场景中 actor 的预制件来源，保留位置和朝向。按 F5 试玩，检查脚底、跳跃和碰撞。未保存前源文件不变。</p>
    </div><div class="fbx-confirm"><div class="asset-approve fbx-buttons">
    <button id="actorCancel">返回预制件</button><span class="push"></span>
    <button id="actorUse" class="primary">试用到场景草稿</button></div></div>`);
  $('#actorCancel').onclick=back;
  $('#actorUse').onclick=async e=>{
    if(!e.isTrusted||!desk.valid())return;
    desk.dialog.close();
    let error;
    const reply=await app.op('actor.use',{entry,planHash:plan.planHash},plan.revision,e=>error=e);
    if(app.closed||app.state.copy!==desk.copy||desk.dialog.open)return;
    if(!reply){
      const next=desk.reopen();
      next.problem(error,()=>tryActor(next,entry));
      return;
    }
    app.toast('已切换草稿角色。按 F5 试玩，Ctrl+Z 撤销。');
  };
}
const failures={
  actor_clip:'请检查动作是否选全、重复或时长异常。',actor_direction:'移动循环需面向角色正前方（+Z）。',
  actor_motion:'这个动作会直接移动根骨，请先用 asset root-motion 提取位移。',
  actor_jab_root:'出拳根骨应位于骨盆之上，带动头部与双臂并避开下肢。',
  ragdoll_joint:'请使用唯一的关节名，或用 #索引 指定重名骨骼。',
  exists:'该目录已经存在。请输入新的角色目录。',actor_path:'请使用 assets/ 下不含特殊字符的新目录。',
  source_conflict:'工程有新修改，请先检查资源更新。'
};

function hint(error){
  const e=error?.info||{};
  return [failures[e.code]||errorLabel(error),e.clip,e.role,e.node,e.path,
    e.code==='actor_jab_root'&&e.available?.join('、'),
    e.code==='ragdoll_joint'&&e.candidates?.map(i=>'#'+i).join('、')].filter(Boolean).join(' · ');
}

function fields(clips){
  const select=(name,label,v,empty='请选择')=>`<label><span>${label}</span>
    <select data-role="${name}"><option value="">${empty}</option>
    ${clips.map(c=>`<option value="${esc(c)}"${v===c?' selected':''}>${esc(c)}</option>`).join('')}</select></label>`;
  const guess=(...names)=>names.map(n=>clips.find(c=>c.toLowerCase()===n)).find(Boolean);
  const cycles=[guess('walk','walk_loop'),guess('jog','jog_fwd_loop','run','run_loop'),
    guess('sprint','sprint_loop')].filter(Boolean);
  const rise=[guess('crawl_exit'),guess('groundsit_exit')].filter(Boolean);
  const group=(role,label,items,min)=>`<div class="actor-roles">
    ${Array.from({length:Math.max(items.length,min)},(_,i)=>select(role,label+' '+(i+1),items[i],i<min?'请选择':'不使用')).join('')}
    <button data-add="${role}" data-label="${label}">＋ 添加${label}</button></div>`;
  return {
    html:select('idle','站立',guess('idle_loop','idle'))+select('jump','空中循环',guess('jump_loop','air_loop'))+
      `<h3>向前移动 · 至少两种速度</h3>${group('clip','步态',cycles,2)}
      <h3>可选动作</h3>${select('jab','出拳',guess('punch_jab'),'不使用')}
      ${group('rise','起身',rise,0)}<p class="hint">选择起身动作会生成受击物理配置。</p>`,
    add(button){
      const {add,label}=button.dataset;
      const n=$$('select',button.parentElement).length+1;
      button.insertAdjacentHTML('beforebegin',select(add,label+' '+n,undefined,'不使用'));
      button.disabled=n>=(add==='rise'?16:63);
      button.previousElementSibling.querySelector('select').focus();
    }
  };
}

function options(){
  const list=role=>Array.from($$('select[data-role="'+role+'"]'),v=>v.value).filter(Boolean);
  const lines=name=>$('#actor-'+name).value.split('\n').map(x=>x.trim()).filter(Boolean);
  return {out:$('#actorOut').value.trim(),idle:list('idle')[0]||'',jump:list('jump')[0]||'',
    clip:list('clip'),jab:list('jab')[0],jabRoot:$('#actor-jab-root').value.trim()||undefined,
    rise:list('rise'),hide:lines('hide'),map:lines('map'),axis:lines('axis')};
}

const warnings={
  'No keyed spine was identified. Check the upper-body mask or set --jab-root.':'未识别到带旋转关键帧的脊椎，请核对出拳根骨。',
  'The controller speed cap prevents reaching the fastest gait.':'当前控制器的速度上限低于最快步态。',
  'Check scale and floor origin. Idle geometry should touch Y=0.':'站立时脚底可能离地或穿地，请核对模型原点和尺寸。'
};

function report(fit){
  const speeds=fit.gait.clips.map(v=>`<div class="actor-speed"><code>${esc(v.clip)}</code>
    <span>${v.speed.toFixed(2)} 米/秒</span><span>${v.speedSource==='support'?'足部推算':'动作标记'}</span></div>`);
  const meters=fit.bounds.max[1]-fit.bounds.min[1];
  const jab=fit.prefab.properties.locomotion.jab;
  const notes=fit.warnings.map(v=>`<p class="warning">${esc([v.clip,v.side,warnings[v.message]||v.message].filter(Boolean).join(' · '))}</p>`);
  return `<h2>角色试算<small>尚未写入工程</small></h2>
    <p>站立高度 ${meters.toFixed(2)} 米　${Object.keys(fit.joints).length} 个关节映射　${fit.physics?'受击与起身':'无受击物理'}</p>
    ${speeds.join('')}<p class="hint">${esc(fit.landing.jump)} · ${fit.landing.lead==='right'?'右':'左'}脚先落地</p>
    ${jab?`<p>出拳根骨　<code>${esc(jab.root)}</code>　·　${esc(jab.clip)}</p>`:''}
    ${notes.join('')}
    <details><summary>复核关节与网格</summary><p>${fit.visibleMeshes.map(esc).join('、')}</p>
    ${Object.entries(fit.joints).map(([k,v])=>`<code>${esc(k)} → ${esc(v)}</code><br>`).join('')}</details>
    <h3>将创建 ${fit.files.length} 个文件</h3>${fit.files.map(f=>`<div><code>${esc(f)}</code></div>`).join('')}
    <p class="hint">先在隔离副本中试载资源。成功后写入新目录，保留原模型和当前场景。新预制件需第三人称控制脚本驱动。</p>`;
}

export async function makeActor(desk,file){
  const data=await desk.read(operation,{file},'正在读取骨架与动作',()=>desk.inspect(file));
  if(!data)return;
  const roles=fields(data.clips);
  desk.paint(`<div class="scroll fbx-preview" id="actorPreview"><div id="actorSettings">
    <h2>制作第三人称角色<small>${data.joints} 关节 · ${data.clips.length} 动作</small></h2>
    <code>${esc(file)}</code>
    <p class="hint">请核对按名称预选的动作。模型应使用米制、正面朝 +Z，移动循环保持原地。</p>
    <label><span>新目录</span><input type="text" id="actorOut" value="${esc(data.out)}"></label>
    ${roles.html}<details><summary>骨骼映射、受击轴与隐藏节点</summary>
    <p class="hint">每行一个，留空使用自动映射。</p>
    <label><span>出拳根骨</span><input type="text" id="actor-jab-root" placeholder="可选 · 关节名或 #索引"></label>
    <label><span>骨骼映射</span><textarea id="actor-map" placeholder="pelvis=Hips"></textarea></label>
    <label><span>局部轴</span><textarea id="actor-axis" placeholder="left.calf=1,0,0"></textarea></label>
    <label><span>隐藏节点</span><textarea id="actor-hide" placeholder="Helmet"></textarea></label></details>
    </div><div id="actorReport" hidden></div></div>
    <div class="fbx-confirm"><div class="warning scroll" id="actorIssue" role="alert"></div>
    <div class="asset-approve fbx-buttons"><button id="actorBack">返回模型</button>
    <span class="push"></span><button class="primary" id="actorFit">试算角色</button>
    <button class="primary" id="actorCreate" hidden>试载并创建</button></div></div>`);
  const editor=$('#actorSettings'),preview=$('#actorReport'),issue=$('#actorIssue'),back=$('#actorBack');
  const check=$('#actorFit'),create=$('#actorCreate');
  let review;
  const toggle=ready=>{
    editor.hidden=check.hidden=ready;
    preview.hidden=create.hidden=!ready;
    back.textContent=ready?'调整动作':'返回模型';
    $('#actorPreview').scrollTop=0;
    issue.textContent='';
  };
  back.onclick=()=>editor.hidden?toggle(false):desk.inspect(file);
  for(const b of $$('[data-add]',editor))b.onclick=()=>roles.add(b);
  check.onclick=async()=>{
    check.disabled=true;
    const fit=options();
    issue.textContent='正在测量移动速度与足底接触…';
    let error;
    review=await desk.app.op(operation,{file,fit},undefined,e=>error=e);
    if(!desk.valid()||!editor.isConnected)return;
    check.disabled=false;
    if(!review){issue.textContent=hint(error);return;}
    if(JSON.stringify(options())!==JSON.stringify(fit)){issue.textContent='选项已改变，请重新试算。';return;}
    preview.innerHTML=report(review.fit);
    toggle(true);
  };
  create.onclick=async e=>{
    if(!e.isTrusted||!desk.valid()||create.disabled||!editor.hidden||!review?.ticket)return;
    const {app}=desk;
    create.disabled=true;
    desk.dialog.close();
    app.busy('正在试载角色资源…');
    let reply,error;
    try{reply=await app.op('resources.actor.create',{ticket:review.ticket},review.revision,e=>error=e);}
    finally{app.busy('');}
    if(app.closed||app.state.copy!==desk.copy||desk.dialog.open)return;
    const result=reply?.result?.asset;
    if(!result){
      const next=desk.reopen();
      next.problem(error,()=>makeActor(next,file));
      return;
    }
    desk.reopen(result.entry);
    app.toast('已创建角色 · '+result.entry);
  };
}
