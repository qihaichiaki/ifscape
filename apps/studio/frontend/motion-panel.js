import {$,$$,esc,num} from './ui.js';
import {formatPoint,letter} from './motion-view.js';
import {hz} from './motion-data.js';
import {bindProp,propPanel} from './motion-prop.js';
import {gripInfo} from './motion-grip.js';

const field=(k,label,v,attrs='')=>`<label class="motion-value"><span>${label}</span>
  <input type="number" required step="${k==='window'?1:'any'}" data-motion="${k}" aria-label="${label}" value="${v}" ${attrs}></label>`;
const check=(k,label,v)=>`<label><input type="checkbox" data-motion="${k}" ${v?'checked':''}>${label}</label>`;
const stack='<details id="motionStack" open hidden><summary></summary><section></section></details>';

function updateStack(host,pose){
  const {layers=[],constraints=[]}=pose;
  host.hidden=!layers.length&&!constraints.length;
  if(host.hidden)return;
  const rows=[];
  const summary=[layers.length&&'动作层 '+layers.length,constraints.length&&'约束 '+constraints.length,'只读'];
  $('summary',host).textContent=summary.filter(Boolean).join(' · ');
  const add=(name,weight,detail)=>{
    rows.push(`<div><b class="clip" title="${esc(name)}">${esc(name)}</b>
      <code>${num((weight??1)*100)}%</code></div><small>${esc(detail)}</small>`);
  };
  for(const [i,l] of layers.entries()){
    const mode=l.additive?'增量 · '+(l.reference||'绑定姿势'):l.modelSpaceRotation?'模型旋转':'覆盖';
    const mask=(l.root||'整个模型')+(l.exclude?.length?' · 排除 '+l.exclude.join('、'):'');
    add((i+1)+'　'+l.animation,l.weight,(l.time??0).toFixed(3)+' s · '+mode+' · '+mask);
  }
  for(const c of constraints){
    const target=Array.isArray(c.target)?formatPoint(c.target):JSON.stringify(c.target);
    add((c.type==='reach'?'触及':'瞄准')+'　'+c.node,c.weight,'模型目标　'+target);
  }
  $('section',host).innerHTML=rows.join('');
}

function clipOptions(t,key,label,blank){
  return `<label class="motion-value"><span>${label}</span><select aria-label="${label}" data-motion="${key}">
    <option value="">${blank}</option>${t.meta.clips.filter(c=>c.name).map(c=>`
    <option value="${esc(c.name)}" ${c.name===t.settings[key]?'selected':''}>${esc(c.name)}　${num(c.duration)} s</option>`).join('')}
    </select></label>`;
}
function clips(t){
  const m=t.settings,read=t.source&&t.mode!=='source',clip=t.meta.clips.find(c=>c.name===m.animation);
  return `${t.meta.frozen?`<label class="motion-thaw"><input id="advanceFrozen" type="checkbox"
       ${t.advanceFrozen?'checked':''}>现场冻结，仅在试调中推进动作</label>`:''}
    ${t.source?`<div class="motion-base">
    <button data-base="live" class="${read?'on':''}">暂停时的动作</button>
    <button data-base="source" class="${read?'':'on'}">开局试调</button></div>
    ${read?'<button id="adoptMotion">复制当前参数到开局试调</button>':''}`:''}
    <div class="motion-group">
    ${clipOptions(t,'animation','主片段','绑定姿势')}
    <p class="hint">${clip?`${clip.tracks} 条轨道 · 原速约 ${Math.round(clip.duration*hz)} 帧`:t.meta.clips.length?'选择片段以查看动作。':'此模型没有动画片段，可检视静态挂点。'}</p>
    ${field('time','起点 s',num(m.time))}
    <div class="motion-pair">${field('speed','速度 ×',num(m.speed))}${check('loop','循环',m.loop)}</div>
    </div><div class="motion-group">
    ${clipOptions(t,'blendAnimation','混入片段','不混合')}
    ${m.blendAnimation?`
      <div class="motion-pair">${field('blendSpeed','速度 ×',num(m.blendSpeed))}${check('blendLoop','循环',m.blendLoop)}</div>
      ${field('blendTime','起点 s',num(m.blendTime))}
      ${field('blendWeight','混入权重',num(m.blendWeight),'min="0" max="1"')}
      <input id="weightFader" type="range" min="0" max="1" step=".005" value="${m.blendWeight}" aria-label="调节混入权重">
      ${field('fadeSeconds','淡入 s',num(m.fadeSeconds),'min="0"')}
      <p class="hint">淡入 0 秒保持固定权重，正值按完整的 0 → 1 时长推进。</p>`:''}
    </div>${stack}<div class="motion-group">
      ${field('window','预览帧数',t.end,'min="1" max="'+t.limit+'"')}
      <button id="shiftOrigin">将画面中的姿势设为起点</button>
      <p class="hint">预览按 60 Hz 采样。下方慢放只改变观看速度。${t.source?'写回的是起点参数，脚本仍能覆盖。':'只读预览，不修改模型或场景。'}</p>
    </div>`;
}

