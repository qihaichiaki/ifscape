// Scene overrides replace the model's extras. Each new exact override
// starts from the effective settings for that particular instance.
import {ptr} from './ui.js';
import {same} from './trial.js';

export const layerMaps=['clearcoatMap','clearcoatRoughnessMap','clearcoatNormal','anisotropyMap','sheenColorMap','sheenRoughnessMap'];
export const volumeMaps=['refractionMap'];
export const illustrationMaps=['shadeMap','shadeRamp','matcapMap'];
export const maps=['albedo','normal','orm','emissionMap',...layerMaps,...volumeMaps,...illustrationMaps];
export const shadingNames={pbr:'物理光照',cel:'分色',skin:'皮肤',face:'面部',eye:'眼睛',hair:'头发',foliage:'花叶'};
export const layerDefaults={
  clearcoat:0,clearcoatRoughness:0,clearcoatNormalScale:1,anisotropy:0,anisotropyRotation:0,ior:1.5,
  sheenColor:[0,0,0],sheenRoughness:0,
  refraction:0,thickness:0,attenuationDistance:0,attenuationColor:[1,1,1]
};
export const neutral={
  shading:'pbr',shadeColor:[.72,.68,.85,1],inkColor:[.15,.11,.22,.85],shadeThreshold:-.05,shadeSoftness:.08,
  highlight:.25,rimLight:.2,inkWidth:0,matcapStrength:1,shadowStart:0,
  color:'#ffffff',emission:[0,0,0],metallic:-1,roughness:-1,occlusion:-1,normalScale:-1,
  clearcoat:-1,clearcoatRoughness:-1,clearcoatNormalScale:-1,anisotropy:-1,anisotropyRotation:0,ior:-1,
  sheenColor:null,sheenRoughness:-1,
  refraction:-1,thickness:-1,attenuationDistance:-1,attenuationColor:null,
  transmission:0,mirror:0,sway:0,pin:false,uvScale:[1,1],uvOffset:[0,0],scroll:[0,0],
  ...Object.fromEntries(maps.map(key=>[key,'']))
};

export function references(entity){
  const m=entity.mesh,extra=[entity.sprite?.texture,entity.light?.cookie,entity.probe?.map];
  if(!m)return extra.filter(Boolean);
  const overrides=Object.values(m.materials||{});
  return [m.model,m.lodModel,m.instances,m.texture,...extra,...overrides.flatMap(v=>[v?.source,...maps.map(key=>v?.[key])])].filter(Boolean);
}

const matches=(a,b)=>a===b||!!a&&!!b&&Object.keys(a).length===Object.keys(b).length&&
  Object.keys(a).every(k=>same(a[k],b[k]));

function collect(mesh,assets){
  const slots=new Map(),source=new Map(Object.entries(mesh.materials||{}));
  for(const file of [mesh.model,mesh.lodModel]){
    for(const meta of assets.get(file)?.materials||[]){
      const key=meta.name||'*';
      if(!slots.has(key))slots.set(key,[]);
      slots.get(key).push({...meta,file});
    }
  }
  for(const key of source.keys())if(!slots.has(key))slots.set(key,[]);
  if(!slots.has('*'))slots.set('*',[]);
  return {mesh,source,slots};
}

