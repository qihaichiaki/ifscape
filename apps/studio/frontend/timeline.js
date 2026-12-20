import {$,$$,btn,icon,clock,clamp,esc} from './ui.js';

// The instant at tick t includes all ordered edges stamped t. Forward playback
// therefore excludes t at the left and includes t at the right.
export function segment(steps,from,to){
  const result=[];let tick=0;
  for(const op of steps){
    if(tick>to)break;
    if(op.op==='advance'){
      const end=tick+op.frames,frames=Math.min(end,to)-Math.max(from,tick);
      if(frames>0)result.push({op:'advance',frames});
      tick=end;
    }else if(tick>from)result.push({...op});
  }
  return result;
}
export function prefix(clip,to){
  return {...clip,recordedTicks:to,steps:segment(clip.steps,-1,to)};
}
export function indexed(steps){
  const result=[];let tick=0;
  for(const [index,op] of steps.entries()){
    if(op.op==='advance')tick+=op.frames;
    else result.push({...op,index,tick});
  }
  return result;
}
export function instants(iv){
  const {start,end,focus}=iv;
  return [...new Set([start,end,focus,Math.max(start,focus-1),Math.min(end,focus+1),
    ...iv.markers.map(e=>e.tick),...iv.events.map(e=>e.tick)])].sort((a,b)=>a-b);
}
export function sampled(steps,times){
  let out=[],from=-1;
  for(const t of times){
    out=out.concat(segment(steps,from,t),{op:'snapshot',name:'t'+t});
    from=t;
  }
  return out.concat(segment(steps,from,Infinity));
}
export function transport(label,name,title,text='',cls=''){
  return btn('review:'+label,name,title,text,cls);
}

