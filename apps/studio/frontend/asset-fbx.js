// Source selection and inspection are read-only. The confirmation below
// sends one opaque ticket, never a program, command line or local source path.
import {$,$$,esc,icon} from './ui.js';
import {bytes} from './asset-import.js';

const op='resources.fbx',pageSize=30;
const states={missing:'等待导入',textures:'核对贴图',current:'已是最新',stale:'来源有更新',
  untracked:'未确认模型归属',modified:'目标被外部修改'};
const reasons={source:'源文件',recipe:'配方',textures:'贴图',blender:'Blender',importer:'导入器',validation:'模型检查规则'};
const line=(text,style='hint')=>`<p class="${style}">${esc(text)}</p>`;
const registerButton='<button id="fbxRegister">登记团队素材…</button>';
const credits=(...values)=>{
  const notices=[...new Set(values.filter(Boolean))];
  return notices.length?`<details><summary>模型署名</summary><pre class="wrap">${esc(notices.join('\n'))}</pre></details>`:'';
};
const labels={invalid_fbx:'需要二进制 FBX 7.x。请先核对版本及文件完整性。',invalid_recipe:'请核对配方和映射。',
  invalid_import_lock:'共享导入记录不完整。请从版本管理中恢复与模型相配的锁文件。',
  missing_imports:'找不到指定的导入清单。请核对工程内的相对路径，或留空自动检查 art/imports.json。',
  unverified_import:'现有模型与导入记录不一致。请在最初导入模型的工作站检查来源和输出。',
  fbx_conversion:'动作、骨骼或贴图未通过转换检查。',changed:'导入时源文件、配方或目标发生了变化。请重新检查。',
  missing_source:'找不到源模型或配方引用的贴图。只接受配方目录和子目录下的文件。',
  blender_failed:'Blender 导入失败。请确认版本在 5.0 以上，动作和贴图命名有效。'};

export function conversionNotice(update){
  const rows=update.warnings||[];
  const unused=[...new Set(rows.filter(r=>r.message==='Attribute is not sampled by Ifscape')
    .map(r=>r.path?.split('/').at(-1)).filter(Boolean))];
  return `<p class="fbx-receipt">已从 <code>${esc(update.recipe)}</code> 转换
      <button id="fbxReopen">检查源文件</button>${update.imports?'':registerButton}</p>
    ${update.imports?line('已同步共享记录　'+update.imports):''}
    ${credits(update.copyright)}
    ${update.backup?`<details><summary>旧模型的本机备份</summary><code>${esc(update.backup)}</code></details>`:''}
    ${rows.length?`<details><summary>转换提示 · ${rows.length} 处${unused.length?'　渲染时忽略 '+esc(unused.join('、')):''}</summary>
      ${rows.map(row=>`<p class="warning">${esc(row.message)}<br><code>${esc(row.path)}</code></p>`).join('')}</details>`:''}`;
}

export function listFbx(desk){
  const panel=desk.paint(`<h2>FBX 导入与更新</h2>
    <p>把受信任的二进制 FBX 和贴图放在工程 <code>art/</code> 下。选择源文件可核对单位、骨骼、贴图和动作。点选配方可检查后续修改。</p>
    <label class="filter">${icon('search',14)}<input id="fbxSearch" type="search" spellcheck="false"
      placeholder="筛选 art/ 下的模型和配方" aria-label="筛选 FBX 与配方"></label>
    <div id="fbxFiles"></div>`);
  const input=$('#fbxSearch',panel),files=$('#fbxFiles',panel);
  let token,delay;
  const scan=async(offset=0)=>{
    const next=token={};
    let issue;
    const result=await desk.app.op(op,{query:input.value,offset,limit:pageSize},undefined,e=>issue=e);
    if(!desk.valid()||!files.isConnected||next!==token)return;
    if(!result){desk.problem(issue,()=>listFbx(desk));return;}
    files.innerHTML=result.items.map(({file,recipe,bytes:size})=>`<button class="asset-edge" data-fbx="${esc(file)}">
      <span>${recipe?'配方':'模型'}</span><div><code>${esc(file)}</code></div><small>${bytes(size)}</small></button>`).join('')||
      line(input.value?'未找到匹配的来源。':'还没有 FBX 来源。可先将文件复制到 art/，例如 art/hero/hero.fbx。');
    files.insertAdjacentHTML('beforeend',desk.pages(offset,pageSize,result.total));
    for(const b of $$('[data-fbx]',files))b.onclick=()=>reviewFbx(desk,{file:b.dataset.fbx});
    for(const b of $$('[data-page]',files))b.onclick=()=>scan(+b.dataset.page);
  };
  input.oninput=()=>{clearTimeout(delay);token={};delay=setTimeout(()=>{if(input.isConnected)scan();},150);};
  input.focus();scan();
}

