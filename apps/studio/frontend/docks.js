import {$,$$,btn,esc,icon,titles,clamp} from './ui.js';

const locations={left:'停靠在左侧',right:'停靠在右侧',bottom:'停靠在底部',floating:'拆到独立窗口',hidden:'隐藏面板'};
export class Docks {
  windows=new Map();
  panels=new Map();
  constructor(app) {
    this.app=app;
    for (const name of Object.keys(titles)){
      const panel=document.createElement('section');
      panel.className='panel';panel.id='panel-'+name;panel.dataset.panel=name;
      panel.setAttribute('aria-label',titles[name]);this.panels.set(name,panel);
    }
    for(const key of ['left','right','bottom']){
      const dock=$('#'+key);
      dock.innerHTML='<nav class="tabs" role="tablist"></nav><div class="content"></div>';
      const handle=$('#split-'+key);
      handle.addEventListener('pointerdown',e=>{
        e.preventDefault();handle.setPointerCapture(e.pointerId);
        const start=[e.clientX,e.clientY], size=key==='bottom'?dock.clientHeight:dock.clientWidth;
        document.body.classList.add('resizing');
        handle.onpointermove=e=>{
          const d=key==='bottom'?start[1]-e.clientY:key==='left'?e.clientX-start[0]:start[0]-e.clientX;
          this.layout[key]=Math.round(clamp(size+d,key==='bottom'?115:175,
            key==='bottom'?innerHeight*.6:innerWidth*.45));
          this.size();
        };
        handle.onlostpointercapture=()=>{
          handle.onpointermove=null;document.body.classList.remove('resizing');this.save();
        };
      });
      handle.addEventListener('dblclick',()=>{
        this.layout[key]={left:240,right:310,bottom:222}[key];this.size();this.save();
      });
      dock.addEventListener('dragover',e=>{
        if(e.dataTransfer.types.includes('application/ifscape-panel')){
          e.preventDefault();dock.classList.add('target');e.dataTransfer.dropEffect='move';
        }
      });
      dock.addEventListener('dragleave',e=>{if(!dock.contains(e.relatedTarget))dock.classList.remove('target');});
      dock.addEventListener('drop',e=>{
        e.preventDefault();dock.classList.remove('target');
        const id=e.dataTransfer.getData('application/ifscape-panel');
        if(titles[id])this.move(id,key,e.target.closest('[data-tab]')?.dataset.tab);
      });
      dock.addEventListener('dragstart',e=>{
        const id=e.target.closest('[data-tab]')?.dataset.tab;
        if(!id)return;
        e.dataTransfer.setData('application/ifscape-panel',id);
        e.dataTransfer.effectAllowed='move';
      });
    }
    addEventListener('resize',()=>this.size());
    addEventListener('pagehide',()=>{this.closing=true;for(const w of this.windows.values())w.close();});
  }
  group(name){
    return Object.keys(this.layout.docks).find(d=>this.layout.docks[d].includes(name));
  }
  apply(layout){
    // Earlier camera and layout replies still describe the old tabs. Detaching
    // a newly opened panel, even for one reply, drops its active text field.
    if(this.pending&&this.pending.copy===this.app.state.copy)return;
    if(this.layout && JSON.stringify(layout)===JSON.stringify(this.layout))return;
    this.layout=structuredClone(layout);
    // Restored browser sessions must never strand a panel on a removed monitor.
    for(const name of [...this.layout.floating])if(!this.windows.has(name))this.place(name,this.home(name));
    this.render();
  }
  home(name){return name==='tree'?'left':['inspector','feedback'].includes(name)?'right':'bottom';}
  size(){
    if(!this.layout)return;
    const w=$('#workspace');
    let l=this.layout;
    const active=key=>l.docks[key].length&&!w.classList.contains('maximized');
    const sideBudget=Math.max(0,innerWidth-Math.max(246,innerWidth*.32)-10);
    let left=active('left')?l.left:0,right=active('right')?l.right:0;
    const ratio=Math.min(1,sideBudget/Math.max(1,left+right));
    left=Math.round(left*ratio);right=Math.round(right*ratio);
    const bottom=active('bottom')?Math.min(l.bottom,Math.max(112,innerHeight*.41)):0;
    w.style.gridTemplateColumns=`${left}px ${left?4:0}px minmax(0,1fr) ${right?4:0}px ${right}px`;
    w.style.gridTemplateRows=`minmax(0,1fr) ${bottom?4:0}px ${bottom}px`;
    for(const key of ['left','right','bottom']){
      $('#'+key).hidden=$('#split-'+key).hidden=!active(key);
    }
  }
  render(){
    const l=this.layout;
    for(const [name,w] of this.windows){
      if(!l.floating.includes(name)){
        this.windows.delete(name);if(!w.closed)w.close();
      }
    }
    for(const [key,ids] of Object.entries(l.docks)){
      const dock=$('#'+key),active=l.tabs[key],bar=$('.tabs',dock);
      const tabs=ids.map(name=>`<button draggable="true" data-tab="${name}" class="tab ${name===active?'active':''}" role="tab" aria-selected="${name===active}" title="${titles[name]} · 拖动停靠，右键更多">${icon(name,15)}<span>${titles[name]}</span></button>`).join('');
      bar.innerHTML=`<div class="tab-list">${tabs}</div>${btn('panelMenu:'+active,'more','面板菜单','','quiet')}`;
      const content=$('.content',dock);
      const panel=active&&ids.includes(active)?this.panels.get(active):null;
      // Detaching an unchanged panel drops the focused field and can
      // discard a partially typed value before its change event.
      if(panel){
        if(content.firstElementChild!==panel)content.replaceChildren(panel);
      }else if(content.childNodes.length)content.replaceChildren();
      const selected=$('.active',bar);
      if(selected)selected.scrollIntoView({block:'nearest',inline:'nearest'});
    }
    this.size();
    this.app.panels?.tree.reveal();
  }
  async save(){
    const write={copy:this.app.state.copy};
    this.pending=write;
    try{
      return await this.app.op('layout',structuredClone(this.layout));
    }finally{
      if(this.pending===write){
        this.pending=null;
        this.apply(this.app.state.layout);
      }
    }
  }
  show(...names){
    // Commit one layout for the entire action. An intermediate layout
    // arriving from the server must not hide a panel just opened by F8.
    let changed=false,docked=false;
    for(const name of names){
      if(!titles[name])continue;
      const key=this.group(name);
      if(!key){
        const win=this.windows.get(name);
        if(win&&!win.closed){win.focus();continue;}
        this.place(name,this.home(name));changed=true;
      }else if(this.layout.tabs[key]!==name){
        this.layout.tabs[key]=name;changed=true;
      }
      docked=true;
    }
    if(changed){this.render();this.save();}
    if(docked&&$('#workspace').classList.contains('maximized'))this.maximize();
  }
  place(name,target,before){
    const l=this.layout;
    for(const [key,items] of Object.entries(l.docks)){
      if(!items.includes(name))continue;
      const i=items.indexOf(name);items.splice(i,1);
      if(l.tabs[key]===name)l.tabs[key]=items[Math.min(i,items.length-1)]||'';
    }
    for(const group of ['hidden','floating'])l[group]=l[group].filter(i=>i!==name);
    if(l.docks[target]){
      const group=l.docks[target],i=group.indexOf(before);
      group.splice(i<0?group.length:i,0,name);l.tabs[target]=name;
    }else l[target].push(name);
  }
  move(name,target,before){
    if(!titles[name]||!locations[target])return;
    if(target==='floating'&&!this.detach(name))return;
    this.place(name,target,before);this.render();this.save();
  }
  detach(name){
    // Multi-display desktops can extend left or above the primary screen.
    // Keep the first popup near its parent in the browser's CSS coordinates.
    const {availLeft,availTop,availWidth,availHeight}=window.screen;
    const position=(preferred,edge,limit,space)=>Number.isFinite(edge)
      ?Math.round(clamp(preferred,edge+8,edge+limit-space)):Math.round(preferred);
    const left=position(window.screenX+110,availLeft,availWidth,500);
    const top=position(window.screenY+85,availTop,availHeight,740);
    const win=window.open('', 'panel-'+this.app.state.session+'-'+name,
      `popup,width=470,height=640,left=${left},top=${top}`);
    if(!win){this.app.toast('浏览器未允许独立窗口，面板仍停靠在工作台。',true);return false;}
    this.windows.set(name,win);
    const doc=win.document;
    doc.documentElement.lang=document.documentElement.lang;
    doc.title=titles[name]+' · '+this.app.state.title;
    for(const file of ['app.css','stage.css','catalog.css','scenes.css']){
      const style=doc.createElement('link');style.rel='stylesheet';style.href=new URL(file,location.href).href;
      doc.head.appendChild(style);
    }
    doc.body.className='detached';
    doc.body.innerHTML=`<nav class="tabs">${icon(name)} ${titles[name]}<button class="push" id="dockAgain">${icon('split')} 返回工作台</button></nav><div class="content"></div>`;
    const menu=$('#popup').cloneNode(false);
    menu.hidden=true;doc.body.append(menu);
    $('.content',doc).appendChild(this.panels.get(name));
    $('#dockAgain',doc).onclick=()=>this.move(name,this.home(name));
    this.app.wire(doc);
    win.onpagehide=()=>{
      if(!this.closing&&this.windows.get(name)===win){
        this.windows.delete(name);this.move(name,this.home(name));
      }
    };
    return true;
  }
  maximize(){
    $('#workspace').classList.toggle('maximized');this.size();
  }
  menu(name){
    return Object.entries(locations).map(([key,label])=>[label,()=>this.move(name,key),key===this.group(name)?'check':key==='floating'?'float':'']);
  }
}
