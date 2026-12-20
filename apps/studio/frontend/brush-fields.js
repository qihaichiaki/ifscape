import {$,$$,btn,esc,num} from './ui.js';
import {pose,rad} from './geometry.js';

const PAGE=96;
const choices=rows=>rows.map(({id})=>`<option value="${esc(id)}">${esc(id)}</option>`).join('');

export function surfaces(scene,doc,ids){
  const selected=new Set(ids),items=[],sizes=new Map(),files=scene.app.panels.catalog.files;
  const area=(model,id,e)=>{
    if(!sizes.has(model)){
      const box=files.get(model)?.box||scene.box({mesh:{model}});
      sizes.set(model,box?box[1].map((v,i)=>v-box[0][i]):null);
    }
    const extent=sizes.get(model);
    if(!extent)return 0;
    // Most dressing in a large scene is an upright, root-level model.
    // Project its two horizontal axes without composing two full matrices.
    if(!e.parent&&!e.rotation[0]&&!e.rotation[2]){
      const x=Math.abs(e.scale[0])*extent[0],z=Math.abs(e.scale[2])*extent[2];
      if(!e.rotation[1])return x*z;
      const angle=rad(e.rotation[1]),s=Math.abs(Math.sin(angle)),c=Math.abs(Math.cos(angle));
      return (x*c+z*s)*(x*s+z*c);
    }
    const tr=pose(doc,id);
    const span=i=>tr.axes.reduce((sum,axis,j)=>sum+Math.abs(axis[i])*extent[j],0);
    return span(0)*span(2);
  };
  for(const id of Object.keys(doc)){
    const e=doc[id];
    const model=e.mesh?.model;
    const proxy=e.body3d?.shape==='mesh';
    const visible=!e.mesh?.instances&&(model==='@cube'||/\.(glb|gltf)$/i.test(model||''));
    if(!visible&&!proxy)continue;
    let root=id;
    while(root&&!selected.has(root))root=doc[root]?.parent;
    if(root||e.body3d?.type&&e.body3d.type!=='static')continue;
    const file=visible?model:e.body3d.model||model;
    const ground=visible&&!Object.keys(e.mesh?.nodes||{}).length&&files.get(file)?.ground;
    const folder=ground?file.slice(0,file.lastIndexOf('/')):null;
    items.push({id,visible,proxy,ground,folder,model:file,score:area(file,id,e)});
  }
  const s=scene.app.state,path=s.editorScene;
  const generated=path?.match(/^scenes\/([^/]+)\/main\.json$/);
  if(generated&&scene.app.player.native){
    const prefix=path.slice(0,-9),folder='assets/terrain/'+generated[1];
    for(const cell of s.document.files[path]?.partition?.cells||[]){
      if(!cell.scene.startsWith(prefix))continue;
      const file=cell.scene.slice(prefix.length);
      if(!/^\d+_\d+\.json$/.test(file))continue;
      const model=folder+'/'+file.slice(0,-5)+'.glb',ground=files.get(model)?.ground;
      if(ground)items.push({id:cell.id+'/surface',visible:false,proxy:false,partitioned:true,
        ground,folder,model,score:Infinity});
    }
  }
  return items.sort((a,b)=>b.score-a.score);
}

const field=(name,id,value,params='',required=true)=>
  `<label>${name}<input type="number" id="brush${id}" value="${value}" step="any" ${params} ${required?'required':''}></label>`;
const integer=(name,id,value,min,max)=>
  `<label>${name}<input type="number" id="brush${id}" value="${value}" min="${min}" max="${max}" step="1" required></label>`;
const span=(name,id,a,b,params,optional=false)=>`<div class="brush-range"><span>${name}</span>
  ${field('下限',id+'Min',a,params,!optional)}${field('上限',id+'Max',b,params,!optional)}</div>`;

