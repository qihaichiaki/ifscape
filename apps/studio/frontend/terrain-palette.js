import {$,$$,esc,icon,num} from './ui.js';

export const modes=[
  ['raise','抬高','按高度增量向上雕刻'],['lower','降低','按高度增量向下雕刻'],
  ['flatten','定高','把表面拉向指定海拔'],['smooth','平滑','柔化高度差，保留整体起伏'],
  ['paint','上色','在坡度与海拔规则之上绘制材质'],['erase','擦除','擦除手绘，恢复自动材质']
];
const input=(id,label,value,min,max,step=1)=>`<label class="sculpt-value">
  <span>${label}</span><input type="range" min="${min}" max="${max}" value="${value}" step="${step}">
  <input aria-label="${label}" id="sculpt${id}" type="number" min="${min}" max="${max}" value="${value}" step="any" required>
</label>`;

export function layout(){
  return `<div class="sculpt">
    <div class="sculpt-head">
      <button id="sculptCurrent" class="on">当前镜头</button>
      <button id="sculptTop" title="从上方查看整块地形">${icon('grid')}俯视</button>
      <button id="sculptFog" title="保留场景雾效">场景雾</button>
      <button id="sculptShare" title="复制、粘贴或检查协作笔迹">笔迹…</button>
      <button id="sculptGround" title="查看地表升降影响，手动选择哪些物件跟随" hidden>贴地</button>
      <button id="sculptBefore" class="push" title="在相同镜头查看本轮编辑前的地形">对照原图</button>
      <button id="sculptUndo" title="撤销一笔 · Ctrl+Z">${icon('undo')}撤销</button>
      <button id="sculptRedo" title="重做一笔 · Ctrl+Y">${icon('redo')}重做</button>
    </div>
    <div class="sculpt-area">
      <div class="sculpt-scene">
        <div class="sculpt-stack"><canvas id="sculptView" tabindex="0" aria-label="地形雕刻视口"></canvas><canvas id="sculptGuide"></canvas></div>
        <b id="sculptBadge">载入地形…</b>
      </div>
      <div id="sculptInspect" class="mono"></div>
      <small id="sculptHint">左键绘制　·　右键旋转　·　中键平移　·　滚轮缩放　·　[ ] 调半径</small>
    </div>
    <div class="sculpt-side scroll">
      <div id="sculptSource" hidden>
        <label>旧地形的原配方<input id="sculptRecipe" list="sculptRecipes" spellcheck="false"></label>
        <datalist id="sculptRecipes"></datalist>
        <button id="sculptLoad">核对并载入</button>
      </div>
      <div id="sculptBrush"></div>
      <div id="sculptContacts" hidden></div>
      <div id="sculptExchange" hidden>
        <b id="sculptSummary"></b>
        <div id="sculptChanges" class="scroll"></div>
        <button id="sculptCompare" disabled>正在试算…</button>
        <button id="sculptAccept" class="primary">替换并试算</button>
        <button id="sculptDismiss">忽略提案</button>
        <small>仅试用世界坐标笔迹。沿用本场景、原稿和输出目录。</small>
        <button id="sculptCode">展开笔迹数据</button>
        <textarea id="sculptStrokes" aria-label="世界坐标笔迹" spellcheck="false"></textarea>
        <button id="sculptCopy">复制笔迹</button>
        <button id="sculptReturn">返回画笔</button>
      </div>
    </div>
  </div>`;
}