export class MaterialEdits{
  edits=new Map();
  entries=new Map();
  batch=false;
  constructor(state,live,hit,library=new Map()){
    this.library=library;
    this.id=state.selection;
    const assets=new Map(state.assets.map(f=>[f.path,f]));
    for(const id of state.selectedIds){
      const mesh=state.document.values.entities[id]?.mesh;
      if(mesh&&live.entities[id]?.mesh?.model===mesh.model)this.entries.set(id,collect(mesh,assets));
    }
    this.primary=this.entries.get(this.id);
    if(!this.primary)throw Error('请在开局场景中选择仍在使用原模型的对象。');
    this.slot=this.primary.slots.keys().next().value;
    if(hit?.id===this.id&&hit.surface?.kind==='mesh')this.choose(hit.surface);
  }
  choose(hit){
    const {material,usedModel}=hit,entry=this.primary;
    if(typeof material!=='string'||![entry.mesh.model,entry.mesh.lodModel].includes(usedModel))return false;
    this.slot=material||'*';
    this.file=usedModel;
    this.nodeIndex=hit.nodeIndex;
    if(!entry.slots.has(this.slot))entry.slots.set(this.slot,[]);
    return true;
  }
  meta(entry=this.primary,key=this.slot){
    const all=entry.slots.get(key)||[];
    return all.find(m=>m.file===this.file)||all[0];
  }
  targets(key=this.slot){
    if(!this.batch)return [this.id];
    return [...this.entries].filter(([,entry])=>entry.slots.has(key)).map(([id])=>id);
  }
  fallback(entry,key){
    if(key!=='*'){
      const wildcard=this.override(entry,'*');
      if(wildcard)return wildcard;
    }
    return this.meta(entry,key)?.ifscape||{};
  }
  override(entry=this.primary,key=this.slot){
    const source=entry.source.get(key)||null,edit=this.edits.get(key);
    if(!edit)return source;
    if(edit.remove)return null;
    if(edit.replace)return edit.replace;
    if(edit.slots)return edit.slots.get(entry)??null;
    const base=source||this.fallback(entry,key);
    const effective=this.resolve(base);
    const patch=Object.fromEntries(Object.entries(edit.patch).filter(([k,v])=>!same(effective[k]??neutral[k],v)));
    return Object.keys(patch).length?{...base,...patch}:source;
  }
  raw(){
    return this.override()||this.fallback(this.primary,this.slot);
  }
  resolve(settings){
    if(!settings.source)return settings;
    const {source,...local}=settings,base=this.library.get(source);
    if(!base)throw Error('请检查共享材质 '+source);
    return {...base.material,...local};
  }
  effective(){
    return this.resolve(this.raw());
  }
  originalSlot(entry=this.primary){
    return entry.source.get(this.slot)||this.fallback(entry,this.slot);
  }
  original(){
    return this.resolve(this.originalSlot());
  }
  set(patch){
    const key=this.slot,edit=this.edits.get(key);
    if(edit?.slots||edit?.remove)this.alter(raw=>({...raw,...patch}));
    else if(edit?.replace)this.replace({...this.raw(),...patch});
    else this.edits.set(key,{patch:{...edit?.patch,...patch}});
  }
  resetField(key){
    const edit=this.edits.get(this.slot);
    if(edit?.patch){
      delete edit.patch[key];
      if(!Object.keys(edit.patch).length)this.edits.delete(this.slot);
    }else if(edit?.replace||edit?.remove||edit?.slots){
      this.alter((raw,entry)=>{
        const old=this.originalSlot(entry),next={...raw};
        if(key in old)next[key]=old[key];else delete next[key];
        return next;
      });
    }
  }
  inherit(key,sharedOnly=false){
    this.alter((raw,entry,local)=>{
      if((sharedOnly&&!raw.source)||!(key in raw))return local;
      const next={...raw};
      delete next[key];
      // Clearing the only trial field must not leave an empty exact slot
      // hiding the wildcard or embedded settings the trial started from.
      return !entry.source.has(this.slot)&&matches(next,this.fallback(entry,this.slot))?null:next;
    });
    const {slots}=this.edits.get(this.slot);
    if([...slots].every(([entry,next])=>matches(entry.source.get(this.slot)||null,next)))
      this.edits.delete(this.slot);
  }
  alter(transform){
    // Linking, clearing one local setting, or detaching a batch must
    // preserve each target's own tint, maps and inherited defaults.
    const slots=new Map();
    for(const entry of this.entries.values()){
      if(!entry.slots.has(this.slot))continue;
      const local=this.override(entry);
      slots.set(entry,transform(local||this.fallback(entry,this.slot),entry,local));
    }
    this.edits.set(this.slot,{slots});
  }
  replace(settings){
    this.edits.set(this.slot,{replace:structuredClone(settings)});
  }
  remove(){
    this.edits.set(this.slot,{remove:true});
  }
  proposal(){
    const changes=[],byEntity=new Map();
    for(const key of this.edits.keys()){
      for(const id of this.targets(key)){
        const entry=this.entries.get(id),value=this.override(entry,key);
        if(matches(entry.source.get(key)||null,value))continue;
        if(!byEntity.has(id))byEntity.set(id,Object.create(null));
        byEntity.get(id)[key]=value;
        changes.push({path:'/entities/'+ptr(id)+'/mesh/materials/'+ptr(key),value});
      }
    }
    const previews=[...byEntity].map(([id,materials])=>({id,materials}));
    return {changes,previews};
  }
}
