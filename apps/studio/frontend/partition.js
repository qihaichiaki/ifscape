// Edit a whole partition as one revision-checked draft. Opening a shared
// source is a separate scene switch and never applies these pending fields.
import {$,$$,esc,icon,btn,num,errorLabel} from './ui.js';
import {PartitionMap,bounds,nearest,zero} from './partition-map.js';

const distances={loadDistance:'加载',keepDistance:'保留',prepareDistance:'预备'};
const vectors={origin:'世界偏移',center:'局部中心',size:'完整尺寸'};
const xyz=['X','Y','Z'],pageSize=50;
const option=(v,text=v)=>`<option value="${esc(v)}">${esc(text)}</option>`;

// One moved cell in a large world should produce one reviewable change.
export function partitionChanges({file,before,value}){
  const old=new Map(before?.cells.map(r=>[r.id,r])),next=new Map(value?.cells.map(r=>[r.id,r]));
  const diff=[],format=v=>JSON.stringify(v)??'默认';
  const fields=(a,b)=>[...new Set([...Object.keys(a),...Object.keys(b)])]
    .filter(k=>k!=='cells'&&format(a[k])!==format(b[k]))
    .map(k=>k+'　'+format(a[k])+' → '+format(b[k])).join('\n');
  const settings=fields(before||{},value||{});
  if(settings)diff.push(settings);
  for(const [id,row] of old)if(!next.has(id))diff.push('移除　'+format(row));
  for(const [id,row] of next){
    if(!old.has(id))diff.push('添加　'+format(row));
    else{
      const detail=fields(old.get(id),row);
      if(detail)diff.push(id+'\n'+detail);
    }
  }
  const order=(a,b)=>JSON.stringify([...a.keys()].filter(id=>b.has(id)));
  if(order(old,next)!==order(next,old))diff.push('分区顺序已调整。');
  return `<div class="save-row"><b>${esc(file)}</b><code>/partition</code>
    <div>${!before?'启用分区':!value?'移除分区设置':'调整分区'} · ${old.size} → ${next.size} 个</div>
    ${diff.length?'<pre class="cell-review">'+esc(diff.join('\n\n'))+'</pre>':''}</div>`;
}

