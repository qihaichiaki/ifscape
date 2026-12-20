// Compare a sparse Body3D proposal to the opening document at one frozen
// player frame. Never advance physics or write back observed transforms.
import {$,$$,num,icon,esc,errorLabel} from './ui.js';
import {same,showTrial,Trial} from './trial.js';
import {add,sub,mul,bodyFrame,bodyExtent,boxCorners,round,rotation,inverseVec} from './geometry.js';
import {Guides} from './guides.js';
import {BodyHandles,dimension} from './collision-handles.js';
import {meshModel,meshCorners,surfaceAt,modelLimit} from './collision-mesh.js';

const shapes={box:'盒体',sphere:'球体',capsule:'胶囊',mesh:'静态网格'};
const types={static:'静态',kinematic:'运动学',dynamic:'动态'};
const zero=[0,0,0];
const fit=(row,shape)=>({shape,size:row.fit[shape],offset:zero,localOffset:row.fit.localOffset});
const fitted=row=>row.fit.box?fit(row,'box'):{};
const changed=row=>!same(row.body3d,row.draft);

export async function showCollision(app){
  if(app.scenes.foreign||app.review.active){app.toast('请先回到编辑场景。');return;}
  await app.player.observer.finishView();
  await app.queue;
  const {selectedIds,document,dimension}=app.state;
  if(!selectedIds.length||dimension!=='3d')return;
  const all=document.values.entities;
  const roots=[...new Set(selectedIds.map(id=>{
    while(all[id]?.parent)id=all[id].parent;
    return id;
  }))];
  if(!same(roots,selectedIds)){
    await app.selectMany(roots);
    if(!same(roots,app.state.selectedIds))return;
  }
  const data=await app.op('colliders',{ids:roots,suggest:true});
  if(data)await showTrial(app,CollisionDesk,data);
}

