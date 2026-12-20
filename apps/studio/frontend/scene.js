import {$,btn,esc,clamp,num} from './ui.js';
import {mapPoint} from './player.js';
import {add,sub,unit,units,dot,len,mul,dist,pose,world,midpoint,boxCorners,rad,deg,navigateCamera,cameraBasis,
        lens,round,bodyFrame} from './geometry.js';
import {roots,bounds,hasParts,moveBy,align,turn,stretch,edits,handleMove,handleAngle} from './staging.js';
import {beginMove,grips,shift,sampleMove} from './move-in-view.js';
import {updateOverhead} from './overhead.js';
import {Guides} from './guides.js';
import {selectedJoints} from './joint-guides.js';
import {MeshWires} from './collision-mesh.js';
import {InstanceBounds} from './instance-bounds.js';
import {Placement} from './placement.js';
import {captureKey,formatKey,flightHint} from './shortcuts.js';

const property={move:'position',rotate:'rotation',scale:'scale',moveXZ:'position'};
const names={move:'移动',rotate:'旋转',scale:'缩放',moveXZ:'等高拖动'};
const unitBox=[[-.5,-.5,-.5],[.5,.5,.5]];
const inside=([x,y],canvas)=>x>=0&&y>=0&&x<canvas.width&&y<canvas.height;
const locked=(e)=>e.isComposing||e.target.closest?.('input,textarea,select,[contenteditable=true]');

