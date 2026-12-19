// Use the current WebGL renderer and mounted media. The observer draws into
// the private engine canvas, never into either of the two visible views.
import {$,$$,btn,esc,icon,clamp,num,errorLabel} from './ui.js';
import {add,sub,mul,dot,unit,boxCorners,cameraBasis,rad,deg} from './geometry.js';
import {bounds} from './staging.js';
import {visual,liftOf} from './placement.js';

const labels={shape:'基本体',light:'灯光',prefab:'预制体',model:'模型'};
const studioLight={
  sky:'#3f536a',horizon:'#5b6c80',ground:'#233146',sun:'#fff4df',ambient:'#bdd4f7',
  direction:[.64,.9,.58],intensity:2.4,bloom:.08,vignette:.08,shadows:false,ambientOcclusion:.25
};
function sample(entry,scene){
  const item=visual(entry),obj={id:'subject',...item};
  if(!item.mesh){
    // A pair of matte objects makes a point or spot light readable in isolation.
    const prop=(id,position,scale,model)=>({id,position,scale,mesh:{model,roughness:.66}});
    return {additions:[{...obj,position:[0,2,1.1]},
      prop('base',[0,-.05,0],[6,.1,5],'@cube'),prop('sphere',[.63,.68,0],[1.36,1.36,1.36],'@sphere'),
      prop('cube',[-.81,.45,-.2],[.9,.9,.9],'@cube')],
      environment:{...studioLight,ambient:'#343f58',intensity:.06},
      box:{center:[0,.65,0],lo:[-1.65,0,-1.4],hi:[1.65,1.45,1.4]}};
  }
  const info=bounds(scene,{subject:obj},['subject']);
  const box=info.approximate?{center:[0,0,0],lo:[-1,-1,-1],hi:[1,1,1]}:info;
  return {additions:[obj],box,environment:studioLight};
}

