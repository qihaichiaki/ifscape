// Explicit reads only. The sample and its final display color come from one
// held native draw, not from editor overlays or a subsequent simulation tick.
import {$,api,errorLabel,esc,icon,clamp} from './ui.js';
import {showMaterials} from './materials.js';
import {shadingNames} from './material-values.js';

const hex=v=>'#'+v.map(c=>Math.round(c).toString(16).padStart(2,'0')).join('');
const number=n=>Number.isFinite(n)?Number(n.toFixed(4)):'—';
const vector=v=>v?.map(number).join('   ')||'—';
const percent=v=>Number.isFinite(v)?number(v*100)+'%':'未查询';
const form=(label,value)=>`<div class="px-item"><span>${label}</span><code>${esc(String(value))}</code></div>`;
const line=(label,text)=>`<div class="px-file"><span>${label}</span><b class="clip" title="${esc(text)}">${esc(text)}</b></div>`;
const surface=sample=>sample.hit?sample.surface.material||'*':'';
const brightness=v=>Math.max(0,v[0]*.2126+v[1]*.7152+v[2]*.0722)||0;
const views={game:'游戏',scene:'场景'};
const pointer=`<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5">
  <path d="m11 5 4 4m-3-3 3-3a1.5 1.5 0 0 1 2 2l-3 3m-2-2-8 8-1 3 3-1 8-8M6 12h4"/></svg>`;

function light(sample){
  const groups=[['直接光',sample.direct],['间接光',sample.indirect],['自发光',sample.emission]];
  const sum=groups.reduce((v,[,value])=>v+brightness(value),0);
  return `<h3 title="色条宽度按线性亮度比例。无光照材质的底色计入自发光。">雾效前 · 线性 RGB</h3>
    <div class="px-meter">${groups.map(([,v])=>`<i style="width:${sum?brightness(v)*100/sum:0}%"></i>`).join('')}</div>
    <div class="px-light">${groups.map(([label,v])=>form(label,vector(v))).join('')}</div>${form('总计',vector(sample.beforeFog))}`;
}