export async function registerFbx(desk,file,imports=''){
  const back=()=>reviewFbx(desk,{file});
  const marker=desk.paint(line('正在核对模型、配方和本机导入记录…')).firstElementChild;
  let issue;
  const args={file,register:true,...(imports?{imports}:{})};
  const plan=await desk.app.op(op,args,undefined,e=>issue=e);
  if(!desk.valid()||!marker.isConnected)return;
  if(!plan){diagnostics(desk,issue,back);return;}
  const labels={append:'追加一项',update:'更新记录',create:'新建'};
  desk.paint(`<div class="scroll fbx-preview">
    <h2>登记团队素材<small>${plan.files.length?'等待确认':'已登记'}</small></h2>
    <p>将导入记录保存在工程里。其他工作站签出后，可沿用已经核验的模型。</p>
    <h3>${esc(plan.output)}</h3>
    <code>SHA-256　${esc(plan.sha256)}</code>
    ${line('配方　'+plan.recipe)}${line('来源　'+plan.source+'　·　'+plan.textures+' 张外部贴图')}
    <label class="asset-rename">导入清单<input id="fbxRegisterPath" spellcheck="false" value="${esc(plan.imports)}"></label>
    <h3>${plan.files.length?'本次写入':'文件保持不变'} · 登记后共 ${plan.count} 项</h3>
    ${plan.files.map(v=>`<p><span class="fbx-receipt">${labels[v.action]}</span>　<code>${esc(v.file)}</code></p>`).join('')}
    ${line('此操作只在本地写入清单和校验记录。模型和源件保持原样。请把清单、校验记录、配方、源件、贴图和 GLB 一起纳入版本管理。')}
    </div><div class="fbx-confirm"><div class="asset-approve fbx-buttons">
    <button id="fbxReturn">返回配方</button><span class="push"></span>
    <button id="fbxReplan">重新预演</button>
    ${plan.ticket?'<button id="fbxConfirm" class="primary">确认登记</button>':''}
    </div></div>`);
  const path=$('#fbxRegisterPath'),accept=$('#fbxConfirm'),preview=$('#fbxReplan');
  $('#fbxReturn').onclick=back;
  path.oninput=()=>{
    if(accept)accept.disabled=path.value.trim()!==plan.imports;
    preview.classList.toggle('primary',!accept||accept.disabled);
  };
  preview.onclick=()=>registerFbx(desk,file,path.value.trim());
  if(accept)accept.onclick=async event=>{
    if(!event.isTrusted||accept.disabled||!desk.valid())return;
    accept.disabled=preview.disabled=$('#fbxReturn').disabled=true;
    path.readOnly=true;
    const reply=await desk.app.op('resources.fbx.register',{ticket:plan.ticket},plan.revision,e=>issue=e);
    if(!desk.valid()||!accept.isConnected)return;
    if(!reply?.result?.registration){diagnostics(desk,issue,()=>registerFbx(desk,file,imports));return;}
    desk.app.toast('已登记到 '+plan.imports);
    return reviewFbx(desk,{file,imports:plan.imports});
  };
}

function requirement(row){
  if(row.path?.startsWith('/budget/')&&Number.isFinite(row.limit))return `超出预算，实际 ${row.actual}，上限 ${row.limit}`;
  if(row.path==='/nodes'&&row.node)return '未找到挂点「'+row.node+'」';
  if(row.path==='/materials'&&row.material)return '未找到材质槽「'+row.material+'」';
  if(row.path==='/animations'&&row.animation)return '未找到动作「'+row.animation+'」';
  if(row.animation&&Number.isFinite(row.expected)&&Number.isFinite(row.actual)){
    return `动作「${row.animation}」时长为 ${row.actual} 秒，要求 ${row.expected} 秒`;
  }
  return row.message;
}

