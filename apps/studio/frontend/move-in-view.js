// One pixel gesture, shared by direct manipulation and moveInView. The
// camera, picked point and source transforms stay fixed for the entire drag.
import {add,sub,lens,pose,units} from './geometry.js';
import {roots,intersect,edits,moveBy} from './staging.js';
import {checkFrame} from './sequence-data.js';

export function invalid(message,code='invalid_move'){
  const error=Error(message);error.info={code};throw error;
}

export function grips(doc,ids,key){
  for(let id=key;id&&Object.hasOwn(doc,id);id=doc[id].parent)if(ids.includes(id))return true;
  return false;
}

export function moveRoots(scene,ids){
  const doc=scene.app.state.document.values.entities;
  if(!Array.isArray(ids)||!ids.length||ids.length>64||new Set(ids).size!==ids.length||
     ids.some(id=>typeof id!=='string'||!Object.hasOwn(doc,id)))
    invalid('请指定当前源场景中 1 到 64 个不重复的对象。分区对象需打开源场景。','wrong_selection');
  return roots(doc,ids);
}

export function beginMove(scene,hit,ids,start,l){
  const entries=moveRoots(scene,ids),doc=scene.app.state.document.values.entities;
  if(!grips(doc,ids,hit.id))invalid('起点未命中指定对象或其子级。','wrong_selection');
  const anchor=hit.surface?.world||hit.center||pose(scene.player.last.entities,hit.id).origin;
  return {start,lens:l,anchor,grip:l.project(anchor),entries,ids,hit};
}

export function offsetXZ(entries,x,z,snap=false,axis=''){
  const delta=[axis==='z'?0:x,0,axis==='x'?0:z];
  if(snap)for(const i of [0,2])delta[i]=Math.round(delta[i]*4)/4;
  const items=moveBy(entries,delta,true);
  if(items.some(row=>!row.position.every(Number.isFinite)))invalid('水平偏移超出有效范围。');
  return {delta,items};
}

export function shift(move,to,snap){
  const {start,lens:l,anchor,grip,entries}=move;
  // Pick samples lie at pixel centres, not necessarily at the precise
  // cursor. Apply screen displacement so the first frame never jumps.
  const p=grip&&add(grip,sub(to,start)),up=units[1];
  const point=p&&intersect(l,grip,anchor,up)&&intersect(l,p,anchor,up);
  if(!point||!l.project(point))
    invalid('视线接近地平线或超出镜头范围。请下俯镜头或改用轴向移动。','unstable_plane');
  const [dx,,dz]=sub(point,anchor);
  const {delta,items}=offsetXZ(entries,dx,dz,snap);
  const destination=add(anchor,delta),pixel=l.project(destination);
  if(!pixel||!pixel.every(Number.isFinite))invalid('目标超出镜头范围。','unstable_plane');
  return {delta,destination,pixel,items};
}

export function checkStaging(scene,args){
  const {app,player}=scene,s=app.state;
  checkFrame(app,args);
  if(s.dimension!=='3d'||s.editorScene!==player.last.scene||app.scenes.foreign)
    invalid('请打开当前三维场景的源文件。','wrong_scene');
  if(app.review.active||scene.placing||scene.placement.active||scene.flying||scene.drag||
     scene.pendingPick||scene.preview||scene.draft||scene.finishing||scene.overhead?.drag)
    invalid('请先完成当前编辑或结束回看。','viewport_busy');
}

export async function sampleMove(scene,args){
  const {app,player,canvas}=scene,{state:s}=app;
  const {from,to,ids,snap=false,view='scene'}=args;
  const keys=['from','to','ids','snap','view','scene','ticks','generation'];
  const inside=p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)&&
    p[0]>=0&&p[0]<canvas.width&&p[1]>=0&&p[1]<canvas.height;
  if(Object.keys(args).some(k=>!keys.includes(k))||!inside(from)||!inside(to)||
     typeof snap!=='boolean'||!['scene','game'].includes(view))
    invalid('请指定 from、to 两组设计像素坐标。view 为 scene 或 game，snap 为布尔值。');
  checkStaging(scene,args);
  const frame=player.last,camera=view==='game'?frame.camera3d:scene.camera();
  const hit=await scene.pick(from,null,view);
  checkStaging(scene,args);
  if(frame!==player.last||app.state.revision!==s.revision)invalid('现场已变化，请重新取样。','stale_revision');
  if(!hit.id||hit.surface?.kind!=='mesh')invalid('起点未拾取到可见的模型表面。','no_surface');
  const move=beginMove(scene,hit,ids===undefined?[hit.id]:ids,from,lens(camera,canvas.width,canvas.height));
  const {items,...result}=shift(move,to,snap);
  return {scene:frame.scene,generation:frame.generation,ticks:player.ticks,frame:frame.frame,
    view,hit:hit.id,anchor:move.anchor,roots:items.map(row=>row.id),...result,
    changes:edits(items,s.document.values.entities)};
}