export function palette(grid,changed){
  const root=$('#sculptBrush');
  const step=Math.max(...grid.step),foot=Math.max(...grid.size);
  const y=grid.origin[1],hi=y+grid.size[1];
  root.innerHTML=`<div class="sculpt-tools">
    ${modes.map(([id,text,hint])=>`<button data-sculpt="${id}" title="${hint}">${text}</button>`).join('')}
    </div>
    <small id="sculptHelp"></small>
    ${input('Radius','半径 m',num(step*6),.001,Math.min(100000,foot),.001)}
    ${input('Strength','力度 %',100,1,100)}
    ${input('Hardness','硬边 %',40,0,100)}
    <div id="sculptAmountBox">${input('Amount','增量 m',num(Math.min(grid.size[1],1)),.001,Math.max(.001,grid.size[1]),.001)}</div>
    <label id="sculptHeightBox" class="sculpt-value">海拔 m
      <input id="sculptHeight" type="number" min="${y}" max="${hi}" placeholder="留空取落笔处高度" step="any"></label>
    <div class="sculpt-layer-title">材质层 <small>指针位置权重</small></div>
    <div class="sculpt-layers">${grid.layers.map((name,i)=>`
      <button data-layer="${i}" title="涂上${esc(name)}">
        <i style="background:${grid.colors[i]}"></i><span class="clip">${esc(name)}</span><b></b><em></em>
      </button>`).join('')}</div>
    <small id="sculptGrid"></small>
    <label>新场景目录<input id="sculptOut" spellcheck="false" value="${esc(grid.out)}"></label>
    <small class="wrap">保留原件 · 来源 ${esc(grid.recipe)}</small>`;
  const radius=$('#sculptRadius'),height=$('#sculptHeight'),chips=$$('[data-layer]',root);
  let tool,layer=0;
  // Keep the slider useful on large worlds. The exact field accepts a wider span.
  radius.previousElementSibling.max=Math.max(step*24,+radius.value);
  radius.max=100000;
  $('#sculptAmount').previousElementSibling.max=Math.max(1,Math.min(10,grid.size[1]));
  for(const field of $$('input[type=range]',root)){
    const number=field.nextElementSibling;
    field.oninput=()=>{number.value=field.value;changed();};
    number.oninput=()=>{if(number.validity.valid){field.value=number.value;changed();}};
  }
  function choose(id){
    tool=id;
    $('#sculptHelp').textContent=modes.find(([key])=>key===id)[2];
    for(const b of $$('[data-sculpt]',root)){
      b.classList.toggle('on',b.dataset.sculpt===id);
      b.disabled=!grid.size[1]&&!['paint','erase'].includes(b.dataset.sculpt);
    }
    $('#sculptHeightBox').hidden=tool!=='flatten';
    $('#sculptAmountBox').hidden=!['raise','lower'].includes(id);
    chips.forEach((el,i)=>el.classList.toggle('on',id==='paint'&&layer===i));
  }
  for(const b of $$('[data-sculpt]',root))b.onclick=()=>choose(b.dataset.sculpt);
  chips.forEach((b,i)=>b.onclick=()=>{layer=i;choose('paint');});
  choose(grid.size[1]?'raise':'paint');
  return {
    radius:()=>radius.validity.valid?+radius.value:step,
    adjust(factor){
      radius.value=Math.max(.001,Math.min(100000,num((+radius.value||step)*factor)));
      radius.oninput();
    },
    brush(){
      const invalid=$$('input[type=number]',root).find(e=>!e.closest('[hidden]')&&!e.validity.valid);
      if(invalid){invalid.reportValidity();return null;}
      const result={tool,radius:+radius.value,strength:+$('#sculptStrength').value/100,hardness:+$('#sculptHardness').value/100};
      if(tool==='paint')result.layer=grid.layers[layer];
      if(tool==='flatten'&&height.value!=='')result.height=+height.value;
      if(tool==='raise'||tool==='lower')result.amount=+$('#sculptAmount').value;
      return result;
    },
    read(hit){
      const sample=hit?.sample;
      chips.forEach((b,i)=>{
        const weight=(100*(sample?.layers[i]||0)).toFixed(0)+'%';
        $('em',b).style.width=weight;
        $('b',b).textContent=sample?weight:'';
      });
      const info=$('#sculptInspect');
      if(!sample){info.textContent='移动指针查看世界坐标、坡度与地表材质';return;}
      const [x,y,z]=sample.position.map(n=>+n.toFixed(2));
      info.textContent=`X ${x}　Y ${y}　Z ${z}　·　坡度 ${+sample.slope.toFixed(1)}°　·　地块 ${sample.tile.join(', ')}`;
    }
  };
}
