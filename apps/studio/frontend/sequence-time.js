import {$,icon,clamp,num} from './ui.js';
import {channels,tracks,coincides,precision} from './sequence-data.js';

const colors={camera3d:'#6ce0ce',environment:'#edbf73',ocean:'#7ab6ff'};
const left=58,right=20;
const tab={camera3d:'camera',environment:'sun',ocean:'ocean'};

function fit(canvas){
  const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(2,devicePixelRatio);
  if(w<=0||h<=0)return;
  const width=Math.round(w*d),height=Math.round(h*d);
  if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
  const ctx=canvas.getContext('2d');
  ctx.setTransform(width/w,0,0,height/h,0,0);
  ctx.clearRect(0,0,w,h);
  return {w,h,ctx};
}

const button=(id,symbol,label)=>`<button id="${id}" aria-label="${label}" title="${label}">${icon(symbol,14)}</button>`;

export class SequenceTime{
  constructor(t){
    this.t=t;
    const bar=$('.trial-motion',t.desk);
    bar.className='sequence-time';
    bar.removeAttribute('title');
    bar.innerHTML=`<canvas id="seqTracks" tabindex="0" aria-label="序列轨道，点按定位，拖动菱形调整组合键时间"></canvas>
      <div class="seq-bar">
        ${button('trialZero','back','回到首键')+button('trialPlay','play','播放或暂停序列 · 空格')}
        ${button('seqNext','step','下一关键帧 · Shift + →')}
        <input id="seqAt" type="number" step="any" min="-86400" max="86400" aria-label="播放位置秒数">
        <span id="seqEnd" class="mono"></span>
        <label title="循环播放"><input type="checkbox" id="seqLoop">循环</label>
        <label title="风、海浪、云层和流动纹理使用序列的秒数，游戏逻辑仍停在原帧"><input type="checkbox" id="seqClock">同步风浪</label>
        <span id="seqPreview"></span><button id="seqReturn" title="结束录制背景预览，保留当前镜头键" hidden>返回冻结帧</button><span class="push"></span>
        <button id="seqStamp" title="把当前轨道的取样写为关键帧"></button>
        <button id="seqAppend" title="将当前镜头复制到序列末尾的一秒后">＋1 s</button>
        ${button('seqUndo','undo','撤销序列修改 · Ctrl + Z')+button('seqRedo','redo','重做序列修改 · Ctrl + Y')}
      </div>`;
    this.canvas=$('#seqTracks');
    this.resize=new ResizeObserver(()=>this.draw());
    this.resize.observe(this.canvas);
    $('#seqClock').onchange=()=>{t.reference=null;t.schedule();};
    $('#seqReturn').onclick=()=>{t.stopClock();t.tracking.detach();};
    $('#trialZero').onclick=()=>t.seek(t.seq.begin);
    $('#trialPlay').onclick=()=>this.play();
    $('#seqNext').onclick=()=>this.jump(1);
    $('#seqAt').onchange=e=>t.seek(e.target.valueAsNumber);
    $('#seqAt').onkeydown=e=>{if(e.key==='Enter')e.target.blur();};
    $('#seqUndo').onclick=()=>t.travel();
    $('#seqRedo').onclick=()=>t.travel(false);
    $('#seqStamp').onclick=()=>t.stamp();
    $('#seqAppend').onclick=()=>t.stamp(true);
    this.canvas.onpointerdown=e=>{
      if(e.button||!e.isPrimary)return;
      e.preventDefault();
      this.canvas.focus();
      const hit=this.hit(e);
      if(hit.channel&&hit.channel!==t.section)t.fields(tab[hit.channel]);
      this.drag={...hit,start:e.clientX};
      this.canvas.setPointerCapture(e.pointerId);
      t.seek(hit.key?.at??hit.at);
    };
    this.canvas.onpointermove=e=>{
      if(!this.drag){
        const hit=this.hit(e);
        this.canvas.style.cursor=hit.key?'ew-resize':'crosshair';
        this.canvas.title=hit.key?(hit.key.cutFrom?'硬切 · ':'')+'拖动整个组合键 · '+num(hit.key.at)+' s':num(hit.at)+' s';
        return;
      }
      if(!this.drag.key){t.seek(this.hit(e).at);return;}
      if(Math.abs(e.clientX-this.drag.start)>3||this.drag.moved!==undefined){
        this.drag.moved=this.hit(e).at;
        this.draw();
      }
    };
    this.canvas.onpointerup=()=>{
      const moved=this.drag?.moved;
      this.drag=null;
      if(moved!==undefined)t.retime(moved);
    };
    this.canvas.onlostpointercapture=()=>{this.drag=null;this.draw();};
  }
  jump(step,frame=false){
    const {at,keys,begin,end}=this.t.seq;
    const k=step>0?keys.find(k=>k.at>at):keys.findLast(k=>k.at<at);
    const index=step>0?Math.floor(at*60+1e-7)+1:Math.ceil(at*60-1e-7)-1;
    this.t.seek(frame?clamp(index/60,begin,end):k?.at??(step>0?begin:end));
  }
  play(){
    const t=this.t;
    if(t.playClock){t.stopClock();t.schedule();return;}
    const {at,begin,end}=t.seq;
    if(end<=begin){t.fail('请先添加第二个关键帧。');return;}
    const start=performance.now()-1000*((at>=end||at<begin?begin:at)-begin);
    let previous=-1;
    const tick=now=>{
      if(!t.dialog.open||!t.desk.isConnected){t.stopClock();return;}
      t.playClock=requestAnimationFrame(tick);
      const elapsed=Math.max(0,now-start)/1000;
      const frame=Math.floor(elapsed*30);
      if(frame===previous)return;
      previous=frame;
      if(elapsed>=end-begin&&!$('#seqLoop').checked)t.seek(end);
      else{
        let next=begin+elapsed%(end-begin);
        if(t.cameraReplay){
          // Keep the moving subject and spline camera on the same 60Hz sample.
          const at=t.cameraReplay.options.at;
          next=clamp(at+Math.round((next-at)*60)/60,begin,end);
        }
        t.seek(next,true);
      }
    };
    t.playClock=requestAnimationFrame(tick);
    $('#trialPlay').innerHTML=icon('pause',14);
    $('#trialPlay').setAttribute('aria-pressed','true');
  }
  scale(){
    const {seq}=this.t;
    const start=Math.min(seq.begin,seq.at);
    const span=Math.max(seq.end,seq.at)-start||1;
    const width=Math.max(1,this.canvas.clientWidth-left-right);
    return {start,span,width,x:at=>left+width*(at-start)/span};
  }
  get lanes(){return this.t.values.ocean?channels:channels.slice(0,2);}
  hit(e){
    const {start,span,width,x}=this.scale(),r=this.canvas.getBoundingClientRect();
    const u=e.clientX-r.left,v=e.clientY-r.top;
    const channel=this.lanes[Math.floor((v-19)*this.lanes.length/(r.height-19))];
    const at=clamp(Math.round((start+clamp((u-left)/width,0,1)*span)*60)/60,start,start+span);
    let key,d=8;
    for(const k of this.t.seq.keys){
      if(channel&&!k[channel])continue;
      const next=Math.abs(u-x(k.at));
      if(next<d){key=k;d=next;}
    }
    return {channel,at,key};
  }
  update(){
    const {seq,section}=this.t;
    $('#seqUndo').disabled=!seq.undo.length;
    $('#seqRedo').disabled=!seq.redo.length;
    if(document.activeElement!==$('#seqAt'))$('#seqAt').value=precision(seq.at);
    $('#seqEnd').textContent='/ '+num(seq.end)+' s';
    $('#seqStamp').textContent='＋ '+tracks[section]+'键';
    $('#seqStamp').disabled=!!seq.active?.[section];
    this.draw();
  }
  draw(){
    const view=fit(this.canvas);
    if(!view)return;
    const {w,h,ctx}=view,{seq,section}=this.t;
    const {start,span,width,x}=this.scale(),lanes=this.lanes;
    const height=(h-19)/lanes.length;
    ctx.textBaseline='middle';ctx.textAlign='left';
    ctx.font='11px system-ui';
    lanes.forEach((id,i)=>{
      const y=19+(i+.5)*height;
      ctx.fillStyle=id===section?'#232f38':'#1c2128';
      ctx.fillRect(0,y-height/2,w,height-1);
      ctx.fillStyle=colors[id];ctx.fillText(tracks[id],14,y);
      const row=seq.keys.filter(k=>k[id]);
      if(row.length>1){
        ctx.fillStyle=colors[id]+'60';ctx.fillRect(x(row[0].at),y,x(row.at(-1).at)-x(row[0].at),1);
      }
    });
    const target=span/clamp(Math.floor(width/75),2,16);
    const unit=Math.pow(10,Math.floor(Math.log10(target)));
    const grid=[1,2,2.5,5,10].map(n=>n*unit).find(n=>n>=target)??10*unit;
    const steps=Math.max(1,Math.floor(span/grid));
    ctx.fillStyle='#a2b2c6';ctx.font='11px monospace';ctx.textAlign='center';
    for(let i=0;i<=steps;i++){
      const at=start+(steps===1||span-grid*i<grid*.5?span*i/steps:grid*i);
      ctx.fillText(String(num(at)),clamp(x(at),26,w-26),10);
      ctx.fillStyle='#56667855';ctx.fillRect(x(at),18,1,h-18);ctx.fillStyle='#a2b2c6';
    }
    const cursor=x(seq.at);
    ctx.fillStyle='#fff8';ctx.fillRect(cursor,16,1,h-16);
    ctx.fillStyle='#dce5ee';ctx.beginPath();ctx.moveTo(cursor-4,15);ctx.lineTo(cursor+4,15);
    ctx.lineTo(cursor,21);ctx.fill();
    lanes.forEach((id,i)=>{
      const y=19+(i+.5)*height;
      for(const k of seq.keys)if(k[id]){
        const active=coincides(seq.at,k.at);
        if(id==='camera3d'&&k.cutFrom){
          for(const d of [-1,1]){
            ctx.fillStyle=active&&seq.before===(d<0)?'#fff':'#f8be73';
            const at=x(k.at)+2*d;
            ctx.beginPath();ctx.moveTo(at+d*5,y-6);ctx.lineTo(at,y);ctx.lineTo(at+d*5,y+6);ctx.fill();
          }
          continue;
        }
        ctx.save();ctx.translate(x(k.at),y);ctx.rotate(Math.PI/4);
        ctx.fillStyle=active?'#fff':colors[id];ctx.strokeStyle=active?colors[id]:'#12181d';
        ctx.lineWidth=active?2:1;ctx.fillRect(-4,-4,8,8);ctx.strokeRect(-4,-4,8,8);ctx.restore();
      }
    });
    const at=this.drag?.moved;
    if(at!==undefined){
      const u=x(at);ctx.fillStyle='#f8b15d';ctx.fillRect(u,0,2,h);
      const label=clamp(u,40,w-40);ctx.fillStyle='#443422';ctx.fillRect(label-37,0,74,17);
      ctx.fillStyle='#ffd498';ctx.fillText(num(at)+' s',label,9);
    }
  }
}

