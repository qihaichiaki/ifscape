import {$,$$,esc,icon,btn,titles,ptr,num,clock,fileUrl} from './ui.js';
import {bounds,roots} from './staging.js';
import {Hierarchy} from './hierarchy.js';
import {Catalog} from './catalog.js';
import {acceptMedia} from './asset-desk.js';
import {references} from './material-values.js';
import {showSurface} from './surface.js';
import {stats as jointStats} from './joint-fields.js';
import {canSculpt} from './terrain-sculpt.js';
const kinds={glb:'cube',gltf:'cube',instances:'layers',ibl:'probe',irradiance:'sun',look:'look',png:'image',jpg:'image',jpeg:'image',wav:'audio',ogg:'audio',cpp:'code',hpp:'code',h:'code',lua:'code',json:'file'};
export const propNames={position:'位置',rotation:'旋转',scale:'缩放',visible:'可见',speed:'速度',strideCm:'步长 (cm)',ringCm:'鸣钟距离 (cm)'};
export class Panels{
  assetFilter='';assetType='all';logRows=[];hiddenGroups=new Set();
  constructor(app){
    this.app=app;
    this.roots=app.docks.panels;
    this.tree=new Hierarchy(app,this.roots.get('tree'));
    const assets=this.roots.get('assets');
    assets.innerHTML=`<div class="assetbar"><button id="paletteLink" hidden data-action="catalog" title="显示可拖入场景的模型、基本体和预制体">${icon('plus',14)} 布景</button>${btn('resources','reset','检查资源更新 (Ctrl+Shift+U)')}<span class="crumb">${icon('folder',14)} 工程 <i>›</i> <span id="assetFolder">全部资源</span></span><div class="filter push"><label>${icon('search',14)}<input id="assetSearch" placeholder="筛选资源" aria-label="筛选资源"></label></div></div><div class="assetbody"><div class="assetnav scroll"></div><div class="assetgrid scroll"></div></div>`;
    this.catalog=new Catalog(app,assets);
    $('[data-action="resources"]',assets).insertAdjacentHTML('afterend',
      btn('assetDesk','assets','拖入素材、查看引用、移动资源与恢复原件','导入与管理'));
    acceptMedia(app,assets);
    assets.addEventListener('contextmenu',e=>{
      const button=e.target.closest('.asset[data-action^="asset:assets/"]');
      if(!button)return;
      e.preventDefault();this.app.action('assetDesk:'+button.dataset.action.slice(6),button);
    });
    $('#assetSearch',assets).oninput=e=>{this.assetFilter=e.target.value;this.assets();};
    const inspector=this.roots.get('inspector');
    inspector.classList.add('scroll');
    inspector.addEventListener('change',e=>this.commitInput(e.target));
    inspector.addEventListener('keydown',e=>{
      const input=e.target;
      if(input.hasAttribute('data-offset')&&e.key==='Enter'&&!e.isComposing){
        e.preventDefault();this.app.player.observer.arrange('offset');return;
      }
      if(!input.dataset.path||e.isComposing)return;
      if(e.key==='Enter'){e.preventDefault();input.blur();}
      if(e.key==='Escape'){input.value=input.defaultValue;input.blur();}
    });
    const consolePanel=this.roots.get('console');
    consolePanel.innerHTML=`<nav class="assetbar"><span class="muted">本机会话</span>${btn('clearLog','close','清空控制台','清空','push')}</nav><div class="log scroll"></div>`;
    const feedback=this.roots.get('feedback');
    feedback.classList.add('scroll');
    this.roots.get('history').classList.add('scroll');
  }
  refresh(prev){
    const s=this.app.state;
    const room=!prev||prev.copy!==s.copy||prev.scene!==s.scene||prev.editorScene!==s.editorScene;
    const reloaded=prev&&(prev.resourceEpoch!==s.resourceEpoch||prev.sceneEpoch!==s.sceneEpoch);
    if(room||reloaded){
      if(room||prev.resourceEpoch!==s.resourceEpoch)this.batch=null;
      if(room){this.assetType='all';this.assetFilter='';}
      this.catalog.load(s.scene===s.editorScene?s:{...s,catalog:[]});
      this.catalog.search.value=this.assetFilter;
      this.assets();
      if(!$('.assetnav .selected',this.catalog.root)){this.assetType='all';this.assets();}
    }
    const changed=room||reloaded||prev.content!==s.content||prev.copy!==s.copy||prev.dirty!==s.dirty;
    const selected=room||prev.copy!==s.copy||JSON.stringify(prev.selectedIds)!==JSON.stringify(s.selectedIds);
    this.tree.refresh(prev,selected);
    if(changed||selected||prev.view.space!==s.view.space||!!prev.view.solo.length!==!!s.view.solo.length)this.inspector();
    if(changed)this.history();
    this.time(this.app.player?.current()||{},true);
  }
  field(path,label,value,source,unit='',space='local'){
    const changed=JSON.stringify(value)!==JSON.stringify(source),escPath=esc(path);
    const input=(v,i)=>{
      const type=typeof v==='number'?'number':typeof v==='boolean'?'checkbox':'text';
      const attr=type==='checkbox'?(v?'checked':''):`value="${esc(num(v))}"`;
      return `<label class="component ${i!=null?'axis-'+i:''}">${i!=null?'<span>'+'XYZW'[i]+'</span>':''}<input data-space="${space}" data-path="${escPath}" aria-label="${esc(label+(i==null?'':' '+'XYZW'[i]))}" ${i!=null?'data-index="'+i+'"':''} title="${esc(path)} · 源值 ${esc(JSON.stringify(source))}" type="${type}" ${attr} step="any" autocomplete="off"></label>`;
    };
    return `<div class="field ${changed?'modified':''}"><span class="field-label" title="${escPath}">${esc(label)}${esc(unit)}</span><div class="components">${Array.isArray(value)?value.map(input).join(''):input(value)}</div>${btn('restore:'+path,'reset','恢复源值','','restore',changed?'':'disabled')}</div>`;
  }
  commitInput(input){
    if(!input.dataset.path)return;
    if(!input.checkValidity()||input.type==='number'&&!Number.isFinite(input.valueAsNumber)){
      input.value=input.defaultValue;this.app.toast('请填写有效数值。',true);return;
    }
    const value=input.type==='number'?input.valueAsNumber:input.type==='checkbox'?input.checked:input.value;
    const path=input.dataset.path,space=input.dataset.space;
    const selection=this.app.state.selection;
    const label=(propNames[path.split('/').at(-1)]||path.split('/').at(-1))+' · '+(selection||'场景');
    if(input.dataset.index!==undefined){
      // Resolve sibling axes at queue execution, after earlier edits have
      // landed. Rapid X/Y/Z changes must not restore the initial X or Y.
      const index=+input.dataset.index;
      this.app.op('edit',({document:doc})=>{
        const values=space==='world'?doc.world[selection][path.split('/').at(-1)]:
          path.split('/').slice(1).reduce((v,k)=>v[k.replace(/~1/g,'/').replace(/~0/g,'~')],doc.values);
        return {path,value:values.map((v,i)=>i===index?value:v),space,label};
      });
      return;
    }
    this.app.op('edit',{path,value,space,label});
  }
  measurement(s,box){
    const mesh=s.document.values.entities[s.selection]?.mesh;
    const entry=s.selectedIds.length===1&&mesh?.instances?this.app.player.observer.instances.get(mesh):null;
    const xyz=v=>v.map(num).join('　');
    if(entry?.pending)return '<span>实例组</span><code>正在计算边界…</code>';
    const detail=entry?.info?`<span>实例组</span><code>${entry.info.count} 个实例 · ${entry.info.clusters} 簇</code>`:'';
    return detail+`<span>包围中心</span><code>${xyz(box.center)}</code><span>整体尺寸</span><code>${xyz(box.size)}</code>`;
  }
  boundHint(box){
    return box.approximate?'部分对象缺少包围盒，按原点估算。':'贴放以包围盒底面中心为准。';
  }
  updateBounds(){
    // A late measurement must not reset a text field, focus or the undo cursor.
    const panel=this.roots.get('inspector'),target=$('#groupBounds[data-pending-box]',panel);
    if(!target)return;
    const s=this.app.state,observer=this.app.player.observer;
    const box=bounds(observer,s.document.values.entities,s.selectedIds);
    if(!box)return;
    target.innerHTML=this.measurement(s,box);
    target.toggleAttribute('data-pending-box',box.approximate);
    $('#groupHint',panel).textContent=this.boundHint(box);
  }
  arrangement(s,group){
    const ids=s.selectedIds,doc=s.document.values.entities,observer=this.app.player.observer;
    const box=bounds(observer,doc,ids),entries=roots(doc,ids),many=ids.length>1;
    const axis=['X','Y','Z'];
    const cluster=doc[s.selection]?.mesh?.instances;
    let html=many||cluster?`<div class="kv" id="groupBounds" ${box.approximate?'data-pending-box':''}>
      ${this.measurement(s,box)}</div>`:'';
    if(many){
      html+=`<div class="stage-caption">世界坐标偏移</div><div class="components stage-offset">
          ${axis.map((name,i)=>`<label class="component axis-${i}"><span>${name}</span><input type="number" data-offset="${i}" aria-label="整体偏移 ${name}" value="0" step="any"></label>`).join('')}
          ${btn('arrange:offset','move','应用偏移')}</div>
        <div class="stage-caption">按主对象原点对齐</div><div class="stage-row">
          ${axis.map(name=>btn('arrange:'+name.toLowerCase(),'','对齐世界 '+name,name)).join('')}
          ${btn('only','','只选择主对象','只选主项')}
        </div>`;
    }
    html+=`<div class="stage-row">${btn('arrange:floor','grid','底部对齐世界 Y = 0','落地')}
      ${btn('arrange:surface','focus','选择另一个模型的表面放置','贴放')}
      ${this.isolate(s)}</div>
      ${!many&&s.document.instances?.[s.selection]?.path?
        '<div class="hint">复制、阵列、散布或移除请先返回实例根。</div>':`<div class="stage-row">${btn('duplicate','duplicate','原位复制所选及子对象 (Ctrl+D)','复制')}
        ${btn('array','layers','阵列复制 (Ctrl+Shift+D)','阵列')}
        ${btn('scatter','grid','在三维表面绘制散布范围','散布')}
        ${btn('remove','trash','移除所选及子对象 (Delete)','移除')}</div>`}
      <div class="hint"><span id="groupHint">${this.boundHint(box)}</span>
      ${many?'以整组中心旋转和等比缩放。'+(entries.length<ids.length?'选中的子对象跟随父级。':''):''}</div>`;
    return group(many?'整体变换':'布景','move',html);
  }
  isolate(s){
    return btn('solo','layers','仅在场景视口查看所选对象及其子树，保留已隐藏项',s.view.solo.length?'退出隔离':'隔离');
  }
  componentLinks(e){
    const s=this.app.state,b=e.body3d;
    const names={box:'盒',sphere:'球',capsule:'胶囊',mesh:'静态网格'};
    let body='';
    if(s.dimension==='3d'&&!e.body2d){
      const label=s.selectedIds.length>1?'批量调整碰撞':e.parent?'前往根对象调整碰撞':
        b?(b.sensor?'触发区':'碰撞体')+' · '+(names[b.shape||'box']||b.shape):'添加碰撞体';
      body='<div class="body-link">'+btn('collision','collision','编辑物理尺寸、触发和筛选',label,'stage-link')+'</div>';
      if(b&&!b.sensor&&!e.parent){
        const selected=new Set(s.selectedIds),joints=s.document.files[s.editorScene]?.joints3d||[];
        const count=joints.filter(j=>selected.has(j.a)||selected.has(j.b)).length;
        body+='<div class="body-link">'+btn('joints','joint','编辑刚体连接、锚点、行程和电机',
          count?'关节 · '+count:'连接关节','stage-link')+'</div>';
      }
    }
    if(s.dimension==='3d'&&e.mesh&&s.selectedIds.length===1)
      body='<div class="body-link">'+btn('fillLight','sun','选取受光面，在镜头中布置新灯','新增补光','stage-link')+'</div>'+body;
    if(!e.mesh)return body;
    return '<div class="material-link">'+this.materials(e)+'</div>'+body;
  }
  materials(e){
    const hit=this.app.player.observer.hit;
    const slot=hit?.id===e.id&&[e.mesh.model,e.mesh.lodModel].includes(hit.surface?.usedModel)?hit.surface?.material:'';
    return btn('materials','cube','编辑本实例的材质设置','试调材质'+(slot?' · '+slot:''),'stage-link')+
      btn('materials:maps','','查看表面贴图与来源','','picked-surface','hidden')+this.motionLink(e);
  }
  refreshSurface(){
    const s=this.app.state,panel=this.roots.get('inspector'),link=$('.material-link',panel);
    if(!link)return;
    const e=s.document.values.entities[s.selection];
    if(e?.mesh){link.innerHTML=this.materials(e);showSurface(this.app,panel);}
  }
  motionLink(e){
    if(!e?.mesh?.model||e.mesh.model.startsWith('@')||e.mesh.instances)return '';
    const {state,player}=this.app;
    const cloth=state.host?.features?.includes('cloth.sample')?
      (e.mesh.cloth?[state.selection]:Object.keys(player.last?.cloth3d||{}).filter(
        id=>player.last.entities[id]?.parent===state.selection)):[];
    return btn('motion','timeline','查看动作、骨架与挂点轨迹','动作与挂点','stage-link')+
      cloth.map(id=>btn('cloth','focus','检查冻结帧的伸长、穿透与碰撞胶囊 · '+id,
        cloth.length===1?'布料与碰撞':'布料 · '+id,'stage-link','data-cloth="'+esc(id)+'"')).join('');
  }
  inspector(){
    const panel=this.roots.get('inspector'),s=this.app.state,doc=s.document,game=doc.files['game.json'];
    const id=s.selection,e=doc.values.entities[id],src=doc.source.entities[id]||doc.created[id];
    const runtime=this.app.player?.last;
    const scene=doc.files[s.editorScene];
    const title=e?(e.properties?.name||(doc.instances?.[id]?.path?id.split('/').at(-1):id)):id||scene.name;
    const cell=!e&&s.content===this.app.player.content&&runtime?.entities[id]?.cell;
    const objectKind=e?(e.light?'灯光':e.probe?'探针':e.mesh?'网格':e.decal?'投影贴花':e.particles3d?'粒子组':e.sprite?'精灵':e.body3d?'碰撞体':'空对象'):cell?'分区对象':id?'动态对象':'场景';
    const group=(title,ic,body)=>`<details class="property" open><summary>${icon('down',13)}${icon(ic,15)} ${title}</summary><div class="section">${body}</div></details>`;
    if(s.scene!==s.editorScene){
      panel.innerHTML=`<div class="object-head"><span class="object-icon">${icon('game',20)}</span>
        <div class="clip"><strong>${esc(id||s.scene.split('/').at(-1))}</strong><small class="clip">现场只读 · ${esc(s.scene)}</small></div></div>`+
        group('来源','scene',id?'<div id="sourceItem">正在查找对应的源对象…</div>':
          '<code class="wrap">'+esc(s.scene)+'</code>'+btn('openLive','folder','打开现场场景','打开来源','stage-link'))+
        (id?group('现场对象','info','<div id="dynamicFields" class="kv"></div>'+
          btn('focus','focus','聚焦当前对象','聚焦','stage-link')+this.motionLink(runtime?.entities[id])):'')+
        group('运行时','console','<div id="runtimeFields" class="kv"></div><pre id="linkedState"></pre>');
      if(id)this.app.scenes.identify($('#sourceItem',panel),id);
      this.time(runtime||{},true);
      return;
    }
    let html=`<div class="object-head"><span class="object-icon">${icon(e?.mesh?'cube':e?.sprite?'image':'scene',20)}</span><div class="clip"><strong class="clip" title="${esc(title)}">${esc(title)}</strong><small class="clip">${objectKind} · ${esc(id||s.editorScene)}</small></div>${e?.prefab?'<span class="tag push" title="预制体">'+esc(e.prefab)+'</span>':''}</div>`;
    if(s.scenes.length>1)html+=`<button class="source-link" data-action="scenes" title="${esc(s.editorScene)}">
      ${icon('file',13)}<span>${esc(s.editorScene)}</span></button>`;
    if(e&&s.selectedIds.length>1){
      html=`<div class="object-head"><span class="object-icon">${icon('layers',20)}</span><div class="clip"><strong>已选 ${s.selectedIds.length} 个对象</strong><small class="clip">主对象　${esc(id)}</small></div></div>`;
      html+=this.componentLinks(e)+this.arrangement(s,group);
    }else if(e){
      const member=doc.instances?.[id];
      if(member){
        const source=member.file||member.name;
        const text=member.path?'返回实例根 · '+member.root:'预制件 · '+source;
        const tip=source+' · 仅保存当前实例的改动，保留共享定义。';
        const action=member.path?'instanceRoot':'asset:prefab:'+member.name;
        const content=icon('prefab',13)+'<span>'+esc(text)+'</span>';
        html+=member.path||this.catalog.cards.has('prefab:'+member.name)
          ? `<button class="source-link" data-action="${esc(action)}" title="${esc(tip)}">${content}</button>`
          : `<div class="source-link" title="${esc(tip)}">${content}</div>`;
      }
      html+=this.componentLinks(e);
      if(e.decal)html+=group('投影贴花','image',
        `<code class="wrap">${esc(e.decal.texture||'纯色')}</code><div class="kv"><span>接收层</span><span>${esc(String(e.decal.mask??1))}</span>
         <span>优先级</span><span>${esc(String(e.decal.priority??0))}</span></div><p class="hint">缩放 X、Y 控制宽高，Z 控制投影厚度。</p>`);
      if(e.particles3d)html+=group('粒子组','image',Object.keys(e.particles3d).map(name=>`<code class="wrap">${esc(name)}</code>`).join(' '));
      if(e.parentNode)html+=group('骨骼挂点','link',
        `<div class="kv"><span>父级</span><span>${esc(e.parent)}</span><span>节点</span><code>${esc(e.parentNode)}</code></div>`+
        (member?.path?'':btn('detach','link','摘下道具，保留草稿中的开局世界姿态','摘下并保留姿态','stage-link')));
      const missing=doc.world[id]?.unavailable||doc.originalWorld[id]?.unavailable;
      const global=s.view.space==='world'&&!missing;
      const values=global?doc.world[id]:e,original=global?doc.originalWorld[id]:src;
      const fields=['position','rotation','scale'].map(k=>this.field('/entities/'+ptr(id)+'/'+k,propNames[k],values[k],original[k],k==='rotation'?' °':'',global?'world':'local')).join('')+this.field('/entities/'+ptr(id)+'/visible','可见',e.visible,src.visible);
      const scaleHint=e.body3d?.shape==='mesh'?'<br>缩放会同时改变网格碰撞面。':
        e.body3d?'<br>缩放不改变基本体，请单独调整物理尺寸。':'';
      html+=group('变换','axis',fields+`<div class="hint">${global?'世界坐标':'局部坐标'} · Enter 预览 · Esc 取消${scaleHint}</div><div id="driverHint" class="hint"></div>`);
      if(missing)html+='<div class="hint">骨骼世界姿态暂不可用。请在 Windows 工作台中载入场景。</div>';
      if(e.light){
        const lamp=e.light;
        html+=group(lamp.cone?'聚光灯':'点光源','sun',
          `<div class="kv"><span>强度</span><code>${num(lamp.intensity)}</code><span>范围</span><code>${num(lamp.range)} m</code>
          <span>散射</span><code>${num(lamp.scatter)}</code><span>优先级</span><code>${lamp.priority}</code>
          ${lamp.shadows?`<span>光源半径 · DXR</span><code>${lamp.sourceRadius?num(lamp.sourceRadius)+' m':'环境柔度'}</code>`:''}
          ${lamp.cone?`<span>投影</span><code>${num(lamp.cone)}°${lamp.shadows?' · 阴影':''}</code>`:
            `<span>点光阴影</span><code>${lamp.shadows?'已请求':'关闭'}</code>`}
          ${lamp.cookie?`<span>灯片</span><code class="clip" title="${esc(lamp.cookie)}">${esc(lamp.cookie.split('/').at(-1))}</code>`:''}</div>`+
          btn('lighting','sun','试调选中灯光','调整灯光','stage-link'));
      }
      if(e.probe){
        const p=e.probe;
        html+=group('局部环境探针','probe',
          `<div class="kv"><span>光照图</span><code class="clip" title="${esc(p.map)}">${esc(p.map.split('/').at(-1))}</code>
          <span>局部尺寸</span><code>${p.size.map(num).join(' × ')}</code><span>过渡带</span><code>${num(p.fade)} m</code>
          <span>优先级</span><code>${p.priority}</code></div>`+
          btn('lighting:probe','probe','试调选中探针','调整探针','stage-link'));
      }
      if(s.dimension==='3d')html+=this.arrangement(s,group);
      if(s.dimension==='3d'&&!member?.path)html+=btn('extractPrefab','prefab','从当前草稿导出所选层级','导出新预制件','stage-link');
      const res=e.sprite?.texture||e.mesh?.model;
      if(e.mesh?.instances)html+=group('静态实例组','layers',
        btn('asset:'+e.mesh.instances,'layers','查看实例数量和簇信息',e.mesh.instances.split('/').at(-1),'stage-link')+
        (e.mesh.instances.startsWith('assets/instances/grove_')&&!member?
          btn('redrawBrush','grid','重新打开散布配方，保留已生成的文件','重绘散布组','stage-link'):''));
      if(res)html+=group(objectKind,e.mesh?'cube':'image',`<div class="kv"><span>资源</span><span title="${esc(res)}">${esc(res.split('/').at(-1))}</span>${e.sprite?`<span>图层</span><span>${e.sprite.layer??0}</span><span>尺寸</span><span>${e.sprite.size?.join(' × ')??'自动'}</span>`:''}${e.parent?`<span>父级</span><span>${esc(e.parent)}</span>`:''}</div>`);
    }else if(id){
      const hint=cell?this.app.scenes.cellInfo(cell)+btn('partition:'+cell.id,'globe','在分区图中定位','定位分区 · '+cell.id,'stage-link'):
        '<div class="hint">由游戏动态生成。请从脚本或玩法代码修改，不能写回场景。</div>';
      html+=this.motionLink(runtime?.entities[id])+group(cell?'分区来源':'运行时对象',cell?'globe':'info',`${hint}
        <div id="dynamicFields" class="kv"></div>
        <div class="stage-row">${btn('focus','focus','定位对象','聚焦') }${s.dimension==='3d'?this.isolate(s):''}</div>`);
    }else{
      html+=group('场景信息','scene',`<div class="kv"><span>设计分辨率</span><span>${game.width} × ${game.height}</span><span>种子</span><span>${game.seed??0}</span><span>入口</span><span>${esc(game.script?.split('/').at(-1)||'C++')}</span><span>对象</span><span>${doc.rawEntityCount??scene.entities.length}</span></div>`+
        (s.dimension==='3d'?btn('fillLight','sun','选取受光面，在镜头中布置新灯','新增补光','stage-link')+
          btn('partition','globe','查看与编辑场景分区','场景分区','stage-link')+
          btn('terrain','scene','从高度图生成新场景','地形','stage-link')+
          (canSculpt(this.app)?btn('sculpt','grid','在视口调整起伏与地表材质','雕刻地形','stage-link'):''):''));
    }
    const config=[];
    const params=(vals,source,path)=>Object.entries(vals).forEach(([k,v])=>{
      if(v===null)return;
      const p=path+'/'+ptr(k);
      if(Array.isArray(v)&&(!v.every(Number.isFinite)||v.length>4||!v.length))return;
      if(!Array.isArray(v)&&typeof v==='object')params(v,source[k],p);
      else config.push(this.field(p,game.studio?.parameters?.[p]?.label||propNames[k]||k,v,source[k]));
    });
    params(doc.values.config,doc.source.config,'/config');
    if(config.length)html+=group('玩法参数','inspector',config.join('')+
      '<div class="hint">来自 game.json · 修改后重载并预览开局</div>'+
      (this.app.player.lastClip?btn('replay','loop','在当前修改下重播上次输入','重播上次输入 · '+this.app.player.lastClip.recordedTicks+' 步','replay-last'):''));
    if(!id){
      const camera='camera'+s.dimension;
      const fields=Object.entries(doc.values[camera]).map(([k,v])=>this.field('/'+camera+'/'+k,k,v,doc.source[camera][k])).join('');
      const sequence=s.dimension==='3d'?btn('sequence','timeline','编辑镜头、光照与海面序列','打开镜头序列','stage-link'):'';
      html+=group('游戏镜头','camera',sequence+fields+'<div class="hint">场景源值 · 运行时脚本可能接管镜头</div>');
      const env=Object.entries(scene.environment||{}).filter(([,v])=>typeof v!=='object'||Array.isArray(v));
      if(s.dimension==='3d'||env.length)html+=group('光照与环境','scene',
        (s.dimension==='3d'?btn('lighting','sun','试调镜头、光照和环境','打开镜头与光照','stage-link'):'')+
        env.map(([k,v])=>this.field('/environment/'+ptr(k),k,v,doc.source.environment[k])).join(''));
    }
    html+=group('运行时','console','<div id="runtimeFields" class="kv"></div><pre id="linkedState"></pre>');
    const closed=$$('details',panel).filter(el=>!el.open).map(el=>el.querySelector('summary').textContent);
    panel.innerHTML=html;
    if(e?.mesh)showSurface(this.app,panel);
    for(const el of $$('details',panel)) if(closed.includes(el.querySelector('summary').textContent))el.open=false;
    this.time(this.app.player?.current()||{},true);
  }
  time(r,force=false){
    if(!this.app.state||!r.entities)return;
    const s=this.app.state,now=performance.now();
    if(!force&&this.lastRefresh&&now-this.lastRefresh<130)return;
    this.lastRefresh=now;
    this.tree.live(r.entities);
    const inspector=this.roots.get('inspector'),fields=$('#runtimeFields',inspector);
    const e=r.entities[s.selection];
    const dynamic=$('#dynamicFields',inspector);
    if(dynamic){
      const values=e?[
        ['父级',e.parent],['模型',e.mesh?.model],['精灵',e.sprite?.texture],['动画',e.mesh?.animation],
        ['局部位置',e.position],['局部旋转',e.rotation],['局部缩放',e.scale]
      ].filter(([,v])=>v!=null&&v!==''):[['现场','对象已离开']];
      dynamic.innerHTML=values.map(([k,v])=>`<span>${k}</span><code class="wrap">${esc(Array.isArray(v)?v.map(num).join(' , '):v)}</code>`).join('');
    }
    const driven=$('#driverHint',inspector);
    if(driven){
      const source=s.document.values.entities[s.selection];
      const changes=e&&source?['position','rotation','scale','visible'].filter(k=>Array.isArray(e[k])?
        e[k].some((v,i)=>Math.abs(v-source[k][i])>.0001):e[k]!==source[k]):[];
      driven.textContent=s.content!==this.app.player.content?'':!e?'对象已离开现场。':changes.length?'运行时已改变'+changes.map(k=>propNames[k]).join('、')+' · 请检查脚本、动画或物理。':'';
      driven.hidden=!driven.textContent;
    }
    if(fields){
      fields.innerHTML=e?`<span>世界位置</span><span>${e.worldPosition.map(num).join(' , ')}</span><span>可见</span><span>${e.visible?'是':'否'}</span>`:`<span>帧</span><span>${r.frame}</span><span>代次</span><span>${r.generation}</span>`;
      if(e?.body3d){
        const b=e.body3d;
        const hits=(r.contacts||[]).filter(c=>c.a===e.id||c.b===e.id).map(c=>c.a===e.id?c.b:c.a);
        const dims=b.shape==='mesh'?esc(b.model||e.mesh?.model||'网格'):
          (b.shape==='sphere'?'Ø '+num(b.size[0]):b.shape==='capsule'?
          'Ø '+num(b.size[0])+' × '+num(b.size[1]):b.size.map(num).join(' × '))+' m';
        fields.innerHTML+=`<span>${b.sensor?'触发区':'碰撞体'}</span><code class="wrap">${dims}</code>`+
          `<span>接触</span><code class="wrap">${esc(hits.slice(0,6).join(' · ')||'—')}${hits.length>6?' 等 '+hits.length+' 项':''}</code>`;
        if(b.type&&b.type!=='static'){
          if(b.velocity)fields.innerHTML+=`<span>速度 m/s</span><code class="wrap">${b.velocity.map(num).join(' , ')}</code>`;
          if(b.angularVelocity)fields.innerHTML+=`<span>角速度 °/s</span><code class="wrap">${b.angularVelocity.map(num).join(' , ')}</code>`;
        }
        if(r.joints3d){
          const links=Object.entries(r.joints3d).filter(([,j])=>j.a===e.id||j.b===e.id);
          for(const [id,j] of links.slice(0,3))
            fields.innerHTML+=`<span class="clip">${esc(id)}</span><code class="wrap">${esc(jointStats(j))}</code>`;
        }
      }
      const sub=$('#linkedState',inspector);
      sub.textContent=JSON.stringify((s.selection?r.state?.entities?.[s.selection]:Object.fromEntries(Object.entries(r.state||{}).filter(([,v])=>typeof v!=='object').slice(0,9)))||{},null,2);
      sub.hidden=sub.textContent==='{}';
    }

  }
  imported(paths){
    this.batch=new Set(paths);
    this.assetType='batch';
    this.assetFilter=this.catalog.search.value='';
    this.app.docks.show('assets');
    this.assets();
  }
  assets(){
    const s=this.app.state,root=this.roots.get('assets'),cards=this.catalog.cards;
    const groups={all:['全部资源','folder'],batch:['本次导入','assets'],catalog:['布景','plus'],prefab:['预制体','prefab'],cube:['模型','cube'],layers:['实例组','layers'],
      probe:['光照图','probe'],sun:['间接光场','sun'],look:['查色表','look'],image:['图像','image'],audio:['音频','audio'],code:['代码','code'],file:['数据','file']};
    const type=this.assetType,terms=this.assetFilter.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const sprites=s.assets.filter(f=>!cards.has(f.path)&&!this.catalog.prefabFiles.has(f.path));
    const choices=[...cards.values(),...sprites];
    const kind=item=>item.kind==='model'?'cube':item.kind||kinds[item.type];
    const items=choices.filter(f=>{
      if(type==='batch'?!this.batch?.has(f.source||f.path):
        type!=='all'&&type!==kind(f)&&!(type==='catalog'&&f.source))return false;
      if(!terms.length)return true;
      const text=this.catalog.terms.get(f.source||f.path)||'';
      return terms.every(word=>text.includes(word));
    });
    $('.assetnav',root).innerHTML=Object.entries(groups)
      .filter(([k])=>k==='all'||k==='batch'&&this.batch||k==='catalog'&&cards.size||choices.some(f=>kind(f)===k))
      .map(([k,[label,ic]])=>btn('filter:'+k,ic,label,label,type===k?'selected':'')).join('');
    $('#paletteLink',root).classList.toggle('on',type==='catalog');
    $('#assetFolder',root).textContent=groups[type][0]+'  ('+items.length+')';
    this.catalog.show(items,f=>f.source?this.catalog.card(f):
      `<button class="asset" data-action="asset:${esc(f.path)}" title="${esc(f.path)} · ${(f.bytes/1024).toFixed(1)} KB"><span class="thumb ${kinds[f.type]}">${kinds[f.type]==='image'?`<img loading="lazy" alt="" src="${esc(fileUrl(f.path,f.mediaTag))}">`:icon(kinds[f.type],32)}</span><span class="clip">${esc(f.path.split('/').at(-1))}</span></button>`);
  }
  async preview(path){
    const file=this.catalog.files.get(path),entry=this.catalog.cards.get(path);
    if(!file&&!entry){this.app.toast('此资源当前未载入，请检查资源更新。',true);return;}
    const kind=kinds[file?.type];
    const uses=Object.values(this.app.scenes.foreign?this.app.player.last?.entities||{}:this.app.state.document.values.entities).filter(e=>
      entry?.kind==='prefab'?e.prefab===entry.label:references(e).includes(path));
    const pathToFile=entry?.file||path;
    let html=pathToFile.startsWith('assets/')?
      btn('assetDesk:'+pathToFile,'link','在整个工程中查看依赖和引用','工程引用与移动…','stage-link'):'';
    if(file?.probe&&!this.app.scenes.foreign&&this.app.state.document.values.environment.ibl===path)
      html+='<p class="hint">当前场景的环境光照图</p>';
    if(file?.materials?.length)html+='<h3>模型材质</h3><p class="wrap">'+
      file.materials.map(v=>esc(v.name||'未命名')+(v.ifscape?' · 内置效果':'')).join('　')+'</p>';
    if(uses.length)html+='<h3>场景中的引用 · '+uses.length+'</h3>'+
      btn('assetSearch:'+(entry?.kind==='prefab'?entry.label:path),'search','在层级中查找引用','查找全部实例','stage-link')+
      uses.slice(0,20).map(e=>btn('jump:'+e.id,'focus',e.id,e.id)).join('');
    if(entry)return this.catalog.preview(entry,html);
    const src=esc(fileUrl(path,file.mediaTag));
    const lead=kind==='image'?`<img class="large-preview" src="${src}" alt="">`:
      kind==='audio'?`<audio controls src="${src}"></audio>`:icon(kind,42);
    const instances=file.type==='instances';
    if(file.type==='png'&&this.app.state.dimension==='3d')
      html+=btn('terrain:'+path,'scene','从单通道 8 或 16 位灰度 PNG 生成地形','用作高度图…','stage-link');
    if(instances)html='<div id="placementInfo" aria-live="polite">正在核对实例文件…</div>'+html;
    this.app.modal(instances?'静态实例组':'资源信息',lead+`<p class="wrap">${esc(path)}</p><span class="muted">${(file.bytes/1024).toFixed(1)} KB</span>`+html);
    if(!instances)return;
    const panel=$('#placementInfo');
    const reply=await this.app.op('catalog.preview',{source:path},undefined,e=>panel.textContent=e.message);
    if(!panel.isConnected||!reply)return;
    const data=reply.item.instances;
    panel.innerHTML=`<h3>${data.count} 个实例　·　${data.clusters} 个簇</h3>
      <div class="kv"><span>每簇上限</span><code>${data.clusterSize}</code>
      <span>实例显存</span><code>${num(data.gpuBytes/1024)} KiB</code>
      <span>原点最小值</span><code>${data.minPosition.map(num).join('　')}</code>
      <span>原点最大值</span><code>${data.maxPosition.map(num).join('　')}</code></div>
      <p class="hint">位置采用组内坐标，范围只包含各实例的原点。模型和材质由场景对象提供。</p>`;
  }
  history(){
    const d=this.app.state.document;
    this.roots.get('history').innerHTML=`<div class="assetbar">${btn('undo','undo','撤销 Ctrl+Z','撤销','',d.history.length?'':'disabled')}${btn('redo','redo','重做 Ctrl+Y','重做','',d.redo?'':'disabled')}<span class="muted push">${d.changes.length} 项临时修改</span></div>`+
      d.history.map((row,i)=>`<div class="logrow"><code>${i+1}</code>${esc(row.label)} <span class="muted">${row.actor==='ui'?'工作台':esc(row.actor)}</span></div>`).reverse().join('')+
      '<div class="logrow muted">'+icon('file',14)+' 打开工程</div>';
  }
  log(text,error=false){
    const root=$('.log',this.roots.get('console'));
    this.logRows.push({text,error,time:new Date().toLocaleTimeString('zh-CN',{hour12:false})});
    if(this.logRows.length>150)this.logRows.shift();
    root.innerHTML=this.logRows.map(r=>`<div class="logrow ${r.error?'error':''}">${icon(r.error?'warning':'info',14)}<code>${r.time}</code><span>${esc(r.text)}</span></div>`).join('');
    root.scrollTop=root.scrollHeight;
  }
}
