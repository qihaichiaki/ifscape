import {$,$$,esc,num} from './ui.js';
import {add,sub,round} from './geometry.js';

const axes=['X','Y','Z'];
const number=(title,id,value,attrs='step="any"')=>
  `<label>${title}<input type="number" id="${id}" value="${value}" ${attrs} required></label>`;
const vector=(title,id,values)=>`<div class="array-vec">${axes.map((a,i)=>number(title+' '+a,id+a,values[i])).join('')}</div>`;
const whole='step="1" min="1" max="1025"';

export function form(id,origin,spacing){
  const x=spacing(0),z=spacing(2);
  return `<aside class="array-form">
    <div class="stage-row" id="arrayModes">
      <button data-array-mode="line" aria-pressed="true">直线</button>
      <button data-array-mode="grid" aria-pressed="false">网格</button>
      <button data-array-mode="path" aria-pressed="false">沿路线</button>
    </div>
    <section data-array-fields="line">
      ${number('新增份数','arrayCount',3,'min="1" max="64" step="1"')}
      ${vector('步进','array',[x,0,0])}
      <div class="stage-row" id="arrayAxes">
        ${axes.map((a,i)=>`<button data-axis="${i}">沿 ${a}</button>`).join('')}
        <button id="arrayReverse">反向</button>
      </div>
      <p class="hint">按固定步进复制一组对象。要沿直线新增更多副本，可用一行网格。</p>
    </section>
    <section data-array-fields="grid" hidden>
      <div class="array-vec">
        ${number('列数','gridColumns',4,whole)}${number('行数','gridRows',3,whole)}
      </div>
      ${vector('列步进','columnStep',[x,0,0])}${vector('行步进','rowStep',[0,0,z])}
      <p class="hint">行列数包含原件。先铺满一行，再按行步进换行。Y 方向可设置阶梯高差。</p>
    </section>
    <section data-array-fields="path" hidden>
      <div class="array-toggles">
        ${number('间距 · 米','pathSpacing',Math.max(x,z),'min="0.000001" step="any"')}
        <label><input type="checkbox" id="pathAlign" checked>转向</label>
        <label><input type="checkbox" id="pathClosed">闭合</label>
      </div>
      <div class="stage-row">
        <button id="pathPen" aria-pressed="false" title="从起点开始，在预览中点击取点。第一个点替换当前路线。">从头描点</button>
        <button id="pathAdd">＋ 途经点</button>
      </div>
      <div class="array-point array-coordinates"><span></span><b>X</b><b>Y</b><b>Z</b></div>
      <div id="pathList" class="scroll"></div>
      <p class="hint">拖动金色途经点改变路线。按三维路程等距放置。转向以首段为基准，拐点看向下一段。</p>
    </section>
    <div class="array-origin">原件　<code>${esc(id)}</code><br>世界坐标　${origin.map(num).join('　')} m</div>
  </aside>`;
}

export function controls(origin,spacing,update){
  const list=$('#pathList'),pen=$('#pathPen'),tip=$('#arrayTip');
  const buttons=$$('[data-array-mode]'),sections=$$('[data-array-fields]');
  const rows=()=>$$('.array-point',list),read=id=>$('#'+id).valueAsNumber;
  const values=id=>axes.map(axis=>read(id+axis));
  const points=()=>rows().map(row=>$$('input',row).map(i=>i.valueAsNumber));
  const gap=Math.max(spacing(0),spacing(2));
  let mode='line',drawing=false,first=false;
  function sketch(active){
    drawing=first=active;
    pen.setAttribute('aria-pressed',String(active));
    pen.textContent=active?'结束描点':'从头描点';
    $('#arrayView').classList.toggle('drawing',active);
    tip.textContent=active?'点击替换路线 · 取原件高度 · Shift 吸附半米':'拖动环绕 · 双击复位';
  }
  function labelRows(){
    const group=rows();
    group.forEach((row,i)=>{
      $('span',row).textContent=String(i+1);
      $$('input',row).forEach((input,j)=>input.setAttribute('aria-label',`途经点 ${i+1} ${axes[j]}`));
      const remove=$('button',row);
      remove.disabled=group.length===1;
      remove.setAttribute('aria-label','移除途经点 '+(i+1));
      remove.onclick=()=>{row.remove();labelRows();update();};
    });
    $('#pathAdd').disabled=group.length>=128;
  }
  function append(point){
    const row=document.createElement('div');
    row.className='array-point';
    row.innerHTML=`<span></span>${round(point).map(v=>`<input type="number" step="any" value="${v}" required>`).join('')}<button title="移除途经点">×</button>`;
    list.append(row);labelRows();list.scrollTop=list.scrollHeight;
  }
  append(add(origin,[3*gap,0,0]));append(add(origin,[3*gap,0,3*gap]));
  pen.onclick=()=>sketch(!drawing);
  $('#pathAdd').onclick=()=>{
    sketch(false);
    const path=[origin,...points()],last=path.at(-1);
    if(!path.every(p=>p.every(Number.isFinite)))return;
    append(add(last,sub(last,path.at(-2))));update();
  };
  for(const button of buttons)button.onclick=()=>{
    mode=button.dataset.arrayMode;
    for(const b of buttons)b.setAttribute('aria-pressed',String(b===button));
    for(const section of sections)section.hidden=section.dataset.arrayFields!==mode;
    sketch(false);update();
  };
  $('.array-form').oninput=()=>update(!drawing);
  const step=fn=>{axes.forEach((a,i)=>$('#array'+a).value=fn(i));update();};
  for(const button of $$('#arrayAxes [data-axis]'))button.onclick=()=>step(i=>i===+button.dataset.axis?spacing(i):0);
  $('#arrayReverse').onclick=()=>step(i=>-read('array'+axes[i]));
  return {
    drawing:()=>drawing,
    route:()=>mode==='path'?points():[],
    move(i,point){
      const inputs=$$('input',rows()[i]);
      round(point).forEach((v,j)=>inputs[j].value=v);
      update(false);
    },
    place(point){
      if(first){list.replaceChildren();first=false;}
      else if(rows().length>=128){tip.textContent='一条路线最多 128 个途经点';return;}
      append(point);
      tip.textContent='点击继续描点 · 可单独修改 Y 高度';
      update(false);
    },
    copy(ids){
      const section=$('[data-array-fields="'+mode+'"]');
      if($('input:invalid',section))throw Error(mode==='line'?'请填写 1 到 64 的整数份数和有效步进。':
        mode==='grid'?'请填写 1 到 1025 的整数行列数和有效步进。':'请填写有效世界坐标和正数间距。');
      if(mode==='line')return {ids,count:read('arrayCount'),step:values('array')};
      if(mode==='grid')return {ids,grid:{columns:read('gridColumns'),rows:read('gridRows'),
        columnStep:values('columnStep'),rowStep:values('rowStep')}};
      return {ids,path:{points:points(),spacing:read('pathSpacing'),align:$('#pathAlign').checked,closed:$('#pathClosed').checked}};
    }
  };
}