export async function showPartition(app,id){
  await app.scenes.pause();
  await app.queue;
  await app.sync(true);
  if(app.scenes.foreign)return app.toast('请先打开现场来源，或结束试玩回到编辑场景。',true);
  const graph=await app.op('scenes',{partitions:true});
  if(!graph)return;
  const s=app.state,path=s.editorScene;
  if(graph.editor!==path||graph.revision!==s.revision)return app.toast('场景已更新，请重新打开分区。',true);
  const parents=Object.entries(graph.partitions).filter(([,v])=>Object.hasOwn(v.sources,path));
  if(parents.length){
    app.modal('共享子场景',`<p class="wrap">${esc(path)} 被以下场景引用。分区不能嵌套，范围和偏移请在对应宿主中调整。</p>`+
      parents.map(([file,v],i)=>`<button class="cell-host" data-host="${i}">
        ${icon('globe')}<span class="clip">${esc(file)}</span><small class="push">${v.sources[path].count} 处</small>${icon('right')}</button>`).join(''));
    for(const button of $$('[data-host]'))button.onclick=async()=>{
      const [file,v]=parents[+button.dataset.host];
      if(await app.scenes.open(file))await showPartition(app,v.sources[path].first);
    };
    return;
  }
  const scene=s.document.files[path],spec=structuredClone(scene.partition||{cells:[]}),rows=spec.cells;
  const initial=JSON.stringify(spec),files=graph.scenes.filter(f=>f!==path&&!Object.hasOwn(graph.partitions,f));
  const objects=Object.keys(s.document.values.entities);
  const suggested=new WeakSet();
  const runtime=app.player.content===s.content?app.player.last:null,live=runtime?.partition;
  const active=new Set(live?.active),pinned=new Set(live?.pinned),readonly=app.review.active;
  const locked=readonly?'disabled':'';
  const from=rows.findIndex(r=>r.id===(id||s.cellFocus)),first=rows.findIndex(r=>active.has(r.id));
  const canFrame=!readonly&&s.host?.session?.observe?.includes('cells');
  const view={rows,index:from>=0?from:first>=0?first:rows.length?0:-1,points:[],active,readonly,rings:true,radii:[]};
  let page=0,filtered=[],removed=false,sending=false;
  app.modal('场景分区　·　'+path,`<div class="partition">
    <div class="cell-tools">
      <label>跟随<select id="cellFollow" ${locked}>${option('','游戏相机')+objects.map(k=>option(k)).join('')}</select></label>
      ${Object.entries(distances).map(([k,v])=>`<label>${v}<input type="number" step="any" min="0" value="${spec[k]??''}" data-distance="${k}" ${locked}></label>`).join('')}
      <small>米</small>
      <label title="原生媒体预取预算 · 0 关闭 · 留空使用 64 MiB">原生预取
        <input id="cellBudget" type="number" min="0" max="512" step="1" placeholder="64" value="${spec.prefetchMiB??''}" ${locked}>
        <small>MiB</small></label>
    </div>
    <div class="cell-layout">
      <div class="cell-items">
        <div class="cell-actions"><input id="cellSearch" type="search" placeholder="名称或来源" aria-label="筛选分区">
          <button id="addCell" ${readonly||!files.length?'disabled':''}>${icon('plus',14)}添加</button></div>
        <div id="cellList" class="cell-list scroll"></div>
        <div class="cell-pages"><button id="prevCells" aria-label="上一页">‹</button><span id="cellCount"></span><button id="nextCells" aria-label="下一页">›</button></div>
      </div>
      <div class="cell-map">
        <div class="cell-map-tools">
          <span id="cellStatus" class="clip"></span>
          <button id="cellFit" class="push" title="查看所有分区和观测点">全景</button><button id="cellFrame" title="放大所选分区">定位</button>
          <button id="cellRings" class="on" aria-pressed="true" title="所选分区到边界的水平距离">距离圈</button>
        </div>
        <canvas id="cellMap" aria-label="分区俯视图，向右为 X 正方向，向下为 Z 正方向"></canvas>
        <div class="cell-key"><span id="cellPoints"></span><i>加载</i><i>保留</i><i>预备</i><small class="push">XZ 投影</small></div>
      </div>
      <div id="cellForm" class="cell-form scroll"></div>
    </div>
    <div class="cell-help">滚轮缩放，拖空白处平移。拖圆点移动，Shift 吸附到整米。距离按三维边界计算。顶部数值留空沿用默认值，原生预取填 0 可关闭。</div>
    <p class="cell-issue error" role="alert" id="cellIssue"></p></div>`,
    '<span id="cellFoot" class="cell-foot muted"></span>'+btn('dismiss','','关闭且不应用','取消')+
    '<button id="applyCells" class="primary" disabled>应用到草稿</button>');
  const form=$('#cellForm'),list=$('#cellList'),go=$('#applyCells'),issue=$('#cellIssue');
  const follow=$('#cellFollow'),search=$('#cellSearch'),map=new PartitionMap($('#cellMap'),view);
  follow.value=spec.follow||'';
  const current=()=>rows[view.index];
  const listRows=()=>{
    const terms=search.value.toLowerCase().trim().split(/\s+/);
    filtered=[];
    rows.forEach((r,i)=>{if(terms.every(t=>(r.id+' '+r.scene).toLowerCase().includes(t)))filtered.push(i);});
  };
  function renderList(){
    const start=page*pageSize;
    list.innerHTML=filtered.slice(start,start+pageSize).map(i=>{
      const r=rows[i],on=i===view.index;
      const [label,cls]=view.changed?['待预览','']:!live?['','']:pinned.has(r.id)?['固定','pinned']:active.has(r.id)?['已加载','active']:['未加载',''];
      return `<button class="cell-row ${on?'selected':''}" data-cell-index="${i}" aria-pressed="${on}" title="${esc(r.id+' · '+r.scene)}">
        <span class="cell-caption"><strong class="clip">${esc(r.id)||'未命名'}</strong><em class="${cls}">${label}</em></span>
        <small class="clip">${esc(r.scene.slice(7))}</small></button>`;
    }).join('')+(!filtered.length?`<p class="wrap">${rows.length?'没有匹配的分区。':files.length?'添加分区并指定子场景。':'请先在 scenes 下准备一个不含分区的独立场景，然后检查资源更新。'}</p>`:'');
    $('#prevCells').disabled=!page;
    $('#nextCells').disabled=start+pageSize>=filtered.length;
    $('#cellCount').textContent=filtered.length>pageSize?`${start+1}–${Math.min(filtered.length,start+pageSize)} / ${filtered.length}`:`${filtered.length} 个分区`;
  }
  function reveal(){
    listRows();
    if(!filtered.includes(view.index)&&view.index>=0){search.value='';listRows();}
    page=Math.floor(Math.max(0,filtered.indexOf(view.index))/pageSize);
    renderList();
    $('.selected',list)?.scrollIntoView({block:'nearest'});
  }
  function update(moving=false){
    const changed=removed||moving||initial!==JSON.stringify(spec);
    if(view.changed!==changed){view.changed=changed;renderList();}
    const load=spec.loadDistance??32,keep=spec.keepDistance??(load+8),prepare=spec.prepareDistance??(keep+16);
    view.radii=[load,keep,prepare];
    const sampled=live&&spec.follow===scene.partition?.follow;
    const focus=spec.follow?runtime?.entities[spec.follow]?.worldPosition||s.document.world[spec.follow]?.position:
      runtime?.camera3d?.eye||s.document.values.camera3d.eye;
    view.points=sampled?live.sources:focus?[focus]:[];
    $('#cellPoints').textContent=`◇ ${sampled?'现场源':'跟随估计'} × ${view.points.length}`;
    $('#cellStatus').textContent=live?`${changed?'上次现场':'第 '+live.frame+' 帧'} · 加载 ${active.size}/${live.total}`:'未采样';
    const inputs=$$('[data-distance]');
    inputs[0].placeholder='32';inputs[1].placeholder=String(load+8);inputs[2].placeholder=String(keep+16);
    $('#cellFrame').disabled=!current();
    const bad=$('.partition input:invalid');
    issue.textContent=removed?'':bad?.id==='cellBudget'?'原生媒体预取预算须为 0 到 512 的整数，单位为 MiB。':
      bad?'请输入有效数值，尺寸和距离不能为负。':
      load>keep||keep>prepare?'请确保加载距离 ≤ 保留距离 ≤ 预备距离。':'';
    if(current()){
      const {scene:file,id}=current(),box=bounds(current()),{distance,point}=nearest(box,view.points);
      const count=rows.filter(r=>r.scene===file).length+
        Object.entries(graph.partitions).reduce((n,[k,v])=>n+(k===path?0:v.sources[file]?.count||0),0);
      $('#cellWorld').textContent=box.c.map(num).join(' , ');
      $('#cellGap').textContent=Number.isFinite(distance)?num(distance)+' m':'—';
      $('#cellPoint').textContent=point?point.map(num).join(' , '):'—';
      $('#cellEvent').textContent=changed?'等待应用到草稿':!live?'尚无现场数据':pinned.has(id)?'脚本固定加载':
        live.entered.includes(id)?'本帧进入':live.left.includes(id)?'本帧离开':active.has(id)?'已加载':'未加载';
      $('#cellUsage').textContent=`共 ${count} 处引用，修改来源会同时生效。`;
      $('#openCellFile').disabled=changed;
      $('#openCellFile').title=changed?'请先应用或取消待预览的调整':'打开独立子场景';
      const frame=$('#frameHostCell');
      frame.disabled=changed||!canFrame;
      frame.title=changed?'请先应用或取消待预览的调整':'在当前场景查看这里的布置，保留游戏镜头和玩家加载范围';
      if(!id||id==='.'||id==='..'||/[\/\\\0]/.test(id))issue.textContent='请填写有效名称，不能包含斜杠。';
      else if(rows.some(r=>r!==current()&&r.id===id))issue.textContent='这个分区名称已存在。';
      else if(objects.some(k=>k.startsWith(id+'/')))issue.textContent='有根场景对象使用了这个名称前缀。';
    }
    go.disabled=readonly||!changed||!!issue.textContent||sending;
    $('#cellFoot').textContent=readonly?'反馈回看中 · 只读':removed?'将移除分区设置，保留子场景文件。':
      changed?'只修改宿主草稿，整组操作可以一次撤销。':'应用后从开局预览，保存时才写入文件。';
    map.draw();
  }
  function renderForm(){
    const row=current();
    if(!row){
      form.innerHTML='<p>每个分区引用一个独立场景。可以多次使用同一文件，分别设置位置和范围。</p>'+
        (scene.partition&&!readonly?'<button class="danger" id="clearPartition"></button>':'');
      const clear=$('#clearPartition');
      if(clear){
        clear.textContent=removed?'保留分区设置':'移除分区设置';
        clear.onclick=()=>{removed=!removed;renderForm();update();};
      }
      return;
    }
    form.innerHTML=`<label>名称<input id="cellId" autocomplete="off" ${locked}></label>
      <label>来源<select id="cellScene" ${locked}>${files.map(f=>option(f,f.slice(7))).join('')}</select></label>
      <div class="cell-vector cell-axis"><span></span><span>X</span><span>Y</span><span>Z</span></div>
      ${Object.entries(vectors).map(([k,v])=>`<div class="cell-vector"><span>${v}</span>${xyz.map((axis,i)=>
        `<input type="number" step="any" ${k==='size'?'min="0"':''} data-vector="${k}" data-axis="${i}" aria-label="${v} ${axis}" placeholder="0" value="${row[k]?.[i]??''}" ${locked}>`).join('')}</div>`).join('')}
      <div class="cell-distance">世界中心　<code id="cellWorld"></code><br>
        最近来源　<code id="cellPoint"></code><br>盒外距离　<code id="cellGap"></code><br>
        加载状态　<code id="cellEvent"></code></div>
      <div class="cell-actions">
        <button id="frameHostCell" class="primary" ${canFrame?'':'hidden'}>${icon('focus',14)}在宿主中取景</button>
        <button id="openCellFile">${icon('folder',14)}打开来源</button>
      </div>
      <div class="cell-note"><small id="cellUsage"></small></div>
      <div class="cell-actions cell-spacer"><button id="copyCell" ${locked}>${icon('duplicate',14)}复制</button>
        <button id="removeCell" class="push danger" ${locked}>${icon('trash',14)}移除分区</button></div>`;
    const name=$('#cellId'),source=$('#cellScene');
    name.value=row.id;source.value=row.scene;
    name.oninput=()=>{suggested.delete(row);row.id=name.value;reveal();update();};
    source.onchange=()=>{
      row.scene=source.value;
      if(suggested.has(row)){suggest(row);name.value=row.id;}
      reveal();update();
    };
    for(const field of $$('[data-vector]',form))field.oninput=()=>{
      const k=field.dataset.vector,inputs=$$('[data-vector="'+k+'"]',form);
      if(inputs.every(f=>!f.value))delete row[k];
      else row[k]=inputs.map(f=>f.valueAsNumber||0);
      update();
    };
    $('#openCellFile').onclick=()=>{
      if(app.state.revision!==s.revision)return issue.textContent='场景已更新，请重新打开分区。';
      app.scenes.open(row.scene,false,undefined,{root:path,id:row.id,scene:row.scene});
    };
    $('#frameHostCell').onclick=async()=>{
      if(!canFrame||view.changed||sending)return;
      if(app.state.revision!==s.revision)return issue.textContent='场景已更新，请重新打开分区。';
      const pane=$('.partition');
      pane.inert=sending=true;
      const result=await app.op('view',{frameCell:row.id},s.revision,e=>issue.textContent=errorLabel(e));
      pane.inert=sending=false;
      if(result&&pane.isConnected)$('#modal').close();
    };
    $('#copyCell').onclick=()=>add(row);
    $('#removeCell').onclick=()=>{rows.splice(view.index,1);view.select(Math.min(view.index,rows.length-1));};
  }
  view.select=i=>{
    view.index=i;
    renderForm();reveal();update();
  };
  view.move=origin=>{
    current().origin=origin;
    for(const field of $$('[data-vector="origin"]',form))field.value=origin[+field.dataset.axis];
    update(true);
  };
  view.finishMove=update;
  function suggest(row,base){
    const stem=base||row.scene.split('/').at(-1).slice(0,-5).trim()||'cell';
    const taken=new Set(rows.filter(r=>r!==row).map(r=>r.id));
    for(const k of objects)if(k.includes('/'))taken.add(k.split('/')[0]);
    row.id=stem;
    for(let i=1;taken.has(row.id);i++)row.id=stem+'.'+i;
  }
  function add(source){
    const row=source?structuredClone(source):{scene:files[0]};
    suggest(row,source?.id);
    if(!source)suggested.add(row);
    if(source){
      row.origin=[...(source.origin||zero)];
      row.origin[0]+=source.size?.[0]||4;
    }
    removed=false;rows.push(row);view.select(rows.length-1);map.fit(true);$('#cellId').select();
  }
  follow.onchange=()=>{if(follow.value)spec.follow=follow.value;else delete spec.follow;update();};
  for(const input of $$('[data-distance],#cellBudget'))input.oninput=()=>{
    const key=input.dataset.distance||'prefetchMiB';
    if(input.value)spec[key]=input.valueAsNumber;else delete spec[key];
    update();
  };
  search.oninput=()=>{page=0;listRows();renderList();list.scrollTop=0;};
  $('#prevCells').onclick=()=>{page--;renderList();list.scrollTop=0;};
  $('#nextCells').onclick=()=>{page++;renderList();list.scrollTop=0;};
  list.onclick=e=>{
    const b=e.target.closest('[data-cell-index]');
    if(b){view.select(+b.dataset.cellIndex);if(rows.length>30)map.fit(true);}
  };
  $('#cellFit').onclick=()=>map.fit();
  $('#cellFrame').onclick=()=>map.fit(true);
  $('#cellRings').onclick=e=>{
    view.rings=!view.rings;e.currentTarget.classList.toggle('on',view.rings);
    e.currentTarget.setAttribute('aria-pressed',view.rings);map.draw();
  };
  $('#addCell').onclick=()=>add();
  go.onclick=async()=>{
    if(sending||readonly||!view.changed)return;
    const pane=$('.partition'),dialog=$('#modal'),prevent=e=>e.preventDefault();
    const close=$$('[data-action="dismiss"]',dialog);
    dialog.addEventListener('cancel',prevent);
    for(const b of close)b.disabled=true;
    go.disabled=pane.inert=sending=true;
    go.textContent='正在应用…';
    const result=await app.op('edit',{file:path,path:'/partition',value:removed?null:structuredClone(spec),label:'调整场景分区'},s.revision,e=>{
      if(!go.isConnected)return;
      const first=e.info?.issues?.[0]||e.info?.details?.issues?.[0];
      const index=first?.path?.match(/^\/partition\/cells\/(\d+)/)?.[1];
      if(rows[index])view.select(+index);
      issue.textContent=first?first.path+' · '+first.message:errorLabel(e);
    });
    dialog.removeEventListener('cancel',prevent);
    for(const b of close)b.disabled=false;
    pane.inert=sending=false;
    go.textContent='应用到草稿';
    if(result){if(go.isConnected)$('#modal').close();app.toast('分区已应用到草稿。');}
    else go.disabled=false;
  };
  view.select(view.index);map.fit(from>=0&&rows.length>15);
}
