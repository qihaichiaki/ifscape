// Search and selection stay local to the displayed hierarchy. Runtime
// instances are a separate read-only collection, never extra scene rows.
import {$,$$,icon,btn,esc,ptr} from './ui.js';
import {references} from './material-values.js';
import {bindParenting} from './parenting.js';

const scopes=[['all','全部'],['mesh','模型'],['light','灯光'],['body3d','碰撞'],['live','动态']];
const label=e=>e.properties?.name||e.id;
const file=e=>e.mesh?.model||e.sprite?.texture||'';
const source=id=>'/entities/'+ptr(id)+'/';

export class Hierarchy{
  collapsed=new Set();
  scope='all';
  rows=new Map();
  indices=new Map();
  constructor(app,root){
    this.app=app;
    this.root=root;
    root.innerHTML=`<button id="sceneChooser" data-action="scenes" hidden></button>
    <button id="partitionChooser" data-action="partition" hidden></button><div class="filter">
      <label>${icon('search',14)}<input id="find" type="search" placeholder="搜索对象" aria-label="搜索场景对象"
        title="按名称、ID、预制体、材质名和资源路径搜索。方向键浏览，Enter 定位。" autocomplete="off"></label>
      ${btn('lightIcons','sun','显示或隐藏未选中的灯光与探针图标','','lamp-toggle')}
      ${btn('colliderLayer','collision','显示或隐藏碰撞层 · 选取线框或中心点','','body-toggle')}
      ${btn('unfold','layers','展开所有层级')}
    </div>
    <div class="tree-scopes" hidden>${scopes.map(([key,text])=>
      `<button data-scope="${key}" title="${key==='live'?'分区内与运行时生成的只读对象':text}">${text}</button>`).join('')}</div>
    <div class="treebody scroll" role="tree" aria-label="场景层级">
      <button class="root-node" data-action="root"></button><div class="tree-slice"></div></div>
    <div class="treefoot"></div>`;
    this.search=$('#find',root);
    this.list=$('.treebody',root);
    this.header=$('.root-node',root);
    this.slice=$('.tree-slice',root);
    bindParenting(this);
    this.search.oninput=()=>this.render(0);
    this.search.onkeydown=e=>this.key(e);
    for(const button of $$('[data-scope]',root))button.onclick=()=>{
      this.scope=button.dataset.scope;
      if(this.scope==='body3d'){
        const {mode,colliders}=this.app.state.view;
        if(!colliders||mode==='game')this.app.op('view',{colliders:true,mode:mode==='game'?'scene':mode});
      }
      this.render(0);
    };
    this.list.addEventListener('scroll',()=>this.paint(),{passive:true});
    this.resize=new ResizeObserver(()=>{
      this.layout();
      this.reveal(this.results?.[this.cursor]);
    });
    this.resize.observe(this.list);
    this.resize.observe(this.header);
  }
  focus(){
    this.app.docks.show('tree');
    this.search.focus();this.search.select();
  }
  asset(path){
    this.focus();this.scope='all';
    this.search.value=path;
    this.render(0);
    this.search.select();
  }
  toggle(id){
    if(!id)this.collapsed.clear();
    else if(this.collapsed.has(id))this.collapsed.delete(id);else this.collapsed.add(id);
    this.render();
  }
  refresh(prev,selected){
    const s=this.app.state,three=s.dimension==='3d',id=s.selection;
    const remote=s.scene!==s.editorScene;
    const all=remote?this.app.player.last?.entities||{}:s.document.values.entities;
    const room=!prev||prev.copy!==s.copy||prev.editorScene!==s.editorScene||prev.scene!==s.scene;
    let build=room||prev.resourceEpoch!==s.resourceEpoch;
    if(build){
      if(room||prev.dimension!==s.dimension){this.scope='all';this.search.value='';this.collapsed.clear();}
      this.slots=new Map(s.assets.filter(a=>a.materials?.length).map(a=>[a.path,a.materials.map(m=>m.name).join(' ')]));
      this.search.placeholder=three?'对象或模型 · Ctrl+F':'搜索对象';
      $('.tree-scopes',this.root).hidden=!three;
      $('[data-scope="live"]',this.root).hidden=remote;
      $('.lamp-toggle',this.root).hidden=!three;
      $('.body-toggle',this.root).hidden=!three;
      this.list.setAttribute('aria-multiselectable',String(three));
    }else if(prev.content!==s.content){
      const old=prev.document.values.entities,keys=Object.keys(all);
      build=!!this.search.value||keys.length!==Object.keys(old).length||
        keys.some(key=>!Object.hasOwn(old,key)||!!all[key].body3d!==!!old[key].body3d||
          all[key].parent!==old[key].parent||label(all[key])!==label(old[key]));
      if(build)for(const key of this.collapsed)if(!Object.hasOwn(all,key))this.collapsed.delete(key);
    }
    const lamp=$('.lamp-toggle',this.root);
    lamp.classList.toggle('on',s.view.lightIcons);
    lamp.setAttribute('aria-pressed',s.view.lightIcons);
    const body=$('.body-toggle',this.root);
    body.classList.toggle('on',s.view.colliders);
    body.setAttribute('aria-pressed',s.view.colliders);
    const reveal=selected||id&&prev?.document?.values.entities[id]?.parent!==all[id]?.parent;
    if(id&&reveal){
      for(let key=all[id]?.parent;key;key=all[key]?.parent){
        if(this.collapsed.delete(key))build=true;
      }
      if(three&&!this.indices.has(id)){
        const dynamic=!Object.hasOwn(all,id);
        if(dynamic||this.scope==='live'||this.scope!=='all'&&!all[id]?.[this.scope])
          this.scope=dynamic?'live':'all';
        if(this.search.value&&!this.matches(all[id]||this.app.player.last?.entities[id]))this.search.value='';
        build=true;
      }
    }
    if(build)this.render();
    else{
      // Do not reconstruct hundreds of SVGs on every pick or Shift-click.
      const touched=new Set([...prev.selectedIds,...s.selectedIds]);
      const changed=prev.content!==s.content||prev.dirty!==s.dirty;
      if(changed){
        this.changed=this.changedPaths(s);
        $('.root-node .changed-dot',this.list).hidden=!s.dirty;
        for(const key of this.rows.keys())touched.add(key);
      }
      if(prev.view.hidden!==s.view.hidden){
        for(const key of [...s.view.hidden,...prev.view.hidden])touched.add(key);
      }
      $('.root-node',this.list).classList.toggle('selected',!id);
      for(const key of touched){
        const item=this.rows.get(key);
        if(!item)continue;
        const on=s.selectedIds.includes(key),hidden=s.view.hidden.includes(key);
        item.classList.toggle('selected',on);
        item.classList.toggle('primary-node',key===id);
        item.setAttribute('aria-selected',String(on));
        if(changed)$('.changed-dot',item).hidden=!this.changed.has(source(key));
        if(item.classList.contains('dim')!==hidden){
          item.classList.toggle('dim',hidden);
          $('.eye',item).outerHTML=this.eye(key,hidden);
        }
      }
      this.footer();
    }
    if(reveal)this.reveal();
  }
  live(now){
    const s=this.app.state,remote=s.scene!==s.editorScene;
    if(s.scene!==this.app.player.last?.scene||!remote&&this.scope!=='live')return;
    const doc=remote?{}:s.document.values.entities;
    const keys=Object.keys(now).filter(id=>!Object.hasOwn(doc,id));
    if(!this.dynamic||keys.length!==this.dynamic.length||
        keys.some((id,i)=>id!==this.dynamic[i]||now[id].cell?.scene!==this.dynamicFiles[i]))this.render();
  }
  changedPaths(s){
    if(s.scene!==s.editorScene)return new Set();
    return new Set(s.changes.map(c=>c.path.split('/').slice(0,3).join('/')+'/'));
  }
  matches(e,terms=this.terms()){
    if(!e)return false;
    if(this.scope==='mesh'&&!e.mesh||this.scope==='light'&&!e.light&&!e.probe)return false;
    if(this.scope==='body3d'&&!e.body3d)return false;
    if(!terms.length)return true;
    const s=this.app.state,link=s.scene===s.editorScene&&s.document.instances?.[e.id];
    const name=[label(e),e.id,e.prefab,link?.name,link?.file,e.cell?.scene,e.cell?'分区':'',e.probe?'探针 probe':'',e.light?'灯光 light':'',...references(e),...Object.keys(e.mesh?.materials||{}),
      ...(e.body3d?[e.body3d.sensor?'触发区 sensor':'阻挡 solid',e.body3d.shape||'box',e.body3d.type||'static',
        e.body3d.model,e.body3d.shape==='mesh'?'静态网格':'']:[]),
      this.slots.get(e.mesh?.model),this.slots.get(e.mesh?.lodModel)].join(' ').toLowerCase();
    return terms.every(k=>name.includes(k));
  }
  terms(){
    return this.search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  }
  eye(id,hidden){
    return btn('eye:'+id,hidden?'invisible':'visible',hidden?'在场景中显示':'在场景中隐藏','','eye');
  }
  render(scroll=this.list.scrollTop){
    const s=this.app.state,doc=s.document,live=this.scope==='live',terms=this.terms();
    const scene=doc.files[s.editorScene],remote=s.scene!==s.editorScene;
    const all=remote||live?(this.app.player.last?.entities||{}):doc.values.entities;
    const entities=Object.values(all).filter(e=>!live||!Object.hasOwn(doc.values.entities,e.id));
    if(live||remote){
      this.dynamic=entities.map(e=>e.id);
      this.dynamicFiles=entities.map(e=>e.cell?.scene);
    }
    const filtering=live||terms.length||this.scope!=='all';
    const groups=new Map(),include=new Set(),matches=new Set();
    for(const e of entities){
      const parent=live?'':e.parent||'';
      if(!groups.has(parent))groups.set(parent,[]);
      groups.get(parent).push(e);
      if(!filtering||!this.matches(e,terms))continue;
      matches.add(e.id);
      for(let k=e.id;k&&!include.has(k);k=live?null:all[k]?.parent)include.add(k);
    }
    this.changed=this.changedPaths(s);
    // Keep search, ancestors and selection in scene order, independent of the
    // small window of rows currently represented by buttons and SVGs.
    this.indices=new Map();
    this.outline=[];
    this.filtering=filtering;
    this.results=[];this.cursor=-1;
    const stack=[{items:groups.get('')||[],next:0}];
    while(stack.length){
      const group=stack.at(-1),e=group.items[group.next++];
      if(!e){stack.pop();continue;}
      if(filtering&&!include.has(e.id))continue;
      const children=groups.get(e.id),open=filtering||!this.collapsed.has(e.id);
      const named=String(label(e))!==e.id&&(remote||!doc.instances?.[e.id]?.path);
      this.indices.set(e.id,this.outline.length);
      this.outline.push({key:e.id,indent:stack.length,named,fold:children?(open?'down':'right'):''});
      if(!filtering||matches.has(e.id))this.results.push(e.id);
      if(children&&open)stack.push({items:children,next:0});
    }
    const empty=!remote&&!filtering&&!entities.length&&s.dimension==='3d'?
      '<div class="empty">从资源面板拖入第一个对象<br>'+btn('catalog','plus','打开布景目录','选择资源','stage-link')+'</div>':
      '<div class="empty">没有匹配的对象</div>';
    this.header.classList.toggle('selected',!s.selection);
    this.header.innerHTML=`${icon(live?'console':'scene',16)}<strong class="clip">${remote?'现场 · 只读':live?(scene.partition?'分区与动态对象 · 只读':'动态对象 · 只读'):esc(scene.name)}</strong>
      <i class="changed-dot" ${s.dirty&&!remote?'':'hidden'}></i><span class="push counter">${entities.length}</span>`;
    this.offsets=null;
    if(this.outline.length)this.layout(scroll);
    else{
      this.rows.clear();
      this.slice.style.padding='0';
      this.slice.innerHTML=empty;
    }
    for(const button of $$('[data-scope]',this.root)){
      const on=button.dataset.scope===this.scope;
      button.classList.toggle('on',on);button.setAttribute('aria-pressed',on);
    }
    this.count=filtering?matches.size:entities.length;
    this.footer();
  }
  layout(scroll=this.list.scrollTop){
    if(!this.outline?.length)return;
    // The tree may live in another window. A narrow dock gives named rows a
    // second line, and large displays increase the height of ordinary rows.
    const style=this.list.ownerDocument.defaultView.getComputedStyle(this.list);
    const row=parseFloat(style.getPropertyValue('--tree-row')),named=parseFloat(style.getPropertyValue('--tree-named'));
    if(!this.offsets||this.rowHeight!==row||this.namedHeight!==named){
      this.rowHeight=row;this.namedHeight=named;
      this.top=row+parseFloat(style.paddingTop);
      this.offsets=new Uint32Array(this.outline.length+1);
      for(let i=0;i<this.outline.length;i++)
        this.offsets[i+1]=this.offsets[i]+(this.outline[i].named?named:row);
      this.first=this.end=0;
    }
    this.paint(scroll);
  }
  indexAt(y){
    let lo=0,hi=this.outline.length;
    while(lo<hi){
      const mid=(lo+hi)>>>1;
      if(this.offsets[mid+1]<=y)lo=mid+1;else hi=mid;
    }
    return lo;
  }
  paint(scroll=this.list.scrollTop){
    if(!this.offsets)return;
    const n=this.outline.length,total=this.offsets[n],height=this.list.clientHeight;
    const top=Math.max(0,Math.min(total-height,scroll-this.top));
    let first=0,end=n;
    if(n>256){
      const a=this.indexAt(top),b=Math.min(n,this.indexAt(top+height)+1);
      if((!this.first||a>=this.first+4)&&(this.end===n||b<=this.end-4))return;
      first=Math.max(0,a-16);end=Math.min(n,b+16);
    }else if(this.end===n)return;
    const s=this.app.state,live=this.scope==='live',remote=s.scene!==s.editorScene;
    const all=remote||live?(this.app.player.last?.entities||{}):s.document.values.entities;
    const hidden=new Set(s.view.hidden),selected=new Set(s.selectedIds),active=this.list.ownerDocument.activeElement;
    const focused=active?.closest('[data-node]')?.dataset.node;
    this.first=first;this.end=end;
    this.slice.style.padding=`${this.offsets[first]}px 0 ${total-this.offsets[end]}px`;
    this.slice.innerHTML=this.outline.slice(first,end).map(({key,indent,named,fold})=>{
      const e=all[key];
      if(!e)return '';
      const type=e.body3d&&!e.mesh?'collision':e.mesh&&live?'cube':e.probe?'probe':e.light?'sun':e.prefab?'prefab':e.mesh?'cube':e.sprite?'image':'axis';
      const link=!remote&&s.document.instances?.[key];
      const short=link?.path&&!e.properties?.name?key.split('/').at(-1):label(e);
      const id=esc(key),on=selected.has(key),dim=hidden.has(key),match=this.results[this.cursor]===key;
      const title=[short,short!==key?key:'',link?.name,link?.file,file(e),e.cell?'分区来源 · '+e.cell.scene:
        remote?s.scene+' · 现场只读':live?'动态对象 · 只读':''].filter(Boolean).join(' · ');
      return `<div role="treeitem" tabindex="0" aria-level="${indent}" aria-selected="${on}" data-node="${id}"
        class="node ${on?'selected':''} ${s.selection===key?'primary-node':''} ${dim?'dim':''} ${named?'named':''} ${match?'match':''}"
        style="--indent:${indent}" title="${esc(title)}">
        <button class="fold" data-action="fold:${id}" aria-label="展开或折叠" ${fold&&!this.filtering?'':'disabled'}>${fold?icon(fold,12):''}</button>
        <span class="node-icon ${type}">${icon(type,15)}</span>
        <span class="node-label clip"><span class="clip">${esc(short)}</span>${named?`<small class="clip">${id}</small>`:''}</span>
        <i class="changed-dot" ${this.changed.has(source(key))?'':'hidden'}></i>
        <span class="push"></span>${this.eye(key,dim)}</div>`;
    }).join('');
    this.rows=new Map($$('[data-node]',this.slice).map(item=>[item.dataset.node,item]));
    this.list.scrollTop=scroll;
    const item=this.rows.get(focused);
    if(item){
      const control=active.matches('.eye,.fold')?$(active.matches('.eye')?'.eye':'.fold',item):item;
      control.focus({preventScroll:true});
    }
  }
  footer(){
    const s=this.app.state,filter=this.search.value||this.scope!=='all';
    $('.treefoot',this.root).textContent=this.count+' 个对象'+(s.view.hidden.length?' · 隐藏 '+s.view.hidden.length:'')+
      (s.selectedIds.length>1?' · 已选 '+s.selectedIds.length:filter?' · ↑ ↓ 浏览，Enter 定位':
        s.scene!==s.editorScene?' · 现场只读':s.dimension==='3d'?' · Shift 加选 · 拖动挂接':'');
  }
  reveal(id=this.app.state?.selection){
    const index=this.indices.get(id),list=this.list;
    if(index===undefined||!list.clientHeight)return;
    const top=this.top+this.offsets[index],bottom=this.top+this.offsets[index+1];
    if(top<list.scrollTop)list.scrollTop=top;
    else if(bottom>list.scrollTop+list.clientHeight)list.scrollTop=bottom-list.clientHeight;
    this.paint();
  }
  async key(e){
    if(e.isComposing)return;
    if(e.key==='Escape'){this.search.value='';this.scope='all';this.render();this.search.blur();return;}
    if(!this.results.length)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();
      this.rows.get(this.results[this.cursor])?.classList.remove('match');
      const delta=e.key==='ArrowDown'?1:-1,n=this.results.length;
      this.cursor=this.cursor<0?(delta===1?0:n-1):(this.cursor+delta+n)%n;
      const key=this.results[this.cursor];
      this.rows.get(key)?.classList.add('match');
      this.reveal(key);
    }else if(e.key==='Enter'&&!e.repeat){
      e.preventDefault();
      if(e.ctrlKey&&!this.app.scenes.foreign&&this.app.state.dimension==='3d'&&this.scope!=='live'){
        if(this.results.length>64){this.app.toast('匹配超过 64 项。请缩小范围。',true);return;}
        await this.app.selectMany(this.results);
      }else await this.app.select(this.results[Math.max(this.cursor,0)],e.shiftKey);
      if(!e.shiftKey&&!this.app.review.active){
        await this.app.action('focus');
        $('#scene').focus({preventScroll:true});
      }
    }
  }
}
