import {$,icon,esc,num,clamp} from './ui.js';
import {inputName} from './controller-data.js';

export const controllerBody=`
<div class="controller-desk">
  <section>
    <div class="ctrl-bar">
      <select id="inputSource" aria-label="片段来源"></select>
      <button id="inputImport" title="选择本机 JSON，只读取输入，不会写回原件">${icon('folder',14)}导入 JSON</button>
      <input type="file" id="inputUpload" hidden accept="application/json,.json">
      <button id="inputMode" aria-pressed="false" hidden>从开局试播</button>
    </div>
    <div class="ctrl-picture">
      <canvas id="inputFrame" hidden></canvas>
      <span id="inputEmpty">先在游戏里操作几步，或导入一段输入。</span>
      <span id="inputFrameLabel" class="clip" hidden></span>
    </div>
    <canvas id="inputGraph" role="slider" aria-label="输入游标" aria-valuemin="0" tabindex="0"></canvas>
    <div class="ctrl-bar" id="inputTools">
      <button id="inputBack" title="前一步 ←">${icon('back',15)}</button>
      <button id="inputPlay" title="播放或暂停 空格" aria-pressed="false">${icon('play',16)}</button>
      <button id="inputNext" title="后一步 →">${icon('step',15)}</button>
      <input id="inputAt" type="number" min="0" step="1" aria-label="片内步数">
      <span id="inputDuration"></span>
      <select id="inputRate" aria-label="播放速度">
        <option value=".25">¼ ×</option><option value=".5">½ ×</option><option value="1" selected>1 ×</option>
      </select>
      <label><input type="checkbox" id="inputLoop">循环</label>
      <span class="push clip" id="inputOriginal"></span>
    </div>
  </section>
  <aside class="scroll">
    <div class="ctrl-section">
      <h3>截取区间<span id="inputLimit"></span></h3>
      <div class="ctrl-trim">
        <label>起点<input type="number" id="inputStart" step="1"></label>
        <label>终点<input type="number" id="inputEnd" step="1"></label>
        <button id="inputFull">全段</button>
      </div>
      <div class="ctrl-trim">
        <button id="inputIn">此处起</button>
        <button id="inputOut">此处止</button>
        <span id="inputCount" class="push"></span>
      </div>
      <p class="hint" id="inputRange"></p>
    </div>
    <div class="ctrl-section" id="inputInspector">
      <h3>控制器<span id="inputTick"></span></h3>
      <div id="inputEdges"></div>
      <div id="inputPointer"></div>
      <div id="inputPads"></div>
    </div>
    <div class="ctrl-section">
      <h3>附近输入<span>单击定位</span></h3>
      <div id="inputLog"></div>
    </div>
    <details class="ctrl-section" id="inputCode">
      <summary>在 Lua 中播放</summary>
      <textarea readonly spellcheck="false" rows="7" aria-label="接入代码"></textarea>
      <p class="hint">每次更新调用一次。只含输入，场景和初始状态由游戏准备。开局暂停时跳过调用。</p>
    </details>
  </aside>
</div>`;

export const controllerActions=`
  <div class="ctrl-footer">
    <p id="inputStatus" role="status"></p>
    <div class="ctrl-bar">
      <label>assets/inputs/<input id="inputName" maxlength="80" spellcheck="false" aria-label="轨道文件名">.json</label>
      <button class="push" id="inputCopy">${icon('code',14)}复制轨道</button>
      <button id="inputKeep" title="仅保留在本页面，退出反馈回看后可再打开">暂存片段</button>
      <button id="inputApply" class="primary" disabled>保存轨道</button>
    </div>
  </div>`;

const sticks=(pair,side)=>{
  const [x,y]=pair;
  return `<div class="ctrl-stick" title="${side}摇杆 ${num(x)} / ${num(y)}">
    <i style="left:${50+x*39}%;top:${50+y*39}%"></i></div>`;
};
const keycaps=names=>names.length?names.map(k=>`<code>${esc(k)}</code>`).join(''):'<small>—</small>';
const row=(label,keys,style)=>`<div class="ctrl-keys ${style}"><span>${label}</span><div>${keycaps(keys)}</div></div>`;