export function form(items,size,ids){
  const spacing=Math.max(.1,Math.ceil(Math.max(size[0],size[2])*11)/10);
  return `<aside class="array-form brush-form">
    ${items.length>PAGE?`<label class="brush-search">筛选表面 <small id="brushMatches">显示 ${PAGE} / ${items.length}</small>
      <input id="brushSearch" type="search" autocomplete="off" placeholder="对象 ID 或模型名 · 回车选择首项"></label>`:''}
    <div class="brush-row"><label>目标表面<select id="brushTarget">
      ${choices(items.slice(0,PAGE))}</select></label>
      <label>投影依据<select id="brushSurface"><option value="model">模型</option><option value="collider">网格碰撞体</option>
        <option value="terrain">地形</option></select></label></div>
    <div id="brushTerrain" hidden><div class="brush-row">
      <label>地块范围<select id="brushTiles"></select></label><label>密度图层<select id="brushLayer"></select></label></div>
      <div id="brushMask" hidden><div class="brush-row">
        ${field('最低权重','MinWeight',.5,'min="0" max="1"')}
        <label class="brush-toggle"><input type="checkbox" id="brushInvert">反选图层</label></div>
        <p class="hint">权重越高，散布越密。反选后按 1 减去该层权重计算。</p></div>
    </div>
    <div class="array-vec">
      ${field('半径 m','Radius',Math.max(1,num(spacing*2.5)),'min="0.000001"')}
      ${field('间距 m','Spacing',spacing,'min="0"')}
      ${integer('目标份数','Count',32,1,1024)}
    </div>
    <div class="brush-row"><div class="brush-seed">${integer('随机种子','Seed',1,0,4294967295)}
      <button id="brushShuffle" title="换一个随机种子">换种</button></div>
      <label class="brush-toggle"><input type="checkbox" id="brushStrict">必须足量</label></div>
    <div class="brush-ranges">
      ${span('坡度 °','Slope',0,40,'min="0" max="90"')}
      ${span('高度 m','Height','','','placeholder="不限"',true)}
      ${span('倍率','Scale',.85,1.15,'min="0.001" max="1000"')}
      ${span('偏航 °','Yaw',0,360,'min="-360" max="360"')}
    </div>
    <div class="brush-row"><label>对齐点<select id="brushAnchor"><option value="base">底面中心</option>
      <option value="pivot">主项原点</option></select></label>${field('抬高 m','Lift',0)}</div>
    <label class="brush-toggle"><input type="checkbox" id="brushAlign">随坡倾斜</label>
    <div class="array-origin">原件　<code>${esc(ids.join('、'))}</code></div>
  </aside>`;
}

