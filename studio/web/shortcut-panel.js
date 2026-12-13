import {$,$$,btn,esc,icon} from './ui.js';
import {actions,resolveBindings,formatKey,captureKey,validateBindings,legacyBindings} from './shortcuts.js';

// Keep draft bindings local to this dialog. The player's input and the current
// editing session stay on the last applied map until the server accepts it.
export async function showShortcutPanel(app){
  const prefs=await app.op('shortcuts.get');
  if(!prefs)return;
  const initial=resolveBindings(prefs.bindings), dialog=$('#modal');
  const groups=[...new Set(actions.map(a=>a.group))];
  const sections=groups.map(group=>`<section>
    <div class="shortcut-group">${esc(group)}</div>
    ${actions.filter(a=>a.group===group).map(a=>`<div class="shortcut-row">
      <div><span>${esc(a.label)}</span><small>${esc(a.hint)}</small><small class="error" id="bind-error-${esc(a.id)}"></small></div>
      <button data-bind="${esc(a.id)}" aria-describedby="bind-error-${esc(a.id)}"></button>
      <button data-clear-bind="${esc(a.id)}" title="取消绑定" aria-label="取消绑定 · ${esc(a.label)}">${icon('close',14)}</button>
      <button data-reset-bind="${esc(a.id)}" title="恢复默认" aria-label="恢复默认 · ${esc(a.label)}">${icon('reset',14)}</button>
    </div>`).join('')}
  </section>`).join('');
  app.modal('设置 · 快捷键',`<div class="shortcut-panel">
    <div class="shortcut-toolbar">
      <label>${icon('search',15)}<input type="search" id="shortcutSearch" aria-label="搜索快捷键" placeholder="搜索操作或按键" autocomplete="off"></label>
      <button id="shortcutLegacy" title="恢复全部默认键位并启用按住右键飞行">传统右键方案</button>
      <button id="shortcutDefaults" title="将全部快捷键恢复为默认值">${icon('reset',14)}恢复默认</button>
    </div>
    <div id="shortcutHint" role="status"></div>
    <div class="shortcut-list scroll">${sections}<div id="shortcutEmpty" class="muted" hidden>没有匹配的操作</div></div>
  </div>`,
    btn('settings','folder','文件位置','文件位置')+
    '<span id="shortcutStatus" role="status"></span>'+
    btn('dismiss','','取消','取消')+'<button id="shortcutApply" class="primary">应用</button>');

  const list=$('.shortcut-list'), search=$('#shortcutSearch'), hint=$('#shortcutHint');
  const status=$('#shortcutStatus'), apply=$('#shortcutApply'), files=$('[data-action="settings"]',dialog);
  const rows=new Map($$('.shortcut-row',list).map(row=>[$('[data-bind]',row).dataset.bind,row]));
  let draft={...initial},recording=null,saving=false;
  const prompt=a=>a.type==='mouse'?'在此按鼠标键':'请按键…';

  function update(){
    const errors=validateBindings(draft);
    let changed=0;
    for(const a of actions){
      const row=rows.get(a.id),value=draft[a.id],message=errors[a.id];
      const bind=$('[data-bind]',row),reset=$('[data-reset-bind]',row);
      if(value!==initial[a.id])changed++;
      row.classList.toggle('invalid',!!message);
      row.classList.toggle('custom',value!==a.defaultKey);
      $('small.error',row).textContent=message||'';
      bind.classList.toggle('recording',recording===a);
      bind.textContent=recording===a?prompt(a):formatKey(value);
      bind.title='更改'+a.label+' · 默认 '+formatKey(a.defaultKey);
      bind.setAttribute('aria-label',a.label+' · '+bind.textContent);
      bind.setAttribute('aria-invalid',!!message);
      bind.setAttribute('aria-pressed',recording===a);
      $('[data-clear-bind]',row).disabled=!value;
      reset.disabled=value===a.defaultKey;
      reset.title='恢复默认 · '+formatKey(a.defaultKey);
    }
    const count=Object.keys(errors).length;
    const right=Object.values(draft).some(k=>k?.endsWith('Mouse2'));
    hint.classList.toggle('warn',!recording&&right);
    if(recording){
      const how=recording.type==='mouse'?'在高亮处按下鼠标键，可同时按住修饰键':
        recording.type==='key'?'请按下单键或 Shift 组合键':'请按下一个键';
      hint.textContent=recording.label+' · '+how+'。Esc 取消录入。';
    }else hint.textContent=right?'右键拖动可能触发浏览器手势。可更改鼠标绑定或恢复默认。':
      '点击按键即可修改，Esc 取消录入。'+(draft.fly?'在 3D 场景按 '+formatKey(draft.fly)+' 切换飞行。':'');
    status.classList.toggle('error',!!count);
    status.textContent=count?count+' 项设置有误，请检查标红的操作':changed?changed+' 项改动待应用':'本机个人设置 · 所有工程';
    files.disabled=!!changed;
    files.title=changed?'请先应用或取消修改':'文件位置';
    apply.disabled=!!recording||!!count||!changed;
  }

  function filter(){
    const text=search.value.toLowerCase().trim().replaceAll(' ','');
    let visible=0;
    for(const a of actions){
      const row=rows.get(a.id);
      row.hidden=![a.group,a.label,a.hint,a.id,formatKey(draft[a.id]),draft[a.id]]
        .some(s=>s?.toLowerCase().replaceAll(' ','').includes(text));
      if(!row.hidden)visible++;
    }
    for(const section of $$('section',list))section.hidden=!$('.shortcut-row:not([hidden])',section);
    $('#shortcutEmpty').hidden=visible>0;
    list.scrollTop=0;
  }
  search.oninput=filter;
  function set(a,value){
    if(saving)return;
    recording=null;
    draft[a.id]=value;
    update();
  }

  // Listen only on the focused row. A new dialog, a click elsewhere or a
  // window blur ends capture without leaving a global key listener behind.
  for(const a of actions){
    const row=rows.get(a.id), bind=$('[data-bind]',row);
    let consumed=false;
    bind.onclick=e=>{
      if(saving||(e.detail&&consumed))return;
      bind.focus({preventScroll:true});
      recording=recording===a?null:a;
      update();
    };
    const cancel=()=>{
      if(recording===a){recording=null;update();}
    };
    bind.onblur=cancel;
    bind.addEventListener('keydown',e=>{
      if(recording!==a)return;
      e.stopPropagation();
      e.preventDefault();
      if(e.isComposing||e.repeat)return;
      if(e.key==='Escape'){cancel();return;}
      if(a.type==='mouse')return;
      const value=captureKey(e,a);
      if(value!==null)set(a,value);
    },true);
    bind.oncontextmenu=e=>e.preventDefault();
    bind.onpointerdown=e=>{
      consumed=recording===a&&a.type==='mouse';
      if(!consumed)return;
      e.preventDefault();
      e.stopPropagation();
      const value=captureKey(e,a);
      if(value!==null)set(a,value);
    };
    $('[data-clear-bind]',row).onclick=()=>set(a,'');
    $('[data-reset-bind]',row).onclick=()=>set(a,a.defaultKey);
  }
  function preset(values){
    recording=null;
    draft={...values};
    search.value='';
    update();
    filter();
  }
  $('#shortcutDefaults').onclick=()=>preset(resolveBindings());
  $('#shortcutLegacy').onclick=()=>preset(legacyBindings());
  apply.onclick=async()=>{
    if(apply.disabled||saving)return;
    const bindings=Object.fromEntries(actions.filter(a=>draft[a.id]!==a.defaultKey).map(a=>[a.id,draft[a.id]]));
    saving=true;
    dialog.inert=true;
    const result=await app.op('shortcuts.save',{bindings,revision:prefs.revision});
    dialog.inert=false;
    saving=false;
    if(!apply.isConnected)return;
    if(result){dialog.close();app.toast('快捷键已应用');}
    else {
      status.textContent=app.lastError||'无法保存，请重新打开快捷键设置。';
      status.classList.add('error');
    }
  };
  update();
  search.focus();
}
