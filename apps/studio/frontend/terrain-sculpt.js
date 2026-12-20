import {$,$$,btn,errorLabel} from './ui.js';
import {paint} from './native-player.js';
import {fit} from './player.js';
import {layoutFog} from './staging.js';
import {cursor} from './terrain-cursor.js';
import {layout,palette} from './terrain-palette.js';
import {exchange} from './terrain-share.js';
import {contacts} from './terrain-contacts.js';

export function canSculpt(app){
  const match=app.state?.editorScene?.match(/^scenes\/([^/]+)\/main\.json$/);
  return !!(match&&app.player.native&&app.panels.catalog.files.has('assets/terrain/'+match[1]+'/base.png'));
}

function mapCamera(base,grid,aspect){
  const [x,y,z]=grid.origin,[w,h,d]=grid.size;
  const center=[x+w*.5,y,z+d*.5],lift=h+Math.max(w,d)*.1+2;
  return {...base,ortho:true,eye:[center[0],y+lift,center[2]],target:center,up:[0,0,-1],
    height:Math.max(w/aspect,d)*1.025,far:lift*2,near:.05,aperture:0};
}

export async function sculpt(app,mount,legacyRecipe){
  const state=app.state;
  if(state.dirty)return app.toast('请先保存当前场景草稿，再雕刻地形。',true);
  app.modal('雕刻地形　·　'+state.editorScene,layout(),
    `<span id="sculptStatus" role="status"></span>${btn('dismiss','','放弃本轮笔迹','取消')}
     <button class="primary" id="sculptSave" disabled>另存并打开</button>`);
  const dialog=$('#modal'),own=$('.sculpt'),canvas=$('#sculptView'),guide=$('#sculptGuide');
  const {width,height}=app.player.canvas;
  for(const c of [canvas,guide]){c.width=width;c.height=height;}
  const resize=new ResizeObserver(()=>fit(canvas,$('.sculpt-scene',own)));
  resize.observe($('.sculpt-scene',own));
  let grid,fields,busy=true,writing=false,drag=false,ready=false,original=false,view='current';
  let drawing=false,next=false,version=0,camera=state.editorCamera;
  const history=[{strokes:[],follow:[],replant:[]}];
  let index=0,editing=false;
  const status=$('#sculptStatus'),active=()=>dialog.open&&own.isConnected;
  const save=$('#sculptSave'),undo=$('#sculptUndo'),redo=$('#sculptRedo'),before=$('#sculptBefore');
  const badge=$('#sculptBadge');
  const fog=layoutFog($('#sculptFog'),canvas,draw);
  const say=(text,error=false)=>{
    status.textContent=text;status.title=text;status.classList.toggle('error',error);
  };
  const fail=e=>say(e.info?.file?e.message+'　'+e.info.file:e.message||errorLabel(e),true);
  const release=draft=>{if(draft)app.op('terrain.view',{draft,release:true},undefined,()=>{});};
  const viewArgs=()=>({draft:grid.draft,ticket:grid.ticket,camera3d:camera,original,...fog(view,camera)});
  const point=cursor(canvas,guide.getContext('2d'),{
    camera:()=>camera,
    ready:()=>ready&&!busy&&!editing,
    zoomable:()=>!!fields&&!busy&&!editing,
    original:()=>original,
    pick:(at,trace)=>app.op('terrain.view',{...viewArgs(),point:at,...(trace?{trace}:{radius:fields.radius()})},undefined,fail),
    read:hit=>fields.read(hit),
    miss(id,painting){
      fields.read();
      $('#sculptInspect',own).textContent=(painting?'已取消这笔。':'')+(id?'指向 '+id+'，请点地面。':'请将指针移到地形上。');
    },
    move:cam=>{camera=cam;draw();},
    drag:value=>{drag=value;buttons();},
    brush:()=>original?null:fields.brush(),
    commit:stroke=>change([...history[index].strokes,stroke])
  });
  const setEditing=mode=>{
    editing=mode;
    point.clear();
    if(fields)fields.read();
    $('#sculptHint',own).hidden=!!mode;
    if(mode)$('#sculptInspect',own).textContent=mode==='follow'?
      '点击画面或勾选列表。橙点是物件原点，绿点是新位置。':'试算只影响预览。返回画笔可继续绘制。';
    buttons();
  };
  const updateOffer=exchange(app,dialog,{
    active,fail,say,basis:()=>grid?.basis,
    preview:proposal=>app.op('terrain.view',{...viewArgs(),proposal},undefined,fail),
    editing:value=>setEditing(value?'share':false),
    replace:(rows,proposal)=>change(rows,undefined,proposal)
  });
  const ground=contacts(app,{
    active,say,fail,camera:()=>camera,grid:()=>grid,
    editing:value=>setEditing(value?'follow':false),
    pick:point=>app.op('terrain.view',{...viewArgs(),point},undefined,fail),
    apply:(follow,replant)=>change(history[index].strokes,undefined,undefined,follow,replant)
  });

  function buttons(){
    const count=history[index].strokes.length;
    const disabled=busy||!fields||drag||editing;
    own.setAttribute('aria-busy',String(busy||drawing));
    canvas.dataset.ready=String(ready&&!busy);
    canvas.dataset.count=count;
    undo.disabled=disabled||!index;redo.disabled=disabled||index>=history.length-1;
    const review=busy||!fields||drag||!ready||original;
    $('#sculptShare',own).disabled=review||editing==='follow';
    ground.update(review||editing==='share');
    $('#sculptFog',own).inert=editing;
    $('#sculptExchange',own).inert=busy;
    before.disabled=disabled||!count;
    before.classList.toggle('on',original);
    before.textContent=original?'返回修改':'对照原图';
    $('#sculptTop',own).disabled=$('#sculptCurrent',own).disabled=disabled;
    $('#sculptBrush',own).inert=disabled;
    save.disabled=disabled||original||!ready||!grid?.authored;
    for(const b of $$('[data-action="dismiss"]',dialog))b.disabled=writing;
    if(fields)$('#sculptGrid',own).textContent=`${count} 笔　·　${grid.dirty.length} / ${grid.tiles[0]*grid.tiles[1]} 块待重建`;
  }

  async function draw(){
    if(!active()||!grid)return;
    point.clear();
    fields.read();
    next=true;ready=false;version++;
    if(drawing)return;
    drawing=true;buttons();
    try{
      while(next&&active()){
        const n=version;
        next=false;
        const frame=await app.op('terrain.view',viewArgs(),undefined,fail);
        if(!frame||!active()||next)continue;
        await paint(canvas,frame.image,undefined,()=>version===n&&active());
        if(!active()||next)continue;
        ready=true;
        badge.textContent=(original?'原地形':view==='top'?'俯视':'场景试算')+
          (frame.stride>1?`　·　地形简化 1/${frame.stride}`:'')+
          (frame.remote?`　·　补入 ${frame.remote} 块地表`:'');
        badge.title=frame.remote?'仅预览远处地形。地块内其他物件按开局范围加载。':'';
        badge.classList.toggle('before',original);
        canvas.dataset.staged=frame.staged;
      }
    }catch(e){fail(e);}
    finally{drawing=false;if(active())buttons();}
  }

  async function change(rows,restore,proposal,follow=history[index].follow,replant=history[index].replant){
    if(busy||!active()||drag)return;
    busy=true;point.clear();buttons();
    const result=await app.op('terrain.sculpt',{draft:grid.draft,strokes:rows,proposal,follow,replant},undefined,fail);
    if(!active())return;
    busy=false;
    if(!result){buttons();return;}
    if(restore!==undefined)index=restore;
    else if(grid.ticket!==result.ticket){
      history.splice(++index,Infinity,{strokes:rows,follow,replant});
      if(history.length>513){history.shift();index--;}
    }
    grid=result;original=false;
    updateOffer();
    const pixels=grid.changed.at(-1);
    say(!rows.length?'已回到原始地形。':!pixels?'这笔未改变格点，请调整半径或高度。':
      `末笔改变 ${pixels.toLocaleString()} 个格点。${grid.globalUnit?'全图高度精度已同步。':'原件与入口保持不变。'}`);
    draw();
    return true;
  }

  function angle(top){
    view=top?'top':'current';
    $('#sculptTop').classList.toggle('on',top);
    $('#sculptCurrent').classList.toggle('on',!top);
    camera=top?mapCamera(state.editorCamera,grid,width/height):state.editorCamera;
    draw();
  }
  $('#sculptCurrent').onclick=()=>angle(false);
  $('#sculptTop').onclick=()=>angle(true);
  before.onclick=()=>{original=!original;draw();};
  const restore=n=>change(history[n].strokes,n,undefined,history[n].follow,history[n].replant);
  undo.onclick=()=>restore(index-1);
  redo.onclick=()=>restore(index+1);
  save.onclick=async()=>{
    if(save.disabled)return;
    const out=$('#sculptOut').value.trim();
    if(!out)return say('请输入新场景目录，例如 scenes/valley_02。',true);
    writing=busy=true;buttons();
    say('正在校对源图并生成新场景…');
    const args={draft:grid.draft,...history[index],out};
    const check=out===grid.out?grid:await app.op('terrain.sculpt',args,undefined,fail);
    const result=check&&await app.op('terrain.derive',{...args,ticket:check.ticket},check.revision,fail);
    writing=busy=false;
    if(!result){if(check)grid=check;buttons();return;}
    grid=null;
    dialog.close();
    await mount(app,result);
  };

  function key(e){
    if(!fields||!active()||editing||e.target.tagName==='INPUT')return;
    if(e.ctrlKey&&['KeyZ','KeyY'].includes(e.code)){
      e.preventDefault();e.stopPropagation();
      (e.code==='KeyY'||e.shiftKey?redo:undo).click();
    }else if(['BracketLeft','BracketRight'].includes(e.code)&&!drag){
      e.preventDefault();
      fields.adjust(e.code==='BracketLeft'?.8:1.25);
    }
  }
  function cancel(e){
    if(writing||drag)e.preventDefault();
    if(drag)point.cancel();
  }
  dialog.addEventListener('keydown',key);
  dialog.addEventListener('cancel',cancel);
  dialog.addEventListener('close',()=>{
    resize.disconnect();
    dialog.removeEventListener('keydown',key);
    dialog.removeEventListener('cancel',cancel);
    point.clear();release(grid?.draft);
  },{once:true});

  async function open(recipe){
    buttons();
    say('正在核对地形配方、图层和地块…');
    let error;
    const result=await app.op('terrain.sculpt',{keep:true,recipe},undefined,e=>{error=e;});
    if(!active()){release(result?.draft);return;}
    if(!result){
      fail(error);badge.textContent='等待匹配的源配方';
      if(error?.info?.code==='need_recipe'){
        $('#sculptSource').hidden=false;
        const list=await app.op('terrain.sources',{only:'sources',limit:100},undefined,fail);
        if(!active()||!list)return;
        const choices=list.items.map(i=>i.file).filter(f=>f.endsWith('.json'));
        const field=$('#sculptRecipe');
        for(const f of choices)$('#sculptRecipes').append(new Option(f,f));
        field.value=legacyRecipe||choices[0]||'';
        $('#sculptLoad').onclick=()=>open(field.value);
      }
      return;
    }
    grid=result;
    $('#sculptSource').hidden=true;
    fields=palette(grid,()=>point.update());
    say('松开鼠标试算一笔，撤销和重做仅影响本轮笔迹。');
    busy=false;
    await draw();
  }
  await open();
}
