// A placement stream may contain a million rows. The browser only receives
// an envelope for the selected stream + model pair, never the transforms.
import {api} from './ui.js';
import {selectionBounds} from './staging.js';

export class InstanceBounds{
  constructor(scene){this.scene=scene;}
  get(mesh){
    const {session,copy,resourceEpoch}=this.scene.app.state;
    const {instances:source,model,lodModel}=mesh;
    if(this.copy!==copy||this.epoch!==resourceEpoch){
      this.copy=copy;this.epoch=resourceEpoch;
      this.cache=new Map();
      this.queue=Promise.resolve();
    }
    const key=JSON.stringify([source,model,lodModel||'']);
    const cache=this.cache;
    if(cache.has(key))return cache.get(key);
    const entry={};
    cache.set(key,entry);
    // Serialize distinct streams. Multi-selection should not starve
    // the player and draft command queue with pending disk reads.
    entry.pending=this.queue=this.queue.then(async()=>{
      if(this.cache!==cache||this.scene.app.closed)return;
      try{
        const {item}=await api('ui',{v:1,op:'catalog.preview',session,copy,args:{source,model,lodModel}});
        entry.box=item.box;
        entry.info=item.instances;
      }catch(error){entry.error=error.message;}
      finally{
        entry.pending=null;
        if(this.cache===cache)this.repaint();
      }
    });
    return entry;
  }
  repaint(){
    if(this.painting)return;
    this.painting=requestAnimationFrame(()=>{
      this.painting=null;
      const {app}=this.scene;
      if(app.closed)return;
      this.scene.guides.draw();
      if(this.scene.overhead?.frame)this.scene.overhead.update(true);
      app.panels.updateBounds();
    });
  }
  async ready(entities,ids){
    const {app}=this.scene,s=app.state;
    const requested=new Set();
    for(const id of selectionBounds(this.scene,entities,ids)){
      const mesh=entities[id]?.mesh;
      if(mesh?.instances)requested.add(this.get(mesh));
    }
    if(!requested.size)return true;
    await Promise.all([...requested].map(item=>item.pending));
    if(app.closed||s.copy!==app.state.copy||s.revision!==app.state.revision)return false;
    for(const entry of requested)if(!entry.box){
      app.toast(entry.error||'实例组缺少模型边界，无法确定整体范围。',true);
      return false;
    }
    return true;
  }
}
