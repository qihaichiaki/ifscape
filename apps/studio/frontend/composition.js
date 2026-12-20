// The browser asks the same planner as the CLI for stable IDs, copied
// descendants and local transforms. Only the final compose changes the draft.
import {$,$$,btn,esc,num,errorLabel} from './ui.js';
import {boxCorners,navigateCamera} from './geometry.js';
import {bounds} from './staging.js';
import {Guides} from './guides.js';

function errorText(error){
  const info=error.info;
  if(info?.code==='too_many_entities'&&info.size)return errorLabel(error)+' 每份有 '+info.size+' 个对象。';
  return errorLabel(error);
}

export async function compose(app,action){
  const {player}=app,scene=player.observer;
  if(!player.api||!player.last||scene.drag||$('#modal').open)return;
  if(app.review.active){app.toast('先结束回看，再编辑场景。');return;}
  scene.cancelPlace();scene.exitFlight();
  await scene.finishView();
  await app.queue;
  if(app.state.view.mode==='game'&&!await app.op('view',{mode:'scene'}))return;
  const s=app.state,ids=s.selectedIds;
  if(s.dimension!=='3d'||!ids.length||!ids.every(id=>Object.hasOwn(s.document.values.entities,id))){
    app.toast('请先选择场景中的三维对象。');return;
  }
  if(s.content!==player.content||player.last.scene!==s.editorScene){
    app.toast('请先回到当前草稿的开局场景。',true);return;
  }
  const child=ids.map(id=>s.document.instances?.[id]).find(m=>m?.path&&!ids.includes(m.root));
  if(child){
    app.toast('请在检查器返回实例根 '+child.root+'，再整组复制或移除。');
    return;
  }
  if(!player.native||player.playing||player.stopped)await player.operate('pause');
  if(action==='duplicate'){
    const result=await app.op('compose',{copy:{ids}},s.revision);
    if(result&&!player.failure){
      app.docks.show('inspector');
      app.toast('已原位复制 '+result.created.length+' 个对象。当前选中副本。');
    }
  }else if(action==='remove')await remove(app,s);
  else array(app,s);
}

async function remove(app,s){
  const args={remove:{ids:s.selectedIds,subtree:true}},plan=await app.op('plan',args);
  if(!plan||app.state.revision!==s.revision||plan.revision!==s.revision||$('#modal').open)return;
  const n=plan.removals.length,extra=n-s.selectedIds.length;
  const list=plan.removals.map(id=>`<li><code>${esc(id)}</code>${s.selectedIds.includes(id)?'':' <small>子对象</small>'}</li>`).join('');
  app.modal('从场景草稿移除 '+n+' 个对象',`
      ${extra?`<p class="warning">包含 ${extra} 个未直接选中的子对象。</p>`:''}
      <ul class="remove-list scroll">${list}</ul>
      <p>资源文件和预制体定义会保留。脚本和自定义属性中的 ID 引用需另行核对。</p>
      <p class="hint">Ctrl + Z 可恢复。保存前请检查试玩结果。</p><div class="error" id="removeError"></div>`,
    btn('dismiss','','取消','取消')+btn('confirmRemove','','确认从草稿移除','移除 '+n+' 项','danger'));
  const apply=$('#modal [data-action="confirmRemove"]'),error=$('#removeError');
  apply.onclick=async()=>{
    apply.disabled=true;
    if(await app.op('compose',args,s.revision,e=>error.textContent=errorText(e)))$('#modal').close();
  };
}

