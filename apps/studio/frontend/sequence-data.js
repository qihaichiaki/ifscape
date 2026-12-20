// The player owns all timing and interpolation. Studio handles only file
// intent, edit history and the independent arrangement of the three tracks.
function invalid(message,code='invalid_sequence'){
  const error=Error(message);error.info={code};throw error;
}

export async function sample(endpoint,sequence,render=false,sequenceClock=false,extras={}){
  const result=await endpoint.control({op:'observe',onlySequence:!render,sequence,sequenceClock,...extras});
  if(!result.ok||!result.sequence)invalid(result.errors?.join(' ')||'序列采样失败。');
  return result;
}

export function initial(app,basis='scene'){
  if(basis==='live')return {};
  if(basis!=='scene')invalid('basis 只能为 scene 或 live。');
  const {editorScene,document}=app.state;
  if(editorScene!==app.player.last.scene)invalid('请先打开现场源文件，或传入 basis:"live"。','wrong_scene');
  const {camera3d,environment,ocean}=document.files[editorScene];
  return {initial:{camera3d,environment,ocean}};
}

export function checkFrame(app,{scene,generation,ticks}){
  const p=app.player;
  if(!p.api||!p.last||p.playing||app.review.playing||app.review.compare.active)
    invalid('请先结束对比并暂停画面。','viewport_busy');
  if(scene!==undefined&&scene!==p.last.scene)invalid('当前运行场景已切换。','wrong_scene');
  if(generation!==undefined&&generation!==p.last.generation)invalid('场景已重新载入。','wrong_generation');
  if(ticks!==undefined&&ticks!==p.ticks)invalid('现场时刻已变化。','wrong_tick');
}

export function checkSample(player,result){
  if(result.generation-player.startGeneration+1!==player.last.generation||result.frame!==player.last.frame)
    invalid('现场时刻已变化。','wrong_tick');
}

export function viewExtras(scene,{previewCells,clearFog},useView=true){
  const preview={...scene.app.state.view};
  for(const [key,value,feature] of [['previewCells',previewCells,'cells'],['clearFog',clearFog,'clearFog']]){
    if(value===undefined)continue;
    if(!useView||typeof value!=='boolean')invalid('分区和去雾需布尔值，仅用于场景图像。','invalid_view');
    if(value&&!scene.previewOption(feature))invalid('当前宿主不支持 '+key+'。','unsupported_host');
    preview[key]=value;
  }
  return useView?scene.previewExtras(preview):{};
}

export async function readSequence(app,{scene,generation,ticks,image=false,sequenceClock=false,basis='scene',previewCells,clearFog,...args}){
  const p=app.player;
  checkFrame(app,{scene,generation,ticks});
  if(typeof image!=='boolean'||typeof sequenceClock!=='boolean'||sequenceClock&&!image)
    invalid('image 和 sequenceClock 需要布尔值。同步材质时钟需同时提供 image:true。');
  if('initial' in args)invalid('请使用 basis 选择继承来源。');
  const extras=viewExtras(p.observer,{previewCells,clearFog},image);
  if(image&&app.state.view.mode!=='game')extras.hidden=p.observer.hidden();
  const r=await sample(p.api,{...initial(app,basis),...args},image,sequenceClock,extras);
  checkSample(p,r);
  return {scene:p.last.scene,basis,ticks:p.ticks,generation:p.last.generation,frame:r.frame,...r.sequence,
    ...(r.cells?{cells:r.cells}:{}),...(image?{png:r.image||p.canvas.toDataURL('image/png')}:{})};
}

export const tracks={camera3d:'镜头',environment:'光照',ocean:'海面'};
export const channels=Object.keys(tracks);
export const precision=at=>Number(at.toFixed(6));
export const coincides=(a,b)=>Math.fround(a)===Math.fround(b);
const sorted=rows=>rows.sort((a,b)=>a.at-b.at);
const keyAt=(keys,at)=>keys.find(k=>coincides(k.at,at));
const nonempty=row=>channels.some(k=>row[k]);
const copy=values=>Object.fromEntries(Object.entries(values).map(([k,v])=>[k,structuredClone(v)]));
const utf8=new TextEncoder();

export function cameraKey({eye,target,up,fov,ortho,height,near,far,focus=0,focusRadius=0,aperture=0,shutter=0}){
  return {eye,target,up,fov,ortho,height,near,far,focus,focusRadius,aperture,shutter};
}
export function startKeys(camera,push=true){
  const a=cameraKey(camera);
  if(!push)return [{at:0,camera3d:a}];
  const b=a.ortho?{...a,height:Math.max(.01,a.height*.89)}:
    {...a,eye:a.eye.map((v,i)=>v+.11*(a.target[i]-v))};
  return [{at:0,camera3d:a},{at:4,camera3d:b}];
}

