// Use the mounted renderer and mounted media. The observer draws into
// the private engine canvas, never into either of the two visible views.
import {$,$$,btn,esc,icon,clamp,num,errorLabel} from './ui.js';
import {add,sub,mul,dot,unit,boxCorners,cameraBasis,rad,deg} from './geometry.js';
import {visual,visualGroup,groupBounds,liftOf} from './placement.js';
import {showLighting} from './lighting.js';
import {showMotion} from './motion.js';
import {sample as sampleMotion} from './motion-data.js';
import {OpeningMotion,openingControls} from './opening-motion.js';
import {AssetGrid,batch,paintSheet,details,terms} from './thumbnails.js';
import {showModelSwap} from './model-swap.js';

const labels={shape:'基本体',light:'灯光',prefab:'预制体',model:'模型',probe:'光照图',collider:'独立碰撞体'};
const studioLight={
  sky:'#3f536a',horizon:'#5b6c80',ground:'#233146',sun:'#fff4df',ambient:'#bdd4f7',
  direction:[.64,.9,.58],intensity:2.4,bloom:.08,vignette:.08,shadows:false,ambientOcclusion:.25
};
function sample(entry,scene){
  const item=visual(entry),obj={id:'subject',...item};
  if(entry.members?.length){
    const additions=visualGroup(entry,obj),info=groupBounds(scene,additions);
    if(additions.some(row=>row.mesh))return {additions,box:info,environment:studioLight};
    // No model to frame. Use the first light or probe on the same
    // reference objects as single-source previews.
    const source=additions.find(row=>row.light||row.probe);
    if(source&&source!==obj)return sample({visual:{light:source.light,probe:source.probe,rotation:source.rotation}},scene);
  }
  if(item.probe&&!item.mesh){
    // White diffuse and chrome, with no direct light or local capture.
    const ball=(id,x,metallic,roughness)=>({id,position:[x,0,0],scale:[1.7,1.7,1.7],
      mesh:{model:'@sphere',metallic,roughness}});
    const base={id:'plinth',position:[0,-.944,0],scale:[4.5,.21,2.45],
      mesh:{model:'@sphere',color:'#444f61',roughness:.65}};
    return {additions:[ball('mirror',-.95,1,.03),ball('diffuse',.95,0,.72),base],
      environment:{...studioLight,ibl:item.probe.map,iblBackground:.36,intensity:0,bloom:0,vignette:0},
      box:{center:[0,-.08,0],lo:[-1.9,-1,-.95],hi:[1.9,.85,.95]}};
  }
  if(!item.mesh){
    // A pair of matte objects makes a point or spot light readable in isolation.
    const prop=(id,position,scale,model)=>({id,position,scale,mesh:{model,roughness:.66}});
    return {additions:[{...obj,position:[0,2,1.1]},
      prop('base',[0,-.05,0],[6,.1,5],'@cube'),prop('sphere',[.63,.68,0],[1.36,1.36,1.36],'@sphere'),
      prop('cube',[-.81,.45,-.2],[.9,.9,.9],'@cube')],
      environment:{...studioLight,ambient:'#343f58',intensity:.06},
      box:{center:[0,.65,0],lo:[-1.65,0,-1.4],hi:[1.65,1.45,1.4]}};
  }
  const info=groupBounds(scene,[obj]);
  const box=info.approximate?{center:[0,0,0],lo:[-1,-1,-1],hi:[1,1,1]}:info;
  return {additions:[obj],box,environment:studioLight};
}

