// Compare the exact same opening poses through the player's observation camera.
// Only the reviewed recipe is sent back. Never accept browser-generated entity data.
import {$,$$,num,esc,uid,errorLabel} from './ui.js';
import {Trial,showTrial} from './trial.js';
import {Guides} from './guides.js';
import {add,sub,mul,boxCorners} from './geometry.js';

export const showModelSwap=(app,source)=>showTrial(app,ModelSwap,source);

const controls=[
  ['anchor','固定位置',[['base','底面中心'],['origin','对象原点'],['center','包围盒中心']]],
  ['fit','调整大小',[['height','等比匹配高度'],['bounds','按原长宽高拉伸'],['scale','保留原缩放']]],
  ['collision','碰撞体',[['preserve','留在原处'],['follow','随对象变换'],['fit','贴合新网格']]],
  ['materials','材质槽',[['keep','保留现有覆盖'],['clear','清除实例覆盖']]],
  ['motion','开局动作',[['keep','保留原片段'],['detach','停止开局动作与过渡']]]
];
const point=v=>v.map(x=>num(x)).join('　');
const short=name=>name.split('/').at(-1);
function warnings(issues){
  const grouped=new Map();
  for(const issue of issues){
    const {message,level,id,code,slots,clips,file,fields,joints,parent}=issue;
    const validation=(issue.details?.issues||[]).slice(0,3).map(i=>i.path+' '+i.message);
    const detail=[...(slots||clips||fields||joints||[]),file,parent,...validation].filter(Boolean).join(' · ');
    const key=JSON.stringify([message,code,level,detail]);
    if(!grouped.has(key))grouped.set(key,{message,level,detail,ids:[]});
    if(id)grouped.get(key).ids.push(id);
  }
  return [...grouped.values()].map(({message,level,detail,ids})=>
    `<li class="${level}"><strong>${level==='error'?'需处理':'核对'} · ${esc(ids[0]||'整组')}${ids.length>1?' 等 '+ids.length+' 项':''}</strong>
      ${esc(message)}${detail?'<code>'+esc(detail)+'</code>':''}</li>`).join('');
}