export function inspector(snapshot){
  const {frame,held,pressed,released,mouse,delta,wheel,gamepads={},cancelled}=snapshot;
  $('#inputTick').textContent='第 '+frame+' 步'+(cancelled?' · 已清除':'');
  $('#inputEdges').innerHTML=row('按住',Object.keys(held),'held')+
    row('按下',Object.keys(pressed),'down')+row('松开',Object.keys(released),'up');
  const sign=n=>n>0?'+'+num(n):num(n);
  $('#inputPointer').textContent=`指针 ${mouse.map(num).join(' / ')}　Δ ${delta.map(sign).join(' / ')}　滚轮 ${sign(wheel)}`;
  $('#inputPads').innerHTML=Object.entries(gamepads).map(([id,p])=>
    `<div class="ctrl-pad"><small>P${esc(id)}</small>${sticks(p.left,'左')}${sticks(p.right,'右')}
      <div>${['lt','rt'].map(k=>`<span>${k.toUpperCase()} <i><b style="width:${p[k]*100}%"></b></i> ${p[k].toFixed(2)}</span>`).join('')}</div></div>`
  ).join('');
}

export function nearby(events,tick){
  const actions=events.filter(e=>e.command.op!=='mouse'||e.command.button||e.command.wheel);
  const index=actions.findIndex(e=>e.tick+1>=tick),start=Math.max(0,index<0?actions.length-10:index-3);
  $('#inputLog').innerHTML=actions.slice(start,start+10).map(({tick:t,command:c})=>
    `<button data-input-jump="${t+1}" class="${t+1===tick?'on':''}"><code>${t+1}</code>
      <span class="clip" title="${esc(inputName(c))}">${esc(inputName(c))}</span></button>`
  ).join('')||'<span class="muted">没有按钮、手柄或滚轮事件</span>';
}

export const left=53,right=18;
export function graph(canvas,events,tick,duration){
  const w=canvas.clientWidth,h=canvas.clientHeight,ratio=window.devicePixelRatio||1;
  if(w<=left+right||h<40||!duration)return;
  const width=Math.round(w*ratio),height=Math.round(h*ratio);
  if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
  const g=canvas.getContext('2d'),x=n=>left+(w-left-right)*clamp(n/duration,0,1);
  g.setTransform(ratio,0,0,ratio,0,0);g.clearRect(0,0,w,h);
  g.font='10px monospace';
  const step=(h-22)/3;
  for(const [i,label] of ['按键','指针','手柄'].entries()){
    g.fillStyle=i%2?'#1d222a':'#222932';g.fillRect(left,19+step*i,w-left-right,step-1);
    g.fillStyle='#a6b4c2';g.fillText(label,12,20+step*(i+.64));
  }
  g.textAlign='center';
  const n=Math.min(duration,Math.max(1,Math.floor((w-left-right)/96)));
  for(let i=0;i<=n;i++){
    const t=Math.round(i/n*duration);
    g.fillStyle='#3c4550';g.fillRect(x(t),18,1,h-18);
    g.fillStyle='#afbac8';g.fillText(String(t),x(t),13);
  }
  for(const {tick:t,command:c} of events){
    const lane=c.op==='mouse'?1:c.op==='pad'?2:0;
    g.fillStyle=c.op==='clear'?'#eb8c8c':['#72e4c8','#eac678','#91bafa'][lane];
    const dy=c.op==='mouse'&&!c.button&&!c.wheel?step*.35:3;
    g.fillRect(x(t+1)-1,19+lane*step+dy,2,c.op==='clear'?step*3-5:step-dy*2);
  }
  g.fillStyle='#ffffff';g.fillRect(x(tick)-.7,17,1.5,h-17);
  g.beginPath();g.moveTo(x(tick)-5,16);g.lineTo(x(tick)+5,16);g.lineTo(x(tick),22);g.fill();
  canvas.setAttribute('aria-valuenow',tick);canvas.setAttribute('aria-valuemax',duration);
}