class CollisionDesk extends Trial{
  title='调整碰撞体';
  beforeName='开局原值';
  aimHint='Alt 单击表面对齐中心';
  canFrame=true;
  tabs=[['shape','外形'],['motion','动力学'],['filter','筛选']];
  tab='shape';
  constructor(app,data){
    super(app);
    if(data.revision!==this.s.revision||data.scene!==this.s.editorScene)
      throw Error('选择已变化，请重新打开。');
    this.defaults=data.defaults;
    this.rows=data.items;
    for(const row of this.rows)if(row.blocked)throw Error(row.id+' · '+row.blocked);
    this.primary=this.rows.find(r=>r.id===this.id)||this.rows[0];
    this.multi=this.rows.length>1;
    this.single=!this.multi;
    const ids=new Set(this.rows.map(r=>r.id));
    this.joints=(this.s.document.files[this.s.editorScene]?.joints3d||[])
      .filter(j=>ids.has(j.a)||ids.has(j.b));
    const hidden=new Set(this.hidden);
    this.others=Object.fromEntries(Object.entries(this.live.entities).filter(([id,e])=>
      e.body3d&&!ids.has(id)&&!hidden.has(id)));
    this.outside=Object.keys(this.live.entities).filter(id=>{
      for(let key=id;key;key=this.live.entities[key]?.parent)if(ids.has(key))return false;
      return true;
    });
    this.contacts=(this.live.contacts||[]).filter(c=>ids.has(c.a)||ids.has(c.b));
    this.header=`<div class="body-header">
      ${icon('collision')}<select id="bodySubject" aria-label="编辑碰撞体" ${this.multi?'':'disabled'}>
       ${this.multi?'<option value="all">批量 · '+this.rows.length+' 个根对象</option>':''}
       ${this.rows.map((row,i)=>`<option value="${i}">${esc(row.id)}</option>`).join('')}
      </select><span id="bodyStatus"></span></div>`;
    this.reset();
    if(!this.multi&&!this.primary.body3d)this.primary.draft=fitted(this.primary);
    this.camera=this.initialCamera=this.focusCamera();
    this.initialSource='custom';
  }
  reset(){for(const row of this.rows){row.draft=row.body3d;delete row.motion;}}
  get selected(){return this.single?[this.primary]:this.rows;}
  get present(){return this.selected.filter(r=>r.draft!==null);}
  get wires(){return this.player.observer.meshWires;}
  values(row){return {...this.defaults,...row.draft};}
  entity(row,b=row.draft){
    const pose=this.follow?this.live.entities[row.id]:null;
    return {id:row.id,position:pose?.position||row.position,rotation:pose?.rotation||row.rotation,
      scale:pose?.scale||row.scale,mesh:row.model?{model:row.model}:null,
      body3d:b&&{...this.defaults,...b}};
  }
  // Preserve untouched properties per entity. Returning to a field's original
  // value should also restore its original absence, including inherited masks.
  writeBody(row,patch){
    const before=row.body3d||{},next={...row.draft};
    for(const [k,v] of Object.entries(patch)){
      if(same(v,this.defaults[k])&&!Object.hasOwn(before,k))delete next[k];
      else next[k]=v;
    }
    if(next.shape!=='mesh'||!next.model)delete next.model;
    row.draft=next;
  }
  focusCamera(view){
    let cam=this.camera;
    const points=[];
    for(const row of this.selected){
      const e=this.entity(row,row.draft||row.body3d||fitted(row));
      if(e.body3d.shape==='mesh'){
        const model=meshModel(e);
        points.push(...meshCorners(e,this.wires.source(model)?.box));
        continue;
      }
      const {origin,axes}=bodyFrame(e),half=bodyExtent(e.body3d,axes);
      points.push(...boxCorners([sub(origin,half),add(origin,half)]));
    }
    const p=zero.map((_,i)=>{
      const vals=points.map(q=>q[i]);
      return (Math.min(...vals)+Math.max(...vals))*.5;
    });
    if(view){
      const a=rotation(this.entity(this.primary).rotation);
      const top=view==='top';
      const off=top?a[1]:view==='front'?a[2]:a[0];
      cam={...cam,ortho:true,target:p,eye:add(p,mul(off,2)),up:top?mul(a[2],-1):a[1]};
    }
    return this.player.observer.fitCamera(cam,p,points);
  }
  bindFields(){
    this.desk.classList.add('body-desk');
    this.handles=new BodyHandles(this);
    this.frame.addEventListener('pointermove',e=>{
      if(!this.meshGuide||this.tab!=='shape'||this.pending)return;
      const p=this.handles.pixel(e);
      const before=this.frame.classList.contains('compare')&&p[0]<this.after.width*$('#lightWipe input').value/100;
      const hit=!e.buttons&&!before?surfaceAt(this.meshGuide,p,this.material):null;
      this.highlight(hit);
    });
    this.frame.addEventListener('pointerleave',()=>{
      this.highlight(null);
    });
    const band=$('.trial-motion',this.desk);
    band.title='';
    band.insertAdjacentHTML('beforeend',`<div class="body-tools">
      <select id="bodyPose" aria-label="物体姿态" title="编辑开局数据，可切换到现场姿态检查。">
        <option value="source">开局姿态</option><option value="live">现场姿态</option>
      </select>
      <button data-axis-view="front" title="沿主对象局部 +Z 轴查看">正视</button>
      <button data-axis-view="side" title="沿局部 +X 轴查看">侧视</button>
      <button data-axis-view="top" title="沿局部 +Y 轴查看">俯视</button>
      <button id="bodySolo" aria-pressed="false" title="隐藏所选层级之外的对象">隔离</button>
      <button id="bodyContext" aria-pressed="false" title="同时显示周围物体的现场碰撞体">${icon('layers',14)}周边</button>
      <span class="push mono" id="bodyCenter"></span>
    </div>`);
    this.backdrop=document.createElement('canvas');
    this.backdrop.width=this.after.width;this.backdrop.height=this.after.height;
    for(const b of $$('[data-light-tab]',this.desk))b.onclick=()=>this.fields(b.dataset.lightTab);
    for(const b of $$('[data-axis-view]',this.desk))b.onclick=()=>this.setCamera(this.focusCamera(b.dataset.axisView));
    $('#bodySubject').onchange=e=>{
      this.single=e.target.value!=='all';
      if(this.single)this.primary=this.rows[Number(e.target.value)];
      this.setCamera(this.focusCamera());
      this.fields(this.tab);
    };
    $('#bodyPose').onchange=e=>{
      this.follow=e.target.value==='live';
      this.baseCamera=this.underCamera=null;
      this.setCamera(this.focusCamera());
    };
    $('#bodySolo').onclick=e=>{
      this.solo=!this.solo;
      e.currentTarget.setAttribute('aria-pressed',this.solo);
      e.currentTarget.classList.toggle('on',this.solo);
      this.baseCamera=this.underCamera=null;
      this.schedule();
    };
    $('#bodyContext').onclick=e=>{
      this.context=!this.context;
      e.currentTarget.setAttribute('aria-pressed',this.context);
      e.currentTarget.classList.toggle('on',this.context);
      this.baseCamera=null;
      this.schedule();
    };
    this.panel.oninput=e=>this.change(e.target);
    this.panel.onclick=e=>{
      const b=e.target.closest('button');
      if(b)this.action(b.dataset);
    };
  }
  baseRequest(){
    const request=super.baseRequest();
    if(this.solo)request.hidden=this.outside;
    if(!this.follow){
      const authored=this.s.document.values.entities;
      request.previews=this.rows.filter(r=>Object.hasOwn(this.live.entities,r.id))
        .map(({id,position,rotation})=>({id,position,rotation,scale:authored[id].scale}));
    }
    return request;
  }
  async render(request,canvas){
    // Reuse the actual GL color buffer while dragging. No new readback or
    // simulation until the camera or the previewed transforms change.
    if(this.underCamera!==this.camera){
      const {camera,solo,follow}=this;
      await super.render(request,this.backdrop);
      if(!this.desk.isConnected||this.camera!==camera||solo!==this.solo||follow!==this.follow)return;
      this.underCamera=camera;
    }
    const g=new Guides(this.player.observer,canvas);
    g.viewpoint(this.camera,canvas.width/(this.frame.clientWidth||canvas.width));
    g.ctx.drawImage(this.backdrop,0,0);
    const before=canvas===this.before;
    const rows=Object.fromEntries(this.rows.map(r=>[r.id,this.entity(r,before?r.body3d:r.draft)]));
    const active=this.present;
    if(this.context){
      g.ctx.globalAlpha=.48;
      g.colliders(this.others,new Set(),[],null);
      g.ctx.globalAlpha=1;
    }
    if(!before&&this.single&&this.tab==='shape'&&this.primary.draft?.shape==='mesh')
      g.focusMesh={id:this.primary.id,material:this.material,face:this.hover?.index};
    g.colliders(rows,new Set(),this.selected.map(r=>r.id),null);
    if(before)return;
    this.meshGuide=g.surface?g:null;
    const main=this.single&&rows[this.primary.id]?.body3d?rows[this.primary.id]:null;
    this.handles.draw(g,main);
    const center=main&&bodyFrame(main).origin;
    const reference=main?.body3d.shape==='mesh'?'原点 ':'中心 ';
    $('#bodyCenter').textContent=center?reference+center.map(num).join('   ')+' m':'已启用 '+active.length+' / '+this.selected.length;
    $('#bodyStatus').textContent=main?main.body3d.sensor?'触发区':'实体':active.length?'批量':'无';
    $('#lightAim').hidden=!main;
    this.filterSummary();
    this.meshInfo();
  }
  meshReady(){
    if(!this.desk?.isConnected)return;
    this.baseCamera=null;this.meshInfo();this.schedule();
  }
  highlight(hit){
    if(this.hover?.index===hit?.index)return;
    this.hover=hit;
    // Leaving the picture on the way to Apply must not disable the
    // button. A hover changes the wire overlay, never the edit plan.
    if(!this.pending&&!this.saving&&this.underCamera===this.camera&&!this.notice.classList.contains('error'))
      this.render(null,this.after);
  }
  meshInfo(){
    const info=$('#bodyMeshInfo',this.panel);
    if(!info)return;
    const sources=new Set(this.present.map(r=>meshModel(this.entity(r))));
    const current=this.wires.source(sources.values().next().value);
    const selector=$('#bodyMaterial',this.panel),readout=$('#bodyFace',this.panel);
    selector.hidden=readout.hidden=true;
    if(sources.size>1){
      info.textContent='批量选择了 '+sources.size+' 个来源。切换到单个对象检查源面和材质。';return;
    }
    info.classList.toggle('error',!current||!!current.problem);
    if(!current){info.textContent='请选择静态 GLB 或 glTF 代理。对象本身需要使用文件模型才能直接作为来源。';return;}
    if(current.problem){info.textContent=current.problem;return;}
    if(!current.triangles){info.textContent='正在读取模型…';return;}
    const {triangles,total,sampled}=current;
    const labels=[...new Set(triangles.map(t=>t.material))];
    const actual=this.live.resources?.collision?.models?.[current.model];
    const stats=actual?' · 现场 '+actual.triangles+' 面（剔除 '+actual.discarded+'）':'';
    info.textContent=(sampled?'均匀抽样 '+triangles.length+' / ':'')+total+' 个源面'+stats+
      ' · '+labels.slice(0,5).map(v=>v||'未命名').join('、')+(labels.length>5?'…':'');
    if(!this.single)return;
    readout.hidden=false;
    if(this.hover){
      const {face,material,slope,normal}=this.hover;
      const direction=Math.abs(normal[1])<1e-6?'竖直':normal[1]>0?'朝上':'朝下';
      readout.textContent='源面 '+face+' · '+(material||'未命名')+' · 坡度 '+slope.toFixed(1)+'° · '+direction;
    }else readout.textContent='悬停查源面、材质、坡度和朝向';
    if(labels.length===1)return;
    selector.hidden=false;
    if(selector.dataset.model!==current.model){
      selector.dataset.model=current.model;
      selector.replaceChildren(new Option('全部表面材质',''),...labels.map((v,i)=>new Option(v||'未命名',i)));
      selector.onchange=()=>{
        this.hover=null;
        this.material=selector.value===''?null:labels[+selector.value];
        this.schedule();
      };
    }
  }
  histogram(){}
  async pickAt(e){
    const row=this.primary;
    if(!this.single||!row.draft)return;
    try{
      const p=(await this.pickSamples(e)())?.surface?.world;
      if(!p)throw Error('请点选模型表面。');
      const entity=this.entity(row),delta=sub(sub(p,entity.position),entity.body3d.offset);
      this.writeBody(row,{localOffset:round(inverseVec(rotation(entity.rotation),delta))});
      this.fillValues();this.schedule();
    }catch(err){this.app.toast(errorLabel(err),true);}
  }
  proposal(){
    const changes=[];
    const sources=new Set();
    let reading=false,blocked='';
    for(const row of this.rows){
      if(row.draft){
        const b=this.values(row),[d,h]=b.size;
        if(b.shape==='mesh'){
          if(b.type!=='static')throw Error(row.id+' · 网格碰撞必须使用静态类型。');
          if(row.scale.some(n=>Math.abs(n)<1e-6||Math.abs(n)>1e5))throw Error(row.id+' · 请检查各轴缩放的绝对值。');
          const model=meshModel(this.entity(row));
          const source=this.wires.source(model);
          // Keep drawing the origin in place of an unavailable mesh.
          // Do not leave a stale box or sphere on the trial canvas.
          if(!source)blocked||=row.id+' · 请选择有效的静态模型作为碰撞来源。';
          else if(sources.size<modelLimit||sources.has(model)){
            sources.add(model);this.wires.request(model);
            if(source.problem&&source.code!=='mesh_preview_limit')blocked||=row.id+' · '+source.problem;
            if(!source.triangles&&!source.problem)reading=true;
          }
        }
        if(b.size.some(n=>n<=0))throw Error(row.id+' · 碰撞尺寸应大于零。');
        if(b.shape==='capsule'&&h<=d)throw Error(row.id+' · 胶囊总高必须大于直径。');
        if((b.type==='static'||b.lockRotation)&&b.angularVelocity.some(v=>v!==0))
          throw Error(row.id+' · 设置角速度需使用动态或运动学类型，并取消锁定旋转。');
        if(b.linearDamping<0||b.angularDamping<0)throw Error(row.id+' · 线性阻尼与角阻尼应非负。');
        if(b.density<=0||b.friction<0||b.restitution<0||b.restitution>1)
          throw Error('密度应大于 0，摩擦应非负，弹性为 0 至 1。');
        if([b.mask,b.category].some(x=>!Number.isInteger(x)||x<0||x>65535))
          throw Error('类别和掩码需要 0 至 65535 的整数。');
      }
      if(changed(row))changes.push({path:row.path,value:row.draft});
    }
    if(this.joints.length){
      const modified=new Map(this.rows.map(row=>[row.id,row.draft&&this.values(row)]));
      const body=id=>modified.has(id)?modified.get(id):this.s.document.values.entities[id]?.body3d;
      for(const {id,a,b} of this.joints){
        const ends=[body(a),body(b)],active=ends.filter(v=>v?.type==='dynamic');
        if(ends.some(v=>!v||v.sensor)||!active.length||active.some(v=>v.lockRotation!==false))
          blocked||='关节「'+id+'」需要两个实体刚体，至少一端动态并解除旋转锁。请先调整或移除关节。';
      }
    }
    if(blocked||reading)return {changes:[],request:this.baseRequest(),hint:blocked||'正在读取碰撞网格…'};
    const lost=this.selected.some(r=>!this.live.entities[r.id]);
    const removed=this.rows.filter(r=>!r.draft&&r.body3d).length;
    const hint=(removed?'将移除 '+removed+' 个碰撞体及其字段 · ':'')+
      (lost?'部分对象已离场，线框显示开局姿态。':'写入开局数据 · 应用后运行游戏验证实际碰撞');
    return {changes,request:this.baseRequest(),hint};
  }
  common(key,index){
    const list=this.present.map(r=>this.values(r)[key]);
    const at=v=>index===undefined?v:v[index];
    return list.length&&list.every(v=>same(at(v),at(list[0])))?at(list[0]):null;
  }
  fields(tab){
    this.hover=this.material=this.meshGuide=null;
    this.tab=tab;
    for(const b of $$('[data-light-tab]',this.desk)){
      const on=b.dataset.lightTab===tab;
      b.classList.toggle('on',on);
      b.setAttribute('aria-pressed',on);
    }
    const missing=this.selected.filter(r=>!r.draft),active=this.present;
    const add=missing.length?`<div class="body-empty"><p>${this.single?
      this.primary.body3d?'待移除碰撞体':'该对象没有碰撞体':missing.length+' 个对象没有碰撞体'}</p>
      <button data-body="add">${icon('plus',14)}${this.single&&this.primary.body3d?'恢复碰撞体':'添加并贴合'}</button></div>`:'';
    const inherit=this.selected.some(r=>r.prefab&&r.inherited!==null)?
      '<button data-body="inherit" title="清除这些实例上的刚体覆盖">恢复预制体</button>':'';
    this.panel.innerHTML=add+(active.length?this.controls(tab):'')+
      `<div class="body-foot">${inherit}${active.length?
        '<button data-body="remove">'+icon('trash',13)+'移除碰撞体</button>':''}</div>`;
    this.fillValues();
    this.schedule();
  }
  controls(tab){
    const select=(key,label,options)=>`<label class="body-setting"><span>${label}</span>
      <select data-field="${key}" aria-label="${label}">
      <option value="" disabled>多个值</option>
      ${Object.entries(options).map(([v,name])=>`<option value="${v}">${name}</option>`).join('')}
      </select></label>`;
    const flag=(key,label)=>`<label class="body-flag"><input type="checkbox" data-field="${key}">${label}</label>`;
    const input=(k,label,i,integer=false)=>`<input data-field="${k}" type="number" aria-label="${label}"
      ${i==null?'':'data-axis="'+i+'"'} step="${integer?'1':'any'}" placeholder="多个">`;
    const number=(k,label,integer)=>`<label class="body-setting"><span>${label}</span>${input(k,label,null,integer)}</label>`;
    const vector=(k,label,axes=['X','Y','Z'])=>`<div class="body-vector"><span>${label}</span>
      <div>${axes.map((a,i)=>`<label>${a}${input(k,label+' '+a,i)}</label>`).join('')}</div></div>`;
    const hasMesh=this.present.some(r=>r.draft.shape==='mesh');
    if(tab==='motion'){
      const motion=hasMesh?
        '<p class="hint">网格只能静态使用。需要移动的对象请改用基本体。多选时可单独选择其他对象修改运动方式。</p>':
        `${select('type','类型',types)}
        ${vector('velocity','初速度 · m/s')}
        <div class="body-flags">${flag('gravity','受重力影响')}${flag('lockRotation','锁定旋转')}</div>
        ${vector('angularVelocity','初始角速度 · °/s')}
        ${number('linearDamping','线性阻尼 · 1/s')}${number('angularDamping','角阻尼 · 1/s')}
        <p class="hint">初速度和角速度沿世界轴。转动需解除旋转锁。运动学物体由脚本或速度驱动，动态物体响应重力与碰撞。阻尼越大，速度衰减越快。</p>`;
      return `<h3>运动方式</h3>${motion}
        <h3>物理材质</h3>${number('density','密度')}${number('friction','摩擦')}${number('restitution','弹性')}
        <p class="hint">弹性从 0 到 1。触发区只检测重叠，不施加接触力。</p>`;
    }
    if(tab==='filter'){
      const bits=(key,label)=>`<h3>${label}</h3>${number(key,'位值',true)}
        <div class="body-bits">${Array.from({length:16},(_,i)=>`<button data-bits="${key}" data-bit="${i}"
          title="第 ${i+1} 层 · ${1<<i}" aria-label="${label} 第 ${i+1} 层">${i+1}</button>`).join('')}</div>`;
      return `${bits('category','所属类别')}${bits('mask','允许接触的类别')}
        <p class="hint">双方都允许对方的类别才可接触。掩码为 0 时不与其他刚体接触。</p>
        <div class="body-pairs"></div>`;
    }
    const shape=this.common('shape');
    const size=hasMesh?'':shape==='capsule'?vector('size','尺寸 · m',['直径','总高']):
      shape==='sphere'?vector('size','尺寸 · m',['直径']):shape?vector('size','尺寸 · m'):'';
    const missing=this.present.find(r=>r.fit.error);
    const count=this.present.reduce((n,r)=>n+(r.fit.models||0),0);
    const info=missing?missing.id+' · '+missing.fit.error:
      '按 '+count+' 个模型的初始边界估算，包含子级与缩放。'+
      (shape==='box'?'':'球体和胶囊按最宽轴拟合，不覆盖所有角落。');
    const fitTools=hasMesh?shape==='mesh'?this.meshFields():'<p class="hint">多种碰撞形状。请先选择单个对象调整尺寸或来源。</p>':
      `<div class="body-fit"><button data-body="fit" ${missing?'disabled':''}>${icon('focus',14)}${this.single?'重新贴合模型':'逐个贴合模型'}</button>
        <button data-body="character" title="以根轴为中心，高度取模型全高，直径取身高的 36%（经验起点）" ${missing?'disabled':''}>角色胶囊</button>
      </div>
      <p class="hint">${esc(info)}</p>`;
    return `<div class="body-shape">${select('shape','形状',shapes)}${flag('sensor','触发区')}</div>
      ${fitTools}
      ${size}
      ${vector('localOffset','局部偏移 · m')}
      ${vector('offset','世界偏移 · m')}
      <div class="body-options"><button data-body="center">居中</button>
        <button data-body="local" title="保持开局中心，将世界偏移换算到局部轴">转局部</button></div>
      <p class="hint">局部偏移跟随根对象旋转，世界偏移不转动。两者相加，均不随模型缩放。</p>
      ${shape==='mesh'?'<p class="hint">白点表示网格原点。可拖动偏移，Ctrl 吸附到 5 cm。</p>':
        this.single?'<p class="hint">拖白点移动中心，拖彩点调尺寸。按 Shift 对称缩放盒体，Ctrl 吸附到 5 cm。</p>':
        '<p class="hint">只修改已启用的碰撞体。切换到单个对象，可直接拖动控制点。</p>'}`;
  }
  meshFields(){
    const files=this.s.assets.filter(f=>f.path.startsWith('assets/')&&/\.(glb|gltf)$/i.test(f.path));
    const own=this.single&&files.some(f=>f.path===this.primary.model)?' · '+esc(this.primary.model.slice(7)):'';
    return `<h3>碰撞来源</h3>
      <select data-field="model" aria-label="碰撞来源">
        <option value="mixed" disabled>多个来源</option>
        <option value="">使用自身模型${own}</option>
        ${files.map(f=>`<option value="${esc(f.path)}">${esc(f.path.slice(7))}</option>`).join('')}
      </select>
      <p id="bodyMeshInfo" class="wrap"></p>
      <select id="bodyMaterial" aria-label="突出表面材质" hidden></select>
      <p id="bodyFace" class="wrap" hidden></p>
      <p class="hint">使用默认场景的静态三角面，跟随实体缩放与镜像。高模可另选同原点、同单位的低模代理。触发区只检测与表面相交的形状。</p>
      <p class="hint">虚线表示抽样或边界。运行时会剔除退化面。</p>`;
  }
  fillValues(except){
    for(const input of $$('[data-field]',this.panel)){
      if(input===except)continue;
      const {field,axis}=input.dataset;
      const value=this.common(field,axis);
      if(input.type==='checkbox'){
        input.indeterminate=value===null;input.checked=!!value;
      }else{
        input.value=value??(field==='model'?'mixed':'');
        input.required=value!==null;
      }
    }
    this.fillBits();
    this.meshInfo();
  }
  fillBits(){
    for(const b of $$('[data-bits]',this.panel)){
      const {bits,bit}=b.dataset,bitValue=1<<bit;
      const active=this.present.filter(r=>this.values(r)[bits]&bitValue);
      const on=active.length===this.present.length;
      const mixed=!on&&active.length>0;
      b.setAttribute('aria-pressed',mixed?'mixed':on);
      b.classList.toggle('on',on);
      b.classList.toggle('mixed',mixed);
    }
  }
  filterSummary(){
    const target=$('.body-pairs',this.panel);
    if(!target)return;
    const id=this.primary.id,b=this.single&&this.primary.draft&&this.values(this.primary);
    const accepted=b&&Object.values(this.s.document.values.entities).filter(other=>{
      if(id===other.id)return false;
      const row=this.rows.find(r=>r.id===other.id),a=row?row.draft:other.body3d;
      return a&&!(a.shape==='mesh'&&b.shape==='mesh')&&((a.category??1)&b.mask)&&((a.mask??65535)&b.category);
    });
    const contacts=this.contacts.filter(c=>!this.single||c.a===id||c.b===id);
    const pairs=contacts.slice(0,6).map(c=>esc(c.a)+' ↔ '+esc(c.b));
    target.innerHTML=(b?`<h3>类别互通 · ${accepted.length}</h3>
      <p class="wrap">${esc(accepted.slice(0,8).map(r=>r.id).join(' · ')||'无')}${accepted.length>8?' …':''}</p>`:'')+
      `<h3>试调前现场接触 · ${contacts.length}</h3><p class="wrap">${pairs.join('<br>')||'无'}</p>`;
  }
  change(input){
    const {field,axis}=input.dataset;
    if(!field)return;
    const v=input.type==='checkbox'?input.checked:input.type==='number'?input.valueAsNumber:input.value;
    if(input.type==='number'&&!Number.isFinite(v)){input.required=true;this.schedule();return;}
    for(const row of this.present){
      const b=this.values(row),patch={[field]:v};
      if(axis!==undefined){
        const vec=b[field].slice();
        vec[axis]=v;
        patch[field]=field==='size'?dimension(b.shape,b.size,+axis,v):vec;
      }else if(field==='shape'&&b.shape!==v){
        const d=Math.max(b.size[0],b.size[2]);
        if(v==='mesh'){
          // A newly proposed box is centred on its visual bounds. Its
          // automatic pivot is not an authored mesh displacement.
          if(!row.body3d&&same(row.draft,fitted(row)))row.draft={};
          row.motion={type:b.type,angularVelocity:b.angularVelocity};
          patch.type='static';
          patch.angularVelocity=zero;
        }else if(b.shape==='mesh'&&row.motion){
          Object.assign(patch,row.motion);delete row.motion;
        }
        if(v==='capsule')patch.size=[d,Math.max(d+.001,b.size[1]),d];
        if(v==='sphere')patch.size=Array(3).fill(Math.max(...b.size));
      }
      this.writeBody(row,patch);
    }
    if(field==='shape'||field==='model'){
      this.fields(this.tab);
      if(field==='model'||v==='mesh')this.setCamera(this.focusCamera());
    }
    else{this.fillBits();this.schedule();}
  }
  action({body,bits,bit}){
    if(bits){
      const mask=1<<bit;
      const on=this.present.every(r=>this.values(r)[bits]&mask);
      for(const row of this.present){
        const old=this.values(row)[bits];
        this.writeBody(row,{[bits]:on?old&~mask:old|mask});
      }
      this.fillValues();this.schedule();return;
    }
    for(const row of this.selected){
      if(body==='remove'||body==='inherit'||body==='add')delete row.motion;
      if(body==='remove'){row.draft=null;continue;}
      if(body==='inherit'&&row.inherited!=null){row.draft=row.inherited;continue;}
      if(body==='add'){row.draft??=row.body3d||fitted(row);continue;}
      if(!row.draft)continue;
      const b=this.values(row);
      if(body==='fit')row.draft={...row.draft,...fit(row,b.shape)};
      if(body==='character')row.draft={...row.draft,...row.fit.character,offset:zero};
      if(body==='center')this.writeBody(row,{localOffset:zero,offset:zero});
      if(body==='local')this.writeBody(row,{localOffset:round(add(b.localOffset,
        inverseVec(rotation(row.rotation),b.offset))),offset:zero});
    }
    if(body==='character')this.setCamera(this.focusCamera());
    this.fields(this.tab);
  }
}
