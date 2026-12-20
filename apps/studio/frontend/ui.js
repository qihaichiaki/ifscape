// Small, hand-drawn 16/24 px line symbols. The controls always have text alternatives.
const paths = {
  look:'M17 8a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 15a5 5 0 1 1-10 0 5 5 0 1 1 10 0m10 0a5 5 0 1 1-10 0 5 5 0 1 1 10 0',
  collision:'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 22V12M7 5l9 5M8 19V10l9-5',
  joint:'M2 9h6m8 0h6M2 15h6m8 0h6M8 4h8v16H8zM12 7v10',
  probe:'M12 2 3 7v10l9 5 9-5V7zM3 7l5 3m8 0 5-3M12 22v-6M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
  duplicate:'M8 8h12v13H8zM4 16V3h12M11 14h6m-3-3v6',
  trash:'M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7m4-7v7',
  sun:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2',
  fly:'M3 11 21 3l-8 18-2-8-8-2zM11 13 21 3',
  tree:'M6 3v14h5M6 8h5M3 3h6v4H3zM12 6h9v5h-9zM12 15h9v5h-9z',
  inspector:'M4 5h3m4 0h9M4 12h9m4 0h3M4 19h4m4 0h8M7 3h4v4H7zM13 10h4v4h-4zM8 17h4v4H8z',
  assets:'M3 5h7l2 3h9v12H3zM3 10h18',
  feedback:'M4 4h16v13H9l-5 4zM8 9h8m-8 4h5',
  timeline:'M3 7h18M3 12h8M8 17h13M15 4v17M3 5v4m5-4v4m12-4v4',
  history:'M4 9a9 9 0 1 1 0 7M4 4v5h5m3-2v6l4 2',
  console:'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',
  scene:'m2 17 8-13 5 8 3-5 4 10H2zM2 20h20',
  game:'M8 6h8q4 0 5 8t-6 2H9q-7 6-6-2t5-8zM6 12h5m-2.5-2.5v5M16 13h.1M18 10h.1',
  split:'M3 4h18v16H3zM12 4v16',
  folder:'M3 18V5h7l2 3h9v11H3z',
  file:'M6 3h8l4 4v14H6zM14 3v5h4M9 13h6m-6 4h5',
  image:'M3 4h18v16H3zM3 16l5-5 4 4 3-3 6 6M16 8h.2',
  audio:'M10 17V5l10-2v12M10 9l10-2M10 17a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0M20 15a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0',
  code:'M7 6l-5 6 5 6m10-12 5 6-5 6m-3-15-4 18',
  cube:'m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10',
  prefab:'m12 3 8 8-8 10-8-10zM4 11h16M12 3v18',
  move:'M12 2v20M2 12h20M9 5l3-3 3 3m-6 14 3 3 3-3M5 9l-3 3 3 3m14-6 3 3-3 3',
  moveXZ:'M2 16l10 5 10-5M2 11l10 5 10-5-10-5zM6 6l-4 2v4m16-6 4 2v4',
  rotate:'M20 9a8 8 0 1 0 0 7M20 4v5h-5M12 10v4m-2-2h4',
  scale:'M3 13V4h9m7 8v8h-8M4 14h6v6H4zM15 3h6v6h-6zM10 14l5-5',
  hand:'M7 14V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-6a1.5 1.5 0 0 1 3 0v7-4a1.5 1.5 0 0 1 3 0v7q0 6-6 6h-2q-3 0-5-4l-3-5q1-2 4 2',
  grid:'M4 3v18m8-18v18m8-18v18M3 4h18M3 12h18M3 20h18',
  axis:'M6 4v14h14M3 7l3-3 3 3m8 8 3 3-3 3M6 18l11-11',
  snap:'M5 4v10a7 7 0 0 0 14 0V4h-4v10a3 3 0 0 1-6 0V4zM5 9h4m6 0h4',
  play:'M6 4v16l14-8z', pause:'M7 5h3v14H7zm7 0h3v14h-3z', stop:'M6 6h12v12H6z',
  step:'M5 5v14l11-7zM19 5v14', back:'M19 5v14L8 12zM5 5v14',
  undo:'m8 5-5 5 5 5M3 10h10q7 0 7 8', redo:'m16 5 5 5-5 5m5-5H11q-7 0-7 8',
  save:'M4 4h13l3 3v13H4zM8 4v6h8V4M8 20v-6h8v6', reset:'M5 6v5h5M5 11a7 7 0 1 1 2 6',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  float:'M13 5h7v7M20 5l-9 9M9 6H4v14h14v-5',
  camera:'M3 6h12v12H3zM15 10l6-4v12l-6-4',
  layers:'m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
  visible:'M2 12Q12-2 22 12 12 26 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  invisible:'M3 3l18 18M8 6q7-3 14 6l-3 4m-3 2q-7 3-14-6l3-4',
  focus:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  search:'M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0m-2 5 6 6',
  more:'M5 12h.1m6.9 0h.1m6.9 0h.1', down:'m6 9 6 6 6-6', right:'m9 6 6 6-6 6',
  close:'M6 6l12 12M18 6 6 18', plus:'M5 12h14M12 5v14', check:'m4 12 5 5L20 6',
  link:'m9 8 3-3a5 5 0 0 1 7 7l-3 3m-1 1-3 3a5 5 0 0 1-7-7l3-3m1 6 6-6',
  globe:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',
  warning:'M12 3 2 20h20zM12 9v5m0 3v.1', info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v6m0-10v.2',
  gear:'m9 5 1-3h4l1 3 3 1 3 1 1 4-2 2v2l1 3-3 2-3-1-2 3h-3l-1-3-3-1-3-1-1-4 2-2v-1L3 7l3-2zM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v7l4 2',
  arrow:'M4 20 20 4M9 4h11v11', rect:'M3 5h18v14H3z', loop:'M3 12V7h16l-3-3m3 3-3 3m5 2v5H5l3 3m-3-3 3-3',
  bookmark:'M6 4h12v17l-6-4-6 4z', sound:'M3 10h4l5-5v14l-5-5H3zM16 8q4 4 0 8m3-11q6 7 0 14',
  mute:'M3 10h4l5-5v14l-5-5H3zM16 9l6 6m0-6-6 6',
};
export const titles = {tree:'场景层级',inspector:'检查器',assets:'资源',feedback:'反馈',timeline:'时间轴',console:'控制台',history:'修改历史'};
export const $ = (s, root=document)=>root.querySelector(s);
export const $$ = (s, root=document)=>Array.from(root.querySelectorAll(s));
export const esc = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
export const icon = (name,size=16)=>'<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="'+(['play','pause','stop'].includes(name)?'currentColor':'none')+'" stroke="currentColor" stroke-width="'+(name==='more'?3.5:1.7)+'" stroke-linecap="round" stroke-linejoin="round"><path d="'+(paths[name]||paths.file)+'"/></svg>';
export const btn = (id, name, label, text='', cls='', attrs='')=>'<button data-action="'+esc(id)+'" title="'+esc(label)+'" aria-label="'+esc(label)+'" class="'+cls+'" '+attrs+'>'+(name?icon(name):'')+esc(text)+'</button>';
export const clamp = (x,min,max)=>Math.max(min,Math.min(max,x));
export const num = x=> typeof x==='number'? Number(x.toFixed(4)):x;
export const ptr = text=>String(text).replace(/~/g,'~0').replace(/\//g,'~1');
export const clock = tick=>[Math.floor(tick/3600),Math.floor(tick/60)%60,tick%60].map(n=>String(n).padStart(2,'0')).join(':');
export const uid = ()=>crypto.randomUUID();
// Chromium can reuse decoded images and audio across mounts, even with no-store.
export const fileUrl = (name,tag)=>'resource/'+name.split('/').map(encodeURIComponent).join('/')+
  (tag?'?v='+encodeURIComponent(tag):'');
export const clientId=uid();
export async function api(path,data={}) {
  const headers={'Content-Type':'application/json','Ifscape-Document':'viewport-v2'};
  const res=await fetch(path,{method:'POST',headers,body:JSON.stringify({...data,clientId})});
  if (!res.ok) throw Error('本地服务不可用 '+res.status);
  const offset=res.headers.get('Ifscape-Frame-Offset');
  let reply;
  if(offset!==null){
    const data=await res.arrayBuffer(),start=Number(offset);
    if(!Number.isSafeInteger(start)||start<1||start>=data.byteLength)throw Error('原生预览数据长度错误。');
    reply=JSON.parse(new TextDecoder().decode(new Uint8Array(data,0,start)));
    const {width:w,height:h,format,origin}=reply.previewFrame||{};
    if(format!=='rgba8'||origin!=='top-left'||!Number.isInteger(w)||!Number.isInteger(h)||
       w<1||w>4096||h<1||h>4096||w*h*4!==data.byteLength-start)throw Error('原生预览尺寸或格式错误。');
    reply.image=new ImageData(new Uint8ClampedArray(data,start),w,h);
  }else reply=await res.json();
  if(!reply.ok) {const ex=Error(reply.error?.message||'操作失败'); ex.info=reply.error;throw ex;}
  const state=path==='sync'?reply.state:reply,doc=state?.document,patch=state?.editPatch;
  // Root inspector fields are already in world space. The native preview
  // supplies transformed children, including descendants moved by a parent.
  if(doc?.rawEntityCount!==undefined){
    doc.world={...doc.values.entities,...doc.world};
    if(doc.originalWorld)doc.originalWorld={...doc.source.entities,...doc.created,...doc.originalWorld};
  }
  if(patch?.rawEntityCount!==undefined){
    const roots=Object.entries(patch.values.entities).filter(([,row])=>!row.parent);
    patch.world={...Object.fromEntries(roots),...patch.world};
  }
  if(doc?.sharedBaseline===true){
    // Field edits replace the affected values and world rows. The source
    // remains the snapshot received when the document was clean.
    doc.source=doc.values;
    doc.originalWorld=doc.world;
    delete doc.sharedBaseline;
  }
  return reply;
}
export function errorLabel(err) {
  const codes={stale_revision:'已有新修改，已刷新。请重新操作。', no_session:'本机会话已结束。', source_conflict:'源文件已变更，修改已保留。', invalid_scene:'场景校验未通过。'};
  return codes[err.info?.code]||err.message||String(err);
}
