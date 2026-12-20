import {$,api,errorLabel,esc,icon,num} from './ui.js';

// Texture reads run separately from scene edits. Keep only the last hit's
// description so opening its trial doesn't scan the same GLB a second time.
const last=new WeakMap();
export function request(app,s,op,args){
  return api('ui',{v:1,op,session:app.session,copy:s.copy,editorScene:s.editorScene,
    args:{...args,stamp:s.stamp}});
}
export function describe(app,s,id,file,slot,nodeIndex,materialIndex){
  const args={id,file,slot,nodeIndex,materialIndex};
  const key=JSON.stringify([s.copy,s.editorScene,s.stamp,s.content,args]);
  if(last.get(app)?.key!==key){
    const value=request(app,s,'materials',args).then(reply=>reply.detail);
    last.set(app,{key,value});
    value.catch(()=>{if(last.get(app)?.value===value)last.delete(app);});
  }
  return last.get(app).value;
}
export const originName={model:'模型',slot:'具名覆盖',wildcard:'通配覆盖',mesh:'网格',extras:'内置效果',shared:'共享材质',
  constant:'无贴图',terrain:'地形权重'};
export const mapName={albedo:'基色',normal:'法线',orm:'粗糙 / 金属',occlusion:'遮蔽',emissionMap:'发光',
  shadeMap:'分色遮罩',shadeRamp:'明暗色带',matcapMap:'反光 MatCap',
  clearcoatMap:'清漆强度',clearcoatRoughnessMap:'清漆粗糙度',clearcoatNormal:'清漆法线',anisotropyMap:'拉丝方向与强度',
  sheenColorMap:'绒面颜色',sheenRoughnessMap:'绒面粗糙度',refractionMap:'折射透过率'};
export const refKey=ref=>JSON.stringify([ref?.file,ref?.image]);
export const title=ref=>ref?.file+(ref?.image==null?'':' · 内嵌 #'+ref.image);
export const short=ref=>ref?.image==null?ref.file.split('/').at(-1):'内嵌 #'+ref.image;
export function imageThumb(row,label=''){
  if(!row?.preview)return icon('image',16);
  const tip=label+' '+title(row)+' · '+row.width+' × '+row.height;
  return `<img src="${row.preview}" alt="${esc(label)}" title="${esc(tip)}" draggable="false">`;
}
export async function images(app,s,refs,size=96,channel='rgba'){
  const items=[...new Map(refs.filter(Boolean).map(r=>[refKey(r),r])).values()];
  if(!items.length)return new Map();
  const result=await request(app,s,'textures',{items,size,channel});
  return new Map(result.items.map(row=>[refKey(row),row]));
}

export async function showSurface(app,panel){
  const box=$('.picked-surface',panel),s=app.state,hit=app.player.observer.hit;
  if(!box)return;
  const entity=s.document.values.entities[s.selection],mesh=entity?.mesh;
  const surface=hit?.id===s.selection?hit.surface:null;
  const {kind,material,usedModel:file,nodeIndex}=surface||{};
  if(kind!=='mesh'||typeof material!=='string'||!mesh||![mesh.model,mesh.lodModel].includes(file))return;
  const slot=material||'*';
  box.hidden=false;
  box.innerHTML=`<span class="clip">${esc(slot==='*'?'未命名表面':slot)}</span>${icon('image',14)}`;
  try{
    const detail=await describe(app,s,s.selection,file,slot,nodeIndex);
    if(!box.isConnected)return;
    const entries=Object.entries(detail.maps).filter(([,m])=>m.current);
    const tips=[originName[detail.origin],file];
    if(surface.node)tips.push(surface.node);
    if(detail.materialIndices.length>1)tips.push('多个同名材质，打开贴图页查看各自底图');
    box.title=tips.join(' · ');
    const {roughness,metallic}=detail.factors;
    box.innerHTML=`<span class="clip">${esc(surface.node||file.split('/').at(-1))} · ${originName[detail.origin]}</span>
      <span class="surface-swatches"></span><small>粗糙 ${num(roughness.value)}　金属 ${num(metallic.value)}</small>`;
    if(!entries.length){$('.surface-swatches',box).textContent='纯色';return;}
    const refs=new Map(entries.map(([,m])=>[refKey(m.current),m.current]));
    const rows=await images(app,s,[...refs.values()].slice(0,4));
    if(!box.isConnected)return;
    $('.surface-swatches',box).innerHTML=[...rows.values()].map(row=>{
      const labels=entries.filter(([,m])=>refKey(row)===refKey(m.current)).map(([k])=>mapName[k]);
      return imageThumb(row,labels.join('、'));
    }).join('')+(refs.size>rows.size?'+'+(refs.size-rows.size):'');
  }catch(error){
    box.title=errorLabel(error);
    box.textContent='表面来源不可用 · 查看贴图';
  }
}