export class SequenceDraft{
  constructor(keys){
    this.current=this.initial={keys,at:keys[0].at,text:JSON.stringify(keys)};
    this.at=keys[0].at;
    this.before=false;
    this.undo=[];
    this.redo=[];
  }
  get keys(){return this.current.keys;}
  get active(){return keyAt(this.keys,this.at);}
  get sample(){return {keys:this.keys,at:this.at,...(this.before?{side:'before'}:{})};}
  get dirty(){return this.initial.text!==this.current.text;}
  get begin(){return this.keys[0].at;}
  get end(){return this.keys.at(-1).at;}
  seek(at){
    if(!Number.isFinite(at)||Math.abs(at)>86400)invalid('时刻需在 ±86400 秒内。');
    this.at=keyAt(this.keys,at)?.at??at;
    this.before=false;
    this.group=null;
  }
  change(keys,at,group){
    if(!keys.length)invalid('至少保留一个关键帧。');
    if(keys.length>512)invalid('最多 512 个关键帧。');
    if(!(Math.abs(at)<=86400)||keys.some(k=>!(Math.abs(k.at)<=86400)))invalid('时刻需在 ±86400 秒内。');
    sorted(keys);
    if(keys.some((k,i)=>i&&coincides(k.at,keys[i-1].at)))invalid('该时刻已有关键帧。');
    if(keys.find(k=>k.camera3d)?.cutFrom)invalid('硬切前至少保留一个镜头键。请先合并切点，或将首键移回前方。');
    const text=JSON.stringify(keys);
    if(text===this.current.text)return;
    if(utf8.encode(text).length>512*1024)invalid('序列过大，请拆分成多个镜头。');
    if(!group||group!==this.group){
      this.undo.push({...this.current,at:this.at,before:this.before});
      let bytes=this.undo.reduce((n,s)=>n+s.text.length,0);
      while(this.undo.length>64||bytes>4*1024*1024)bytes-=this.undo.shift().text.length;
    }
    this.group=group;
    this.redo=[];
    this.current={keys,text,at};
    this.at=at;
    if(!this.active?.cutFrom)this.before=false;
  }
  travel(back=true){
    const [from,to]=back?[this.undo,this.redo]:[this.redo,this.undo];
    if(!from.length)return;
    to.push({...this.current,at:this.at,before:this.before});
    this.current=from.pop();
    this.seek(this.current.at);
    this.before=this.current.before;
  }
  cut(camera){
    if(this.active?.cutFrom)return;
    const keys=[...this.keys],pose=cameraKey(camera);
    const row={...this.active,at:this.at,cutFrom:copy(pose),camera3d:copy(pose)};
    if(this.active)keys[keys.indexOf(this.active)]=row;
    else keys.push(row);
    this.change(keys,this.at);
  }
  join(){
    const {cutFrom,...row}=this.active;
    row.camera3d=this.before?cutFrom:{...cutFrom,...row.camera3d};
    this.change(this.keys.map(k=>k===this.active?row:k),this.at);
  }
  // A new light key inside an existing fade must keep the other animated
  // channels at their sampled values. Leave untouched scene defaults sparse.
  record(channel,patch,values,group,at=this.at){
    const keys=[...this.keys],present=keyAt(keys,at),row={...present,at:present?.at??at};
    if(channel==='camera3d'&&this.before&&present?.cutFrom)channel='cutFrom';
    let base=row[channel];
    if(!base){
      const fields=new Set(keys.flatMap(k=>Object.keys(k[channel]||{})));
      base=channel==='camera3d'?cameraKey(values):
        Object.fromEntries([...fields].map(k=>[k,values[k]]));
      if(!keys.some(k=>k[channel])&&at>this.begin){
        keys[0]={...keys[0],[channel]:{}};
      }
    }
    row[channel]=copy({...base,...patch});
    // Atmosphere is animated sparsely. Keep a sibling coefficient authored
    // on this key without freezing every other field in the sampled sky.
    if(channel==='environment'&&patch.atmosphere&&base.atmosphere)
      row.environment.atmosphere={...base.atmosphere,...patch.atmosphere};
    if(present)keys[keys.indexOf(present)]=row;else keys.push(row);
    this.change(keys,row.at,group);
  }
  retime(at,ease){
    if(!this.active)return;
    const next={...this.active,at};
    if(ease)next.ease=ease;
    this.change(this.keys.map(k=>k===this.active?next:k),at);
  }
  remove(channel){
    const next={...this.active};
    if(channel==='camera3d')delete next.cutFrom;
    delete next[channel];
    const rows=this.keys.map(k=>k===this.active?next:k).filter(nonempty);
    this.change(rows,this.at);
  }
  path(generated){
    // Preserve non-camera channels and their outgoing interpolation at
    // coincident keys. Replacing an entire path is one reversible edit.
    const keys=this.keys.map(({camera3d,cutFrom,...rest})=>rest).filter(nonempty);
    for(const key of generated){
      const row=keyAt(keys,key.at);
      if(row)row.camera3d=key.camera3d;
      else keys.push(key);
    }
    this.change(keys,generated[0].at);
  }
}
