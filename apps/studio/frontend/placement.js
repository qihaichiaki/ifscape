// Visual additions live solely in the observer until the gesture commits.
// Every hit is sampled without the ghosts, including earlier brush stamps.
import {$,uid,num,clamp} from './ui.js';
import {mapPoint} from './player.js';
import {add,sub,mul,pose,rotation,angles,mm,round,boxCorners} from './geometry.js';
import {bounds,intersect} from './staging.js';

const origin=[0,0,0],up=[0,1,0];
export const liftOf=entry=>entry.visual.mesh||entry.visual.probe||entry.members||!entry.visual.light?0:entry.visual.light.cone?3:1.8;
const inside=([x,y],canvas)=>x>=0&&y>=0&&x<canvas.width&&y<canvas.height;

export function visual(entry,heading=0,ratio=1){
  const base=entry.visual,rotation0=base.rotation||origin;
  const turn=heading?angles(mm(rotation([0,heading,0]),rotation(rotation0))):rotation0;
  return {...base,position:origin,rotation:turn,scale:round(mul(base.scale||[1,1,1],ratio))};
}

export function visualGroup(entry,root){
  return [root,...(entry.members||[]).map(part=>({
    position:origin,rotation:origin,scale:[1,1,1],...part,id:root.id+part.id,parent:root.id+part.parent
  }))];
}

export function groupBounds(scene,rows){
  const objects=Object.fromEntries(rows.map(row=>[row.id,row]));
  const meshes=rows.filter(row=>row.mesh);
  return bounds(scene,objects,(meshes.length?meshes:rows).map(row=>row.id));
}

