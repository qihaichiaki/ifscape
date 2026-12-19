// A motion study is measured in simulation ticks, never browser frames.
// The same data feeds the editor's plot and the compact Studio operation.
import {dist} from './geometry.js';

export const hz=60,windowLimit=600;
export const defaults={animation:'',time:0,speed:1,loop:true,blendAnimation:'',blendTime:0,
  blendSpeed:1,blendLoop:true,blendWeight:0,fadeSeconds:0};

export const motionFields=mesh=>Object.fromEntries(Object.keys(defaults).map(k=>[k,mesh[k]??defaults[k]]));

// A root is supplied for each frame of a moving actor. Reach is horizontal
// distance from that actor, while speed is measured in world space.
export function measure(samples,roots,start){
  const root=i=>Array.isArray(roots[0])?roots[i]:roots;
  const values=samples.map((points,i)=>{
    const origin=root(i),previous=samples[i-1];
    return {
      tick:start+i,
      speed:points.map((p,k)=>previous?dist(p,previous[k])*hz:null),
      reach:points.map(p=>Math.hypot(p[0]-origin[0],p[2]-origin[2])),
      span:points.length===2?dist(points[0],points[1]):null
    };
  });
  const peaks=key=>samples[0].map((_,k)=>{
    let best=null;
    for(const row of values){
      const value=row[key][k];
      if(value!==null&&(!best||value>best.value))best={tick:row.tick,value};
    }
    return best;
  });
  return {values,peaks:{speed:peaks('speed'),reach:peaks('reach')}};
}

export function motionError(message,code='invalid_motion'){
  const e=Error(message);e.info={code};throw e;
}

export function sample(api,target,query){
  const {model,id}=target;
  const source=model?{isolated:true,additions:[{id:'subject',mesh:{model}}]}:{};
  const r=api.control({op:'observe',onlyMotion:true,...source,motion:{...query,id:model?'subject':id}});
  if(!r.ok)motionError(r.errors?.join(' ')||'无法读取动作。');
  return r;
}

export function targetFor(app,a){
  if(a.id!==undefined&&a.model!==undefined)motionError('请指定现场对象 id 或模型资源 model。');
  if(a.model!==undefined){
    if(!app.state.assets.some(f=>['glb','gltf'].includes(f.type)&&f.path===a.model))
      motionError('找不到已载入的 glTF 资源。','missing_model');
    return {model:a.model};
  }
  const id=a.id??app.state.selection;
  if(typeof id!=='string'||!id)motionError('请提供对象 id 或先选择带模型的对象。');
  return {id};
}

export function requireKeys(obj,allowed){
  if(!obj||typeof obj!=='object'||Array.isArray(obj))motionError('需要一组参数。');
  for(const k of Object.keys(obj))if(!allowed.includes(k))motionError('未知动作参数 '+k);
}

export function validateSockets(sockets){
  if(!Array.isArray(sockets)||sockets.length>2)motionError('请提供一到两个挂点。');
  for(const socket of sockets){
    requireKeys(socket,['node','offset']);
    if(typeof socket.node!=='string'||!socket.node)motionError('挂点需要节点名 node。');
    const p=socket.offset;
    if(p!==undefined&&(!Array.isArray(p)||p.length!==3||!p.every(Number.isFinite)))
      motionError('挂点偏移需要 [x,y,z]。');
  }
}

export function inspectMotion(app,a){
  requireKeys(a,['id','model','scene','ticks','settings','tick','nodes','skeleton','sockets','range','samples']);
  const target=targetFor(app,a),{player}=app;
  if(!player.api||!player.last)motionError('游戏正在载入。','no_viewport');
  if(player.playing||app.review.playing)motionError('请先暂停并确认需要测量的画面。','viewport_busy');
  if(a.scene!==undefined&&a.scene!==player.last.scene)motionError('当前运行场景已切换。','wrong_scene');
  if(a.ticks!==undefined&&a.ticks!==player.ticks)motionError('当前现场时刻已变化。','wrong_tick');
  const {settings,tick=0,nodes=false,skeleton=false,sockets=[],range,samples=false}=a;
  if(![nodes,skeleton,samples].every(x=>typeof x==='boolean'))motionError('nodes、skeleton 和 samples 需要布尔值。');
  validateSockets(sockets);
  if(range!==undefined)requireKeys(range,['start','end']);
  if(samples&&!range)motionError('输出采样序列需要指定 range。');
  if(settings!==undefined)requireKeys(settings,Object.keys(defaults));
  const r=sample(player.api,target,{settings,tick,info:true,skeleton,sockets,range});
  const {samples:rows,nodes:tree,...data}=r.motion;
  const out={...target,scene:player.last.scene,ticks:player.ticks,frame:r.frame,generation:r.generation,
    space:target.model?'model':'frozen-world',hz,...data,nodeCount:tree.length};
  if(nodes||skeleton)out.nodes=tree;
  if(sockets.length)out.sockets=sockets;
  if(rows){
    const {peaks}=measure(rows,data.origin,range.start);
    out.range=range;out.peaks=peaks;
    if(samples)out.samples=rows;
  }
  return out;
}
