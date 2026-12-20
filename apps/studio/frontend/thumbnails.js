// The host owns rendering and validated media. This queue only schedules
// visible cards and does not join the interactive player's command stream.
import {api,errorLabel} from './ui.js';

const supported=new Set(['model','shape','collider','prefab']);
const number=n=>n.toLocaleString('zh-CN');

export function details(media,includeSize=true){
  if(!media)return '';
  const {geometry,clips,box,materials}=media;
  const size=includeSize&&box&&box[1].map((x,i)=>+(x-box[0][i]).toPrecision(3)).join(' × ');
  return [size&&size+' m',geometry&&number(geometry.triangles)+' 面',geometry?.joints&&geometry.joints+' 骨骼',
    clips?.length&&clips.length+' 动作',materials?.length&&materials.length+' 材质'].filter(Boolean).join(' · ');
}

export function terms(item,file){
  return [item.label,item.path,item.source,item.kind,item.file,item.visual?.mesh?.model,...(file?.clips||[]),
    ...(file?.materials||[]).map(m=>m.name),file?.clips?.length?'动画 动作 animated':'',
    file?.geometry?.joints?'角色 蒙皮 骨骼 skinned':'',file?.ground?'地形 terrain':''].join(' ').toLowerCase();
}

export function batch(catalog){
  const {visible,cards,cache}=catalog,buttons=[];
  for(const button of visible){
    if(!button.isConnected){visible.delete(button);continue;}
    const name=button.dataset.source;
    if(cache.has(name)){catalog.use(button,name);continue;}
    if(supported.has(cards.get(name)?.kind))buttons.push(button);
    if(buttons.length>=12)break;
  }
  return buttons;
}

async function thumbnail(item){
  const image=new Image();
  image.src=item.image;
  await image.decode();
  const canvas=document.createElement('canvas');
  canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
  canvas.getContext('2d',{alpha:false}).drawImage(image,0,0);
  canvas.dataset.key=item.key;
  if(item.framing==='detail'){
    canvas.dataset.detail='';
    canvas.title='局部放大，单击查看完整模型';
  }
  return canvas;
}

export async function paintSheet(catalog,buttons){
  const {app,cards}=catalog,{copy,session,stamp,editorScene:scene}=app.state;
  const sources=buttons.map(b=>b.dataset.source);
  const current=()=>cards===catalog.cards&&!app.closed&&app.state.copy===copy&&app.state.stamp===stamp&&app.state.editorScene===scene;
  try{
    const reply=await api('ui',{v:1,session,copy,op:'catalog.thumbnails',args:{stamp,scene,sources}});
    if(!current())return;
    await Promise.all(reply.items.map(async(item,i)=>{
      const key=sources[i],button=buttons[i];
      if(item.source!==key)return;
      const canvas=item.image?await thumbnail(item):null;
      if(!current())return;
      if(!canvas&&item.reason)button.title+=' · '+item.reason;
      if(canvas&&cards.get(key)?.kind==='prefab'){
        const size=item.size.map(v=>+v.toPrecision(3)).join(' × ');
        canvas.dataset.info=`${size} m · ${item.nodes} 个节点`;
      }
      catalog.remember(key,canvas);
      if(button.isConnected)catalog.use(button,key);
    }));
  }catch(error){
    if(!current())return;
    for(const button of buttons){
      button.title+=' · '+errorLabel(error);
      catalog.use(button,button.dataset.source);
    }
  }
}

// A catalogue of 10,000 files should not instantiate 10,000 canvases,
// event targets, SVGs and nested text nodes at startup or on every keypress.
export class AssetGrid{
  constructor(catalog){
    this.catalog=catalog;
    this.grid=catalog.grid;
    const queue=()=>{
      if(!this.virtual||this.scheduled)return;
      this.scheduled=requestAnimationFrame(()=>{
        this.scheduled=0;
        if(this.virtual&&!this.catalog.drag)this.window();
      });
    };
    this.grid.addEventListener('scroll',queue,{passive:true});
    this.grid.addEventListener('lostpointercapture',queue);
    new ResizeObserver(queue).observe(this.grid);
  }
  show(items,render){
    this.virtual=items.length>180;
    this.grid.classList.toggle('virtual',this.virtual);
    this.items=items;this.render=render;this.range='';
    this.grid.scrollTop=0;
    this.window();
  }
  window(){
    const {items,grid,virtual,render}=this;
    let first=0,last=items.length,before='',after='';
    if(virtual){
      const style=getComputedStyle(grid);
      const columns=Math.max(1,style.gridTemplateColumns.split(' ').length);
      const gap=parseFloat(style.rowGap),pitch=parseFloat(style.getPropertyValue('--card-height'))+gap;
      const lines=Math.ceil(items.length/columns);
      const start=Math.min(lines-1,Math.max(0,Math.floor((grid.scrollTop-parseFloat(style.paddingTop))/pitch)-1));
      const end=Math.min(lines,start+Math.ceil(grid.clientHeight/pitch)+3);
      const range=`${columns}:${start}:${end}`;
      if(range===this.range)return;
      this.range=range;
      first=start*columns;last=end*columns;
      const space=rows=>rows?`<div aria-hidden="true" style="height:${rows*pitch-gap}px;grid-column:1/-1"></div>`:'';
      before=space(start);after=space(lines-end);
    }
    const html=items.slice(first,last).map(render).join('');
    grid.innerHTML=before+(html||'<div class="empty">没有匹配资源</div>')+after;
    this.catalog.mount();
  }
}
