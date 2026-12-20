// All focus measurements are axial depths in metres, measured on the
// paused live pose. The sequence sampler still owns camera interpolation.
import {dot,sub,cameraBasis,lens,dist} from './geometry.js';
import {sample as motion} from './motion-data.js';
import {sample,checkFrame,checkSample,initial,viewExtras} from './sequence-data.js';

function invalid(message,code='invalid_focus'){
  const error=Error(message);error.info={code};throw error;
}

const vector=(p,n)=>Array.isArray(p)&&p.length===n&&p.every(Number.isFinite);

export function focusDepth(camera,world){
  const d=dot(cameraBasis(camera).front,sub(world,camera.eye));
  if(!(d>0&&d<=1e6))invalid('对焦点位于镜头后方或超出有效范围。','focus_out_of_range');
  return d;
}

export async function locate(player,id,node){
  if(typeof id!=='string'||!Object.hasOwn(player.last.entities,id))
    invalid('当前画面里找不到该对象。','missing_subject');
  const entity=player.last.entities[id];
  if(!node)return entity.worldPosition;
  if(!entity.mesh?.model||entity.mesh.model.startsWith('@'))
    invalid('请先选择带有命名节点的 glTF 模型。','missing_rig');
  const result=await motion(player.api,{id},{sockets:[{node}]});
  checkSample(player,result);
  return result.motion.points[0];
}

export function surface(pick){
  if(!pick?.surface?.world)invalid('请点选画面里的模型表面。','missing_surface');
  return {world:pick.surface.world,id:pick.id};
}

export async function focusTrack(api,base,keys,world){
  const cameras=keys.filter(k=>k.camera3d);
  if(!cameras.length)invalid('请先添加镜头键。');
  const track=[];
  for(let i=0;i<cameras.length;i+=64){
    const times=cameras.slice(i,i+64).map(k=>k.at);
    const {samples}=(await sample(api,{...base,keys,cameraOnly:true,times})).sequence;
    samples.forEach(({camera3d,cutFrom},j)=>{
      const at=times[j];
      try{
        const row={at,focus:focusDepth(camera3d,world)};
        if(cutFrom)row.cutFrom={focus:focusDepth(cutFrom,world)};
        track.push(row);
      }
      catch{invalid('第 '+at+' 秒的镜头无法对准此处。请先调整机位。','focus_out_of_range');}
    });
  }
  return track;
}

export async function bakeFocus(api,base,seq,world){
  const {current}=seq,track=await focusTrack(api,base,seq.keys,world);
  if(seq.current!==current)invalid("镜头键已变化，请重新取样。");
  let i=0;
  const keys=seq.keys.map(key=>{
    if(!key.camera3d)return key;
    const {focus,cutFrom}=track[i++];
    return {...key,camera3d:{...key.camera3d,focus},...(cutFrom?{cutFrom:{...key.cutFrom,...cutFrom}}:{})};
  });
  return ()=>seq.change(keys,seq.at);
}

// CLI: return just the proposed scalar / key depths and marker coordinates.
// No document, clock or selection mutation, even on an invalid subject.
export async function readFocus(app,args){
  checkFrame(app,args);
  const {player:p,state:s}=app;
  const allowed=['scene','generation','ticks','id','node','point','world','view','keys','at','basis','sequenceClock','side','previewCells','clearFog'];
  if(s.dimension!=='3d'||Object.keys(args).some(k=>!allowed.includes(k)))invalid('请检查三维镜头和请求字段。');
  const {keys,basis,at,id,node,point,sequenceClock=false}=args,view=args.view??'scene';
  if(Object.hasOwn(args,'view')&&keys||!['game','scene','source'].includes(view)||
     typeof sequenceClock!=='boolean'||sequenceClock&&!(keys&&point)||
     !keys&&('basis' in args||'at' in args||'side' in args)||'at' in args&&(!Number.isFinite(at)||Math.abs(at)>86400))
    invalid('请选择视图，或指定序列键及需要采样的时刻。');
  const {width,height}=s.document.files['game.json'];
  if(['point','world','id'].filter(k=>k in args).length!==1||
     'node' in args&&(!id||typeof node!=='string'||!node||node.length>1024)||
     'world' in args&&!vector(args.world,3)||'point' in args&&(!vector(point,2)||
       point[0]<0||point[1]<0||point[0]>=width||point[1]>=height))
    invalid('请提供模型像素、世界点或对象 ID，可为对象指定挂点。');
  let camera,base,request;
  const extras=viewExtras(p.observer,args,!!point&&view==='scene');
  if(keys){
    base=initial(app,basis);
    const sequence={...base,keys,at:at??keys[0].at,side:args.side};
    const result=await sample(p.api,sequence);
    checkSample(p,result);
    camera=result.sequence.camera3d;
    request={op:'observe',sequence,sequenceClock,hidden:s.view.mode==='game'?[]:p.observer.hidden()};
  }else{
    if(view==='source'&&p.last.scene!==s.editorScene)invalid('请先打开现场源文件。','wrong_scene');
    camera=view==='game'?p.last.camera3d:view==='source'?s.document.values.camera3d:p.observer.camera();
    request={op:'observe',camera3d:camera,hidden:view==='scene'?p.observer.hidden():[]};
  }
  let subject=args.world?{world:args.world}:null;
  if(point){
    const reply=await p.observe({...request,point,...extras});
    if(!reply.ok)invalid(reply.errors?.join(' ')||'无法对焦。');
    checkSample(p,reply);
    subject=surface(reply.pick);
  }else if(!subject)subject={id,node,world:await locate(p,id,node)};
  const {world}=subject;
  const focus=focusDepth(camera,world);
  const pixel=lens(camera,width,height).project(world);
  const visible=pixel&&pixel[0]>=0&&pixel[1]>=0&&pixel[0]<width&&pixel[1]<height;
  const source=keys?{basis:basis??'scene',at:request.sequence.at,track:await focusTrack(p.api,base,keys,world)}:{view};
  return {scene:p.last.scene,ticks:p.ticks,frame:p.last.frame,generation:p.last.generation,...source,...subject,
    focus,pixel:visible?pixel:null,aperture:camera.aperture||0,focusRadius:camera.focusRadius||0,ortho:camera.ortho,
    current:camera.focus||dist(camera.eye,camera.target)};
}
