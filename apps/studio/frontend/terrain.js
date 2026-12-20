// A preview has no effect on the document. Confirmation publishes a new
// scene, then goes through the regular resource trial and scene switch.
import {$,$$,esc,icon,num,btn,errorLabel} from './ui.js';
import {TerrainFields} from './terrain-fields.js';
import {TerrainMap} from './terrain-map.js';
import {sculpt} from './terrain-sculpt.js';

const percent=n=>(100*n).toFixed(1)+'%';
const metric=n=>Number(n.toFixed(2));
const recent=new WeakMap();
const legend=(rows,mix)=>rows.map(({name,coverage},i)=>{
  const value=mix?mix[i]:coverage;
  return `<div><span class="clip" title="${esc(name)}">${esc(name)}</span><span>${percent(value)}</span>
    <i style="width:${(100*value).toFixed(2)}%"></i></div>`;
}).join('');

function metrics(r){
  const fmt=n=>n.toLocaleString('zh-CN');
  return `<div>${r.bits} 位　${r.resolution.join(' × ')} px　·　${r.tiles.join(' × ')} ${r.partition?'分区':'地块'}
    <span class="push">海拔 ${metric(r.minimum)} ～ ${metric(r.maximum)} m</span></div>
    <div>三角形　${fmt(r.triangles)}${r.lodTriangles!==r.triangles?' → '+fmt(r.lodTriangles)+'　·　误差 ≤ '+num(Math.ceil(r.lodError*1000)/1000)+' m':''}
    <span class="push">${r.collision?'网格碰撞':'无碰撞'}</span></div>
    <div class="terrain-legend" title="全地形平均权重">${legend(r.layers)}</div>`;
}

async function mount(app,result){
  const {entry,target,recipe}=result.terrain;
  const message='已生成 '+entry;
  recent.set(app,{entry,recipe,copy:result.copy});
  app.log(message+'　配方 '+recipe);
  if(!target)return app.toast(message+'。工程还有变动，请检查并更新资源。',true);
  let reason;
  app.busy('试载地形资源…');
  try{
    const loaded=await app.op('resources.reload',{target,replay:false},result.revision,e=>reason=errorLabel(e));
    if(!loaded)return app.toast(message+'。试载未完成，'+reason,true);
  }finally{app.busy();}
  if(app.state.dirty)return app.toast(message+'。已保留草稿，保存后可从场景列表打开。');
  if(await app.scenes.open(entry))app.toast(message+'。工程入口未变。');
}

