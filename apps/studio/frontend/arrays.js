// Every accepted change and every visual sample comes from the session planner.
// Drawing guides or changing the preview camera never edits the scene.
import {$,$$,btn,num} from './ui.js';
import {add,boxCorners,dot,lens,midpoint,mul,navigateCamera,pose,sub,unit} from './geometry.js';
import {bounds,intersect,layoutFog} from './staging.js';
import {mapPoint} from './player.js';
import {Guides} from './guides.js';
import {form,controls} from './array-fields.js';

function status(plan,copy){
  const p=plan.pattern;
  const title=p?.kind==='grid'?p.columns+' × '+p.rows+'　·　':
    p?.kind==='path'?num(p.length)+' m　·　':'';
  const step=copy.step?.map(num);
  return title+'新增 '+(p?.copies??copy.count)+' 份，'+plan.visualCount+' 个节点'+
    (plan.jointAdditions?' 和 '+plan.jointAdditions.length+' 个关节':'')+
    (step?.every(v=>v===0)?'　·　副本会重叠':'')+
    (plan.visualCount>plan.visuals.length?'　·　抽样预览 '+plan.visuals.length+' 个节点':'')+
    (p?.selectLast?'　·　提交后选中末份':'');
}

function marks(g,plan,copy){
  const {origin}=plan.pattern;
  const project=g.lens.project;
  if(copy.path){
    const route=[origin,...copy.path.points];
    if(copy.path.closed)route.push(origin);
    for(let i=1;i<route.length;i++)g.line(route[i-1],route[i],'#ffcb76df',1.6);
  }else{
    const {columns,rows}=copy.grid,sites=[origin,...plan.sites];
    const corners=[origin,sites[columns-1],sites.at(-1),sites[(rows-1)*columns]];
    for(let i=0;i<4;i++)g.line(corners[i],corners[(i+1)%4],'#69dbcdba',1.2);
  }
  const r=plan.sites.length>200?1.7:2.5;
  for(const site of plan.sites)g.dot(project(site),r,'#80ffe7');
  for(const [i,p] of (copy.path?.points||[]).entries()){
    const marker=project(p);
    if(marker){g.dot(marker,4,'#ffdb83');g.text([marker[0],marker[1]-13*g.u],String(i+1),'#ffe6a2');}
  }
  g.dot(project(origin),5,'#fff4cb');
}

function framing(scene,view,doc,ids,entries,extra){
  const cam=scene.camera();
  if(view==='current')return cam;
  const box=bounds(scene,{...doc,...entries},[...ids,...Object.keys(entries)]);
  const points=[...boxCorners([box.lo,box.hi]),...extra];
  let {lo,hi}=box;
  for(const p of extra){
    lo=lo.map((v,i)=>Math.min(p[i],v));hi=hi.map((v,i)=>Math.max(p[i],v));
  }
  const center=midpoint(lo,hi);
  let start=cam;
  if(view==='top')start={...cam,target:center,eye:add(center,[0,1,0]),up:[0,0,-1],ortho:true};
  else if(extra.length)start={...cam,target:center,eye:add(center,[.58,.74,1]),up:[0,1,0],ortho:true};
  const fitted=scene.fitCamera(start,center,points);
  if(fitted.ortho&&extra.length){
    // Orthographic views need clearance, not the full perspective dolly.
    // Stay near the work so scene fog doesn't hide the preview.
    const direction=unit(sub(fitted.eye,center));
    const reach=Math.max(...points.map(p=>dot(direction,sub(p,center))));
    fitted.eye=add(center,mul(direction,reach+fitted.near+1));
  }
  return fitted;
}

