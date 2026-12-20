// A portable recipe is plain authoring data. No cross-project file access,
// no clipboard reads and no write to the scene until the usual compose step.
import {$,$$,esc,errorLabel} from './ui.js';

const method={same:'同骨架',name:'同名',role:'按部位',spine:'脊柱链',manual:'手动',unresolved:'待指定'};

export const outfitPanel=()=>`<details id="outfit">
  <summary>复用装配方案</summary>
  <p class="hint">提取本次试挂，或在未试挂时读取当前角色已有的装备。模型与预制件需在目标工程中另行准备。</p>
  <button id="gearCapture">提取方案</button>
  <textarea id="gearData" aria-label="装配方案 JSON" placeholder="粘贴方案 JSON" spellcheck="false"></textarea>
  <div><select id="gearAlignment" aria-label="跨骨架对齐">
    <option value="body">双肩定向 · 背部布料试配</option>
    <option value="bind">按模型初始姿势对齐</option>
    <option value="local">只换骨骼，沿用局部值</option></select>
    <button id="gearFit">试配</button></div>
  <p class="hint" id="gearStatus" role="status"></p>
  <div id="gearMapping"></div>
  <button class="primary" id="gearLoad" hidden>装入试挂</button>
  </details>`;

export function bindOutfit(t,capture,load){
  const root=$('#outfit',t.panel);
  const input=$('#gearData',root),status=$('#gearStatus',root),map=$('#gearMapping',root);
  const use=$('#gearLoad',root),align=$('#gearAlignment',root);
  let last,serial=0;
  const reveal=()=>requestAnimationFrame(()=>{
    if(root.isConnected&&root.open)root.scrollIntoView({block:'nearest'});
  });
  root.ontoggle=()=>{reveal();t.schedule();};
  const note=(message,error=false)=>{status.textContent=message;status.classList.toggle('error',error);};
  function fresh(){
    serial++;last=null;use.hidden=true;
  }
  function invalidate(){
    fresh();map.textContent='';note('');delete root.dataset.boneKey;
  }
  function select(field){
    if(!field)return;
    $('label.active',map)?.classList.remove('active');
    field.parentElement.classList.add('active');
    const key=field.value;
    root.dataset.boneKey=/^#\d+$/.test(key)?t.meta.nodes[+key.slice(1)]?.[1]||'':key;
    t.showSkeleton();t.schedule();
  }
  root.assignBone=(index,byIndex)=>{
    const field=$('label.active input',map);
    if(!field){note('先试配，再单击要改的挂点。');return;}
    field.value=byIndex?'#'+index:t.meta.nodes[index][1];
    field.dispatchEvent(new Event('input',{bubbles:true}));
    field.scrollIntoView({block:'nearest'});
  };
  map.addEventListener('focusin',e=>select(e.target.closest('[data-gear]')));
  function draw(result){
    const slots=t.meta.nodes.filter(([parent])=>parent!==-2);
    const has=new Set(slots.map(([,key])=>key));
    map.innerHTML=`<datalist id="gearBones">${slots.map(([,key])=>`<option value="${esc(key)}">${esc(t.meta.nodeLabels?.[key]||'')}</option>`).join('')}</datalist>`+
      result.mapping.map(({source,target,via,role},index)=>`<label class="${target?'':'missing'}">
        <span class="clip" title="${esc(source+' · '+(role||'未识别部位'))}">${esc(source)}</span>
        <small>${method[via]}</small>
        <input list="gearBones" autocomplete="off" data-gear="${index}" aria-label="${esc(source)} 的目标骨骼"
          value="${esc(target||'')}" placeholder="选择节点"></label>`).join('');
    const matches=result.mapping;
    map.oninput=e=>{
      select(e.target);
      const row=matches[+e.target.dataset.gear],value=e.target.value,label=e.target.parentElement;
      label.classList.toggle('missing',!value);
      $('small',label).textContent=method[!value?'unresolved':value===row.target?row.via:'manual'];
      fresh();note('已改映射，重新试配后可装入。');
    };
    map.values=()=>Object.fromEntries($$('[data-gear]',map).flatMap(input=>{
      const row=matches[+input.dataset.gear],value=input.value;
      return value&&(row.via==='manual'||row.target!==value)?[[row.source,value]]:[];
    }));
    const first=$('label.missing input',map);
    select(first||$('[data-gear]',map));
    if(first)first.scrollIntoView({block:'nearest'});
    if(result.unresolved.length)note('待指定 '+result.unresolved.length+' 个挂点。选中一行，按 Alt 单击画面里的骨骼，再点「试配」。',true);
    else if(result.incompatible.length)note('骨架无法按等比变换对齐，请改用「只换骨骼」后核对局部姿势。',true);
    else if(matches.some(row=>!has.has(row.target)))note('角色骨架已变化，请刷新后重试。',true);
    else{
      const repeated=matches.length-new Set(matches.map(row=>row.target)).size;
      const count=result.add.length,summary=`${count} 件 · ${matches.length} 个挂点。`;
      const fit=result.bodyFit;
      const shape=fit?`肩宽 ${Math.round(100*fit.widthScale)}% · 肩高 ${Math.round(100*fit.heightScale)}% · 估计背厚 ${Math.round(1000*fit.back)} mm。`:'';
      note(summary+shape+(repeated?'有挂点合并到同一骨骼，请核对。':'装入后请检查握持与碰撞。'));
      use.textContent=t.props.length||t.prop?'替换试挂 · '+count+' 件':'装入试挂 · '+count+' 件';
      use.hidden=false;last=result;
    }
    reveal();
  }
  function changed(){
    invalidate();map.values=null;
    let body;
    try{body=JSON.parse(input.value)?.body;}catch{}
    align.value=body?'body':'bind';
  }
  input.oninput=changed;
  align.onchange=()=>{fresh();note('请重新试配。');};
  async function request(read){
    t.stopClock();fresh();
    const current=serial;
    try{
      if(t.stale())throw Error('工作区已变化，请重新打开。');
      if(read&&!input.value.trim())throw Error('请粘贴装配方案，或先从已装备的角色提取。');
      if(!read&&t.prop?.existing)throw Error('换挂已有对象后，请先确认挂接再提取。');
      const args=read?{recipe:JSON.parse(input.value),alignment:align.value,map:map.values?.()||{}}:
        (t.prop||t.props.length?{add:capture()}:{});
      let failure;
      const reply=await t.app.op('outfit',{id:t.id,...args},t.s.revision,e=>{failure=e;});
      if(!root.isConnected||current!==serial)return;
      if(!reply)throw failure||Error('无法读取装配方案。');
      if(read)draw(reply);
      else{
        input.value=JSON.stringify(reply.recipe);changed();
        input.focus();input.select();
        note('已选中 '+reply.recipe.items.length+' 件装备的方案，按 Ctrl + C 复制。');
      }
    }catch(error){note(error instanceof SyntaxError?'请检查装配方案的 JSON 格式。':errorLabel(error),true);}
  }
  $('#gearCapture',root).onclick=()=>request(false);
  $('#gearFit',root).onclick=()=>request(true);
  use.onclick=async()=>{
    if(!last||t.stale())return;
    use.disabled=true;
    try{await load(last.add,()=>root.isConnected&&!!last&&!t.stale());}
    catch(error){note(errorLabel(error),true);}
    finally{use.disabled=false;}
  };
}