function bones(t){
  const joints=t.meta.nodes.filter(([, ,joint])=>joint);
  if(!t.sockets.length)return '<p class="hint">模型没有可用的骨骼节点。</p>';
  const socket=t.sockets[t.active],name=esc(socket.node);
  return `${t.take?.run?'<p class="hint">实战取样中。改动挂点会返回固定姿势试调。</p>':''}
    <div class="motion-sockets">${t.sockets.map(({node},i)=>`
    <button data-slot="${i}" class="${i===t.active?'on':''}" title="${esc(node)}">
      <b>${letter(i)}</b><span class="clip">${esc(node)}</span></button>`).join('')}
    <button id="toggleB" title="${t.sockets.length===2?'只看 A':'添加 B 挂点'}">${t.sockets.length===2?'− B':'+ B'}</button></div>
    <div class="motion-group">
      <div class="motion-vectors">${'XYZ'.split('').map((axis,i)=>`<label>${axis}
        <input type="number" step="any" required data-offset="${i}" value="${num(socket.offset[i])}" aria-label="挂点偏移 ${axis}"></label>`).join('')}</div>
      <p class="hint">相对 ${name} 的局部偏移，随骨骼旋转和缩放。</p>
      <code id="motionPosition" class="mono"></code>
    </div>
    ${propPanel(t)}
    <p class="hint">${joints.length} 个关节 · 重名或未命名节点自动使用编号</p>
    <input id="boneFilter" type="search" autocomplete="off" placeholder="搜索节点 · Alt 单击画面选点" aria-label="搜索骨骼和挂点">
    <div class="bone-list"></div>`;
}
function tree(t){
  const container=$('.bone-list',t.panel);
  if(!container)return;
  const term=$('#boneFilter').value.toLowerCase().trim();
  const name=t.sockets[t.active].node;
  container.innerHTML=t.tree.map(({index,level})=>{
    const [,key,joint]=t.meta.nodes[index];
    const label=key.startsWith('#')?(t.meta.nodeLabels?.[key]||''):key;
    if(!label.toLowerCase().includes(term)&&!('#'+index).includes(term))return '';
    return `<button data-bone="${index}" title="${esc(label||'#'+index)}"
      class="${(key===name||'#'+index===name)?'selected':''}" style="padding-left:${6+(term?0:Math.min(8,level)*11)}px">
      <i class="${joint?'joint':''}"></i><span class="clip">${esc(label||'未命名')}</span><code>#${index}</code></button>`;
  }).join('')||'<span class="hint">无匹配节点</span>';
}
function query(){
  return `<p class="hint">将参数传给 Studio 的 motion 操作。它会重新读取当前暂停帧，无需打开此窗口。若需要逐帧位置，加入 "samples": true。</p>
    <textarea id="motionArgs" readonly spellcheck="false" aria-label="动作取样参数"></textarea>
    <button id="copyMotion">复制参数</button>
    <p class="hint">速度是相邻两帧世界位置之差的模长乘以 60。水平触及距离以实体原点为圆心，投影到 XZ 平面，不包含判定半径。模型预览使用模型坐标。</p>
    <div class="motion-data"></div>`;
}