// Top-down chart of actual Sequence3D samples, including hold cuts.
export function drawPlot(canvas,poses,current,cuts){
  if(!canvas||!poses.length)return;
  const view=fit(canvas);
  if(!view)return;
  const {w,h,ctx}=view,points=poses.map(p=>p.eye);
  const span=i=>{const values=points.map(p=>p[i]);return [Math.min(...values),Math.max(...values)];};
  const [xmin,xmax]=span(0),[zmin,zmax]=span(2);
  const scale=Math.min((w-46)/Math.max(.01,xmax-xmin),(h-38)/Math.max(.01,zmax-zmin));
  function xy([x,,z]){return [w/2+(x-(xmin+xmax)/2)*scale,h/2+(z-(zmin+zmax)/2)*scale];}
  const line=(a,b,c)=>{ctx.strokeStyle=c;ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();};
  const dot=(p,c,r)=>{ctx.fillStyle=c;ctx.beginPath();ctx.arc(...p,r,0,2*Math.PI);ctx.fill();};
  ctx.font='10px monospace';ctx.fillStyle='#8593a3';
  for(let x=w/2%24;x<w;x+=24)line([x,0],[x,h],'#273039');
  for(let y=h/2%24;y<h;y+=24)line([0,y],[w,y],'#273039');
  ctx.fillText('XZ',8,14);
  ctx.fillText('Δ '+Math.hypot(xmax-xmin,zmax-zmin).toFixed(2)+' m',8,h-7);
  const mapped=canvas.points=points.map(xy);
  for(let i=1;i<mapped.length;i++)if(!cuts.has(i))line(mapped[i-1],mapped[i],'#65c6b688');
  for(const p of mapped)dot(p,'#75d4c5',1.3);
  dot(mapped[0],'#99f4dc',3);dot(mapped.at(-1),'#edbf73',3);
  const p=xy(current.eye),dx=current.target[0]-current.eye[0],dz=current.target[2]-current.eye[2];
  const angle=Math.atan2(dz,dx);
  if(Math.hypot(dx,dz)>.001){
    ctx.fillStyle='#d2fff047';ctx.beginPath();ctx.moveTo(...p);
    ctx.arc(...p,20,angle-.39,angle+.39);ctx.fill();
    line(p,[p[0]+19*Math.cos(angle),p[1]+19*Math.sin(angle)],'#defbef');
  }
  dot(p,'#0e252d',6);dot(p,'#fff',3.5);
}
