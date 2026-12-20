// The player draws one frame per completed recipe. Pointer motion only
// redraws local guides on the last verified camera and never edits a scene.
import {$,$$,clamp} from './ui.js';
import {add,bodyFrame,boxCorners,dot,lens,midpoint,mul,navigateCamera,round,sub,unit} from './geometry.js';
import {bounds,layoutFog} from './staging.js';
import {mapPoint} from './player.js';
import {Guides} from './guides.js';
import {surfaces,form,controls,footer} from './brush-fields.js';
import {baking} from './brush-bake.js';
import {paint as frameImage} from './native-player.js';

function framing(scene,view,box,clearance){
  const cam=scene.camera();
  if(view==='current')return cam;
  const center=midpoint(...box),points=boxCorners(box);
  const top=view==='top',axis=unit(top?[0,1,0]:[.55,.58,1]);
  const start={...cam,target:center,eye:add(center,axis),up:top?[0,0,-1]:[0,1,0],ortho:true};
  const fit=scene.fitCamera(start,center,points);
  const reach=Math.max(...points.map(p=>dot(axis,sub(p,center))));
  fit.eye=add(center,mul(axis,reach+fit.near+clearance));
  fit.far=Math.max(fit.far,2*reach+clearance+fit.near+1);
  return fit;
}

// An orthographic crop through a small planting still needs foreground
// terrain closer to the eye than the bounds of the selected trees.
function terrainDepth(cam){
  const axis=sub(cam.eye,cam.target),depth=Math.hypot(...axis);
  const reach=Math.max(depth,cam.height*1.6+cam.near);
  const far=Math.max(cam.far,2*reach+1);
  if(depth===reach&&cam.far===far)return cam;
  return {...cam,eye:add(cam.target,mul(unit(axis),reach)),far};
}

function plantedBounds(points,size,scale){
  const radius=Math.max(.7,.65*scale*Math.hypot(size[0],size[2]));
  return [0,1].map(end=>[0,1,2].map(axis=>{
    const edge=(end?Math.max:Math.min)(...points.map(p=>p[axis]));
    if(axis===1)return edge+(end?Math.max(1,scale*size[1]):-radius*.2);
    return edge+(end?radius:-radius);
  }));
}

function coverage(g,strokes,radius,cursor){
  if(!Number.isFinite(radius)||radius<=0)return;
  const c=g.ctx,l=g.lens;
  const r=radius/l.pixel(g.camera.target);
  const project=([x,z])=>l.project([x,g.camera.target[1],z]);
  c.save();c.lineJoin=c.lineCap='round';
  // One path avoids darkening overlaps on a retraced stroke.
  c.beginPath();
  for(const points of strokes){
    const first=project(points[0]);
    c.moveTo(...first);
    if(points.length===1)c.lineTo(...first);
    for(const p of points)c.lineTo(...project(p));
  }
  c.strokeStyle='#52f5cd40';c.lineWidth=2*r;c.stroke();
  c.lineWidth=g.u;c.strokeStyle='#b4ffec90';c.stroke();
  if(cursor){
    c.beginPath();c.arc(...cursor,r,0,Math.PI*2);
    c.lineWidth=3*g.u;c.strokeStyle='#17242dc0';c.stroke();
    c.lineWidth=1.5*g.u;c.strokeStyle='#abffe4';c.stroke();
    c.fillStyle='#72ffe51c';c.fill();
    g.dot(cursor,2,'#dffff8');
  }
  c.restore();
}

function summary(plan,lineCount){
  const p=plan.pattern;
  const coverage=p.surface.kind==='terrain'?(lineCount?'读取模型 '+p.surface.loaded+' / ':'')+'地块 '+p.surface.tiles+'　·　':'';
  if(!lineCount)return ['在俯视图点按或拖动，圈出散布区域。',coverage+'目标表面有 '+p.surface.faces+' 个可投影三角面。'];
  const losses={surface:'超出表面',height:'高度',slope:'坡度',spacing:'间距',layer:'图层'};
  const reasons=Object.entries(p.rejected).filter(([k,n])=>losses[k]&&n).sort((a,b)=>b[1]-a[1])
    .map(([k,n])=>losses[k]+' '+n).join('　');
  const drawn=plan.drawn??plan.visuals.length;
  const sample=plan.visualCount>drawn?'　·　模型抽样 '+drawn+' 个节点':'';
  const primary=`落点 ${p.copies} / ${p.requested}　·　${lineCount} 笔　·　${p.nodes} 个节点${sample}`;
  return [primary,coverage+(p.shortfall&&p.strict?'未满目标份数。':'')+(reasons?'已排除　'+reasons:'所有候选点均符合条件。')];
}