export function array(app,s,errorText){
  const {player}=app,scene=player.observer,ids=s.selectedIds,doc=s.document.values.entities;
  const origin=pose(doc,s.selection).origin;
  const size=bounds(scene,doc,ids).size,spacing=i=>Math.ceil(Math.max(size[i]*1.15,.25)*4)/4;
  app.modal('阵列布景 · '+ids.length+' 项',`<div class="array-desk">
    <div class="array-preview">
      <div class="catalog-stage array-mat"><canvas id="arrayView" aria-label="阵列预览"></canvas>
        <small id="arrayTip">拖动环绕 · 双击复位</small></div>
      <div class="stage-row" id="arrayCameras">
        <button data-array-view="full" aria-pressed="true">完整阵列</button>
        <button data-array-view="top" aria-pressed="false">俯视</button>
        <button data-array-view="current" aria-pressed="false" id="arrayCamera">当前镜头</button>
        <button id="arrayFog" aria-pressed="false">场景雾</button>
      </div>
      <p id="arrayResult" aria-live="polite"></p>
    </div>
    ${form(s.selection,origin,spacing)}
    </div><p class="hint array-help">保留子层级、预制件和碰撞。组内父级 ID 自动更新，其他引用需自行核对。整批可一次撤销。</p>`,
    btn('dismiss','','取消','取消')+btn('applyArray','plus','添加到场景草稿','添加到草稿','primary','disabled'));
  const modal=$('#modal'),canvas=$('#arrayView'),message=$('#arrayResult');
  const apply=$('#modal [data-action="applyArray"]'),fields=controls(origin,spacing,update);
  const {width,height}=player.canvas;
  const frame=document.createElement('canvas');
  frame.width=canvas.width=width;frame.height=canvas.height=height;
  canvas.style.setProperty('--array-ratio',String(width/height));
  let args,plan,entries,timer,serial=0,view='full',camera,painting=false,changed=false;
  const fog=layoutFog($('#arrayFog'),canvas,()=>paint());
  const valid=()=>modal.open&&canvas.isConnected&&s.copy===app.state.copy&&s.revision===app.state.revision&&
    !player.playing&&player.content===s.content;
  const error=text=>{apply.disabled=true;message.className='error';message.textContent=text;};
  const stale=()=>error('工作区已变动，请重新打开阵列。');
  function refresh(){
    const g=new Guides(scene,canvas);
    g.ctx.drawImage(frame,0,0);
    g.viewpoint(camera,width/(canvas.clientWidth||width));
    return g;
  }
  async function paint(reset=false){
    if(!valid())return stale();
    if(!plan)return;
    apply.disabled=true;
    if(reset||!camera){
      const extra=[...(plan.sites||[]),...(args.copy.path?.points||[])];
      camera=framing(scene,view,doc,ids,entries,extra);
    }
    changed=true;
    if(painting)return;
    painting=true;
    const turn=serial;
    try{
      changed=false;
      await player.draw({op:'observe',camera3d:camera,hidden:scene.hidden(),additions:plan.visuals,...fog(view,camera)},frame);
      if(!valid())return stale();
      if(turn!==serial||changed)return;
      const guides=refresh();
      if(Object.keys(plan.bodies).length)guides.colliders(entries,new Set(),[],null);
      if(plan.pattern)marks(guides,plan,args.copy);
      message.className='';
      message.textContent=status(plan,args.copy);
      apply.disabled=false;
    }catch(e){if(turn===serial)error(errorText(e));}
    finally{painting=false;if(changed&&valid())paint();}
  }
  function update(reset=true){
    const turn=++serial;
    plan=null;
    apply.disabled=true;
    clearTimeout(timer);
    let request;
    try{request={copy:fields.copy(ids)};}catch(e){return error(e.message);}
    if(!reset&&camera&&request.copy.path)marks(refresh(),{pattern:{origin},sites:[]},request.copy);
    message.className='muted';
    message.textContent='正在核对层级…';
    timer=setTimeout(async()=>{
      if(!valid())return stale();
      const reply=await app.op('plan',request,s.revision,e=>{if(turn===serial)error(errorText(e));});
      if(turn!==serial||!reply)return;
      if(!valid()||reply.revision!==s.revision)return stale();
      args=request;plan=reply;
      entries=Object.fromEntries(plan.visuals.map(row=>[row.id,{...row,body3d:plan.bodies[row.id]}]));
      paint(reset);
    },90);
  }
  const cameras=$$('[data-array-view]');
  for(const button of cameras)button.onclick=()=>{
    view=button.dataset.arrayView;
    for(const b of cameras)b.setAttribute('aria-pressed',String(b===button));
    paint(true);
  };
  canvas.ondblclick=()=>{if(!fields.drawing())paint(true);};
  canvas.onpointerdown=e=>{
    if(e.button!==0||!camera)return;
    canvas.setPointerCapture(e.pointerId);
    const start=camera,l=lens(start,width,height),down=mapPoint(canvas,e);
    const route=fields.route();
    let index=-1,closest=11*width/canvas.clientWidth;
    if(!fields.drawing())for(const [i,p] of route.entries()){
      const pos=l.project(p);
      if(!pos)continue;
      const d=Math.hypot(pos[0]-down[0],pos[1]-down[1]);
      if(d<closest){index=i;closest=d;}
    }
    function locate(event,anchor){
      const p=intersect(l,mapPoint(canvas,event),anchor,[0,1,0]);
      if(!p||!l.project(p)){$('#arrayTip').textContent='视线与取点平面平行或越界，请切换俯视';return;}
      return event.shiftKey?p.map((v,i)=>i===1?v:Math.round(v*2)/2):p;
    }
    let moved=false;
    canvas.onpointermove=move=>{
      const u=width/canvas.clientWidth,dx=move.clientX-e.clientX,dy=move.clientY-e.clientY;
      if(!moved&&Math.hypot(dx,dy)<4)return;
      moved=true;
      if(index>=0){
        const p=locate(move,route[index]);
        if(p)fields.move(index,p);
        return;
      }
      if(!plan)return;
      camera=navigateCamera(start,'orbit',dx*u,dy*u,width,height,u);
      paint();
    };
    canvas.onpointerup=up=>{
      if(moved||!fields.drawing())return;
      const p=locate(up,origin);
      if(p)fields.place(p);
    };
  };
  canvas.onlostpointercapture=()=>canvas.onpointermove=canvas.onpointerup=null;
  apply.onclick=async()=>{
    if(!valid())return stale();
    const n=plan.visualCount;
    apply.disabled=true;
    if(await app.op('compose',args,s.revision,e=>error(errorText(e)))){
      modal.close();
      if(!player.failure)app.toast('已添加 '+n+' 个节点，Ctrl + Z 整体撤销。');
    }
  };
  modal.addEventListener('close',()=>{serial++;clearTimeout(timer);},{once:true});
  update();
}