export function controls(items,changed,spec){
  const element=id=>$('#brush'+id),target=element('Target'),source=element('Surface');
  const tiles=element('Tiles'),layer=element('Layer'),minimum=element('MinWeight');
  const search=element('Search'),matches=element('Matches');
  const read=id=>element(id).valueAsNumber;
  const toggle=id=>element(id).checked;
  const pair=id=>[read(id+'Min'),read(id+'Max')];
  let first,group;
  function terrain(){
    const active=source.value==='terrain';
    element('Terrain').hidden=!active;
    element('Mask').hidden=minimum.disabled=!active||!layer.value;
  }
  function filter(current){
    // Typing only changes the offered choices, never the authored target.
    const query=search.value.trim().toLowerCase(),shown=[];
    let total=0,exact;
    for(const row of items){
      if(query&&!row.id.toLowerCase().includes(query)&&!row.model?.toLowerCase().includes(query))continue;
      total++;
      if(row.id.toLowerCase()===query)exact=row;
      if(shown.length<PAGE)shown.push(row);
    }
    if(exact&&!shown.includes(exact))shown[shown.length-1]=exact;
    first=exact||shown[0];
    const pinned=!shown.includes(current);
    if(pinned)shown.unshift(current);
    target.innerHTML=choices(shown);
    target.value=current.id;
    matches.textContent=total?`显示 ${Math.min(PAGE,total)} / ${total}${pinned?' · 另保留当前项':''}`:'无匹配 · 保留当前项';
  }
  function select(id){
    const item=items.find(row=>row.id===id);
    if(!item)return false;
    target.value=id;
    if(search&&target.value!==id)filter(item);
    source.options[0].disabled=!item.visible;
    source.options[1].disabled=!item.proxy;
    source.options[2].hidden=source.options[2].disabled=!item.ground;
    source.value=item.ground?'terrain':item.visible?'model':'collider';
    source.disabled=!!item.partitioned||!item.ground&&(!item.visible||!item.proxy);
    if(item.ground){
      const last=layer.value,prior=tiles.value;
      group=items.filter(row=>row.folder===item.folder&&row.partitioned===item.partitioned).map(row=>row.id);
      tiles.innerHTML=`<option value="all">${item.partitioned?'跨分区':'同目录'} · ${group.length} 块</option><option value="one">仅当前地块</option>`;
      if(spec?.targets?.includes(id)&&spec.targets.length>1)
        tiles.add(new Option('沿用配方 · '+spec.targets.length+' 块','saved'));
      if(prior==='one')tiles.value=prior;
      layer.innerHTML='<option value="">全部</option>';
      for(const name of item.ground.layers)layer.add(new Option(name,name));
      if(item.ground.layers.includes(last))layer.value=last;
      layer.disabled=!item.ground.layers.length;
    }
    terrain();
    return true;
  }
  if(spec){
    if(!select(spec.target))throw Error('找不到原配方使用的表面。');
    source.value=spec.surface??'model';
    if(source.value==='terrain'){
      if(spec.targets)tiles.value=spec.targets.length===1?'one':'saved';
      layer.value=spec.layer||'';
      minimum.value=spec.minWeight??0;
      element('Invert').checked=!!spec.invertLayer;
    }
    terrain();
    const values={
      Radius:spec.radius,Spacing:spec.spacing??1,Count:spec.count??32,Seed:spec.seed??1,
      SlopeMin:spec.minSlope??0,SlopeMax:spec.maxSlope??90,HeightMin:spec.minHeight??'',HeightMax:spec.maxHeight??'',
      ScaleMin:spec.scale?.[0]??1,ScaleMax:spec.scale?.[1]??1,YawMin:spec.yaw?.[0]??0,YawMax:spec.yaw?.[1]??360,
      Lift:spec.lift??0,Anchor:spec.anchor??'base'
    };
    for(const [id,value] of Object.entries(values))element(id).value=value;
    element('Strict').checked=!!spec.strict;
    element('Align').checked=!!spec.align;
  }else select(items[0].id);
  if(search){
    search.oninput=e=>{
      e.stopPropagation();
      filter(items.find(row=>row.id===target.value));
    };
    search.onkeydown=e=>{
      if(e.key!=='Enter'||e.isComposing)return;
      e.preventDefault();
      if(first&&first.id!==target.value&&select(first.id))changed(true);
    };
  }
  $('.brush-form').oninput=e=>{
    if(e.target===target)select(target.value);
    if(e.target===source||e.target===layer)terrain();
    changed(e.target===source||e.target===target||e.target===tiles);
  };
  $('#brushShuffle').onclick=()=>{
    element('Seed').value=crypto.getRandomValues(new Uint32Array(1))[0];changed();
  };
  return {
    select,radius:()=>read('Radius'),group:()=>group,
    copy(ids,strokes){
      if($$('.brush-form input:invalid').length)throw Error('请检查标红的数值。');
      const recipe={target:target.value,surface:source.value,strokes,radius:read('Radius'),spacing:read('Spacing'),
        count:read('Count'),seed:read('Seed'),strict:toggle('Strict'),anchor:element('Anchor').value,
        minSlope:read('SlopeMin'),maxSlope:read('SlopeMax'),scale:pair('Scale'),yaw:pair('Yaw'),
        lift:read('Lift'),align:toggle('Align')};
      if(element('HeightMin').value)recipe.minHeight=read('HeightMin');
      if(element('HeightMax').value)recipe.maxHeight=read('HeightMax');
      if(source.value==='terrain'){
        if(tiles.value==='one')recipe.targets=[target.value];
        if(tiles.value==='saved')recipe.targets=spec.targets;
        if(layer.value)Object.assign(recipe,{layer:layer.value,minWeight:minimum.valueAsNumber,invertLayer:toggle('Invert')});
      }
      if(spec?.avoid)recipe.avoid=spec.avoid;
      return {ids,scatter:recipe};
    }
  };
}

export function footer(){
  return '<span id="brushFile" role="status"></span>'+btn('dismiss','','取消','取消')+
    '<button id="brushBake" disabled title="试算单个静态模型并保留绘制配方">烘焙为实例组…</button>'+
    btn('applyBrush','plus','将散布结果加入场景草稿','添加到草稿','primary','disabled');
}