function observation(player,scene,doc,camera,plan,picking,excluded,group){
  const hidden=new Set(scene.hidden(excluded)),previews=[],additions=[];
  const {target,model,kind}=plan.pattern.surface;
  const live=player.last.entities;
  if(!picking){
    additions.push(...plan.visuals);
    if(kind==='collider'){
      // The proxy may have no visible mesh at all, or a world-space offset.
      // Reserve one observer slot to draw it at its authored collision centre.
      const e=doc[target],{rotation,scale}=e;
      let id='brush_proxy';
      while(Object.hasOwn(live,id)||additions.some(e=>e.id===id))id+='_';
      hidden.add(target);
      additions.push({id,position:bodyFrame(e).origin,rotation,scale,
        mesh:{model,color:'#91dcca',nodes:plan.pattern.surface.nodes}});
    }else if(kind==='terrain'){
      // A large terrain normally needs no entity overrides. Only send
      // transforms that differ from this paused frame (for example via Lua).
      const seen=new Set(),same=(a,b)=>b&&a.every((v,i)=>Math.fround(v)===Math.fround(b[i]));
      for(const tile of group){
        for(let id=tile;id&&!seen.has(id);id=doc[id].parent){
          seen.add(id);
          if(!Object.hasOwn(live,id))throw Error('地块在当前现场缺失，请先停止试玩。');
          hidden.delete(id);
          const {position,rotation,scale}=doc[id],row=live[id];
          if(same(position,row.position)&&same(rotation,row.rotation)&&same(scale,row.scale))continue;
          if(previews.length===128)throw Error('试玩期间移动的地块过多，请先停止试玩。');
          previews.push({id,position,rotation,scale});
        }
      }
    }else{
      for(let id=target;id;id=doc[id].parent){
        const {position,rotation,scale}=doc[id];
        if(!Object.hasOwn(live,id))throw Error('目标在当前现场缺失，请先停止试玩。');
        hidden.delete(id);
        previews.push({id,position,rotation,scale});
      }
    }
  }
  return {op:'observe',camera3d:camera,hidden:[...hidden],...(previews.length?{previews}:{}),
    ...(additions.length?{additions}:{})};
}