class ModelSwap extends Trial{
  title='试换模型';
  beforeName='原模型';
  canFrame=true;
  aimHint='Alt 单击切换辅助线';
  tabs=[];
  serial=0;
  guides=true;
  prefix='trial-'+uid();
  static async prepare(app,source){
    const ids=app.state.selectedIds;
    if(!ids.length||!ids.every(id=>app.state.document.values.entities[id]))
      throw Error('请先在当前场景选中带网格的对象。');
    let problem;
    const result=await app.op('plan',{replace:{ids,source},scene:app.state.editorScene},app.state.revision,
      error=>{problem=error;});
    if(!result)throw problem||Error('无法生成试换预览。');
    return result;
  }
  constructor(app,report){
    super(app);
    if(!report||report.revision!==this.s.revision||report.scene!==this.s.editorScene)
      throw Error('选择已变化，请重新试换。');
    this.original=report;
    this.hasMotion=report.replace.ids.some(id=>{
      const mesh=this.s.document.values.entities[id].mesh;
      return mesh?.animation||mesh?.blendAnimation;
    });
    this.reset();
    this.header=`<div class="swap-title"><strong>${esc(short(report.replace.source))}</strong>
      <span>${report.replace.ids.length} 个对象</span></div>`;
    this.camera=this.initialCamera=this.focusCamera();
    this.initialSource='custom';
  }
  reset(){
    this.report=this.original;
    this.waiting=false;
    this.confirmed=false;
    this.serial++;
  }
  focusCamera(){
    const items=this.report.items;
    if(!items.length)return this.camera;
    const points=items.flatMap(r=>[r.before,r.after].flatMap(({center,size})=>
      boxCorners([sub(center,mul(size,.5)),add(center,mul(size,.5))])));
    const middle=[0,1,2].map(i=>{
      const values=points.map(p=>p[i]);
      return (Math.min(...values)+Math.max(...values))*.5;
    });
    return this.player.observer.fitCamera(this.camera,middle,points);
  }
  bindFields(){
    this.desk.classList.add('swap-desk');
    this.panel.onchange=e=>{
      const input=e.target;
      if(input.dataset.swap)this.review();
      if(input.id==='swapAccept'){this.confirmed=input.checked;this.schedule();}
      if(input.id==='swapGuides'){this.guides=input.checked;this.baseCamera=null;this.schedule();}
      if(input.id==='swapItem')this.measure();
    };
  }
  bindFrame(){
    super.bindFrame();
    $('#lightSplit').click();
  }
  pickAt(){
    $('#swapGuides').click();
  }
  fields(){
    this.panel.innerHTML=controls.filter(([key])=>key!=='motion'||this.hasMotion).map(([key,label,options])=>
      `<label class="swap-choice">${label}<select data-swap="${key}">${options.map(([v,t])=>
        `<option value="${v}"${this.report.replace[key]===v?' selected':''}>${t}</option>`).join('')}</select></label>`
    ).join('')+
      `<label class="swap-check"><input id="swapGuides" type="checkbox" ${this.guides?'checked':''}>显示落点和碰撞轮廓</label>
       <div id="swapReview"></div>`;
    this.summary();
  }
  summary(){
    const {items,skipped,issues,canApply}=this.report;
    $('#lightWipe span:last-of-type').textContent=canApply?'试换':'原模型 · 待核对';
    const chosen=$('#swapItem')?.value||this.id;
    $('#swapReview').innerHTML=`
      ${items.length?`<label class="swap-choice">核对对象<select id="swapItem">${items.map(r=>
        `<option value="${esc(r.id)}"${chosen===r.id?' selected':''}>${esc(r.id)}</option>`).join('')}</select></label>
        <div id="swapMeasure"></div>`:''}
      ${skipped.length?'<p>跳过同一模型 '+skipped.length+' 项</p>':''}
      <ul>${warnings(issues)}</ul>
      ${!canApply?'<p class="error">有待处理的绑定，画面只显示原模型。</p>':
        issues.length?`<label class="swap-check"><input type="checkbox" id="swapAccept" ${this.confirmed?'checked':''}>已核对本轮变更</label>`:''}
      <p class="hint">按场景开局变换与绑定边界估算。脚本里的节点名、运行中换装需另行检查。不会修改模型或预制件源文件。</p>`;
    this.measure();
    this.schedule();
  }
  measure(){
    const item=this.report.items.find(r=>r.id===$('#swapItem')?.value);
    if(!item)return;
    const {before,after,collision}=item;
    const data=(label,value)=>`<dt>${label}</dt><dd>${esc(value)}</dd>`;
    $('#swapMeasure').innerHTML=`<code>${esc(before.model)}</code><dl>
      ${data('原尺寸',point(before.size))}${data('新尺寸',point(after.size))}
      ${data('固定点',point(before.anchor))}
      ${collision?data('原碰撞',point(collision.before))+data('新碰撞',point(collision.after)):''}
      </dl><small>世界坐标 · 米</small>`;
  }
  async review(){
    const serial=++this.serial;
    const replace={...this.report.replace};
    for(const input of $$('[data-swap]',this.panel))replace[input.dataset.swap]=input.value;
    this.waiting=true;
    this.confirmed=false;
    this.apply.disabled=true;
    this.notice.textContent='正在核对引用…';
    $('#swapReview').replaceChildren();
    const result=await this.app.op('plan',{scene:this.s.editorScene,replace},this.s.revision,
      error=>{if(serial===this.serial)this.fail(errorLabel(error));});
    if(!result||serial!==this.serial||!this.desk.isConnected)return;
    this.waiting=false;
    if(this.stale()||result.revision!==this.s.revision){this.guard();return;}
    this.report=result;
    this.summary();
  }
  entity(item,before){
    const old=this.s.document.values.entities[item.id];
    return before?old:{...old,...item};
  }
  request(before){
    const request=this.baseRequest(),items=this.report.items;
    if(!items.length||!this.report.canApply)return request;
    request.hidden=[...new Set([...request.hidden,...items.map(r=>r.id)])];
    request.additions=items.map((r,i)=>{
      const {parent,position,rotation,scale,mesh,light,probe}=this.entity(r,before);
      return {id:this.prefix+'-'+i,parent,position,rotation,scale,mesh,light,probe};
    });
    request.previews=items.filter(r=>Object.hasOwn(this.live.entities,r.id)).map(r=>{
      const {position,rotation,scale}=this.entity(r,before);
      return {id:r.id,position,rotation,scale};
    });
    if(!request.previews.length)delete request.previews;
    return request;
  }
  referenceRequest(){return this.request(true);}
  proposal(){
    const {canApply,items,issues}=this.report;
    const ready=canApply&&(!issues.length||this.confirmed)&&!this.waiting;
    return {request:this.request(!canApply),changes:ready?items.map(i=>i.id):[],
      hint:this.waiting?'正在核对引用…':!canApply?'需先处理右侧的绑定问题。':
        !ready?'请在右侧核对变更后再应用。':'试换 '+items.length+' 个模型，应用后可整体撤销。'};
  }
  async render(request,canvas){
    const result=await this.player.draw(request,canvas,undefined,{preview:true});
    if(!this.guides||this.again||!this.desk.isConnected)return result;
    const guides=new Guides(this.player.observer,canvas);
    guides.viewpoint(this.camera,canvas.width/(this.frame.clientWidth||canvas.width));
    const before=canvas===this.before||!this.report.canApply;
    const rows=Object.fromEntries(this.report.items.map(r=>[r.id,this.entity(r,before)]));
    guides.colliders(rows,new Set(),Object.keys(rows),null);
    for(const r of this.report.items)guides.dot(guides.lens.project(r.before.anchor),5,'#112330','#ffcf8b');
    return result;
  }
  async commit(){
    if(this.waiting||this.apply.disabled||this.saving||this.stale()){this.guard();return;}
    this.saving=true;
    this.apply.disabled=true;
    const {replace,planHash,scene}=this.report;
    const result=await this.app.op('compose',{replace,planHash,scene,acceptWarnings:this.confirmed},this.s.revision,
      error=>this.fail(errorLabel(error)));
    this.saving=false;
    if(!result||!this.desk.isConnected)return;
    this.dialog.close();
    this.app.toast('已试换 '+result.replaced.length+' 个模型到草稿。Ctrl + Z 整体撤销。');
  }
}
