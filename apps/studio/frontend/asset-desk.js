// The directory is the mounted project inventory. Reference evidence and
// move decisions always come from the SDK against the saved originals.
import {$,$$,esc,icon,btn,errorLabel} from './ui.js';
import {destination,moveHistory} from './asset-moves.js';
import {bindImport,bytes,fileDrop,review} from './asset-import.js';
import {listFbx,reviewFbx,registerFbx,conversionNotice} from './asset-fbx.js';
import {actorNotice,makeActor,tryActor} from './asset-actor.js';
import {trySpawn,entryHistory} from './actor-play.js';
import {details} from './thumbnails.js';

const parent=file=>file.split('/').slice(0,-1).join('/');
const basename=file=>file.split('/').at(-1);
const label={manifest:'工程',scene:'场景',prefab:'预制件',gltf:'模型',data:'数据',
  cell:'分区',literal:'代码',soundBank:'音库',terrain:'地形',scatter:'散布',locomotion:'角色配置'};
const listSize=50,detailSize=20;

export function acceptMedia(app,panel){
  fileDrop(panel,files=>{
    if(!app.state||$('#modal').open)return;
    review(openAssets(app),files,'assets');
  });
  const scene=app.player.observer;
  fileDrop(scene.root,(files,event)=>{
    if(!app.state||$('#modal').open||event.target.closest('#topMap'))return;
    if(scene.drag||scene.flying||scene.placement.active||scene.placing||scene.overhead?.drag){
      app.toast('请先完成当前编辑，再拖入素材。');return;
    }
    const drop=files.some(file=>file.name.toLowerCase().endsWith('.glb'))?scene.placement.captureDrop(event):null;
    review(openAssets(app),files,'assets',undefined,drop);
  });
  // A file missed the scene by a few pixels. Don't let the browser navigate
  // away from an unsaved scene or interfere with ordinary text / panel drags.
  for(const type of ['dragover','drop'])document.addEventListener(type,e=>{
    if(!e.defaultPrevented&&e.dataTransfer.types.includes('Files')){
      e.preventDefault();e.dataTransfer.dropEffect='none';
      if(type==='drop'&&app.state&&!$('#modal').open)app.toast('请把素材拖到场景视口或资源栏。');
    }
  });
}

export function openAssets(app,file=''){
  if($('#modal').open)$('#modal').close();
  const desk=new Assets(app);
  desk.open(file);
  return desk;
}

function pages(offset,limit,total){
  if(total<=limit)return '';
  return `<div class="asset-pages">
    <button data-page="${offset-limit}" ${offset?'':'disabled'}>上一页</button>
    <span>${Math.floor(offset/limit)+1} / ${Math.ceil(total/limit)}</span>
    <button data-page="${offset+limit}" ${offset+limit<total?'':'disabled'}>下一页</button></div>`;
}

async function showModel(desk,file){
  const {app}=desk,{stamp,editorScene:scene}=app.state;
  const button=$('#assetModelImage'),item=app.panels.catalog.cache.get(file);
  if(!button||!app.panels.catalog.sheets||app.player.playing)return;
  const frame=item?{image:item.toDataURL(),framing:item.dataset.detail!=null?'detail':'full'}:
    (await app.op('catalog.thumbnails',{sources:[file],stamp,scene},undefined,()=>{}))?.items?.[0];
  if(!frame?.image||!desk.valid()||!button.isConnected||stamp!==app.state.stamp)return;
  $('img',button).src=frame.image;
  button.hidden=false;
  if(frame.framing==='detail')button.title='局部放大 · 查看完整模型';
  button.onclick=()=>$('#assetOpenPreview').click();
}