export function showPanel(t,tab){
  t.tab=tab;
  for(const b of $$('[data-light-tab]',t.desk))b.classList.toggle('on',b.dataset.lightTab===tab);
  const scroll=t.panel.scrollTop;
  t.panel.innerHTML=tab==='clips'?clips(t):tab==='bones'?bones(t):tab==='take'?t.take.panel(stack):query();
  if(tab==='bones'){
    bindProp(t);
    tree(t);
    const item=$('[data-bone].selected',t.panel);
    if(item)item.parentElement.scrollTop=item.offsetTop-item.parentElement.clientHeight*.54;
  }else if(tab==='clips')t.panel.scrollTop=scroll;
  t.schedule();
}
export function updatePanel(t,pose){
  const host=$('#motionStack',t.panel);
  if(host)updateStack(host,pose);
  if(t.tab==='take')t.take.update(pose);
  if(t.tab==='bones'){
    const label=$('#motionPosition');
    if(label)label.textContent=(t.isolated?'模型 ':t.prop?'原点世界 ':'世界 ')+formatPoint(pose.points?.[t.active]);
  }
  if(t.tab!=='query')return;
  const args=t.take?.run?t.take.query(t.take.start+t.tick):
    {...t.target,...(t.isolated?{}:{scene:t.live.scene,ticks:t.player.ticks,generation:t.live.generation}),
    ...(t.advanceFrozen?{advanceFrozen:true}:{}),
    settings:t.settings,tick:t.tick,...(t.sockets.length?{sockets:t.sockets,range:{start:0,end:t.end}}:{})};
  const elm=$('#motionArgs'),value=JSON.stringify(args,null,2);
  if(elm.value!==value){const top=elm.scrollTop;elm.value=value;elm.scrollTop=top;}
  $('.motion-data').innerHTML=(pose.points||[]).map((p,i)=>`<div><b>${letter(i)}</b><code>${formatPoint(p)}</code></div>`).join('');
}
export function bindPanel(t){
  for(const b of $$('[data-light-tab]',t.desk))b.onclick=()=>{
    t.stopClock();t.panel.scrollTop=0;
    if(b.dataset.lightTab==='clips')t.take?.leave();
    if(b.dataset.lightTab==='bones')t.showSkeleton();
    t.fields(b.dataset.lightTab);
  };
  t.panel.oninput=e=>{
    const input=e.target,key=input.dataset.motion;
    if(input.id==='boneFilter'){tree(t);return;}
    t.stopClock();
    if(input.id==='advanceFrozen'){
      t.advanceFrozen=input.checked;t.invalidate();t.clock(0);return;
    }
    if(input.type==='number'&&!input.checkValidity()){t.schedule();return;}
    if(input.dataset.offset!==undefined){
      t.sockets[t.active].offset[+input.dataset.offset]=input.valueAsNumber;
      gripInfo(t);
      t.invalidate();return;
    }
    if(input.id==='weightFader'){
      const value=input.valueAsNumber;t.settings.blendWeight=value;
      $('[data-motion="blendWeight"]').value=value;
      t.invalidate();return;
    }
    if(!key)return;
    if(key==='window'){
      t.setEnd(input.valueAsNumber);return;
    }
    t.settings[key]=input.type==='checkbox'?input.checked:input.type==='number'?input.valueAsNumber:input.value;
    if(key==='animation'||key==='blendAnimation'){
      if(key==='animation')t.settings.time=0;
      else Object.assign(t.settings,{blendTime:0,blendWeight:input.value ? .5 : 0,fadeSeconds:0});
      t.clock(0);t.setEnd(t.duration());t.fields(t.tab);return;
    }
    if(key==='blendWeight')$('#weightFader').value=t.settings.blendWeight;
    if(key==='speed'||key==='blendSpeed'||key==='fadeSeconds'){
      t.setEnd(t.duration());$('[data-motion="window"]').value=t.end;
    }
    t.invalidate();
  };
  t.panel.onclick=async e=>{
    const b=e.target.closest('button');
    if(!b)return;
    t.stopClock();
    if(b.id==='takeStart')await t.take.launch();
    else if(b.dataset.instant!==undefined)t.clock(+b.dataset.instant-t.take.start);
    else if(b.dataset.bone!==undefined)t.chooseBone(+b.dataset.bone,e.target.tagName==='CODE');
    else if(b.dataset.slot!==undefined){t.active=+b.dataset.slot;t.fields('bones');}
    else if(b.id==='toggleB'){
      if(t.sockets.length===2){t.sockets.pop();t.active=0;}
      else{t.sockets.push(structuredClone(t.sockets[0]));t.active=1;}
      t.invalidate();t.fields('bones');
    }else if(b.id==='copyMotion'){
      const input=$('#motionArgs');
      try{await navigator.clipboard.writeText(input.value);b.textContent='已复制';}
      catch{input.select();b.textContent='按 Ctrl + C 复制';}
    }else if(b.id==='adoptMotion'){t.mode='source';t.fields('clips');}
    else if(b.id==='shiftOrigin'){await t.draw();if(t.lastPose)t.resetSettings(t.mode,t.lastPose.pose);}
    else if(b.dataset.base)t.resetSettings(b.dataset.base);
  };
}
