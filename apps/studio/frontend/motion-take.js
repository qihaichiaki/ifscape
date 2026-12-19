// The preview window shares the immutable input measurement with CLI clients.
// It can seek a second test player without touching Studio's visible timeline.
import {$,esc,clamp,errorLabel} from './ui.js';
import {recordedRoom,replayMotion} from './motion-replay.js';

export class MotionTake{
  constructor(trial){
    this.trial=trial;
    const room=this.room=recordedRoom(trial.app);
    if(!room||room.start>=room.end||!trial.sockets.length)return;
    const {review}=trial.app,focus=trial.player.ticks;
    const lo=review.active?Math.max(room.start,review.iv.start):room.start;
    const hi=review.active?Math.min(room.end,review.iv.end):room.end;
    const width=Math.min(180,room.end-room.start,hi>lo&&focus>=lo&&focus<=hi?hi-lo:180);
    this.start=clamp(focus-width+Math.min(60,room.end-focus),room.start,room.end-width);
    if(hi>lo&&focus>=lo&&focus<=hi)this.start=clamp(this.start,lo,hi-width);
    this.end=this.start+width;
    trial.tabs.splice(1,0,['take','实战']);
    if(review.active)trial.tab='take';
  }
  query(tick){
    const t=this.trial,{scene,generation}=this.room;
    return {id:t.id,scene,generation,ticks:t.player.ticks,sockets:t.sockets,replay:{start:this.start,end:this.end},tick};
  }
  panel(stack){
    const {trial:t,room:r,run}=this;
    this.changes=run?.report().changes;
    const clock=(k,label)=>`<label class="motion-value"><span>${label}</span>
      <input id="take${k}" type="number" min="${r.start}" max="${r.end}" value="${this[k]}" step="1"
      required aria-label="${label}" ${run?'disabled':''}></label>`;
    const status=run?`<div id="motionStatus"></div>${stack}<h3>切换时刻</h3><div class="take-changes">
      ${this.changes.map(c=>`<button data-instant="${c.tick}"><code>T${c.tick}</code>
        <span class="clip">${esc(c.animation||'绑定姿势')}${c.blend?' → '+esc(c.blend):''}</span>
        ${c.layers?.length?`<small title="${esc(c.layers.join('、'))}">${c.layers.length}层</small>`:''}
        ${c.constraints?.length?`<small title="${esc(c.constraints.join('、'))}">${c.constraints.length}约束</small>`:''}
        ${c.frozen?'<small>冻结</small>':''}</button>`).join('')}</div>`:'';
    return `<h3 class="wrap">${esc(r.scene)}</h3>
      <p class="hint">第 ${r.generation} 次载入，累计步 T${r.start} – T${r.end}。现场停在 T${t.player.ticks}。</p>
      <div class="motion-group">
        ${clock('start','起点 T')+clock('end','终点 T')}
        <button id="takeStart" class="${run?'':'primary'}">${run?'返回动作试调':'提取实战轨迹'}</button>
        <p class="hint" id="takeHint">${run?'「跟随角色」只跟随位移，仍可自由环绕。选「玩家镜头」切回实机视角。蓝色区段表示世界冻结。':'按原输入重播，包含脚本、物理、移动与冻结。先在「骨架与挂点」选取测量位置。'}</p>
      </div>
      ${status}<p class="hint">重播最多 600 步，仅在同一代次、同一对象内取样。单独载入一次游戏，关闭后释放。不会移动现场游标或写入玩家存档。</p>`;
  }
  update(pose){
    const label=$('#motionStatus',this.trial.panel);
    if(!label||!this.run)return;
    const m=pose.pose,now=this.start+this.trial.tick,local=now-this.room.start;
    let tick;
    for(const cue of this.changes){
      if(cue.tick>now)break;
      tick=cue.tick;
    }
    if(label.dataset.active!==String(tick)){
      label.dataset.active=tick;
      $('[data-instant][aria-current]',this.trial.panel)?.removeAttribute('aria-current');
      $(`[data-instant="${tick}"]`,this.trial.panel)?.setAttribute('aria-current','step');
    }
    label.innerHTML=`<p class="mono">${local} 帧　世界 ${pose.worldTime.toFixed(3)} s　${pose.frozen?'冻结':''}</p>
      <p>${esc(m.animation||'绑定姿势')}　${m.time.toFixed(3)} s</p>
      ${m.blendAnimation?`<p>→ ${esc(m.blendAnimation)}　${m.blendTime.toFixed(3)} s　${Math.round(m.blendWeight*100)}%</p>`:''}`;
  }
  async launch(){
    const t=this.trial;
    if(this.run){this.leave();t.fields('clips');return;}
    const start=$('#takestart').valueAsNumber,end=$('#takeend').valueAsNumber;
    if(!Number.isInteger(start)||!Number.isInteger(end)||end<=start||start<this.room.start||end>this.room.end||end-start>t.limit){
      t.fail('请在当前代次内选择 1 至 '+t.limit+' 步的片段。');return;
    }
    if(t.stale()){t.guard();return;}
    this.start=start;this.end=end;
    const hint=$('#takeHint');
    t.stopClock();t.desk.inert=t.saving=t.apply.disabled=true;
    const status=hint.textContent='正在重播原输入，可按 Esc 取消…';
    t.notice.textContent=status;
    this.request=new AbortController();
    try{
      this.run=await replayMotion(t.app,this.query(clamp(t.player.ticks,start,end)),this.request.signal);
      if(t.stale()||!t.desk.isConnected){this.close();return;}
      const select=$('#lightSource');
      this.previous={tick:t.tick,end:t.end,camera:t.camera,source:select.value};
      const free=$('option[value="custom"]',select);
      free.disabled=false;free.textContent='固定取景';
      free.before(new Option('跟随角色','follow'));
      if(select.value==='custom')select.value='follow';
      $('#trialZero').title='回到实战片段起点';
      $('#lightWipe span:last-of-type').textContent='实战';
      t.end=end-start;t.trace=this.run.trace;t.apply.hidden=true;
      t.clock(this.run.tick-start);t.fields('take');
    }catch(e){
      if(!t.desk.isConnected)return;
      hint.textContent=errorLabel(e);hint.classList.add('error');t.fail(errorLabel(e));
    }finally{
      t.desk.inert=t.saving=false;t.guard();
    }
  }
  leave(){
    if(!this.run)return;
    const t=this.trial,{tick,end,camera,source}=this.previous;
    this.close();t.stopClock();t.end=end;t.trace=null;
    $('#lightSource option[value="follow"]').remove();
    const free=$('#lightSource option[value="custom"]');
    free.disabled=true;free.textContent='自由取景';
    t.followAt=null;
    $('#trialZero').title='回到暂停时刻';
    $('#lightWipe span:last-of-type').textContent='试调';
    t.setCamera(camera,source);
    t.apply.hidden=!t.source;t.clock(tick);
  }
  close(){
    this.request?.abort();
    this.run=null;this.previous=null;
  }
}