class Assets{
  constructor(app){
    this.app=app;this.copy=app.state.copy;
    this.pages=pages;
  }
  open(file){
    this.app.modal('工程资源',`<div id="assetDesk">
      <aside>
        <div class="asset-directory">
          <button id="assetParent" title="上一级目录" aria-label="上一级目录">${icon('folder',15)} ↑</button>
          <code id="assetLocation" class="clip"></code>
        </div>
        <label class="filter">${icon('search',14)}<input type="search" placeholder="搜索当前目录和下级" id="assetQuery"
          aria-label="搜索工程资源"></label>
        <div class="scroll" id="assetFiles"></div><div id="assetPages"></div>
      </aside>
      <section class="scroll" id="assetInfo"></section>
    </div>`,`<button id="assetImport">${icon('plus')}导入…</button>
      <input hidden multiple type="file" id="assetImportFiles">
      ${this.app.player.native?'<button id="assetFbx">FBX 导入与更新…</button>':''}
      <button id="assetHistory">${icon('history')}移动记录</button>
      <button id="assetRestoreEntry" hidden>恢复原入口…</button>
      <span class="push"></span>`+btn('dismiss','','关闭资源管理','关闭'));
    this.dialog=$('#modal');this.root=$('#assetDesk');
    this.right=$('#assetInfo');this.files=$('#assetFiles');this.search=$('#assetQuery');
    this.search.oninput=()=>{
      clearTimeout(this.delay);this.delay=setTimeout(()=>this.list(),100);
    };
    this.files.onclick=e=>{
      const item=e.target.closest('[data-resource]');
      if(!item)return;
      const path=item.dataset.resource;
      if(item.hasAttribute('data-directory'))this.folder(path);
      else this.inspect(path);
    };
    $('#assetHistory').onclick=()=>moveHistory(this);
    if($('#assetFbx'))$('#assetFbx').onclick=()=>listFbx(this);
    bindImport(this);
    entryHistory(this);
    $('#assetParent').onclick=()=>this.folder(parent(this.path));
    this.folder(file?parent(file):'assets',file);
  }
  reopen(file){return openAssets(this.app,file);}
  valid(){return this.root.isConnected&&this.dialog.open&&this.copy===this.app.state.copy;}
  paint(html){
    this.right.innerHTML=html;
    this.right.scrollTop=0;
    return this.right;
  }
  problem(error,again){
    const info=error.info||{};
    const hints={stale_plan:'这次预演已经过期，请重新核对。',
      read_only:'源文件只读，请确认是否有编辑权限。',bad_receipt:'未找到可用的备份，或文件已被其他人改写。',
      bad_path:'请使用 assets/ 下的有效路径，保持扩展名，避开保留名称与仅大小写变更。',
      exists:'目标名称已经存在。请选择新名字。',source_conflict:'工程文件已有变化。请先检查资源更新。',
      reserved_asset:'代码模块和固定图标不能在这里改名。'};
    const details=[info.file,info.path,info.backup,info.recovery,...(info.clips||[]),...(info.issues||[]).map(e=>
      [e.file,e.path,e.message].filter(Boolean).join(' '))].filter(Boolean);
    this.paint(`<h2>本次操作未完成</h2><p class="warning wrap">${esc(hints[info.code]||errorLabel(error))}</p>
      ${details.length?'<pre class="wrap">'+esc(details.join('\n'))+'</pre>':''}
      ${['source_conflict','existing_issues'].includes(info.code)?'<button id="assetRefresh">检查资源更新</button>':''}
      ${again?'<button id="assetRetry">返回</button>':''}`);
    if($('#assetRefresh'))$('#assetRefresh').onclick=()=>{this.dialog.close();this.app.action('resources');};
    if(again)$('#assetRetry').onclick=again;
  }
  async read(op,args,text,again){
    const box=this.paint(`<p class="muted" role="status">${esc(text)}…</p>`).firstElementChild;
    let issue;
    const result=await this.app.op(op,args,undefined,e=>issue=e);
    if(!this.valid()||!box.isConnected)return;
    if(!result){this.problem(issue,again);return;}
    return result;
  }
  folder(path,file){
    this.path=path;this.search.value='';
    $('#assetParent').disabled=path==='assets';
    const crumb=$('#assetLocation');
    crumb.title=crumb.textContent=path;
    this.selected=file||'';
    this.list();
    if(file){this.inspect(file);return;}
    if(path==='assets'){
      this.paint(`<h2>选择资源或目录</h2>
        <p>拖入文件或点「导入」可添加独立 GLB、PNG、JPEG、WAV 和 Ogg Vorbis 副本。</p>
        <p>查看资源在哪些场景、模型和预制件中使用。选择左侧目录可以整批移动，或搜索下级目录中的文件。</p>
        <p class="hint">预演会列出引用的改写位置和需要人工处理的代码。确认后先试载，再写入工程。可用「移动记录」核对并撤销。</p>`);
    }else{
      this.paint(`<h2>${icon('folder',18)} ${esc(basename(path))}</h2><code class="wrap">${esc(path)}/</code>
        <p>可将此目录下的挂载文件整批转移到新路径。隐藏文件、空目录和未挂载原稿留在原处。</p>`);
      destination(this,path);
    }
  }
  async list(offset=0){
    const folder=this.path,query=this.search.value.trim(),token=this.searchToken={};
    const result=await this.app.op('resources.list',{folder,query,offset,limit:listSize},undefined,e=>this.app.toast(e.message,true));
    if(!this.valid()||!result||token!==this.searchToken)return;
    this.files.innerHTML=result.items.map(({file,directory,count})=>{
      const name=query?file.slice(folder.length+1):basename(file);
      return `<button data-resource="${esc(file)}" ${directory?'data-directory':''} title="${esc(file)}"
        aria-pressed="${this.selected===file}">${icon(directory?'folder':'file',14)}
        <span class="clip">${esc(name)}</span>${directory?`<small>${count}</small>`:''}</button>`;
    }).join('')||'<p class="hint">没有匹配资源</p>';
    this.files.scrollTop=0;
    const controls=$('#assetPages');
    controls.innerHTML=pages(offset,listSize,result.total);
    for(const b of $$('[data-page]',controls))b.onclick=()=>this.list(+b.dataset.page);
  }
  async inspect(file,offset=0){
    this.selected=file;
    for(const button of $$('[data-resource]',this.files))
      button.setAttribute('aria-pressed',String(button.dataset.resource===file));
    const data=await this.read('resources.why',{file,offset,limit:detailSize},'正在核对已保存的工程引用',()=>this.folder(this.path));
    if(!data)return;
    const row=(item,forward=false)=>{
      const name=forward?item.to:item.from,entity=item.entity||'';
      const clickable=name.startsWith('assets/')||this.app.state.scenes.includes(name);
      return `<button class="asset-edge" data-jump="${esc(name)}" data-owner="${esc(entity)}" ${clickable?'':'disabled'}>
        <span>${esc(label[item.kind]||item.kind)}</span><div>
          <code>${esc(name)}</code>${entity?`<em>${esc(entity)}</em>`:''}
          <small>${esc(item.at)}</small></div></button>`;
    };
    const group=(heading,items,total,forward=false)=>items.length?
      `<h3>${heading} · ${total}</h3>${items.map(v=>row(v,forward)).join('')}`:'';
    const media=/\.(png|jpe?g|wav|ogg)$/i.test(file);
    const decal=this.app.player.native&&this.app.state.dimension==='3d'&&/\.(png|jpe?g)$/i.test(file);
    const model=this.app.panels.catalog.cards.has(file);
    const skin=model&&file.endsWith('.glb')&&this.app.panels.catalog.media.get(file);
    const playable=skin?.geometry?.joints&&skin?.clips?.length;
    const update=this.app.state.assetUpdate;
    const imported=update?.kind==='fbx'&&update.files[0]===file;
    const paths=offset?'':data.paths.filter(path=>path.length>1).map(chain=>[chain[0].from,...chain.map(v=>v.to)]);
    this.paint(`<div class="asset-title">
      ${model?'<button id="assetModelImage" hidden aria-label="查看完整模型"><img alt=""></button>':''}
      <div><h2>${esc(basename(file))}<small>${bytes(data.bytes)}</small></h2>
      <code class="wrap">${esc(file)}</code>
      ${model||media?`<button id="assetOpenPreview">${icon(model?'cube':'visible',14)}${model?'预览与放置':'预览'}</button>`:''}
      ${playable?'<button id="assetActor">制作角色</button>':''}
      ${decal?'<button id="assetDecal" title="在原生 D3D12 场景中沿模型表面放置">贴到表面</button>':''}
      ${model?`<p class="hint">${esc(details(this.app.panels.catalog.media.get(file)))}</p>`:''}</div></div>
      ${imported?conversionNotice(update):''}
      ${actorNotice(this.app.state,file,data)}
      <div id="assetIntent"></div>
      ${data.draft?'<p class="warning">以下结果来自已保存的工程。请先保存草稿再移动。</p>':''}
      <div class="asset-counts">${data.directCount} 处引用　${data.dependencyCount} 个依赖　${data.sceneCount} 个场景${data.common?'　全局共享':''}</div>
      ${group('引用该文件',data.references,data.directCount)}
      ${group('该文件使用',data.dependencies,data.dependencyCount,true)}
      ${group('可能的动态引用',offset?[]:data.hints,data.hints.length)}
      ${paths.length?`<details><summary>间接路径示例</summary>${paths.map(p=>'<p class="wrap">'+esc(p.join(' → '))+'</p>').join('')}</details>`:''}
      ${data.scenes.length?`<h3>使用场景</h3>${data.scenes.map(s=>`<button data-jump="${esc(s)}">${icon('scene',13)}${esc(s)}</button>`).join('')}`:''}
      ${pages(offset,detailSize,Math.max(data.directCount,data.dependencyCount,data.sceneCount))}
      ${data.issueCount?'<p class="warning">有 '+data.issueCount+' 处输入无法完整分析，请检查资源。</p>':''}
      <p class="hint">代码动态拼接的路径可能无法识别。没有查到引用，也请保留原件。</p>`);
    if(!file.toLowerCase().endsWith('.lua')&&file.toLowerCase()!=='assets/icon.ico')destination(this,file);
    if(model)showModel(this,file);
    if(decal)$('#assetDecal').onclick=async()=>{
      const {app}=this;
      if(app.state.view.mode==='game'){app.toast('请先切到场景或并排视口。');return;}
      const entry=await app.op('catalog.preview',{source:'decal:'+file},app.state.revision);
      if(!entry||!this.valid()||this.selected!==file)return;
      this.dialog.addEventListener('close',()=>{
        if(this.copy===app.state.copy&&!this.dialog.open)app.player.observer.placement.begin(entry.item);
      },{once:true});
      this.dialog.close();
    };
    if(playable)$('#assetActor').onclick=()=>makeActor(this,file);
    if($('#actorTry'))$('#actorTry').onclick=()=>tryActor(this,file);
    if($('#actorRun'))$('#actorRun').onclick=()=>trySpawn(this,file);
    if(imported)$('#fbxReopen').onclick=()=>reviewFbx(this,{file:update.recipe,...(update.imports?{imports:update.imports}:{})});
    if(imported&&$('#fbxRegister'))$('#fbxRegister').onclick=()=>registerFbx(this,update.recipe);
    if(model||media)$('#assetOpenPreview').onclick=()=>{
      this.dialog.addEventListener('close',()=>{
        if(this.copy===this.app.state.copy&&!this.dialog.open)this.app.action('asset:'+file);
      },{once:true});
      this.dialog.close();
    };
    for(const b of $$('[data-page]',this.right))b.onclick=()=>this.inspect(file,+b.dataset.page);
    for(const b of $$('[data-jump]',this.right))b.onclick=()=>{
      const target=b.dataset.jump,id=b.dataset.owner;
      if(target.startsWith('assets/'))this.folder(parent(target),target);
      else if(target===this.app.state.editorScene&&id){this.dialog.close();this.app.select(id);}
      else this.app.scenes.open(target,id||false);
    };
  }
}