const heading=entry=>entry.visual.probe?0:entry.visual.mesh&&!entry.visual.mesh.model.startsWith('@')?150:28;
async function render(player,canvas,entry,yaw=heading(entry),rise=15,zoom=1,panorama=false,opening){
  const {box,additions,environment}=sample(entry,player.observer),target=box.center;
  for(const row of additions)delete row.parentNodeFrame;
  const y=rad(yaw),r=rad(rise),back=unit([Math.sin(y)*Math.cos(r),Math.sin(r),Math.cos(y)*Math.cos(r)]);
  const camera={eye:add(target,back),target,up:[0,1,0]};
  const {right,up,front}=cameraBasis(camera);
  const src=player.canvas,{width:w,height:h}=canvas;
  const ratio=Math.min(src.width/w,src.height/h),dw=w*ratio,dh=h*ratio;
  const slope=panorama?Math.tan(rad(39))/zoom:Math.tan(rad(18));
  let fit=.01;
  for(const p of boxCorners([box.lo,box.hi])){
    const v=sub(p,target),side=Math.max(Math.abs(dot(v,right))*h/w,Math.abs(dot(v,up)));
    fit=Math.max(fit,side*1.05/slope-dot(v,front));
  }
  const distance=fit/zoom;
  const camera3d={...camera,eye:add(target,mul(back,distance)),fov:Math.min(165,deg(Math.atan(slope*src.height/dh))*2),
    near:distance*.001,far:distance+fit*6};
  const direction=add([0,.95,0],add(mul(back,.66),mul(right,-.52)));
  const request={op:'observe',isolated:true,camera3d,
    environment:{...environment,direction,fogStart:distance+fit*2,fogEnd:distance+fit*5}};
  if(panorama)request.environment.iblBackground=1;
  else request.additions=additions;
  const motion=opening?.query();
  const result=await player.draw(motion?{...request,motion}:request,canvas,
    [(src.width-dw)*.5,(src.height-dh)*.5,dw,dh,0,0,w,h],{preview:true});
  opening?.drawn(motion,result.motion);
  return request;
}

