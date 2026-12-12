import {$,$$,esc,icon,btn,titles,clock,api,clientId,errorLabel,clamp} from './ui.js';
import {Player} from './player.js';
import {Panels} from './panels.js';
import {Docks} from './docks.js';

const labels={hand:'平移 (Q)',move:'移动 (W)',rotate:'旋转 (E)',scale:'缩放 (R)'};
const settingsNames={data:'长期数据根目录',feedback:'反馈原件与提案',saves:'Windows 存档',studio:'工作台个人设置',build:'构建产物',cache:'工具缓存',temp:'临时文件',reports:'开发报告',reviews:'独立验收',dist:'发行归档',games:'新建游戏'};
const origins={engine:'引擎默认',local:'本机指定',data:'跟随数据根',cache:'跟随缓存',TMPDIR:'进程临时根'};
const sep='<span class="divider"></span>';
class Workbench{
  queue=Promise.resolve();
  connected=true;
  done=[];
  seen=new Set();
  constructor(){
    this.docks=new Docks(this);this.player=new Player(this);this.panels=new Panels(this);
    this.wire(document);
    $('#modal').addEventListener('close',()=>{$('#modal').replaceChildren();});
    window.addEventListener('pagehide',()=>{
      this.closed=true;
      this.player.close();
      fetch('leave',{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,body:JSON.stringify({clientId})}).catch(()=>{});
    });
    addEventListener('unhandledrejection',e=>this.error(e.reason));
  }
  async start(){
    try {
      const state=await api('bootstrap');
      this.session=state.session;
      await this.install(state);
      this.sync();
    }catch(e){this.busy('无法载入工程 · '+errorLabel(e),true);this.error(e);}
  }
  async install(s){
    const prev=this.state,changed=!prev||prev.copy!==s.copy;
    if(prev&&s.revision<prev.revision)return;
    this.state=s;
    this.docks.apply(s.layout);
    this.chrome();
    this.panels.refresh(prev);
    if(changed){
      this.busy('载入 '+s.title+' · WebGL 2');
      try{
        await this.player.load(s);
        this.busy();
        if(s.notice)this.toast(s.notice,true);
        if(s.trace?.recordedTicks&&s.trace.content===s.content){
          this.player.ticks=s.trace.recordedTicks;
          this.player.events=s.trace.steps;
          this.player.receive(this.player.api.control({steps:s.trace.steps}));
          this.player.release();
          this.log('已从开局恢复到累计第 '+this.player.ticks+' 步。');
        }
      }catch(e){this.busy('载入失败 · '+errorLabel(e),true);throw e;}
    }else{
      if(prev.content!==s.content)this.player.setDocument(s);
      if(JSON.stringify(prev.view)!==JSON.stringify(s.view)||prev.selection!==s.selection)this.player.paint();
    }
    if(this.player.last)this.frame(this.player.current(),true);
  }
  op(op,args={}){
    const copy=this.state.copy;
    const task=async()=>{
      if(copy!==this.state.copy)throw Error('当前工程已切换。');
      const result=await api('ui',{v:1,session:this.session,copy,op,base:this.state.revision,args});
      if(result.document)await this.install(result);
      return result;
    };
    const result=this.queue.then(task);
    this.queue=result.catch(async e=>{
      this.error(e);
      if(e.info?.code==='stale_revision'||e.info?.code==='wrong_session')await this.install(await api('bootstrap'));
      else this.panels.inspector();
    });
    return result.catch(()=>null);
  }
  async sync(){
    if(this.closed)return;
    const payload={copy:this.state.copy,revision:this.state.revision,done:this.done.slice()};
    if(this.player.last&&this.player.copy===this.state.copy){
      if(this.fresh||this.player.playing||this.player.traceDirty)payload.runtime=this.player.current();
      if(this.player.traceDirty)payload.trace=this.player.trace();
      this.fresh=this.player.traceDirty=false;
    }
    try{
      const result=await api('sync',payload);
      this.done.splice(0,payload.done.length);
      if(!this.connected){this.connected=true;this.chrome();this.log('已重新连接到当前会话。');}
      if(result.superseded){this.closed=true;this.player.close();this.busy('另一窗口已接管此会话。刷新页面可接回。',true);return;}
      if(result.closed){this.closed=true;this.player.close();this.busy('本机会话已关闭',true);return;}
      if(result.state&&result.state.revision>this.state.revision)await this.install(result.state);
      for(const c of result.commands)if(!this.seen.has(c.id)){
        this.seen.add(c.id);
        try{this.done.push({id:c.id,ok:true,result:await this.player.operate(c.op,c.args)});}
        catch(e){this.done.push({id:c.id,ok:false,message:errorLabel(e)});}
      }
    }catch(e){
      this.fresh=this.player.traceDirty=true;
      if(this.connected){this.connected=false;this.player.playing=false;this.player.release();this.chrome();this.error(Error('已断开，保留当前画面。正在重连…'));}
    }finally{
      if(!this.closed)setTimeout(()=>this.sync(),this.done.length?0:this.connected?135:1300);
    }
  }
  chrome(){
    const s=this.state;
    document.title=(s.dirty?'● ':'')+s.title+' · Ifscape Studio';
    $('#menu').innerHTML=`<div class="brand"><img src="mark.svg" alt=""><b>Ifscape <span>Studio</span></b></div>${['文件','编辑','视图','运行','帮助'].map(k=>btn('menu:'+k,'',k,k)).join('')}<button class="project clip" data-action="open" title="${esc(s.path)}">${icon('folder',14)}<span class="clip">${esc(s.title)}</span> ${s.dirty?'<i class="changed-dot"></i>':''}${icon('down',12)}</button><div class="push"></div>${btn('collaborate','link',s.collaborate?'关闭 CLI 协作':'允许本机 CLI 协作',s.collaborate?'协作中':'本机协作',s.collaborate?'enabled':'')}${btn('settings','gear','设置 · 文件位置')}`;
    $('#tools').innerHTML=`<div class="tool-group">${btn('undo','undo','撤销 (Ctrl+Z)','','',s.document.history.length?'':'disabled')}${btn('redo','redo','重做 (Ctrl+Y)','','',s.document.redo?'':'disabled')}${sep}${Object.entries(labels).map(([id,title])=>btn('tool:'+id,id,title,'',s.tool===id?'on':'')).join('')}${sep}${btn('space',s.view.space==='world'?'globe':'axis','坐标系',s.view.space==='world'?'世界':'局部','spaces')}</div>
    <div class="player-tools">${btn('play','play','播放 (F5)')}${btn('pause','pause','暂停 (F6)')}${btn('step','step','单步 (F7)')}${btn('stop','stop','停止并回到开局 (Shift+F5)')}</div>
    <div class="tool-group push"><span class="dirty">${s.dirty?'● '+s.changes.length+' 项未保存':''}</span>${btn('freeze','feedback','暂停并标记 (F8)','反馈 F8')}${sep}${btn('layouts','split','管理布局','布局')}</div>`;
    $('#viewbar').innerHTML=`<div class="tabs">${[['scene','场景'],['game','游戏'],['split','并排']].map(([id,label])=>btn('view:'+id,id,label,label,'tab '+(s.view.mode===id?'active':''))).join('')}</div><span class="push"></span><span class="dim-label">${s.dimension.toUpperCase()}</span>${btn('grid','grid','切换网格 (G)','',s.view.grid?'on':'')}${btn('expand','expand','最大化视口 (Shift+空格)')}`;
    $('#scene').hidden=s.view.mode==='game';$('#game').hidden=s.view.mode==='scene';
    $('#sceneLabel').textContent='';$('#gameLabel').textContent=s.view.mode==='split'?'游戏':'';
    $('#status').innerHTML=`<span class="health ${this.connected?'':'offline'}"></span><span id="connection">${this.connected?'已连接':'已断开'}</span>${sep}<span class="clip" title="${esc(s.path)}">${esc(s.project)} · ${esc(s.scene)}</span><span id="statusInfo" class="clip"></span><span class="push"></span><span id="currentTicks" class="mono"></span>${sep}<span class="revision mono" title="副本 ${s.copy}">r${s.revision}</span><span class="version">v${s.version}</span>`;
    this.player.resize();
  }
  frame(r,force){
    this.fresh=true;
    if(!r.entities)return;
    this.panels.time(r,force);
    if(!force&&performance.now()-this.lastFrame<90)return;
    this.lastFrame=performance.now();
    $('#currentTicks').textContent=clock(r.ticks)+'  ·  第 '+r.frame+' 帧';
    $('#connection').textContent=!this.connected?'连接已断开':r.playing?'运行中':r.ticks?'已暂停':'就绪';
    $('#studio').classList.toggle('playing',r.playing);
    $('#studio').classList.toggle('paused',!r.playing&&r.ticks>0);
  }
  busy(text,failed=false){
    $('#busy').hidden=!text;
    $('#busy span').textContent=text||'';
    $('#busy progress').hidden=failed;
  }
  toast(text,error=false){
    const node=$('#toast');clearTimeout(this.toastTimer);
    node.textContent=text;node.hidden=false;node.classList.toggle('error',error);
    this.toastTimer=setTimeout(()=>node.hidden=true,error?5800:2600);
  }
  log(text,error){this.panels.log(text,error);}
  error(e){
    const msg=errorLabel(e);
    this.log(msg+(e.info?.issues?' '+JSON.stringify(e.info.issues):''),true);this.toast(msg,true);
  }
  pop(rows,anchor){
    const popup=$('#popup');
    popup.replaceChildren();
    for(const row of rows){
      if(!row){popup.append(document.createElement('hr'));continue;}
      const [label,action,ic,shortcut]=row;
      const b=document.createElement('button');b.role='menuitem';
      b.innerHTML=`<span class="micon">${ic?icon(ic,14):''}</span><span>${esc(label)}</span><kbd>${esc(shortcut)}</kbd>`;
      b.onclick=()=>{popup.hidden=true;action?.();};popup.append(b);
    }
    popup.hidden=false;
    const rect=anchor.getBoundingClientRect?.();
    popup.style.left=clamp(rect?.left??anchor.clientX,4,innerWidth-popup.offsetWidth-6)+'px';
    popup.style.top=clamp(rect?.bottom??anchor.clientY,4,innerHeight-popup.offsetHeight-6)+'px';
  }
  modal(title,body,buttons=''){
    const dialog=$('#modal');
    dialog.innerHTML=`<nav class="dialog-head"><strong>${esc(title)}</strong>${btn('dismiss','close','关闭','','push')}</nav><div class="dialog-body scroll">${body}</div>${buttons?'<div class="dialog-actions">'+buttons+'</div>':''}`;
    if(!dialog.open)dialog.showModal();
  }
  menu(name,a){
    const d=this.docks;
    const layoutMenu=[...Object.keys(titles).map(id=>[titles[id],()=>d.show(id),id]),
      null,['恢复默认布局',()=>this.op('resetLayout'),'reset'],['找回独立窗口',()=>{for(const id of [...d.layout.floating])d.move(id,d.home(id));},'float']];
    const act=id=>()=>this.action(id,a);
    const menu={
      文件:[['打开工程…',act('open'),'folder','Ctrl+O'],['文件位置…',act('settings'),'gear'],null,['关闭工作台',act('quit'),'close']],
      编辑:[['撤销',act('undo'),'undo','Ctrl+Z'],['重做',act('redo'),'redo','Ctrl+Y'],null,['放弃临时修改',act('discard'),'reset']],
      视图:layoutMenu,
      运行:[['播放',act('play'),'play','F5'],['暂停',act('pause'),'pause','F6'],['单步',act('step'),'step','F7'],['停止',act('stop'),'stop','Shift+F5'],null,['标记这一帧',act('freeze'),'feedback','F8']],
      帮助:[['操作速查',act('help'),'info','?'],['协作会话',act('session'),'link']]
    };
    this.pop(menu[name],a);
  }
  async settings(){
    const data=await this.op('settings');
    if(!data)return;
    this.paths=data;
    this.modal('设置 · 文件位置',`<div class="setting-grid">${Object.entries(data.paths).map(([k,v])=>`<div><div><b>${settingsNames[k]}</b><small>${origins[v.source]} · ${v.effective==='next-launch'?'重启生效':'下次命令生效'}</small></div><span class="wrap path ${v.writable?'':'error'}" title="${esc(v.reason||'可写')}">${esc(v.path)}<small>${v.writable?'可写':'不可写'}</small></span>${btn('path:'+k,'inspector','设置位置')}${btn('explore:'+k,'folder','打开目录')}${btn('default:'+k,'reset','恢复默认','','',v.source==='local'?'':'disabled')}</div>`).join('')}</div><p class="muted">更换目录只影响下一次读写。原文件仍留在原处，不会自动迁移。</p>`);
  }
  pathDialog(key,reset){
    const row=this.paths.paths[key];
    this.modal(settingsNames[key],`<p class="wrap">当前位置　${esc(row.path)}</p>${reset?'':`<label class="file-input"><input id="pathInput" aria-label="新目录" value="${esc(row.path)}">${btn('browse','folder','选择目录')}</label>`}<div id="effects"></div>`,btn('settings','','取消','取消')+btn('previewPath','','查看影响','查看影响','primary'));
    const args={key,revision:this.paths.revision,preview:true};
    $('#modal [data-action="previewPath"]').onclick=async e=>{
      if(!reset)args.path=$('#pathInput').value;
      const preview=await this.op('settings.change',args);if(!preview)return;
      $('#effects').innerHTML=Object.entries(preview.settings.changes).map(([k,v])=>`<p class="wrap"><b>${settingsNames[k]}</b><br>${esc(v.from)} → ${esc(v.to)}</p>`).join('')+'<p>只改变后续位置，原目录保留。</p>';
      const action=$('#modal [data-action="previewPath"]');
      action.textContent='应用设置';
      if($('#pathInput'))$('#pathInput').readOnly=true;
      action.onclick=async()=>{const r=await this.op('settings.change',{...args,preview:false});if(r)this.settings();};
    };
  }
  async open(){
    const listing=await this.op('projects');if(!listing)return;
    this.modal('打开本地工程',`<p>选择已信任的若境工程。共创试玩会使用临时存档。</p><div class="file-input"><input id="pathInput" placeholder="工程路径或游戏 ID" aria-label="工程目录">${btn('browse','folder','选择目录')}</div><h3>已有工程</h3>${listing.games.filter(g=>g.id).map(g=>`<button class="project-row" title="${esc(g.path)}" data-action="chooseProject:${esc(g.path)}">${icon('scene')} ${esc(g.title)}<span class="muted push">${esc(g.id)}</span></button>`).join('')}`,btn('dismiss','','取消','取消')+btn('openPath','','打开','打开','primary'));
  }
  async action(id,a){
    const j=id.indexOf(':'),action=j<0?id:id.slice(0,j),key=id.slice(j+1);
    const s=this.state,d=this.docks;
    if(action==='menu')this.menu(key,a);
    else if(action==='layouts')this.menu('视图',a);
    else if(action==='tool')this.op('tool',{name:key});
    else if(action==='view')this.op('view',{mode:key});
    else if(action==='space')this.op('view',{space:s.view.space==='local'?'world':'local'});
    else if(action==='grid')this.op('view',{grid:!s.view.grid});
    else if(action==='expand')d.maximize();
    else if(action==='panelMenu'&&titles[key])this.pop(d.menu(key),a);
    else if(action==='root')this.op('select',{id:''});
    else if(action==='restore')this.op('edit',{path:key,restore:true});
    else if(action==='undo'||action==='redo')this.op(action);
    else if(action==='discard'||action==='quit'){
      const run=async()=>{
        if(action==='discard')await this.op('discard');
        else {this.closed=true;this.player.close();await this.op('close');this.busy('本机会话已关闭',true);}
      };
      if(!s.dirty)return run();
      this.modal('有未保存的修改',action==='quit'?'关闭后，本机保留恢复记录。':'放弃当前的临时修改？',btn('dismiss','','取消','取消')+btn('confirm','','继续','继续','primary'));
      $('#modal [data-action="confirm"]').onclick=()=>{$('#modal').close();run();};
    }else if(['play','step','stop','pause'].includes(action)){
      if(action==='play'&&s.view.mode==='scene')await this.op('view',{mode:'game'});
      try{this.player.operate(action);this.syncSoon();}catch(e){this.error(e);}
    }else if(action==='freeze'){this.player.operate('pause');d.show('feedback');}
    else if(action==='fold')this.panels.toggle(key);
    else if(action==='unfold'){this.panels.collapsed.clear();this.panels.tree();}
    else if(action==='eye'){
      const hidden=new Set(s.view.hidden);
      if(hidden.has(key))hidden.delete(key);else hidden.add(key);
      this.op('view',{hidden:[...hidden]});
    }else if(action==='clearLog'){this.panels.logRows=[];$('.log',this.panels.roots.get('console')).replaceChildren();}
    else if(action==='filter'){this.panels.assetType=key;this.panels.assets();}
    else if(action==='asset')this.panels.preview(key);
    else if(action==='jump'){$('#modal').close();this.select(key);}
    else if(action==='collaborate'){await this.op('collaborate',{enabled:!s.collaborate});this.toast(!s.collaborate?'本机协作已开启。可用 studio sessions 查询。':'已关闭本机协作。');}
    else if(action==='open')this.open();
    else if(action==='browse'){
      const input=$('#pathInput'),r=await api('choose',{path:input.value});
      if(r.path)input.value=r.path;
    }else if(action==='chooseProject')$('#pathInput').value=key;
    else if(action==='openPath'){
      const project=$('#pathInput').value.trim();if(!project)return;
      $('#modal').close();this.busy('正在构建 '+project+' …');
      try{await this.op('open',{project});}finally{this.busy();}
    }else if(action==='settings')this.settings();
    else if(action==='explore')this.op('settings.open',{key});
    else if(action==='path'||action==='default')this.pathDialog(key,action==='default');
    else if(action==='dismiss')$('#modal').close();
    else if(action==='session')this.modal('本机协作',`<div class="kv"><span>工程</span><span>${esc(s.path)}</span><span>副本</span><code>${s.copy}</code><span>会话</span><code>${s.session}</code><span>修订号</span><code>${s.revision}</code></div><p>${s.collaborate?'使用 CLI 查询本机会话。':'在顶部开启本机协作后，CLI 才能访问此会话。'}</p><pre>python ifscape.py studio state --session ${s.session} --json</pre>`);
    else if(action==='help')this.help();
  }
  select(id){
    this.op('select',{id}).then(()=>this.docks.show('inspector'));
  }
  syncSoon(){this.fresh=true;}
  help(){
    this.modal('若境 Studio · 操作速查',`<div class="kv"><span>F5 / F6</span><span>运行 / 暂停</span><span>F7 / F8</span><span>前进一帧 / 标记当前帧</span><span>Shift + F5</span><span>停止</span><span>Shift + 空格</span><span>最大化视口</span><span>Ctrl + Z / Y</span><span>撤销 / 重做</span><span>面板</span><span>拖动标签停靠，右键拆到独立窗口</span></div><p>在游戏视口内单击以接管键鼠。切出后自动释放按键。</p>`);
  }
  wire(doc){
    doc.addEventListener('pointerdown',e=>{if(!e.target.closest('#popup'))$('#popup').hidden=true;});
    doc.addEventListener('click',e=>{
      const action=e.target.closest('[data-action]'),tab=e.target.closest('[data-tab]'),row=e.target.closest('[data-node]');
      if(action){this.action(action.dataset.action,action);return;}
      if(tab)this.docks.show(tab.dataset.tab);
      else if(row)this.select(row.dataset.node);
    });
    doc.addEventListener('contextmenu',e=>{
      const tab=e.target.closest('[data-tab]'),row=e.target.closest('[data-node]');
      if(!tab&&!row)return;
      e.preventDefault();
      if(tab)this.pop(this.docks.menu(tab.dataset.tab),e);
      if(row)this.pop([['检查对象',()=>this.select(row.dataset.node),'inspector'],['切换可见性',()=>this.action('eye:'+row.dataset.node),'visible']],e);
    });
    doc.addEventListener('keydown',e=>{
      if(e.isComposing||e.repeat||!this.state||e.target.closest('input,textarea,select,[contenteditable=true]'))return;
      if(e.key==='Escape'){$('#popup').hidden=true;return;}
      if($('#modal').open)return;
      let action;
      if(e.ctrlKey||e.metaKey)action=({KeyZ:e.shiftKey?'redo':'undo',KeyY:'redo',KeyO:'open'})[e.code];
      else if(e.shiftKey)action=({F5:'stop',Space:'expand',Slash:'help'})[e.code];
      else action=({F5:'play',F6:'pause',F7:'step',F8:'freeze',KeyQ:'tool:hand',KeyW:'tool:move',KeyE:'tool:rotate',KeyR:'tool:scale',KeyG:'grid'})[e.code];
      if(action){e.preventDefault();this.action(action);}
      if(e.target.dataset.node&&e.key==='Enter')this.select(e.target.dataset.node);
    });
  }
}
const app=new Workbench();
app.start();