function diagnostics(desk,e,back,output){
  const info=e?.info||{};
  if(info.code==='preflight_failed'&&info.issues?.length){
    const text='模型未通过配方检查，本次没有写入。请核对模型和配方中的要求。';
    const issues=info.issues.map(row=>({...row,message:requirement(row)}));
    desk.problem(Object.assign(Error(text),{info:{...info,file:output||info.file,message:text,issues}}),back);
    return;
  }
  const broken=row=>row.model===output&&['clip','node'].includes(row.kind);
  if(info.code==='fbx_bindings'||info.code==='invalid_resources'&&info.issues?.some(broken)){
    const text='新模型无法满足下列引用，原文件已保留。请在配方的 fbx.rename 中沿用动作名，恢复节点名，或先导入为新模型。';
    const issues=info.issues.map(row=>broken(row)?{
      ...row,file:(row.draft?'未保存草稿 · ':'')+row.file,
      message:row.kind==='clip'?'未找到动作「'+row.name+'」':'节点「'+row.name+'」不存在、重名或不在默认场景中'
    }:row);
    desk.problem(Object.assign(Error(text),{info:{...info,message:text,issues}}),back);
    return;
  }
  if(labels[info.code]){
    const text=labels[info.code];
    const extra=info.detail||info.message||e.message;
    e=Object.assign(Error(text),{info:{...info,message:text,issues:[
      ...(info.issues||[]),{path:info.path,message:extra}]}});
  }
  desk.problem(e||Error('未收到结果。请检查资源更新。'),back);
}

function overview(info,imports){
  const {fbx,status}=info,{up,forward}=fbx.importAxes;
  const unit=fbx.metersPerUnit===1?'米':fbx.metersPerUnit===.01?'厘米':fbx.metersPerUnit+' 米 / 单位';
  const scale=info.value.fbx?.scale;
  return `<h2>${esc(info.source.split('/').at(-1))}<small id="fbxState">${info.checkOnly?'等待复查':states[status]}</small></h2>
    <code>${esc(info.source)}</code>
    <div class="asset-counts">${esc(unit)}${scale?' × '+scale:''}　${esc(up)} 向上 · ${esc(forward)} 向前
     　${fbx.joints} 骨骼　${fbx.takes.length} 动作　${fbx.textures.length} 贴图</div>
    ${credits(fbx.copyright,info.value.copyright)}
    ${status==='stale'?line('有变化的输入　'+info.changes.map(k=>reasons[k]||k).join('、'),'warning'):''}
    ${info.checkOnly?line('本次只需按新要求复查现有 GLB。通过后更新导入记录，模型保持原样。'):''}
    ${status==='untracked'||status==='modified'?line('已保护现有 GLB。请换用新的输出路径，或在命令行核对旧模型和导入记录。','warning'):''}
    <label class="asset-rename">模型输出<input id="fbxOutput" spellcheck="false" value="${esc(info.output)}" ${info.existing?'readonly':''}></label>
    <small>${info.existing?'沿用配方':'将新建配方'}　<code>${esc(info.recipe)}</code></small>
    ${info.existing?`<details id="fbxSet"><summary>${info.imports?'共享导入记录　'+esc(info.imports):'本机记录 · 指定共享清单'}</summary>
      <label class="asset-rename">导入清单<input id="fbxImports" spellcheck="false" value="${esc(imports||'')}" placeholder="自动检查 art/imports.json"></label>
      ${line('填写工程内的清单路径后重新检查。只更新当前模型，保留清单里的其他记录。')}</details>`:''}`;
}