export class Catalog{
  constructor(app,root){
    this.app=app;
    this.root=root;
    this.grid=$('.assetgrid',root);
    this.search=$('#assetSearch',root);
    this.cards=new Map();
    this.cache=new Map();
    this.visible=new Set();
    this.rows=new AssetGrid(this);
    this.meta=document.createElement('span');
    this.meta.className='asset-meta clip';
    $('.crumb',root).after(this.meta);
    const describe=e=>{
      const key=e.target.closest('[data-source]')?.dataset.source;
      this.meta.textContent=key&&this.media?this.cache.get(key)?.dataset.info||details(this.media.get(key)):'';
    };
    this.grid.addEventListener('pointerover',describe);
    this.grid.addEventListener('focusin',describe);
    for(const type of ['pointerleave','focusout'])this.grid.addEventListener(type,()=>this.meta.textContent='');
    this.watch=new IntersectionObserver(entries=>{
      for(const e of entries){
        if(e.isIntersecting&&e.target.isConnected)this.visible.add(e.target);else this.visible.delete(e.target);
      }
      this.kick();
    });
    this.dragEvents();
  }
  load(state){
    this.cards=new Map(state.catalog.map(item=>[item.source,item]));
    this.files=new Map(state.assets.map(item=>[item.path,item]));
    this.sheets=state.host?.features?.includes('catalog.thumbnails');
    this.media=new Map(state.catalog.map(item=>[item.source,this.files.get(item.visual?.mesh?.model)]));
    this.terms=new Map([...state.assets,...state.catalog].map(item=>[item.source||item.path,terms(item,this.media.get(item.source))]));
    this.prefabFiles=new Set(state.catalog.map(item=>item.file).filter(Boolean));
    this.loading=new Map();
    this.cache.clear();
    this.autoCount=0;
    this.bytes=0;
    this.search.value='';
    this.search.placeholder=this.cards.size?'名称、材质或动作':'筛选资源';
    $('#paletteLink',this.root).hidden=!this.cards.size;
  }
  async prepare(item){
    if(!item.pending&&!item.members?.some(row=>row.parentNode&&!row.parentNodeFrame))return item;
    const pending=this.loading,key=item.source;
    if(!pending.has(key))pending.set(key,(async()=>{
      let problem;
      const result=await this.app.op('catalog.preview',{source:key,scene:this.app.state.editorScene},undefined,e=>{problem=e;});
      if(!result)throw problem||Error('无法读取预制件。');
      if(this.cards.get(key)!==item||result.item.file!==item.file)throw Error('布景目录已变化，请重新选择。');
      Object.assign(item,result.item,{pending:false});
      return item;
    })().finally(()=>pending.delete(key)));
    return pending.get(key);
  }
  async extract(){
    const {app}=this,s=app.state,id=s.selection;
    if(app.review.active||app.scenes.foreign||s.selectedIds.length!==1){
      app.toast('请先结束回看，在编辑场景选择一个对象或实例根。');return;
    }
    if(app.player.playing)await app.player.operate('pause');
    const plan=await app.op('prefab.extract',{id,scene:s.editorScene});
    if(!plan||plan.content!==app.state.content)return;
    const renamed=Object.entries(plan.renamed);
    app.modal('导出新预制件',`<p><strong>${esc(id)}</strong> · ${plan.nodes} 个节点</p>
      <p class="hint">取当前草稿的有效属性和子层级，保留模型引用。只新建文件，场景与现有资源保持原样。</p>
      <label>工程内的新路径<input class="mono" id="prefabFile" style="width:100%" value="${esc(plan.file)}" spellcheck="false" autocomplete="off"></label>
      <p><label><input id="keepPrefabPose" type="checkbox"> 保留根对象的局部位置和旋转</label></p>
      ${renamed.length?`<details><summary>${renamed.length} 个子节点使用层级 ID，脚本引用需另行核对</summary><pre>${esc(renamed.slice(0,32).map(([a,b])=>a+' → '+b).join('\n'))}</pre></details>`:''}
      <div id="prefabError" class="error" role="alert"></div>`,
      btn('dismiss','','取消','取消')+'<button type="button" class="primary" id="exportPrefab">新建文件</button>');
    const input=$('#prefabFile'),error=$('#prefabError'),confirm=$('#exportPrefab');
    input.oninput=()=>{error.textContent='';};
    input.focus();input.setSelectionRange(input.value.lastIndexOf('/')+1,input.value.length-'.prefab.json'.length);
    confirm.onclick=async()=>{
      const file=input.value.trim(),keepPlacement=$('#keepPrefabPose').checked;
      confirm.disabled=true;
      const result=await app.op('prefab.export',{id,file,keepPlacement,scene:plan.scene,stamp:plan.stamp,content:plan.content},
        plan.revision,e=>{error.textContent=errorLabel(e);});
      if(!result){confirm.disabled=false;return;}
      if(confirm.isConnected)$('#modal').close();
      app.log('已新建预制件 · '+file);
      const {target}=result.exported;
      if(!target){app.toast('已新建 '+file+'。工程还有其他变更，请检查资源更新。');return;}
      app.busy('正在载入新预制件…');
      try{
        const updated=await app.op('resources.reload',{target,replay:true},result.revision,
          e=>app.toast('已新建 '+file+'，请检查资源更新。'+errorLabel(e),true));
        if(updated){
          this.open();
          this.search.value=file;this.search.dispatchEvent(new Event('input'));
          app.toast('已新建 '+file+'，可从布景目录拖入场景。');
        }
      }finally{app.busy();}
    };
  }
  open(){
    this.app.docks.show('assets');
    const panels=this.app.panels;
    this.search.value=panels.assetFilter='';
    panels.assetType='catalog';
    panels.assets();
    this.grid.scrollTop=0;
    this.search.focus();
  }
  card(item){
    const {source,label,kind}=item,ic=kind==='light'?'sun':kind==='probe'?'probe':kind==='prefab'?'prefab':'cube';
    const path=esc(source),tip=kind==='model'||kind==='probe'?source:labels[kind]+' · '+(item.file||label);
    const file=this.media.get(source),info=details(file,kind==='model');
    return `<button class="asset placeable" data-source="${path}" data-action="asset:${path}"
      title="${esc(tip)}${info?' · '+esc(info):''} · 拖到场景放置，单击查看">
      <span class="thumb ${kind}">${icon(ic,28)}</span>
      ${kind==='prefab'||kind==='probe'?'<i class="badge">'+icon(kind,12)+'</i>':''}
      ${file?.clips?.length?'<i class="motion-badge">'+icon('timeline',12)+file.clips.length+'</i>':''}
      <span class="clip">${esc(label)}</span></button>`;
  }
  show(items,render){
    this.meta.textContent='';
    this.rows.show(items,render);
  }
  mount(){
    this.watch.disconnect();
    this.visible.clear();
    for(const button of $$('[data-source]',this.grid)){
      const key=button.dataset.source;
      if(this.cache.has(key))this.use(button,key);
      else this.watch.observe(button);
    }
  }
  remember(key,canvas){
    this.cache.set(key,canvas);
    while(this.cache.size>128)this.cache.delete(this.cache.keys().next().value);
  }
  use(button,key){
    const image=this.cache.get(key);
    if(image&&button.isConnected){
      this.cache.delete(key);this.cache.set(key,image);
      $('.thumb',button).replaceChildren(image);
      if(image.dataset.info)button.title+=' · '+image.dataset.info;
      if(image.dataset.detail!==undefined)button.title+=' · '+image.title;
    }
    this.watch.unobserve(button);this.visible.delete(button);
  }
  kick(){
    if(this.pending||this.painting||!this.visible.size||this.app.closed)return;
    this.pending=requestAnimationFrame(async()=>{
      this.pending=null;
      const {app}=this,{player}=app,scene=player.observer;
      if(!this.visible.size||app.closed)return;
      if(this.sheets&&player.api&&player.last&&!player.playing&&!document.hidden&&!app.review.active&&
         !scene.drag&&!scene.flying&&!scene.placing&&!scene.placement.active&&!this.drag){
        const buttons=batch(this);
        if(buttons.length){
          this.painting=true;
          try{await paintSheet(this,buttons);}
          finally{this.painting=false;this.kick();}
          return;
        }
        if(!this.visible.size)return;
      }
      if(!player.api||!player.last||player.playing||player.stopped||document.hidden||scene.drag||scene.flying||scene.placing||
         scene.placement.active||app.review.active||this.drag||$('#modal').open){
        this.pending=setTimeout(()=>{this.pending=null;this.kick();},300);
        return;
      }
      const button=this.visible.values().next().value;
      const key=button.dataset.source,item=this.cards.get(key);
      if(item?.pending&&this.autoCount<80&&this.files.get(item.file)?.bytes<=4*1024**2){
        this.painting=true;
        try{await this.prepare(item);}
        catch(error){if(this.cards.get(key)===item){this.remember(key,null);button.title+=' · '+errorLabel(error);}}
        finally{this.painting=false;}
        if(this.cards.get(key)!==item||!button.isConnected){this.kick();return;}
      }
      const paths=new Set(item?[item.visual,...(item.members||[])].map(v=>v.mesh?.model||v.probe?.map):[]);
      const bytes=[...paths].reduce((sum,name)=>sum+(this.files.get(name)?.bytes||0),0);
      // Avoid opening an unbounded model library in the game's media cache.
      // Large entries remain available by explicit click.
      if(item&&!item.pending&&!this.cache.has(key)&&this.autoCount<80&&bytes<=4*1024**2&&this.bytes+bytes<=32*1024**2){
        const canvas=document.createElement('canvas');
        canvas.width=192;canvas.height=122;
        this.bytes+=bytes;
        this.autoCount++;
        this.painting=true;
        try{
          await render(player,canvas,item);
          if(this.cards.get(key)===item)this.remember(key,canvas);
        }catch(error){if(this.cards.get(key)===item){this.remember(key,null);button.title+=' · '+errorLabel(error);}}
        finally{this.painting=false;}
      }
      this.use(button,key);
      this.kick();
    });
  }
  dragEvents(){
    const root=this.grid,placement=this.app.player.observer.placement;
    // A committed revision can reach the hierarchy before the player has
    // finished mounting it. A new gesture supersedes any deferred drop.
    const cancel=()=>{this.waiting=null;};
    document.addEventListener('pointerdown',cancel,true);
    document.addEventListener('keydown',e=>{if(e.key==='Escape')cancel();},true);
    root.addEventListener('pointerdown',e=>{
      const button=e.target.closest('[data-source]');
      if(!button||!e.isPrimary||e.button!==0||button.ownerDocument!==document)return;
      const entry=this.cards.get(button.dataset.source);
      if(!entry)return;
      this.drag={button,entry,pointer:e.pointerId,x:e.clientX,y:e.clientY,revision:this.app.state.revision};
      button.setPointerCapture(e.pointerId);
    });
    root.addEventListener('pointermove',e=>{
      const d=this.drag;
      if(!d||d.pointer!==e.pointerId)return;
      if(!d.moved&&Math.hypot(e.clientX-d.x,e.clientY-d.y)>5){
        d.moved=true;
        const updating=this.app.state.content!==this.app.player.content;
        if(d.entry.pending||updating){
          d.updating=updating;
          this.waiting=d;
          d.ready=Promise.all([this.prepare(d.entry),this.app.mounting]).then(async()=>{
            if(this.waiting!==d)return;
            this.waiting=null;
            if(d.cancelled||d.revision!==this.app.state.revision||this.cards.get(d.entry.source)!==d.entry||
               placement.active||$('#modal').open)return;
            if(d.release){
              // The creator released over an older image. Require an
              // explicit confirmation on the freshly sampled surface.
              const drop=placement.captureDrop(d.release);
              if(drop)await placement.pin(d.entry,drop);
              return;
            }
            if(!placement.begin(d.entry,{},true))return;
            if(this.drag===d)placement.hover(d.latest);
            return true;
          }).catch(error=>this.app.error(error)).finally(()=>{if(this.waiting===d)cancel();});
        }else if(!placement.begin(d.entry,{},true))return;
        d.button.classList.add('dragging');
      }
      d.latest=e;
      if(d.moved&&placement.active)placement.hover(e);
    });
    const finish=async e=>{
      const d=this.drag;
      if(!d||e.pointerId!==d.pointer)return;
      this.drag=null;
      d.button.classList.remove('dragging');
      if(!d.moved)return;
      this.suppress=d.button;
      setTimeout(()=>{this.suppress=null;});
      d.cancelled=e.type!=='pointerup';
      if(d.updating&&this.waiting===d&&!d.cancelled)d.release=e;
      if(d.ready&&!await d.ready)return;
      if(!placement.active)return;
      if(e.type==='pointerup')placement.click(e);else placement.stop();
    };
    for(const type of ['pointerup','pointercancel','lostpointercapture'])root.addEventListener(type,finish);
    root.addEventListener('click',e=>{
      if(this.suppress&&this.suppress===e.target.closest('[data-source]')){e.preventDefault();e.stopPropagation();}
    },true);
  }
  async fromDrop(source,drop){
    const {app}=this,entry=this.cards.get(source),scene=app.player.observer;
    if(!entry||app.state.copy!==drop.copy||app.state.editorScene!==drop.scene||app.player.playing){
      app.toast('工程现场已变化。请从资源栏选择导入的模型。');return;
    }
    if(this.files.get(source)?.clips?.length)return this.preview(entry,'',{drop});
    await this.prepare(entry);
    if(this.cards.get(source)===entry&&!$('#modal').open)await scene.placement.pin(entry,drop);
  }
  async preview(entry,extra,restore={}){
    const {app}=this,{player,state:s}=app,scene=player.observer;
    if(!player.api||!player.last)return;
    if(app.review.active){
      app.modal(entry.label,'<p class="hint">结束回看后可预览和放置。</p>'+extra);return;
    }
    scene.cancelPlace();scene.exitFlight();
    try{await this.prepare(entry);}catch(error){app.error(error);return;}
    try{if(!player.native||player.playing||player.stopped)await player.operate('pause');}
    catch(error){app.error(error);return;}
    const kind=labels[entry.kind],file=this.files.get(entry.source);
    const probe=file?.probe;
    let clips=[];
    if(entry.kind==='model'&&file?.clips?.length){
      try{clips=(await sampleMotion(player.api,{model:entry.source},{info:true})).motion.clips;}
      catch(e){app.toast(errorLabel(e),true);}
      if(app.closed||$('#modal').open||app.state.copy!==s.copy||app.state.stamp!==s.stamp)return;
    }
    const animated=clips.length>0;
    const size=probe?`${probe.size}² · ${probe.levels} 级 · 镜面与漫反射`:entry.box||entry.visual.probe||entry.members?
      groupBounds(scene,visualGroup(entry,{id:'item',...visual(entry)})).size.map(num).join(' × ')+' m':'按原点放置';
    const identity=file?entry.source+' · '+(file.bytes/1024).toFixed(1)+' KB':entry.file||entry.source;
    const parts=entry.memberCount?` · 含 ${entry.memberCount} 个子节点${entry.memberCount>=64?'，预览只显示前 64 个节点':''}`:'';
    const register=entry.kind==='prefab'&&!Object.hasOwn(s.document.files[s.editorScene].prefabs||{},entry.label);
    const swap=(entry.kind==='model'||['@cube','@sphere'].includes(entry.source))&&s.selectedIds.length&&
      s.selectedIds.every(id=>s.document.values.entities[id]?.mesh);
    const fields=[['placeYaw','转向 °',0,15],['placeSize','大小 ×',1,.1],['placeLift','抬高',liftOf(entry),.25]];
    app.modal(kind+' · '+entry.label,`<div class="catalog-shot"><div class="catalog-stage"><canvas id="modelView" width="960" height="530" aria-label="旋转查看资源"></canvas>
      <small>拖动环绕 · 滚轮推拉 · 双击复位</small>
      ${probe?'<button id="panorama" aria-pressed="false">全景</button>':
        entry.visual.mesh||entry.members?'<button id="opposite" title="从另一侧查看，保持摆放朝向">看另一侧</button>':''}</div>
      ${animated?openingControls(clips):''}</div>
      <div class="catalog-info"><code>${esc(identity)}</code><small>${esc(size)}</small></div>
      ${file?.geometry?'<p class="hint">'+esc(details(file,false))+'</p>':''}
      <div class="catalog-params"><label>对象 ID<input id="placeName" placeholder="自动分配" maxlength="128" autocomplete="off"></label>
      ${fields.map(([id,label,value,step])=>`<label>${label}<input type="number" id="${id}" value="${value}" step="${step}"></label>`).join('')}</div>
      <p class="hint">${restore.drop?'可先选开局动作，再到原落点确认位置。':'点击场景放置，Shift 单击可连续布景。'}${probe?'新建 8 × 4 × 8 米局部探针，采集点在中心。':
        entry.kind==='collider'?'半透明盒仅供定位。游戏中不可见，放置后可在检查器调整碰撞。':
        entry.kind==='prefab'?(register?'放置时登记为 '+esc(entry.label)+'，可一并撤销':'保留预制件引用')+parts+'。':''}</p>
      <div id="placeError" class="error"></div>${extra}`,
      (probe?btn('useEnvironment','sun','在镜头与光照中试用这张光照图','用作环境'):'')+
      (entry.kind==='model'?btn('assetMotion','timeline','在独立灯光中查看此模型动作','动作与挂点'):'')+
      (swap?btn('modelSwap','cube','对比替换选中对象的模型，保留 ID','试换选中'):'')+
      btn('atOrigin','axis','将底面中心放在世界原点，保留抬高','放在原点')+
      btn('placeModel','plus','用场景视口定位',restore.drop?'预览原落点':probe?'放置探针':'放置到场景','primary'));
    const canvas=$('#modelView'),error=$('#placeError'),apply=$('#modal [data-action="placeModel"]'),
      origin=$('#modal [data-action="atOrigin"]');
    const use=$('#modal [data-action="useEnvironment"]');
    const swapButton=$('#modal [data-action="modelSwap"]');
    const openTrial=launch=>{
      // A dialog's close event is queued. Let it arrive before opening
      // another desk in that element, or it may tear down the new preview.
      const dialog=$('#modal');
      dialog.addEventListener('close',launch,{once:true});
      dialog.close();
    };
    if(use)use.onclick=()=>{
      if(app.state.copy!==s.copy||app.state.content!==s.content){error.textContent='工程内容已变动，请重新打开资源。';return;}
      openTrial(()=>showLighting(app,{tab:'ibl',map:entry.source}));
    };
    if(swapButton)swapButton.onclick=()=>{
      if(app.state.copy!==s.copy||app.state.content!==s.content||app.state.stamp!==s.stamp||
        JSON.stringify(app.state.selectedIds)!==JSON.stringify(s.selectedIds)){
        error.textContent='资源或选择已变化，请重新打开。';return;
      }
      openTrial(()=>showModelSwap(app,entry.source));
    };
    const defaultYaw=animated?-30:heading(entry),defaultRise=animated?7:15;
    let {yaw=defaultYaw,rise=defaultRise,zoom=1}=restore;
    for(const [id,value] of restore.inputs||[])$('#'+id).value=value;
    const current=()=>app.state.copy===s.copy&&app.state.content===s.content&&app.state.stamp===s.stamp&&
      app.state.editorScene===s.editorScene;
    let panorama=false,request,opening;
    const inspect=$('#modal [data-action="assetMotion"]');
    if(inspect)inspect.onclick=()=>{
      if(!request||!current()){error.textContent='资源已变动，请重新打开。';return;}
      opening?.stop();
      const inputs=['placeName',...fields.map(([key])=>key)].map(key=>[key,$('#'+key).value]);
      const returnMotion=animated?settings=>{
        if(!current()){app.toast('资源已变动，请重新打开。',true);return;}
        this.preview(entry,extra,{inputs,yaw,rise,zoom,settings,drop:restore.drop});
      }:null;
      openTrial(()=>showMotion(app,{model:entry.source,request,returnMotion,opening:opening?.settings}));
    };
    let painting=false,changed=false,failed=false;
    const paint=async()=>{
      changed=true;
      if(painting)return;
      painting=true;
      canvas.setAttribute('aria-busy','true');
      if(inspect&&!request)inspect.disabled=true;
      try{
        while(changed&&canvas.isConnected&&$('#modal').open){
          changed=false;
          request=await render(player,canvas,entry,yaw,rise,zoom,panorama,opening);
          if(inspect)inspect.disabled=false;
          if(failed){
            failed=false;
            error.textContent='';apply.disabled=origin.disabled=false;
            if(use)use.disabled=false;
          }
        }
      }catch(e){failed=true;opening?.stop();error.textContent=errorLabel(e);apply.disabled=origin.disabled=true;if(use)use.disabled=true;}
      finally{painting=false;canvas.setAttribute('aria-busy','false');}
    };
    if(animated)opening=new OpeningMotion(clips,restore.settings,paint);
    const reset=()=>{yaw=defaultYaw;rise=panorama?0:defaultRise;zoom=1;paint();};
    if(probe)$('#panorama').onclick=e=>{
      panorama=!panorama;
      e.currentTarget.setAttribute('aria-pressed',panorama);
      e.currentTarget.textContent=panorama?'参考球':'全景';
      reset();
    };
    const opposite=$('#opposite');
    if(opposite)opposite.onclick=()=>{yaw=(yaw+180)%360;paint();};
    paint();
    canvas.onpointerdown=e=>{
      if(e.button!==0)return;
      canvas.setPointerCapture(e.pointerId);
      const start=[yaw,rise];
      canvas.onpointermove=next=>{
        yaw=start[0]-(next.clientX-e.clientX)*.5;
        rise=clamp(start[1]+(next.clientY-e.clientY)*.45,-85,85);
        paint();
      };
    };
    canvas.onlostpointercapture=()=>canvas.onpointermove=null;
    canvas.ondblclick=reset;
    canvas.onwheel=e=>{e.preventDefault();zoom=clamp(zoom*Math.exp(-e.deltaY*.0015),.15,6);paint();};
    const place=async atOrigin=>{
      const [heading,ratio,lift]=fields.map(([id])=>$('#'+id).valueAsNumber);
      const id=$('#placeName').value.trim();
      if(![heading,ratio,lift].every(Number.isFinite)||ratio<.01||ratio>1000){
        error.textContent='请检查数字。大小可选 0.01 到 1000 倍。';return;
      }
      if(!current()){error.textContent='工程内容已变动，请重新打开资源。';return;}
      if(id&&(Object.hasOwn(s.document.values.entities,id)||Object.hasOwn(player.last.entities,id))){
        error.textContent='对象 ID 已在使用。';return;
      }
      opening?.stop();
      const placed=opening?.placement(entry)||entry;
      $('#modal').close();
      await scene.finishView();
      if(app.state.view.mode==='game')await app.op('view',{mode:'scene'});
      await app.queue;
      if(!current())return;
      if(restore.drop&&!atOrigin)return scene.placement.pin(placed,restore.drop,{heading,ratio,lift,id});
      if(scene.placement.begin(placed,{heading,ratio,lift,id})&&atOrigin)scene.placement.origin();
    };
    apply.onclick=()=>place(false);
    origin.onclick=()=>place(true);
  }
}
