// The file in the editor, the project's entry and the currently running
// room are independent. Selection and writes always carry the file scope.
import {$,$$,esc,icon,btn,api,errorLabel} from './ui.js';

const short=path=>path.split('/').at(-1);
const marked=r=>r.active&&!r.meta&&!r.receipt&&(r.note||r.iv.markers.length||r.iv.events.length);

export class Scenes{
  constructor(app){this.app=app;}
  get live(){
    const {player,state:s}=this.app;
    return player.content===s.content&&player.last?player.last.scene:s.scene;
  }
  get foreign(){
    const s=this.app.state;
    return this.live!==s.editorScene||s.scene!==s.editorScene;
  }
  async ready(path=this.live){
    if(path===this.app.state.scene)return true;
    // A marker jump may itself be servicing a CLI command. Publish the
    // post-seek scene before asking the server to select a duplicate ID.
    await this.app.sync(true);
    return this.live===path&&this.app.state.scene===path;
  }
  header(){
    const {state:s,player,review}=this.app,path=this.live,foreign=path!==s.editorScene;
    const node=$('#sceneNotice'),route=$('#routeLabel');
    const crumb=$('#sceneChooser',this.app.docks.panels.get('tree'));
    const backCell=this.cellHost;
    const linked=backCell?.copy===s.copy&&backCell.scene===s.editorScene&&s.scenes.includes(backCell.root);
    const partition=$('#partitionChooser',this.app.docks.panels.get('tree'));
    if(partition){
      const spec=s.document.files[s.editorScene].partition;
      partition.hidden=foreign||!linked&&(s.dimension!=='3d'||!spec);
      partition.dataset.action=linked?'cellHost':'partition';
      partition.title=linked?'返回分区宿主 '+backCell.root:'查看加载状态、来源与范围';
      partition.innerHTML=icon('globe')+'<span class="clip">'+(linked?'返回宿主 · '+esc(short(backCell.root)):
        '场景分区 · '+(spec?.cells.length||0))+'</span>'+icon('right',13);
    }
    const custom=s.editorScene!==s.entryScene||!!s.editorArrival;
    if(crumb){
      crumb.hidden=s.scenes.length<2&&!foreign&&!custom;
      crumb.title='打开场景 · '+path+'  (Ctrl+Shift+O)';
      crumb.classList.toggle('live',foreign);
      crumb.innerHTML=icon('scene')+'<strong class="clip">'+esc(short(path))+'</strong><small class="push">'+
        (foreign?'现场':custom?'编辑':'入口')+'</small>'+icon('down',13);
    }
    if(route){
      route.title=s.path+' · '+path;
      route.textContent=s.project+' · '+path;
    }
    node.hidden=!foreign&&!custom||!!player.failure;
    if(node.hidden){node.replaceChildren();return;}
    node.classList.toggle('live',foreign);
    const prefix=foreign?'现场只读':s.editorArrival?'指定入场':'编辑场景';
    const other=foreign?'编辑中 '+s.editorScene:'入口 '+s.entryScene;
    const back=foreign?btn('backToScene','stop','结束当前试玩，回到 '+s.editorScene,'回编辑'):
      review.active?'':btn('playEntry','play','从 '+s.entryScene+' 试玩，不改变编辑对象','入口试玩');
    const last=player.lastClip;
    const replay=!foreign&&!review.active&&last?.recordedTicks&&last.scene!==s.editorScene?
      btn('replay','loop','从 '+last.scene+' 重播到第 '+last.recordedTicks+' 步','重播至 '+last.recordedTicks):'';
    node.innerHTML=`<strong>${prefix}</strong><span class="clip" title="${esc(path)}">${esc(short(path))}</span>
      <span class="clip route-target" title="${esc(other)}">${esc(other)}</span><i class="push"></i>${replay}${back}
      ${foreign?btn('openLive','folder','打开现场源文件 '+path,'打开来源','primary'):''}`;
  }
  pause(){
    const {player,review}=this.app;
    player.observer.exitFlight();
    if(review.active)review.pause();
    else if(player.api&&player.playing)return player.operate('pause');
  }
  async picker(path){
    const app=this.app,s=app.state;
    await this.pause();
    await this.ready();
    app.modal('场景　·　'+s.scenes.length,`<div class="scene-picker">
      <div class="filter"><label>${icon('search')}<input type="search" id="sceneSearch" autocomplete="off" placeholder="筛选路径　·　↑ ↓ 浏览　Enter 打开"></label></div>
      <div class="scene-list scroll"></div><div class="scene-info"></div>
      <details class="scene-arrival"><summary>本次入场参数 <small></small></summary>
        <textarea id="arrivalJson" spellcheck="false" placeholder="{}" aria-label="入场参数 JSON 对象"></textarea>
        <div><button id="useArrival">使用现场参数</button><button id="clearArrival">清空</button>
          <span class="muted">只影响试玩与录制，关闭会话后清除。</span></div>
        <p id="arrivalError" class="error" hidden></p></details>
      <div class="scene-track"></div></div>`,
      btn('dismiss','','取消','取消')+'<button id="switchScene" class="primary">打开场景</button>');
    const input=$('#sceneSearch'),list=$('.scene-list'),info=$('.scene-info'),track=$('.scene-track'),go=$('#switchScene');
    let selected=path||this.live,rows,sequence=0,detail;
    const entry=$('#arrivalJson'),use=$('#useArrival'),issue=$('#arrivalError'),drafts=new Map();
    if(s.editorArrival)drafts.set(s.editorScene,JSON.stringify(s.editorArrival,null,2));
    if(app.player.failure&&s.editorArrival)$('.scene-arrival').open=true;
    const read=()=>{
      try{
        const value=JSON.parse(entry.value.trim()||'{}');
        if(!value||typeof value!=='object'||Array.isArray(value))throw Error('请输入一个 JSON 对象。');
        issue.hidden=true;
        $('.scene-arrival small').textContent=Object.keys(value).length?'· 已指定':'';
        return value;
      }catch(e){
        issue.hidden=false;issue.textContent=errorLabel(e);
        $('.scene-arrival small').textContent='· 请检查';
      }
    };
    entry.oninput=()=>{drafts.set(selected,entry.value);read();};
    $('#clearArrival').onclick=()=>{entry.value='';entry.oninput();};
    use.onclick=()=>{entry.value=JSON.stringify(app.player.last.arrival,null,2);entry.oninput();};
    const choose=name=>{
      selected=name;
      entry.value=drafts.get(name)||'';
      use.disabled=!app.player.last?.arrival||name!==this.live;
      read();
      const n=++sequence;
      for(const row of $$('.scene-item',list)){
        const on=row.dataset.path===name;
        row.classList.toggle('chosen',on);
        if(on)row.scrollIntoView({block:'nearest'});
      }
      go.disabled=!name;
      info.classList.remove('error');
      info.textContent=name?'正在读取场景…':'没有匹配的场景';
      if(!name)return;
      detail=this.source(name).then(r=>{
        if(n!==sequence)return;
        info.innerHTML=`<b>${esc(r.name)}</b> · ${r.dimension.toUpperCase()} · ${r.entities} 对象 · ${r.prefabs} 预制体
          <small class="clip">${esc(name)}</small>`;
        return true;
      }).catch(e=>{
        if(n!==sequence)return;
        const issue=e.info?.issues?.[0];
        info.classList.add('error');
        info.textContent=[errorLabel(e),issue?.file||name,issue?.path,issue?.message].filter(Boolean).join(' ');
        go.disabled=true;
      });
    };
    const render=()=>{
      const terms=input.value.toLowerCase().trim().split(/\s+/);
      rows=s.scenes.filter(k=>terms.every(term=>k.toLowerCase().includes(term)));
      list.innerHTML=rows.map(k=>`<button class="scene-item" data-path="${esc(k)}">
        ${icon('scene')}<span class="clip">${esc(k.slice(7))}</span><i class="push"></i>
        ${k===s.entryScene?'<small>入口</small>':''}${k===s.editorScene?'<small class="editing">编辑中</small>':''}
        ${k===this.live?'<small class="now">现场</small>':''}</button>`).join('');
      choose(rows.includes(selected)?selected:rows[0]);
    };
    input.oninput=render;
    input.onkeydown=e=>{
      if(e.isComposing||!rows.length)return;
      if(e.key==='Enter')go.click();
      if(e.key==='ArrowUp'||e.key==='ArrowDown'){
        e.preventDefault();choose(rows[(rows.indexOf(selected)+(e.key==='ArrowUp'?-1:1)+rows.length)%rows.length]);
      }
    };
    list.onclick=e=>{const b=e.target.closest('.scene-item');if(b)choose(b.dataset.path);};
    list.ondblclick=e=>{if(e.target.closest('.scene-item'))go.click();};
    go.onclick=async()=>{
      const arrival=read();
      if(!arrival){$('.scene-arrival').open=true;entry.focus();return;}
      // Opening can overtake validation of a large scene. Keep errors at
      // the selected row and ignore requests superseded by a newer choice.
      const n=sequence;
      go.disabled=true;
      if(!await detail||n!==sequence||!go.isConnected||!$('#modal').open)return;
      go.disabled=false;
      this.open(selected,false,arrival);
    };
    render();input.focus();
    const r=app.review,history=(r.active?r.clip?.history:app.player.timeline)||[];
    if(history.length>1){
      track.innerHTML='<div>本次试玩的切场记录</div>'+history.slice(-16).map(v=>`<button data-at="${v.ticks}" title="${esc(v.scene)}">
        ${v.ticks} · ${esc(short(v.scene||'切换'))}</button>`).join('');
      track.onclick=async e=>{
        const item=e.target.closest('button[data-at]');
        if(!item)return;
        $('#modal').close();
        if(!r.active)await r.freeze(true);
        r.pause();await r.seek(+item.dataset.at);
      };
    }
  }
  source(scene,id){
    const app=this.app;
    return api('ui',{v:1,session:app.session,copy:app.state.copy,op:'source',args:{scene,id}});
  }
  async identify(node,id){
    const path=this.live;
    try{
      const source=await this.source(path,id);
      if(this.live!==path||this.app.state.selection!==id)return;
      node.innerHTML=source.origin==='partition'?this.cellInfo(source.cell):source.origin==='scene'?
        `<code class="wrap">${esc(path)}<br>${esc(source.path)}</code>
        ${btn('openLive','folder','打开此场景并选中同名源对象','编辑源对象','stage-link')}`:
        '该场景源文件中没有同名对象，请检查生成它的脚本或玩法代码。';
    }catch(e){node.textContent=errorLabel(e);}
  }
  cellInfo(cell){
    return `<code class="wrap">${esc(cell.scene)}<br>${esc(cell.entity)}</code>
      <div class="hint">区内对象只读。修改来源会影响所有引用这个子场景的分区。</div>
      ${btn('openCell','folder','打开子场景并定位本地对象','编辑共享来源','stage-link')}`;
  }
  async openCell(){
    const app=this.app,id=app.state.selection,path=this.live;
    try{
      await this.pause();
      await app.sync(true);
      const result=await this.source(path,id);
      if(result.origin!=='partition'||app.state.selection!==id||this.live!==path||
        app.state.revision!==result.revision)return app.toast('现场已变化，请重新选择分区对象。',true);
      const {scene,entity}=result.cell;
      await this.open(scene,result.source.origin==='scene'?entity:false,undefined,{root:path,...result.cell});
    }catch(e){app.error(e);}
  }
  async returnToHost(){
    const back=this.cellHost;
    if(!back||back.copy!==this.app.state.copy||back.scene!==this.app.state.editorScene)return;
    if(await this.open(back.root))await this.app.action('partition:'+back.id);
  }
  async open(scene,follow=false,arrival,fromCell){
    const app=this.app,{state:s,review:r,player:p}=app;
    if(!s.scenes.includes(scene))return app.toast('现场未对应到工程内的场景。',true);
    await this.pause();
    if(!await this.ready())return app.toast('现场已切换，请重新选择。',true);
    if(s.dirty){
      app.modal('请先保存当前修改',`<p class="wrap">${esc(s.editorScene)} 还有 ${s.changes.length} 项修改。保存或放弃后，可以打开另一个场景。</p>`,
        btn('dismiss','','取消','取消')+(this.foreign?btn('backToScene','stop','返回草稿','返回草稿','primary'):btn('save','save','核对修改','核对并保存','primary')));
      return;
    }
    if(marked(r)){
      app.modal('请先保存标注','<p>打开源场景会结束本次回看。保存后可以从反馈列表重现当前时刻。</p>',
        btn('dismiss','','继续回看','继续回看')+'<button id="saveAndOpen" class="primary">保存反馈并打开</button>');
      $('#saveAndOpen').onclick=async()=>{
        $('#modal').close();
        try{await r.save(r.note);await this.open(scene,follow,arrival,fromCell);}
        catch(e){app.error(e);}
      };
      return;
    }
    $('#modal').close();
    try{
      const id=typeof follow==='string'?follow:follow&&app.state.selection;
      const linked=id&&(await this.source(scene,id)).origin==='scene';
      const result=await app.op('scene.open',{scene,arrival,receipt:r.receipt?.id,...(linked?{id}:{})});
      if(!result)return;
      this.cellHost=fromCell?{...fromCell,copy:s.copy}:null;
      this.header();
      if(p.failure)return;
      if(app.state.view.mode==='game')await app.op('view',{mode:'scene'});
      app.docks.show('tree','inspector');
      if(linked&&p.last?.entities[id])await p.observer.focus();
      app.log('编辑场景 · '+scene+'　工程入口 · '+s.entryScene);
      return true;
    }catch(e){app.error(e);}
  }
  async back(){
    $('#modal').close();
    const {review:r,state:s,player:p}=this.app;
    if(r.active){
      if(s.dirty){r.pause();r.seek(0);return;}
      await this.open(s.editorScene,false,s.editorArrival);
    }else{
      await p.operate('stop');
      this.app.syncSoon();
    }
  }
  async entry(){
    const app=this.app,s=app.state;
    if(app.review.active)return app.toast('请先结束回看。');
    try{
      await app.op('view',{mode:'game'});
      await app.player.replay({scene:s.entryScene,seed:s.document.files['game.json'].seed??1,steps:[],recordedTicks:0});
      await app.player.operate('play');
    }catch(e){app.error(e);}
  }
}