export async function showTerrain(app,path,editing=false){
  await app.scenes.pause();
  await app.queue;
  await app.sync(true);
  if(app.scenes.foreign||app.review.active)return app.toast('请先结束回看，返回编辑场景。',true);
  const s=app.state;
  if(editing){
    const prior=recent.get(app);
    return sculpt(app,mount,prior?.copy===s.copy&&prior.entry===s.editorScene?prior.recipe:null);
  }
  app.modal('地形　·　从高度图生成新场景',`<div class="terrain">
    <div class="terrain-source">
      <label for="terrainSource">原稿</label>
      <input id="terrainSource" list="terrainSources" placeholder="输入工程内路径或选择高度图、地形配方" autocomplete="off" spellcheck="false">
      <datalist id="terrainSources"></datalist><datalist id="terrainHeights"></datalist><datalist id="terrainImages"></datalist>
      <button id="terrainOpen">载入原稿</button>
      <button id="terrainRefresh" title="重新查找 art/ 与资源中的图片和配方">${icon('reset')}刷新列表</button>
    </div>
    <div class="terrain-body">
      <div class="terrain-left">
        <div class="terrain-tools">
          <b>材质分布</b><span class="muted">点按采样 · 拖动平移 · 滚轮缩放</span>
          <button id="terrainGrid" class="on push">网格</button>
          <button id="terrainFit" aria-label="完整显示地形">${icon('focus')}全图</button>
        </div>
        <div class="terrain-frame"><canvas id="terrainCanvas" aria-label="地形俯视图"></canvas>
          <span id="terrainEmpty">选择原稿后可以在这里查看地形范围和采样。</span></div>
        <div id="terrainInfo"></div><div id="terrainSample" aria-live="polite"></div>
      </div>
      <div id="terrainFields"><p>将单通道 8 位或 16 位 PNG 放在工程的 <code>art/</code> 目录，刷新列表后载入。</p>
        <p>可以从 257 × 257 像素开始。配方命名为 <code>terrain.json</code> 或 <code>*.terrain.json</code> 会自动列出。</p></div>
    </div>
    <div class="terrain-target">
      <label><span id="terrainMode">配方</span><input id="terrainRecipe" spellcheck="false" placeholder="art/valley/terrain.json"></label>
      <label>新场景目录<input id="terrainOut" spellcheck="false" placeholder="scenes/valley"></label>
      <label class="terrain-toggle" title="${s.dirty?'请先保存当前草稿。':esc(s.editorScene)}">
        <input type="checkbox" id="terrainInherit" ${s.dirty?'disabled':''}>${s.dirty?'保存后可继承场景':'继承当前场景'}</label>
    </div>
    </div>`,
    `<span id="terrainStatus" role="status"></span>${btn('dismiss','','取消','取消')}
      <button id="terrainPlan" disabled>试算</button>
      <button id="terrainCreate" class="primary" disabled>${s.dirty?'生成副本':'生成并打开'}</button>`);
  const own=$('.terrain'),dialog=$('#modal'),source=$('#terrainSource'),status=$('#terrainStatus');
  const recipe=$('#terrainRecipe'),out=$('#terrainOut'),inherit=$('#terrainInherit');
  const create=$('#terrainCreate'),preview=$('#terrainPlan'),info=$('#terrainInfo'),sample=$('#terrainSample');
  const canvas=$('#terrainCanvas'),map=new TerrainMap(canvas,pick),fields=new TerrainFields($('#terrainFields'),changed);
  const file=$('#terrainOpen'),mode=$('#terrainMode');
  const active=()=>own.isConnected&&dialog.open;
  let current,original,plan,busy=false,writing=false,serial=0,manual=false,search;
  const say=(msg,error=false)=>{
    status.textContent=msg;status.title=msg;status.classList.toggle('error',error);
  };
  function fail(e){
    const issue=e.info?.issues?.[0],at=issue?.path||e.info?.file||e.info?.path||'';
    say([at,issue?.message||e.message||errorLabel(e)].filter(Boolean).join('　'),true);
  }
  function buttons(){
    const other=current!==undefined&&current.path!==source.value;
    file.disabled=busy||!source.value;
    preview.disabled=busy||!current||other||!!fields.error;
    create.disabled=preview.disabled||!plan||!out.value;
    own.inert=busy;
    own.setAttribute('aria-busy',String(busy));
    for(const b of $$('[data-action="dismiss"]',dialog))b.disabled=writing;
  }
  function lock(message){
    busy=!!message;
    if(message)say(message);
    buttons();
  }
  const cancel=e=>{if(writing)e.preventDefault();};
  dialog.addEventListener('cancel',cancel);
  dialog.addEventListener('close',()=>{
    clearTimeout(search);
    dialog.removeEventListener('cancel',cancel);
    release();
  },{once:true});
  function release(){
    serial++;
    if(plan)app.op('terrain.sample',{ticket:plan.ticket,release:true},undefined,()=>{});
    plan=null;
  }
  function changed(error=''){
    release();
    if(!current)return;
    const modified=JSON.stringify(fields.value)!==original;
    if(!manual&&current.source)recipe.value=modified?current.newRecipe:current.recipe;
    const existing=current.source&&recipe.value===current.recipe;
    mode.textContent=existing?'沿用配方':'新配方';
    canvas.classList.add('old');
    info.textContent=map.report?'上一次试算，修改后请重新试算。':'';
    sample.textContent='';
    say(error||'确认时仅创建新文件，原件与工程入口不变。',!!error);
    buttons();
  }
  async function pick(x,z){
    if(!active()||!plan||busy)return;
    const n=++serial;
    const reply=await app.op('terrain.sample',{ticket:plan.ticket,samples:[[x,z]]},undefined,e=>{
      if(n===serial){fail(e);release();buttons();}
    });
    if(!reply||n!==serial||!active())return;
    const p=reply.samples[0];
    map.marker=[x,z];map.draw();
    sample.innerHTML=`<div title="法线　${p.normal.map(num).join('　')}">地块 ${p.tile.join(', ')}　
      <span class="mono">X ${metric(x)}　Y ${metric(p.position[1])}　Z ${metric(z)}</span>
      <span class="push">坡度 ${metric(p.slope)}°</span></div>
      <div class="terrain-legend" title="采样点材质权重">${legend(plan.report.layers,p.layers)}</div>`;
  }
  async function forecast(){
    release();
    lock('正在试算地形、材质和远景误差…');
    const args={recipe:recipe.value,out:out.value};
    if(current.source)args.source=current.source;
    if(!current.source||current.recipe!==args.recipe||JSON.stringify(fields.value)!==original)args.value=structuredClone(fields.value);
    if(inherit.checked)args.scene=s.editorScene;
    const reply=await app.op('terrain.plan',{...args,preview:true,keep:true},undefined,fail);
    if(!reply){lock();return;}
    const {revision,ticket,report}=reply;
    plan={revision,ticket,report,args};
    const image=new Image();
    image.src=reply.image;
    try{await image.decode();}
    catch(e){fail(e);release();lock();return;}
    if(!active()){release();return;}
    map.set(report,image);
    $('#terrainEmpty').hidden=true;canvas.classList.remove('old');
    info.innerHTML=metrics(report);
    say('将创建 '+report.entry+' 与 assets/terrain/'+out.value.slice(7)+'/。原件与工程入口不变。');
    lock();
    await pick(...map.marker);
  }
  async function open(name){
    if(!name)return;
    lock('正在读取原稿…');
    const reply=await app.op('terrain.sources',{file:name},undefined,fail);
    if(!reply||!active()){lock();return;}
    current={...reply,path:name};
    original=JSON.stringify(current.value);manual=false;
    source.value=name;recipe.value=reply.recipe;out.value=reply.out;
    fields.load(current.value);
    changed();
    await forecast();
  }
  async function list(query='',all=false){
    const result=await app.op('terrain.sources',{query,limit:100},undefined,fail);
    if(!result||!active())return;
    const option=({file,resolution,bits})=>`<option value="${esc(file)}">${bits?resolution.join(' × ')+' · '+bits+' 位':
      file.endsWith('.json')?'地形配方':'JPEG'}</option>`;
    $('#terrainSources').innerHTML=result.items.map(option).join('');
    if(all){
      $('#terrainHeights').innerHTML=result.items.filter(i=>i.gray).map(option).join('');
      const images=await app.op('terrain.sources',{only:'images',limit:100},undefined,fail);
      if(!active())return;
      if(images)$('#terrainImages').innerHTML=images.items.map(option).join('');
      if(!current&&!result.items.length)say('没有找到配方或灰度 PNG，可直接在原稿栏输入文件路径。');
    }
    return result.items[0]?.file;
  }
  source.oninput=()=>{
    clearTimeout(search);
    buttons();
    if(source.value!==current?.path)say('点击「载入原稿」将替换面板中的设置。');
    search=setTimeout(()=>list(source.value),220);
  };
  source.onkeydown=e=>{if(e.key==='Enter'&&!file.disabled)file.click();};
  file.onclick=()=>open(source.value);
  $('#terrainRefresh').onclick=async()=>{const first=await list('',true);if(first&&!current){source.value=first;buttons();}};
  $('#terrainFit').onclick=()=>map.fit();
  $('#terrainGrid').onclick=e=>{map.grid=!map.grid;e.currentTarget.classList.toggle('on',map.grid);map.draw();};
  recipe.oninput=()=>{manual=true;changed(fields.error);};
  out.oninput=inherit.onchange=()=>changed(fields.error);
  preview.onclick=forecast;
  create.onclick=async()=>{
    if(!plan||busy)return;
    writing=true;
    lock('正在逐块生成几何与碰撞，请稍候…');
    const result=await app.op('terrain.create',{...plan.args,ticket:plan.ticket},plan.revision,fail);
    plan=null;
    writing=false;
    lock();
    if(!result)return;
    dialog.close();
    await mount(app,result);
  };
  buttons();
  const first=await list('',true);
  if(active()&&!source.value){
    const prior=recent.get(app);
    source.value=path||(prior?.copy===s.copy&&prior.entry===s.editorScene&&prior.recipe)||first||'';
    if(source.value)await open(source.value);
  }
}