function info(row,review){
  if(!row.hit)return '<p>该点没有不透明或镂空网格。成片颜色仍可能来自天空、水面、透明层、粒子或游戏界面。</p>';
  const a=row.surface,b=row.source,name=a.entity||'未关联实体';
  const origin=b.library||({slot:'场景覆盖',wildcard:'通配覆盖 *',model:'模型材质',runtime:'运行时',partition:b.cell?.scene,other_scene:b.scene})[b.origin];
  const source=b.editable||b.cell;
  const maps=Object.entries(a.maps||{}).map(([k,v])=>line(esc(k),String(v))).join('');
  const refractive=a.finish?.refraction>0;
  return `<h3>${refractive?'透射表面':'不透明层'} · ${a.cutoff>0?'镂空网格':a.terrain?'地形':'网格'}${a.unlit?' · 无光照':''}</h3>
    ${line('对象',name)}${line('材质槽',surface(row))}${line('模型',a.model)}${line('草稿来源',origin)}
    ${source?`<div class="px-actions">
      <button data-pixel-select>${b.cell?'查看分区':'选中对象'}</button>
      ${b.editable&&!review?'<button class="primary" data-pixel-material>试调材质</button>':''}</div>`:''}
    ${a.finish?.shading&&a.finish.shading!=='pbr'?form('光照模式',shadingNames[a.finish.shading])+
      form('明暗分界',number(a.finish.shadeThreshold))+form('描线宽度',number(a.finish.inkWidth)):''}
    ${refractive?form('材质透过率',percent(a.finish.refraction)):''}
    ${a.finish?.sheenColor?.some(x=>x>0)?form('绒色系数',vector(a.finish.sheenColor))+form('绒面粗糙系数',number(a.finish.sheenRoughness)):''}
    ${b.editable&&!review&&refractive?'<button data-pixel-sun>定位日光焦散</button>':''}
    ${form('粗糙度',number(row.roughness))}${form('金属度',number(row.metallic))}
    ${form('底色',vector(row.albedo))}${form('世界点',vector(row.position))}
    ${light(row)}
    <details><summary>几何与纹理</summary>
    ${line('节点',`#${a.nodeIndex}  ${a.node||''}`)}
    ${row.instance!=null?form('实例',row.instance):''}
    ${form('着色法线',vector(row.normal))}${form('UV',vector(row.uv))}
    ${form('日光可见',percent(row.sunVisibility))}${form('环境可见',percent(row.ambientVisibility))}
    ${form('云层透光',percent(row.cloudVisibility))}${maps}</details>
    <p>${refractive?'透射材质写入深度，当前命中的是玻璃表面。':'只采集不透明与镂空表面。'}透明混合层、水面、特效、界面和后期都可能改变成片颜色。</p>`;
}

export async function readPixel(app,args){
  const s=app.state,p=app.player,live=p.last;
  return api('ui',{v:1,op:'pixel',session:app.session,copy:s.copy,base:s.revision,
    args:{scene:live.scene,stamp:s.stamp,content:s.content,generation:live.generation,frame:live.frame,ticks:p.ticks,...args}});
}

export class PixelLens{
  constructor(app){this.app=app;}
  controls(){
    const s=this.app.state,bar=$('#viewbar'),anchor=$('.dim-label',bar);
    const available=s?.dimension==='3d'&&s.host?.features?.includes('pixel')&&anchor;
    if(!available){
      $('#pixelTool')?.remove();
      this.close();
      return;
    }
    if(!$('#pixelTool')){
      anchor.insertAdjacentHTML('beforebegin',`<button id="pixelTool" title="取样像素 · 查看成片颜色、材质和布光" aria-label="取样像素">
        ${pointer}<span>取样</span></button>`);
      $('#pixelTool').onclick=()=>this.toggle().catch(error=>{this.close();this.app.toast(errorLabel(error),true);});
    }
    this.guard();
    $('#pixelTool').setAttribute('aria-pressed',String(!!this.root));
  }
  identity(){
    const {state:s,player:p}=this.app;
    return JSON.stringify([s.copy,s.stamp,s.revision,s.content,s.view.mode,p.ticks,p.last?.generation,p.last?.frame,p.last?.scene]);
  }
  guard(){
    if(!this.root)return;
    const {player:p,review:r}=this.app;
    if(this.identity()!==this.baseline||p.playing||r.playing||r.marking||this.app.trial||p.observer.drag)this.close();
  }
  async toggle(){
    if(this.root)return this.close();
    const app=this.app,p=app.player,o=p.observer;
    if(!p.last||p.failure||o.drag||o.preview?.length||app.review.compare.active||$('#modal').open)return;
    if(app.review.active){app.review.pause();app.review.setTool('');}
    else if(p.playing||p.stopped)await p.operate('pause');
    o.cancelPlace();o.exitFlight();
    await o.finishView();
    await app.queue;
    await app.mounting;
    if(p.playing||!p.api||this.root||!$('#pixelTool'))return;
    this.baseline=this.identity();
    this.events=new AbortController();
    const signal=this.events.signal;
    const root=this.root=document.createElement('aside');
    root.id='pixelCard';
    root.setAttribute('aria-label','像素取样');
    root.innerHTML=`<header>${pointer}<strong>像素取样</strong><button id="pxCopy" disabled>复制 JSON</button>
      <button id="pxExit" title="退出取样 (Esc)" aria-label="退出取样">${icon('close',15)}</button></header>
      <section><div class="px-empty"><b>点选场景或游戏画面</b><p>查看该处的成片颜色、表面材质与光照。方向键可逐像素微调，Esc 退出。</p>
        <button id="pxCenter">取样画面中心</button></div></section>`;
    document.body.append(root);
    this.section=$('section',root);
    this.position();
    $('#pxExit').onclick=()=>this.close();
    $('#pxCenter').onclick=()=>this.sample(app.state.view.mode==='game'?'game':'scene',[p.canvas.width>>1,p.canvas.height>>1]);
    $('#pxCopy').onclick=async()=>{
      try{await navigator.clipboard.writeText(JSON.stringify(this.result,null,2));app.toast('已复制当前点的取样结果。');}
      catch{app.toast('无法访问剪贴板，请检查浏览器权限。',true);}
    };
    $('#views').classList.add('px-active');
    $('#pixelTool').setAttribute('aria-pressed','true');
    window.addEventListener('resize',()=>this.position(),{signal});
    document.addEventListener('pointerdown',e=>{
      if(root.contains(e.target)||e.target.closest('#pixelTool'))return;
      const side=e.target.closest('#game,#scene');
      if(!side){this.close();return;}
      e.preventDefault();e.stopImmediatePropagation();
      if(e.button!==0)return;
      const canvas=$('canvas.surface',side),b=canvas.getBoundingClientRect();
      const x=Math.floor((e.clientX-b.left)*canvas.width/b.width),y=Math.floor((e.clientY-b.top)*canvas.height/b.height);
      if(x>=0&&y>=0&&x<canvas.width&&y<canvas.height)this.sample(side.id,[x,y]);
    },{capture:true,signal});
    for(const type of ['dblclick','wheel','contextmenu']){
      $('#views').addEventListener(type,e=>{e.preventDefault();e.stopImmediatePropagation();},{capture:true,signal,passive:false});
    }
    window.addEventListener('keydown',e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();this.close();return;}
      const d={ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
      if(!d||!this.point){if(!['Tab','Shift','Control','Alt','Enter',' '].includes(e.key))this.close();return;}
      e.preventDefault();e.stopImmediatePropagation();
      const size=[p.canvas.width,p.canvas.height];
      this.sample(this.view,this.point.map((n,i)=>clamp(n+d[i]*(e.shiftKey?10:1),0,size[i]-1)));
    },{capture:true,signal});
  }
  position(){
    const r=$('#right').getBoundingClientRect(),v=$('#viewport').getBoundingClientRect(),fit=r.width>=270&&r.height>=300;
    const style=this.root.style;
    style.top=(fit?r.top:v.top+32)+'px';
    style.height=(fit?r.height:v.height-32)+'px';
    style.width=(fit?r.width:Math.min(308,v.width*.48))+'px';
    let left=fit?r.left:v.right-parseFloat(style.width);
    if(this.point){
      const b=$('#'+this.view+'Pixels').getBoundingClientRect(),canvas=this.app.player.canvas;
      const x=b.left+(this.point[0]+.5)*b.width/canvas.width,y=b.top+(this.point[1]+.5)*b.height/canvas.height;
      if(!this.mark){
        this.mark=document.createElement('div');
        this.mark.id='pxMark';
        document.body.append(this.mark);
      }
      this.mark.style.left=x+'px';this.mark.style.top=y+'px';
      if(!fit&&x>v.left+v.width/2)left=v.left;
    }
    style.left=left+'px';
  }
  sample(view,point){
    this.guard();
    if(!this.root)return;
    this.point=point;this.view=view;
    this.pending={point,view};
    this.position();
    this.root.setAttribute('aria-busy','true');
    $('#pxCopy').disabled=true;
    if(!this.reading)this.next();
  }
  async next(){
    const {point,view}=this.pending,root=this.root,app=this.app,o=app.player.observer;
    this.pending=null;
    this.reading=true;
    try{
      const args={view,point};
      if(view==='scene')args.camera3d=o.camera();
      const result=await readPixel(app,args);
      this.guard();
      if(this.root!==root||this.pending)return;
      const sample=result.samples[0];
      this.result=result;
      const code=hex(sample.finalRGB);
      this.section.innerHTML=`<div class="px-caption">${views[view]} · 第 ${result.frame} 帧 <span>${point.join(' , ')}</span></div>
        <div class="px-read"><div class="px-zoom"><canvas width="13" height="13"></canvas></div>
          <div><small>成片 RGB · 8 位</small><div><i style="background:${code}"></i><strong>${code}</strong></div>
            <code>${sample.finalRGB.join('  ')}</code></div></div>
        <small>方向键微调 · Shift 加速 · Esc 退出</small><p class="px-warn" hidden></p>
        ${info(sample,app.review.active)}`;
      this.section.scrollTop=0;
      const zoom=$('.px-zoom canvas',root).getContext('2d'),src=$('#'+view+'Pixels');
      zoom.drawImage(src,point[0]-6,point[1]-6,13,13,0,0,13,13);
      const color=zoom.getImageData(6,6,1,1).data;
      if(sample.finalRGB.some((v,i)=>v!==color[i])){
        const note=$('.px-warn',root);
        note.hidden=false;
        note.textContent='当前画布为 '+hex([...color].slice(0,3))+'。上方数值来自同一步的重新绘制。';
      }
      const select=$('[data-pixel-select]',root),edit=$('[data-pixel-material]',root);
      if(select)select.onclick=()=>this.visit(false);
      if(edit)edit.onclick=()=>this.visit(true);
      const sun=$('[data-pixel-sun]',root);
      if(sun)sun.onclick=()=>this.visit('caustics');
      $('#pxCopy').disabled=false;
    }catch(error){
      if(this.root===root&&!this.pending)this.section.innerHTML=`<p class="px-warn">${esc(errorLabel(error))}</p>`;
    }finally{
      this.reading=false;
      if(this.pending)this.next();
      else if(root===this.root)root.setAttribute('aria-busy','false');
    }
  }
  async visit(edit){
    this.guard();
    if(!this.root||this.reading||!this.result)return;
    const app=this.app,result=this.result,sample=result.samples[0],a=sample.surface;
    this.close();
    try{
      await app.select(a.entity);
      if(app.state.selection!==a.entity)return;
      if(sample.source.cell){await app.scenes.openCell();return;}
      app.player.observer.hit={id:a.entity,surface:{kind:'mesh',material:a.material,usedModel:a.model,node:a.node,
        nodeIndex:a.nodeIndex,world:sample.position,sample:sample.pixel.map(v=>v+.5)}};
      if(edit){
        if(app.state.content!==result.content||app.state.stamp!==result.stamp||app.player.ticks!==result.ticks)
          throw Error('场景或画面已改变，请重新取样。');
        if(edit==='caustics')await app.action('lighting:sun',{pin:result});
        else await showMaterials(app,a.finish?.shading&&a.finish.shading!=='pbr'?'illustration':
          a.finish?.refraction>0?'glass':'surface',result);
      }
    }catch(error){app.toast(errorLabel(error),true);}
  }
  close(){
    if(!this.root)return;
    this.events.abort();
    this.root.remove();this.root=null;
    this.mark?.remove();this.mark=null;
    this.pending=this.point=this.result=null;
    $('#views').classList.remove('px-active');
    $('#pixelTool')?.setAttribute('aria-pressed','false');
  }
}