function media(info){
  const external=info.fbx.textures.filter(item=>!item.embedded),cfg=info.value.fbx||{};
  if(!external.length&&!info.unused?.length)return '';
  return `<h3>外部贴图</h3>
    ${line(info.existing?'路径来自已保存的配方，需修改时请先编辑配方。':'可选同目录及其子目录中的 PNG 或 JPEG。路径从配方目录开始。')}
    <datalist id="fbxImages">${(info.choices||[]).map(v=>`<option value="${esc(v)}"></option>`).join('')}</datalist>
    ${external.map(({name})=>{
      const item=Object.entries(cfg.textures||{}).find(([k])=>k.toLowerCase()===name.toLowerCase());
      return `<label class="fbx-pair"><code>${esc(name)}</code><input list="fbxImages" data-image="${esc(name)}"
        spellcheck="false" value="${esc(item?.[1]||'')}" placeholder="请选择贴图" ${info.existing?'readonly':''}></label>`;
    }).join('')}
    ${info.unused?.length?line('不再使用的映射　'+info.unused.join('、'),'warning'):''}`;
}

function actions(info){
  const {takes}=info.fbx,rename=info.value.fbx?.rename||{};
  const off=info.value.animations==='none';
  return takes.length?`<details class="fbx-takes"><summary>${off?'仅导入静态模型，忽略':'查看'} ${takes.length} 段动作${info.existing?'':' · 可改名'}</summary>
    ${off?'':line('左侧为 FBX 名称和时长。留空沿用工具默认名称，已识别的对象前缀会去掉。')}
    ${takes.map(({source,duration})=>`<label class="fbx-pair"><code>${esc(source)}</code>
      <small>${duration===undefined?'':Number(duration).toFixed(2)+' s'}</small>
      ${off?'':`<input data-take="${esc(source)}" spellcheck="false" placeholder="默认名称"
        value="${esc(Object.hasOwn(rename,source)?rename[source]:'')}" ${info.existing?'readonly':''}>`}</label>`).join('')}</details>`:'';
}

function required(source,label){
  if(!source||!source.clipCount&&!source.nodeCount)return '';
  const {clips,nodes,clipCount,nodeCount}=source;
  const list=(title,items,count)=>count?line(title+'　'+items.join('、')+(count>items.length?'…':'')):'';
  return `<details class="fbx-required"><summary>${label} · ${clipCount} 个动作，${nodeCount} 个节点</summary>
    ${list('动作',clips,clipCount)}${list('节点',nodes,nodeCount)}
    ${line('更新前会检查这些引用。请另行核对脚本运行时选取的动作和挂点。')}</details>`;
}

function impact(info){
  const {usage,clips=[]}=info;
  if(!usage)return '';
  const {editing}=usage,summary=editing.ids.join('、')+(editing.count>editing.ids.length?'…':'');
  return `<h3>影响范围</h3>
    <p>已保存的工程中有 ${usage.directCount} 处直接引用，涉及 ${usage.sceneCount} 个场景。</p>
    ${usage.scenes.length?`<code>${usage.scenes.map(esc).join('　')}</code>`:''}
    ${editing.count?`<p class="fbx-receipt" id="fbxBindings">当前${usage.draft?'草稿':'场景'} · ${editing.count} 个对象　${esc(summary)}</p>`:''}
    ${editing.clips.length?line('开局动作　'+editing.clips.join('、')):''}
    ${editing.slots.length?line('材质覆盖　'+editing.slots.join('、')):''}
    ${required(info.bindings,'已保存工程依赖')}
    ${required(info.draftBindings,'当前草稿依赖')}
    ${clips.length?line('原模型动作　'+clips.join('、')):''}`;
}

