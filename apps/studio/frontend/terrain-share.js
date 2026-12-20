// Sharing transfers validated world-coordinate paths only. The author keeps
// the source, output folder, current camera and the decision to try a change.
import {$} from './ui.js';
import {paint} from './native-player.js';
import {modes} from './terrain-palette.js';

function changes(rows){
  return rows.map(row=>{
    const item=document.createElement('p'),detail=document.createElement('small');
    const value=row.layer??(row.tool==='flatten'?(row.height==null?'起笔高度':row.height+' m'):
      row.tool==='raise'||row.tool==='lower'?(row.amount??1)+' m':'');
    item.textContent=modes.find(([tool])=>tool===row.tool)[1]+' '+value;
    detail.textContent=`半径 ${row.radius} m　·　${Math.round((row.strength??1)*100)}%　·　${row.points.length} 点`;
    item.append(detail);
    return item;
  });
}

export function exchange(app,dialog,ops){
  const host=$('#sculptExchange'),command=$('#sculptShare'),brush=$('#sculptBrush');
  const title=$('#sculptSummary'),text=$('#sculptStrokes'),apply=$('#sculptAccept'),reject=$('#sculptDismiss');
  const compare=$('#sculptCompare'),code=$('#sculptCode'),list=$('#sculptChanges');
  const badge=$('#sculptBadge'),canvas=$('#sculptView'),ctx=canvas.getContext('2d',{alpha:false});
  let notice=null,preview=null,version=0,restore=null;
  function open(value){
    if(!value){
      ++version;
      restore?.();restore=null;
      compare.onclick=null;preview=null;
    }
    host.hidden=!value;
    brush.hidden=value;
    command.classList.toggle('on',value);
    ops.editing(value);
  }
  app.terrainOffer=offer=>{
    if(!ops.active())return;
    const next=offer&&offer.basis===ops.basis()?offer:null;
    if(next?.id===notice?.id)return;
    notice=next;
    command.textContent=notice?'待审笔迹':'笔迹…';
    command.classList.toggle('offer',!!notice);
    command.title=notice?.label||'复制、粘贴或检查协作笔迹';
    if(!host.hidden&&preview&&preview!==notice?.id){
      ++version;
      restore?.();restore=null;
      compare.disabled=true;
      apply.disabled=reject.disabled=true;
      title.textContent='提案已变化，请返回后重新打开。';
    }
  };
  command.onclick=async()=>{
    if(!host.hidden){open(false);return;}
    const proposal=notice?.id;
    const id=++version;
    command.disabled=true;
    const result=await app.op('terrain.strokes',{proposal},undefined,ops.fail);
    if(!ops.active())return;
    command.disabled=false;
    if(!result||result.basis!==ops.basis()||id!==version||notice?.id!==proposal)return;
    preview=proposal;
    const plan=proposal?result.suggested:result.plan;
    open(true);
    text.value=JSON.stringify(plan,null,2);
    text.hidden=text.readOnly=apply.disabled=!!proposal;
    reject.disabled=false;
    code.hidden=list.hidden=compare.hidden=reject.hidden=!proposal;
    code.textContent='展开笔迹数据';
    compare.disabled=true;compare.textContent='正在试算…';
    const offer=result.terrainOffer;
    apply.textContent=proposal?'采用提案 · 可整组撤销':'替换并试算';
    title.textContent=proposal?`${offer.label}　·　${offer.append?'追加':'替换为'} ${offer.count} 笔`:
      `当前 ${plan.strokes.length} 笔。可粘贴新的 strokes 数组或完整笔迹。`;
    if(!proposal)return;
    list.replaceChildren(...changes(offer.append?plan.strokes.slice(-offer.count):plan.strokes));
    if(!offer.count)list.textContent='清除本轮的全部笔迹。';
    const original=canvas.cloneNode(),candidate=canvas.cloneNode(),label=badge.textContent;
    original.getContext('2d').drawImage(canvas,0,0);
    const active=()=>ops.active()&&id===version;
    try{
      const result=await ops.preview(proposal);
      if(!result||!active())return;
      await paint(candidate,result.image);
      if(!active())return;
      let showing=false;
      restore=()=>{ctx.drawImage(original,0,0);badge.textContent=label;};
      compare.onclick=()=>{
        showing=!showing;
        if(showing){
          ctx.drawImage(candidate,0,0);
          badge.textContent='待审提案 · 未应用';
        }else restore();
        compare.textContent=showing?'查看当前笔迹':'查看提案';
        ops.say(showing?'试算仅影响预览。采用后才会改变当前笔迹。':'这是你当前的笔迹，尚未采用提案。');
      };
      compare.onclick();
      apply.disabled=compare.disabled=false;
    }catch(error){if(active())ops.fail(error);}
    finally{if(active()&&compare.disabled)compare.textContent='试算失败，请返回重试';}
  };
  $('#sculptReturn').onclick=()=>{open(false);ops.say('已返回当前笔迹。');};
  code.onclick=()=>{
    text.hidden=!text.hidden;
    code.textContent=text.hidden?'展开笔迹数据':'收起笔迹数据';
  };
  $('#sculptCopy').onclick=async()=>{
    try{
      await navigator.clipboard.writeText(text.value);
      ops.say('已复制世界坐标笔迹。');
    }catch{
      if(text.hidden)code.onclick();
      text.select();ops.say('已选中笔迹，按 Ctrl+C 复制。');
    }
  };
  reject.onclick=async()=>{
    const result=await app.op('terrain.propose',{basis:ops.basis(),dismiss:preview},undefined,ops.fail);
    if(result&&ops.active()){open(false);app.terrainOffer(null);ops.say('已忽略提案，当前笔迹未变。');}
  };
  apply.onclick=async()=>{
    try{
      const value=JSON.parse(text.value);
      const rows=Array.isArray(value)?value:value?.strokes;
      if(!Array.isArray(rows))throw Error('请粘贴笔迹数组或包含 strokes 的对象。');
      const accepted=await ops.replace(rows,preview);
      if(accepted&&ops.active()){
        restore=null;
        open(false);app.terrainOffer(null);
        ops.say('整组笔迹已试算，可按 Ctrl+Z 一次撤销。');
        $('#sculptView').focus({preventScroll:true});
      }
    }catch(error){ops.fail(error);}
  };
  dialog.addEventListener('close',()=>{delete app.terrainOffer;},{once:true});
  return ()=>{if(notice?.basis!==ops.basis())app.terrainOffer?.(null);};
}
