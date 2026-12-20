import {$,$$,esc,icon} from './ui.js';
import {openAssets,pages} from './asset-desk.js';
const limit=20;

export function destination(desk,source){
  const target=$('#assetIntent',desk.right)||desk.right;
  target.insertAdjacentHTML('beforeend',`<label class="asset-rename">移动或改名
    <input id="assetDestination" type="text" autocomplete="off" spellcheck="false" value="${esc(source)}">
    <button id="assetPreviewMove">预演</button></label>`);
  const input=$('#assetDestination'),preview=$('#assetPreviewMove');
  input.oninput=()=>{preview.disabled=!input.value||input.value===source;};
  input.onkeydown=e=>{
    if(e.key==='Enter'&&!e.isComposing){e.preventDefault();preview.click();}
  };
  input.oninput();
  preview.onclick=()=>moveReview(desk,{source,target:input.value});
}

const change=({from,to})=>`<div class="asset-route"><code>${esc(from)}</code><span>→</span><code>${esc(to)}</code></div>`;
const marker=item=>`<code>${esc(item.file||item.from)}　${esc(item.at||'')}</code>`;
const section=(title,items,render)=>items.length?
  `<h3>${title}</h3>${items.map(render).join('')}`:'';

export async function moveHistory(desk,offset=0){
  const result=await desk.read('resources.moves',{offset,limit},'正在读取本机移动记录');
  if(!result)return;
  desk.paint(`<h2>移动记录 <small>${result.total} 次</small></h2>
    <p>按回执预演撤销。系统会验证原件、目标和引用，保留无关修改。撤销成功后会产生一条新记录。</p>
    ${result.items.map(item=>`<article class="asset-history">
      <small>${esc(new Date(item.created).toLocaleString())}　${item.count} 个文件${item.count>1?' · 首项':''}</small>
      ${change({from:item.source,to:item.target})}
      <button data-receipt="${esc(item.receipt)}">${icon('undo',14)}预演撤销</button>
      <code title="${esc(item.receipt)}">${esc(item.receipt.slice(0,12))}</code></article>`).join('')||
      '<p class="hint">本机还没有这个工程副本的已完成记录。</p>'}${pages(offset,limit,result.total)}`);
  for(const b of $$('[data-receipt]',desk.right))b.onclick=()=>moveReview(desk,{undo:b.dataset.receipt});
  for(const b of $$('[data-page]',desk.right))b.onclick=()=>moveHistory(desk,+b.dataset.page);
}

async function moveReview(desk,intent,offset=0,hash){
  const undo=!!intent.undo;
  const back=()=>{
    if(undo){moveHistory(desk);return;}
    if(desk.selected)desk.inspect(desk.selected);
    else desk.folder(desk.path);
  };
  const result=await desk.read('resources.plan',{...intent,offset,limit},'正在预演引用变更',back);
  if(!result)return;
  const {plan,resetHistory:resets,draft,stamp,revision}=result;
  if(hash&&hash!==plan.planHash){desk.problem({info:{code:'stale_plan'}},back);return;}
  const {moves,references,blockers}=plan.counts;
  const blocked=blockers||draft;
  const label=undo?'撤销移动':'移动';
  desk.paint(`<h2>${label}预演</h2>
    <div class="asset-counts">${moves} 个文件　${references} 处引用　${blockers} 个阻塞项</div>
    ${draft?'<p class="warning">请先保存场景草稿，再重新预演。</p>':''}
    ${blockers?'<p class="warning">这些引用无法自动改写。请核对代码、回放或自定义数据中的路径。</p>':''}
    ${section('需人工处理',plan.blockers,r=>`<div class="asset-problem">${marker(r)}<small>${esc(r.message)}</small></div>`)}
    ${section('路径变化',plan.moves,change)}
    ${section('同步修改',plan.references,r=>`<div class="asset-rewrite">${marker(r)}${change({from:r.before,to:r.after})}</div>`)}
    ${pages(offset,limit,Math.max(moves,references,blockers))}
    ${resets.length?`<p class="warning wrap">这些场景需重读，已有场景撤销历史将重置。移动可单独撤销。<br>${resets.map(esc).join('<br>')}</p>
      <label><input type="checkbox" id="assetReset">确认重置上述场景历史</label>`:''}
    <p class="hint">确认后会用临时副本试载开局，成功才写入文件。请先核对运行时拼接的路径。可在「移动记录」恢复原件。</p>
    <div class="asset-approve"><button id="assetBack">返回</button>
      <button class="primary" id="assetPublish">确认${label} ${moves} 项</button></div>`);
  $('#assetBack').onclick=back;
  const confirm=$('#assetPublish'),reset=$('#assetReset');
  confirm.disabled=!!blocked||!!reset;
  if(reset)reset.onchange=()=>{confirm.disabled=!!blocked||!reset.checked;};
  for(const b of $$('[data-page]',desk.right))b.onclick=()=>moveReview(desk,intent,+b.dataset.page,plan.planHash);
  confirm.onclick=async()=>{
    if(!desk.valid()||confirm.disabled)return;
    confirm.disabled=true;
    const {app}=desk;
    desk.dialog.close();
    app.busy('正在校验引用并试载临时副本…');
    let issue,reply;
    try{
      const args={...intent,stamp,planHash:plan.planHash,resetHistory:!!reset?.checked};
      reply=await app.op('resources.move',args,revision,e=>issue=e);
    }finally{app.busy('');}
    if(app.closed||app.state.copy!==desk.copy||desk.dialog.open)return;
    const summary=openAssets(app);
    const saved=reply?.result?.asset;
    if(!saved){
      summary.problem(issue||Error('未收到完成回执。请核对移动记录和资源更新。'),()=>moveHistory(summary));
      return;
    }
    const first=plan.moves[0]?.to;
    summary.paint(`<h2>已${label} ${saved.count} 项</h2><p>已同步 ${references} 处引用，并重新打开场景。</p>
      ${first?change(plan.moves[0]):''}
      <h3>移动回执</h3><code class="wrap">${esc(saved.receipt)}</code>
      <details><summary>查看本机原件备份路径</summary><code class="wrap">${esc(saved.backup)}</code></details>
      <div class="asset-approve"><button id="assetReverse">${icon('undo',14)}预演撤销</button>
        ${first?'<button id="assetOpenMoved" class="primary">查看新位置</button>':''}</div>`);
    $('#assetReverse').onclick=()=>moveReview(summary,{undo:saved.receipt});
    if(first)$('#assetOpenMoved').onclick=()=>summary.folder(first.split('/').slice(0,-1).join('/'),first);
  };
}