const heading=entry=>entry.visual.mesh&&!entry.visual.mesh.model.startsWith('@')?150:28;
function render(player,canvas,entry,yaw=heading(entry),rise=15,zoom=1){
  const {box,additions,environment}=sample(entry,player.observer),target=box.center;
  const y=rad(yaw),r=rad(rise),back=unit([Math.sin(y)*Math.cos(r),Math.sin(r),Math.cos(y)*Math.cos(r)]);
  const camera={eye:add(target,back),target,up:[0,1,0]};
  const {right,up,front}=cameraBasis(camera);
  const src=player.canvas,{width:w,height:h}=canvas;
  const ratio=Math.min(src.width/w,src.height/h),dw=w*ratio,dh=h*ratio;
  const slope=Math.tan(rad(18));
  let fit=.01;
  for(const p of boxCorners([box.lo,box.hi])){
    const v=sub(p,target),side=Math.max(Math.abs(dot(v,right))*h/w,Math.abs(dot(v,up)));
    fit=Math.max(fit,side*1.05/slope-dot(v,front));
  }
  const distance=fit/zoom;
  const camera3d={...camera,eye:add(target,mul(back,distance)),fov:Math.min(165,deg(Math.atan(slope*src.height/dh))*2),
    near:distance*.001,far:distance+fit*6};
  const direction=add([0,.95,0],add(mul(back,.66),mul(right,-.52)));
  const result=player.api.control({op:'observe',isolated:true,camera3d,additions,
    environment:{...environment,direction,fogStart:distance+fit*2,fogEnd:distance+fit*5}});
  if(!result.ok)throw Error(result.errors?.join(' ')||'模型预览失败。');
  canvas.getContext('2d',{alpha:false}).drawImage(src,(src.width-dw)*.5,(src.height-dh)*.5,dw,dh,0,0,w,h);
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
    this.cache.clear();
    this.bytes=0;
    this.search.value='';
    this.search.placeholder=this.cards.size?'筛选资源或布景':'筛选资源';
    $('#paletteLink',this.root).hidden=!this.cards.size;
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
    const {source,label,kind}=item,ic=kind==='light'?'sun':kind==='prefab'?'prefab':'cube';
    const path=esc(source),tip=kind==='model'?source:labels[kind]+' · '+label;
    return `<button class="asset placeable" data-source="${path}" data-action="asset:${path}"
      title="${esc(tip)} · 拖到场景放置，单击查看">
      <span class="thumb ${kind}">${icon(ic,28)}</span>
      ${kind==='prefab'?'<i class="badge">'+icon('prefab',12)+'</i>':''}
      <span class="clip">${esc(label)}</span></button>`;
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
  use(button,key){
    const image=this.cache.get(key);
    if(image)$('.thumb',button).replaceChildren(image);
    this.watch.unobserve(button);this.visible.delete(button);
  }
  kick(){
    if(this.pending||!this.visible.size||this.app.closed)return;
    this.pending=requestAnimationFrame(()=>{
      this.pending=null;
      const {app}=this,{player}=app,scene=player.observer;
      if(!this.visible.size||app.closed)return;
      if(!player.api||!player.last||player.playing||document.hidden||scene.drag||scene.flying||scene.placing||
         scene.placement.active||app.review.active||$('#modal').open){
        this.pending=setTimeout(()=>{this.pending=null;this.kick();},300);
        return;
      }
      const button=this.visible.values().next().value;
      const key=button.dataset.source,item=this.cards.get(key);
      const bytes=this.files.get(item?.visual.mesh?.model)?.bytes||0;
      // Avoid opening an unbounded model library in the game's media cache.
      // Large entries remain available by explicit click.
      if(item&&!this.cache.has(key)&&this.cache.size<80&&bytes<=4*1024**2&&this.bytes+bytes<=32*1024**2){
        const canvas=document.createElement('canvas');
        canvas.width=192;canvas.height=122;
        this.bytes+=bytes;
        try{render(player,canvas,item);this.cache.set(key,canvas);}
        catch(error){this.cache.set(key,null);button.title+=' · '+errorLabel(error);}
      }
      this.use(button,key);
      this.kick();
    });
  }
  dragEvents(){
    const root=this.grid,placement=this.app.player.observer.placement;
    root.addEventListener('pointerdown',e=>{
      const button=e.target.closest('[data-source]');
      if(!button||!e.isPrimary||e.button!==0||button.ownerDocument!==document)return;
      const entry=this.cards.get(button.dataset.source);
      if(!entry)return;
      this.drag={button,entry,pointer:e.pointerId,x:e.clientX,y:e.clientY};
      button.setPointerCapture(e.pointerId);
    });
    root.addEventListener('pointermove',e=>{
      const d=this.drag;
      if(!d||d.pointer!==e.pointerId)return;
      if(!d.moved&&Math.hypot(e.clientX-d.x,e.clientY-d.y)>5){
        d.moved=true;
        if(!placement.begin(d.entry,{},true))return;
        d.button.classList.add('dragging');
      }
      if(d.moved&&placement.active)placement.hover(e);
    });
    const finish=e=>{
      const d=this.drag;
      if(!d||e.pointerId!==d.pointer)return;
      this.drag=null;
      d.button.classList.remove('dragging');
      if(!d.moved)return;
      this.suppress=d.button;
      setTimeout(()=>{this.suppress=null;});
      if(!placement.active)return;
      if(e.type==='pointerup')placement.click(e);else placement.stop();
    };
    for(const type of ['pointerup','pointercancel','lostpointercapture'])root.addEventListener(type,finish);
    root.addEventListener('click',e=>{
      if(this.suppress&&this.suppress===e.target.closest('[data-source]')){e.preventDefault();e.stopPropagation();}
    },true);
  }
  preview(entry,extra){
    const {app}=this,{player,state:s}=app,scene=player.observer;
    if(!player.api||!player.last)return;
    if(app.review.active){
      app.modal(entry.label,'<p class="hint">结束回看后可预览和放置。</p>'+extra);return;
    }
    scene.cancelPlace();scene.exitFlight();player.operate('pause');
    const kind=labels[entry.kind],file=this.files.get(entry.source);
    const size=entry.box?bounds(scene,{item:visual(entry)},['item']).size.map(num).join(' × '):'按原点放置';
    const identity=file?entry.source+' · '+(file.bytes/1024).toFixed(1)+' KB':entry.source;
    const fields=[['placeYaw','转向 °',0,15],['placeSize','大小 ×',1,.1],['placeLift','抬高',liftOf(entry),.25]];
    app.modal(kind+' · '+entry.label,`<div class="catalog-stage"><canvas id="modelView" width="960" height="530" aria-label="旋转查看模型"></canvas>
      <small>拖动环绕 · 滚轮推拉 · 双击复位</small></div>
      <div class="catalog-info"><code>${esc(identity)}</code><small>${esc(size)}</small></div>
      <div class="catalog-params"><label>对象 ID<input id="placeName" placeholder="自动分配" maxlength="128" autocomplete="off"></label>
      ${fields.map(([id,label,value,step])=>`<label>${label}<input type="number" id="${id}" value="${value}" step="${step}"></label>`).join('')}</div>
      <p class="hint">点击场景放置，Shift 单击可连续布景。${entry.kind==='prefab'?'将保留预制体引用。':''}</p>
      <div id="placeError" class="error"></div>${extra}`,
      btn('atOrigin','axis','将底面中心放在世界原点，保留抬高','放在原点')+
      btn('placeModel','plus','用场景视口定位','放置到场景','primary'));
    const canvas=$('#modelView'),error=$('#placeError'),apply=$('#modal [data-action="placeModel"]'),
      origin=$('#modal [data-action="atOrigin"]');
    let yaw=heading(entry),rise=15,zoom=1;
    const paint=()=>{
      try{render(player,canvas,entry,yaw,rise,zoom);}
      catch(e){error.textContent=errorLabel(e);apply.disabled=origin.disabled=true;}
    };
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
    canvas.ondblclick=()=>{yaw=heading(entry);rise=15;zoom=1;paint();};
    canvas.onwheel=e=>{e.preventDefault();zoom=clamp(zoom*Math.exp(-e.deltaY*.0015),.15,6);paint();};
    const place=async atOrigin=>{
      const [heading,ratio,lift]=fields.map(([id])=>$('#'+id).valueAsNumber);
      const id=$('#placeName').value.trim();
      if(![heading,ratio,lift].every(Number.isFinite)||ratio<.01||ratio>1000){
        error.textContent='请检查数字。大小可选 0.01 到 1000 倍。';return;
      }
      if(app.state.copy!==s.copy||app.state.content!==s.content){error.textContent='工程内容已变动，请重新打开资源。';return;}
      if(id&&(Object.hasOwn(s.document.values.entities,id)||Object.hasOwn(player.last.entities,id))){
        error.textContent='对象 ID 已在使用。';return;
      }
      $('#modal').close();
      await scene.finishView();
      if(app.state.view.mode==='game')await app.op('view',{mode:'scene'});
      await app.queue;
      if(app.state.copy!==s.copy||app.state.content!==s.content)return;
      if(scene.placement.begin(entry,{heading,ratio,lift,id})&&atOrigin)scene.placement.origin();
    };
    apply.onclick=()=>place(false);
    origin.onclick=()=>place(true);
  }
}