export class Strip{
  constructor(review,panel){
    this.review=review;
    this.root=panel;
    panel.innerHTML=`<nav class="transport">
      ${transport('back','back','前一帧 (←)')}${transport('toggle','play','播放或暂停区间 (空格)')}
      ${transport('next','step','后一帧 (→)')}${transport('loop','loop','循环播放')}${transport('fit','search','缩放到区间或显示完整录制')}
      <select aria-label="播放速度" id="rate">${[.125,.25,.5,1].map(x=>`<option value="${x}" ${x===1?'selected':''}>${x}×</option>`).join('')}</select>
      <span class="divider"></span><code id="timePos" title="分 · 秒 · 帧"></code>
      <label class="tick-box" title="累计模拟步"><input id="tick" type="number" min="0" step="1" aria-label="累计步"></label>
      <span class="divider"></span>${transport('in','','在此设起点 (I)','[ 起点') }${transport('focus','bookmark','设重点帧 (K)','重点') }${transport('out','','在此设终点 (O)','终点 ]')}
      <span class="push"></span>${transport('event','timeline','添加事件 (M)','事件')}${transport('inputs','history','跳到输入事件','输入')}
      <small class="latency muted"></small></nav>
      <div class="rail-row"><div class="track-names"><span>累计步</span><span>区间</span><span>输入</span><span>标注</span></div>
        <canvas id="rail" role="slider" aria-label="时间游标" aria-valuemin="0" tabindex="0"></canvas></div>
      <div class="time-foot"><span class="live-tag"></span><span class="scene-time"></span><span class="push"></span><span class="duration"></span></div>`;
    const rail=this.rail=$('#rail',panel);
    $('#rate',panel).onchange=e=>{review.speed=+e.target.value;review.dirty=true;};
    const field=$('#tick',panel);
    field.onchange=()=>this.jump(field.valueAsNumber);
    field.onkeydown=e=>{if(!e.isComposing&&e.key==='Enter')field.blur();};
    rail.addEventListener('pointerdown',async e=>{
      rail.focus();rail.setPointerCapture(e.pointerId);
      if(!review.active)await review.freeze(false);
      if(!rail.hasPointerCapture(e.pointerId)){this.jump(this.tickAt(e));return;}
      const x=e.clientX-rail.getBoundingClientRect().left;
      const room=this.roomAt(e);
      if(room){this.jump(room.ticks);return;}
      const sound=this.soundAt(e);
      if(sound){
        try{review.compare.locateSound(sound.tick);}
        catch(err){review.app.error(err);}
        return;
      }
      const {start,end}=review.iv;
      this.handle=e.offsetY>=25&&e.offsetY<=53&&Math.abs(x-this.x(start))<7?'start':
        e.offsetY>=25&&e.offsetY<=53&&Math.abs(x-this.x(end))<7?'end':'tick';
      this.scrub(e);
    });
    rail.addEventListener('pointermove',e=>{
      if(this.handle)this.scrub(e);
      else if(this.tickAt){
        const sound=this.soundAt(e),room=this.roomAt(e);
        rail.title=room?'切场 · 第 '+room.ticks+' 步 · '+room.scene+'　点击定位':sound?'声音变化 · 第 '+sound.tick+' 步 · '+(sound.file||sound.kind)+'　点击恢复原始时序并定位':
          '第 '+this.tickAt(e)+' 步 · '+clock(this.tickAt(e))+'　拖动游标或区间边缘';
      }
    });
    const up=()=>{this.handle=null;};
    rail.addEventListener('pointerup',up);rail.addEventListener('pointercancel',up);
    new ResizeObserver(()=>this.draw()).observe(rail);
  }
  roomAt(e){
    if(e.offsetY>=17&&e.offsetY<=26)return this.rooms?.find(row=>Math.abs(this.x(row.ticks)-e.offsetX)<5);
  }
  soundAt(e){
    if(!this.review.compare?.active||e.offsetY<70||e.offsetY>80)return;
    let nearest,distance=6;
    for(const cue of this.cues||[]){
      const d=Math.abs(this.x(cue.tick)-e.offsetX);
      if(d<distance){distance=d;nearest=cue;}
    }
    return nearest;
  }
  async jump(t){
    try{
      if(!this.review.active)await this.review.freeze(false);
      this.review.pause();
      await this.review.seek(t);
    }catch(e){this.review.app.error(e);}
  }
  scrub(e){
    const r=this.review,t=this.tickAt(e);
    if(this.handle==='tick')this.jump(t);
    else{
      const start=this.handle==='start'?Math.min(t,r.iv.end):r.iv.start;
      const end=this.handle==='end'?Math.max(t,r.iv.start):r.iv.end;
      try{r.range({start,end,focus:clamp(r.iv.focus,start,end)});}
      catch(err){r.app.error(err);}
    }
  }
  update(state){
    const r=this.review,root=this.root;
    $('#timePos',root).textContent=clock(state.ticks);
    const tick=$('#tick',root);
    if(tick.ownerDocument.activeElement!==tick)tick.value=state.ticks;
    tick.max=r.limit();
    $('#rate',root).value=String(r.speed);
    $('.scene-time',root).textContent=`代次 ${state.generation} · 第 ${state.frame} 帧 · ${state.scene?.split('/').at(-1)}`;
    $('.live-tag',root).textContent=r.active?(r.previewEnd!=null?'试听中':r.playing?'回放中':'回看'):'录制中';
    $('.duration',root).textContent=r.active?`${r.iv.start} — ${r.iv.end}　重点 ${r.iv.focus}　/　${r.limit()} 步`:'按 F8 回看 · 60 步 / 秒';
    $('.latency',root).textContent=r.active&&r.ms!=null?'定位 '+r.ms.toFixed(1)+' ms':'';
    const play=$('[data-action="review:toggle"]',root);
    const next=(r.active?r.playing:state.playing)?'pause':'play';
    if(play.dataset.icon!==next){play.innerHTML=icon(next);play.dataset.icon=next;}
    $('[data-action="review:loop"]',root).classList.toggle('on',r.loop);
    $('[data-action="review:fit"]',root).classList.toggle('on',r.active&&!!this.zoom);
    this.draw();
  }
  draw(){
    const r=this.review,canvas=this.rail;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h||!r.p.last)return;
    const density=canvas.ownerDocument.defaultView.devicePixelRatio||1;
    if(canvas.width!==Math.round(w*density))canvas.width=Math.round(w*density);
    if(canvas.height!==Math.round(h*density))canvas.height=Math.round(h*density);
    const ctx=canvas.getContext('2d'),limit=r.limit(),pad=Math.max(2,Math.ceil((r.iv.end-r.iv.start)*.06));
    const lo=r.active&&this.zoom?Math.max(0,r.iv.start-pad):0;
    const hi=r.active&&this.zoom?Math.min(limit,r.iv.end+pad):limit;
    const scale=Math.max(1,w-24)/Math.max(hi-lo,1);
    const x=this.x=t=>12+scale*(t-lo);
    this.tickAt=e=>clamp(Math.round((e.clientX-canvas.getBoundingClientRect().left-12)/scale+lo),0,limit);
    canvas.setAttribute('aria-valuenow',r.p.ticks);canvas.setAttribute('aria-valuemax',limit);
    ctx.setTransform(density,0,0,density,0,0);ctx.clearRect(0,0,w,h);
    const rect=(left,top,width,height,color)=>{ctx.fillStyle=color;ctx.fillRect(left,top,width,height);};
    const label=(text,left,top,color)=>{ctx.fillStyle=color;ctx.fillText(text,left,top);};
    ctx.font='11px Consolas, monospace';
    for(let i=0;i<3;i++)rect(0,24+i*26,w,1,'#363b43');
    const spacing=[1,2,5,10,15,30,60,120,300,600,1200,3000,6000,12000,36000,72000].find(n=>n*scale>72)||216000;
    for(let t=Math.floor(lo/spacing)*spacing;t<=hi;t+=spacing){
      const pos=Math.round(x(t));
      rect(pos,16,1,h-16,'#414752');
      if(t>=lo)label(String(t),Math.min(pos+3,w-ctx.measureText(String(t)).width-3),14,'#abb3c2');
      for(let j=1;j<5;j++)if(t+spacing*j/5<limit)rect(Math.round(x(t+spacing*j/5)),19,1,5,'#68717d');
    }
    const a=r.active?x(r.iv.start):12,b=r.active?x(r.iv.end):x(limit);
    rect(a,29,Math.max(2,b-a),18,r.active?'#30655e':'#35526b');
    for(const q of [a,b])rect(q-2,27,4,22,r.active?'#80d8c4':'#639dd3');
    this.rooms=[];
    const history=r.active?r.clip.history:r.p.timeline;
    for(const step of history||[]){
      if(!step.ticks||step.ticks<lo||step.ticks>hi||!step.scene)continue;
      const px=Math.round(x(step.ticks));
      if(this.rooms.length&&px-Math.round(x(this.rooms.at(-1).ticks))<2)continue;
      this.rooms.push(step);
      rect(px,24,1,24,'#97bde3');
      rect(px-3,19,7,6,'#99cbfc');
    }
    const events=r.active?r.inputs:indexed(r.p.events);
    const last=new Map();
    for(const event of events){
      const px=Math.floor(x(event.tick)),color=event.op==='key'?'#89baff':'#7c8697';
      if(event.op==='key'){
        if(event.down)last.set(event.key,px);
        else if(last.has(event.key)){
          rect(last.get(event.key),59,px-last.get(event.key),5,'#467caa');
          if(px-last.get(event.key)>40)label(event.key,last.get(event.key)+4,67,'#d9eafa');
          last.delete(event.key);
        }
      }else if(event.op==='clear'){
        for(const [k,start] of last){
          rect(start,59,px-start,5,'#467caa');
          if(px-start>40)label(k,start+4,67,'#d9eafa');
        }
        last.clear();
      }
      rect(px,56,1.5,13,color);
    }
    this.cues=[];
    if(r.active){
      const comp=r.compare;
      if(comp?.active){
        for(const row of comp.pair.info.audioChanges.rows){
          for(const cue of [row.original,row.proposal]){
            if(!cue||cue.tick<lo||cue.tick>hi)continue;
            this.cues.push(cue);
            rect(Math.round(x(cue.tick))-2,71,5,8,'#f4a7ce');
          }
        }
        for(const interval of comp.pair.info.ranges){
          const left=x(interval.start),right=x(interval.end);
          rect(left,49,Math.max(2,right-left),3,'#efb86b');
        }
        if(comp.offset&&!comp.outOfRange){
          const mark=x(comp.b.ticks);
          rect(mark,16,1,h-14,'#efb86b');rect(mark-4,16,9,6,'#efb86b');
        }
      }
      const m=x(r.iv.focus);
      rect(m,25,1.5,h-25,'#f5c376');
      if(b-a>56)label('K '+r.iv.focus,clamp(m+6,12,w-60),42,'#f8dd99');
      for(const row of [...r.iv.events,...r.iv.markers]){
        const px=x(row.tick),ink=row.kind?'#77e3c7':'#f6bb78';
        ctx.save();ctx.translate(px,89);ctx.rotate(Math.PI/4);rect(-4,-4,8,8,ink);ctx.restore();
        if(row.label)label(row.label.slice(0,17),px+9,93,ink);
      }
    }
    const cursor=clamp(Math.round(x(r.p.ticks)),4,w-4);
    rect(cursor,16,1.5,h-14,'#ecf7ff');
    rect(cursor-4,16,9,6,'#ecf7ff');
  }
}