export async function reviewFbx(desk,args,feedback=null){
  let issue;
  const node=feedback||desk.paint(line('正在检查源文件和贴图…')).firstElementChild;
  const info=await desk.app.op(op,args,undefined,e=>issue=e);
  if(!desk.valid()||!node.isConnected)return;
  const back=()=>listFbx(desk);
  if(!info&&feedback){
    const e=issue?.info||{};
    feedback.textContent=e.code==='missing_imports'?labels[e.code]:
      [labels[e.code],e.message||issue?.message||'未能完成检查。',e.path].filter(Boolean).join(' ');
    return;
  }
  if(!info){diagnostics(desk,issue,back);return;}
  const ready=info.ticket&&(info.executable||info.checkOnly);
  desk.paint('<div class="scroll fbx-preview">'+overview(info,args.imports)+media(info)+actions(info)+impact(info)+
    (info.checkOnly?line('本次复查无需启动 Blender。'):info.executable?`<details id="fbxHost"><summary>使用本机 Blender · 查看程序路径</summary><code>${esc(info.executable)}</code></details>`:
      line('未找到本机 Blender。请安装 5.0 以上版本，或在启动工作台前将 IFSCAPE_BLENDER 指向可信的 blender.exe。','warning'))+
    `</div><div class="fbx-confirm">
    <div class="scroll warning" id="fbxIssue" role="alert"></div>
    ${ready&&info.status==='stale'&&!info.checkOnly?`<label class="warning"><input type="checkbox" id="fbxReplace">
      已核对动作、材质和挂点，同意备份原 GLB 后更新。</label>`:''}
    <div class="asset-approve fbx-buttons"><button id="fbxBack">返回来源</button><span class="push"></span>
      <button id="fbxCheck">重新检查</button>
      ${ready?`<button id="fbxApply" class="primary">${info.checkOnly?'复查并更新记录':info.status==='stale'?'备份并更新模型':'试载并导入'}</button>`:''}
      ${info.existing&&!info.registered&&(info.status==='current'||!info.blenderReady&&info.changes?.join()==='blender')?registerButton:''}
      ${info.usage?'<button id="fbxInspect">查看已有模型</button>':''}</div></div>`);
  const apply=$('#fbxApply'),recheck=$('#fbxCheck'),confirm=$('#fbxReplace');
  const pairs=key=>Object.fromEntries($$('input[data-'+key+']',desk.right).filter(i=>i.value.trim()).map(i=>[i.dataset[key],i.value.trim()]));
  const update=()=>{
    const next={file:args.file,output:$('#fbxOutput').value.trim(),textures:pairs('image'),rename:pairs('take')};
    if(!Object.keys(next.textures).length)delete next.textures;
    if(!Object.keys(next.rename).length)delete next.rename;
    const imports=$('#fbxImports')?.value.trim();
    return info.existing?{file:args.file,...(imports?{imports}:{})}:next;
  };
  const initial=JSON.stringify(update());
  let expired=false;
  const refresh=()=>{
    const dirty=expired||initial!==JSON.stringify(update());
    if(confirm){
      confirm.disabled=dirty;
      if(dirty)confirm.checked=false;
    }
    if(apply)apply.disabled=dirty||!!confirm&&!confirm.checked;
    recheck.classList.toggle('primary',dirty||info.status==='textures');
    recheck.textContent=dirty?'检查修改':'重新检查';
  };
  $('#fbxBack').onclick=back;
  if($('#fbxRegister'))$('#fbxRegister').onclick=()=>registerFbx(desk,info.recipe,$('#fbxImports').value.trim());
  if($('#fbxInspect'))$('#fbxInspect').onclick=()=>desk.inspect(info.output);
  recheck.onclick=async()=>{
    const feedback=$('#fbxIssue'),fields=$$('input',desk.right),next=update();
    expired=true;
    refresh();
    recheck.disabled=true;
    feedback.textContent='正在检查源文件和贴图…';
    for(const field of fields)field.readOnly=true;
    try{await reviewFbx(desk,next,feedback);}
    finally{
      for(const field of fields)field.readOnly=!!info.existing&&field!==confirm&&field.id!=='fbxImports';
      recheck.disabled=false;
    }
  };
  for(const item of $$('input',desk.right))item.oninput=refresh;
  refresh();
  if(apply)apply.onclick=async event=>{
    if(!event.isTrusted||!desk.valid()||apply.disabled)return;
    const {app}=desk;
    apply.disabled=true;
    desk.dialog.close();
    app.busy(info.checkOnly?'正在按新要求复查现有模型…':'正在用本机 Blender 转换模型，试载成功后写入工程…');
    let reply;
    try{reply=await app.op('resources.fbx.import',{ticket:info.ticket},info.revision,e=>issue=e);}
    finally{app.busy('');}
    if(app.closed||app.state.copy!==desk.copy||desk.dialog.open)return;
    const result=reply?.result?.asset;
    if(!result){
      const next=desk.reopen();
      diagnostics(next,issue,()=>reviewFbx(next,args),info.output);
      return;
    }
    desk.reopen(result.files[0]);
    app.toast('已'+(result.checkOnly?'复查':result.status==='updated'?'更新':'导入')+' '+result.files[0]);
  };
}
