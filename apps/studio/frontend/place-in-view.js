// Read-only equivalent of dropping a catalog model on the scene. Keep the
// result separate from the interactive ghost until a caller submits compose.
import {uid} from './ui.js';
import {invalid,checkStaging} from './move-in-view.js';
import {checkSample} from './sequence-data.js';
import {liftOf,visualGroup} from './placement.js';
import {fitRatio,framing} from './placement-frame.js';

const fail=message=>invalid(message,'invalid_placement');
const keys=['source','point','id','motion','fit','ratio','heading','lift','snap','ignore'];

async function sample(scene,args,context){
  const {canvas,app,placement}=scene;
  const {frame,s,view,entries,ids,check}=context;
  if(!args||typeof args!=='object'||Array.isArray(args))fail('请指定放置对象。');
  const {source,point,id='',motion,fit,ratio=1,heading=0,lift,snap=false,ignore=false}=args;
  if(Object.keys(args).some(k=>!keys.includes(k))||typeof source!=='string'||!source||
     [snap,ignore].some(v=>typeof v!=='boolean')||
     !Array.isArray(point)||point.length!==2||!point.every(Number.isFinite)||
     point[0]<0||point[0]>=canvas.width||point[1]<0||point[1]>=canvas.height)
    fail('请指定目录来源 source、视口内的设计像素 point:[x,y]，view 可为 scene 或 game。');
  if(!Number.isFinite(heading)||lift!==undefined&&!Number.isFinite(lift)||!Number.isFinite(ratio)||ratio<.01||ratio>1000||
     fit!==undefined&&('ratio' in args||!Number.isFinite(fit)||fit<.05||fit>1))
    fail('heading 为角度，lift 为米。ratio 倍率 0.01 到 1000，与 fit 画面占比 0.05 到 1 任选一个。');
  if('id' in args&&(typeof id!=='string'||!id||id.trim()!==id||[...id].length>128||
     ['__proto__','prototype','constructor'].includes(id)||/[\p{C}\p{Zl}\p{Zp}]/u.test(id)))
    fail('请使用 1 到 128 个可见字符的 ID。');
  if(id&&(ids.has(id)||Object.hasOwn(s.document.values.entities,id)||Object.hasOwn(frame.entities,id)))
    invalid('此 ID 在当前会话或本批放置中已使用。','duplicate_id');
  if(id)ids.add(id);
  const query={source,...motion!==undefined&&{motion}},key=JSON.stringify(query);
  if(!entries.has(key)){
    let issue;
    const item=await app.op('catalog.preview',query,s.revision,e=>{issue=e;});
    if(!item)throw issue||Error('无法读取布景来源。');
    check();
    const entry={...item.item,opening:motion};
    if(entry.kind!=='decal'&&!entry.visual.mesh&&!entry.members?.some(part=>part.mesh))fail('请选择模型、贴花或带网格的预制件。');
    entries.set(key,entry);
  }
  const entry=entries.get(key);
  const decal=entry.kind==='decal';
  if(decal&&(snap||ignore||fit!==undefined||lift!==undefined||motion!==undefined))
    fail('贴花需要实际表面，可用 ratio 缩放、heading 旋转。');
  const at=await placement.anchor(point,{view,snap,ignore});
  check();
  if(!at)invalid('无稳定落点。若镜头省略了分区，请拉近镜头，也可用 ignore:true 明确放在地面。','no_surface');
  const options={entry,id,heading,lift:lift??liftOf(entry),ratio,prefix:uid(),repeated:[]};
  const evaluate=()=>placement.at(at.target,at.site,options,at.cell,at.surface);
  let row=evaluate();
  if(!row)invalid('请在 D3D12 场景中选择允许贴花的可见网格。','no_surface');
  if(fit!==undefined){
    try{options.ratio=fitRatio(row,ratio,at.camera,canvas,fit);}catch(error){fail(error.message);}
    row=evaluate();
  }
  const report={point,hit:at.hit,target:at.target,ratio:options.ratio,size:row.box.size,
    ...at.cell&&{cell:at.cell,destination:s.editorScene},
    ...decal?{faceNormal:at.surface.faceNormal}:{projection:framing(row,at.camera,canvas)},
    ...row.omittedNodes&&{omittedNodes:row.omittedNodes}};
  return {entry,row,report};
}

export async function placeInView(scene,args){
  const {app,player}=scene,s=app.state,frame=player.last;
  const {items,image=false,view='scene',scene:name,ticks,generation,...single}=args,batch=items!==undefined;
  if(!['scene','game'].includes(view)||typeof image!=='boolean')fail('view 为 scene 或 game，image 为布尔值。');
  if(batch&&(Object.keys(single).length||!Array.isArray(items)||!items.length||items.length>64))
    fail('items 需要 1 到 64 项，放置选项请写在每项中。');
  const check=()=>{
    checkStaging(scene,{scene:name,ticks,generation});
    if(frame!==player.last||s.copy!==app.state.copy||s.revision!==app.state.revision)
      invalid('画面已更新，请重新取样。','stale_revision');
  };
  check();
  const context={frame,s,view,check,entries:new Map(),ids:new Set()};
  const reports=[],add=[],additions=[];
  const request=scene.request(view==='game');
  // Never include pending models in picks. Every point sees the original
  // scene. Only the final optional picture includes the complete proposal.
  for(const item of batch?items:[single]){
    try{
      const {entry,row,report}=await sample(scene,item,context);
      if(image){
        additions.push(...visualGroup(entry,row.ghost));
        if(additions.length>64)fail('合照最多绘制 64 个节点。请分批或省略 image。');
      }
      reports.push(report);
      add.push(row.change);
    }catch(error){
      if(batch)error.message='items['+add.length+'] · '+error.message;
      throw error;
    }
  }
  let png;
  if(image){
    for(const part of additions)delete part.parentNodeFrame;
    const reply=await player.observe({...request,additions,image:true});
    check();
    if(!reply.ok)fail(reply.errors?.join(' ')||'放置试算失败。');
    checkSample(player,reply);
    png=reply.image||player.canvas.toDataURL('image/png');
  }
  return {scene:frame.scene,generation:frame.generation,ticks:player.ticks,frame:frame.frame,
    view,...batch?{items:reports}:reports[0],add,...image&&{png}};
}