export class Placement{
  constructor(scene){
    this.scene=scene;
    this.app=scene.app;
    this.hint=$('#placeHint');
  }
  begin(entry,{id='',heading=0,ratio=1,lift=liftOf(entry)}={},dragging=false){
    const {scene,app}=this,{state:s,player}=app;
    if(!player.api||!player.last||scene.drag||s.dimension!=='3d')return;
    if(app.review.active){app.toast('请先结束回看，再放置对象。');return;}
    if(s.view.mode==='game'){app.toast('请拖到场景或并排视口，或单击打开资源。');return;}
    if(s.content!==player.content||player.last.scene!==s.editorScene){
      app.toast('请先返回当前草稿的开局场景。',true);return;
    }
    scene.cancelPlace();
    scene.exitFlight();
    if(player.native){
      if(player.playing||player.stopped)player.operate('pause').catch(error=>{this.stop();app.error(error);});
    }else player.operate('pause');
    this.active={entry,id,heading,ratio,lift,dragging,prefix:uid(),repeated:[],revision:s.revision};
    scene.root.focus({preventScroll:true});
    scene.root.classList.add('placing');
    scene.root.style.cursor='';
    this.hint.hidden=false;
    this.status();
    scene.guides.draw();
    return true;
  }
  stop(repaint=true){
    cancelAnimationFrame(this.raf);
    if(!this.active)return;
    this.active=this.current=this.cursor=null;
    this.scene.root.classList.remove('placing');
    this.hint.hidden=true;
    $('#statusInfo').textContent='';
    if(repaint)this.scene.render();
  }
  get rows(){
    if(!this.active)return;
    const rows=[],append=row=>{
      for(const part of visualGroup(this.active.entry,row.ghost)){
        if(rows.length===64)break;
        delete part.parentNodeFrame;
        rows.push(part);
      }
    };
    if(this.current)append(this.current);
    for(const row of this.active.repeated){
      if(rows.length===64)break;
      append(row);
    }
    return rows.length?rows:null;
  }
  async sample(event){
    const {scene}=this,l=scene.guides.lens,point=mapPoint(scene.canvas,event);
    if(!inside(point,scene.canvas)||!l||l.flat)return;
    const active=this.active,hit=event.altKey?null:await scene.pick(point);
    if(active!==this.active)return;
    let target,site='地面';
    if(hit?.surface?.kind==='mesh'){
      target=hit.surface.world.slice();
      site=hit.id;
    }else{
      target=intersect(l,point,origin,up);
      if(!target&&scene.camera().ortho){
        target=l.unproject(point,l.depth(scene.camera().target));
        site='视图平面';
      }
      if(!target||!l.project(target))return;
    }
    if(scene.app.state.view.snap||event.ctrlKey){
      for(const i of [0,2])target[i]=Math.round(target[i]*4)/4;
    }
    return this.at(target,site);
  }
  at(target,site){
    const {scene}=this;
    const a=this.active,{entry,ratio,heading}=a;
    const item=visual(entry,heading,ratio),id=a.prefix+'-'+a.repeated.length;
    const box=groupBounds(scene,visualGroup(entry,{id,...item}));
    const foot=[box.center[0],box.lo[1],box.center[2]];
    const position=round(sub(add(target,[0,a.lift,0]),foot));
    const ghost={id,...item,position};
    const change={source:entry.source,position};
    if(entry.opening)change.motion=entry.opening;
    if(!a.repeated.length&&a.id)change.id=a.id;
    if(heading)change.rotation=ghost.rotation;
    if(ratio!==1)change[entry.kind==='collider'?'size':'scale']=ghost.scale;
    return {ghost,change,target,box,site};
  }
  origin(){
    this.active.repeated.push(this.at(origin,'原点'));
    this.commit();
  }
  status(){
    const {entry,heading,ratio,lift,repeated,dragging}=this.active,n=repeated.length;
    const site=this.current?.site;
    this.hint.textContent=(dragging?'松开放置':n?'已放 '+n+' 项 · 单击再放并提交 · Enter 仅提交现有项':'单击放置 · Shift 单击连续放置')+
      '　·　滚轮旋转 · Shift 滚轮缩放 · Alt 忽略模型 · Esc 取消';
    $('#statusInfo').textContent=[entry.label,entry.opening?.animation,site?'落在 '+site:'请指向模型或地面',heading+'°',num(ratio)+'×',
      lift?'抬高 '+num(lift):'',this.current?.box.approximate&&entry.visual.mesh?'按原点放置':'',
      (1+(entry.memberCount||0))*(n+!!this.current)>64?'预览最多显示 64 个节点':''].filter(Boolean).join('  ·  ');
  }
  async paint(event,draw=true){
    cancelAnimationFrame(this.raf);
    if(!this.active)return;
    try{
      this.cursor=event;
      const previous=this.current,active=this.active,next=await this.sample(event);
      if(this.active!==active||this.cursor!==event)return false;
      this.current=next;
      this.status();
      if((draw||!this.current)&&(previous||this.current))this.scene.render();
      return !!this.current;
    }catch(error){
      this.stop();this.app.error(error);return false;
    }
  }
  hover(event){
    if(this.active.locked)return;
    this.active.hover=event;
    if(this.active.painting)return;
    cancelAnimationFrame(this.raf);
    const active=this.active;
    this.raf=requestAnimationFrame(async()=>{
      active.painting=true;
      while(this.active===active&&active.hover&&!active.locked){
        const current=active.hover;
        active.hover=null;
        await this.paint(current);
      }
      active.painting=false;
    });
  }
  wheel(e){
    e.preventDefault();
    const a=this.active,dir=Math.sign(e.deltaY);
    if(e.shiftKey)a.ratio=clamp(a.ratio*1.1**-dir,.01,1000);
    else a.heading=(a.heading-dir*15+360)%360;
    this.paint(e);
  }
  async click(e){
    e.preventDefault();
    if(e.button===2){this.stop();return;}
    if(e.button!==0)return;
    const a=this.active;
    if(a.locked)return;
    a.locked=true;a.hover=null;
    // Do not enqueue a last ghost behind the final pick. The ensuing
    // compose mounts a different draft, so that draw would already be stale.
    const painted=await this.paint(e,false);
    if(this.active!==a)return;
    a.locked=false;
    if(!painted){
      if(a.dragging)this.stop();
      else if(this.active)this.app.toast('此处没有可放置的表面。请指向可见模型或地面。');
      return;
    }
    a.repeated.push(this.current);
    this.current=null;
    if(a.dragging||!e.shiftKey||a.repeated.length===64)this.commit();
    else {this.status();this.scene.render();}
  }
  key(e){
    if(e.type!=='keydown')return false;
    const a=this.active;
    if(a.repeated.length&&(e.ctrlKey||e.metaKey)&&['KeyS','KeyD'].includes(e.code))
      this.app.toast('请按 Enter 提交连续布景，或按 Esc 取消。');
    else if(e.key==='Escape')this.stop();
    else if(e.key==='Enter'&&a.repeated.length)this.commit();
    else if(e.key==='Backspace'||(e.ctrlKey||e.metaKey)&&e.code==='KeyZ'){
      if(a.repeated.length){
        a.repeated.pop();
        if(this.cursor)this.paint(this.cursor);
        this.scene.render();this.status();
      }
    }else{
      if(/^F[5-8]$/.test(e.code))this.stop();
      return false;
    }
    e.preventDefault();e.stopPropagation();
    return true;
  }
  async commit(){
    const {app}=this,{revision,repeated,entry}=this.active;
    this.stop(false);
    const add=repeated.map(v=>v.change);
    const result=await app.op('compose',{add,label:('放置 '+entry.label+' × '+add.length).slice(0,240)},revision);
    if(!result)this.scene.render();
    if(result&&!app.player.failure){
      app.docks.show('inspector');
      if(entry.kind==='collider'){
        if(!result.view.colliders)await app.op('view',{colliders:true},result.revision);
        app.toast('已放置 '+add.length+' 个'+entry.label+' · 在检查器调整形状与尺寸。');
        return;
      }
      app.toast(add.length===1?'已放置 '+result.created[0]:'已放置 '+add.length+' 项，可整体撤销。');
    }
  }
  guide(g){
    const ink='#8aecd5';
    for(const row of this.active.repeated)g.dot(g.lens.project(row.target),3,ink);
    if(!this.current)return;
    const {target,box,ghost}=this.current,{position}=ghost;
    if(ghost.probe||ghost.light)g.volume(pose({[ghost.id]:ghost},ghost.id),ghost);
    if(ghost.mesh||this.active.entry.members?.length){
      if(!box.approximate)g.box(boxCorners([box.lo,box.hi]).map(p=>add(p,position)),ink+'bf',1.2);
    }else{
      g.line(target,position,'#ffde9b',1.3);
      g.dot(g.lens.project(position),8,ghost.probe?'#75c7ff':'#ffde9b');
    }
    g.dot(g.lens.project(target),5,'#183134',ink);
  }
}
