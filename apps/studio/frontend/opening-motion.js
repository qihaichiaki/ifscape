// Only a chosen setting or an explicitly captured pose travels to the scene.
// Scrubbing and playback render an isolated mesh at exact simulation ticks.
import {$,esc,icon,clamp,num} from './ui.js';
import {defaults,hz} from './motion-data.js';

export function openingControls(clips){
  return `<section class="catalog-motion">
    <label class="opening-pick">开局动作<select id="openingClip">
      <option value="">绑定姿势</option>
      ${clips.map(c=>`<option value="${esc(c.name)}">${esc(c.name)}</option>`).join('')}
    </select></label>
    <div class="opening-options"><label>速度 <select id="openingRate"></select></label>
      <label><input type="checkbox" id="openingLoop"> 循环</label></div>
    <div class="opening-track"><button id="openingPlay" aria-label="播放或暂停预览"></button>
      <input id="openingTick" type="range" min="0" step="1" value="0" aria-label="预览动作帧">
    </div>
    <div class="opening-track"><output id="openingTime" class="mono"></output>
      <button id="openingUse" title="用当前画面中的动作姿势作为开局">以这帧开局</button></div>
    <div class="opening-track"><small id="openingStart"></small>
      <button id="openingZero" title="把动作起点重设为零">${icon('reset',14)}</button></div>
    <small id="openingHelp"></small>
  </section>`;
}

export class OpeningMotion{
  constructor(clips,settings,paint){
    this.clips=clips;
    this.paint=paint;
    this.play=$('#openingPlay');
    this.tick=$('#openingTick');
    this.use=$('#openingUse');
    this.reset=$('#openingZero');
    this.clip=$('#openingClip');
    this.speed=$('#openingRate');
    this.loop=$('#openingLoop');
    this.clip.onchange=()=>this.configure({animation:this.clip.value},true);
    this.loop.onchange=()=>this.configure({...this.settings,loop:this.loop.checked},!!this.clock);
    this.speed.onchange=()=>this.configure({...this.settings,speed:+this.speed.value},!!this.clock);
    this.play.onclick=()=>this.clock?this.stop():this.playFromTick();
    this.tick.oninput=()=>{this.stop();this.paint();};
    this.use.onclick=()=>{if(this.last)this.configure(this.last);};
    this.reset.onclick=()=>this.configure({...this.settings,time:0,blendTime:0});
    $('#modal').addEventListener('close',()=>this.stop(),{once:true});
    this.configure(settings,false,true);
  }
  configure(pose,play=false,initial=false){
    this.stop();
    const s=this.settings={...defaults,...pose};
    this.clip.value=s.animation;
    const rates=[...new Set([0,.25,.5,.75,1,1.25,1.5,2,s.speed])].sort((a,b)=>a-b);
    this.speed.innerHTML=rates.map(r=>`<option value="${r}">${r?num(r)+'×':'定格'}</option>`).join('');
    this.speed.value=String(s.speed);
    this.loop.checked=s.loop;
    const length=(name,speed)=>this.clips.find(c=>c.name===name)?.duration/(Math.abs(speed)||1)||0;
    const duration=Math.max(length(s.animation,s.speed),length(s.blendAnimation,s.blendSpeed),s.fadeSeconds);
    this.tick.max=clamp(Math.ceil((duration||1)*hz-.0001),1,36000);
    this.tick.value=0;
    this.use.disabled=true;
    this.last=null;
    this.loop.disabled=this.speed.disabled=!s.animation;
    this.tick.disabled=this.play.disabled=!(s.animation&&s.speed||s.blendAnimation&&s.blendSpeed||s.fadeSeconds);
    this.reset.disabled=!s.time&&!s.blendTime;
    $('#openingStart').textContent=s.animation||s.blendAnimation?'开局 '+num(s.time)+' s':'无开局动作';
    $('#openingHelp').textContent=s.blendAnimation?'混合 '+s.blendAnimation+' · '+num(s.blendWeight*100)+'%　选新动作会解除混合。':
      s.animation?'拖动只预览。用「以这帧开局」调整起点。':'选择一段动作试播，放置时自动带入场景。';
    $('#openingTime').textContent='0.00 s';
    if(!initial)this.paint();
    if(play&&!this.play.disabled)this.playFromTick();
  }
  stop(){
    cancelAnimationFrame(this.clock);
    this.clock=0;
    this.play.innerHTML=icon('play',14);
    this.play.setAttribute('aria-pressed','false');
  }
  playFromTick(){
    const offset=this.tick.valueAsNumber>=+this.tick.max?0:this.tick.valueAsNumber;
    const start=performance.now(),max=+this.tick.max;
    let previous=0;
    const frame=now=>{
      if(!this.play.isConnected||!$('#modal').open){this.stop();return;}
      this.clock=requestAnimationFrame(frame);
      if(now-previous<1000/30)return;
      previous=now;
      const n=offset+Math.floor(Math.max(0,now-start)*hz/1000);
      if(n>=max&&!this.settings.loop){this.tick.value=max;this.stop();}
      else this.tick.value=n%max;
      this.paint();
    };
    this.play.innerHTML=icon('pause',14);
    this.play.setAttribute('aria-pressed','true');
    this.clock=requestAnimationFrame(frame);
  }
  query(){
    if(!this.settings.animation&&!this.settings.blendAnimation)return;
    return {id:'subject',settings:this.settings,tick:this.tick.valueAsNumber,primary:true};
  }
  drawn(query,result){
    if(!query||query.settings!==this.settings||!result?.pose||!this.play.isConnected)return;
    this.last=result.pose;
    this.use.disabled=!result.tick;
    $('#openingTime').textContent=(result.tick/hz).toFixed(2)+' / '+(+this.tick.max/hz).toFixed(2)+' s';
  }
  placement(entry){
    if(!this.settings.animation&&!this.settings.blendAnimation)return entry;
    const base=entry.visual,mesh={...base.mesh,...this.settings};
    return {...entry,opening:this.settings,visual:{...base,mesh}};
  }
}