export function scatter(app,s,errorText,saved){
  const {player}=app,scene=player.observer,ids=saved?.copy.ids||s.selectedIds,doc=s.document.values.entities;
  const spec=saved?.copy.scatter,excluded=saved?[saved.id]:[];
  const items=surfaces(scene,doc,ids);
  if(saved){
    const item=items.find(row=>row.id===spec.target);
    if(!item||spec.surface==='terrain'&&!item.ground){app.toast('配方中的目标表面已不可用。',true);return;}
    if(spec.layer&&!item.ground?.layers.includes(spec.layer)){
      app.toast('地形缺少原配方的图层「'+spec.layer+'」，请检查地块来源。',true);return;
    }
  }
  if(!items.length){app.toast('请在场景中准备另一块静态表面，可用方块、GLB、glTF 或网格碰撞体。',true);return;}
  const {size}=bounds(scene,doc,ids);
  app.modal('表面散布 · '+ids.length+' 项',`<div class="array-desk brush-desk">
    <div class="array-preview">
      <div class="stage-row" id="brushViews">
        <button data-brush-view="top" aria-pressed="true">俯视绘制</button>
        <button data-brush-view="angle" aria-pressed="false">斜视预览</button>
        <button data-brush-view="current" aria-pressed="false">当前镜头</button>
        <button id="brushFog" aria-pressed="false">场景雾</button>
        <button id="brushPick" aria-pressed="false">点选表面</button>
      </div>
      <div class="catalog-stage array-mat"><canvas id="brushView" tabindex="0" aria-label="表面散布画布"></canvas>
        <small id="brushTip"></small></div>
      <div class="stage-row" id="brushTools">
        <button id="brushUndo" disabled title="Ctrl + Z 撤销一笔">撤销一笔</button>
        <button id="brushClear" disabled>清空笔画</button>
        <button id="brushFocus" title="在落点周围查看本批布景" disabled>聚焦落点</button>
        <button id="brushHome">重置视图</button>
        <button id="brushMarks" aria-pressed="true">显示标记</button>
      </div>
      <p id="brushResult" aria-live="polite"></p><div id="brushDetail" class="hint"></div>
      <details class="brush-recipe"><summary>查看配方 · 可用于 ${saved?'plan 和 instances.bake':'plan 和 compose'}</summary>
        <textarea id="brushRecipe" readonly aria-label="散布配方 JSON"></textarea>
        <button id="brushCopy">复制配方</button>
        <button id="brushDraft">生成实例清单</button>
        <p class="hint" id="brushDraftHint">单个静态模型可生成烘焙清单。含子级或碰撞的对象请保留为可编辑布景。</p>
        <div id="brushOutput" hidden><textarea id="brushInstances" readonly aria-label="静态实例清单 JSON"></textarea>
          <button id="brushDraftCopy">复制实例清单</button></div></details>
    </div>
    ${form(items,size,ids)}
    </div><p class="hint array-help">按场景草稿中目标表面的最高处投影。间距按水平距离计算。添加后可整批撤销。</p>`,footer());
  const modal=$('#modal'),canvas=$('#brushView'),message=$('#brushResult'),detail=$('#brushDetail');
  const apply=$('[data-action="applyBrush"]',modal),fields=controls(items,update,spec);
  const pick=$('#brushPick'),undo=$('#brushUndo'),clear=$('#brushClear'),tip=$('#brushTip');
  const recipe=$('#brushRecipe'),copy=$('#brushCopy'),marks=$('#brushMarks'),views=$$('[data-brush-view]');
  const {width,height}=player.canvas;
  canvas.width=width;canvas.height=height;canvas.style.setProperty('--array-ratio',String(width/height));
  const strokes=spec?structuredClone(spec.strokes||[[spec.center]]):[],guide=new Guides(scene,canvas);
  let view='top',picking=false,marked=true,stroke=null,drag=null;
  let args,plan,camera,frame,serial=0,timer,rendering=false,pending=false,ready=false;
  let emptyFrame=false,terrain,topCamera;
  const fog=layoutFog($('#brushFog'),canvas,()=>{frame=null;paint();});
  const valid=()=>modal.open&&canvas.isConnected&&s.copy===app.state.copy&&s.revision===app.state.revision&&
    !player.playing&&player.content===s.content;
  const bake=baking(app,s,saved,valid,errorText);
  const error=text=>{apply.disabled=true;bake.clear();message.className='error';message.textContent=text;detail.textContent='';};
  const stale=()=>error('工作区已变动，请关闭后重新打开散布工具。');
  const release=draft=>{if(draft)app.op('terrain.view',{draft,release:true},undefined,()=>{});};
  async function terrainView(point){
    let fault;
    const reply=await app.op('terrain.view',{...args,camera3d:camera,...fog(view,camera),point,picking,replace:saved?.id,
      keep:true,draft:terrain},undefined,e=>{fault=e;});
    if(!reply)throw fault||Error('未收到地形画面。');
    if(reply.draft){
      if(valid())terrain=reply.draft;
      else release(reply.draft);
    }
    return reply;
  }
  const total=()=>strokes.reduce((sum,line)=>sum+line.length,0);
  function toolbar(){
    for(const button of views)button.setAttribute('aria-pressed',String(view===button.dataset.brushView));
    pick.setAttribute('aria-pressed',String(picking));marks.setAttribute('aria-pressed',String(marked));
    canvas.classList.toggle('drawing',picking||view==='top');
    undo.disabled=clear.disabled=!strokes.length;
    tip.textContent=picking?'点击要接收散布的表面':view==='top'?'拖动绘制 · 滚轮缩放 · 中键平移':
      view==='angle'?'拖动环绕 · 滚轮缩放 · 中键平移':'拖动环绕 · 切回俯视继续绘制';
  }
  function overlay(cursor){
    if(!frame||!camera||!ready)return;
    guide.viewpoint(camera,width/(canvas.clientWidth||width));
    guide.ctx.drawImage(frame,0,0);
    if(view==='top'&&!picking&&(marked||stroke||cursor))coverage(guide,strokes,fields.radius(),cursor);
    if(!marked||picking||!plan)return;
    for(const p of plan.sites)guide.dot(guide.lens.project(p),plan.sites.length>200?1.7:2.7,'#afffe0');
  }
  function status(){
    const p=plan.pattern,blocked=!p.copies||p.strict&&p.shortfall;
    const [title,text]=summary(plan,strokes.length);
    message.className=strokes.length&&p.shortfall?'warning':'';
    message.textContent=title;detail.textContent=text+(p.surface.partitioned?'　·　写入宿主，保留分区来源':'');
    apply.disabled=!!blocked||picking;
    $('#brushFocus').disabled=!plan.sites.length;
    bake.set(args,apply.disabled||p.nodes!==p.copies);
  }
  async function paint(reset=false){
    if(!valid())return stale();
    if(!plan)return;
    apply.disabled=true;
    bake.set(args,true);
    if(reset||!camera){
      const spec=args.copy.scatter;
      camera=framing(scene,view,plan.pattern.surface.box,Math.max(2,size[1]*spec.scale[1]+Math.abs(spec.lift)+1));
    }
    if(view==='angle'&&camera.ortho)camera=terrainDepth(camera);
    // Keep accepting strokes while a previous planting is rendering at the
    // same camera. Never unproject a press through an undisplayed camera.
    ready=!!frame&&guide.camera===camera&&!picking;
    canvas.dataset.ready=String(ready);
    if(ready&&emptyFrame&&!plan.visuals.length){
      toolbar();overlay();status();return;
    }
    pending=true;
    if(rendering)return;
    rendering=true;pending=false;
    const turn=serial,next=document.createElement('canvas');
    next.width=width;next.height=height;
    try{
      if(plan.pattern.surface.partitioned){
        const result=await terrainView();
        if(turn!==serial||pending)return;
        plan.drawn=result.placed;
        await frameImage(next,result.image);
      }else{
        const query=observation(player,scene,doc,camera,plan,picking,excluded,args.copy.scatter.targets||fields.group());
        await player.draw({...query,...fog(view,camera)},next,undefined,{preview:true});
      }
      if(!valid())return stale();
      if(turn!==serial||pending)return;
      frame=next;ready=true;emptyFrame=!plan.visuals.length&&!picking;canvas.dataset.ready='true';
      toolbar();overlay();status();
    }catch(e){if(turn===serial)error(errorText(e));}
    finally{rendering=false;if(pending&&plan&&valid())paint();}
  }
  function invalidate(){
    serial++;clearTimeout(timer);plan=null;apply.disabled=true;
    $('#brushFocus').disabled=true;
    copy.disabled=true;copy.textContent='复制配方';recipe.value='';
    bake.clear();
  }
  function update(reset=false){
    invalidate();toolbar();
    if(reset){topCamera=camera=null;frame=null;ready=false;canvas.dataset.ready='false';guide.ctx.clearRect(0,0,width,height);}
    if(ready)overlay();
    const turn=serial;
    let request;
    try{request={copy:fields.copy(ids,structuredClone(strokes))};}catch(e){return error(e.message);}
    message.className='muted';message.textContent='正在试算…';detail.textContent='';
    timer=setTimeout(async()=>{
      if(!valid())return stale();
      const reply=await app.op('plan',request,s.revision,e=>{if(turn===serial)error(errorText(e));});
      if(turn!==serial||!reply)return;
      if(!valid()||reply.revision!==s.revision)return stale();
      args=request;plan=reply;
      recipe.value=JSON.stringify(saved?{...args,instances:saved.instances}:args);copy.disabled=false;
      paint(reset);
    },85);
  }
  function setView(next,mode){
    if(view==='top'&&next!=='top')topCamera=camera;
    view=next;picking=false;toolbar();
    const fit=plan?.sites.length&&(mode==='focus'||!mode&&view==='angle'&&plan.pattern.surface.partitioned);
    if(fit){
      const spec=args.copy.scatter;
      const box=plantedBounds(plan.sites,size,spec.scale[1]);
      camera=framing(scene,view,box,Math.max(2,size[1]*spec.scale[1]+Math.abs(spec.lift)+1));
      paint();
    }else if(view==='top'&&topCamera&&!mode){
      camera=topCamera;
      paint();
    }else paint(true);
  }
  for(const button of views)button.onclick=()=>setView(button.dataset.brushView);
  $('#brushHome').onclick=()=>{topCamera=null;setView(view,'home');};
  $('#brushFocus').onclick=()=>setView(view==='current'?'angle':view,'focus');
  pick.onclick=()=>{picking=!picking;toolbar();paint();};
  marks.onclick=()=>{marked=!marked;toolbar();overlay();};
  async function choose(event){
    const turn=serial;
    ready=false;
    try{
      const remote=plan.pattern.surface.partitioned,point=mapPoint(canvas,event);
      const result=remote?await terrainView(point):await player.observe({op:'observe',camera3d:camera,hidden:scene.hidden(excluded),point});
      if(turn!==serial||!valid())return;
      ready=true;
      if(!fields.select(remote?result.id:result.pick?.id))return error('没有拾取到其他静态表面。请换个位置，或从右侧列表选择。');
      const preserve=remote&&view==='top';
      picking=false;view='top';update(!preserve);
    }catch(e){if(turn===serial){ready=true;error(errorText(e));}}
  }
  undo.onclick=()=>{if(!stroke&&strokes.length){strokes.pop();update();}};
  clear.onclick=()=>{if(!stroke){strokes.length=0;update();}};
  function shortcut(e){
    if((e.ctrlKey||e.metaKey)&&e.code==='KeyZ'&&!e.target.closest('input,textarea')){
      e.preventDefault();undo.click();
    }
  }
  modal.addEventListener('keydown',shortcut);
  function extend(event,end=false){
    const l=guide.lens,u=width/canvas.clientWidth;
    const p=mapPoint(canvas,event),[x,,z]=l.unproject(p,l.depth(camera.target));
    const last=stroke.at(-1);
    const spacing=Math.max(fields.radius()*.2,2*l.pixel(camera.target)*u);
    if(last&&Math.hypot(x-last[0],z-last[1])<(end ? .000001 : spacing))return;
    if(total()>=256){tip.textContent='已达 256 个采样点，请分批绘制。';return;}
    stroke.push(round([x,z]));
    overlay(p);
  }
  canvas.onpointerdown=e=>{
    if(!e.isPrimary||!ready||!valid()||e.button>1||stroke||drag)return;
    if(picking&&e.button===0)return choose(e);
    canvas.focus({preventScroll:true});
    if(view==='top'&&e.button===0){
      if(strokes.length>=32||total()>=256){tip.textContent='单批最多 32 笔、256 个采样点。';return;}
      if(!(fields.radius()>0))return error('请先设置正数半径。');
      invalidate();stroke=[];strokes.push(stroke);
      message.className='muted';message.textContent='松开鼠标，预览本批散布。';detail.textContent='';
      extend(e);
    }else drag={camera,start:mapPoint(canvas,e),kind:e.button===1?'pan':'orbit'};
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove=e=>{
    if(!e.isPrimary)return;
    if(stroke)return extend(e);
    if(drag){
      const [x,y]=mapPoint(canvas,e);
      camera=navigateCamera(drag.camera,drag.kind,x-drag.start[0],y-drag.start[1],width,height,width/canvas.clientWidth);
      return paint();
    }
    if(ready&&view==='top'&&!picking)overlay(mapPoint(canvas,e));
  };
  canvas.onpointerleave=()=>{if(!stroke&&!drag&&ready)overlay();};
  canvas.onpointerup=e=>{
    if(!e.isPrimary)return;
    drag=null;
    if(stroke){extend(e,true);stroke=null;update();}
  };
  canvas.onlostpointercapture=()=>{
    drag=null;
    if(stroke){stroke=null;strokes.pop();update();}
  };
  canvas.onwheel=e=>{
    if(view==='current'||!camera?.ortho||!plan||stroke||drag)return;
    e.preventDefault();
    const p=mapPoint(canvas,e),l=lens(camera,width,height);
    const next={...camera,height:clamp(camera.height*Math.exp(clamp(e.deltaY,-300,300)*.0018),.05,1e6)};
    const offset=sub(l.unproject(p,1),lens(next,width,height).unproject(p,1));
    camera={...next,target:add(next.target,offset),eye:add(next.eye,offset)};
    paint();
  };
  function clipboard(button,text){
    button.onclick=async()=>{
      try{await navigator.clipboard.writeText(text.value);button.textContent='已复制';}
      catch{text.focus();text.select();button.textContent='请按 Ctrl + C';}
    };
  }
  clipboard(copy,recipe);clipboard($('#brushDraftCopy'),$('#brushInstances'));
  apply.onclick=async()=>{
    if(!valid())return stale();
    if(!plan||saved||apply.disabled)return;
    const n=plan.pattern.copies;
    apply.disabled=true;
    if(await app.op('compose',args,s.revision,e=>error(errorText(e)))){
      modal.close();
      if(!player.failure)app.toast('已散布 '+n+' 份，Ctrl + Z 整体撤销。');
    }
  };
  modal.addEventListener('close',()=>{serial++;clearTimeout(timer);release(terrain);modal.removeEventListener('keydown',shortcut);},{once:true});
  update(true);
}
