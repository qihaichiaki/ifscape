import {$,esc} from './ui.js';
import {lens} from './geometry.js';
import {mapPoint} from './player.js';

const shift=m=>(m>0?'↑ ':'↓ ')+Math.abs(m).toFixed(Math.abs(m)<.1?3:2)+' m';

export function contacts(app,ops){
  const canvas=$('#sculptView'),ctx=$('#sculptGuide').getContext('2d'),host=$('#sculptContacts');
  const brush=$('#sculptBrush'),toggle=$('#sculptGround');
  const {width:w,height:h}=canvas;
  const shown=()=>ops.active()&&!host.hidden;
  let selected,page,serial=0,search;
  host.innerHTML=`<strong>选择跟随地形的物件</strong>
    <small>可直接点击画面中的物件。沿用原有离地高度，只沿竖直方向移动。桥面和悬空装饰可维持原位。</small>
    <input type="search" id="sculptFind" placeholder="筛选根物件…" aria-label="筛选根物件" />
    <div class="sculpt-line"><button id="sculptNear">勾选本页近地项</button><button id="sculptClear">清空</button></div>
    <small id="sculptAffected"></small>
    <div class="scroll" id="sculptList"></div>
    <div class="sculpt-line" id="sculptPages"><button id="sculptPrev">上一页</button><button id="sculptNext">下一页</button></div>
    <button class="primary" id="sculptFollow"></button>
    <button id="sculptBack">返回画笔</button>`;
  const find=$('#sculptFind',host),list=$('#sculptList',host),submit=$('#sculptFollow',host);
  function highlight(row){
    ctx.clearRect(0,0,w,h);
    if(!row)return;
    const cam=lens(ops.camera(),w,h),[x,y,z]=row.position;
    const a=cam.project(row.position),b=cam.project([x,y+row.delta,z]);
    if(!a||!b)return;
    ctx.save();
    const k=w/canvas.clientWidth;
    ctx.lineWidth=4*k;ctx.strokeStyle='#142322';ctx.beginPath();
    ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();
    ctx.lineWidth=1.6*k;ctx.strokeStyle='#78ffe3';ctx.stroke();
    for(const p of [a,b]){
      ctx.fillStyle=p===a?'#fbd4a0':'#78ffe3';
      ctx.beginPath();ctx.arc(...p,4*k,0,2*Math.PI);ctx.fill();
      ctx.strokeStyle='#142322';ctx.stroke();
    }
    ops.say(`${row.id}　${shift(row.delta)}　·　橙色是原点，绿色是新位置。`);
    ctx.restore();
  }
  function count(){
    const max=page.maxFollow;
    submit.textContent=`试算 ${selected.size} / ${max} 项贴地`;
    submit.disabled=selected.size>max;
    if(submit.disabled)ops.say(`一次最多跟随 ${max} 项。`,true);
  }
  function render(data){
    page=data;
    const end=data.start+data.items.length;
    $('#sculptAffected').textContent=data.total?
      `${data.start+1}–${end} / ${data.total} 项　·　近地 ≤ 15 cm`:'没有匹配到高度变化的物件。';
    $('#sculptPages').hidden=data.total===data.items.length;
    $('#sculptNext').disabled=end>=data.total;
    $('#sculptPrev').disabled=!data.start;
    $('#sculptNear').disabled=!data.items.some(row=>row.near);
    list.replaceChildren(...data.items.map(row=>{
      const label=document.createElement('label');
      label.innerHTML=`<input type="checkbox"><span class="clip">${esc(row.id)}</span><b>${shift(row.delta)}</b>`;
      label.title=`${row.id}　·　${row.near?'原本近地':'离地或埋入'}　·　原高差 ${row.gap.toFixed(3)} m`;
      label.classList.toggle('near',row.near);
      const box=$('input',label);
      box.checked=selected.has(row.id);
      label.onpointerenter=()=>highlight(row);
      box.onfocus=()=>highlight(row);
      box.onchange=()=>{if(box.checked)selected.add(row.id);else selected.delete(row.id);count();};
      return label;
    }));
    count();
  }
  function close(){
    ++serial;clearTimeout(search);
    host.hidden=true;brush.hidden=false;
    toggle.classList.remove('on');
    ops.editing(false);
  }
  toggle.onclick=()=>{
    if(shown())return close();
    const data=ops.grid().contacts;
    selected=new Set(data.follow);
    host.hidden=false;brush.hidden=true;
    toggle.classList.add('on');
    ops.editing(true);
    find.value='';
    render(data);
    ops.say('点击物件或勾选列表，检查位移后再试算。');
  };
  $('#sculptBack').onclick=close;
  async function load(start=0){
    const id=++serial;
    const reply=await app.op('terrain.strokes',{contacts:{query:find.value,start}},undefined,ops.fail);
    if(!shown()||id!==serial||reply?.basis!==ops.grid().basis)return;
    render(reply.contacts);list.scrollTop=0;
  }
  find.oninput=()=>{
    ++serial;clearTimeout(search);search=setTimeout(()=>load(),175);
  };
  $('#sculptNext').onclick=()=>load(page.start+page.items.length);
  $('#sculptPrev').onclick=()=>load(Math.max(0,page.start-64));
  $('#sculptNear').onclick=()=>{
    for(const row of page.items)if(row.near)selected.add(row.id);
    render(page);
  };
  $('#sculptClear').onclick=()=>{selected.clear();render(page);};
  canvas.addEventListener('pointerdown',async e=>{
    if(!shown()||host.inert||!e.isPrimary||e.button!==0)return;
    e.preventDefault();
    const id=++serial;
    const pick=await ops.pick(mapPoint(canvas,e));
    if(!pick||!shown()||id!==serial)return;
    const row=pick.contact;
    if(!row)return ops.say('请选择脚下地形有变化的独立静态物件。');
    if(selected.has(row.id))selected.delete(row.id);else selected.add(row.id);
    render(page);
    highlight(row);
    ops.say(`${selected.has(row.id)?'已勾选':'已取消'} ${row.id}　·　${shift(row.delta)}`);
  });
  submit.onclick=async()=>{
    if(await ops.apply([...selected])&&shown()){
      close();
      ops.say(selected.size?`已跟随 ${selected.size} 项。按 Ctrl+Z 可整组还原。`:'已保留原物件位置。');
      canvas.focus({preventScroll:true});
    }
  };
  return {update(disabled){
    const data=ops.grid()?.contacts;
    host.inert=disabled;
    toggle.hidden=!data?.total&&!data?.follow.length;
    toggle.disabled=disabled;
    if(data)toggle.textContent=`贴地 ${data.follow.length?data.follow.length+'/':''}${data.total}`;
  }};
}