function array(app,s){
  const {player}=app,scene=player.observer,ids=s.selectedIds,doc=s.document.values.entities;
  const size=bounds(scene,doc,ids).size,spacing=i=>Math.ceil(Math.max(size[i]*1.15,.25)*4)/4;
  const field=(label,id,value,attrs)=>`<label>${label}<input id="${id}" type="number" value="${value}" ${attrs}></label>`;
  app.modal('沿世界轴复制 · '+ids.length+' 个所选项',`
    <div class="catalog-stage array-mat"><canvas id="arrayView" aria-label="阵列预览"></canvas>
      <small>拖动环绕 · 双击复位</small></div>
    <div class="stage-row" id="arrayAxes">
      ${['X','Y','Z'].map((name,i)=>`<button data-axis="${i}">沿 ${name}</button>`).join('')}
      <button id="arrayReverse">反向</button><button id="arrayCamera">当前镜头</button>
    </div>
    <div class="catalog-params">
      ${field('新增份数','arrayCount',3,'min="1" max="64" step="1"')}
      ${['X','Y','Z'].map((axis,i)=>field('步进 '+axis,'array'+axis,i?0:spacing(0),'step="any"')).join('')}
    </div>
    <p id="arrayResult" aria-live="polite"></p>
    <p class="hint">每份保留子层级、预制体、自定义属性和碰撞。自动更新复制组内的父对象 ID，其他引用请自行核对。线框显示副本的碰撞体。</p>`,
    btn('dismiss','','取消','取消')+btn('applyArray','plus','添加到场景草稿','添加到草稿','primary','disabled'));
  const modal=$('#modal'),canvas=$('#arrayView'),count=$('#arrayCount'),fields=$$('#modal .catalog-params input').slice(1);
  const apply=$('#modal [data-action="applyArray"]'),message=$('#arrayResult'),changeView=$('#arrayCamera');
  const {width,height}=player.canvas;
  canvas.width=width;canvas.height=height;
  let args,plan,timer,serial=0,full=true,camera;
  const valid=()=>modal.open&&canvas.isConnected&&s.copy===app.state.copy&&s.revision===app.state.revision&&
    !player.playing&&player.content===s.content;
  const error=text=>{apply.disabled=true;message.className='error';message.textContent=text;};
  const stale=()=>error('工作区已变动，请重新打开阵列。');
  let painting=false,changed=false;
  async function paint(reset=false){
    if(!valid())return stale();
    if(!plan)return;
    const entries=Object.fromEntries(plan.visuals.map(row=>[row.id,{...row,body3d:plan.bodies?.[row.id]}]));
    if(reset){
      camera=scene.camera();
      if(full){
        const box=bounds(scene,{...doc,...entries},[...ids,...Object.keys(entries)]);
        camera=scene.fitCamera(camera,box.center,boxCorners([box.lo,box.hi]));
      }
    }
    changed=true;
    if(painting)return;
    painting=true;
    try{
      const turn=serial;
      changed=false;
      await player.draw({op:'observe',camera3d:camera,hidden:scene.hidden(),additions:plan.visuals},canvas);
      if(!valid()||turn!==serial||changed)return;
      if(Object.keys(plan.bodies||{}).length){
        const guides=new Guides(scene,canvas);
        guides.viewpoint(camera,width/(canvas.clientWidth||width));
        guides.colliders(entries,new Set(),[],null);
      }
      const step=args.copy.step.map(num);
      message.className='';
      message.textContent='将新增 '+plan.additions.length+' 个对象　·　每份步进 [ '+step.join(', ')+' ]'+
        (step.every(v=>v===0)?'　·　副本会重叠':'')+
        (plan.visualCount>plan.visuals.length?'　·　预览只显示前 64 个节点':'');
      apply.disabled=false;
    }catch(e){error(errorText(e));}
    finally{painting=false;if(changed&&valid())paint();}
  }
  async function update(){
    const turn=++serial;
    plan=null;
    apply.disabled=true;
    clearTimeout(timer);
    const step=fields.map(f=>f.valueAsNumber);
    const copies=count.valueAsNumber;
    if(!Number.isInteger(copies)||copies<1||copies>64||!step.every(Number.isFinite))
      return error('请填写 1 到 64 的整数份数和有效步进。');
    const request={copy:{ids,count:copies,step}};
    message.textContent='正在核对层级…';
    timer=setTimeout(async()=>{
      if(!valid())return stale();
      const reply=await app.op('plan',request,s.revision,e=>{if(turn===serial)error(errorText(e));});
      if(turn!==serial||!reply)return;
      if(!valid()||reply.revision!==s.revision)return stale();
      args=request;plan=reply;
      paint(true);
    },90);
  }
  for(const field of [count,...fields])field.oninput=update;
  for(const button of $$('#arrayAxes [data-axis]'))button.onclick=()=>{
    fields.forEach((field,i)=>field.value=i===+button.dataset.axis?spacing(i):0);
    update();
  };
  $('#arrayReverse').onclick=()=>{for(const field of fields)field.value=-field.valueAsNumber;update();};
  changeView.onclick=()=>{full=!full;changeView.textContent=full?'当前镜头':'完整阵列';paint(true);};
  canvas.ondblclick=()=>paint(true);
  canvas.onpointerdown=e=>{
    if(e.button!==0||!camera||!plan)return;
    canvas.setPointerCapture(e.pointerId);
    const start=camera;
    canvas.onpointermove=move=>{
      const u=width/canvas.clientWidth;
      camera=navigateCamera(start,'orbit',(move.clientX-e.clientX)*u,(move.clientY-e.clientY)*u,width,height,u);
      paint();
    };
  };
  canvas.onlostpointercapture=()=>canvas.onpointermove=null;
  apply.onclick=async()=>{
    if(!valid())return stale();
    const count=plan.additions.length;
    apply.disabled=true;
    if(await app.op('compose',args,s.revision,e=>error(errorText(e)))){
      modal.close();
      if(!player.failure)app.toast('已添加 '+count+' 个对象，Ctrl + Z 整体撤销。');
    }
  };
  modal.addEventListener('close',()=>{serial++;clearTimeout(timer);},{once:true});
  update();
}