export class Scene{
  keys=new Set();
  constructor(player){
    this.player=player;
    this.app=player.app;
    this.root=$('#scene');
    this.canvas=player.overlay;
    this.meshWires=new MeshWires(this);
    this.instances=new InstanceBounds(this);
    this.guides=new Guides(this);
    this.placement=new Placement(this);
    this.bind();
  }
  reset(){
    this.cells();
    this.overhead?.hide();
    this.guides.clearTarget();
    clearTimeout(this.wheelTimer);
    this.clearFlight();
    this.draft=this.preview=this.drag=this.hit=this.pendingPick=null;
    this.cancelPlace(false);
    this.keys.clear();
  }
  camera(){
    const s=this.app.state;
    const live=this.player.last;
    const remote=live&&(s.scene!==live.scene||live.scene!==s.editorScene&&!Object.keys(s.view.camera).length);
    return this.draft||(remote&&live['camera'+s.dimension])||s.editorCamera;
  }
  box(e){
    if(e.mesh?.instances)return this.instances.get(e.mesh).box;
    if(e.probe&&!e.mesh){
      const s=e.probe.size||[10,10,10];
      return [mul(s,-.5),mul(s,.5)];
    }
    if(e.mesh?.model==='@cube'||e.mesh?.model==='@sphere')return unitBox;
    if(!e.mesh)return;
    const {assets}=this.app.state;
    if(this.indexed!==assets){
      this.indexed=assets;
      this.meshBounds=new Map(assets.filter(f=>f.box).map(f=>[f.path,f.box]));
    }
    return this.meshBounds.get(e.mesh.model);
  }
  anchor(e,tr){
    const box=this.box(e);
    if(!box&&e.body3d&&!e.mesh)return bodyFrame(e,tr).origin;
    return box?world(tr,midpoint(...box)):e.mesh&&this.hit?.id===e.id&&this.hit.surface?.local?
      world(tr,this.hit.surface.local):tr.origin;
  }
  hidden(excluded=[]){
    const s=this.app.state,v=s.view;
    if(this.player.last?.scene!==s.scene)return excluded;
    if(!v.hidden.length&&!v.hiddenLayers.length&&!v.solo.length&&!excluded.length)return [];
    const set=new Set([...v.hidden,...excluded]),entities=this.player.last?.entities||{};
    const list=Object.values(entities),solo=new Set(v.solo.filter(id=>Object.hasOwn(entities,id)));
    if(v.hiddenLayers.length){
      for(const e of list)if(e.sprite&&v.hiddenLayers.includes(e.sprite.layer))set.add(e.id);
    }
    if(solo.size){
      const keep=new Set(solo);
      for(const id of solo)for(let p=entities[id].parent;p;p=entities[p]?.parent)keep.add(p);
      for(const e of list){
        if(keep.has(e.id))continue;
        for(let p=e.parent;p;p=entities[p]?.parent)if(solo.has(p)){keep.add(e.id);break;}
        if(!keep.has(e.id))set.add(e.id);
      }
    }
    if(set.size)for(const e of list)for(let p=e.parent;p;p=entities[p]?.parent){
      if(set.has(p)){set.add(e.id);break;}
    }
    return [...set];
  }
  solo(){
    const {view,selectedIds}=this.app.state,solo=view.solo.length?[]:selectedIds;
    if(!view.solo.length&&!solo.length){this.app.toast('请先选择场景对象。');return;}
    return this.app.op('view',{solo,mode:view.mode==='game'?'scene':view.mode});
  }
  labels(){
    const cam=this.camera(),solo=this.app.state.view.solo;
    const mode=cam.center?'2D  ·  '+Math.round(cam.zoom*100)+'%':cam.ortho?'正交':'透视  ·  '+num(cam.fov)+'°';
    const level=this.app.state.tool==='moveXZ'&&!this.app.review.active&&!this.app.scenes.foreign;
    $('#sceneLabel').textContent=mode+(level?'　·　等高拖动':'');
    const back=$('#returnCell'),cell=this.app.state.cellFocus;
    back.hidden=!cell||!this.previewOption('cells');
    if(!back.hidden){
      back.textContent='← 返回构图 · '+cell;
      back.title='最近取景于 '+cell+'，点此返回首次取景前的构图。';
    }
    const fog=$('#clearFog'),env=this.player.last?.environment,clear=this.app.state.view.clearFog;
    fog.hidden=!this.previewOption('clearFog')||!clear&&!(env?.mistDensity>0||dist(cam.eye,cam.target)>env?.fogStart);
    fog.classList.toggle('on',clear);
    fog.textContent=clear?'恢复雾效':'隐藏雾效';
    $('#soloHint').hidden=!solo.length;
    $('#soloHint').textContent='隔离 '+solo.length+' 项　×';
    updateOverhead(this);
  }
  previewOption(feature){
    const {player,app}=this;
    return app.state?.dimension==='3d'&&player.native&&player.host.session?.observe?.includes(feature)&&
      !player.playing&&!app.review.active&&!app.scenes.foreign;
  }
  canPreviewCells(){
    const s=this.app.state;
    return this.previewOption('cells')&&!s.view.solo.length&&s.document.files[s.editorScene]?.partition;
  }
  previewExtras({previewCells,clearFog}=this.app.state.view){
    return {
      ...(previewCells&&this.canPreviewCells()?{cells:'camera'}:{}),
      ...(clearFog&&this.previewOption('clearFog')?{clearFog:true}:{})
    };
  }
  request(game=false,excluded=[]){
    return game?{op:'observe'}:{op:'observe',['camera'+this.app.state.dimension]:this.camera(),
      ...this.previewExtras(),
      hidden:this.hidden(excluded),...(this.preview?.length>1?{previews:this.preview}:{preview:this.preview?.[0]||{}})};
  }
  cells(report){
    const badge=$('#viewCells'),source=$('#viewCellSource');
    const rows=Object.keys(report?.extra||{}),issue=report?.issues?.[0],skipped=report?.skipped;
    const disabled=this.canPreviewCells()&&!this.app.state.view.previewCells;
    badge.hidden=!disabled&&!rows.length&&!skipped&&!issue;
    if(!badge.hidden){
      badge.textContent=disabled?'仅玩家分区':'补入 '+rows.length+' 区 · 只读'+(skipped?' · 省略 '+skipped:issue?' · 异常':'');
      badge.classList.toggle('partial',!!skipped||!!issue);
      badge.title=[issue?.message,skipped?'拉近镜头以查看遗漏分区。':'',
        disabled?'按镜头补入可见分区':'点选对象查看来源，点击这里仅显示玩家已加载的分区。',...rows.slice(0,8)].filter(Boolean).join('\n');
      badge.onclick=()=>this.app.op('view',{previewCells:!!disabled});
    }
    const cell=this.cell;
    if(!cell||!Object.hasOwn(report?.extra||{},cell.id)||report.extra[cell.id].scene!==cell.scene||
       this.app.state.editorScene!==cell.root){
      this.cell=null;
      source.hidden=true;
      return;
    }
    source.hidden=false;
    source.textContent='打开来源 · '+cell.id+'/'+cell.entity+' ↗';
    source.title=cell.scene+'　·　'+cell.entity+'　修改来源会影响所有引用此文件的分区';
    source.onclick=()=>this.app.scenes.open(cell.scene,cell.entity,undefined,cell);
  }
  readCell(hit){
    this.cell={...hit.cell,root:this.app.state.editorScene};
    this.cells(hit.cells);
    if(this.app.state.selection)this.app.select('');
  }
  render(force=false){
    if(!this.player.api||!this.player.last||!force&&this.app.state.view.mode==='game')return;
    if(this.overhead&&!this.overhead.panel.hidden)this.overhead.draw();
    const request=this.request(),rows=this.placement.rows;
    if(rows)request.additions=rows;
    if(this.player.native)return this.player.sceneFrame(request);
    const result=this.player.api.control(request);
    if(!result.ok)throw Error(result.errors?.join(' ')||'场景绘制失败。');
    this.player.scene.getContext('2d',{alpha:false}).drawImage(this.player.canvas,0,0);
    this.guides.draw();
    this.labels();
  }
  pick(point,rect,view='scene',excluded=[]){
    if(!Array.isArray(point)||point.length!==2||!point.every(Number.isFinite))throw Error('需要设计像素坐标。');
    if(!inside(point,this.canvas))return {id:'',surface:null,bounds:null,coverage:[],reason:'outside'};
    const args={...this.request(view==='game',excluded),point};
    if(rect)args.rect=rect;
    if(this.player.native)return this.player.observe(args).then(({pick,cells})=>cells?{...pick,cells}:pick);
    const result=this.player.api.control(args);
    if(!result.ok)throw Error(result.errors?.join(' ')||'拾取失败。');
    return result.pick;
  }
  moveInView(args){return sampleMove(this,args);}
  selectAt(point){
    const hit=this.guides.lampAt(point);
    if(hit)return hit;
    if(this.app.state.view.colliders){
      const body=this.guides.colliderAt(point,this.player.last.entities,new Set(this.hidden()));
      if(body)return body;
    }
    return this.pick(point);
  }
  async collisionView(point){
    if(this.app.state.dimension!=='3d'||this.drag||this.placement.active)
      throw Error('请在三维场景中完成当前拖动，再查询碰撞层。');
    const player=this.player,{width,height}=this.canvas,canvas=document.createElement('canvas');
    canvas.width=width;canvas.height=height;
    const frozen=player.last;
    const g=new Guides(this,canvas),hidden=new Set(this.hidden()),{entities,scene,frame,generation}=frozen;
    const meshes=await this.meshWires.ready(entities,hidden,this.app.state.selectedIds);
    if(player.last!==frozen)throw Error('等待网格线框期间现场已变化。请暂停后重新获取。');
    g.viewpoint(this.camera());
    const source={ticks:player.ticks,scene,frame,generation,camera3d:g.camera,...meshes};
    if(point!==undefined){
      if(!Array.isArray(point)||point.length!==2||!point.every(Number.isFinite)||!inside(point,this.canvas))
        throw Error('需要画面内的设计像素坐标。');
      return {...source,...(g.colliderAt(point,entities,hidden)||{id:'',reason:'no_collider_edge'})};
    }
    await this.render(true);
    if(player.last!==frozen)throw Error('绘制碰撞层时现场已变化。请暂停后重新获取。');
    g.ctx.drawImage(player.scene,0,0);
    g.colliders(entities,hidden,this.app.state.selectedIds,null);
    const joints=selectedJoints(g,this.app.state,frozen,hidden);
    const active=new Set(this.app.state.selectedIds);
    const centers=g.bodyCenters.filter(({p,id})=>inside(p,canvas)&&!entities[id].mesh);
    const markers=centers.sort((a,b)=>Number(active.has(b.id))-Number(active.has(a.id))).slice(0,32)
      .map(({id,p})=>({id,point:p.map(Math.floor)}));
    return {...source,markerCount:centers.length,markers,...joints,png:canvas.toDataURL('image/png')};
  }
  update(camera){
    this.draft=camera;
    this.render();
  }
  async finishView(){
    clearTimeout(this.wheelTimer);
    if(!this.draft||this.pendingView===this.draft)return;
    const camera=this.draft;
    this.pendingView=camera;
    await this.app.op('view',{camera});
    if(this.pendingView===camera)this.pendingView=null;
    if(this.draft===camera){this.draft=null;this.render();}
  }
  async setCamera(camera){
    this.draft=null;
    return this.app.op('view',{camera});
  }
  async focus(){
    const s=this.app.state;
    if(!this.player.last||!await this.instances.ready(this.player.last.entities,s.selectedIds))return;
    if(this.overhead)this.overhead.fitted=false;
    return this.setCamera(this.framedCamera(s.selection,this.camera(),s.selectedIds)||{});
  }
  framedCamera(id,cam,ids){
    const entities=this.player.last.entities,e=entities[id];
    if(!e)return;
    const group=ids.length>1||e.body3d&&!e.mesh||hasParts(this,id)?bounds(this,entities,ids):null;
    const tr=pose(entities,id),p=group?.center||this.anchor(e,tr),box=this.box(e);
    let next;
    if(cam.center){
      const size=e.sprite?.size||[180,180];
      const zoom=clamp(Math.min(this.canvas.width/(size[0]*len(tr.axes[0])),this.canvas.height/(size[1]*len(tr.axes[1])))*.52,.02,32);
      next={center:p.slice(0,2),zoom};
    }else{
      // Preserve the editor's orientation rather than looking from the old
      // eye towards a distant group (which can put the camera under water).
      // Fit depth as well as width / height, including in portrait games.
      const points=group?boxCorners([group.lo,group.hi]):box?boxCorners(box).map(q=>world(tr,q)):[];
      next=this.fitCamera(cam,p,points);
    }
    return next;
  }
  fitCamera(cam,p,points){
    const {front,right,up}=cameraBasis(cam),aspect=this.canvas.width/this.canvas.height;
    const slope=Math.tan(rad(cam.fov)/2);
    let half=points.length ? .25 : 1.8,distance=half/slope,far=0;
    for(const point of points){
      const v=sub(point,p),z=dot(v,front);
      const lateral=Math.max(Math.abs(dot(v,right))/aspect,Math.abs(dot(v,up)))*1.27;
      half=Math.max(half,lateral);
      distance=Math.max(distance,lateral/slope-z,cam.near*2-z);
      far=Math.max(far,z);
    }
    distance=Math.max(cam.near*2,distance);
    return {...cam,target:p,height:2*half,eye:sub(p,mul(front,distance)),far:Math.max(cam.far,(distance+far)*1.05)};
  }
  projection(){
    const cam=this.camera();
    if(cam.center)return;
    const {front}=cameraBasis(cam),k=Math.tan(rad(cam.fov)/2)*2;
    this.setCamera({...cam,ortho:!cam.ortho,...(cam.ortho?
      {eye:sub(cam.target,mul(front,cam.height/k))}:{height:dist(cam.eye,cam.target)*k})});
  }
  standard(name){
    const cam=this.camera();
    if(cam.center)return;
    const offset={front:units[2],top:units[1],right:units[0]}[name];
    const d=dist(cam.eye,cam.target),height=cam.ortho?cam.height:2*d*Math.tan(rad(cam.fov)/2);
    this.setCamera({...cam,ortho:true,height,eye:add(cam.target,mul(offset,d)),up:name==='top'?[0,0,-1]:units[1]});
  }
  commit(rows,label,revision){
    if(revision!==this.app.state.revision){
      this.app.toast('工作区已有新修改，已保留其他更改。',true);return;
    }
    const changes=edits(rows,this.app.state.document.values.entities);
    if(!changes.length)return;
    return this.app.op('edit',{changes,label},revision);
  }
  gesture(){
    const d=this.drag||this.overhead?.drag?.box;
    return d?.entries&&d.revision===this.app.state.revision?d:null;
  }
  async commitPreview(rows,label,revision){
    // A mount renders the new document, including setup scripts. Never
    // overlay the stale drag on that result, or submit a second render.
    const frame=this.player.last,caption='正在应用'+label+'…';
    this.preview=null;
    this.finishing=true;
    const timer=setTimeout(()=>{$('#statusInfo').textContent=caption;},180);
    try{return await this.commit(rows,label,revision);}
    finally{
      clearTimeout(timer);
      if($('#statusInfo').textContent===caption)$('#statusInfo').textContent='';
      this.finishing=false;
      this.guides.clearTarget();
      // Rejected, snapped back to the origin, or no player mount.
      if(!this.player.native||this.player.last===frame)this.render();
    }
  }
  selection(){
    const s=this.app.state,doc=s.document.values.entities;
    return {entries:roots(doc,s.selectedIds),box:bounds(this,doc,s.selectedIds)};
  }
  async arrange(action){
    const s=this.app.state;
    if(this.app.scenes.foreign||!s.selection||s.dimension!=='3d'||!this.player.last)return;
    if(this.app.review.active){this.app.toast('先结束回看，再调整场景。');return;}
    if((s.view.mode==='game'||s.view.solo.length)&&action==='surface'){
      this.app.op('view',{mode:s.view.mode==='game'?'scene':s.view.mode,solo:[]}).then(r=>{if(r)this.arrange(action);});return;
    }
    if(['floor','surface'].includes(action)&&!await this.instances.ready(s.document.values.entities,s.selectedIds))return;
    const {entries,box}=this.selection();
    if(!entries.length)return;
    try{
      const axis=['x','y','z'].indexOf(action);
      if(axis>=0){
        const primary=entries.find(r=>r.id===s.selection);
        if(!primary){this.app.toast('主对象随父级移动。请重新选择一个独立对象。',true);return;}
        this.commit(align(entries,primary.tr.origin,axis),'按主对象对齐 '+'XYZ'[axis],s.revision);
      }else if(action==='offset'){
        const panel=this.app.panels.roots.get('inspector');
        const values=[...panel.querySelectorAll('[data-offset]')].map(el=>el.valueAsNumber);
        if(values.length!==3||!values.every(Number.isFinite))throw Error('请输入有效的世界坐标偏移量。');
        this.commit(moveBy(entries,values),'整体偏移',s.revision);
      }else if(action==='floor'){
        this.commit(moveBy(entries,[0,-box.lo[1],0]),'底部对齐地面',s.revision);
      }else if(action==='surface'){
        if(this.placing){this.cancelPlace();return;}
        this.exitFlight();
        if(!this.player.native||this.player.playing||this.player.stopped)await this.player.operate('pause');
        this.placing={revision:s.revision,ids:s.selectedIds,entries,box};
        this.root.focus({preventScroll:true});
        this.root.classList.add('placing');
        $('#placeHint').textContent='选择另一件模型的表面放置　·　Esc 取消';
        $('#placeHint').hidden=false;
      }
    }catch(e){this.app.error(e);}
  }
  cancelPlace(repaint=true){
    this.placement.stop(repaint);
    this.placing=null;
    this.root.classList.remove('placing');
    $('#placeHint').hidden=true;
  }
  async place(point){
    const {ids,entries,box,revision}=this.placing;
    try{
      const hit=await this.pick(point,null,'scene',ids);
      if(hit.surface?.kind!=='mesh'){this.app.toast('没有拾取到模型表面。可选择另一个位置，Esc 取消。');return;}
      this.cancelPlace();
      const foot=[box.center[0],box.lo[1],box.center[2]];
      this.commit(moveBy(entries,sub(hit.surface.world,foot)),'贴放至 '+hit.id.slice(0,100),revision);
    }catch(e){this.cancelPlace();this.app.error(e);}
  }
  async marquee(d){
    const {width,height}=this.canvas;
    const [x,y]=d.start,[a,b]=[clamp(d.p[0],0,width),clamp(d.p[1],0,height)];
    if(!d.changed||Math.abs(x-a)<2||Math.abs(y-b)<2){
      const hit=await this.selectAt(d.start);
      if(hit.cell?.preview)return this.readCell(hit);
      if(hit.id&&(!d.subtract||this.app.state.selectedIds.includes(hit.id)))this.app.select(hit.id,true);
      return;
    }
    const hit=await this.pick(midpoint([x,y],[a,b]),[Math.min(x,a),Math.min(y,b),Math.abs(x-a),Math.abs(y-b)]);
    const s=this.app.state,objects=s.document.values.entities;
    const ids=new Set(s.selectedIds.filter(id=>Object.hasOwn(objects,id)));
    const contains=p=>p&&p[0]>=Math.min(x,a)&&p[0]<=Math.max(x,a)&&p[1]>=Math.min(y,b)&&p[1]<=Math.max(y,b);
    // Left-to-right catches centres. Reverse the stroke to include partly
    // intersected geometry. Both require visible pixels, or a visible light icon.
    const candidates=new Set(hit.coverage.map(c=>c.id));
    for(const lamp of this.guides.lamps)if(contains(lamp.p))candidates.add(lamp.id);
    if(s.view.colliders)for(const body of this.guides.bodyCenters)if(contains(body.p))candidates.add(body.id);
    const entities=this.player.last.entities;
    for(const id of candidates){
      if(!Object.hasOwn(objects,id)||!Object.hasOwn(entities,id))continue;
      if(a>x&&!contains(this.guides.lens.project(this.anchor(entities[id],pose(entities,id)))))continue;
      if(d.subtract)ids.delete(id);else ids.add(id);
    }
    if(ids.size>64){this.app.toast('框内超过 64 个对象。请缩小选区。',true);return;}
    this.app.selectMany([...ids]);
  }
  wheel(e){
    if(this.placement.active)return this.placement.wheel(e);
    if(!this.player.api||this.drag||this.pendingPick||this.finishing||this.overhead?.drag||this.placing||this.app.review?.marking)return;
    e.preventDefault();
    const cam=this.camera(),k=Math.exp(-clamp(e.deltaY*(e.deltaMode?20:1),-360,360)*.0018);
    if(cam.center){
      const c=this.canvas,p=mapPoint(c,e),point=lens(cam,c.width,c.height).unproject(p).slice(0,2);
      const zoom=clamp(cam.zoom*k,.02,80);
      this.update({center:add(point,mul(sub(cam.center,point),cam.zoom/zoom)),zoom});
    }else if(cam.ortho)this.update({...cam,height:clamp(cam.height/k,.01,cam.far*2)});
    else {
      const d=clamp(dist(cam.eye,cam.target)/k,cam.near*1.5,cam.far*.95);
      this.update({...cam,eye:sub(cam.target,mul(cameraBasis(cam).front,d))});
    }
    clearTimeout(this.wheelTimer);
    this.wheelTimer=setTimeout(()=>this.finishView(),145);
  }
  navigate(dx,dy){
    this.update(navigateCamera(this.camera(),this.drag.kind,dx,dy,this.canvas.width,this.canvas.height,this.guides.u));
  }
  canFly(){
    return this.app.state?.dimension==='3d'&&!this.root.hidden&&this.player.last&&
      !this.app.review?.marking&&!this.app.review?.compare.active&&!$('#modal').open&&!this.app.closed;
  }
  flightUI(){
    const active=!!this.flying;
    this.root.classList.toggle('flying',active);
    const button=$('[data-action="fly"]');
    if(button){
      button.classList.toggle('on',active);
      button.setAttribute('aria-pressed',String(active));
    }
    const hint=$('#flightHint');
    hint.hidden=!active;
    if(active)hint.textContent=flightHint(this.app.bindings);
  }
  toggleFlight(){
    if(this.flying){this.exitFlight();return;}
    if(this.drag||!this.canFly())return;
    this.keys.clear();
    this.flyTime=0;
    this.flying=true;
    this.root.focus({preventScroll:true});
    this.root.style.cursor='';
    this.flightUI();
  }
  clearFlight(){
    this.flying=false;
    this.keys.clear();
    this.root.style.cursor='';
    this.flightUI();
  }
  exitFlight(){
    if(!this.flying&&this.drag?.kind!=='fly')return;
    const id=this.drag?.pointer;
    this.drag=null;
    if(id!=null&&this.root.hasPointerCapture(id))this.root.releasePointerCapture(id);
    this.clearFlight();
    this.finishView();
  }
  fly(t){
    if(!this.flying&&this.drag?.kind!=='fly')return;
    if(!this.canFly()){this.exitFlight();return;}
    const keys=this.keys,b=this.app.bindings,k=key=>Number(keys.has(b['fly.'+key]));
    const dt=clamp(t-(this.flyTime||t),0,70)/1000;
    this.flyTime=t;
    if(!keys.size||!dt)return;
    const cam=this.camera(),l=cameraBasis(cam);
    const v=add(add(mul(l.front,k('forward')-k('back')),mul(l.right,k('right')-k('left'))),mul(unit(cam.up),k('up')-k('down')));
    if(!len(v))return;
    const fast=b['fly.boost']==='Shift'?keys.has('ShiftLeft')||keys.has('ShiftRight'):k('boost');
    const delta=mul(unit(v),dt*Math.max(1,dist(cam.eye,cam.target)*.45)*(fast?3:1));
    this.update({...cam,eye:add(cam.eye,delta),target:add(cam.target,delta)});
  }
  async begin(e){
    if(this.overhead?.drag||this.finishing)return;
    if(!e.isPrimary||this.drag||!this.player.last||this.app.review?.marking||e.target.closest('button'))return;
    this.pendingPick=null;
    if(this.placement.active)return this.placement.click(e);
    const b=this.app.bindings,button=captureKey(e);
    const plain=b['fly.boost']==='Shift'&&e.shiftKey?button?.replace('Shift+',''):button;
    const hold=b.holdFly&&(button===b.holdFly||plain===b.holdFly);
    if(this.flying){
      if(button!==b.look&&plain!==b.look)return;
    }else if(e.button===2&&!hold&&button!==b.pan&&button!==b.orbit)return;
    e.preventDefault();
    const s=this.app.state;
    this.root.focus({preventScroll:true});
    const p=mapPoint(this.canvas,e),l=this.guides.lens;
    if(!l)return;
    if(this.placing){if(e.button===0)this.place(p);return;}
    clearTimeout(this.wheelTimer);
    let kind='hit',handle,pending,surfaceHit;
    if(this.flying)kind='fly';
    else if(!l.flat&&hold)kind='fly';
    else if(!l.flat&&button===b.orbit)kind='orbit';
    else if(button===b.pan||e.button===0&&(this.keys.has(b.panKey)||s.tool==='hand'))kind='pan';
    else if(e.button===0&&inside(p,this.canvas)){
      if(!l.flat&&e.shiftKey&&!this.app.review.active&&!this.app.scenes.foreign){
        this.drag={kind:'marquee',start:p,p,subtract:e.ctrlKey,pointer:e.pointerId,revision:s.revision};
        this.root.setPointerCapture(e.pointerId);this.root.style.cursor='crosshair';return;
      }
      const guides=this.guides;
      handle=guides.hit(p);
      if(!handle){
        // Wheel or flight navigation may have queued a newer camera than
        // the overlay. Use the same camera as the pick request.
        const gripLens=s.tool==='moveXZ'?lens(this.camera(),this.canvas.width,this.canvas.height):null;
        let hit=this.selectAt(p);
        if(hit?.then){
          // A native hit test crosses a process boundary. Preserve the
          // pointer motion and release even if both precede the reply.
          this.root.setPointerCapture(e.pointerId);
          pending=this.pendingPick={pointer:e.pointerId};
          try{hit=await hit;}
          catch(error){if(this.pendingPick===pending)this.app.error(error);return;}
          finally{
            if(this.pendingPick===pending)this.pendingPick=null;
            else pending.cancelled=true;
          }
          if(pending.cancelled||this.app.state.revision!==s.revision)return;
        }
        const doc=s.document.values.entities;
        if(hit.cell?.preview)return this.readCell(hit);
        if(this.cell){this.cell=null;$('#viewCellSource').hidden=true;}
        if(s.tool==='moveXZ'&&!l.flat&&!this.app.scenes.foreign&&!this.app.review.active&&
           hit.id&&Object.hasOwn(doc,hit.id)&&(hit.surface?.kind==='mesh'||hit.p||hit.kind==='collider')){
          const group=grips(doc,s.selectedIds,hit.id);
          const ids=group?s.selectedIds:[hit.id];
          try{
            this.drag={...beginMove(this,hit,ids,p,gripLens),kind:s.tool,p,id:hit.id,revision:s.revision,
              selectAfter:!group,foot:bounds(this,doc,ids)?.lo[1]};
          }catch(error){this.app.error(error);return;}
        }else if(s.tool==='moveXZ'||this.app.scenes.foreign||!hit.id||!s.selectedIds.includes(hit.id)||!guides.pivot||!doc[hit.id]||this.app.review.active){
          this.hit=hit;this.app.select(hit.id);
          if(this.draft)this.finishView();
          return;
        }
        if(hit.id===s.selection)surfaceHit=hit;
        handle={index:s.tool==='rotate'?2:-1,dir:units[2]};
      }
      if(!this.drag){
        const id=s.selection,doc=s.document.values.entities;
        if(this.app.scenes.foreign||this.app.review.active||!doc[id])return;
        const entries=roots(doc,s.selectedIds);
        const center=s.selectedIds.length>1?bounds(this,doc,s.selectedIds).center:null;
        this.drag={kind:s.tool,p,handle,id,start:p,lens:l,initial:doc[id],entries,center,revision:s.revision,
          ...guides.pivot,surfaceHit};
      }
      if(!this.player.native||this.player.playing)this.player.operate('pause');
    }else return;
    if(kind!=='hit')this.drag={kind,p,start:p};
    this.drag.pointer=e.pointerId;
    if(!this.flying)this.flyTime=0;
    if(!pending)this.root.setPointerCapture(e.pointerId);
    this.root.style.cursor=kind==='hit'?'grabbing':kind==='fly'?'crosshair':'grab';
    if(pending?.move)this.move(pending.move);
    if(pending?.released)await this.end();
  }
  transform(e,p){
    const d=this.drag,{kind,initial,handle,entries,center,pivot,lens:l}=d;
    const v=sub(p,d.start),snap=this.app.state.view.snap||e.ctrlKey;
    if(kind==='moveXZ'){
      if(!inside(p,this.canvas))throw Error('已离开画面，等高拖动已取消。');
      const result=shift(d,p,snap);
      d.delta=result.delta;
      this.preview=result.items;
      this.render();
      const [x,,z]=d.delta;
      $('#statusInfo').textContent='等高拖动 · '+entries.length+' 项　ΔX '+num(x)+' m　ΔZ '+num(z)+' m　'+(snap?'吸附 0.25 m':'Ctrl 吸附')+'　Esc 取消';
      return;
    }
    const field=property[kind],base=initial[field],axis=handle.index,amount=(x,step)=>snap?Math.round(x/step)*step:x;
    let items;
    if(kind==='move'){
      items=moveBy(entries,handleMove(d,p,this.guides.u,snap));
    }else if(kind==='scale'){
      const k=axis===-1?(v[0]-v[1])/(100*this.guides.u):dot(v,unit(sub(handle.points[1],pivot)))/(76*this.guides.u);
      const ratio=Math.max(.01,amount(1+k,.1));
      items=stretch(entries,axis,ratio,center);
    }else{
      const diff=rad(amount(deg(handleAngle(d,p,this.guides.u)),15));
      items=l.flat?[{id:d.id,rotation:round([base[0],base[1],base[2]+deg(diff)])}]:turn(entries,handle.dir,diff,center);
    }
    this.preview=items;
    this.render();
    $('#statusInfo').textContent=names[kind]+'  '+(center?entries.length+' 个根对象':items[0][field].map(num).join('   '));
  }
  move(e){
    if(this.finishing)return;
    if(this.pendingPick?.pointer===e.pointerId&&!this.pendingPick.released){
      this.pendingPick.move=e;return;
    }
    if(this.placement.active)return this.placement.hover(e);
    if(!this.player.last||this.app.review?.marking||this.placing)return;
    const d=this.drag,p=mapPoint(this.canvas,e);
    if(!d){
      if(this.flying)return;
      const handle=this.guides.hit(p),index=handle?.index;
      if(index!==this.guides.hover){this.guides.hover=index;this.guides.draw();}
      this.root.style.cursor=['hand','moveXZ'].includes(this.app.state.tool)||handle?'grab':'default';
      return;
    }
    if(!d.changed&&dist(d.start,p)<2*this.guides.u)return;
    d.changed=true;
    try{
      if(property[d.kind])this.transform(e,p);
      else if(d.kind==='marquee'){d.p=p;this.guides.draw();}
      else this.navigate(...sub(p,d.p));
    }catch(error){this.end(true);this.app.error(error);return;}
    d.p=p;
  }
  async pickThroughHandle(d){
    // A stationary press on a transform handle should still identify the
    // surface underneath it. Never replace or expand the selection here.
    const pending=this.pendingPick={};
    try{
      const hit=await this.pick(d.start);
      if(this.pendingPick===pending&&d.revision===this.app.state.revision&&hit.id===d.id&&hit.surface?.kind==='mesh'){
        this.hit=hit;
        this.app.panels.refreshSurface();
      }
    }catch(error){if(this.pendingPick===pending)this.app.error(error);}
    finally{if(this.pendingPick===pending)this.pendingPick=null;}
  }
  async end(cancel=false){
    if(this.pendingPick){
      if(cancel)this.pendingPick=null;
      else this.pendingPick.released=true;
    }
    const d=this.drag;
    if(cancel||(!this.flying&&d?.kind==='fly'))this.keys.clear();
    if(!d)return;
    this.drag=null;
    this.root.style.cursor='';
    $('#statusInfo').textContent='';
    if(d.kind==='marquee'){
      this.guides.draw();
      if(!cancel&&this.app.state.revision===d.revision)await this.marquee(d);
    }else if(property[d.kind]){
      const change=this.preview;
      if(change&&!cancel){
        const result=await this.commitPreview(change,names[d.kind]+' · '+(d.entries.length>1?d.entries.length+' 个对象':d.id.slice(0,100)),d.revision);
        if(d.selectAfter&&result&&this.app.state.revision===d.revision+1)await this.app.select(d.id);
      }else if(change){
        this.preview=null;
        this.guides.clearTarget();
        this.render();
      }else if(!cancel&&this.app.state.revision===d.revision&&(d.kind==='moveXZ'||d.surfaceHit)){
        this.hit=d.surfaceHit||d.hit;
        if(d.kind==='moveXZ'&&(d.id!==this.app.state.selection||this.app.state.selectedIds.length>1))
          await this.app.select(d.id);
        else this.app.panels.refreshSurface();
      }else if(!cancel&&!d.changed&&d.initial?.mesh&&this.app.state.revision===d.revision){
        await this.pickThroughHandle(d);
      }
      if(this.draft)this.finishView();
    }else if(cancel){this.draft=null;this.render();}
    else await this.finishView();
  }
  key(e){
    if(locked(e))return;
    if(this.placement.active&&this.placement.key(e))return;
    const b=this.app.bindings,code=e.code,up=e.type==='keyup';
    const consume=()=>{e.preventDefault();e.stopPropagation();};
    if(up){
      // A modifier can change between keydown and keyup.
      if(this.keys.delete(code)){
        consume();
        if(this.flying&&!this.drag)this.finishView();
      }
      return;
    }
    if(this.flying||this.drag?.kind==='fly'){
      if(code==='Escape'||captureKey(e)===b.fly){
        consume();
        if(!e.repeat)this.exitFlight();
        return;
      }
      if(e.ctrlKey||e.metaKey||e.altKey)return;
      const boost=b['fly.boost']==='Shift'&&/^Shift(Left|Right)$/.test(code);
      if(boost||['forward','back','left','right','up','down','boost'].some(k=>code===b['fly.'+k])){
        consume();
        if(!e.repeat)this.keys.add(code);
        return;
      }
      // Unmapped letters must not switch tools underneath the camera.
      if(!/^F[5-8]$/.test(code))consume();
    }else if(code==='Escape'&&this.placing){consume();this.cancelPlace();}
    else if(code==='Escape'&&(this.drag||this.pendingPick)){consume();this.end(true);}
    else if(code==='Escape'&&this.app.state.view.solo.length){consume();this.solo();}
    else if(code===b.panKey&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey&&
      !(code==='Space'&&this.app.review?.active)&&!this.app.review?.marking){
      consume();if(!e.repeat)this.keys.add(code);
    }
  }
  bind(){
    const root=this.root;
    const interrupt=()=>{
      this.overhead?.cancel();
      this.cancelPlace();
      if(this.flying||this.drag?.kind==='fly')this.exitFlight();
      else this.end(true);
    };
    root.addEventListener('pointerdown',e=>this.begin(e));
    root.addEventListener('pointermove',e=>this.move(e));
    root.addEventListener('pointerup',()=>this.end());
    root.addEventListener('pointercancel',interrupt);
    root.addEventListener('lostpointercapture',e=>{if(this.drag?.pointer===e.pointerId)interrupt();});
    root.addEventListener('contextmenu',e=>e.preventDefault());
    root.addEventListener('wheel',e=>this.wheel(e),{passive:false});
    root.addEventListener('dblclick',e=>{if(!this.flying&&!this.app.review?.marking&&e.button===0&&!e.altKey&&!e.shiftKey&&!e.ctrlKey)this.focus();});
    root.addEventListener('blur',interrupt);
    window.addEventListener('blur',interrupt);
    document.addEventListener('visibilitychange',()=>{if(document.hidden)interrupt();});
    for(const type of ['keydown','keyup'])root.addEventListener(type,e=>this.key(e));
  }
  options(anchor){
    const {app}=this,s=app.state,v=s.view,flat=s.dimension==='2d';
    const toggle=(key,title,shortcut)=>[title,()=>app.op('view',{[key]:!v[key]}),v[key]?'visible':'invisible',shortcut];
    const hint=id=>formatKey(app.bindings[id]);
    const rows=[['聚焦选择',()=>this.focus(),'focus',hint('focus')],['回到场景初始视角',()=>this.setCamera({}),'reset'],
      ['匹配当前玩家镜头',()=>this.setCamera(this.player.last['camera'+s.dimension]),'game'],
      ['将观察镜头应用到场景…',()=>this.apply(),'camera'],null,
      toggle('axes','参考轴'),toggle('grid','网格',hint('grid')),toggle('frustum',flat?'玩家画面边界':'玩家相机视锥'),
      toggle('colliders','碰撞体'),toggle('snap','吸附','Ctrl')];
    if(!flat)rows.splice(1,0,[this.camera().ortho?'切换透视':'切换正交',()=>this.projection(),'cube',hint('projection')],
      toggle('topMap','俯视小图'),
      ['正视图 · XY',()=>this.standard('front'),'axis'],['俯视图 · XZ',()=>this.standard('top'),'axis'],
      ['右视图 · YZ',()=>this.standard('right'),'axis'],toggle('lightIcons','显示未选中的灯光与探针图标'),
      [v.solo.length?'退出隔离':'隔离所选对象',()=>this.solo(),'layers']);
    const layers=[...new Set(Object.values(this.player.last.entities).filter(e=>e.sprite).map(e=>e.sprite.layer))].sort((a,b)=>b-a);
    if(layers.length)rows.push(null,['精灵图层…',()=>this.layers(layers),'layers']);
    rows.push(['镜头书签…',()=>this.bookmarks(),'bookmark']);
    app.pop(rows,anchor);
  }
  layers(layers){
    const hidden=new Set(this.app.state.view.hiddenLayers);
    this.app.modal('精灵图层',layers.map(layer=>`<label class="layer-row"><input type="checkbox" value="${layer}" ${hidden.has(layer)?'':'checked'}> 图层 ${layer}<span class="muted push clip">${esc(Object.values(this.player.last.entities).filter(e=>e.sprite?.layer===layer).map(e=>e.id).join('、'))}</span></label>`).join('')+'<p class="hint">仅影响场景视口。游戏画面保持原样。</p>',btn('dismiss','','完成','完成','primary'));
    $('#modal .dialog-body').onchange=e=>{
      const n=+e.target.value;
      if(e.target.checked)hidden.delete(n);else hidden.add(n);
      this.app.op('view',{hiddenLayers:[...hidden]});
    };
  }
  apply(){
    const app=this.app;
    app.modal('应用观察镜头','将当前视角写入场景草稿。脚本在运行时仍可能接管镜头。可用 Ctrl + Z 撤销。',
      btn('dismiss','','取消','取消')+btn('confirm','','应用到草稿','应用到草稿','primary'));
    $('#modal [data-action="confirm"]').onclick=async()=>{$('#modal').close();await this.finishView();app.op('applyCamera');};
  }
  bookmarks(){
    const {app}=this,s=app.state;
    app.modal('镜头书签',`<div class="file-input"><input id="bookmarkName" placeholder="命名当前视角" maxlength="60" aria-label="书签名称">${btn('saveView','bookmark','保存当前视角','保存','primary')}</div><div id="bookmarkList">${s.bookmarks.map((b,i)=>`<div class="layer-row"><button class="bookmark clip" data-go="${i}">${esc(b.name)}</button>${btn('removeView:'+i,'close','移除书签','','push')}</div>`).join('')}</div><p class="hint">书签跟随本机工程副本。想改变玩家视角，请使用「应用到场景」。</p>`);
    const field=$('#bookmarkName');
    field.focus();
    field.onkeydown=e=>{if(!e.isComposing&&e.key==='Enter'){e.preventDefault();$('#modal [data-action="saveView"]').click();}};
    $('#modal [data-action="saveView"]').onclick=async()=>{
      if(await app.op('bookmark',{name:field.value,camera:this.camera()}))this.bookmarks();
    };
    $('#bookmarkList').onclick=async e=>{
      const go=e.target.closest('[data-go]'),remove=e.target.closest('[data-action]');
      if(go){$('#modal').close();this.setCamera(s.bookmarks[+go.dataset.go].camera);}
      if(remove){await app.op('bookmark',{name:s.bookmarks[+remove.dataset.action.split(':')[1]].name,remove:true});this.bookmarks();}
    };
  }
}
